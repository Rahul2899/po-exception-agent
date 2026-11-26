"""Wires the eight stages for one document and turns every failure into a buyer-review route."""

import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ConfigDict, SkipValidation, ValidationError

from poagent.confidence import CalibrationTable, line_confidence
from poagent.config import Config
from poagent.decide import DecideContext, decide_document, decide_line, near_tolerance
from poagent.draft import draft_email
from poagent.extract import (
    PO_CONFLICT_NOTE,
    Extractor,
    LLMExtractor,
    agreement_by_line,
    contradiction_fields,
    reader_phrase,
)
from poagent.ingest import ingest_case, page_images
from poagent.llm import BudgetExceededError, LLMClient, LLMError, make_client
from poagent.match import match_lines, other_supplier
from poagent.models import (
    CaseRun,
    ConfidenceSignals,
    ConfirmationExtract,
    ConfirmationLine,
    ConfirmationRecord,
    DocumentDecision,
    ExceptionType,
    LineDecision,
    LineMatch,
    NormalisedLine,
    PurchaseOrder,
    RawDocument,
    Route,
    StageTrace,
    SupplierProfile,
)
from poagent.normalise import detect_number_style, normalise_line
from poagent.rule_extract import make_extractor
from poagent.synth.master import Master, load_master
from poagent.verify import unverified_fields, verify_extract

log = structlog.get_logger()
StageName = Literal[
    "ingest", "extract", "verify", "normalise", "match", "decide", "confidence", "draft"
]
Status = Literal["ok", "warn", "fail", "skipped"]
STAGES: tuple[StageName, ...] = (
    "ingest",
    "extract",
    "verify",
    "normalise",
    "match",
    "decide",
    "confidence",
    "draft",
)
CALIBRATION_FILE = Path("reports/calibration.json")
_PO_NUMBER = re.compile(r"\d{6,12}")
Progress = Callable[[StageTrace], None]  # called as each stage finishes (the API streams it)
_ROUTE_TEXT = {
    Route.AUTO_ACCEPT: "fine",
    Route.BUYER_REVIEW: "for a buyer to check",
    Route.ASK_SUPPLIER: "to ask the supplier about",
}
_STYLE_TEXT = {"en": "written as 1,234.50", "de": "written as 1.234,50", None: "style not clear"}
_LANGUAGE = {"de": "German", "en": "English"}


def _count(n: int, word: str) -> str:
    """'1 line', '6 lines'."""
    return f"{n} {word}{'' if n == 1 else 's'}"


_AMOUNT = re.compile(r"\d[\d.,]*\d\s*(?:EUR|GBP|€|£)|(?:EUR|GBP|€|£)\s*\d[\d.,]*\d", re.IGNORECASE)


class RunContext(BaseModel):
    """Everything a run needs besides the document: config, master data, tools and state."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    cfg: Config
    master: Master
    extractor: SkipValidation[Extractor]
    client: SkipValidation[LLMClient | None] = None
    profiles: dict[str, SupplierProfile] = {}
    calibration: CalibrationTable | None = None
    mode: Literal["replay", "live"] = "replay"
    history: list[ConfirmationRecord] = []
    material_price_pct: dict[str, Decimal] = {}


def build_context(
    cfg: Config,
    *,
    profiles: dict[str, SupplierProfile] | None = None,
    calibration: CalibrationTable | None = None,
    history: list[ConfirmationRecord] | None = None,
    material_price_pct: dict[str, Decimal] | None = None,
    mode: Literal["replay", "live"] = "replay",
) -> RunContext:
    """Load master data, make the client and extractor from the config, pick up the calibration."""
    client = make_client(cfg)
    if calibration is None and CALIBRATION_FILE.exists():
        calibration = CalibrationTable.model_validate_json(CALIBRATION_FILE.read_text())
    return RunContext(
        cfg=cfg,
        master=load_master(cfg.data.root),
        extractor=make_extractor(cfg, client),
        client=client,
        profiles=profiles or {},
        calibration=calibration,
        mode=mode,
        history=history or [],
        material_price_pct=material_price_pct or {},
    )


def load_po(case_dir: Path, po_number: str | None, root: Path) -> PurchaseOrder | None:
    """The case's own po.json if it matches the number, else data/pos/<number>.json, else None."""
    if po_number is None or not _PO_NUMBER.fullmatch(po_number):
        return None  # the number comes from an untrusted document: digits only, never a path
    for path in (case_dir / "po.json", root / "pos" / f"{po_number}.json"):
        if not path.exists():
            continue
        try:
            po = PurchaseOrder.model_validate_json(path.read_text())
        except ValidationError as error:
            log.warning("bad_po_file", file=str(path), error=str(error)[:200])
            continue
        if po.po_number == po_number:
            return po
    return None


