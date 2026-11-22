"""Data shapes shared by every stage (SPEC section 5). No logic lives here."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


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


class DocumentDecision(BaseModel):
    doc_id: str
    po_number: str | None
    line_decisions: list[LineDecision]
    route: Route  # worst route across lines
    confidence: float = Field(ge=0, le=1)  # min across lines
    supplier_email_draft: str | None
