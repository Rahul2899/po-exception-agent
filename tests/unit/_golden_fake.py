"""A fake PipelineFn built from truth: what a perfect pipeline would hand to the evaluator."""

from pathlib import Path

from _eval_fixtures import BASE, CFG, field_of

from poagent.decide import DecideContext, decide_document, decide_line
from poagent.eval.truth import CaseTruth, LineTruth, load_truth
from poagent.models import (
    CaseRun,
    ConfirmationExtract,
    ConfirmationLine,
    DeliveryPart,
    ExceptionType,
    ExtractedField,
    LineMatch,
    NormalisedDate,
    NormalisedLine,
    PurchaseOrder,
    RawDocument,
    SupplierProfile,
)
from poagent.normalise import parse_unit

ROOT = BASE / "data"


def load_po(case: Path, truth: CaseTruth) -> PurchaseOrder | None:
    if not truth.po_found:
        return None
    own = case / "po.json"
    path = own if own.exists() else ROOT / "pos" / f"{truth.po_number}.json"
    return PurchaseOrder.model_validate_json(path.read_text())


def _normalised(line: LineTruth, index: int) -> NormalisedLine:
    flags = ["format_ambiguous"] if ExceptionType.AMBIGUOUS_DATE in line.exceptions else []
    when = line.delivery_date
    return NormalisedLine(
        index=index,
        supplier_item_code=None,
        description=None,
        quantity=None if line.parts else line.quantity,
        unit=parse_unit(line.raw["unit"], CFG),
        unit_price=line.unit_price,
        currency=None,
        delivery_date=NormalisedDate(value=when, precision="day", flags=flags) if when else None,
        parts=[
            (p.quantity, NormalisedDate(value=p.delivery_date, precision="day", flags=[]))
            for p in line.parts
        ],
        contradictions=[
            k.removesuffix("_attachment") for k in line.raw if k.endswith("_attachment")
        ],
    )


def _extract_line(line: LineTruth) -> ConfirmationLine:
    raw, parts, n = line.raw, [], 1
    while f"quantity_{n}" in raw:
        parts.append(
            DeliveryPart(
                quantity=field_of(raw[f"quantity_{n}"]),
                delivery_date=field_of(raw.get(f"delivery_date_{n}")),
            )
        )
        n += 1
    empty: ExtractedField = field_of(None)
    return ConfirmationLine(
        supplier_item_code=empty,
        description=empty,
        quantity=field_of(raw.get("quantity")),
        unit=field_of(raw["unit"]),
        unit_price=field_of(raw.get("unit_price")),
        currency=empty,
        delivery_date=field_of(raw.get("delivery_date")),
        split_deliveries=parts,
        po_line_ref=empty,
    )


def perfect_run(case: Path) -> CaseRun:
    """Normalised lines straight from truth, decided by the real rules at confidence 1.0."""
    truth, po = load_truth(case), load_po(case, load_truth(case))
    lines = [_normalised(t, i) for i, t in enumerate(truth.lines)]
    matches = [
        LineMatch(
            confirmation_index=i,
            po_line_no=t.po_line_no,
            method="code",
            score=1.0,
            named_material_id="M999" if ExceptionType.ITEM_SUBSTITUTION in t.exceptions else None,
        )
        for i, t in enumerate(truth.lines)
    ]
    decisions = []
    if po is not None:
        profile = SupplierProfile(
            supplier_id=po.supplier_id, mode={x: truth.supplier_mode for x in ExceptionType}
        )
        ctx = DecideContext(cfg=CFG, confidence=1.0, profile=profile, po_date=po.po_date)
        by_no = {pl.line_no: pl for pl in po.lines}
        used = {t.po_line_no for t in truth.lines}
        matches += [
            LineMatch(confirmation_index=None, po_line_no=n, method="none", score=0.0)
            for n in by_no
            if n not in used
        ]
        for m in matches:
            nl = lines[m.confirmation_index] if m.confirmation_index is not None else None
            decisions.append(decide_line(nl, by_no.get(m.po_line_no or 0), m, ctx, po))
    extract = ConfirmationExtract(
        doc_id=case.name,
        po_number=field_of(truth.po_number),
        supplier_name=field_of(None),
        confirmation_date=field_of(None),
        language="de",
        lines=[_extract_line(t) for t in truth.lines],
        notes=[],
    )
    text = (case / "email.txt").read_text()
    return CaseRun(
        case_id=case.name,
        extractor="rule-baseline",
        mode="replay",
        document=RawDocument(doc_id=case.name, email_text=text, attachment_text=""),
        po=po,
        extract=extract,
        normalised=lines,
        matches=matches if po else [],
        stages=[],
        decision=decide_document(case.name, po, decisions),
    )


def auto_accept_everything(case: Path) -> CaseRun:
    """The deliberately wrong pipeline: every line is auto-accepted whatever the rules said."""
    from poagent.models import Route

    run = perfect_run(case)
    lines = [d.model_copy(update={"route": Route.AUTO_ACCEPT}) for d in run.decision.line_decisions]
    return run.model_copy(update={"decision": decide_document(case.name, run.po, lines)})
