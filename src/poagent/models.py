"""Data shapes shared by every stage (SPEC section 5). No logic lives here."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class Evidence(BaseModel):
    """A quote copied from the source document; `verified` is set by code in stage 3."""

    quote: str
    verified: bool = False


class ExtractedField(BaseModel):
    """One value read from a document, with its evidence. Both None means 'not found'."""

    value: str | None
    evidence: Evidence | None


class DeliveryPart(BaseModel):
    quantity: ExtractedField
    delivery_date: ExtractedField


class ConfirmationLine(BaseModel):
    """One line of a supplier confirmation. Values are raw text; stage 4 normalises them."""

    supplier_item_code: ExtractedField
    description: ExtractedField
    quantity: ExtractedField
    unit: ExtractedField
    unit_price: ExtractedField
    currency: ExtractedField
    delivery_date: ExtractedField  # raw, e.g. "23.12.2026" or "KW 14"
    split_deliveries: list[DeliveryPart]  # empty unless the supplier splits the line
    po_line_ref: ExtractedField  # our line number, if the supplier quotes it


class ConfirmationExtract(BaseModel):
    doc_id: str
    po_number: ExtractedField
    supplier_name: ExtractedField
    confirmation_date: ExtractedField
    language: Literal["de", "en", "mixed"]
    lines: list[ConfirmationLine]
    notes: list[str]  # free-text remarks found in the document


class Material(BaseModel):
    """One of our materials. `criticality` sets how late a delivery may be."""

    material_id: str
    category: Literal["steel", "fastener", "packaging", "food"]
    description_de: str
    description_en: str
    unit: Literal["PCE", "KG", "TNE"]  # canonical unit
    criticality: Literal["A", "B", "C"]
    base_price: Decimal  # EUR per canonical unit


class Supplier(BaseModel):
    supplier_id: str
    name: str
    country: str
    currency: str
    language: Literal["de", "en"]  # the language this supplier usually writes in
    email: str  # the vendor master's order address: where queries go
    sender_domains: list[str]  # the mail domains this supplier writes from (CSV: ';'-separated)

    @field_validator("sender_domains", mode="before")
    @classmethod
    def _split_domains(cls, value: object) -> object:
        return value.split(";") if isinstance(value, str) else value


class Alias(BaseModel):
    """How one supplier names one of our materials (its own code and wording)."""

    supplier_id: str
    material_id: str
    supplier_item_code: str
    supplier_description: str


class POLine(BaseModel):
    line_no: int
    material_id: str
    description: str
    quantity: Decimal
    unit: str  # canonical unit, e.g. "PCE", "KG"
    unit_price: Decimal
    currency: str
    requested_date: date
    criticality: Literal["A", "B", "C"]  # from master data; sets the allowed delay


class PurchaseOrder(BaseModel):
    po_number: str
    supplier_id: str
    po_date: date  # needed to infer a missing year and to spot dates before the order
    lines: list[POLine]


class ExceptionType(StrEnum):
    MATCH = "match"
    PRICE_CHANGE = "price_change"
    QTY_CHANGE = "qty_change"
    DATE_SHIFT = "date_shift"
    ITEM_SUBSTITUTION = "item_substitution"
    UNIT_MISMATCH = "unit_mismatch"
    MISSING_INFO = "missing_info"
    CONTRADICTION = "contradiction"
    UNMATCHED_LINE = "unmatched_line"  # confirmation line with no PO line, or the reverse
    SPLIT_DELIVERY = "split_delivery"  # parts add up to the ordered quantity
    SHORT_CONFIRMATION = "short_confirmation"  # parts add up to less than ordered
    AMBIGUOUS_DATE = "ambiguous_date"
    AMBIGUOUS_NUMBER = "ambiguous_number"


class Family(StrEnum):
    DEVIATION = "deviation"  # we understood it and it differs from the PO: rules decide
    INTERPRETATION = "interpretation"  # we are not sure what it says: confidence decides


# Written out on purpose: a new ExceptionType without an entry fails loudly (test + KeyError).
_D, _I = Family.DEVIATION, Family.INTERPRETATION
FAMILY_OF: dict[ExceptionType, Family] = {
    ExceptionType.MATCH: _D,
    ExceptionType.PRICE_CHANGE: _D,
    ExceptionType.QTY_CHANGE: _D,
    ExceptionType.DATE_SHIFT: _D,
    ExceptionType.ITEM_SUBSTITUTION: _D,
    ExceptionType.UNIT_MISMATCH: _D,
    ExceptionType.MISSING_INFO: _D,
    ExceptionType.CONTRADICTION: _D,
    ExceptionType.UNMATCHED_LINE: _D,
    ExceptionType.SPLIT_DELIVERY: _D,
    ExceptionType.SHORT_CONFIRMATION: _D,
    ExceptionType.AMBIGUOUS_DATE: _I,
    ExceptionType.AMBIGUOUS_NUMBER: _I,
}


class NormalisedDate(BaseModel):
    value: date | None
    precision: Literal["day", "week"]
    flags: list[str]  # "year_inferred", "from_calendar_week", "format_ambiguous"


class Alert(BaseModel):
    audience: Literal["buyer", "planner"]
    level: Literal["info", "warn", "escalate"]
    text: str


class Route(StrEnum):
    AUTO_ACCEPT = "auto_accept"
    BUYER_REVIEW = "buyer_review"
    ASK_SUPPLIER = "ask_supplier"


class LineDecision(BaseModel):
    po_line_no: int | None
    exceptions: list[ExceptionType]
    route: Route
    confidence: float = Field(ge=0, le=1)
    reasons: list[str]  # human-readable, each tied to a field and value
    diffs: dict[str, tuple[str, str]]  # field -> (po_value, confirmed_value)
    record_confirmed: bool  # store the supplier's values; never the PO price or quantity
    date_status: Literal["ok", "awaiting_decision", "none"]
    alert: Alert | None
    suggestion: "Suggestion | None" = None  # stage 10


class DocumentDecision(BaseModel):
    doc_id: str
    po_number: str | None
    line_decisions: list[LineDecision]
    route: Route  # worst route across lines
    confidence: float = Field(ge=0, le=1)  # min across lines
    supplier_email_draft: str | None


# ---- shared pipeline shapes (CONTRACT.md) -------------------------------------------------


class RawDocument(BaseModel):
    """What ingest hands to the pipeline. Never contains truth."""

    doc_id: str
    email_text: str
    attachment_text: str  # text layer of the PDF (or attachment.txt); empty if none
    attachment_unreadable: bool = False  # an image or scan we cannot read: route to a human
    attachment_source: Literal["none", "text_layer", "ocr", "vision", "unreadable"] = "none"
    ocr_confidence: float | None = None  # mean OCR confidence when attachment_source is "ocr"
    received_on: date | None = None  # when the confirmation arrived (needed to order confirmations)

    @property
    def combined_text(self) -> str:
        return f"{self.email_text}\n{self.attachment_text}".strip()


class NormalisedLine(BaseModel):
    """One confirmation line after stage 4. None means 'not stated or not determinable'."""

    index: int  # position in ConfirmationExtract.lines
    supplier_item_code: str | None
    description: str | None
    quantity: Decimal | None
    unit: str | None  # canonical, e.g. "PCE"
    unit_price: Decimal | None  # per canonical unit, after per-100 handling
    currency: str | None
    delivery_date: NormalisedDate | None
    parts: list[tuple[Decimal | None, NormalisedDate | None]] = []  # split deliveries
    po_line_ref: int | None = None
    flags: list[str] = []  # "ambiguous_number", "price_per_100", "year_inferred", ...
    evidence_verified: bool = True  # every decision-relevant field has a verified quote
    contradictions: list[str] = []  # field names with two different values in the document


class LineMatch(BaseModel):
    confirmation_index: int | None  # None: PO line with no confirmation line
    po_line_no: int | None  # None: confirmation line with no PO line
    method: Literal["ref", "code", "alias", "fuzzy", "none"]
    score: float = Field(ge=0, le=1)
    # material the supplier's code or wording points to; differs from the PO line's if substituted
    named_material_id: str | None = None


class ConfidenceSignals(BaseModel):
    all_verified: bool
    passes_agree: float | None  # share of fields where pass A and B agree; None if one pass
    match_method: Literal["ref", "code", "alias", "fuzzy", "none"]
    match_score: float
    flags: list[str]
    near_tolerance: bool
    second_pass_missing: bool = False  # two passes were configured, only one produced a result


class Suggestion(BaseModel):  # stage 10
    action: str  # e.g. "record confirmed date, alert planner"
    based_on: list[str]  # ids of the decision traces it comes from
    prefilled: dict[str, str]


class DecisionTrace(BaseModel):  # stage 10: one per human action
    trace_id: str
    supplier_id: str
    exceptions: list[ExceptionType]
    suggested: Suggestion | None
    human_action: Literal["accepted", "edited", "rejected"]
    final_values: dict[str, str]
    seconds_to_decide: float
    timestamp: datetime


class SupplierProfile(BaseModel):  # stage 11: what the system has learned about one supplier
    supplier_id: str
    date_locale: Literal["dmy", "mdy"] | None = None  # None = unknown: ambiguous dates are flagged
    kw_weekday: Literal["monday", "friday"] = "friday"
    mode: dict[ExceptionType, Literal["review", "auto"]] = {}  # missing key = default mode


class StageTrace(BaseModel):
    """One pipeline stage, as shown step by step in the demo UI."""

    name: Literal[
        "ingest", "extract", "verify", "normalise", "match", "decide", "confidence", "draft"
    ]
    status: Literal["ok", "warn", "fail", "skipped"]
    summary: str  # one human sentence
    ms: float
    detail: dict[str, Any] = {}  # JSON-safe stage output for the UI


class CaseRun(BaseModel):
    """Everything the UI needs for one processed case."""

    case_id: str
    extractor: str  # "rule-baseline" or the model ids used
    mode: Literal["replay", "live"]
    document: RawDocument
    po: PurchaseOrder | None
    extract: ConfirmationExtract | None
    normalised: list[NormalisedLine]
    matches: list[LineMatch]
    stages: list[StageTrace]
    decision: DocumentDecision
    draft_checks: dict[str, bool] = {}
    cost_usd: float = 0.0


class ConfirmationRecord(BaseModel):
    """What an earlier confirmation said about one PO line (earlier-confirmation tracking)."""

    doc_id: str
    po_number: str
    po_line_no: int
    received_on: date
    quantity: Decimal | None
    unit_price: Decimal | None
    delivery_date: date | None
