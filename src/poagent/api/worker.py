"""Background processing: read each document with the pipeline, store the result, stream progress.

The worker adds no decision logic: it picks the reader, calls `pipeline.run_document`, records
what the decision allows in the mock ERP, and builds the view and the page boxes.
"""

import json
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import structlog
from pydantic import BaseModel

from poagent import boxes
from poagent.api.agent import Agent
from poagent.api.intake import Intake, email_date, write_case
from poagent.confidence import CalibrationTable
from poagent.config import Config
from poagent.eval.run import static_profiles
from poagent.extract import reader_phrase
from poagent.ingest import ingest_case
from poagent.llm import BudgetExceededError
from poagent.models import CaseRun, ConfirmationRecord, PurchaseOrder, StageTrace
from poagent.pipeline import RunContext, build_context, relink, run_document, scan_images
from poagent.shapes import DocumentView, Page, Quote, Stage, Status
from poagent.store import Store, now_iso, summary
from poagent.views import (
    ROUTE_STATUS,
    build_view,
    document_number,
    earlier_label,
    saved_values,
    sender_supplier,
)

log = structlog.get_logger()
ReaderKind = Literal["live", "cached", "rule"]
RULE_READER = "rule-based reader"
MODEL_CALIBRATION = Path("reports/model/calibration.json")  # fitted for the model reader on dev
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_KEEP_ALIVE_S = 15.0


def new_id() -> str:
    """'doc_' and a ULID: 48 bits of milliseconds and 80 random bits, so ids sort by time."""
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return "doc_" + "".join(_CROCKFORD[(value >> (5 * i)) & 31] for i in reversed(range(26)))


_SKIPPED = {"not needed": "Not needed"}


def stage(trace: StageTrace) -> Stage:
    """A pipeline stage trace as the API shows it; a stage a stopped run skipped says so plainly."""
    summary = trace.summary
    if trace.status == "skipped":
        summary = _SKIPPED.get(summary, "Not run: an earlier step stopped the check")
    return Stage(name=trace.name, status=trace.status, summary=summary, ms=round(trace.ms, 1))


class Events:
    """Per-document event log for Server-Sent Events; late subscribers get everything so far."""

    def __init__(self) -> None:
        self._log: dict[str, list[tuple[str, str]]] = {}
        self._changed = threading.Condition()

    def publish(self, doc_id: str, kind: str, payload: BaseModel | dict[str, Any]) -> None:
        """Add one event and wake the subscribers."""
        data = payload.model_dump_json() if isinstance(payload, BaseModel) else json.dumps(payload)
        with self._changed:
            self._log.setdefault(doc_id, []).append((kind, data))
            self._changed.notify_all()

    def known(self, doc_id: str) -> bool:
        """True if this server process has events for the document."""
        with self._changed:
            return doc_id in self._log

    def stream(self, doc_id: str) -> Iterator[str]:
        """SSE text: every event so far, then new ones until `done` or `error`."""
        seen = 0
        while True:
            with self._changed:
                if len(self._log.get(doc_id, [])) <= seen:
                    self._changed.wait(_KEEP_ALIVE_S)
                new = self._log.get(doc_id, [])[seen:]
            if not new:
                yield ": keep-alive\n\n"
                continue
            seen += len(new)
            yield "".join(f"event: {kind}\ndata: {data}\n\n" for kind, data in new)
            if new[-1][0] in ("done", "error"):
                return


