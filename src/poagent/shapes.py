"""The JSON shapes of the app API (PRODUCT_CONTRACT.md). No logic lives here."""

from typing import Literal

from pydantic import BaseModel

Status = Literal[
    "processing",
    "posted",
    "waiting_supplier",
    "needs_review",
    "approved",
    "rejected",
    "failed",
    "auto_accepted",
    "ask_supplier",
]
# posted: booked to the ERP by the agent; waiting_supplier: the agent (or a person) asked the
# supplier; approved / rejected: a person acted. auto_accepted and ask_supplier are line routes
# (LineView.route) and the system's route before the policy acts; documents end in the others.
STATUSES: tuple[Status, ...] = (
    "processing",
    "posted",
    "waiting_supplier",
    "needs_review",
    "approved",
    "rejected",
    "failed",
)
Source = Literal["upload", "sample", "seed", "mailbox"]
HandledBy = Literal["agent", "person"]
StageStatus = Literal["pending", "running", "ok", "warn", "fail", "skipped"]


class Booking(BaseModel):
    booked_at: str
    lines: int


class Outbox(BaseModel):
    sent_at: str
    to: str | None
    subject: str
    body: str


class DocumentSummary(BaseModel):
    id: str
    received_at: str
    filename: str | None
    supplier: str | None
    po_number: str | None
    title: str
    status: Status
    lines: int
    changed_lines: int
    flags: list[str]
    reader: str
    source: Source
    confidence: float  # document level: the lowest line confidence
    handled_by: HandledBy | None
    erp: Booking | None
    outbox: Outbox | None


class Stage(BaseModel):
    name: str
    status: StageStatus
    summary: str
    ms: float | None


class Change(BaseModel):
    line: int
    item: str
    field: Literal["quantity", "unit_price", "delivery_date", "item", "unit"]
    ordered: str
    confirmed: str
    difference: str | None
    quote: str | None


class LineValues(BaseModel):
    quantity: str | None
    unit_price: str | None
    delivery_date: str | None


class Part(BaseModel):
    quantity: str
    delivery_date: str


class LineView(BaseModel):
    line: int | None
    item: str
    route: Status
    reason: str
    ordered: LineValues
    confirmed: LineValues
    confidence: float
    parts: list[Part]


class Box(BaseModel):
    page: int
    x: float
    y: float
    w: float
    h: float
    field: str
    line: int | None
    verified: bool


class Page(BaseModel):
    page: int
    image_url: str
    width: int
    height: int
    boxes: list[Box]


class Activity(BaseModel):
    at: str
    who: Literal["system", "buyer"]
    text: str
    document_id: str | None = None
    supplier: str | None = None  # set on the overview's actions and on live events
    po_number: str | None = None


class Quote(BaseModel):
    text: str
    field: str
    line: int | None
    verified: bool
    where: str = ""  # "page 2", "email" or "not found on the page" (extra; set with the boxes)


class DraftEmail(BaseModel):
    to: str | None
    subject: str
    body: str
    sent_at: str | None = None  # when it went to the (simulated) outbox


class OrderSummary(BaseModel):
    po_number: str
    supplier: str
    order_date: str
    lines: int
    open_lines: int
    status: Literal["confirmed", "awaiting_confirmation", "needs_attention"]


class OrderLine(BaseModel):
    line: int
    item: str
    quantity: str
    unit_price: str
    requested_date: str
    confirmed_quantity: str | None
    confirmed_price: str | None
    confirmed_date: str | None
    date_status: str


class OrderDetail(OrderSummary):
    lines: list[OrderLine]  # type: ignore[assignment]  # the contract overrides the count
    documents: list[DocumentSummary]


class DocumentView(BaseModel):
    """What the view builder derives from one CaseRun; stored with the document."""

    supplier: str | None
    po_number: str | None
    title: str
    decision: str
    changes: list[Change]
    lines: list[LineView]
    quotes: list[Quote]
    hidden_instruction: str | None
    draft_email: DraftEmail | None
    flags: list[str]
    asked_about: str | None = None  # "line 3's quantity": what a query to the supplier asks


class DocumentDetail(DocumentSummary):
    decision: str
    changes: list[Change]
    lines: list[LineView]  # type: ignore[assignment]  # the contract overrides the count
    email_text: str
    quotes: list[Quote]
    pages: list[Page]
    attachment_url: str | None
    hidden_instruction: str | None
    draft_email: DraftEmail | None
    stages: list[Stage]
    activity: list[Activity]
    order: OrderSummary | None


class SearchHit(BaseModel):
    kind: Literal["document", "order", "supplier", "item"]
    id: str
    title: str
    subtitle: str
    snippet: str | None


class Sample(BaseModel):
    id: str
    title: str
    description: str
    filename: str
    kind: Literal["pdf", "scan", "email"]
    download_url: str


class Connector(BaseModel):
    name: str
    kind: Literal["mailbox", "erp", "outbox"]
    status: Literal["connected", "paused"]
    last_event_at: str | None


class FeedState(BaseModel):
    running: bool
    interval_s: float


class Last24h(BaseModel):
    received: int
    handled_automatically: int
    booked: int
    asked_supplier: int
    needs_review: int


class Overview(BaseModel):
    last_24h: Last24h
    automation_rate: float  # handled automatically / received, last 24 hours; 0 if none
    connectors: list[Connector]
    feed: FeedState
    recent: list[Activity]
