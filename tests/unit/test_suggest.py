"""Suggestions come from the last `history_window` similar traces of the same supplier."""

from datetime import datetime

from _eval_fixtures import CFG

from poagent.models import DecisionTrace, ExceptionType, Route
from poagent.suggest import suggest
from poagent.traces import ROUTE, TraceStore

X = ExceptionType


def add(store: TraceStore, n: int, route: str, supplier: str = "S01") -> None:
    store.add(
        DecisionTrace(
            trace_id=f"t{n}",
            supplier_id=supplier,
            exceptions=[X.DATE_SHIFT],
            suggested=None,
            human_action="accepted",
            final_values={ROUTE: route},
            seconds_to_decide=4.0,
            timestamp=datetime(2027, 3, 1),
        )
    )


def test_without_history_the_default_is_the_rule_route_and_it_says_so() -> None:
    result = suggest(TraceStore(), "S01", [X.DATE_SHIFT], Route.AUTO_ACCEPT, CFG)
    assert result.action == "auto_accept" and result.based_on == []
    assert "no history for this supplier" in result.prefilled["note"]


def test_the_most_recent_similar_decision_wins() -> None:
    store = TraceStore()
    add(store, 1, "auto_accept")
    add(store, 2, "buyer_review")
    result = suggest(store, "S01", [X.DATE_SHIFT], Route.AUTO_ACCEPT, CFG)
    assert result.action == "buyer_review"
    assert result.based_on == ["t2", "t1"]
    assert "1 of the last 2" in result.prefilled["note"]


def test_only_the_history_window_is_used() -> None:
    store = TraceStore()
    for n in range(CFG.suggest.history_window + 2):
        add(store, n, "ask_supplier" if n < 2 else "auto_accept")
    result = suggest(store, "S01", [X.DATE_SHIFT], Route.BUYER_REVIEW, CFG)
    assert len(result.based_on) == CFG.suggest.history_window
    assert result.action == "auto_accept"  # the two old ask_supplier traces fell out of the window


def test_other_suppliers_do_not_leak_in() -> None:
    store = TraceStore()
    add(store, 1, "ask_supplier", supplier="S02")
    result = suggest(store, "S01", [X.DATE_SHIFT], Route.AUTO_ACCEPT, CFG)
    assert result.based_on == []
