"""Stage 11: promotion, demotion, profile proposals, tolerance proposals, and the gate."""

from datetime import datetime
from decimal import Decimal

import pytest
from _eval_fixtures import CFG

from poagent import learn
from poagent.learn import LearnState
from poagent.models import DecisionTrace, ExceptionType, SupplierProfile
from poagent.traces import (
    DATE_KIND,
    FINAL_DATE,
    FORCED,
    LOCALE,
    MATERIAL,
    PRICE_PCT,
    ROUTE,
    SYSTEM_DATE,
    TraceStore,
)

X = ExceptionType
NO_UNSAFE = lambda state, supplier: set()  # noqa: E731


def tr(
    n: int, supplier: str = "S01", action: str = "accepted", forced: bool = True, **facts: str
) -> DecisionTrace:
    return DecisionTrace(
        trace_id=f"t{n}",
        supplier_id=supplier,
        exceptions=[X.MATCH],
        suggested=None,
        human_action=action,  # type: ignore[arg-type]
        final_values={ROUTE: "auto_accept", FORCED: str(forced).lower()} | facts,
        seconds_to_decide=5.0,
        timestamp=datetime(2027, 3, 1),
    )


def state(*suppliers: str) -> LearnState:
    return LearnState(profiles={s: SupplierProfile(supplier_id=s) for s in suppliers})


def many(count: int, edits: int = 0, supplier: str = "S01") -> list[DecisionTrace]:
    return [tr(i, supplier, "edited" if i < edits else "accepted") for i in range(count)]


# ---- supplier mode -------------------------------------------------------------------------


def test_mode_evidence_counts_forced_cases_and_edits() -> None:
    traces = [*many(25, edits=1), tr(99, forced=False)]
    assert learn.mode_evidence(traces, X.MATCH) == (25, 1)
    assert learn.mode_evidence(traces, X.PRICE_CHANGE) == (0, 0)


def test_a_rejected_suggestion_restarts_the_count() -> None:
    traces = [*many(25), tr(50, action="rejected", forced=False), *many(3)]
    assert learn.mode_evidence(traces, X.MATCH) == (3, 0)


@pytest.mark.parametrize(
    ("cases", "edits", "promoted"),
    [(20, 0, True), (20, 1, True), (20, 2, False), (19, 0, False), (40, 2, True), (40, 3, False)],
)
def test_promotion_needs_enough_cases_and_a_low_edit_rate(
    cases: int, edits: int, promoted: bool
) -> None:
    found = learn.promotion_candidates(many(cases, edits), SupplierProfile(supplier_id="S01"), CFG)
    assert (found == [X.MATCH]) is promoted  # 20 cases, 5% limit: one edit is allowed


def test_a_type_already_in_auto_mode_is_not_proposed_again() -> None:
    profile = SupplierProfile(supplier_id="S01", mode={X.MATCH: "auto"})
    assert learn.promotion_candidates(many(30), profile, CFG) == []


def test_demotion_moves_only_auto_types_back_to_review() -> None:
    current = learn.with_mode(state("S01"), "S01", X.MATCH, "auto")
    back, events = learn.demote(current, "S01", [X.MATCH, X.DATE_SHIFT], "audit", week=4)
    assert back.profiles["S01"].mode[X.MATCH] == "review"
    assert [(e.kind, e.exception, e.week) for e in events] == [("demote", "match", 4)]
    assert current.profiles["S01"].mode[X.MATCH] == "auto"  # the old state is untouched


# ---- supplier profile ----------------------------------------------------------------------

PROFILE = SupplierProfile(supplier_id="S01")


def date_trace(n: int, kind: str, system: str, final: str, supplier: str = "S01") -> DecisionTrace:
    facts = {DATE_KIND: kind, SYSTEM_DATE: system, FINAL_DATE: final, LOCALE: "dmy"}
    return tr(n, supplier, "edited", **facts)


