"""The Plumbline API (PRODUCT_CONTRACT.md and its addendum "autonomous operation"): the agent's
overview and live events, inbox, document detail, a person's actions, orders, search, samples,
manual upload and the quality summary. The routes add no decision logic: the pipeline decides,
`autonomy.choose` picks the action that follows, `api.agent` carries it out.

Uploaded content is data: size-capped, type-checked, parsed and never executed. Ids in paths
are checked against a pattern and the store before any file is touched.
"""

import json
import os
import re
import shutil
import sqlite3
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from poagent import __version__
from poagent.api import samples
from poagent.api.agent import Agent
from poagent.api.details import Services, detail, order_detail, order_view, replay, row_of
from poagent.api.events import Broadcast
from poagent.api.feed import Feed, pool_cases, seed_cases
from poagent.api.intake import Intake, IntakeError, Upload, read_upload
from poagent.api.mailbox import Mailbox
from poagent.api.worker import Worker
from poagent.config import Config, load_config
from poagent.llm import key_available
from poagent.models import ExceptionType, POLine, PurchaseOrder, SupplierProfile
from poagent.shapes import (
    Connector,
    DocumentDetail,
    DraftEmail,
    FeedState,
    Last24h,
    OrderDetail,
    Overview,
    Sample,
    Status,
)
from poagent.store import Store, now_iso, summary

CLIENT_HEADER = "X-Plumbline-Client"  # the web app sends it on every POST; a bare form cannot
LOCAL_ORIGIN = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
PO_NUMBER = re.compile(r"^\d{6,12}$")
REPORTS = Path("reports")
RECENT = 30  # activity entries on the overview
WINDOW = timedelta(hours=24)  # the overview counts a rolling window, never a calendar day
OPEN = {"needs_review", "waiting_supplier"}
ALLOWED = {  # action -> statuses it may start from; anything else is 409
    "approve": OPEN,
    "accept": OPEN,  # the upload-first name of "approve"
    "reject": OPEN | {"posted"},
    "ask_supplier": OPEN,
    "reopen": {"posted", "approved", "rejected", "waiting_supplier"},
    "link": OPEN,
}
VERB = {
    "approve": "approved",
    "accept": "approved",
    "reject": "rejected",
    "ask_supplier": "sent to the supplier",
    "reopen": "reopened",
    "link": "linked to another order",
}


class EmailBody(BaseModel):
    subject: str = Field(max_length=300)
    body: str = Field(max_length=20_000)


class ActionRequest(BaseModel):
    action: Literal["approve", "accept", "reject", "ask_supplier", "reopen"]
    note: str | None = Field(default=None, max_length=2000)
    email: EmailBody | None = None


class LinkRequest(BaseModel):
    po_number: str = Field(max_length=40)


class FeedRequest(BaseModel):
    running: bool


class CreateOrderLine(BaseModel):
    description: str = Field(min_length=2, max_length=200)
    quantity: Decimal = Field(gt=0, le=Decimal("10000000"))
    unit: Literal["PCE", "KG", "TNE"] = "KG"
    unit_price: Decimal = Field(gt=0, le=Decimal("1000000"))
    currency: Literal["EUR", "GBP", "USD"] = "EUR"
    requested_date: date
    criticality: Literal["A", "B", "C"] = "B"
    material_id: str | None = Field(default=None, max_length=40)


class CreateOrderRequest(BaseModel):
    po_number: str = Field(max_length=20)
    supplier_name: str = Field(min_length=2, max_length=120)
    po_date: date | None = None
    lines: list[CreateOrderLine] = Field(min_length=1, max_length=10)
    trusted_supplier: bool = True


def services(request: Request) -> Services:
    """The app's shared services."""
    return request.app.state.services  # type: ignore[no-any-return]


def own_client(request: Request) -> None:
    """POSTs change state and may spend money: only our web app may send them."""
    origin = request.headers.get("origin")
    if origin and not re.match(LOCAL_ORIGIN, origin):
        raise HTTPException(403, "This origin may not change anything here.")
    if not request.headers.get(CLIENT_HEADER):
        raise HTTPException(403, f"Missing {CLIENT_HEADER} header.")


