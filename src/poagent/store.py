"""The app's state in SQLite: documents, activity, a full-text search index, orders, mock ERP.

One connection per thread (a sqlite3 connection must stay in the thread that opened it) and WAL
mode, so the inbox can be read while a worker writes a result. All SQL is parameterised. The
mock ERP (`erp_mock.ErpMock`) lives in the same file and uses the same connection.
"""

import json
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from poagent.erp_mock import ErpMock
from poagent.models import CaseRun, PurchaseOrder
from poagent.shapes import (
    STATUSES,
    Activity,
    Booking,
    DocumentSummary,
    DocumentView,
    HandledBy,
    Outbox,
    Page,
    SearchHit,
    Status,
)
from poagent.synth.master import Master

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, received_at TEXT NOT NULL, filename TEXT, supplier TEXT,
    po_number TEXT, title TEXT NOT NULL, status TEXT NOT NULL, route_status TEXT,
    lines INTEGER NOT NULL DEFAULT 0, changed_lines INTEGER NOT NULL DEFAULT 0,
    flags TEXT NOT NULL DEFAULT '[]', reader TEXT NOT NULL DEFAULT '',
    reader_kind TEXT NOT NULL DEFAULT 'rule', source TEXT NOT NULL, case_dir TEXT NOT NULL,
    main_file TEXT, run_json TEXT, view_json TEXT, pages_json TEXT NOT NULL DEFAULT '[]',
    saved_email TEXT, confidence REAL NOT NULL DEFAULT 0, handled_by TEXT);
CREATE INDEX IF NOT EXISTS documents_by_time ON documents (received_at DESC);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT NOT NULL, at TEXT NOT NULL,
    who TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
    po_number TEXT PRIMARY KEY, supplier_id TEXT NOT NULL, po_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mailbox (
    hash TEXT PRIMARY KEY, doc_id TEXT NOT NULL, name TEXT NOT NULL, at TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
    kind UNINDEXED, ref UNINDEXED, title, subtitle, body,
    tokenize = 'unicode61 remove_diacritics 2');
"""
_BOOKED = (
    " b.booked_at, b.lines_json AS booked_lines FROM documents d LEFT JOIN bookings b"
    " ON b.doc_id = d.id AND b.undone_at IS NULL"
)
_SUMMARY = (
    "SELECT d.id, received_at, filename, supplier, d.po_number, title, status, lines,"
    " changed_lines, flags, reader, source, confidence, handled_by, saved_email," + _BOOKED
)
_SCHEMA_VERSION = 2  # 2: autonomous agent (statuses posted/approved, bookings, mailbox)
_OLD_TABLES = ("documents", "activity", "search", "confirmations", "audit_log", "po_lines")
_KINDS = ("document", "order", "supplier", "item")
_MAX_HITS, _PER_KIND = 20, 8
_WORD = re.compile(r"\w+")
EventSink = Callable[[str, BaseModel], None]
# How the meaningful actions in the activity log begin; the overview shows only these
ACTIONS = (
    "Received by email",
    "Uploaded",
    "Booked to ERP",
    "Asked the supplier",
    "Waiting for you",
    "Approved",
    "Rejected",
    "Reopened",
    "The supplier replied",
    "Processing failed",
)


def now_iso() -> str:
    """The current time as an ISO string (UTC, seconds)."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def fts_query(text: str) -> str | None:
    """User text as an FTS5 query: every word must match, each as a prefix; None if no words."""
    words = _WORD.findall(text)
    return " ".join(f'"{w}"*' for w in words) or None


