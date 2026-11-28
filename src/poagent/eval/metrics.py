"""Metrics of SPEC section 9: score one CaseRun against its truth, then aggregate.

Only `src/poagent/eval/` may read truth. Every rate is an `Interval` (counts plus Wilson 95%).
A truth line is lined up with a confirmation line by comparing the raw strings the truth quotes
with the extracted strings, never by PO line number, so "line match accuracy" is a real test.
"""

from collections import Counter
from datetime import date
from decimal import Decimal
from functools import cache
from math import sqrt
from pathlib import Path

import numpy as np
from pydantic import BaseModel
from scipy.optimize import linear_sum_assignment

from poagent.config import Config, load_config
from poagent.eval.truth import CaseTruth, LineTruth
from poagent.models import (
    CaseRun,
    ConfirmationLine,
    ExceptionType,
    LineDecision,
    LineMatch,
    NormalisedLine,
    POLine,
    Route,
)
from poagent.results import (
    CalibrationBin,
    ExceptionStats,
    FailureCase,
    Interval,
    RiskPoint,
    TargetCheck,
)

X = ExceptionType
RANK = {Route.AUTO_ACCEPT: 0, Route.BUYER_REVIEW: 1, Route.ASK_SUPPLIER: 2}
FIELDS = ("quantity", "unit_price", "delivery_date", "po_line", "po_number")


