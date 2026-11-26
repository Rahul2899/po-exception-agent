"""The learning replay (SPEC section 9): a time-ordered stream, a simulated buyer, a gated loop.

Every supplier starts in mode review. For each line the system makes a suggestion, the operator
simulator accepts or corrects it from truth, a trace is stored; each week the learning step
proposes promotions and profile changes and the gate decides. The replay is run at every operator
error rate in `cfg.eval.operator_error_rates`.

Shared-history protocol: `run_with(profiles)` builds a pipeline that reads the list passed as
`history` at call time (confirmations recorded so far). The replay owns that list: it clears it
at the start of each run, appends to it, and empties it while the gate replays the frozen sets.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from poagent.config import Config
from poagent.decide import mode_for
from poagent.erp_mock import ErpMock
from poagent.eval import metrics as m
from poagent.eval.baselines import rederive_run
from poagent.eval.operator_sim import OperatorAction, OperatorSim
from poagent.eval.run import PipelineFn, case_dirs, guard_test_run
from poagent.eval.truth import CaseTruth, load_truth
from poagent.learn import LearnState, UnsafeFn, demote, learn_week, tolerance_proposals
from poagent.models import (
    CaseRun,
    ConfirmationRecord,
    DecisionTrace,
    ExceptionType,
    PurchaseOrder,
    Route,
    SupplierProfile,
)
from poagent.monitor import TrailLine, health, layout_fingerprint
from poagent.results import (
    LearnEvent,
    ReplayResult,
    ToleranceProposal,
    WeekPoint,
)
from poagent.suggest import suggest
from poagent.synth.master import load_master
from poagent.traces import (
    CASE,
    DATE_KIND,
    FINAL_DATE,
    FORCED,
    LOCALE,
    MATERIAL,
    PRICE_PCT,
    ROUTE,
    SYSTEM_DATE,
    WEEK,
    TraceStore,
)

RunWith = Callable[[dict[str, SupplierProfile]], PipelineFn]
_DEMOTE_ON = ("edit_rate_jump", "layout_drift")  # alert rules that move a supplier back to review


@dataclass
class _Case:
    path: Path
    truth: CaseTruth
    supplier_id: str | None


def _supplier_of(case: Path, truth: CaseTruth, root: Path) -> str | None:
    """The supplier of a case: from truth in a stream, else from the PO file (golden cases)."""
    if truth.supplier_id:
        return truth.supplier_id
    own = case / "po.json"
    path = own if own.exists() else root / "pos" / f"{truth.po_number}.json"
    return (
        PurchaseOrder.model_validate_json(path.read_text()).supplier_id if path.exists() else None
    )


def _load(split: str, root: Path) -> list[_Case]:
    cases = []
    for path in case_dirs(split, root):
        truth = load_truth(path)
        cases.append(_Case(path, truth, _supplier_of(path, truth, root)))
    return cases


class _Runner:
    """Pipeline calls with a memo: a run depends only on the supplier's profile and the history."""

    def __init__(self, run_with: RunWith, history: list[ConfirmationRecord]) -> None:
        self.run_with, self.history = run_with, history
        self.memo: dict[tuple[str, str, tuple[str, ...]], CaseRun] = {}

    def run(self, case: _Case, profiles: dict[str, SupplierProfile]) -> CaseRun:
        """Run a case with the confirmations recorded so far for its PO."""
        seen = tuple(r.doc_id for r in self.history if r.po_number == case.truth.po_number)
        mine = profiles.get(case.supplier_id or "")
        key = (str(case.path), mine.model_dump_json() if mine else "", seen)
        if key not in self.memo:
            self.memo[key] = self.run_with(profiles)(case.path)
        return self.memo[key]

    def frozen(self, case: _Case, profiles: dict[str, SupplierProfile]) -> CaseRun:
        """Run a case with no history (the gate replays standalone documents)."""
        saved = self.history[:]
        self.history.clear()
        try:
            return self.run(case, profiles)
        finally:
            self.history[:] = saved


def _unsafe_ids(case: _Case, run: CaseRun, name: str) -> set[str]:
    score = m.score_case(name, run, case.truth)
    return {f"{name}#{o.truth_line}" for o in score.outcomes if o.unsafe}


