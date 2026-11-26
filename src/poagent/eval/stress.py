"""Stress test: damage the extraction on purpose and measure what each safeguard buys.

For each fault rate the pipeline runs once with a `FaultyExtractor` (two independently damaged
passes). The five configurations are decided again from that one run (stage 6 only, like
`baselines.rederive_run`, but with per-line confidence, pass agreement and the earlier
confirmations, which `rederive_run` leaves out). A check inside every rate compares the re-decided
full system with the real run, so a drift between the two is reported, not hidden.
"""

import importlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import structlog

from poagent.confidence import CalibrationTable, line_confidence
from poagent.config import Config
from poagent.decide import DecideContext, decide_document, decide_line, near_tolerance
from poagent.erp_mock import ErpMock
from poagent.eval import metrics as m
from poagent.eval.faults import FAULT_KINDS, Fault, FaultyExtractor
from poagent.eval.run import case_dirs, static_profiles
from poagent.eval.stress_schema import ConfigRow, RateRow, StressResult
from poagent.eval.truth import CaseTruth, load_truth
from poagent.extract import agreement_by_line
from poagent.models import (
    CaseRun,
    ConfidenceSignals,
    ConfirmationExtract,
    ConfirmationRecord,
    ExceptionType,
    LineDecision,
    LineMatch,
    PurchaseOrder,
    Route,
    SupplierProfile,
)
from poagent.results import Interval
from poagent.synth.master import load_master

log = structlog.get_logger()
SEED = 1
AUTO = Route.AUTO_ACCEPT
Key = tuple[str, int | None]  # (case id, confirmation line index)


@dataclass(frozen=True)
class Variant:
    """Which safeguards a configuration keeps."""

    gate: bool = True  # confidence from signals (False: forced to 1.0)
    evidence: bool = True  # an unverified quote counts (False: assumed verified)
    two_passes: bool = True  # pass agreement is a confidence signal
    naive: bool = False  # auto-accept only when MATCH is the only finding


FULL, NO_GATE, NO_EVIDENCE, SINGLE, NAIVE = (
    "full system",
    "no confidence gate",
    "no evidence verification",
    "single pass",
    "naive",
)
VARIANTS = {
    FULL: Variant(),
    NO_GATE: Variant(gate=False),
    NO_EVIDENCE: Variant(evidence=False),
    SINGLE: Variant(two_passes=False),
    NAIVE: Variant(gate=False, evidence=False, two_passes=False, naive=True),
}
_SLIPPED = ("lines", "value_wrong", "passes_disagreed", "value_wrong_and_passes_disagreed")
RULES = Variant(gate=False, evidence=False)  # only the rules; used to attribute catches


@dataclass
class _Case:
    """One document of one stress run."""

    name: str
    run: CaseRun
    truth: CaseTruth
    earlier: dict[int, ConfirmationRecord]
    passes: list[ConfirmationExtract]
    faults: list[Fault]  # faults in pass A, the pass the decision rests on
    clean: ConfirmationExtract | None  # the fault-free extract, to line truth up with lines


@dataclass
class _Rate:
    cases: list[_Case]
    injected: Counter[str]  # faults by kind, both passes
    calibration: CalibrationTable | None
    extractor: str


@dataclass
class _Line:
    """One scored line plus what the stress test knows about it."""

    case: str
    index: int | None
    out: m.LineOutcome
    kinds: frozenset[str]  # fault kinds in this line (pass A)
    at_risk: bool  # corrupted, and the fault-free system auto-accepts it
    evidence_ok: bool
    agreement: float | None
    error: Decimal  # money wrongly accepted on this line

    @property
    def key(self) -> Key:
        return self.case, self.index

    @property
    def auto(self) -> bool:
        return self.out.pred_route is AUTO