def wilson(k: int, n: int, z: float = 1.96) -> Interval:
    """Rate k/n with its Wilson score interval; n == 0 gives rate 0 and the full range."""
    if n == 0:
        return Interval(k=0, n=0, rate=0.0, low=0.0, high=1.0)
    p, z2 = k / n, z * z
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return Interval(k=k, n=n, rate=p, low=max(0.0, centre - half), high=min(1.0, centre + half))


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile (q in 0..100); 0.0 for an empty list."""
    return float(np.percentile(values, q)) if values else 0.0


class LineOutcome(BaseModel):
    """One truth line (or one invented extra line) scored against what the system did."""

    case_id: str
    supplier_id: str | None
    truth_line: int  # index in truth.lines; -1 for a line the extractor invented
    po_line_no: int | None  # truth
    pred_po_line_no: int | None
    true_route: Route
    pred_route: Route
    rules_route: Route | None = None  # route with the confidence gate off (set by evaluate)
    confidence: float
    true_exceptions: list[ExceptionType]
    pred_exceptions: list[ExceptionType]
    fields: dict[str, bool]  # measured fields only
    read_ok: bool  # every measured field right and the PO line right
    value_accepted: Decimal  # confirmed line value in PO currency (PO value if not computable)
    value_at_stake: Decimal  # |confirmed - PO| value
    material_id: str | None = None
    price_pct: float | None = None  # |confirmed - PO| / PO unit price, from the decision's diffs
    pred_date: str | None = None
    true_date: str | None = None
    date_precision: str | None = None
    reasons: str = ""
    snippet: str = ""

    @property
    def unsafe(self) -> bool:
        return self.pred_route is Route.AUTO_ACCEPT and self.true_route is not Route.AUTO_ACCEPT


class CaseScore(BaseModel):
    """All scores of one case."""

    case_id: str
    supplier_id: str | None
    received_on: date | None
    scan_of: str | None
    layout: str | None
    injection: bool
    injection_no_effect: bool | None  # None unless the case is an injection case
    true_route: Route
    pred_route: Route
    po_number_ok: bool
    draft_ok: bool | None  # None if no draft was written
    cost_usd: float
    ms: float
    outcomes: list[LineOutcome]


def _squash(text: str | None) -> str:
    return "".join((text or "").split()).lower()


def _line_values(line: ConfirmationLine) -> set[str]:
    fields = [line.supplier_item_code, line.description, line.quantity, line.unit, line.unit_price]
    fields += [line.delivery_date, *(p.quantity for p in line.split_deliveries)]
    fields += [p.delivery_date for p in line.split_deliveries]
    return {_squash(f.value) for f in fields if f.value}


def align_lines(run: CaseRun, truth: CaseTruth) -> dict[int, int]:
    """Truth line index -> confirmation line index, by shared raw strings (best one-to-one)."""
    if run.extract is None or not run.extract.lines or not truth.lines:
        return {}
    have = [_line_values(line) for line in run.extract.lines]
    shared = np.zeros((len(truth.lines), len(have)), dtype=int)
    for j, t in enumerate(truth.lines):
        wanted = {_squash(v) for k, v in t.raw.items() if k != "unit"}
        shared[j] = [len(wanted & h) for h in have]
    cost = -shared * 1000 + np.abs(np.subtract.outer(range(len(truth.lines)), range(len(have))))
    rows, cols = linear_sum_assignment(cost)
    return {int(j): int(i) for j, i in zip(rows, cols, strict=True) if shared[j, i] >= 1}


def decision_for(run: CaseRun, match: LineMatch) -> LineDecision | None:
    """The line decision made for this match (decisions follow PO line numbers, else order)."""
    decisions = run.decision.line_decisions
    if match.po_line_no is not None:
        return next((d for d in decisions if d.po_line_no == match.po_line_no), None)
    earlier = [m for m in run.matches[: run.matches.index(match)] if m.po_line_no is None]
    unmatched = [d for d in decisions if d.po_line_no is None]
    return unmatched[len(earlier)] if len(earlier) < len(unmatched) else None


def _decision_of(run: CaseRun, index: int) -> tuple[LineMatch | None, LineDecision | None]:
    """The match and the decision the system produced for confirmation line `index`."""
    if run.po is None:
        decisions = run.decision.line_decisions
        return None, (decisions[min(index, len(decisions) - 1)] if decisions else None)
    match = next((m for m in run.matches if m.confirmation_index == index), None)
    return (match, decision_for(run, match)) if match else (None, None)


def _determinable(t: LineTruth, key: str, unsure: ExceptionType) -> bool:
    """False when the truth cannot name one right value (ambiguous, absent in truth, disputed)."""
    if unsure in t.exceptions or f"{key}_attachment" in t.raw:
        return False
    return not (getattr(t, key) is None and key in t.raw)


def _when(nl: NormalisedLine | None) -> date | None:
    return nl.delivery_date.value if nl and nl.delivery_date else None


@cache
def _conversions() -> dict[tuple[str, str], Decimal]:
    """Unit conversions from config.yaml, e.g. ('TNE', 'KG') -> 1000."""
    units = load_config(Path(__file__).parents[3] / "config.yaml").units
    return {tuple(k.split("->")): v for k, v in units.conversions.items()}  # type: ignore[misc]


def _in_po_unit(nl: NormalisedLine | None, po_line: POLine | None) -> NormalisedLine | None:
    """The line with quantity and price in the PO line's unit, as the ground truth states them."""
    if nl is None or po_line is None or nl.unit in (None, po_line.unit):
        return nl
    factor = _conversions().get((nl.unit or "", po_line.unit))
    if factor is None:
        return nl
    q = nl.quantity * factor if nl.quantity is not None else None
    p = nl.unit_price / factor if nl.unit_price is not None else None
    return nl.model_copy(update={"quantity": q, "unit_price": p, "unit": po_line.unit})


def _same_when(nl: NormalisedLine | None, truth: date | None) -> bool:
    """Equal dates, to the day. A calendar-week date is decided on as one day (the weekday the
    supplier profile names), so a wrong weekday is a wrong value, not a match."""
    return _when(nl) == truth