class _Trace:
    """Collects one StageTrace per stage; stages that never ran are filled in as skipped."""

    def __init__(self, progress: Progress | None = None) -> None:
        self.items: dict[StageName, StageTrace] = {}
        self.progress = progress

    def record(
        self, name: StageName, status: Status, summary: str, since: float, **detail: Any
    ) -> None:
        ms = (time.perf_counter() - since) * 1000
        self.items[name] = StageTrace(
            name=name, status=status, summary=summary, ms=ms, detail=detail
        )
        if self.progress is not None:
            self.progress(self.items[name])

    def stages(self, skipped_because: str) -> list[StageTrace]:
        gap = StageTrace(name="draft", status="skipped", summary=skipped_because, ms=0.0)
        return [self.items.get(n) or gap.model_copy(update={"name": n}) for n in STAGES]


def run_case(
    doc: RawDocument,
    po: PurchaseOrder | None,
    ctx: RunContext,
    *,
    images: Sequence[bytes] = (),
    ingest_ms: float = 0.0,
    progress: Progress | None = None,
) -> CaseRun:
    """Run all stages on one document against a known PO (None: the PO could not be found)."""
    return run_document(
        doc, lambda _number: po, ctx, images=images, ingest_ms=ingest_ms, progress=progress
    )


def run_document(
    doc: RawDocument,
    find_po: Callable[[str | None], PurchaseOrder | None],
    ctx: RunContext,
    *,
    images: Sequence[bytes] = (),
    ingest_ms: float = 0.0,
    progress: Progress | None = None,
) -> CaseRun:
    """Run all stages on an ingested document; `find_po` looks up the PO number it names."""
    return _run(doc, find_po, ctx, images, ingest_ms, progress)


def scan_images(doc: RawDocument, case_dir: Path, ctx: RunContext) -> list[bytes]:
    """Page images of a poor scanned PDF, for the model's vision pass; [] in every other case."""
    poor_scan = (ctx.cfg.ocr.min_confidence + 1) / 2  # readable, but the model should also look
    if (
        doc.attachment_source == "ocr"
        and (case_dir / "attachment.pdf").exists()
        and isinstance(ctx.extractor, LLMExtractor)
        and (doc.ocr_confidence or 0.0) < poor_scan
    ):
        return page_images(case_dir / "attachment.pdf", ctx.cfg.ocr.scan_dpi)
    return []


def run_case_dir(
    case_dir: Path,
    ctx: RunContext,
    root: Path = Path("data"),
    *,
    progress: Progress | None = None,
) -> CaseRun:
    """Ingest a case folder, find its PO (own po.json first), and run the pipeline."""
    started = time.perf_counter()
    doc = ingest_case(case_dir, ctx.cfg)
    ingest_ms = (time.perf_counter() - started) * 1000
    images = scan_images(doc, case_dir, ctx)
    return _run(
        doc, lambda number: load_po(case_dir, number, root), ctx, images, ingest_ms, progress
    )


def relink(run: CaseRun, po: PurchaseOrder, ctx: RunContext) -> CaseRun:
    """Decide a finished run again against another PO, keeping its ingest, extraction and checks.

    Used when a buyer links a document to the right order: the document is not read again.
    """
    case = _Case(run.document, ctx)
    for stage in run.stages[:3]:  # ingest, extract, verify stay as they were
        case.trace.items[stage.name] = stage
    if run.extract is None:
        return case.stop("the document was not read, so it cannot be linked", po)
    if not run.extract.lines:
        return case.stop("no confirmation lines found in the document", po, run.extract)
    if wrong := other_supplier(run.extract.supplier_name.value or "", po, ctx.master, ctx.cfg):
        return case.stop(
            f"Document names supplier {wrong}, but PO {po.po_number} is not theirs",
            po,
            run.extract,
        )
    agreement = run.stages[2].detail.get("pass_agreement")
    return _judge(case, po, run.extract, agreement)