@pytest.mark.parametrize(
    ("kind", "system", "final", "implied"),
    [
        (
            "ambiguous",
            "2027-05-04",
            "2027-04-05",
            ("date_locale", "mdy"),
        ),  # 04/05 read day-first, meant month-first
        ("ambiguous", "2027-05-04", "2027-05-04", ("date_locale", "dmy")),
        ("ambiguous", "2027-05-04", "2027-06-01", None),
        ("ambiguous", "2027-05-14", "2027-05-14", ("date_locale", "dmy")),
        ("ambiguous", "2027-05-14", "2027-06-05", None),  # day above 12 cannot be swapped
        ("week", "2027-04-09", "2027-04-05", ("kw_weekday", "monday")),
        ("week", "2027-04-09", "2027-04-09", ("kw_weekday", "friday")),
        ("week", "2027-04-09", "2027-04-12", None),  # another week
        ("week", "2027-04-09", "2027-04-07", None),  # a Wednesday is not a known habit
    ],
)
def test_what_a_date_correction_says_about_the_supplier(
    kind: str, system: str, final: str, implied: tuple[str, str] | None
) -> None:
    assert learn.implied_profile_value(date_trace(1, kind, system, final), CFG) == implied


def test_a_trace_without_date_facts_implies_nothing() -> None:
    assert learn.implied_profile_value(tr(1), CFG) is None


def swapped(n: int) -> DecisionTrace:
    return date_trace(n, "ambiguous", "2027-05-04", "2027-04-05")


def test_three_identical_corrections_propose_a_locale() -> None:
    found = learn.profile_proposals([swapped(1), swapped(2), swapped(3)], PROFILE, CFG)
    assert found == [("date_locale", "mdy", 3)]


def test_two_corrections_are_not_enough() -> None:
    assert learn.profile_proposals([swapped(1), swapped(2)], PROFILE, CFG) == []


def test_one_contrary_correction_blocks_the_proposal() -> None:
    contrary = date_trace(9, "ambiguous", "2027-05-04", "2027-05-04")
    assert (
        learn.profile_proposals([swapped(1), swapped(2), swapped(3), contrary], PROFILE, CFG) == []
    )


def test_a_value_the_profile_already_has_is_not_proposed() -> None:
    known = SupplierProfile(supplier_id="S01", date_locale="mdy")
    assert learn.profile_proposals([swapped(1), swapped(2), swapped(3)], known, CFG) == []


def test_three_monday_corrections_propose_the_weekday() -> None:
    traces = [date_trace(i, "week", "2027-04-09", "2027-04-05") for i in range(3)]
    assert learn.profile_proposals(traces, PROFILE, CFG) == [("kw_weekday", "monday", 3)]


# ---- the gate ------------------------------------------------------------------------------


def modes_unsafe(state_: LearnState, supplier: str | None) -> set[str]:
    """Fake replay: S02 in auto mode adds the unsafe line g04#0; one old miss always exists."""
    found = {"old#0"}
    if state_.profiles["S02"].mode.get(X.MATCH) == "auto":
        found.add("g04#0")
    return found


def test_a_proposal_that_adds_an_unsafe_auto_accept_is_rejected() -> None:
    current = state("S01", "S02")
    proposed = learn.with_mode(current, "S02", X.MATCH, "auto")
    result = learn.gate(modes_unsafe, current, proposed, "S02")
    assert not result.passed and result.new_unsafe == ["g04#0"]
    assert "g04#0" in result.reason


def test_old_unsafe_lines_do_not_block_a_change_that_adds_none() -> None:
    current = state("S01", "S02")
    proposed = learn.with_mode(current, "S01", X.MATCH, "auto")
    result = learn.gate(modes_unsafe, current, proposed, "S01")
    assert result.passed and result.new_unsafe == []


def test_the_gate_replays_the_current_and_the_proposed_state() -> None:
    seen: list[tuple[bool, str | None]] = []

    def spy(state_: LearnState, supplier: str | None) -> set[str]:
        seen.append((state_.profiles["S01"].mode.get(X.MATCH) == "auto", supplier))
        return set()

    current = state("S01")
    learn.gate(spy, current, learn.with_mode(current, "S01", X.MATCH, "auto"), "S01")
    assert seen == [(True, "S01"), (False, "S01")]