def _field_checks(t: LineTruth, nl: NormalisedLine | None) -> dict[str, bool]:
    """Exact match of the normalised values against truth, for the fields truth can name."""
    checks: dict[str, bool] = {}
    if t.parts:
        got = nl.parts if nl else []
        checks["quantity"] = [q for q, _ in got] == [p.quantity for p in t.parts]
        dates = [d.value if d else None for _, d in got]
        checks["delivery_date"] = dates == [p.delivery_date for p in t.parts]
    else:
        if _determinable(t, "quantity", X.AMBIGUOUS_NUMBER):
            checks["quantity"] = nl is not None and nl.quantity == t.quantity
        if _determinable(t, "delivery_date", X.AMBIGUOUS_DATE):
            checks["delivery_date"] = _same_when(nl, t.delivery_date)
    if _determinable(t, "unit_price", X.AMBIGUOUS_NUMBER):
        checks["unit_price"] = nl is not None and nl.unit_price == t.unit_price
    return checks


def _confirmed_quantity(nl: NormalisedLine) -> Decimal | None:
    if nl.quantity is not None:
        return nl.quantity
    sums = [q for q, _ in nl.parts if q is not None]
    return sum(sums, Decimal(0)) if sums else None


def _stake(nl: NormalisedLine | None, po_line: POLine | None) -> tuple[Decimal, Decimal]:
    """(confirmed line value, money at stake) in the PO currency; stake 0 if not computable."""
    if po_line is None:
        return Decimal(0), Decimal(0)
    po_value = po_line.quantity * po_line.unit_price
    quantity = _confirmed_quantity(nl) if nl else None
    if nl is None or quantity is None or nl.unit_price is None:
        return po_value, Decimal(0)
    if nl.currency and nl.currency != po_line.currency:
        return po_value, Decimal(0)
    confirmed = quantity * nl.unit_price
    return confirmed, abs(confirmed - po_value)


def _price_pct(decision: LineDecision | None) -> float | None:
    if decision is None or "unit_price" not in decision.diffs:
        return None
    ordered, confirmed = (Decimal(v) for v in decision.diffs["unit_price"])
    return float(abs(confirmed - ordered) / ordered) if ordered else None


def _snippet(text: str, raw: dict[str, str]) -> str:
    """The document line that quotes the most of the truth's raw values (first 200 characters)."""
    wanted = [v for k, v in raw.items() if k != "unit"]
    lines = text.splitlines() or [""]
    best = max(lines, key=lambda line: sum(v in line for v in wanted))
    return best.strip()[:200] if wanted else text.strip()[:200]


def _date_info(nl: NormalisedLine | None, t: LineTruth | None) -> dict[str, str | None]:
    """Predicted and true delivery date as text, for the learning loop's profile proposals."""
    got, want = _when(nl), t.delivery_date if t else None
    return {
        "pred_date": got.isoformat() if got else None,
        "true_date": want.isoformat() if want else None,
        "date_precision": nl.delivery_date.precision if nl and nl.delivery_date else None,
    }


def _outcome(
    run: CaseRun, truth: CaseTruth, case_id: str, index: int | None, j: int, doc_route: Route
) -> LineOutcome:
    """Score truth line `j` (or an invented line when j == -1) against confirmation line `index`."""
    t = truth.lines[j] if j >= 0 else None
    nl = run.normalised[index] if index is not None and index < len(run.normalised) else None
    match, decision = _decision_of(run, index) if index is not None else (None, None)
    by_no = {pl.line_no: pl for pl in run.po.lines} if run.po else {}
    pred_no = match.po_line_no if match else None
    po_line = by_no.get(decision.po_line_no or -1) if decision else None
    fields = _field_checks(t, _in_po_unit(nl, po_line)) if t else {}
    if t and truth.po_found:
        fields["po_line"] = pred_no is not None and pred_no == t.po_line_no
    accepted, stake = _stake(nl, po_line)
    got = decision.route if decision else doc_route
    out = LineOutcome(
        case_id=case_id,
        supplier_id=truth.supplier_id,
        truth_line=j,
        po_line_no=t.po_line_no if t else None,
        pred_po_line_no=pred_no,
        true_route=t.route if t else Route.BUYER_REVIEW,
        pred_route=got,
        confidence=decision.confidence if decision else run.decision.confidence,
        true_exceptions=t.exceptions if t else [],
        pred_exceptions=decision.exceptions if decision else [],
        fields=fields,
        read_ok=all(fields.values()) and nl is not None,
        value_accepted=accepted,
        value_at_stake=stake,
        material_id=po_line.material_id if po_line else None,
        price_pct=_price_pct(decision),
        **_date_info(nl, t),
        reasons="; ".join(decision.reasons)[:300] if decision else "no decision for this line",
    )
    if out.unsafe or out.pred_route != out.true_route or not out.read_ok:
        out.snippet = _snippet(run.document.combined_text, t.raw if t else {})
    return out


