"""Assemble the API answers that combine several stored parts: document detail and orders."""

import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from poagent.api.events import Broadcast
from poagent.api.feed import Feed
from poagent.api.mailbox import Mailbox
from poagent.api.worker import Worker, stage
from poagent.config import Config
from poagent.models import CaseRun, PurchaseOrder
from poagent.pipeline import STAGES
from poagent.shapes import (
    DocumentDetail,
    DocumentView,
    DraftEmail,
    OrderDetail,
    OrderSummary,
    Page,
    Stage,
)
from poagent.store import Store, summary
from poagent.views import current_decision, order_lines, order_summary

DOC_ID = re.compile(r"^doc_[0-9A-HJKMNP-TV-Z]{26}$")


@dataclass
class Services:
    """What the routes share: config, store, worker, the agent's connectors, the seed cases and
    the clock (injected so tests never depend on the time of day)."""

    config: Config
    store: Store
    worker: Worker
    cases: list[Path]
    broadcast: Broadcast
    mailbox: Mailbox
    feed: Feed
    clock: Callable[[], datetime]


def row_of(app: Services, doc_id: str) -> sqlite3.Row:
    """The stored document, or 404; the id is checked against its pattern first."""
    row = app.store.row(doc_id) if DOC_ID.match(doc_id) else None
    if row is None:
        raise HTTPException(404, "There is no such document.")
    return row


def date_statuses(app: Services, po: PurchaseOrder) -> dict[int, str]:
    """The ERP date status of every line of an order."""
    return {pl.line_no: app.store.erp.date_row(po.po_number, pl.line_no)[2] for pl in po.lines}


def order_view(app: Services, po: PurchaseOrder, statuses: list[str]) -> OrderSummary:
    """One order with its state, from the ERP and its documents' statuses."""
    suppliers = {s.supplier_id: s.name for s in app.worker.master.suppliers}
    latest = app.store.erp.earlier(po.po_number)
    name = suppliers.get(po.supplier_id, po.supplier_id)
    return order_summary(po, name, latest, date_statuses(app, po), statuses)


def order_detail(app: Services, po: PurchaseOrder) -> OrderDetail:
    """An order's lines (requested versus confirmed) and the documents for it."""
    docs = app.store.for_order(po.po_number)
    head = order_view(app, po, [d.status for d in docs]).model_dump(exclude={"lines"})
    lines = order_lines(po, app.store.erp.earlier(po.po_number), date_statuses(app, po))
    return OrderDetail(**head, lines=lines, documents=docs)


def detail(app: Services, doc_id: str) -> DocumentDetail:
    """Everything the confirmation screen shows for one document."""
    row = row_of(app, doc_id)
    doc = summary(row)
    base = doc.model_dump(exclude={"lines"})
    if row["view_json"] is None:
        return _unread(app, row, base)
    view = DocumentView.model_validate_json(row["view_json"])
    run = CaseRun.model_validate_json(row["run_json"])
    saved = json.loads(row["saved_email"]) if row["saved_email"] else None
    order = app.store.order(view.po_number) if view.po_number else None
    statuses = app.store.statuses_by_order().get(order.po_number, []) if order else []
    activity = app.store.activity(doc_id)
    return DocumentDetail(
        **base,
        decision=current_decision(doc, view, activity),
        changes=view.changes,
        lines=view.lines,
        email_text=run.document.email_text,
        quotes=view.quotes,
        pages=[Page.model_validate(p) for p in json.loads(row["pages_json"])],
        attachment_url=_file_url(row),
        hidden_instruction=view.hidden_instruction,
        draft_email=DraftEmail(**saved) if saved else view.draft_email,
        stages=[stage(t) for t in run.stages],
        activity=activity,
        order=order_view(app, order, statuses) if order else None,
    )


def _file_url(row: sqlite3.Row) -> str | None:
    return f"/api/documents/{row['id']}/file" if row["main_file"] else None


def _unread(app: Services, row: sqlite3.Row, base: dict[str, Any]) -> DocumentDetail:
    """A document still being read, or one whose processing failed."""
    email_file = Path(row["case_dir"]) / "email.txt"
    failed = row["status"] == "failed"
    return DocumentDetail(
        **base,
        decision="The document could not be processed."
        if failed
        else "The document is being read.",
        changes=[],
        lines=[],
        email_text=email_file.read_text(encoding="utf-8") if email_file.is_file() else "",
        quotes=[],
        pages=[],
        attachment_url=_file_url(row),
        hidden_instruction=None,
        draft_email=None,
        stages=[Stage(name=n, status="pending", summary="", ms=None) for n in STAGES],
        activity=app.store.activity(row["id"]),
        order=None,
    )


def replay(found: DocumentDetail, done: str) -> Iterator[str]:
    """SSE for a document read before this server started: its stages, then done."""
    for item in found.stages:
        yield f"event: stage\ndata: {item.model_dump_json()}\n\n"
    yield f"event: done\ndata: {done}\n\n"