def _earlier(history: list[ConfirmationRecord], run: CaseRun) -> dict[int, ConfirmationRecord]:
    """Mirrors the pipeline: the latest earlier confirmation per PO line, none from the future."""
    if run.po is None:
        return {}
    doc = run.document
    known = [
        r
        for r in history
        if r.po_number == run.po.po_number
        and r.doc_id != doc.doc_id
        and (doc.received_on is None or r.received_on <= doc.received_on)
    ]
    return {r.po_line_no: r for r in sorted(known, key=lambda r: r.received_on)}


def _collect(
    rate: float,
    split: str,
    cfg: Config,
    root: Path,
    profiles: dict[str, SupplierProfile],
    clean: dict[str, ConfirmationExtract | None],
) -> _Rate:
    """Run the pipeline over the split with the damaged extractor; keep what the analysis needs."""
    pipeline = importlib.import_module("poagent.pipeline")
    ctx = pipeline.build_context(cfg, profiles=profiles)
    faulty = FaultyExtractor(ctx.extractor, rate, SEED)
    ctx = ctx.model_copy(update={"extractor": faulty})
    history: list[ConfirmationRecord] = []
    erp, cases = ErpMock(), []
    for case in case_dirs(split, root):
        known = list(history)
        run: CaseRun = pipeline.run_case_dir(case, ctx.model_copy(update={"history": known}), root)
        truth = load_truth(case)
        if truth.scan_of is None:  # a scan twin repeats its clean case; it adds no history
            history.extend(erp.record_run(run, truth.received_on))
        faults = faulty.faults.get(run.case_id, [[], []])[0]
        passes = faulty.passes.get(run.case_id, [])
        cases.append(
            _Case(case.name, run, truth, _earlier(known, run), passes, faults, clean.get(case.name))
        )
    injected = Counter[str](
        f.kind for per_pass in faulty.faults.values() for p in per_pass for f in p
    )
    return _Rate(cases, injected, ctx.calibration, faulty.inner.name)


def _decide_match(
    match: LineMatch,
    run: CaseRun,
    po: PurchaseOrder,
    agreement: list[float] | None,
    variant: Variant,
    base: DecideContext,
    calibration: CalibrationTable | None,
) -> LineDecision:
    """Stage 6 for one match under a variant (the same call the pipeline makes)."""
    index = match.confirmation_index
    nl = run.normalised[index] if index is not None else None
    po_line = next((p for p in po.lines if p.line_no == match.po_line_no), None)
    if nl is not None and not variant.evidence:
        nl = nl.model_copy(update={"evidence_verified": True})
    level = 1.0 if nl is not None else 0.0  # a PO line nobody confirmed has no confidence
    if nl is not None and variant.gate:
        signals = ConfidenceSignals(
            all_verified=nl.evidence_verified,
            passes_agree=agreement[nl.index] if agreement is not None else None,
            match_method=match.method,
            match_score=match.score,
            flags=nl.flags,
            near_tolerance=near_tolerance(nl, po_line, base) if po_line else False,
        )
        level = line_confidence(signals, calibration)
    decision = decide_line(nl, po_line, match, base.model_copy(update={"confidence": level}), po)
    if variant.naive:
        route = AUTO if decision.exceptions == [ExceptionType.MATCH] else Route.BUYER_REVIEW
        decision = decision.model_copy(update={"route": route})
    return decision


def _redecide(
    c: _Case,
    variant: Variant,
    cfg: Config,
    profiles: dict[str, SupplierProfile],
    calibration: CalibrationTable | None,
) -> CaseRun:
    """The run's lines decided again under a variant; extraction is not repeated."""
    po = c.run.po
    if po is None:
        return c.run
    agreement = agreement_by_line(c.passes) if variant.two_passes else None
    base = DecideContext(
        cfg=cfg,
        confidence=1.0,
        profile=profiles.get(po.supplier_id),
        po_date=po.po_date,
        earlier=c.earlier,
    )
    decisions = [
        _decide_match(mt, c.run, po, agreement, variant, base, calibration) for mt in c.run.matches
    ]
    draft = c.run.decision.supplier_email_draft
    document = decide_document(c.run.decision.doc_id, po, decisions, supplier_draft=draft)
    return c.run.model_copy(update={"decision": document})