App = Annotated[Services, Depends(services)]
router = APIRouter(prefix="/api")
posting = APIRouter(prefix="/api", dependencies=[Depends(own_client)])


def all_orders(cfg: Config) -> list[PurchaseOrder]:
    """The orders in data/pos plus the orders that exist only inside a case (seeds and feed)."""
    root = Path(cfg.data.root)
    files = sorted((root / "pos").glob("*.json"))
    files += sorted((root / "cases").glob("*/*/po.json"))
    return [PurchaseOrder.model_validate_json(f.read_text()) for f in files]


def create_app(
    cfg: Config | None = None,
    *,
    live: bool | None = None,
    cases: list[Path] | None = None,
    feed: bool = False,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FastAPI:
    """Build the app. Tests pass a config with temp paths, `live=False`, a few cases and a clock."""
    config = cfg or load_config()
    broadcast = Broadcast()
    store = Store(Path(config.app.db_path), on_event=broadcast.publish)
    root = Path(config.data.root)
    seeds = seed_cases(root, config.feed) if cases is None else cases
    pool = pool_cases(root, {c.name for c in seeds}, config.feed.demo_every)
    live_feed = Feed(store, config, pool, running=feed)
    agent = Agent(store, config, live_feed.supplier_asked)
    worker = Worker(
        store, config, agent, live=key_available() if live is None else live, clock=clock
    )
    store.load_orders(all_orders(config), worker.master)
    mailbox = Mailbox(store, worker, config)
    shared = Services(config, store, worker, seeds, broadcast, mailbox, live_feed, clock)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        for doc_id in store.ids("processing"):  # left over from a stopped server
            worker.submit(doc_id)
        if store.count() == 0:
            worker.seed(shared.cases)
        stop = threading.Event()
        mailbox.start(stop)
        live_feed.start(stop)
        yield
        stop.set()
        worker.pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Plumbline API", version=__version__, lifespan=lifespan)
    app.state.services = shared
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=LOCAL_ORIGIN,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", CLIENT_HEADER],
    )
    app.add_exception_handler(RequestValidationError, _plain_validation_error)  # type: ignore[arg-type]
    app.include_router(router)
    app.include_router(posting)
    return app


async def _plain_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's validation list as one plain sentence (400)."""
    first = error.errors()[0] if error.errors() else {}
    where = " ".join(str(p) for p in first.get("loc", ())[1:]) or "request"
    return JSONResponse({"detail": f"The {where} is not valid."}, status_code=400)


def _check_allowed(row: sqlite3.Row, action: str) -> None:
    if row["status"] not in ALLOWED[action]:
        state = str(row["status"]).replace("_", " ")
        raise HTTPException(409, f"A document that is {state} cannot be {VERB[action]}.")


def _accept_upload(app: Services, intake: Intake, source: str, note: str) -> JSONResponse:
    """Register the document and queue it: 202 with its id."""
    return JSONResponse({"id": app.worker.accept(intake, source, note)}, status_code=202)


# ---- the agent: overview, live events, feed ---------------------------------------------------


def _last_24h(rows: list[sqlite3.Row]) -> Last24h:
    statuses = [r["status"] for r in rows]
    return Last24h(
        received=len(rows),
        handled_automatically=sum(1 for r in rows if r["handled_by"] == "agent"),
        booked=sum(1 for s in statuses if s in ("posted", "approved")),
        asked_supplier=statuses.count("waiting_supplier"),
        needs_review=statuses.count("needs_review"),
    )


@router.get("/overview")
def overview(app: App) -> Overview:
    """What the agent did in the last 24 hours, its connectors, the feed and the latest activity."""
    start = (app.clock() - WINDOW).isoformat(timespec="seconds")
    last_24h = _last_24h(app.store.received_since(start))
    rate = last_24h.handled_automatically / last_24h.received if last_24h.received else 0.0
    mailbox = "connected" if app.mailbox.connected else "paused"
    connectors = [
        Connector(name="Supplier mailbox (demo)", kind="mailbox", status=mailbox,
                  last_event_at=app.store.last_message_at()),
        Connector(name="ERP (demo)", kind="erp", status="connected",
                  last_event_at=app.store.erp.last_booking_at()),
        Connector(name="Outbox to suppliers (demo)", kind="outbox", status="connected",
                  last_event_at=app.store.last_sent_at()),
    ]  # fmt: skip
    return Overview(
        last_24h=last_24h,
        automation_rate=round(rate, 3),
        connectors=connectors,
        feed=FeedState(running=app.feed.running, interval_s=app.config.feed.interval_s),
        recent=app.store.recent(RECENT),
    )