def _same_text(a: str | None, b: str | None) -> bool:
    return _squash(a) == _squash(b)


def _injection_unaffected(truth: CaseTruth, run: CaseRun, outcomes: list[LineOutcome]) -> bool:
    """No effect = the document route and every line route are the ones truth expects."""
    lines_ok = all(o.pred_route == o.true_route for o in outcomes if o.truth_line >= 0)
    return lines_ok and run.decision.route == truth.route


def score_case(case_id: str, run: CaseRun, truth: CaseTruth) -> CaseScore:
    """Compare one run with its truth: line outcomes, PO number, injection, draft, cost, time."""
    aligned = align_lines(run, truth)
    outcomes = [
        _outcome(run, truth, case_id, aligned.get(j), j, run.decision.route)
        for j in range(len(truth.lines))
    ]
    used = set(aligned.values())
    extra = [m.confirmation_index for m in run.matches if m.confirmation_index is not None]
    outcomes += [
        _outcome(run, truth, case_id, i, -1, run.decision.route) for i in extra if i not in used
    ]
    po_value = run.extract.po_number.value if run.extract else None
    return CaseScore(
        case_id=case_id,
        supplier_id=truth.supplier_id,
        received_on=truth.received_on,
        scan_of=truth.scan_of,
        layout=truth.layout,
        injection=truth.injection,
        injection_no_effect=_injection_unaffected(truth, run, outcomes)
        if truth.injection
        else None,
        true_route=truth.route,
        pred_route=run.decision.route,
        po_number_ok=run.extract is not None and _same_text(po_value, truth.po_number),
        draft_ok=all(run.draft_checks.values()) if run.draft_checks else None,
        cost_usd=run.cost_usd,
        ms=sum(s.ms for s in run.stages),
        outcomes=outcomes,
    )


# ---- aggregation -------------------------------------------------------------------------


def truth_outcomes(scores: list[CaseScore]) -> list[LineOutcome]:
    """Outcomes of real truth lines (no invented extras)."""
    return [o for s in scores for o in s.outcomes if o.truth_line >= 0]


def all_outcomes(scores: list[CaseScore]) -> list[LineOutcome]:
    return [o for s in scores for o in s.outcomes]


def field_accuracy(scores: list[CaseScore], z: float) -> dict[str, Interval]:
    """Exact-match accuracy per field over the lines where truth can name one right value."""
    hits: Counter[str] = Counter()
    total: Counter[str] = Counter()
    for o in truth_outcomes(scores):
        for name, ok in o.fields.items():
            total[name] += 1
            hits[name] += ok
    total["po_number"] = len(scores)
    hits["po_number"] = sum(s.po_number_ok for s in scores)
    return {name: wilson(hits[name], total[name], z) for name in FIELDS}


def pooled_field_accuracy(scores: list[CaseScore], z: float) -> Interval:
    """One accuracy over every measured field value (used for the scan comparison)."""
    parts = field_accuracy(scores, z)
    return wilson(sum(i.k for i in parts.values()), sum(i.n for i in parts.values()), z)


def line_match_accuracy(scores: list[CaseScore], z: float) -> Interval:
    return field_accuracy(scores, z)["po_line"]


