"""Stage 11: the learning loop with a gate (SPEC section 7, ADR 0008).

Learning may change only the supplier mode per exception type, supplier profile values, and (as a
proposal that a human must approve) a per-material price tolerance. EVERY change goes through the
gate: replay the frozen golden and dev sets with the proposed state and reject the change if it
adds one unsafe auto-accept. Rejected proposals are logged with the reason. Tolerance proposals
are never applied here. `gate` takes the replay as a function, so this module does no I/O.
"""

from collections import Counter
from collections.abc import Callable
from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Literal

from pydantic import BaseModel

from poagent.config import Config
from poagent.decide import mode_for
from poagent.models import DecisionTrace, ExceptionType, SupplierProfile
from poagent.results import LearnEvent, ToleranceProposal
from poagent.traces import (
    DATE_KIND,
    FINAL_DATE,
    FORCED,
    LOCALE,
    MATERIAL,
    PRICE_PCT,
    SYSTEM_DATE,
    TraceStore,
)

_WEEKDAY = {0: "monday", 4: "friday"}


class LearnState(BaseModel):
    """What learning may change: profiles (with modes) and approved per-material tolerances."""

    profiles: dict[str, SupplierProfile]
    material_price_pct: dict[str, Decimal] = {}


UnsafeFn = Callable[[LearnState, str | None], set[str]]
"""Replay of the frozen sets under a state: ids of unsafe auto-accepts (optionally one supplier)."""


class GateResult(BaseModel):
    passed: bool
    new_unsafe: list[str]
    reason: str


def gate(
    unsafe_under: UnsafeFn, current: LearnState, proposed: LearnState, supplier_id: str | None
) -> GateResult:
    """Pass only if the proposed state adds no unsafe auto-accept on the frozen sets."""
    added = sorted(unsafe_under(proposed, supplier_id) - unsafe_under(current, supplier_id))
    if not added:
        return GateResult(
            passed=True, new_unsafe=[], reason="no new unsafe auto-accept on frozen sets"
        )
    return GateResult(
        passed=False,
        new_unsafe=added,
        reason=f"adds {len(added)} unsafe auto-accept(s), e.g. {', '.join(added[:3])}",
    )


def _profile(state: LearnState, supplier_id: str) -> SupplierProfile:
    return state.profiles.get(supplier_id) or SupplierProfile(supplier_id=supplier_id)


def with_profile(state: LearnState, profile: SupplierProfile) -> LearnState:
    """A copy of the state with one profile replaced."""
    return state.model_copy(update={"profiles": {**state.profiles, profile.supplier_id: profile}})


def with_mode(
    state: LearnState, supplier_id: str, exception: ExceptionType, mode: Literal["review", "auto"]
) -> LearnState:
    """A copy of the state with one supplier's mode for one exception type changed."""
    profile = _profile(state, supplier_id)
    changed = profile.model_copy(update={"mode": {**profile.mode, exception: mode}})
    return with_profile(state, changed)


# ---- supplier mode -----------------------------------------------------------------------


def mode_evidence(traces: list[DecisionTrace], exception: ExceptionType) -> tuple[int, int]:
    """(cases, edits) of lines the mode sent to a human, since the last rejected suggestion."""
    last_rejected = max(
        (
            i
            for i, t in enumerate(traces)
            if exception in t.exceptions and t.human_action == "rejected"
        ),
        default=-1,
    )
    window = [
        t
        for t in traces[last_rejected + 1 :]
        if exception in t.exceptions and t.final_values.get(FORCED) == "true"
    ]
    return len(window), sum(t.human_action != "accepted" for t in window)


def promotion_candidates(
    traces: list[DecisionTrace], profile: SupplierProfile, cfg: Config
) -> list[ExceptionType]:
    """Exception types still in review with enough cases and a low enough edit rate."""
    rules = cfg.learning
    found = []
    for x in ExceptionType:
        if mode_for(profile, x, rules.start_mode) == "auto":
            continue
        cases, edits = mode_evidence(traces, x)
        if cases >= rules.promote_min_cases and edits / cases <= rules.promote_max_edit_rate:
            found.append(x)
    return found


def demote(
    state: LearnState, supplier_id: str, exceptions: list[ExceptionType], reason: str, week: int
) -> tuple[LearnState, list[LearnEvent]]:
    """Move the given exception types of a supplier back to review at once (no gate needed)."""
    events = []
    for x in exceptions:
        if mode_for(_profile(state, supplier_id), x, "review") == "auto":
            state = with_mode(state, supplier_id, x, "review")
            events.append(
                LearnEvent(
                    week=week,
                    supplier_id=supplier_id,
                    kind="demote",
                    exception=x.value,
                    reason=reason,
                )
            )
    return state, events


# ---- supplier profile --------------------------------------------------------------------


def implied_profile_value(trace: DecisionTrace, cfg: Config) -> tuple[str, str] | None:
    """What a human date correction says about the supplier: (profile key, value), or None.

    The reading is judged against the locale the system used at that time, not today's profile.
    """
    kind = trace.final_values.get(DATE_KIND)
    if kind is None:
        return None
    system = date.fromisoformat(trace.final_values[SYSTEM_DATE])
    final = date.fromisoformat(trace.final_values[FINAL_DATE])
    if kind == "week":
        same_week = system.isocalendar()[:2] == final.isocalendar()[:2]
        weekday = _WEEKDAY.get(final.weekday())
        return ("kw_weekday", weekday) if same_week and weekday else None
    current = trace.final_values.get(LOCALE) or cfg.dates.default_locale
    if final == system:
        return ("date_locale", current)
    swapped = date(system.year, system.day, system.month) if system.day <= 12 else None
    return ("date_locale", "mdy" if current == "dmy" else "dmy") if final == swapped else None