def _review(doc_id: str, po: PurchaseOrder | None, reason: str) -> DocumentDecision:
    """A document that goes to a human for a stated reason; nothing is written."""
    line = LineDecision(
        po_line_no=None,
        exceptions=[],
        route=Route.BUYER_REVIEW,
        confidence=0.0,
        reasons=[reason],
        diffs={},
        record_confirmed=False,
        date_status="none",
        alert=None,
    )
    return DocumentDecision(
        doc_id=doc_id,
        po_number=po.po_number if po else None,
        line_decisions=[line],
        route=Route.BUYER_REVIEW,
        confidence=0.0,
        supplier_email_draft=None,
    )


def _unmatched(doc_id: str, extract: ConfirmationExtract) -> DocumentDecision:
    """PO not found: each line is an unmatched line and the whole document goes to a buyer."""
    lines = [
        LineDecision(
            po_line_no=None,
            exceptions=[ExceptionType.UNMATCHED_LINE],
            route=Route.BUYER_REVIEW,
            confidence=0.0,
            reasons=["PO not identified: line cannot be matched"],
            diffs={},
            record_confirmed=False,
            date_status="none",
            alert=None,
        )
        for _ in range(max(1, len(extract.lines)))
    ]
    return DocumentDecision(
        doc_id=doc_id,
        po_number=None,
        line_decisions=lines,
        route=Route.BUYER_REVIEW,
        confidence=0.0,
        supplier_email_draft=None,
    )


@dataclass
class _Case:
    """One document in flight: what the stages share."""

    doc: RawDocument
    ctx: RunContext
    cost: float = 0.0
    trace: _Trace = field(default_factory=_Trace)

    def result(
        self,
        decision: DocumentDecision,
        why: str,
        po: PurchaseOrder | None = None,
        extract: ConfirmationExtract | None = None,
        normalised: list[NormalisedLine] | None = None,
        matches: list[LineMatch] | None = None,
        checks: dict[str, bool] | None = None,
    ) -> CaseRun:
        """The finished CaseRun; stages that did not run are marked skipped with `why`."""
        return CaseRun(
            case_id=self.doc.doc_id,
            extractor=self.ctx.extractor.name,
            mode=self.ctx.mode,
            document=self.doc,
            po=po,
            extract=extract,
            normalised=normalised or [],
            matches=matches or [],
            stages=self.trace.stages(why),
            decision=decision,
            draft_checks=checks or {},
            cost_usd=self.cost,
        )

    def stop(
        self,
        why: str,
        po: PurchaseOrder | None = None,
        extract: ConfirmationExtract | None = None,
        decision: DocumentDecision | None = None,
        matches: list[LineMatch] | None = None,
    ) -> CaseRun:
        """End the run early: the document goes to a buyer with the reason."""
        log.info("case_to_review", doc=self.doc.doc_id, reason=why)
        decision = decision or _review(self.doc.doc_id, po, why)
        return self.result(decision, f"stopped: {why}", po, extract, matches=matches)


def _run(
    doc: RawDocument,
    find_po: Callable[[str | None], PurchaseOrder | None],
    ctx: RunContext,
    images: Sequence[bytes],
    ingest_ms: float,
    progress: Progress | None = None,
) -> CaseRun:
    case = _Case(doc, ctx, trace=_Trace(progress))
    status, summary = _ingest_summary(doc)
    since = time.perf_counter() - ingest_ms / 1000
    case.trace.record("ingest", status, summary, since, **_ingest_detail(doc))
    if doc.attachment_unreadable:
        score = "n/a" if doc.ocr_confidence is None else f"{doc.ocr_confidence:.2f}"
        return case.stop(f"attachment unreadable ({doc.attachment_source}, OCR confidence {score})")
    extracts = _stage_extract(case, images)
    if not extracts:
        return case.stop("extraction failed")
    primary, agreement = _stage_verify(case, extracts)
    if problem := _po_number_problem(primary):
        return case.stop(problem, extract=primary)
    po = find_po(primary.po_number.value)
    if po is None:
        none = [
            LineMatch(confirmation_index=i, po_line_no=None, method="none", score=0.0)
            for i in range(len(primary.lines))
        ]
        return case.stop(
            "PO not identified",
            extract=primary,
            decision=_unmatched(doc.doc_id, primary),
            matches=none,
        )
    if not primary.lines:
        return case.stop("no confirmation lines found in the document", po, primary)
    if wrong := other_supplier(primary.supplier_name.value or "", po, ctx.master, ctx.cfg):
        return case.stop(
            f"Document names supplier {wrong}, but PO {po.po_number} is not theirs", po, primary
        )
    return _judge(case, po, primary, agreement)