def _gate_fn(frozen: list[_Case], runner: _Runner, cfg: Config) -> UnsafeFn:
    """The gate's replay: unsafe auto-accepts of the frozen sets under a learned state."""
    memo: dict[tuple[str, str, str], set[str]] = {}

    def unsafe_under(state: LearnState, supplier_id: str | None) -> set[str]:
        found: set[str] = set()
        tolerance = state.material_price_pct
        for case in frozen:
            if supplier_id is not None and case.supplier_id != supplier_id:
                continue
            if case.truth.supplier_mode == "review":
                continue  # its truth route assumes the mode that learning is about to change
            mine = state.profiles.get(case.supplier_id or "")
            key = (
                str(case.path),
                mine.model_dump_json() if mine else "",
                str(sorted(tolerance.items())),
            )
            if key not in memo:
                run = runner.frozen(case, state.profiles)
                if tolerance and run.po:
                    profile = state.profiles.get(run.po.supplier_id)
                    run = rederive_run(run, cfg, profile, material_price_pct=tolerance)
                memo[key] = _unsafe_ids(case, run, f"{case.path.parent.name}/{case.path.name}")
            found |= memo[key]
        return found

    return unsafe_under


def _values_ok(o: m.LineOutcome) -> bool:
    """The extracted values needed no correction (dates compared even where accuracy skips them)."""
    date_ok = o.true_date is None or o.pred_date == o.true_date
    return all(o.fields.values()) and date_ok


def _is_audited(seed: int, key: str, rate: float) -> bool:
    return random.Random(f"audit:{seed}:{key}").random() < rate  # noqa: S311  seeded simulation


def _date_facts(o: m.LineOutcome) -> dict[str, str]:
    """What a date correction teaches: only for calendar weeks and ambiguous dates."""
    kind = "week" if o.date_precision == "week" else None
    if ExceptionType.AMBIGUOUS_DATE in o.true_exceptions:
        kind = "ambiguous"
    if kind is None or o.pred_date is None or o.true_date is None:
        return {}
    return {DATE_KIND: kind, SYSTEM_DATE: o.pred_date, FINAL_DATE: o.true_date}


def _price_facts(o: m.LineOutcome) -> dict[str, str]:
    """A price-only deviation the buyer reviewed: material and size, for tolerance proposals."""
    if (
        o.pred_exceptions != [ExceptionType.PRICE_CHANGE]
        or o.price_pct is None
        or not o.material_id
    ):
        return {}
    return {MATERIAL: o.material_id, PRICE_PCT: str(o.price_pct)}


