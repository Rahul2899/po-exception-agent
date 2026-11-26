"""RECORD IS NOT ACCEPT: confirmations are stored beside the PO line, never over it."""

import sqlite3
from datetime import date
from decimal import Decimal

import pytest
from _eval_fixtures import DAY, REVIEW, Row, X, make_po, make_run

from poagent.erp_mock import ErpMock
from poagent.models import ConfirmationRecord

D = Decimal
PO = make_po(2)


def record(doc: str, line: int = 1, **kw: object) -> ConfirmationRecord:
    values = {"quantity": D(5), "unit_price": D("9.99"), "delivery_date": date(2027, 4, 20)} | kw
    return ConfirmationRecord(
        doc_id=doc, po_number=PO.po_number, po_line_no=line, received_on=date(2027, 3, 5), **values
    )


@pytest.fixture
def erp() -> ErpMock:
    mock = ErpMock()
    mock.load_po(PO)
    return mock


def test_a_confirmation_never_overwrites_price_or_reduces_quantity(erp: ErpMock) -> None:
    before = erp.po_line(PO.po_number, 1)
    erp.record_confirmation(record("d1", quantity=D(1), unit_price=D("99")), "ok")
    after = erp.po_line(PO.po_number, 1)
    assert after == before
    assert (after.unit_price, after.quantity) == (D("1.00"), D(10))
    assert erp.earlier(PO.po_number)[1].unit_price == D("99")  # the supplier's value is kept apart


@pytest.mark.parametrize("column", ["unit_price", "quantity"])
def test_the_database_refuses_an_update_of_price_or_quantity(erp: ErpMock, column: str) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="record is not accept"):
        erp.db.execute(f"UPDATE po_lines SET {column} = '1' WHERE line_no = 1")


def test_loading_a_po_again_changes_nothing(erp: ErpMock) -> None:
    erp.record_confirmation(record("d1"), "ok")
    erp.load_po(PO)
    assert erp.date_row(PO.po_number, 1)[1] == date(2027, 4, 20)


def test_the_date_is_recorded_with_its_status(erp: ErpMock) -> None:
    assert erp.date_row(PO.po_number, 1) == (DAY, None, "none")
    erp.record_confirmation(record("d1"), "awaiting_decision")
    assert erp.date_row(PO.po_number, 1) == (DAY, date(2027, 4, 20), "awaiting_decision")


def test_a_confirmation_with_no_date_status_leaves_the_date_alone(erp: ErpMock) -> None:
    erp.record_confirmation(record("d1"), "none")
    assert erp.date_row(PO.po_number, 1) == (DAY, None, "none")


def test_a_human_accepts_or_rejects_a_date_that_awaits_a_decision(erp: ErpMock) -> None:
    erp.record_confirmation(record("d1"), "awaiting_decision")
    erp.resolve_date(PO.po_number, 1, "accepted", actor="buyer")
    assert erp.date_row(PO.po_number, 1)[2] == "accepted"
    with pytest.raises(ValueError, match="nothing to decide"):
        erp.resolve_date(PO.po_number, 1, "rejected", actor="buyer")


def test_unknown_po_lines_are_refused_and_nothing_is_written(erp: ErpMock) -> None:
    with pytest.raises(KeyError):
        erp.record_confirmation(record("d1", line=9), "ok")
    assert erp.earlier(PO.po_number) == {}
    assert erp.audit_log() == []


def test_earlier_returns_the_latest_confirmation_per_line(erp: ErpMock) -> None:
    erp.record_confirmation(record("d1"), "ok")
    erp.record_confirmation(record("d2", quantity=D(7)), "ok")
    erp.record_confirmation(record("d3", line=2), "ok")
    found = erp.earlier(PO.po_number)
    assert (found[1].doc_id, found[1].quantity, found[2].doc_id) == ("d2", D(7), "d3")


def test_every_write_is_in_the_audit_log(erp: ErpMock) -> None:
    erp.record_confirmation(record("d1"), "awaiting_decision")
    erp.resolve_date(PO.po_number, 1, "rejected", actor="buyer")
    log = [(e.actor, e.action, e.field) for e in erp.audit_log()]
    assert log == [
        ("agent", "record_confirmation", "confirmation"),
        ("agent", "record_date", "confirmed_date"),
        ("buyer", "date_rejected", "date_status"),
    ]


def test_record_run_stores_the_suppliers_values_in_po_units() -> None:
    erp = ErpMock()
    rows = [
        Row(raw=("10", "1,00", "01.04.2027"), po_line=1),
        Row(raw=("20", "1,50", "02.04.2027"), po_line=2, true=(D(20), D("1.50"), DAY)),
    ]
    run = make_run("C1", rows, PO)
    run.decision.line_decisions[1].record_confirmed = False  # nothing is written for line 2
    (stored,) = erp.record_run(run, date(2027, 3, 5))
    assert (stored.po_line_no, stored.quantity, stored.unit_price, stored.delivery_date) == (
        1,
        D(10),
        D("1.00"),
        DAY,
    )
    assert erp.earlier(PO.po_number).keys() == {1}


def test_record_run_takes_a_changed_price_from_the_decision() -> None:
    erp = ErpMock()
    row = Row(
        raw=("10", "1,50", "01.04.2027"),
        true=(D(10), D("1.50"), DAY),
        true_route=REVIEW,
        true_exc=[X.PRICE_CHANGE],
    )
    (stored,) = erp.record_run(make_run("C2", [row], PO), date(2027, 3, 5))
    assert stored.unit_price == D("1.50")
    assert erp.po_line(PO.po_number, 1).unit_price == D("1.00")


def test_record_run_needs_a_date_to_order_confirmations() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    with pytest.raises(ValueError, match="received_on"):
        ErpMock().record_run(make_run("C3", [row], PO))


def test_record_run_without_a_po_records_nothing() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    run = make_run("C4", [row], PO).model_copy(update={"po": None})
    assert ErpMock().record_run(run, date(2027, 3, 5)) == []
