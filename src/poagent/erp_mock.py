"""A mock ERP in SQLite. RECORD IS NOT ACCEPT (SPEC section 6).

The supplier's values are stored as confirmations next to the PO line. The PO price and quantity
are never overwritten or reduced: there is no code path that does it, and a database trigger
refuses it even for hand-written SQL. Every write goes to an audit log.
"""

import json
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from poagent.models import CaseRun, ConfirmationRecord, LineDecision, POLine, PurchaseOrder

DateStatus = Literal["none", "ok", "awaiting_decision", "accepted", "rejected"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS po_lines (
    po_number TEXT NOT NULL, line_no INTEGER NOT NULL, supplier_id TEXT NOT NULL,
    po_date TEXT NOT NULL, line_json TEXT NOT NULL, quantity TEXT NOT NULL,
    unit_price TEXT NOT NULL, requested_date TEXT NOT NULL, confirmed_date TEXT,
    date_status TEXT NOT NULL DEFAULT 'none', PRIMARY KEY (po_number, line_no));
CREATE TABLE IF NOT EXISTS confirmations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL, po_number TEXT NOT NULL,
    po_line_no INTEGER NOT NULL, received_on TEXT NOT NULL, quantity TEXT, unit_price TEXT,
    delivery_date TEXT, parts_json TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, po_number TEXT NOT NULL, po_line_no INTEGER NOT NULL,
    field TEXT NOT NULL, before TEXT, after TEXT);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL, po_number TEXT NOT NULL,
    lines_json TEXT NOT NULL, actor TEXT NOT NULL, booked_at TEXT NOT NULL, undone_at TEXT);