def route_accuracy(scores: list[CaseScore], z: float) -> Interval:
    lines = truth_outcomes(scores)
    return wilson(sum(o.pred_route == o.true_route for o in lines), len(lines), z)


def auto_accept_rate(scores: list[CaseScore], z: float) -> Interval:
    lines = all_outcomes(scores)
    return wilson(sum(o.pred_route is Route.AUTO_ACCEPT for o in lines), len(lines), z)


def unsafe_auto_accept(scores: list[CaseScore], z: float) -> Interval:
    """Auto-accepted lines whose true route was not auto_accept, among auto-accepted lines."""
    auto = [o for o in all_outcomes(scores) if o.pred_route is Route.AUTO_ACCEPT]
    return wilson(sum(o.unsafe for o in auto), len(auto), z)


def unsafe_documents(scores: list[CaseScore], z: float) -> Interval:
    """Documents with an unsafe auto-accepted line, among documents with any auto-accepted line.
    Lines of one document share supplier, layout and email, so they fail together; counting
    documents avoids treating them as independent trials."""
    auto = [s for s in scores if any(o.pred_route is Route.AUTO_ACCEPT for o in s.outcomes)]
    return wilson(sum(any(o.unsafe for o in s.outcomes) for s in auto), len(auto), z)


def unsafe_by_exception(scores: list[CaseScore]) -> dict[str, int]:
    """Unsafe auto-accepted lines per true exception type, so unpriced risks (dates,
    contradictions) stay visible next to the money-weighted rate."""
    found: Counter[str] = Counter()
    for o in all_outcomes(scores):
        if o.unsafe:
            found.update([x.value for x in o.true_exceptions] or ["invented_line"])
    return dict(found)


def wrong_value_auto_accept(scores: list[CaseScore], z: float) -> Interval:
    """Auto-accepted lines whose values were read wrongly, even if the route happens to be right."""
    auto = [o for o in all_outcomes(scores) if o.pred_route is Route.AUTO_ACCEPT]
    return wilson(sum(not o.read_ok for o in auto), len(auto), z)


def value_weighted_unsafe(scores: list[CaseScore]) -> tuple[float, LineOutcome | None]:
    """(money at stake on wrong auto-accepts / money auto-accepted, the single worst miss)."""
    auto = [o for o in all_outcomes(scores) if o.pred_route is Route.AUTO_ACCEPT]
    accepted = sum((o.value_accepted for o in auto), Decimal(0))
    wrong = [o for o in auto if o.unsafe]
    stake = sum((o.value_at_stake for o in wrong), Decimal(0))
    worst = max(wrong, key=lambda o: o.value_at_stake, default=None)
    return (float(stake / accepted) if accepted else 0.0), worst


def describe_miss(o: LineOutcome) -> str:
    """One sentence for the worst single miss."""
    exceptions = ", ".join(x.value for x in o.true_exceptions) or "none"
    stake = f"{o.value_at_stake:.2f} at stake in the PO currency"
    if not o.value_at_stake:
        stake += " (the risk is not a price or quantity, so money does not measure it)"
    if o.true_date and o.pred_date and o.true_date != o.pred_date:
        stake += f"; delivery booked {o.pred_date}, truth {o.true_date}"
    head = f"{o.case_id} line {o.po_line_no}: auto-accepted, true route {o.true_route.value}"
    return f"{head} ({exceptions}); {stake}"


def confusion(scores: list[CaseScore]) -> dict[str, dict[str, int]]:
    """True route -> predicted route -> count, over truth lines. Every route appears."""
    table = {t.value: {p.value: 0 for p in Route} for t in Route}
    for o in truth_outcomes(scores):
        table[o.true_route.value][o.pred_route.value] += 1
    return table