@dataclass
class _Stream:
    """The state of one replay run (one operator error rate)."""

    cfg: Config
    runner: _Runner
    unsafe_under: UnsafeFn
    sim: OperatorSim
    state: LearnState
    store: TraceStore = field(default_factory=TraceStore)
    erp: ErpMock = field(default_factory=ErpMock)
    trail: list[TrailLine] = field(default_factory=list)
    events: list[LearnEvent] = field(default_factory=list)
    points: list[WeekPoint] = field(default_factory=list)
    week_lines: list[m.LineOutcome] = field(default_factory=list)
    week_events: list[LearnEvent] = field(default_factory=list)
    cum_auto: int = 0
    cum_unsafe: int = 0

    def log(self, events: list[LearnEvent]) -> None:
        self.events += events
        self.week_events += events

    def _sees(self, case: _Case, o: m.LineOutcome, key: str) -> bool:
        """A human looks at every non-auto line, and at a sample of the auto-accepted ones."""
        if case.supplier_id is None:
            return False
        if o.pred_route is not Route.AUTO_ACCEPT:
            return True
        return _is_audited(self.sim.seed, key, self.cfg.learning.audit_sample_rate)

    def _act(
        self, case: _Case, o: m.LineOutcome, would: Route, week: int, key: str
    ) -> OperatorAction:
        """Suggest, let the simulated buyer act, store the decision trace."""
        supplier = case.supplier_id or ""
        suggestion = suggest(self.store, supplier, o.pred_exceptions, would, self.cfg)
        action = self.sim.act(key, Route(suggestion.action), o.true_route, _values_ok(o))
        forced = o.pred_route is not Route.AUTO_ACCEPT and would is Route.AUTO_ACCEPT
        facts = {ROUTE: action.final_route.value, CASE: case.path.name, WEEK: str(week)}
        facts[FORCED] = str(forced).lower()
        facts[LOCALE] = self.state.profiles[supplier].date_locale or self.cfg.dates.default_locale
        self.store.add(
            DecisionTrace(
                trace_id=key,
                supplier_id=supplier,
                exceptions=o.pred_exceptions,
                suggested=suggestion,
                human_action=action.human_action,
                final_values=facts | _date_facts(o) | _price_facts(o),
                seconds_to_decide=action.seconds,
                timestamp=datetime.combine(case.truth.received_on or date.min, time(9)),
            )
        )
        return action

    def trail_line(
        self,
        case: _Case,
        o: m.LineOutcome,
        would: Route,
        week: int,
        seq: int,
        fingerprint: tuple[str, ...] | None = None,
        slot: int = 0,
    ) -> TrailLine:
        """One line of the trail; a correction of an auto-accepted line demotes at once."""
        # lines the system invented all have truth_line -1: the slot keeps their keys unique
        key = f"{case.path.name}#{o.truth_line if o.truth_line >= 0 else f'extra{slot}'}"
        auto = o.pred_route is Route.AUTO_ACCEPT
        line = TrailLine(
            seq=seq,
            week=week,
            case_id=case.path.name,
            supplier_id=case.supplier_id,
            layout=case.truth.layout,
            auto=auto,
            confidence=o.confidence,
            read_ok=o.read_ok,
            fingerprint=fingerprint,
        )
        if not self._sees(case, o, key):
            return line
        action = self._act(case, o, would, week, key)
        line.human_action, line.seconds = action.human_action, action.seconds
        line.changed_after_accept = auto and action.human_action != "accepted"
        if line.changed_after_accept:
            reason = f"audit of auto-accepted line {key}: the buyer corrected it"
            self.demote(case.supplier_id or "", o.pred_exceptions, reason, week)
        return line

    def process(self, case: _Case, week: int, seq: int) -> None:
        """Run one case under the current state, let the buyer act, record the confirmation."""
        run = self.runner.run(case, self.state.profiles)
        name = case.path.name
        score = m.score_case(name, run, case.truth)
        mine = self.state.profiles.get(run.po.supplier_id) if run.po else None
        auto_mode = (
            mine.model_copy(update={"mode": {x: "auto" for x in ExceptionType}}) if mine else None
        )
        would = m.score_case(name, rederive_run(run, self.cfg, auto_mode), case.truth)
        doc = run.document
        layer = doc.attachment_source == "text_layer"  # scans and email-only: no fingerprint
        fingerprint = tuple(sorted(layout_fingerprint(doc.attachment_text))) if layer else None
        for slot, (o, w) in enumerate(zip(score.outcomes, would.outcomes, strict=True)):
            self.trail.append(self.trail_line(case, o, w.pred_route, week, seq, fingerprint, slot))
            self.week_lines.append(o)
        if case.truth.scan_of is None:
            self.runner.history.extend(self.erp.record_run(run, case.truth.received_on))

    def demote(
        self, supplier_id: str, exceptions: list[ExceptionType], reason: str, week: int
    ) -> None:
        """Move exception types of a supplier back to review and log it."""
        self.state, events = demote(self.state, supplier_id, exceptions, reason, week)
        self.log(events)

    def close_week(self, week: int) -> None:
        """Learn from the week (through the gate), demote on alerts, and store the week's point."""
        self.state, events = learn_week(self.store, self.state, self.cfg, self.unsafe_under, week)
        self.log(events)
        for alert in health(self.trail, self.cfg).alerts:
            if alert.week == week and alert.supplier_id and alert.rule in _DEMOTE_ON:
                profile = self.state.profiles[alert.supplier_id]
                autos = [x for x in ExceptionType if mode_for(profile, x, "review") == "auto"]
                self.demote(alert.supplier_id, autos, f"alert {alert.rule}: {alert.text}", week)
        self.points.append(self._point(week))
        self.week_lines, self.week_events = [], []

    def _point(self, week: int) -> WeekPoint:
        z = self.cfg.eval.wilson_z
        auto = [o for o in self.week_lines if o.pred_route is Route.AUTO_ACCEPT]
        unsafe = sum(o.unsafe for o in auto)
        self.cum_auto, self.cum_unsafe = self.cum_auto + len(auto), self.cum_unsafe + unsafe
        kinds = [e.kind for e in self.week_events]
        return WeekPoint(
            week=week,
            n_lines=len(self.week_lines),
            auto_accept_rate=m.wilson(len(auto), len(self.week_lines), z),
            unsafe_auto_accept=m.wilson(unsafe, len(auto), z),
            cumulative_unsafe=m.wilson(self.cum_unsafe, self.cum_auto, z),
            promotions=kinds.count("promote"),
            demotions=kinds.count("demote"),
        )