CREATE TRIGGER IF NOT EXISTS po_price_and_quantity_are_read_only
BEFORE UPDATE OF quantity, unit_price ON po_lines
BEGIN SELECT RAISE(ABORT, 'record is not accept: PO price and quantity are never overwritten'); END;
"""


class AuditEntry(BaseModel):
    at: str
    actor: str
    action: str
    po_number: str
    po_line_no: int
    field: str
    before: str | None
    after: str | None


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _is_split(run: CaseRun, decision: LineDecision) -> bool:
    """True when the confirmed line has several delivery parts (so no single date)."""
    match = next((m for m in run.matches if m.po_line_no == decision.po_line_no), None)
    index = match.confirmation_index if match else None
    return index is not None and len(run.normalised[index].parts) > 1


def _record_from(
    run: CaseRun, po: PurchaseOrder, decision: LineDecision, pl: POLine, received: date
) -> ConfirmationRecord:
    """The supplier's values in PO units: what the decision lists as different, else the PO's."""
    diffs = decision.diffs
    when = diffs["delivery_date"][1] if "delivery_date" in diffs else pl.requested_date.isoformat()
    return ConfirmationRecord(
        doc_id=run.case_id,
        po_number=po.po_number,
        po_line_no=pl.line_no,
        received_on=received,
        quantity=Decimal(diffs["quantity"][1]) if "quantity" in diffs else pl.quantity,
        unit_price=Decimal(diffs["unit_price"][1]) if "unit_price" in diffs else pl.unit_price,
        delivery_date=None if _is_split(run, decision) else date.fromisoformat(when),
    )


class ErpMock:
    """PO lines, confirmation records and an audit log."""

    def __init__(self, path: Path | str = ":memory:", db: sqlite3.Connection | None = None) -> None:
        """Open `path`, or use the app store's connection `db` (same file, same thread)."""
        self.db = db or sqlite3.connect(str(path), timeout=30)
        self.db.executescript(_SCHEMA)

    def _audit(
        self, actor: str, action: str, po: str, line: int, field: str, *values: str | None
    ) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        self.db.execute(
            "INSERT INTO audit_log (at, actor, action, po_number, po_line_no, field, before, after)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (now, actor, action, po, line, field, *values),
        )

    def load_po(self, po: PurchaseOrder) -> None:
        """Add a PO's lines once; loading it again changes nothing."""
        with self.db:
            for line in po.lines:
                self.db.execute(
                    "INSERT OR IGNORE INTO po_lines (po_number, line_no, supplier_id, po_date,"
                    " line_json, quantity, unit_price, requested_date) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        po.po_number,
                        line.line_no,
                        po.supplier_id,
                        po.po_date.isoformat(),
                        line.model_dump_json(),
                        str(line.quantity),
                        str(line.unit_price),
                        line.requested_date.isoformat(),
                    ),
                )

    def po_line(self, po_number: str, line_no: int) -> POLine:
        """The PO line exactly as ordered (price and quantity never change)."""
        row = self.db.execute(
            "SELECT line_json FROM po_lines WHERE po_number = ? AND line_no = ?",
            (po_number, line_no),
        ).fetchone()
        if row is None:
            raise KeyError(f"PO {po_number} has no line {line_no}")
        return POLine.model_validate_json(row[0])

    def date_row(self, po_number: str, line_no: int) -> tuple[date, date | None, DateStatus]:
        """(requested_date, confirmed_date, date_status) of one PO line."""
        row = self.db.execute(
            "SELECT requested_date, confirmed_date, date_status FROM po_lines"
            " WHERE po_number = ? AND line_no = ?",
            (po_number, line_no),
        ).fetchone()
        if row is None:
            raise KeyError(f"PO {po_number} has no line {line_no}")
        confirmed = date.fromisoformat(row[1]) if row[1] else None
        return date.fromisoformat(row[0]), confirmed, row[2]

    def record_confirmation(
        self, record: ConfirmationRecord, date_status: DateStatus, actor: str = "agent"
    ) -> None:
        """Store what the supplier said and its date status; the PO price and quantity stay."""
        po, line = record.po_number, record.po_line_no
        self.date_row(po, line)  # unknown PO line: KeyError, nothing written
        with self.db:
            self.db.execute(
                "INSERT INTO confirmations (doc_id, po_number, po_line_no, received_on, quantity,"
                " unit_price, delivery_date) VALUES (?,?,?,?,?,?,?)",
                (
                    record.doc_id,
                    po,
                    line,
                    record.received_on.isoformat(),
                    _text(record.quantity),
                    _text(record.unit_price),
                    _text(record.delivery_date),
                ),
            )
            self._audit(actor, "record_confirmation", po, line, "confirmation", None, record.doc_id)
            if record.delivery_date and date_status in ("ok", "awaiting_decision"):
                self.db.execute(
                    "UPDATE po_lines SET confirmed_date = ?, date_status = ?"
                    " WHERE po_number = ? AND line_no = ?",
                    (record.delivery_date.isoformat(), date_status, po, line),
                )
                self._audit(
                    actor,
                    "record_date",
                    po,
                    line,
                    "confirmed_date",
                    None,
                    str(record.delivery_date),
                )

    def resolve_date(
        self, po_number: str, line_no: int, decision: Literal["accepted", "rejected"], actor: str
    ) -> None:
        """A human accepts or rejects a recorded date that awaits a decision."""
        _, _, status = self.date_row(po_number, line_no)
        if status != "awaiting_decision":
            raise ValueError(f"date of {po_number}/{line_no} is '{status}', nothing to decide")
        with self.db:
            self.db.execute(
                "UPDATE po_lines SET date_status = ? WHERE po_number = ? AND line_no = ?",
                (decision, po_number, line_no),
            )
            self._audit(
                actor, f"date_{decision}", po_number, line_no, "date_status", status, decision
            )

    def record_run(self, run: CaseRun, received_on: date | None = None) -> list[ConfirmationRecord]:
        """Record every line the decision allows; returns the records (the confirmation history)."""
        when = received_on or run.document.received_on
        if when is None:
            raise ValueError(f"case {run.case_id} has no received_on: confirmations need an order")
        if run.po is None:
            return []
        self.load_po(run.po)
        by_no = {pl.line_no: pl for pl in run.po.lines}
        records = []
        for decision in run.decision.line_decisions:
            if not decision.record_confirmed or decision.po_line_no not in by_no:
                continue
            record = _record_from(run, run.po, decision, by_no[decision.po_line_no], when)
            self.record_confirmation(record, decision.date_status)
            records.append(record)
        return records

    def buyer_decision(
        self, run: CaseRun, decision: Literal["accepted", "rejected"], received_on: date
    ) -> list[int]:
        """A buyer accepts or rejects a whole confirmation; returns the PO lines it touched.

        Accepting records the supplier's values for lines the agent did not record (still as a
        confirmation: the PO price and quantity stay) and accepts dates awaiting a decision.
        Rejecting rejects those dates; nothing new is recorded.
        """
        if run.po is None:
            return []
        self.load_po(run.po)
        by_no = {pl.line_no: pl for pl in run.po.lines}
        confirmed = {m.po_line_no for m in run.matches if m.confirmation_index is not None}
        touched = []
        for line in run.decision.line_decisions:
            if line.po_line_no not in by_no or line.po_line_no not in confirmed:
                continue
            if self.date_row(run.po.po_number, line.po_line_no)[2] == "awaiting_decision":
                self.resolve_date(run.po.po_number, line.po_line_no, decision, "buyer")
                touched.append(line.po_line_no)
            elif decision == "accepted" and not line.record_confirmed:
                record = _record_from(run, run.po, line, by_no[line.po_line_no], received_on)
                self.record_confirmation(record, "ok", actor="buyer")
                touched.append(line.po_line_no)
        return touched

    def book(self, doc_id: str, po_number: str, line_nos: list[int], actor: str, at: str) -> None:
        """Book a checked confirmation against its PO lines (the PO price and quantity stay)."""
        with self.db:
            self.db.execute(
                "INSERT INTO bookings (doc_id, po_number, lines_json, actor, booked_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (doc_id, po_number, json.dumps(line_nos), actor, at),
            )
            for line in line_nos:
                self._audit(actor, "book", po_number, line, "booking", None, doc_id)

    def unbook(self, doc_id: str, actor: str, at: str) -> bool:
        """Undo a document's booking, with an audit entry per line; False if it was not booked."""
        found = self._booking_row(doc_id)
        if found is None:
            return False
        booking_id, po_number, lines_json, _ = found
        with self.db:
            self.db.execute("UPDATE bookings SET undone_at = ? WHERE id = ?", (at, booking_id))
            for line in json.loads(lines_json):
                self._audit(actor, "unbook", po_number, line, "booking", doc_id, None)
        return True

    def booking(self, doc_id: str) -> tuple[str, int] | None:
        """(booked_at, number of lines) of a document's booking in force; None if not booked."""
        found = self._booking_row(doc_id)
        return (found[3], len(json.loads(found[2]))) if found else None

    def _booking_row(self, doc_id: str) -> tuple[int, str, str, str] | None:
        return self.db.execute(  # type: ignore[no-any-return]
            "SELECT id, po_number, lines_json, booked_at FROM bookings"
            " WHERE doc_id = ? AND undone_at IS NULL ORDER BY id DESC",
            (doc_id,),
        ).fetchone()

    def last_booking_at(self) -> str | None:
        """When the ERP last received a booking (or an undo)."""
        row = self.db.execute("SELECT MAX(COALESCE(undone_at, booked_at)) FROM bookings")
        return row.fetchone()[0]  # type: ignore[no-any-return]

    def earlier(self, po_number: str) -> dict[int, ConfirmationRecord]:
        """The latest recorded confirmation per PO line (what a new confirmation is compared to)."""
        return {r.po_line_no: r for r in self.history(po_number)}

    def history(self, po_number: str | None = None) -> list[ConfirmationRecord]:
        """Every recorded confirmation, oldest first; only one PO's when `po_number` is given."""
        rows = self.db.execute(
            "SELECT doc_id, po_number, po_line_no, received_on, quantity, unit_price, delivery_date"
            " FROM confirmations WHERE ? IS NULL OR po_number = ? ORDER BY id",
            (po_number, po_number),
        )
        return [
            ConfirmationRecord(
                doc_id=doc,
                po_number=po,
                po_line_no=line,
                received_on=date.fromisoformat(received),
                quantity=Decimal(qty) if qty is not None else None,
                unit_price=Decimal(price) if price is not None else None,
                delivery_date=date.fromisoformat(when) if when else None,
            )
            for doc, po, line, received, qty, price, when in rows
        ]

    def audit_log(self) -> list[AuditEntry]:
        """Every write, oldest first."""
        cols = "at, actor, action, po_number, po_line_no, field, before, after"
        rows = self.db.execute(f"SELECT {cols} FROM audit_log ORDER BY id")  # noqa: S608  fixed text
        return [AuditEntry(**dict(zip(AuditEntry.model_fields, row, strict=True))) for row in rows]
