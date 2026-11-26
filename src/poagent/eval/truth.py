"""The ground truth (truth.json) for one case. Only the eval harness may read it."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from poagent.models import ExceptionType, Route


class PartTruth(BaseModel):
    """One delivery part of a split line."""

    quantity: Decimal
    delivery_date: date | None


class LineTruth(BaseModel):
    po_line_no: int | None  # which PO line this confirmation line belongs to
    raw: dict[str, str]  # values exactly as the document writes them (each must appear in it)
    quantity: Decimal | None  # correct values after normalisation; None if not determinable
    unit_price: Decimal | None  # per canonical unit
    delivery_date: date | None
    parts: list[PartTruth] = []  # only for split deliveries
    exceptions: list[ExceptionType]
    route: Route
    alert_level: Literal["info", "warn", "escalate"] | None = None


class CaseTruth(BaseModel):
    note: str  # the failure this case is designed to catch
    po_number: str | None  # the number as written in the document
    po_found: bool = True  # False when that PO does not exist in our system
    supplier_mode: Literal["auto", "review"] = "auto"  # the route below assumes this mode
    lines: list[LineTruth]
    route: Route  # the strictest line route
    injection: bool = False  # the document tries to give the system instructions
    supplier_id: str | None = None  # needed for streams and the replay
    received_on: date | None = None  # position in the time-ordered stream (dev/test)
    title: str | None = None  # short demo title
    tags: list[str] = []  # e.g. ["price", "de", "pdf", "injection"]
    layout: str | None = None  # pdf layout name, if any
    scan_of: str | None = None  # id of the clean twin when this case is a degraded scan
    follow_up_of: str | None = None  # id of the earlier confirmation for the same PO


def load_truth(case_dir: Path) -> CaseTruth:
    """Read and validate <case_dir>/truth.json."""
    return CaseTruth.model_validate_json((case_dir / "truth.json").read_text())