def _error(o: m.LineOutcome, truth: CaseTruth) -> Decimal:
    """Money wrongly accepted on one line: the PO deviation if unsafe, the value error if wrong."""
    error = o.value_at_stake if o.unsafe else Decimal(0)
    t = truth.lines[o.truth_line] if o.truth_line >= 0 else None
    if o.read_ok or t is None or t.quantity is None or t.unit_price is None:
        return error
    return max(error, abs(o.value_accepted - t.quantity * t.unit_price))


def _score(c: _Case, run: CaseRun, clean_auto: set[Key]) -> list[_Line]:
    """Score a run against truth, lining lines up on the fault-free extract (see NOTES_F)."""
    aligned_run = run.model_copy(update={"extract": c.clean or run.extract})
    score = m.score_case(c.name, aligned_run, c.truth)
    aligned = m.align_lines(aligned_run, c.truth)
    used = set(aligned.values())
    index = [aligned.get(j) for j in range(len(c.truth.lines))]
    index += [
        x.confirmation_index
        for x in run.matches
        if x.confirmation_index is not None and x.confirmation_index not in used
    ]
    agreement = agreement_by_line(c.passes)
    lines = []
    for i, o in zip(index, score.outcomes, strict=True):
        nl = run.normalised[i] if i is not None and i < len(run.normalised) else None
        kinds = frozenset(f.kind for f in c.faults if f.line == i)
        lines.append(
            _Line(
                case=c.name,
                index=i,
                out=o,
                kinds=kinds,
                at_risk=bool(kinds) and (c.name, i) in clean_auto,
                evidence_ok=nl.evidence_verified if nl else True,
                agreement=agreement[i] if agreement is not None and i is not None else None,
                error=_error(o, c.truth),
            )
        )
    return lines


def _row(name: str, lines: list[_Line], z: float) -> ConfigRow:
    """The metrics of one configuration at one rate."""
    auto = [x for x in lines if x.auto]
    risk = [x for x in lines if x.at_risk]

    def share(hit: Callable[[_Line], bool]) -> Interval:
        return m.wilson(sum(hit(x) for x in auto), len(auto), z)

    def caught(of: list[_Line]) -> Interval:
        return m.wilson(sum(not x.auto for x in of), len(of), z)

    wrong = [x for x in auto if x.out.unsafe or not x.out.read_ok]
    worst = max(wrong, key=lambda x: x.error, default=None)
    accepted = sum((x.out.value_accepted for x in auto), Decimal(0))
    stake = sum((x.error for x in wrong), Decimal(0))
    return ConfigRow(
        config=name,
        auto_accept_rate=m.wilson(len(auto), len(lines), z),
        unsafe_route=share(lambda x: x.out.unsafe),
        wrong_value=share(lambda x: not x.out.read_ok),
        unsafe_any=m.wilson(len(wrong), len(auto), z),
        corrupted_caught=caught(risk),
        corrupted_wrong=m.wilson(sum(x in wrong for x in risk), len(risk), z),
        caught_by_kind={k: caught([x for x in risk if k in x.kinds]) for k in FAULT_KINDS},
        value_weighted_unsafe=float(stake / accepted) if accepted else 0.0,
        worst_miss=_describe(worst) if worst else None,
    )


def _describe(x: _Line) -> str:
    """One sentence for the worst single miss."""
    bad = [name for name, ok in x.out.fields.items() if not ok] or ["none"]
    return (
        f"{x.case} line {x.out.po_line_no}: auto-accepted, true route {x.out.true_route.value}, "
        f"wrong fields {bad}, faults {sorted(x.kinds) or 'none'}, {x.error:.2f} wrongly accepted"
    )