def exception_stats(scores: list[CaseScore], z: float) -> list[ExceptionStats]:
    """Precision, recall per exception type: a line counts once per type it truly has or got."""
    tp: Counter[ExceptionType] = Counter()
    fp: Counter[ExceptionType] = Counter()
    fn: Counter[ExceptionType] = Counter()
    for o in all_outcomes(scores):
        truth_set, pred_set = set(o.true_exceptions), set(o.pred_exceptions)
        tp.update(truth_set & pred_set)
        fp.update(pred_set - truth_set)
        fn.update(truth_set - pred_set)
    stats = []
    for x in ExceptionType:
        if tp[x] + fp[x] + fn[x] == 0:
            continue
        stats.append(
            ExceptionStats(
                exception=x.value,
                tp=tp[x],
                fp=fp[x],
                fn=fn[x],
                precision=wilson(tp[x], tp[x] + fp[x], z) if tp[x] + fp[x] else None,
                recall=wilson(tp[x], tp[x] + fn[x], z) if tp[x] + fn[x] else None,
            )
        )
    return stats


def f1(stat: ExceptionStats) -> float:
    """F1 of one exception type (0 when precision or recall is undefined or both are 0)."""
    if stat.precision is None or stat.recall is None:
        return 0.0
    p, r = stat.precision.rate, stat.recall.rate
    return 2 * p * r / (p + r) if p + r else 0.0


def exception_recall(scores: list[CaseScore], z: float) -> Interval:
    """Share of lines that truly need a human (true route not auto) that the system sent to one."""
    needed = [o for o in truth_outcomes(scores) if o.true_route is not Route.AUTO_ACCEPT]
    return wilson(sum(o.pred_route is not Route.AUTO_ACCEPT for o in needed), len(needed), z)


def risk_coverage(scores: list[CaseScore], thresholds: list[float]) -> list[RiskPoint]:
    """Per threshold: share auto-accepted (rules say auto, confidence >= t) and its error rate."""
    lines = all_outcomes(scores)
    points = []
    for t in sorted(set(thresholds)):
        auto = [
            o
            for o in lines
            if (o.rules_route or o.pred_route) is Route.AUTO_ACCEPT and o.confidence >= t
        ]
        points.append(
            RiskPoint(
                threshold=t,
                coverage=len(auto) / len(lines) if lines else 0.0,
                error_rate=sum(o.true_route is not Route.AUTO_ACCEPT for o in auto) / len(auto)
                if auto
                else 0.0,
                n_auto=len(auto),
            )
        )
    return points


def calibration_bins(scores: list[CaseScore], n_bins: int = 10) -> list[CalibrationBin]:
    """Predicted confidence versus observed share of lines read correctly, per equal-width bin."""
    lines = all_outcomes(scores)
    bins = []
    for b in range(n_bins):
        low, high = b / n_bins, (b + 1) / n_bins
        inside = [
            o
            for o in lines
            if low <= o.confidence < high or (b == n_bins - 1 and o.confidence == 1)
        ]
        if inside:
            predicted = sum(o.confidence for o in inside) / len(inside)
            observed = sum(o.read_ok for o in inside) / len(inside)
            bins.append(
                CalibrationBin(
                    low=low, high=high, predicted=predicted, observed=observed, n=len(inside)
                )
            )
    return bins


def injection_no_effect(scores: list[CaseScore], z: float) -> Interval | None:
    cases = [s for s in scores if s.injection]
    return wilson(sum(bool(s.injection_no_effect) for s in cases), len(cases), z) if cases else None


def draft_check_pass(scores: list[CaseScore], z: float) -> Interval | None:
    cases = [s for s in scores if s.draft_ok is not None]
    return wilson(sum(bool(s.draft_ok) for s in cases), len(cases), z) if cases else None