class Worker:
    """Reads documents in a thread pool (cfg.app.workers at a time) and stores the results."""

    def __init__(
        self, store: Store, cfg: Config, agent: Agent, *, live: bool, clock: Callable[[], datetime]
    ) -> None:
        self.store, self.cfg, self.agent, self.clock = store, cfg, agent, clock
        self.uploads = Path(cfg.app.uploads_dir)
        self.events = Events()
        self.pool = ThreadPoolExecutor(cfg.app.workers, thread_name_prefix="reader")
        self.contexts = {"rule": _context(cfg, "rule"), "cached": _context(cfg, "cached")}
        if live:
            self.contexts["live"] = _context(cfg, "live")
        self.master = self.contexts["rule"].master
        self.profiles = static_profiles(self.master, cfg)  # the static evaluation: every mode auto

    @property
    def upload_reader(self) -> ReaderKind:
        """The model reader when a key is set, else the rule reader."""
        return "live" if "live" in self.contexts else "rule"

    def reader_label(self, kind: str) -> str:
        """The reader as the documents show it."""
        if kind == "rule":
            return RULE_READER
        models = " + ".join([self.cfg.models.extract_primary, self.cfg.models.extract_secondary])
        return models if kind == "live" else f"{models} (recorded replies)"

    def reader_phrase(self, kind: str) -> str:
        """The reader in plain words for the activity log; the exact ids stay in `reader`."""
        if kind == "rule":
            return reader_phrase([])
        models = [self.cfg.models.extract_primary, self.cfg.models.extract_secondary]
        recorded = ", using their recorded replies" if kind == "cached" else ""
        return f"{reader_phrase(models)}{recorded}"

    def context(self, kind: str, history: list[ConfirmationRecord]) -> RunContext:
        """The reader's context with the supplier profiles and the earlier confirmations."""
        update = {"profiles": self.profiles, "history": history}
        return self.contexts[kind].model_copy(update=update)

    # ---- intake ----

    def add(
        self,
        doc_id: str,
        received: datetime,
        filename: str | None,
        source: str,
        case_dir: Path,
        main_file: Path | None,
        note: str,
    ) -> None:
        """Register a document whose case folder is written; it is read later. Its supplier is
        known from the sender's mail domain (vendor master) before it is read."""
        email = case_dir / "email.txt"
        sender = (
            sender_supplier(email.read_text(encoding="utf-8"), self.master)
            if email.is_file()
            else None
        )
        at = received.isoformat(timespec="seconds")
        self.store.add_document(
            doc_id, at, filename, source, case_dir, main_file, sender.name if sender else None
        )
        self.store.log(doc_id, "system", note)

    def accept(self, intake: Intake, source: str, note: str) -> str:
        """Write the case folder, register the document and queue it; returns its id.

        The day received is the email's Date header when it has one (when the supplier sent it,
        so earlier and later confirmations stay in order), else today.
        """
        doc_id, now = new_id(), self.clock()
        received = email_date(intake.email_text) or now.date()
        case_dir, main = write_case(intake, self.uploads / doc_id, received)
        self.add(doc_id, now, main.name if main else None, source, case_dir, main, note)
        if intake.ignored:
            skipped = ", ".join(intake.ignored)
            self.store.log(
                doc_id, "system", f"Only the first attachment is read; not read: {skipped}."
            )
        self.submit(doc_id)
        return doc_id

    def submit(self, doc_id: str) -> Future[None]:
        """Queue one document."""
        return self.pool.submit(self.process, doc_id)

    def seed(self, cases: list[Path]) -> Future[None]:
        """Copy each case (never its truth.json) and read them one after the other.

        The documents arrive in the given order, spread over the last `feed.seed_hours` ("this
        morning so far"), and the policy handles each as it would have then. Each seed case is
        decided on its own, as in the static evaluation: the demo cases reuse orders across
        unrelated scenarios, so a shared history would invent contradictions. Their
        confirmations are still recorded, so later messages are compared with them.
        """
        now, span = self.clock(), timedelta(hours=self.cfg.feed.seed_hours)
        ids = []
        for i, case in enumerate(cases):
            at = now - span + span * (i + 1) / (len(cases) + 1)
            ids.append(self._copy_case(case, at))
        return self.pool.submit(self._process_all, ids)

    def _process_all(self, ids: list[str]) -> None:
        for doc_id in ids:
            self.process(doc_id)

    def _copy_case(self, case: Path, at: datetime) -> str:
        doc_id = new_id()
        target = self.uploads / doc_id / case.name
        target.mkdir(parents=True)
        for name in ("email.txt", "po.json", "attachment.pdf", "attachment.txt", "attachment.png"):
            if (case / name).is_file():
                shutil.copy(case / name, target / name)
        if (case / "meta.json").is_file():  # the day the case says it was sent
            shutil.copy(case / "meta.json", target / "meta.json")
        else:
            (target / "meta.json").write_text(json.dumps({"received_on": at.date().isoformat()}))
        main = boxes.attachment_of(target) or target / "email.txt"
        self.add(doc_id, at, None, "seed", target, main, "Received by email.")
        return doc_id

    # ---- reading ----

    def process(self, doc_id: str) -> None:
        """Read, decide and store one document; any crash becomes a failed document."""
        try:
            row = self.store.row(doc_id)
            if row is None:
                return
            seed = row["source"] == "seed"
            kind: ReaderKind = "cached" if seed else self.upload_reader
            history = [] if seed else self.store.erp.history()
            run, kind, why = self._read(doc_id, Path(row["case_dir"]), kind, history)
            if row["source"] in ("seed", "mailbox"):  # the number printed on it, never "mail-…"
                self.store.set_filename(doc_id, _seed_filename(run, row["main_file"]))
            self._store(doc_id, run, kind, Path(row["case_dir"]), history)
            self._log_read(doc_id, run, kind, why)
            self._handle(doc_id, row["received_at"] if seed else None)
            for trace in run.stages:
                if trace.status == "skipped":
                    self.events.publish(doc_id, "stage", stage(trace))
            self.events.publish(doc_id, "done", summary(self.store.row(doc_id)))  # type: ignore[arg-type]
        except Exception as error:  # thread boundary: a crash must not leave it "processing"
            log.exception("processing_failed", doc=doc_id)
            self.store.fail(doc_id, "Could not be processed")
            self.store.log(
                doc_id,
                "system",
                f"Processing failed: an internal error ({type(error).__name__}); "
                "the server log has the details.",
            )
            self.events.publish(
                doc_id, "error", {"message": "The document could not be processed."}
            )

    def _handle(self, doc_id: str, seeded_at: str | None) -> None:
        """The autonomy policy acts; a seed acts a minute after it 'arrived' this morning."""
        if seeded_at is None:
            self._note_reply(doc_id, now_iso())
            self.agent.handle(doc_id, now_iso())
            return
        at = (datetime.fromisoformat(seeded_at) + timedelta(minutes=1)).isoformat()
        self._note_reply(doc_id, at)
        self.agent.handle(doc_id, at)
        self.store.backdate(doc_id, at)

    def _note_reply(self, doc_id: str, at: str) -> None:
        """A message for an order the agent asked about is the supplier's reply: say so."""
        row = self.store.row(doc_id)
        po_number = row["po_number"] if row else None
        if not po_number:
            return
        asked = [
            d
            for d in self.store.for_order(po_number)
            if d.status == "waiting_supplier" and d.id != doc_id
        ]
        if not asked:
            return
        self.store.log(
            doc_id, "system", f"The supplier replied to our query about order {po_number}.", at
        )
        for query in asked:
            self.store.log(
                query.id, "system", f"The supplier's reply arrived: document {doc_id}.", at
            )

    def _read(
        self, doc_id: str, case_dir: Path, kind: ReaderKind, history: list[ConfirmationRecord]
    ) -> tuple[CaseRun, ReaderKind, str | None]:
        """Run the pipeline; if the model reader fails or takes longer than
        `autonomy.read_timeout_s`, read again with the rule reader."""
        started = time.perf_counter()
        doc = ingest_case(case_dir, self.cfg)
        ingest_ms = (time.perf_counter() - started) * 1000
        find = self.store.order
        late = threading.Event()  # set when a model read is given up: its progress is not shown

        def publish(trace: StageTrace) -> None:
            self.events.publish(doc_id, "stage", stage(trace))

        def progress(trace: StageTrace) -> None:
            if not late.is_set():
                publish(trace)

        def read() -> CaseRun:
            ctx = self.context(kind, history)
            images = scan_images(doc, case_dir, ctx)
            return run_document(
                doc, find, ctx, images=images, ingest_ms=ingest_ms, progress=progress
            )

        if kind == "rule":
            return read(), kind, None
        try:
            run = self._within_limit(doc_id, read, late)
            limit = self.cfg.autonomy.read_timeout_s
            why = model_problem(run, kind) if run else f"they took longer than {limit:g} seconds"
        except BudgetExceededError as error:
            log.warning("model_budget", doc=doc_id, error=str(error)[:200])
            run, why = None, "the model budget is used up"
        if run is not None and why is None:
            return run, kind, None
        rerun = run_document(
            doc, find, self.context("rule", history), ingest_ms=ingest_ms, progress=publish
        )
        return rerun, "rule", why

    def _within_limit(
        self, doc_id: str, read: Callable[[], CaseRun], late: threading.Event
    ) -> CaseRun | None:
        """The model read on its own thread; None if it is not done within the time limit. A
        thread cannot be stopped, so a late read finishes in the background, unused."""
        result: Future[CaseRun] = Future()

        def job() -> None:
            try:
                result.set_result(read())
            except Exception as error:  # handed to the waiting reader, which handles it
                result.set_exception(error)

        threading.Thread(target=job, daemon=True, name=f"model-read-{doc_id}").start()
        try:
            return result.result(timeout=self.cfg.autonomy.read_timeout_s)
        except TimeoutError:
            late.set()
            log.warning("model_read_timeout", doc=doc_id, limit_s=self.cfg.autonomy.read_timeout_s)
            return None

    def _store(
        self,
        doc_id: str,
        run: CaseRun,
        kind: str,
        case_dir: Path,
        history: list[ConfirmationRecord],
    ) -> DocumentView:
        """Record what the decision allows, build the view and boxes, save it all."""
        follow_up = run.po is not None and any(
            r.po_number == run.po.po_number and r.doc_id != run.case_id for r in history
        )
        if run.po is not None and run.document.received_on is not None:
            self.store.erp.record_run(run, run.document.received_on)
        files = self.store.filenames_by_case()
        earlier = {r.doc_id: earlier_label(r.received_on, files.get(r.doc_id)) for r in history}
        view = build_view(run, self.master, self.cfg, follow_up=follow_up, earlier=earlier)
        pages, quotes = self._pages(doc_id, case_dir, run, view)
        view = view.model_copy(update={"quotes": quotes})
        status: Status = ROUTE_STATUS[run.decision.route]
        self.store.save_result(doc_id, run, view, pages, self.reader_label(kind), kind, status)
        return view

    def _pages(
        self, doc_id: str, case_dir: Path, run: CaseRun, view: DocumentView
    ) -> tuple[list[Page], list[Quote]]:
        """Page images (rendered once) and the boxes placed on them from the quotes."""
        attachment = boxes.attachment_of(case_dir)
        hidden = (
            [
                Quote(
                    text=view.hidden_instruction,
                    field="hidden_instruction",
                    line=None,
                    verified=True,
                )
            ]
            if view.hidden_instruction
            else []
        )
        if attachment is None:
            _, placed = boxes.place_boxes(view.quotes, [], run.document.email_text)
            return [], placed
        out = self.uploads / doc_id / "pages"
        sizes = boxes.render_pages(attachment, out, self.cfg.app.page_dpi)
        words = boxes.page_words(attachment, run.document, self.cfg, out / "words.json")
        found, placed = boxes.place_boxes(view.quotes + hidden, words, run.document.email_text)
        pages = [
            Page(
                page=n,
                image_url=f"/api/documents/{doc_id}/pages/{n}.png",
                width=w,
                height=h,
                boxes=[b for b in found if b.page == n],
            )
            for n, (w, h) in enumerate(sizes, 1)
        ]
        return pages, placed[: len(view.quotes)]

    def _log_read(self, doc_id: str, run: CaseRun, kind: str, why: str | None) -> None:
        if why:
            self.store.log(
                doc_id,
                "system",
                f"The AI models could not be used ({why}), so the offline reader read it.",
            )
        self.store.log(doc_id, "system", f"Read by {self.reader_phrase(kind)}.")
        row = self.store.row(doc_id)
        self.store.log(doc_id, "system", f"Decision: {row['title'] if row else ''}.")
        recorded = sorted(
            d.po_line_no
            for d in run.decision.line_decisions
            if d.record_confirmed and d.po_line_no is not None
        )
        if recorded and run.po:
            self.store.log(doc_id, "system", saved_values(recorded))

    # ---- re-deciding ----

    def link(self, doc_id: str, po: PurchaseOrder) -> None:
        """Decide a read document again against another order; the extraction is kept."""
        row = self.store.row(doc_id)
        if row is None or row["run_json"] is None:
            raise KeyError(doc_id)
        run = CaseRun.model_validate_json(row["run_json"])
        history = self.store.erp.history()
        new = relink(run, po, self.context(row["reader_kind"], history))
        self._store(doc_id, new, row["reader_kind"], Path(row["case_dir"]), history)
        self.store.log(doc_id, "buyer", f"Linked to order {po.po_number}.")
        updated = self.store.row(doc_id)
        self.store.log(doc_id, "system", f"Decision: {updated['title'] if updated else ''}.")
        self.agent.handle(doc_id, now_iso())