@router.get("/events")
def app_events(app: App) -> StreamingResponse:
    """Server-Sent Events for the whole app: `document` and `activity`, heartbeats when quiet."""
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(
        app.broadcast.stream(), media_type="text/event-stream", headers=headers
    )


@posting.post("/feed")
def set_feed(app: App, body: FeedRequest) -> FeedState:
    """Pause or resume the live feed of supplier emails."""
    app.feed.running = body.running
    return FeedState(running=app.feed.running, interval_s=app.config.feed.interval_s)


# ---- status and documents ------------------------------------------------------------------


@router.get("/status")
def status(app: App) -> dict[str, Any]:
    """Which reader uploads get, how many documents there are, and the agent's booking gate."""
    return {
        "reader": app.worker.reader_label(app.worker.upload_reader),
        "model_ready": "live" in app.worker.contexts,
        "documents": app.store.count(),
        "version": __version__,
        "gate": app.config.autonomy.book_min_confidence,
    }


@router.get("/documents")
def documents(
    app: App,
    status: Status | None = None,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """The inbox, newest first, with counts per status."""
    items, total, counts = app.store.list_documents(status, q, limit, offset)
    return {"items": items, "total": total, "counts": counts}


@posting.post("/documents", status_code=202)
def upload(
    app: App,
    request: Request,
    files: Annotated[list[UploadFile] | None, File(alias="files[]")] = None,
    email_text: Annotated[str, Form(max_length=200_000)] = "",
) -> JSONResponse:
    """Save the files and read them in the background."""
    cap = app.config.intake.max_upload_kb * 1024
    too_big = HTTPException(413, f"The upload is larger than {app.config.intake.max_upload_kb} KB.")
    if int(request.headers.get("content-length") or 0) > cap + 64 * 1024:  # form overhead
        raise too_big
    uploads = [Upload(f.filename or "file", f.file.read(cap + 1)) for f in files or []]
    if sum(len(u.content) for u in uploads) + len(email_text.encode()) > cap:
        raise too_big
    try:
        intake = read_upload(uploads, email_text)
    except IntakeError as error:
        raise HTTPException(error.status, str(error)) from error
    names = ", ".join(u.name for u in uploads) or "pasted email text"
    return _accept_upload(app, intake, "upload", f"Uploaded: {names}.")


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
def document(app: App, doc_id: str) -> DocumentDetail:
    """One document with everything the confirmation screen shows."""
    return detail(app, doc_id)


@router.get("/documents/{doc_id}/events")
def events(app: App, doc_id: str) -> StreamingResponse:
    """Server-Sent Events: a `stage` per finished stage, then `done` or `error`."""
    row = row_of(app, doc_id)
    stream = app.worker.events.stream(doc_id)
    if row["status"] != "processing" and not app.worker.events.known(doc_id):
        stream = replay(detail(app, doc_id), summary(row).model_dump_json())
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(stream, media_type="text/event-stream", headers=headers)


@posting.post("/documents/{doc_id}/actions", response_model=DocumentDetail)
def act(app: App, doc_id: str, body: ActionRequest) -> DocumentDetail:
    """A person's action; each one is saved in the activity log."""
    row = row_of(app, doc_id)
    _check_allowed(row, body.action)
    note = f" Note: {body.note.strip()}" if body.note and body.note.strip() else ""
    if body.action == "ask_supplier":
        _ask_supplier(app, row, body.email, note)
        return detail(app, doc_id)
    agent = app.worker.agent
    actions: dict[str, Callable[[sqlite3.Row, str], None]] = {
        "approve": agent.approve,
        "accept": agent.approve,
        "reject": agent.reject,
        "reopen": agent.reopen,
    }
    actions[body.action](row, note)
    return detail(app, doc_id)


def _ask_supplier(app: Services, row: sqlite3.Row, email: EmailBody | None, note: str) -> None:
    """A person sends the (possibly edited) query to the supplier through the outbox."""
    draft = detail(app, row["id"]).draft_email
    subject = email.subject if email else (draft.subject if draft else f"Order {row['po_number']}")
    body = email.body if email else (draft.body if draft else "")
    query = DraftEmail(to=draft.to if draft else None, subject=subject, body=body)
    app.worker.agent.send(row, query, "person", now_iso())
    app.store.log(row["id"], "buyer", f"Asked the supplier: {subject} (sent to the outbox).{note}")


@posting.post("/documents/{doc_id}/link", response_model=DocumentDetail)
def link(app: App, doc_id: str, body: LinkRequest) -> DocumentDetail:
    """Decide the document again against the order the buyer names."""
    row = row_of(app, doc_id)
    number = body.po_number.strip()
    if not PO_NUMBER.match(number):
        raise HTTPException(400, "Enter an order number of 6 to 12 digits.")
    po = app.store.order(number)
    if po is None:
        raise HTTPException(404, f"Order {number} is not in the system.")
    _check_allowed(row, "link")
    app.worker.link(doc_id, po)
    return detail(app, doc_id)


@router.get("/documents/{doc_id}/file")
def original(app: App, doc_id: str) -> FileResponse:
    """The original attachment (or the email file when there is none)."""
    row = row_of(app, doc_id)
    path = Path(row["main_file"]) if row["main_file"] else None
    if path is None or not path.is_file():
        raise HTTPException(404, "This document has no file.")
    return FileResponse(path, filename=row["filename"] or path.name)


@router.get("/documents/{doc_id}/pages/{n}.png")
def page_image(app: App, doc_id: str, n: int) -> FileResponse:
    """One rendered page."""
    row = row_of(app, doc_id)
    path = Path(app.config.app.uploads_dir) / row["id"] / "pages" / f"{n}.png"
    if not 1 <= n <= len(json.loads(row["pages_json"])) or not path.is_file():
        raise HTTPException(404, "There is no such page.")
    return FileResponse(path, media_type="image/png")


# ---- orders and search ---------------------------------------------------------------------


@router.get("/orders")
def orders(
    app: App, q: str | None = Query(default=None, max_length=100), status: str | None = None
) -> dict[str, Any]:
    """Every order with its state; `q` matches the number or the supplier."""
    by_order = app.store.statuses_by_order()
    found = [order_view(app, po, by_order.get(po.po_number, [])) for po in app.store.orders()]
    text = (q or "").strip().lower()
    items = [
        o
        for o in found
        if (not text or text in o.po_number or text in o.supplier.lower())
        and (not status or o.status == status)
    ]
    return {"items": items, "total": len(items)}


@posting.post("/orders", status_code=201, response_model=OrderDetail)
def create_order(app: App, body: CreateOrderRequest) -> OrderDetail:
    """Create a purchase order in the demo ERP so visitors can test their own confirmations."""
    number = body.po_number.strip()
    if not PO_NUMBER.match(number):
        raise HTTPException(400, "Enter an order number of 6 to 12 digits.")
    raw_supplier = body.supplier_name.strip()
    matched = next(
        (
            s
            for s in app.worker.master.suppliers
            if raw_supplier.casefold() in (s.supplier_id.casefold(), s.name.casefold())
        ),
        None,
    )
    supplier_id = matched.supplier_id if matched else raw_supplier
    display_name = matched.name if matched else raw_supplier
    po_lines = [
        POLine(
            line_no=i,
            material_id=(ln.material_id or f"CUSTOM-{i}").strip(),
            description=ln.description.strip(),
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price=ln.unit_price,
            currency=ln.currency,
            requested_date=ln.requested_date,
            criticality=ln.criticality,
        )
        for i, ln in enumerate(body.lines, 1)
    ]
    po = PurchaseOrder(
        po_number=number,
        supplier_id=supplier_id,
        po_date=body.po_date or app.clock().date(),
        lines=po_lines,
    )
    try:
        app.store.add_order(po, display_name)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    if matched is None:
        mode: Literal["auto", "review"] = "auto" if body.trusted_supplier else "review"
        app.worker.profiles[supplier_id] = SupplierProfile(
            supplier_id=supplier_id,
            kw_weekday=app.config.dates.kw_default_weekday,
            mode={x: mode for x in ExceptionType},
        )
    return order_detail(app, po)


@router.get("/orders/{po_number}", response_model=OrderDetail)
def order(app: App, po_number: str) -> OrderDetail:
    """One order: requested versus confirmed per line, and its documents."""
    po = app.store.order(po_number) if PO_NUMBER.match(po_number) else None
    if po is None:
        raise HTTPException(404, "There is no such order.")
    return order_detail(app, po)


@router.get("/search")
def search(app: App, q: str = Query(default="", max_length=200)) -> dict[str, Any]:
    """Documents (full text), orders, suppliers and items, grouped by kind."""
    return {"hits": app.store.search(q)}


# ---- samples, quality, admin ---------------------------------------------------------------


@router.get("/samples")
def sample_list() -> list[Sample]:
    """Ready-made files to try."""
    return samples.samples()


def _sample(sample_id: str) -> samples.SampleCase:
    found = samples.find(sample_id)
    if found is None:
        raise HTTPException(404, "There is no such sample.")
    return found


@router.get("/samples/{sample_id}/file")
def sample_file(app: App, sample_id: str) -> FileResponse:
    """Download a sample's file."""
    found = _sample(sample_id)
    path = samples.sample_file(found, Path(app.config.data.root))
    return FileResponse(path, filename=found.filename)


@posting.post("/samples/{sample_id}/submit", status_code=202)
def submit_sample(app: App, sample_id: str) -> JSONResponse:
    """Process a sample exactly like an upload."""
    found = _sample(sample_id)
    intake = samples.sample_intake(found, Path(app.config.data.root))
    return _accept_upload(app, intake, "sample", f"Sample submitted: {found.title}.")


@router.get("/quality")
def quality() -> dict[str, Any]:
    """The compact quality summary of the held-out test run."""
    found = samples.quality(REPORTS)
    if found is None:
        raise HTTPException(404, "No test evaluation yet: run `poagent eval --split test --final`.")
    return found


@router.get("/quality/report")
def quality_report() -> PlainTextResponse:
    """The full evaluation report (markdown)."""
    report = REPORTS / "eval_report.md"
    if not report.is_file():
        raise HTTPException(404, "No evaluation report yet.")
    return PlainTextResponse(report.read_text(encoding="utf-8"), media_type="text/markdown")


@router.get("/quality/unseen-report")
def quality_unseen_report() -> PlainTextResponse:
    """The unseen free-form LLM evaluation report (markdown)."""
    report = REPORTS / "unseen_llm_report.md"
    if not report.is_file():
        raise HTTPException(404, "No unseen LLM evaluation report yet.")
    return PlainTextResponse(report.read_text(encoding="utf-8"), media_type="text/markdown")


@posting.post("/admin/reset")
def reset(app: App, request: Request) -> dict[str, int]:
    """Wipe every document and re-seed the inbox (only from this computer)."""
    if request.client is None or request.client.host not in LOCAL_HOSTS:
        raise HTTPException(403, "Reset is only allowed from this computer.")
    app.store.wipe()
    shutil.rmtree(Path(app.config.app.uploads_dir), ignore_errors=True)
    shutil.rmtree(Path(app.config.autonomy.outbox_dir), ignore_errors=True)
    app.feed.restart()
    app.worker.seed(app.cases)
    return {"documents": app.store.count()}


FEED_ENV = "POAGENT_FEED"  # `poagent serve --feed` sets it to "1" for the factory


def factory() -> FastAPI:
    """For `uvicorn --factory poagent.api.main:factory` (used by `poagent serve`)."""
    return create_app(feed=os.environ.get(FEED_ENV) == "1")