def _po_number_problem(extract: ConfirmationExtract) -> str | None:
    """A document PO number counts only with a verified quote, and only if it is the only one."""
    if any(note.startswith(PO_CONFLICT_NOTE) for note in extract.notes):
        return "The new part of the document names two different PO numbers"
    field = extract.po_number
    if field.value and not (field.evidence and field.evidence.verified):
        return "PO number quote could not be found in the document (evidence not verified)"
    return None


def _stage_extract(case: _Case, images: Sequence[bytes]) -> list[ConfirmationExtract]:
    started = time.perf_counter()
    extracts, case.cost, error, model_ms = _extract(case.ctx, case.doc, images)
    started = min(started, time.perf_counter() - model_ms / 1000)  # a replay still shows model time
    if not extracts:
        case.trace.record("extract", "fail", "The document could not be read", started, error=error)
        return []
    first = extracts[0]
    models = case.ctx.extractor.models if isinstance(case.ctx.extractor, LLMExtractor) else []
    lost = "; only one of the two models answered" if len(extracts) < len(models) else ""
    order = f"order {first.po_number.value}" if first.po_number.value else "no order number"
    case.trace.record(
        "extract",
        "ok",
        f"Read by {reader_phrase(models)}: {_count(len(first.lines), 'item')}, {order}{lost}",
        started,
        extractor=case.ctx.extractor.name,
        passes=len(extracts),
        cost_usd=case.cost,
        model_ms=model_ms,
        notes=first.notes,
    )
    return extracts


def _stage_verify(
    case: _Case, extracts: list[ConfirmationExtract]
) -> tuple[ConfirmationExtract, list[float] | None]:
    started = time.perf_counter()
    strict = case.doc.attachment_source != "ocr"
    minimum = case.ctx.cfg.verify.min_quote_chars
    checked = [
        verify_extract(e, case.doc.combined_text, strict=strict, min_quote=minimum)
        for e in extracts
    ]
    open_fields = unverified_fields(checked[0])
    summary = (
        f"{_count(len(open_fields), 'value')} not found word for word in the document"
        if open_fields
        else "Every value was found word for word in the document"
    )
    agreement = agreement_by_line(checked)
    case.trace.record(
        "verify",
        "warn" if open_fields else "ok",
        summary,
        started,
        unverified=open_fields,
        pass_agreement=agreement,
    )
    return checked[0], agreement


def _extract(
    ctx: RunContext, doc: RawDocument, images: Sequence[bytes]
) -> tuple[list[ConfirmationExtract], float, str | None, float]:
    """The extractor's passes, cost, error text and model milliseconds; it never crashes a run."""
    try:
        if isinstance(ctx.extractor, LLMExtractor):
            result = ctx.extractor.extract_with_cost(doc, images)
            return result.extracts, result.cost_usd, result.error, result.model_ms
        return ctx.extractor.extract(doc), 0.0, None, 0.0
    except BudgetExceededError:
        raise
    except (ValidationError, ValueError, LLMError) as error:
        log.warning("extractor_failed", doc=doc.doc_id, error=str(error)[:200])
        return [], 0.0, str(error)[:200], 0.0


def _ingest_summary(doc: RawDocument) -> tuple[Status, str]:
    quality = f"{doc.ocr_confidence or 0:.0%}"
    scan = f"Email and a scanned attachment, read by text recognition (quality {quality})"
    where = {
        "none": "Email only, no attachment",
        "text_layer": "Email and the attachment's text",
        "ocr": scan,
        "vision": "Email and an attachment read from its page images",
        "unreadable": "The attachment could not be read",
    }[doc.attachment_source]
    return ("warn" if doc.attachment_source in ("ocr", "unreadable") else "ok"), where


