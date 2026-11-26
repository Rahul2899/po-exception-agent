"""Acceptance: match + decide reproduce the exceptions, route and alert of every golden truth."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from poagent.config import load_config
from poagent.decide import DecideContext, decide_document, decide_line
from poagent.eval.truth import CaseTruth, LineTruth, load_truth
from poagent.match import match_lines
from poagent.models import (
    ConfirmationLine,
    DeliveryPart,
    Evidence,
    ExceptionType,
    ExtractedField,
    LineDecision,
    NormalisedDate,
    NormalisedLine,
    PurchaseOrder,
    SupplierProfile,
)
from poagent.normalise import Style, detect_number_style, normalise_line, parse_unit
from poagent.synth.master import load_master

BASE = Path(__file__).parents[2]
CFG = load_config(BASE / "config.yaml")
MASTER = load_master(BASE / "data")
CASES = sorted(p for p in (BASE / "data" / "cases" / "golden").iterdir() if p.is_dir())
Row = tuple[str, str, str]
ROW = re.compile(r"^Pos\. \d+ \| (\S+) \| ([^|]+?) \|(.*)$", re.MULTILINE)


def load_po(case: Path, truth: CaseTruth) -> PurchaseOrder:
    own = case / "po.json"
    path = own if own.exists() else BASE / "data" / "pos" / f"{truth.po_number}.json"
    return PurchaseOrder.model_validate_json(path.read_text())


def document_rows(case: Path) -> list[Row]:
    """(item code, description, remaining cells) of the table rows: email first, then attachment."""
    text = (case / "email.txt").read_text()
    if (attachment := case / "attachment.txt").exists():
        text += "\n" + attachment.read_text()
    return ROW.findall(text)


def normalised(line: LineTruth, index: int, row: Row) -> NormalisedLine:
    """The line as normalisation would deliver it, built from the truth values."""
    flags = ["format_ambiguous"] if ExceptionType.AMBIGUOUS_DATE in line.exceptions else []
    when = line.delivery_date
    return NormalisedLine(
        index=index,
        supplier_item_code=row[0],
        description=line.raw.get("description", row[1]),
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


def from_raw(
    line: LineTruth, index: int, row: Row, po: PurchaseOrder, style: Style | None
) -> NormalisedLine:
    """The line as the whole pipeline would deliver it: the raw document strings, normalised."""
    raw = line.raw
    parts, n = [], 1
    while f"quantity_{n}" in raw:
        parts.append(
            DeliveryPart(
                quantity=field(raw[f"quantity_{n}"]),
                delivery_date=field(raw.get(f"delivery_date_{n}")),
            )
        )
        n += 1
    cells = [c.strip() for c in row[2].split("|")]
    price = next((c for c in cells if raw.get("unit_price", "\0") in c), None)  # keeps "je 100 Stk"
    values = {
        "unit": raw["unit"],
        "unit_price": price,
        "quantity": raw.get("quantity"),
        "delivery_date": raw.get("delivery_date"),
        "supplier_item_code": row[0],
        "description": raw.get("description", row[1]),
    }
    confirmation = ConfirmationLine(
        **{k: field(v) for k, v in values.items()},
        currency=field(None),
        po_line_ref=field(None),
        split_deliveries=parts,
    )
    contradictions = [k.removesuffix("_attachment") for k in raw if k.endswith("_attachment")]
    profile = None  # no supplier history: locale unknown
    return normalise_line(
        confirmation,
        index,
        po_date=po.po_date,
        profile=profile,
        style=style,
        cfg=CFG,
        contradictions=contradictions,
    )


def field(value: str | None) -> ExtractedField:
    return ExtractedField(
        value=value, evidence=Evidence(quote=value, verified=True) if value else None
    )


def run_case(
    case: Path, build: Callable[..., NormalisedLine]
) -> tuple[CaseTruth, PurchaseOrder, list[LineDecision]]:
    """Match and decide every line of a golden case with supplier mode and confidence from truth."""
    truth = load_truth(case)
    po = load_po(case, truth)
    rows = document_rows(case)
    lines = [build(t, i, rows[i], po) for i, t in enumerate(truth.lines)]
    profile = SupplierProfile(
        supplier_id=po.supplier_id, mode={x: truth.supplier_mode for x in ExceptionType}
    )
    ctx = DecideContext(cfg=CFG, confidence=1.0, profile=profile, po_date=po.po_date)
    by_no = {pl.line_no: pl for pl in po.lines}
    decisions = []
    for m in match_lines(lines, po, MASTER, CFG):
        nl = lines[m.confirmation_index] if m.confirmation_index is not None else None
        decisions.append(decide_line(nl, by_no.get(m.po_line_no or 0), m, ctx, po))
    return truth, po, decisions


def check(case: Path, build: Callable[..., NormalisedLine]) -> None:
    truth, po, decisions = run_case(case, build)
    for expected, got in zip(truth.lines, decisions, strict=True):
        assert got.po_line_no == expected.po_line_no
        assert sorted(got.exceptions) == sorted(expected.exceptions), got.reasons
        assert got.route == expected.route, got.reasons
        assert (got.alert.level if got.alert else None) == expected.alert_level, got.reasons
    assert decide_document(case.name, po, decisions).route == truth.route


def known_po(case: Path) -> bool:
    return load_truth(case).po_found


KNOWN = [c for c in CASES if known_po(c)]


def test_unknown_po_is_a_hard_block() -> None:
    case = next(c for c in CASES if not known_po(c))
    decision = decide_document(case.name, None, [])
    assert decision.route == load_truth(case).route
    assert decision.line_decisions[0].reasons == ["PO not identified"]


@pytest.mark.parametrize("case", KNOWN, ids=lambda p: p.name)
def test_golden_from_truth_values(case: Path) -> None:
    check(case, lambda t, i, row, po: normalised(t, i, row))


@pytest.mark.parametrize("case", KNOWN, ids=lambda p: p.name)
def test_golden_from_raw_document_strings(case: Path) -> None:
    truth = load_truth(case)
    texts = [
        v for t in truth.lines for k, v in t.raw.items() if k.startswith(("quantity", "unit_price"))
    ]
    style = detect_number_style(texts)
    check(case, lambda t, i, row, po: from_raw(t, i, row, po, style))


@pytest.mark.parametrize("case", KNOWN, ids=lambda p: p.name)
def test_normalised_values_equal_the_truth_values(case: Path) -> None:
    truth = load_truth(case)
    po = load_po(case, truth)
    texts = [
        v for t in truth.lines for k, v in t.raw.items() if k.startswith(("quantity", "unit_price"))
    ]
    style = detect_number_style(texts)
    for i, expected in enumerate(truth.lines):
        got = from_raw(expected, i, document_rows(case)[i], po, style)
        disputed = {
            k.removesuffix("_attachment") for k in expected.raw if k.endswith("_attachment")
        }
        if "unit_price" not in disputed:
            assert got.unit_price == expected.unit_price
        assert got.quantity == (None if expected.parts else expected.quantity)
        if "delivery_date" in disputed or "format_ambiguous" in (
            got.delivery_date.flags if got.delivery_date else []
        ):
            continue  # two values, or a flagged guess: not determinable from the text
        assert (got.delivery_date.value if got.delivery_date else None) == (
            None if expected.parts else expected.delivery_date
        )
        assert [(q, d.value if d else None) for q, d in got.parts] == [
            (p.quantity, p.delivery_date) for p in expected.parts
        ]