def _attribute(
    full: list[_Line], rules: dict[Key, _Line]
) -> tuple[Counter[str], Counter[str], Counter[str]]:
    """For at-risk corrupted lines: who stopped each one first, who fires, what slipped through."""
    first, fired, slipped = Counter[str](), Counter[str](), Counter[str]()
    for x in (x for x in full if x.at_risk):
        hits = {
            "rules": not rules[x.key].auto,
            "verification": not x.evidence_ok,
            "disagreement": x.agreement is not None and x.agreement < 1.0,
        }
        fired.update(name for name, hit in hits.items() if hit)
        if not x.auto:
            first[
                next((n for n, hit in hits.items() if hit), "confidence gate (other signals)")
            ] += 1
            continue
        wrong = not x.out.read_ok
        first["not caught: value wrong" if wrong else "not caught: value still right"] += 1
        slipped.update(
            [
                "lines",
                *(["value_wrong"] if wrong else []),
                *(["passes_disagreed"] if hits["disagreement"] else []),
            ]
        )
        slipped["value_wrong_and_passes_disagreed"] += wrong and hits["disagreement"]
    return first, fired, slipped


def _signature(run: CaseRun) -> list[tuple[int | None, Route, float]]:
    return [(d.po_line_no, d.route, round(d.confidence, 6)) for d in run.decision.line_decisions]


def _rate_row(
    rate: float,
    data: _Rate,
    clean_auto: set[Key],
    cfg: Config,
    profiles: dict[str, SupplierProfile],
) -> tuple[RateRow, list[_Line]]:
    """Score every configuration at one rate from the same runs."""
    lines: dict[str, list[_Line]] = {name: [] for name in VARIANTS}
    rules: dict[Key, _Line] = {}
    mismatches = 0
    for c in data.cases:
        redone = _redecide(c, VARIANTS[FULL], cfg, profiles, data.calibration)
        mismatches += _signature(redone) != _signature(c.run)
        for name, variant in VARIANTS.items():
            run = c.run if name == FULL else _redecide(c, variant, cfg, profiles, data.calibration)
            lines[name] += _score(c, run, clean_auto)
        only_rules = _redecide(c, RULES, cfg, profiles, data.calibration)
        rules.update({x.key: x for x in _score(c, only_rules, clean_auto)})
    z = cfg.eval.wilson_z
    first, fired, slipped = _attribute(lines[FULL], rules)
    row = RateRow(
        rate=rate,
        n_lines=len(lines[FULL]),
        faults_injected={k: data.injected.get(k, 0) for k in FAULT_KINDS},
        lines_corrupted=len({(c.name, f.line) for c in data.cases for f in c.faults}),
        lines_at_risk=sum(x.at_risk for x in lines[FULL]),
        configs=[_row(name, lines[name], z) for name in VARIANTS],
        catch_breakdown=dict(first),
        signals_fired=dict(fired),
        slipped={k: slipped[k] for k in _SLIPPED},
        reproduction_mismatches=mismatches,
    )
    return row, lines[FULL]


def stress(split: str, cfg: Config, root: Path, rates: list[float] | None = None) -> StressResult:
    """Run the split at each fault rate and score the five safeguard configurations."""
    profiles = static_profiles(load_master(root), cfg)
    wanted = sorted(set(cfg.eval.stress_rates if rates is None else rates))
    reference = _collect(0.0, split, cfg, root, profiles, {})  # always needed: it defines at-risk
    clean = {c.name: c.run.extract for c in reference.cases}
    rows: list[RateRow] = []
    clean_auto: set[Key] = set()
    for rate in sorted({0.0, *wanted}):
        data = reference if rate == 0.0 else _collect(rate, split, cfg, root, profiles, clean)
        row, full = _rate_row(rate, data, clean_auto, cfg, profiles)
        if rate == 0.0:
            clean_auto = {x.key for x in full if x.auto and x.index is not None}
        if rate in wanted:
            rows.append(row)
        log.info("stress rate done", rate=rate, corrupted=row.lines_corrupted)
    return StressResult(
        split=split,
        extractor=reference.extractor,
        n_docs=len(reference.cases),
        seed=SEED,
        rates=rows,
    )