def _ingest_detail(doc: RawDocument) -> dict[str, Any]:
    return {
        "email_chars": len(doc.email_text),
        "attachment_chars": len(doc.attachment_text),
        "attachment_source": doc.attachment_source,
        "ocr_confidence": doc.ocr_confidence,
        "received_on": doc.received_on.isoformat() if doc.received_on else None,
    }


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def _from_scan(line: ConfirmationLine, doc: RawDocument) -> bool:
    """True if the line's values were read from OCR text, not from the typed email."""
    if doc.attachment_source != "ocr":
        return False
    quote = next((f.evidence.quote for f in (line.quantity, line.unit_price) if f.evidence), "")
    return _squash(quote) not in _squash(doc.email_text)


def _earlier(ctx: RunContext, po: PurchaseOrder, doc: RawDocument) -> dict[int, ConfirmationRecord]:
    """The latest earlier confirmation per PO line (not this document, not from the future)."""
    known = [
        r
        for r in ctx.history
        if r.po_number == po.po_number
        and r.doc_id != doc.doc_id
        and (doc.received_on is None or r.received_on <= doc.received_on)
    ]
    return {r.po_line_no: r for r in sorted(known, key=lambda r: r.received_on)}


def _normalise(
    doc: RawDocument,
    po: PurchaseOrder,
    primary: ConfirmationExtract,
    ctx: RunContext,
    trace: _Trace,
) -> list[NormalisedLine]:
    started = time.perf_counter()
    texts = [f.value or "" for line in primary.lines for f in (line.quantity, line.unit_price)]
    texts += [p.quantity.value or "" for line in primary.lines for p in line.split_deliveries]
    style = detect_number_style(texts + _AMOUNT.findall(doc.combined_text))  # totals help too
    disputed = contradiction_fields(primary)
    lines = [
        normalise_line(
            line,
            i,
            po_date=po.po_date,
            profile=ctx.profiles.get(po.supplier_id),
            style=style,
            cfg=ctx.cfg,
            ocr=_from_scan(line, doc),
            contradictions=disputed.get(i, ()),
        )
        for i, line in enumerate(primary.lines)
    ]
    flags = sorted({f for nl in lines for f in nl.flags})
    unsure = " Some values are uncertain: see the lines." if set(flags) - {"ocr_text"} else ""
    trace.record(
        "normalise",
        "warn" if flags else "ok",
        f"{_count(len(lines), 'item')} put into the order's units; numbers "
        f"{_STYLE_TEXT[style]}.{unsure}",
        started,
        number_style=style,
        lines=[nl.model_dump(mode="json") for nl in lines],
    )
    return lines


def _signals(
    m: LineMatch,
    nl: NormalisedLine,
    agreement: list[float] | None,
    po: PurchaseOrder,
    base: DecideContext,
) -> ConfidenceSignals:
    po_line = next((p for p in po.lines if p.line_no == m.po_line_no), None)
    return ConfidenceSignals(
        all_verified=nl.evidence_verified,
        second_pass_missing=base.second_pass_missing,
        passes_agree=agreement[nl.index] if agreement is not None else None,
        match_method=m.method,
        match_score=m.score,
        flags=nl.flags,
        near_tolerance=near_tolerance(nl, po_line, base) if po_line else False,
    )


def _stage_match(case: _Case, po: PurchaseOrder, nlines: list[NormalisedLine]) -> list[LineMatch]:
    started = time.perf_counter()
    matches = match_lines(nlines, po, case.ctx.master, case.ctx.cfg)
    found = [m for m in matches if m.confirmation_index is not None and m.po_line_no is not None]
    case.trace.record(
        "match",
        "ok",
        f"{len(found)} of {_count(len(nlines), 'item')} matched to the purchase order",
        started,
        matches=[m.model_dump(mode="json") for m in matches],
    )
    return matches


def _stage_confidence(
    case: _Case,
    matches: list[LineMatch],
    nlines: list[NormalisedLine],
    agreement: list[float] | None,
    po: PurchaseOrder,
    base: DecideContext,
) -> dict[int, float]:
    """Calibrated confidence per confirmation line, from code-computed signals only."""
    started = time.perf_counter()
    scores = {
        m.confirmation_index: line_confidence(
            _signals(m, nlines[m.confirmation_index], agreement, po, base), case.ctx.calibration
        )
        for m in matches
        if m.confirmation_index is not None
    }
    gate = case.ctx.cfg.routing.auto_accept_min_confidence
    case.trace.record(
        "confidence",
        "ok",
        f"Lowest confidence for an item {min(scores.values(), default=1.0):.0%}; "
        f"automatic acceptance needs {gate:.0%}",
        started,
        lines={str(i): round(s, 4) for i, s in scores.items()},
    )
    return scores