class Store:
    """Documents, activity, search and orders; `erp` is the mock ERP on the same database."""

    def __init__(self, path: Path, on_event: EventSink | None = None) -> None:
        """Open the store; `on_event(kind, payload)` hears every document and activity change."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._local = threading.local()
        self.on_event = on_event
        if self.db.execute("PRAGMA user_version").fetchone()[0] < _SCHEMA_VERSION:
            self._drop_old_tables()
        self.db.executescript(_SCHEMA)

    def _drop_old_tables(self) -> None:
        """A store from before the agent cannot show the new shapes: it starts again (re-seeded)."""
        with self.db:
            for table in _OLD_TABLES:
                self.db.execute(f"DROP TABLE IF EXISTS {table}")  # fixed table names
            self.db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        _ = ErpMock(db=self.db)  # the ERP tables again

    @property
    def db(self) -> sqlite3.Connection:
        """This thread's connection (opened on first use)."""
        if getattr(self._local, "db", None) is None:
            db = sqlite3.connect(self.path, timeout=30)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=30000")
            self._local.db = db
            self._local.erp = ErpMock(db=db)
        return self._local.db  # type: ignore[no-any-return]

    @property
    def erp(self) -> ErpMock:
        """This thread's mock ERP, on the same connection."""
        _ = self.db
        return self._local.erp  # type: ignore[no-any-return]

    # ---- orders and master data ----

    def load_orders(self, orders: list[PurchaseOrder], master: Master) -> None:
        """Add the orders (once) to the store and the ERP, and index orders, suppliers, items."""
        names = {s.supplier_id: s.name for s in master.suppliers}
        with self.db:
            self.db.execute("DELETE FROM search WHERE kind != 'document'")
            for po in orders:
                self.db.execute(
                    "INSERT OR IGNORE INTO orders VALUES (?, ?, ?)",
                    (po.po_number, po.supplier_id, po.model_dump_json()),
                )
                body = " ".join(
                    [po.po_number, *(f"{pl.material_id} {pl.description}" for pl in po.lines)]
                )
                subtitle = f"{names.get(po.supplier_id, po.supplier_id)} · ordered {po.po_date}"
                self._index("order", po.po_number, f"PO {po.po_number}", subtitle, body)
            for s in master.suppliers:
                self._index(
                    "supplier",
                    s.supplier_id,
                    s.name,
                    f"Supplier {s.supplier_id} · {s.country}",
                    s.name,
                )
            for m in master.materials:
                codes = " ".join(
                    a.supplier_item_code for a in master.aliases if a.material_id == m.material_id
                )
                body = f"{m.material_id} {m.description_de} {m.description_en} {codes}"
                self._index(
                    "item",
                    m.material_id,
                    m.description_en,
                    f"{m.material_id} · {m.description_de}",
                    body,
                )
        for po in orders:
            self.erp.load_po(po)

    def add_order(self, po: PurchaseOrder, supplier_name: str) -> None:
        """Create one purchase order in the store, ERP and search; raises ValueError on dupe."""
        if self.order(po.po_number) is not None:
            raise ValueError(f"Order {po.po_number} already exists.")
        body = " ".join([po.po_number, *(f"{pl.material_id} {pl.description}" for pl in po.lines)])
        subtitle = f"{supplier_name} · ordered {po.po_date}"
        with self.db:
            self.db.execute(
                "INSERT INTO orders VALUES (?, ?, ?)",
                (po.po_number, po.supplier_id, po.model_dump_json()),
            )
            self._index("order", po.po_number, f"PO {po.po_number}", subtitle, body)
        self.erp.load_po(po)

    def _index(self, kind: str, ref: str, title: str, subtitle: str, body: str) -> None:
        self.db.execute(
            "INSERT INTO search (kind, ref, title, subtitle, body) VALUES (?, ?, ?, ?, ?)",
            (kind, ref, title, subtitle, body),
        )

    def order(self, po_number: str | None) -> PurchaseOrder | None:
        """One order by number; None if unknown."""
        row = self.db.execute(
            "SELECT po_json FROM orders WHERE po_number = ?", (po_number,)
        ).fetchone()
        return PurchaseOrder.model_validate_json(row[0]) if row else None

    def orders(self) -> list[PurchaseOrder]:
        """Every order, newest number first."""
        rows = self.db.execute("SELECT po_json FROM orders ORDER BY po_number DESC")
        return [PurchaseOrder.model_validate_json(r[0]) for r in rows]

    # ---- documents ----

    def add_document(
        self,
        doc_id: str,
        received_at: str,
        filename: str | None,
        source: str,
        case_dir: Path,
        main_file: Path | None,
        supplier: str | None = None,
    ) -> None:
        """A new document, status processing; `supplier` as known from the sender, if known."""
        with self.db:
            self.db.execute(
                "INSERT INTO documents (id, received_at, filename, supplier, title, status, source,"
                " case_dir, main_file)"
                " VALUES (?, ?, ?, ?, 'Reading the document', 'processing', ?, ?, ?)",
                (
                    doc_id,
                    received_at,
                    filename,
                    supplier,
                    source,
                    str(case_dir),
                    str(main_file) if main_file else None,
                ),
            )
        self._changed(doc_id)

    def save_result(
        self,
        doc_id: str,
        run: CaseRun,
        view: DocumentView,
        pages: list[Page],
        reader: str,
        reader_kind: str,
        status: Status,
    ) -> None:
        """Store a finished run with its view and pages, and index it for search."""
        changed = len({c.line for c in view.changes})
        with self.db:
            self.db.execute(
                "UPDATE documents SET supplier = ?, po_number = ?, title = ?, status = ?,"
                " route_status = ?, lines = ?, changed_lines = ?, flags = ?, reader = ?,"
                " reader_kind = ?, run_json = ?, view_json = ?, pages_json = ?, confidence = ?,"
                " handled_by = NULL WHERE id = ?",
                (
                    view.supplier,
                    view.po_number,
                    view.title,
                    status,
                    status,
                    len(view.lines),
                    changed,
                    json.dumps(view.flags),
                    reader,
                    reader_kind,
                    run.model_dump_json(),
                    view.model_dump_json(),
                    json.dumps([p.model_dump() for p in pages]),
                    run.decision.confidence,
                    doc_id,
                ),
            )
            self._index_document(doc_id, run, view)
        self._changed(doc_id)

    def _index_document(self, doc_id: str, run: CaseRun, view: DocumentView) -> None:
        items = [line.item for line in view.lines]
        if run.extract:
            items += [
                f"{cl.supplier_item_code.value or ''} {cl.description.value or ''}"
                for cl in run.extract.lines
            ]
        body = " ".join(
            [view.supplier or "", view.po_number or "", *items, run.document.combined_text]
        )
        subtitle = " · ".join(
            x for x in (view.supplier, f"PO {view.po_number}" if view.po_number else None) if x
        )
        self.db.execute("DELETE FROM search WHERE kind = 'document' AND ref = ?", (doc_id,))
        self._index("document", doc_id, view.title, subtitle, body)

    def fail(self, doc_id: str, title: str) -> None:
        """Processing crashed: the document is failed, with a plain title."""
        with self.db:
            self.db.execute(
                "UPDATE documents SET status = 'failed', title = ? WHERE id = ?", (title, doc_id)
            )
        self._changed(doc_id)

    def set_status(
        self,
        doc_id: str,
        status: Status,
        handled_by: HandledBy | None,
        saved_email: dict[str, Any] | None = None,
    ) -> None:
        """The agent or a person moved the document (and maybe sent an email)."""
        with self.db:
            self.db.execute(
                "UPDATE documents SET status = ?, handled_by = ? WHERE id = ?",
                (status, handled_by, doc_id),
            )
            if saved_email is not None:
                self.db.execute(
                    "UPDATE documents SET saved_email = ? WHERE id = ?",
                    (json.dumps(saved_email), doc_id),
                )
        self._changed(doc_id)

    def _changed(self, doc_id: str) -> None:
        row = self.row(doc_id) if self.on_event else None
        if self.on_event and row is not None:
            self.on_event("document", summary(row))

    def set_filename(self, doc_id: str, filename: str | None) -> None:
        """Name a document's file (seeds are named after the number printed on them)."""
        with self.db:
            self.db.execute("UPDATE documents SET filename = ? WHERE id = ?", (filename, doc_id))
        self._changed(doc_id)

    def filenames_by_case(self) -> dict[str, str | None]:
        """The file name of the latest document per case folder name (the id decide uses)."""
        rows = self.db.execute("SELECT case_dir, filename FROM documents ORDER BY received_at")
        return {Path(r[0]).name: r[1] for r in rows}

    def row(self, doc_id: str) -> sqlite3.Row | None:
        """The raw document row; None if unknown."""
        return self.db.execute(  # type: ignore[no-any-return]
            "SELECT d.*," + _BOOKED + " WHERE d.id = ?", (doc_id,)
        ).fetchone()

    def ids(self, status: str) -> list[str]:
        """Ids of documents in one status, oldest first."""
        rows = self.db.execute(
            "SELECT id FROM documents WHERE status = ? ORDER BY received_at", (status,)
        )
        return [r[0] for r in rows]

    def count(self) -> int:
        """How many documents there are."""
        return int(self.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0])

    def list_documents(
        self, status: str | None, q: str | None, limit: int, offset: int
    ) -> tuple[list[DocumentSummary], int, dict[str, int]]:
        """One page of the inbox (newest first), the total, and counts per status for the query."""
        rows = self.db.execute(_SUMMARY + " ORDER BY received_at DESC").fetchall()
        if match := fts_query(q or ""):
            found = self.db.execute(
                "SELECT ref FROM search WHERE search MATCH ? AND kind = 'document'", (match,)
            )
            hits = {r[0] for r in found}
            rows = [r for r in rows if r["id"] in hits]
        counts = Counter(r["status"] for r in rows)
        shown = [r for r in rows if status is None or r["status"] == status]
        page = [summary(r) for r in shown[offset : offset + limit]]
        return page, len(shown), {s: counts[s] for s in STATUSES}

    def for_order(self, po_number: str) -> list[DocumentSummary]:
        """The documents that confirm one order, newest first."""
        rows = self.db.execute(
            _SUMMARY + " WHERE d.po_number = ? ORDER BY received_at DESC",
            (po_number,),
        )
        return [summary(r) for r in rows]

    def statuses_by_order(self) -> dict[str, list[str]]:
        """Document statuses per PO number (for the order status)."""
        found: dict[str, list[str]] = {}
        for po, status in self.db.execute(
            "SELECT po_number, status FROM documents WHERE po_number IS NOT NULL"
        ):
            found.setdefault(po, []).append(status)
        return found

    # ---- activity ----

    def log(self, doc_id: str, who: str, text: str, at: str | None = None) -> None:
        """Add one activity entry (now, unless `at` says when it happened)."""
        at = at or now_iso()
        with self.db:
            self.db.execute(
                "INSERT INTO activity (doc_id, at, who, text) VALUES (?, ?, ?, ?)",
                (doc_id, at, who, text),
            )
        if self.on_event:
            row = self.db.execute(
                "SELECT supplier, po_number FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()
            named = {"supplier": row[0], "po_number": row[1]} if row else {}
            self.on_event(
                "activity", Activity(at=at, who=who, text=text, document_id=doc_id, **named)
            )

    def backdate(self, doc_id: str, at: str) -> None:
        """Move a seeded document's activity to the time it was handled 'this morning'."""
        with self.db:
            self.db.execute("UPDATE activity SET at = ? WHERE doc_id = ?", (at, doc_id))

    def activity(self, doc_id: str) -> list[Activity]:
        """A document's activity, oldest first."""
        rows = self.db.execute(
            "SELECT at, who, text, doc_id FROM activity WHERE doc_id = ? ORDER BY id", (doc_id,)
        )
        return [Activity(at=r[0], who=r[1], text=r[2], document_id=r[3]) for r in rows]

    def recent(self, limit: int) -> list[Activity]:
        """The latest actions across all documents (ACTIONS), newest first, each with the
        document's supplier and order; internal steps stay in the document's own log."""
        rows = self.db.execute(
            "SELECT a.at, a.who, a.text, a.doc_id, d.supplier, d.po_number FROM activity a"
            " JOIN documents d ON d.id = a.doc_id"
            " WHERE EXISTS (SELECT 1 FROM json_each(?) p WHERE a.text LIKE p.value || '%')"
            " ORDER BY a.at DESC, a.id DESC LIMIT ?",
            (json.dumps(ACTIONS), limit),
        )
        return [
            Activity(at=r[0], who=r[1], text=r[2], document_id=r[3], supplier=r[4], po_number=r[5])
            for r in rows
        ]

    def received_since(self, start: str) -> list[sqlite3.Row]:
        """Status and handler of every document received at or after `start` (ISO, UTC)."""
        return self.db.execute(
            "SELECT status, handled_by FROM documents WHERE received_at >= ?", (start,)
        ).fetchall()

    def last_sent_at(self) -> str | None:
        """When the last email went to the outbox."""
        row = self.db.execute("SELECT MAX(json_extract(saved_email, '$.sent_at')) FROM documents")
        return row.fetchone()[0]  # type: ignore[no-any-return]

    # ---- mailbox ----

    def message_seen(self, digest: str) -> str | None:
        """The document a mailbox message with this content hash became; None if new."""
        row = self.db.execute("SELECT doc_id FROM mailbox WHERE hash = ?", (digest,)).fetchone()
        return row[0] if row else None

    def remember_message(self, digest: str, doc_id: str, name: str) -> None:
        """Note a mailbox message, so the same content is not read twice."""
        with self.db:
            self.db.execute(
                "INSERT INTO mailbox VALUES (?, ?, ?, ?)", (digest, doc_id, name, now_iso())
            )

    def last_message_at(self) -> str | None:
        """When the mailbox last delivered a message."""
        return self.db.execute("SELECT MAX(at) FROM mailbox").fetchone()[0]  # type: ignore[no-any-return]

    # ---- search ----

    def search(self, q: str) -> list[SearchHit]:
        """Prefix full-text search over documents, orders, suppliers and items, grouped by kind."""
        match = fts_query(q)
        if match is None:
            return []
        rows = self.db.execute(
            "SELECT kind, ref, title, subtitle, snippet(search, 4, '', '', '…', 12) FROM search"
            " WHERE search MATCH ? ORDER BY rank LIMIT 200",
            (match,),
        ).fetchall()
        exact = q.strip()
        hits = [
            SearchHit(kind=r[0], id=r[1], title=r[2], subtitle=r[3], snippet=_one_line(r[4]))
            for r in rows
        ]
        first = sorted(
            hits, key=lambda h: (h.kind != "order" or h.id != exact, _KINDS.index(h.kind))
        )
        kept: list[SearchHit] = []
        for hit in first:
            if sum(1 for k in kept if k.kind == hit.kind) < _PER_KIND and len(kept) < _MAX_HITS:
                kept.append(hit)
        return kept

    # ---- reset ----

    def wipe(self) -> None:
        """Delete every document, activity entry and ERP confirmation; orders stay as ordered."""
        with self.db:
            for table in (
                "documents",
                "activity",
                "confirmations",
                "audit_log",
                "bookings",
                "mailbox",
            ):
                self.db.execute(f"DELETE FROM {table}")  # noqa: S608  fixed table names
            self.db.execute("DELETE FROM search WHERE kind = 'document'")
            self.db.execute("UPDATE po_lines SET confirmed_date = NULL, date_status = 'none'")


def summary(row: sqlite3.Row) -> DocumentSummary:
    """The inbox line of one stored document."""
    return DocumentSummary(
        id=row["id"],
        received_at=row["received_at"],
        filename=row["filename"],
        supplier=row["supplier"],
        po_number=row["po_number"],
        title=row["title"],
        status=row["status"],
        lines=row["lines"],
        changed_lines=row["changed_lines"],
        flags=json.loads(row["flags"]),
        reader=row["reader"],
        source=row["source"],
        confidence=round(row["confidence"], 3),
        handled_by=row["handled_by"],
        erp=_booking(row),
        outbox=_outbox(row),
    )


def _booking(row: sqlite3.Row) -> Booking | None:
    if row["booked_at"] is None:
        return None
    return Booking(booked_at=row["booked_at"], lines=len(json.loads(row["booked_lines"])))


def _outbox(row: sqlite3.Row) -> Outbox | None:
    """The email to the supplier, once it went to the outbox."""
    saved = json.loads(row["saved_email"]) if row["saved_email"] else None
    return Outbox.model_validate(saved) if saved and saved.get("sent_at") else None


def _one_line(snippet: str | None) -> str | None:
    """A search snippet on one line (document text has line breaks)."""
    text = " ".join((snippet or "").split())
    return text or None
