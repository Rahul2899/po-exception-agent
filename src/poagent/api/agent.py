"""The agent's hands: book to the ERP, send queries to the outbox, and the person's actions.

`autonomy.choose` decides which action follows the pipeline's route; this module carries it out
and logs it with the confidence and the rule. Record is not accept: a booking stores the
supplier's values as confirmations; the PO price and quantity are never changed (the ERP
trigger refuses it). The outbox is simulated: each query is written as an .eml file.
"""

import os
import sqlite3
from collections.abc import Callable
from datetime import date
from email.message import EmailMessage
from pathlib import Path

from poagent.autonomy import choose
from poagent.config import Config
from poagent.models import CaseRun
from poagent.shapes import DocumentView, DraftEmail, HandledBy
from poagent.store import Store, now_iso
from poagent.views import line_count, own_address, saved_values


def booked_lines(run: CaseRun) -> list[int]:
    """The PO lines this confirmation confirms (the ones a booking covers)."""
    return sorted(
        m.po_line_no
        for m in run.matches
        if m.po_line_no is not None and m.confirmation_index is not None
    )


def _query_checked(run: CaseRun) -> bool:
    draft = next((s for s in run.stages if s.name == "draft"), None)
    return draft is not None and draft.status == "ok"


class Agent:
    """Carries out the autonomy policy and the person's actions on stored documents."""

    def __init__(self, store: Store, cfg: Config, on_asked: Callable[[str], None]) -> None:
        """`on_asked(po_number)` hears every query sent (the feed schedules the reply)."""
        self.store, self.cfg, self.on_asked = store, cfg, on_asked
        self.outbox = Path(cfg.autonomy.outbox_dir)

    def handle(self, doc_id: str, at: str) -> None:
        """After the pipeline decided: book, ask the supplier, or leave it for a person."""
        row = self.store.row(doc_id)
        if row is None or row["run_json"] is None:
            return
        run = CaseRun.model_validate_json(row["run_json"])
        query = DocumentView.model_validate_json(row["view_json"]).draft_email
        step = choose(
            run.decision.route,
            run.decision.confidence,
            has_order=run.po is not None,
            query_ready=query is not None and _query_checked(run),
            has_recipient=query is not None and query.to is not None,
            policy=self.cfg.autonomy,
        )
        why = f"confidence {run.decision.confidence:.2f}; rule: {step.rule}"
        if step.action == "book":
            lines = self._book(row, run, "agent", at)
            self.store.set_status(doc_id, "posted", "agent")
            self.store.log(doc_id, "system", f"Booked to ERP: {line_count(lines)}, {why}.", at)
        elif step.action == "ask_supplier" and query is not None:
            self.send(row, query, "agent", at)
            self.store.log(doc_id, "system", f"Asked the supplier: {query.subject} ({why}).", at)
        else:
            self.store.set_status(doc_id, "needs_review", None)
            self.store.log(doc_id, "system", f"Waiting for you: {row['title']} ({why}).", at)

    def _book(self, row: sqlite3.Row, run: CaseRun, actor: str, at: str) -> int:
        """Book the confirmed lines; a booking already in force is replaced, never doubled."""
        self.store.erp.unbook(row["id"], actor, at)
        lines = booked_lines(run)
        if run.po is not None and lines:
            self.store.erp.book(row["id"], run.po.po_number, lines, actor, at)
        return len(lines)

    def send(self, row: sqlite3.Row, query: DraftEmail, who: HandledBy, at: str) -> None:
        """Write the query to the outbox and wait for the supplier's answer."""
        message = EmailMessage()
        sender = own_address(CaseRun.model_validate_json(row["run_json"]).document.email_text)
        for name, value in (("From", sender), ("To", query.to), ("Subject", query.subject)):
            if value:
                message[name] = value
        message["X-Plumbline-Document"] = row["id"]
        message.set_content(query.body)
        self.outbox.mkdir(parents=True, exist_ok=True)
        part = self.outbox / f".{row['id']}.eml.part"
        part.write_bytes(message.as_bytes())
        os.replace(part, self.outbox / f"{row['id']}.eml")  # never a half-written email
        sent = query.model_dump() | {"sent_at": at}
        self.store.set_status(row["id"], "waiting_supplier", who, sent)
        if row["po_number"]:
            self.on_asked(row["po_number"])

    # ---- a person's actions ----

    def approve(self, row: sqlite3.Row, note: str) -> None:
        """A person approves the proposal: the supplier's values are recorded and booked."""
        run = CaseRun.model_validate_json(row["run_json"])
        touched = self.store.erp.buyer_decision(run, "accepted", date.today())
        lines = self._book(row, run, "buyer", now_iso())
        self.store.set_status(row["id"], "approved", "person")
        saved = f" {saved_values(touched)}" if touched else ""
        self.store.log(
            row["id"], "buyer", f"Approved; booked to ERP: {line_count(lines)}.{saved}{note}"
        )

    def reject(self, row: sqlite3.Row, note: str) -> None:
        """A person rejects the confirmation; a booking in force is undone."""
        run = CaseRun.model_validate_json(row["run_json"])
        self.store.erp.buyer_decision(run, "rejected", date.today())
        undone = self.store.erp.unbook(row["id"], "buyer", now_iso())
        self.store.set_status(row["id"], "rejected", "person")
        booking = " The ERP booking was undone." if undone else ""
        self.store.log(row["id"], "buyer", f"Rejected the confirmation.{booking}{note}")

    def reopen(self, row: sqlite3.Row, note: str) -> None:
        """Undo the last action (the agent's or a person's): it waits for a person again."""
        undone = self.store.erp.unbook(row["id"], "buyer", now_iso())
        self.store.set_status(row["id"], "needs_review", None)
        booking = " The ERP booking was undone." if undone else ""
        self.store.log(row["id"], "buyer", f"Reopened.{booking}{note}")