def test_weekly_learning_promotes_through_the_gate_and_logs_the_rejection() -> None:
    store = TraceStore()
    for t in [*many(20, supplier="S01"), *[tr(100 + i, "S02") for i in range(20)]]:
        store.add(t)
    after, events = learn.learn_week(store, state("S01", "S02"), CFG, modes_unsafe, week=3)
    assert after.profiles["S01"].mode[X.MATCH] == "auto"
    assert X.MATCH not in after.profiles["S02"].mode  # rejected: stays in review
    by_supplier = {e.supplier_id: e for e in events}
    assert (by_supplier["S01"].kind, by_supplier["S01"].week) == ("promote", 3)
    rejected = by_supplier["S02"]
    assert rejected.kind == "rejected" and rejected.exception == "match"
    assert "rejected by the gate" in rejected.reason and "g04#0" in rejected.reason


def test_a_profile_change_is_applied_through_the_gate() -> None:
    store = TraceStore()
    for n in (1, 2, 3):
        store.add(swapped(n))
    after, events = learn.learn_week(store, state("S01"), CFG, NO_UNSAFE, week=2)
    assert after.profiles["S01"].date_locale == "mdy"
    assert [e.kind for e in events] == ["profile_change"]


def test_a_profile_change_that_fails_the_gate_is_not_applied() -> None:
    store = TraceStore()
    for n in (1, 2, 3):
        store.add(swapped(n))
    after, events = learn.learn_week(
        store,
        state("S01"),
        CFG,
        lambda s, p: {"x#0"} if s.profiles["S01"].date_locale else set(),
        week=2,
    )
    assert after.profiles["S01"].date_locale is None
    assert [e.kind for e in events] == ["rejected"]


# ---- tolerance proposals -------------------------------------------------------------------


def price(n: int, material: str, pct: str) -> DecisionTrace:
    return tr(n, "S01", **{MATERIAL: material, PRICE_PCT: pct})


def test_tolerance_proposal_waits_for_a_human_when_the_gate_passes() -> None:
    traces = [price(i, "M1", "0.03") for i in range(8)] + [price(20, "M1", "0.01")]
    (found,) = learn.tolerance_proposals(traces, state("S01"), CFG, NO_UNSAFE)
    assert (found.material_id, found.n_accepted_deviations) == (
        "M1",
        8,
    )  # 1% is inside the global tolerance
    assert found.proposed_pct == pytest.approx(0.03)
    assert (found.status, found.gate_passed) == ("awaiting_human", True)


def test_tolerance_proposal_is_rejected_when_the_gate_finds_a_new_unsafe_line() -> None:
    def unsafe(state_: LearnState, supplier: str | None) -> set[str]:
        return {"dev/044#0"} if state_.material_price_pct else set()

    traces = [price(i, "M1", "0.03") for i in range(8)]
    (found,) = learn.tolerance_proposals(traces, state("S01"), CFG, unsafe)
    assert (found.status, found.gate_passed) == ("rejected_by_gate", False)
    assert "dev/044#0" in found.reason


def test_tolerance_proposal_without_enough_evidence_is_labelled() -> None:
    (found,) = learn.tolerance_proposals(
        [price(i, "M2", "0.04") for i in range(3)], state("S01"), CFG, NO_UNSAFE
    )
    assert (found.status, found.gate_passed) == ("not_enough_evidence", False)
    assert "3 accepted deviations, need 8" in found.reason


def test_the_proposed_tolerance_is_capped() -> None:
    traces = [price(i, "M1", "0.09") for i in range(8)]
    (found,) = learn.tolerance_proposals(traces, state("S01"), CFG, NO_UNSAFE)
    assert found.proposed_pct == pytest.approx(float(CFG.learning.tolerance_proposal_max_pct))


def test_tolerance_proposals_never_change_the_state() -> None:
    current = state("S01")
    learn.tolerance_proposals([price(i, "M1", "0.03") for i in range(8)], current, CFG, NO_UNSAFE)
    assert current.material_price_pct == {}


def test_a_candidate_state_carries_the_proposed_tolerance_into_the_gate() -> None:
    seen: list[dict[str, Decimal]] = []

    def spy(state_: LearnState, supplier: str | None) -> set[str]:
        seen.append(dict(state_.material_price_pct))
        return set()

    learn.tolerance_proposals([price(i, "M1", "0.03") for i in range(8)], state("S01"), CFG, spy)
    assert seen == [{"M1": Decimal("0.030")}, {}]