def profile_proposals(
    traces: list[DecisionTrace], profile: SupplierProfile, cfg: Config
) -> list[tuple[str, str, int]]:
    """(key, value, n) after `rule_proposal_min_repeats` identical corrections and none contrary."""
    implied = Counter(v for t in traces if (v := implied_profile_value(t, cfg)))
    found = []
    for key in ("date_locale", "kw_weekday"):
        values = {value: n for (k, value), n in implied.items() if k == key}
        if len(values) != 1:
            continue  # nothing yet, or two different readings: a contrary correction blocks it
        value, n = next(iter(values.items()))
        if n >= cfg.learning.rule_proposal_min_repeats and value != getattr(profile, key):
            found.append((key, value, n))
    return found


# ---- the weekly step ---------------------------------------------------------------------


def _try(
    state: LearnState,
    proposed: LearnState,
    unsafe_under: UnsafeFn,
    supplier_id: str,
    what: str,
    exception: ExceptionType | None,
    kind: Literal["promote", "profile_change"],
    week: int,
) -> tuple[LearnState, LearnEvent]:
    """Run the gate; apply the change and log it, or keep the state and log the rejection."""
    result = gate(unsafe_under, state, proposed, supplier_id)
    shown = exception.value if exception else None
    if result.passed:
        reason = f"{what}: {result.reason}"
        return proposed, LearnEvent(
            week=week, supplier_id=supplier_id, kind=kind, exception=shown, reason=reason
        )
    reason = f"{what} rejected by the gate: {result.reason}"
    return state, LearnEvent(
        week=week, supplier_id=supplier_id, kind="rejected", exception=shown, reason=reason
    )


def learn_week(
    store: TraceStore, state: LearnState, cfg: Config, unsafe_under: UnsafeFn, week: int
) -> tuple[LearnState, list[LearnEvent]]:
    """End-of-week step: profile changes first, then mode promotions; each through the gate."""
    events: list[LearnEvent] = []
    for supplier_id in sorted(state.profiles):
        traces = store.by_supplier(supplier_id)
        for key, value, n in profile_proposals(traces, _profile(state, supplier_id), cfg):
            changed = _profile(state, supplier_id).model_copy(update={key: value})
            what = f"set {key}={value} after {n} identical corrections"
            state, event = _try(
                state,
                with_profile(state, changed),
                unsafe_under,
                supplier_id,
                what,
                None,
                "profile_change",
                week,
            )
            events.append(event)
        for x in promotion_candidates(traces, _profile(state, supplier_id), cfg):
            cases, edits = mode_evidence(traces, x)
            what = f"promote {x.value} to auto ({cases} cases, {edits} edits)"
            state, event = _try(
                state,
                with_mode(state, supplier_id, x, "auto"),
                unsafe_under,
                supplier_id,
                what,
                x,
                "promote",
                week,
            )
            events.append(event)
    return state, events


# ---- per-material tolerance proposals (never applied here) -------------------------------


def tolerance_proposals(
    traces: list[DecisionTrace], state: LearnState, cfg: Config, unsafe_under: UnsafeFn
) -> list[ToleranceProposal]:
    """Per material: accepted price deviations above the global tolerance become a capped proposal.

    The gate checks it; a passing proposal waits for a human and is never applied here.
    """
    rules, global_pct = cfg.learning, float(cfg.tolerances.price_pct)
    seen: dict[str, list[float]] = {}
    for t in traces:
        pct = t.final_values.get(PRICE_PCT)
        if pct is not None and float(pct) > global_pct:
            seen.setdefault(t.final_values[MATERIAL], []).append(float(pct))
    proposals = []
    for material, found in sorted(seen.items()):
        ceiling = Decimal(str(min(max(found), float(rules.tolerance_proposal_max_pct))))
        proposed = ceiling.quantize(Decimal("0.001"), rounding=ROUND_CEILING)
        proposals.append(_tolerance(material, found, proposed, state, cfg, unsafe_under))
    return proposals


def _tolerance(
    material: str,
    found: list[float],
    proposed: Decimal,
    state: LearnState,
    cfg: Config,
    unsafe_under: UnsafeFn,
) -> ToleranceProposal:
    current = float(state.material_price_pct.get(material, cfg.tolerances.price_pct))
    need = cfg.learning.tolerance_proposal_min_cases

    def proposal(
        passed: bool,
        status: Literal["rejected_by_gate", "awaiting_human", "not_enough_evidence"],
        reason: str,
    ) -> ToleranceProposal:
        return ToleranceProposal(
            material_id=material,
            current_pct=current,
            proposed_pct=float(proposed),
            n_accepted_deviations=len(found),
            gate_passed=passed,
            status=status,
            reason=reason,
        )

    if len(found) < need:
        return proposal(
            False, "not_enough_evidence", f"{len(found)} accepted deviations, need {need}"
        )
    changed = {**state.material_price_pct, material: proposed}
    result = gate(
        unsafe_under, state, state.model_copy(update={"material_price_pct": changed}), None
    )
    return proposal(
        result.passed, "awaiting_human" if result.passed else "rejected_by_gate", result.reason
    )
