"""Decision traces in SQLite: newest first, exact exception sets, parameterised queries."""

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from poagent.models import DecisionTrace, ExceptionType
from poagent.traces import ROUTE, TraceStore, exception_key

X = ExceptionType


def trace(
    n: int, supplier: str = "S01", exceptions: list[ExceptionType] | None = None
) -> DecisionTrace:
    return DecisionTrace(
        trace_id=f"t{n}",
        supplier_id=supplier,
        exceptions=exceptions or [X.MATCH],
        suggested=None,
        human_action="accepted",
        final_values={ROUTE: "auto_accept"},
        seconds_to_decide=5.0,
        timestamp=datetime(2027, 3, 1, 9, 0),
    )


def test_similar_returns_the_newest_first_and_respects_the_limit() -> None:
    store = TraceStore()
    for n in range(5):
        store.add(trace(n))
    assert [t.trace_id for t in store.similar("S01", [X.MATCH], 3)] == ["t4", "t3", "t2"]


def test_similar_needs_the_same_supplier_and_the_same_exception_set() -> None:
    store = TraceStore()
    store.add(trace(1, "S01", [X.MATCH]))
    store.add(trace(2, "S02", [X.MATCH]))
    store.add(trace(3, "S01", [X.PRICE_CHANGE, X.DATE_SHIFT]))
    assert [t.trace_id for t in store.similar("S01", [X.MATCH], 9)] == ["t1"]
    assert [t.trace_id for t in store.similar("S01", [X.DATE_SHIFT, X.PRICE_CHANGE], 9)] == ["t3"]
    assert store.similar("S01", [X.PRICE_CHANGE], 9) == []


def test_exception_key_ignores_order_and_repeats() -> None:
    assert exception_key([X.PRICE_CHANGE, X.MATCH, X.MATCH]) == exception_key(
        [X.MATCH, X.PRICE_CHANGE]
    )


def test_by_supplier_and_all_are_oldest_first() -> None:
    store = TraceStore()
    for n, supplier in enumerate(["S01", "S02", "S01"]):
        store.add(trace(n, supplier))
    assert [t.trace_id for t in store.by_supplier("S01")] == ["t0", "t2"]
    assert [t.trace_id for t in store.all()] == ["t0", "t1", "t2"]


def test_a_trace_round_trips_with_its_values() -> None:
    store = TraceStore()
    store.add(trace(1))
    (back,) = store.all()
    assert back == trace(1)


def test_a_duplicate_trace_id_is_refused() -> None:
    store = TraceStore()
    store.add(trace(1))
    with pytest.raises(sqlite3.IntegrityError):
        store.add(trace(1))


def test_a_supplier_id_is_data_not_sql() -> None:
    store = TraceStore()
    store.add(trace(1))
    assert store.by_supplier("S01' OR '1'='1") == []
    assert store.similar("x'; DROP TABLE traces; --", [X.MATCH], 3) == []
    assert len(store.all()) == 1


def test_the_store_persists_to_a_file(tmp_path: Path) -> None:
    path = tmp_path / "t.db"
    TraceStore(path).add(trace(1))
    assert [t.trace_id for t in TraceStore(path).all()] == ["t1"]