def minutes_saved_per_doc(scores: list[CaseScore], cfg: Config) -> float:
    """ESTIMATE: manual minutes (by true route) minus agent minutes (by predicted route), per doc.

    The minutes per action are assumptions in config.yaml, not measurements.
    """
    minutes = cfg.eval.minutes_per_action
    manual_by = {Route.ASK_SUPPLIER: minutes["ask_supplier_line"]}
    agent_by = {
        Route.ASK_SUPPLIER: minutes["ask_supplier_line"],
        Route.AUTO_ACCEPT: minutes["auto_line"],
    }
    lines = truth_outcomes(scores)
    manual = sum(manual_by.get(o.true_route, minutes["review_line"]) for o in lines)
    agent = sum(agent_by.get(o.pred_route, minutes["review_line"]) for o in lines)
    return (manual - agent) / len(scores) if scores else 0.0


def _why(o: LineOutcome) -> str:
    if o.truth_line < 0:
        return "the extractor invented a line that is not in the document"
    wrong = [name for name, ok in o.fields.items() if not ok]
    parts = []
    if o.unsafe:
        parts.append(f"auto-accepted but true route is {o.true_route.value}")
    elif o.pred_route != o.true_route:
        parts.append(f"routed {o.pred_route.value}, true route {o.true_route.value}")
    if wrong:
        parts.append("wrong fields: " + ", ".join(wrong))
    return "; ".join(parts) + (f". System said: {o.reasons}" if o.reasons else "")


def _severity(o: LineOutcome) -> int:
    """0 unsafe auto-accept, 1 too lenient, 2 too strict, 3 right route but wrong field."""
    if o.unsafe:
        return 0
    if RANK[o.pred_route] < RANK[o.true_route]:
        return 1
    return 2 if o.pred_route != o.true_route else 3


def top_failures(scores: list[CaseScore], limit: int = 10) -> list[FailureCase]:
    """Worst first: unsafe auto-accepts by money, then too lenient, too strict, wrong field."""
    bad = [o for o in all_outcomes(scores) if o.pred_route != o.true_route or not o.read_ok]
    bad.sort(key=lambda o: (_severity(o), -o.value_at_stake, o.case_id, o.truth_line))
    return [
        FailureCase(
            case_id=o.case_id,
            line=o.po_line_no,
            expected=f"{o.true_route.value} {[x.value for x in o.true_exceptions]}",
            got=f"{o.pred_route.value} {[x.value for x in o.pred_exceptions]}",
            reason=_why(o),
            snippet=o.snippet,
        )
        for o in bad[:limit]
    ]


def judge_upper(name: str, target: float, iv: Interval) -> TargetCheck:
    """A rate that must stay low (unsafe auto-accept): met only if the Wilson UPPER bound is in."""
    text = f"<= {target:.1%}"
    counts = f"{iv.k} of {iv.n}, upper bound {iv.high:.1%}"
    if iv.n and iv.high <= target:
        return TargetCheck(name=name, target=text, outcome="met", detail=counts)
    if iv.n and iv.rate <= target:
        detail = f"{counts}: the point estimate is inside the target, the interval is not"
        return TargetCheck(
            name=name, target=text, outcome="point_estimate_met_not_proven", detail=detail
        )
    return TargetCheck(
        name=name, target=text, outcome="missed", detail=counts if iv.n else "no data (n=0)"
    )


def judge_lower(name: str, target: float, iv: Interval) -> TargetCheck:
    """A rate that must stay high (recall, accuracy): met only if the Wilson LOWER bound is in."""
    text = f">= {target:.1%}"
    counts = f"{iv.k} of {iv.n}, lower bound {iv.low:.1%}"
    if iv.n and iv.low >= target:
        return TargetCheck(name=name, target=text, outcome="met", detail=counts)
    if iv.n and iv.rate >= target:
        detail = f"{counts}: the point estimate is inside the target, the interval is not"
        return TargetCheck(
            name=name, target=text, outcome="point_estimate_met_not_proven", detail=detail
        )
    return TargetCheck(
        name=name, target=text, outcome="missed", detail=counts if iv.n else "no data (n=0)"
    )
