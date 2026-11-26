"""Baselines and ablations (SPEC section 9), re-derived from the same CaseRuns.

`rederive_run` repeats stage 6 (decide) on a finished run with a changed input: the confidence,
the evidence flag, the supplier profile or the per-material tolerance. Extraction is not re-run.
It relies on the pipeline calling `decide_line(nl, po_line, match, ctx, po)` once per match with
the line's confidence; the end-to-end check is in NOTES_D.md.
"""

from decimal import Decimal

from poagent.confidence import CalibrationTable, line_confidence
from poagent.config import Config
from poagent.decide import DecideContext, decide_document, decide_line, near_tolerance
from poagent.eval.metrics import (
    CaseScore,
    auto_accept_rate,
    decision_for,
    exception_recall,
    unsafe_auto_accept,
)
from poagent.models import (
    CaseRun,
    ConfidenceSignals,
    ExceptionType,
    LineDecision,
    LineMatch,
    NormalisedLine,
    POLine,
    Route,
    SupplierProfile,
)
from poagent.results import BaselineRow

FULL = "full system (two passes, evidence check, confidence gate)"
ONE_READ_ROW = "single-pass extraction (pass A only)"
NO_VERIFY = "no evidence verification (stage 3 off)"
RULES_ONLY = "rules-only route (confidence forced to 1.0)"
NAIVE = "naive: auto-accept every line that matches with no exception"


def _confidence(
    nl: NormalisedLine | None,
    pl: POLine | None,
    match: LineMatch,
    ctx: DecideContext,
    table: CalibrationTable | None,
) -> float:
    """Confidence as if the quotes had been verified (unverified evidence caps it at 0.6)."""
    signals = ConfidenceSignals(
        all_verified=True,
        passes_agree=None,
        match_method=match.method,
        match_score=match.score,
        flags=nl.flags if nl else [],
        near_tolerance=near_tolerance(nl, pl, ctx) if nl and pl else False,
    )
    return line_confidence(signals, table)


def rederive_run(
    run: CaseRun,
    cfg: Config,
    profile: SupplierProfile | None,
    *,
    confidence: float | None = None,
    assume_verified: bool = False,
    material_price_pct: dict[str, Decimal] | None = None,
    calibration: CalibrationTable | None = None,
) -> CaseRun:
    """Decide the run's lines again with a changed input; a run without a PO is returned as is."""
    po = run.po
    if po is None:
        return run
    by_no = {pl.line_no: pl for pl in po.lines}
    decisions: list[LineDecision] = []
    for match in run.matches:
        old = decision_for(run, match)
        nl = (
            run.normalised[match.confirmation_index]
            if match.confirmation_index is not None
            else None
        )
        pl = by_no.get(match.po_line_no or -1)
        level = old.confidence if old else run.decision.confidence
        ctx = DecideContext(
            cfg=cfg,
            confidence=level,
            profile=profile,
            po_date=po.po_date,
            material_price_pct=material_price_pct or {},
        )
        if assume_verified and nl is not None and not nl.evidence_verified:
            nl = nl.model_copy(update={"evidence_verified": True})
            ctx.confidence = _confidence(nl, pl, match, ctx, calibration)
        if confidence is not None:
            ctx.confidence = confidence
        decisions.append(decide_line(nl, pl, match, ctx, po))
    document = decide_document(
        run.decision.doc_id, po, decisions, supplier_draft=run.decision.supplier_email_draft
    )
    return run.model_copy(update={"decision": document})


def naive_run(run: CaseRun, cfg: Config, profile: SupplierProfile | None) -> CaseRun:
    """Auto-accept exactly the lines whose only finding is MATCH; every other line to review."""
    forced = rederive_run(run, cfg, profile, confidence=1.0, assume_verified=True)
    if forced.po is None:
        return forced
    lines = [
        d.model_copy(
            update={
                "route": Route.AUTO_ACCEPT
                if d.exceptions == [ExceptionType.MATCH]
                else Route.BUYER_REVIEW
            }
        )
        for d in forced.decision.line_decisions
    ]
    document = decide_document(
        forced.decision.doc_id,
        forced.po,
        lines,
        supplier_draft=forced.decision.supplier_email_draft,
    )
    return forced.model_copy(update={"decision": document})


def baseline_row(name: str, scores: list[CaseScore], z: float) -> BaselineRow:
    """The three baseline numbers for one variant, each with counts and a Wilson interval."""
    return BaselineRow(
        name=name,
        unsafe_auto_accept=unsafe_auto_accept(scores, z),
        auto_accept_rate=auto_accept_rate(scores, z),
        exception_recall=exception_recall(scores, z),
    )


def baseline_rows(
    full: list[CaseScore],
    variants: dict[str, list[CaseScore]],
    single_pass: list[CaseScore] | None,
    one_pass_extractor: bool,
    z: float,
) -> list[BaselineRow]:
    """Reference row plus the four baselines; single-pass is never faked (needs its own run)."""
    rows = [baseline_row(FULL, full, z)]
    if one_pass_extractor:
        rows.append(
            baseline_row(f"{ONE_READ_ROW}: same as full (this extractor has one pass)", full, z)
        )
    elif single_pass is not None:
        rows.append(baseline_row(ONE_READ_ROW, single_pass, z))
    else:
        rows.append(
            baseline_row(f"{ONE_READ_ROW}: not run (needs a separate extraction run)", [], z)
        )
    rows += [baseline_row(name, variants[name], z) for name in (NO_VERIFY, RULES_ONLY, NAIVE)]
    return rows