def _decide_one(
    m: LineMatch,
    nlines: list[NormalisedLine],
    scores: dict[int, float],
    po: PurchaseOrder,
    base: DecideContext,
) -> LineDecision:
    nl = nlines[m.confirmation_index] if m.confirmation_index is not None else None
    po_line = next((p for p in po.lines if p.line_no == m.po_line_no), None)
    confidence = scores[m.confirmation_index] if m.confirmation_index is not None else 0.0
    return decide_line(nl, po_line, m, base.model_copy(update={"confidence": confidence}), po)


def _stage_decide(
    case: _Case,
    po: PurchaseOrder,
    matches: list[LineMatch],
    nlines: list[NormalisedLine],
    scores: dict[int, float],
    base: DecideContext,
) -> DocumentDecision:
    started = time.perf_counter()
    decisions = [_decide_one(m, nlines, scores, po, base) for m in matches]
    decision = decide_document(case.doc.doc_id, po, decisions)
    routes = Counter(d.route for d in decisions)
    parts = [f"{routes[r]} {_ROUTE_TEXT[r]}" for r in Route if routes[r]]
    case.trace.record(
        "decide",
        "ok",
        f"{_count(len(decisions), 'item')}: {', '.join(parts)}",
        started,
        lines=[
            {
                "po_line_no": d.po_line_no,
                "route": d.route.value,
                "reasons": d.reasons,
                "exceptions": [x.value for x in d.exceptions],
            }
            for d in decisions
        ],
    )
    return decision


def _judge(
    case: _Case,
    po: PurchaseOrder,
    primary: ConfirmationExtract,
    agreement: list[float] | None,
) -> CaseRun:
    """Stages 4 to 8 for a document with a known PO and at least one line."""
    ctx = case.ctx
    nlines = _normalise(case.doc, po, primary, ctx, case.trace)
    matches = _stage_match(case, po, nlines)
    base = DecideContext(
        cfg=ctx.cfg,
        confidence=1.0,
        second_pass_missing=agreement is None and _expects_two_passes(ctx),
        profile=ctx.profiles.get(po.supplier_id),
        po_date=po.po_date,
        earlier=_earlier(ctx, po, case.doc),
        material_price_pct=ctx.material_price_pct,
    )
    scores = _stage_confidence(case, matches, nlines, agreement, po, base)
    decision = _stage_decide(case, po, matches, nlines, scores, base)
    draft, checks = _draft(decision, po, ctx, case.trace)
    decision = decision.model_copy(update={"supplier_email_draft": draft})
    return case.result(decision, "not needed", po, primary, nlines, matches, checks)


def _expects_two_passes(ctx: RunContext) -> bool:
    """The model extractor is configured for two passes; the offline rule extractor reads once."""
    return isinstance(ctx.extractor, LLMExtractor) and len(ctx.extractor.models) >= 2


def _draft(
    decision: DocumentDecision, po: PurchaseOrder, ctx: RunContext, trace: _Trace
) -> tuple[str | None, dict[str, bool]]:
    """Stage 8: only when some line asks the supplier."""
    if not any(d.route is Route.ASK_SUPPLIER for d in decision.line_decisions):
        return None, {}
    started = time.perf_counter()
    supplier = next((s for s in ctx.master.suppliers if s.supplier_id == po.supplier_id), None)
    if supplier is None:
        trace.record("draft", "warn", "No email drafted: the supplier is not known", started)
        return None, {}
    text, checks = draft_email(decision, po, supplier, ctx.client, ctx.cfg)
    passed = all(checks.values())
    trace.record(
        "draft",
        "ok" if passed else "warn",
        f"Email to the supplier drafted in {_LANGUAGE.get(supplier.language, supplier.language)}"
        f"{' and checked' if passed else '; a check failed, read it before sending'}",
        started,
        checks=checks,
        model_available=ctx.client is not None,
    )
    return text, checks
