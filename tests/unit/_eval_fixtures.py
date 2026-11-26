"""Small hand-made CaseRuns and truths for the lane D tests (no pipeline needed)."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from poagent.config import load_config
from poagent.decide import decide_document
from poagent.eval.truth import CaseTruth, LineTruth
from poagent.models import (
    CaseRun,
    ConfirmationExtract,
    ConfirmationLine,
    Evidence,
    ExceptionType,
    ExtractedField,
    LineDecision,
    LineMatch,
    NormalisedDate,
    NormalisedLine,
    POLine,
    PurchaseOrder,
    RawDocument,
    Route,
    StageTrace,
)

BASE = Path(__file__).parents[2]
CFG = load_config(BASE / "config.yaml")
X = ExceptionType
AUTO, REVIEW, ASK = Route.AUTO_ACCEPT, Route.BUYER_REVIEW, Route.ASK_SUPPLIER
DAY = date(2027, 4, 1)


def field_of(value: str | None) -> ExtractedField:
    ev = Evidence(quote=value, verified=True) if value else None
    return ExtractedField(value=value, evidence=ev)


def make_po(n_lines: int = 3, supplier: str = "S01", number: str = "4500000001") -> PurchaseOrder:
    """A PO whose line k orders 10*k pieces at 1.00 EUR (so value is 10*k EUR)."""
    lines = [
        POLine(
            line_no=k,
            material_id=f"M00{k}",
            description=f"Part {k}",
            quantity=Decimal(10 * k),
            unit="PCE",
            unit_price=Decimal("1.00"),
            currency="EUR",
            requested_date=DAY,
            criticality="B",
        )
        for k in range(1, n_lines + 1)
    ]
    return PurchaseOrder(
        po_number=number, supplier_id=supplier, po_date=date(2027, 3, 1), lines=lines
    )


@dataclass
class Row:
    """One confirmation line: what truth says and what the system did."""

    raw: tuple[str, str, str]  # quantity, price, date as written (unique per row)
    po_line: int | None = 1
    true: tuple[Decimal, Decimal, date | None] = (Decimal(10), Decimal("1.00"), DAY)
    true_route: Route = AUTO
    true_exc: list[ExceptionType] = field(default_factory=lambda: [X.MATCH])
    pred: tuple[Decimal | None, Decimal | None, date | None] | None = None  # None: as truth
    route: Route | None = None  # None: as true_route
    exc: list[ExceptionType] | None = None  # None: as true_exc
    conf: float = 1.0
    pred_po_line: int | None = -1  # -1: as po_line
    verified: bool = True


def _norm(i: int, row: Row) -> NormalisedLine:
    qty, price, when = row.pred if row.pred is not None else row.true
    return NormalisedLine(
        index=i,
        supplier_item_code=None,
        description=None,
        quantity=qty,
        unit="PCE",
        unit_price=price,
        currency="EUR",
        delivery_date=NormalisedDate(value=when, precision="day", flags=[]) if when else None,
        evidence_verified=row.verified,
    )


def _extract_line(row: Row) -> ConfirmationLine:
    q, p, d = row.raw
    empty = field_of(None)
    return ConfirmationLine(
        supplier_item_code=empty,
        description=empty,
        quantity=field_of(q),
        unit=field_of("Stk"),
        unit_price=field_of(p),
        currency=empty,
        delivery_date=field_of(d),
        split_deliveries=[],
        po_line_ref=empty,
    )


def make_truth(rows: list[Row], *, po_number: str = "4500000001", **extra: object) -> CaseTruth:
    lines = [
        LineTruth(
            po_line_no=r.po_line,
            raw={
                "quantity": r.raw[0],
                "unit": "Stk",
                "unit_price": r.raw[1],
                "delivery_date": r.raw[2],
            },
            quantity=r.true[0],
            unit_price=r.true[1],
            delivery_date=r.true[2],
            exceptions=r.true_exc,
            route=r.true_route,
        )
        for r in rows
    ]
    worst = max((r.true_route for r in rows), key=[AUTO, REVIEW, ASK].index)
    return CaseTruth(note="fixture", po_number=po_number, lines=lines, route=worst, **extra)  # type: ignore[arg-type]


def make_run(
    case_id: str,
    rows: list[Row],
    po: PurchaseOrder | None = None,
    *,
    draft_checks: dict[str, bool] | None = None,
    cost: float = 0.0,
    ms: float = 0.0,
) -> CaseRun:
    """A CaseRun whose extract, normalised lines, matches and decisions follow the rows."""
    po = po or make_po()
    matches, decisions = [], []
    for i, row in enumerate(rows):
        got = row.po_line if row.pred_po_line == -1 else row.pred_po_line
        matches.append(LineMatch(confirmation_index=i, po_line_no=got, method="code", score=1.0))
        diffs = {}
        price = (row.pred if row.pred is not None else row.true)[1]
        if price is not None and price != Decimal("1.00"):
            diffs["unit_price"] = ("1", format(price, "f"))
        decisions.append(
            LineDecision(
                po_line_no=got,
                exceptions=row.exc if row.exc is not None else row.true_exc,
                route=row.route or row.true_route,
                confidence=row.conf,
                reasons=["fixture reason"],
                diffs=diffs,
                record_confirmed=True,
                date_status="ok",
                alert=None,
            )
        )
    extract = ConfirmationExtract(
        doc_id=case_id,
        po_number=field_of(po.po_number),
        supplier_name=field_of(None),
        confirmation_date=field_of(None),
        language="de",
        lines=[_extract_line(r) for r in rows],
        notes=[],
    )
    text = "\n".join(f"Pos {r.po_line} {r.raw[0]} Stk {r.raw[1]} EUR {r.raw[2]}" for r in rows)
    return CaseRun(
        case_id=case_id,
        extractor="rule-baseline",
        mode="replay",
        document=RawDocument(doc_id=case_id, email_text=text, attachment_text=""),
        po=po,
        extract=extract,
        normalised=[_norm(i, r) for i, r in enumerate(rows)],
        matches=matches,
        stages=[StageTrace(name="ingest", status="ok", summary="fixture", ms=ms)],
        decision=decide_document(case_id, po, decisions),
        draft_checks=draft_checks or {},
        cost_usd=cost,
    )