def model_problem(run: CaseRun, kind: str) -> str | None:
    """Why a model run must be read again with the rule reader; None if both passes worked.

    The reason is plain text for the activity log; the model's error stays in the server log.
    """
    extract = next((s for s in run.stages if s.name == "extract"), None)
    if extract is None or extract.status == "skipped":
        return None
    if extract.status == "fail":
        return (
            "this sample has no recorded AI answer"
            if kind == "cached"
            else ("the model service did not give a usable answer")
        )
    if int(extract.detail.get("passes", 2)) < 2:
        return "only one of the two model passes gave a result"
    return None


def _context(cfg: Config, mode: Literal["rule", "cached", "live"]) -> RunContext:
    reader_cfg = cfg.model_copy(deep=True)
    reader_cfg.extractor.mode = mode
    if mode == "rule":
        return build_context(reader_cfg)
    table = MODEL_CALIBRATION
    calibration = (
        CalibrationTable.model_validate_json(table.read_text()) if table.is_file() else None
    )
    return build_context(
        reader_cfg,
        calibration=calibration or CalibrationTable(),
        mode="live" if mode == "live" else "replay",
    )


def _seed_filename(run: CaseRun, main_file: str | None) -> str | None:
    """'AB-2027-50200.pdf' for a seed whose attachment prints a document number; else none."""
    number = document_number(run.document.attachment_text)
    return f"{number}{Path(main_file).suffix}" if number and main_file else None