def _week_of(case: _Case, cfg: Config) -> int:
    start = date.fromisoformat(cfg.synth.stream_start)
    if case.truth.received_on is None:
        raise ValueError(
            f"case {case.path.name} has no received_on: the replay needs a stream split"
        )
    return (case.truth.received_on - start).days // 7 + 1


def _rate_label(rate: float) -> str:
    return f"{rate * 100:g}%"


def _run_stream(stream: list[_Case], run: _Stream, cfg: Config) -> None:
    """Process the cases in time order and close each week when the next one starts."""
    week = None
    for seq, case in enumerate(stream):
        current = _week_of(case, cfg)
        if week is not None and current != week:
            run.close_week(week)
        week = current
        run.process(case, current, seq)
    if week is not None:
        run.close_week(week)


def replay_with_trail(
    split: str,
    run_with: RunWith,
    cfg: Config,
    root: Path = Path("data"),
    *,
    history: list[ConfirmationRecord] | None = None,
    final: bool = False,
) -> tuple[ReplayResult, list[TrailLine]]:
    """The replay at every operator error rate.

    Events, tolerance proposals and the trail are those of the first non-zero error rate (the
    realistic operator); every rate contributes its weekly points.
    """
    if split == "test":
        guard_test_run("replay", cfg, root, final=final)
    rates = cfg.eval.operator_error_rates
    shared = history if history is not None else []
    runner = _Runner(run_with, shared)
    stream = sorted(
        _load(split, root),
        key=lambda c: (_week_of(c, cfg), c.truth.received_on or date.min, c.path.name),
    )
    unsafe_under = _gate_fn([*_load("golden", root), *_load("dev", root)], runner, cfg)
    suppliers = [s.supplier_id for s in load_master(root).suppliers]
    primary = next((r for r in rates if r > 0), rates[0])
    runs: dict[str, list[WeekPoint]] = {}
    chosen: _Stream | None = None
    for rate in rates:
        shared.clear()
        profiles = {
            s: SupplierProfile(supplier_id=s, kw_weekday=cfg.dates.kw_default_weekday)
            for s in suppliers
        }
        sim = OperatorSim(rate, cfg.data.seed)
        run = _Stream(cfg, runner, unsafe_under, sim, LearnState(profiles=profiles))
        _run_stream(stream, run, cfg)
        runs[_rate_label(rate)] = run.points
        chosen = run if rate == primary else chosen
    if chosen is None:
        raise ValueError("config.eval.operator_error_rates is empty")
    proposals: list[ToleranceProposal] = tolerance_proposals(
        chosen.store.all(), chosen.state, cfg, unsafe_under
    )
    return ReplayResult(
        split=split,
        runs=runs,
        events=chosen.events,
        proposals=proposals,
        learned_profiles=chosen.state.profiles,
    ), chosen.trail


def replay(
    split: str,
    run_with: RunWith,
    cfg: Config,
    root: Path = Path("data"),
    *,
    history: list[ConfirmationRecord] | None = None,
    final: bool = False,
) -> ReplayResult:
    """Replay a stream split in time order with the operator simulator and the gated loop."""
    return replay_with_trail(split, run_with, cfg, root, history=history, final=final)[0]
