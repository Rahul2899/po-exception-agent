"""What a supplier confirms for one PO line, and the ground truth for it (SPEC sections 6 and 8).

Each scenario edits a clean `LineSpec`; `line_truth` then applies the routing rules to the
final spec, so the truth always follows the rules and never a label we typed by hand.
"""

import random
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from poagent.config import Config
from poagent.eval.truth import LineTruth, PartTruth
from poagent.models import ExceptionType, Material, POLine, Route, Supplier
from poagent.synth.master import Master
from poagent.synth.profiles import Quirks

Alert = Literal["info", "warn", "escalate"] | None
Crit = Literal["A", "B", "C"]
STEP = {"PCE": Decimal(50), "KG": Decimal(50), "TNE": Decimal(1)}
STRICTNESS = {Route.AUTO_ACCEPT: 0, Route.BUYER_REVIEW: 1, Route.ASK_SUPPLIER: 2}
E = ExceptionType


class LineSpec(BaseModel):
    """One confirmation line as the supplier means it (canonical unit and per-unit price)."""

    po_line_no: int | None
    code: str
    description: str
    unit: Literal["PCE", "KG", "TNE"]
    qty: Decimal | None
    price: Decimal | None
    delivery: date | None
    date_style: Literal["day", "kw", "noyear", "ambiguous"] = "day"
    parts: list[tuple[Decimal, date]] = []
    in_tonnes: bool = False  # a kg material written in tonnes
    substitute: bool = False
    missing: list[Literal["quantity", "unit_price", "delivery_date"]] = []
    attachment: dict[str, Any] = {}  # values the PDF gives instead (email-vs-PDF conflict)
    changed: bool = False  # a follow-up that disagrees with the earlier confirmation


class LineCtx(BaseModel):
    """Everything a scenario may look at."""

    spec: LineSpec
    po_line: POLine
    material: Material
    supplier: Supplier
    quirk: Quirks
    master: Master
    po_materials: list[str]
    cfg: Config


Scenario = Callable[[LineCtx, random.Random], LineSpec | None]


def add_workdays(day: date, n: int) -> date:
    """Move `n` working days (negative: back) from `day`, skipping weekends."""
    step = 1 if n >= 0 else -1
    for _ in range(abs(n)):
        day += timedelta(days=step)
        while day.weekday() >= 5:
            day += timedelta(days=step)
    return day


def next_weekday(day: date) -> date:
    """`day`, or the following Monday when it falls on a weekend."""
    return add_workdays(day, 0) if day.weekday() < 5 else add_workdays(day, 1)


def kw_date(day: date, weekday: Literal["monday", "friday"]) -> date:
    """The day this supplier means by 'KW nn' for the week containing `day`."""
    monday = day - timedelta(days=day.weekday())
    return monday if weekday == "monday" else monday + timedelta(days=4)


def _price_up(price: Decimal, pct: float) -> Decimal:
    return (price * Decimal(str(1 + pct))).quantize(Decimal("0.0001"))


def _price_in(c: LineCtx, r: random.Random) -> LineSpec | None:
    price, qty = c.po_line.unit_price, c.po_line.quantity
    cap = min(0.015, 40 / float(price * qty))
    for _ in range(10):
        new = _price_up(price, r.choice([-1, 1]) * r.uniform(0.003, max(cap, 0.003)))
        if (
            new != price
            and abs(new - price) * qty <= 40
            and abs(new / price - 1) < Decimal("0.016")
        ):
            return c.spec.model_copy(update={"price": new})
    return None


def _price_out(c: LineCtx, r: random.Random) -> LineSpec | None:
    sign = 1 if r.random() < 0.7 else -1
    new = _price_up(c.po_line.unit_price, sign * r.uniform(0.03, 0.12))
    return c.spec.model_copy(update={"price": new})


def _late_wd(c: LineCtx, r: random.Random) -> LineSpec | None:
    day = add_workdays(c.po_line.requested_date, r.randint(1, 3))
    return c.spec.model_copy(update={"delivery": day})


def _late_weeks(c: LineCtx, r: random.Random) -> LineSpec | None:
    limit = c.cfg.tolerances.date_max_delay_days[c.po_line.criticality]
    for _ in range(20):
        day = next_weekday(c.po_line.requested_date + timedelta(days=r.randint(15, 35)))
        if abs((day - c.po_line.requested_date).days - limit) > 1:
            return c.spec.model_copy(update={"delivery": day})
    return None


def _early(c: LineCtx, r: random.Random) -> LineSpec | None:
    day = add_workdays(c.po_line.requested_date, -r.randint(1, 5))
    return c.spec.model_copy(update={"delivery": day})


def _kw(c: LineCtx, r: random.Random) -> LineSpec | None:
    week = c.po_line.requested_date + timedelta(weeks=r.choice([0, 0, 0, 1, 2]))
    day = kw_date(week, c.quirk.kw_weekday)
    return c.spec.model_copy(update={"delivery": day, "date_style": "kw"})


def _noyear(c: LineCtx, r: random.Random) -> LineSpec | None:
    day = c.po_line.requested_date + timedelta(days=r.choice([0, 0, 2, 4, 9]))
    for _ in range(12):
        if day.weekday() < 5 and day.day > 12:
            return c.spec.model_copy(update={"delivery": day, "date_style": "noyear"})
        day += timedelta(days=1)
    return None


def _ambiguous(c: LineCtx, r: random.Random) -> LineSpec | None:
    if c.quirk.date_locale != "mdy":
        return None
    day = c.po_line.requested_date + timedelta(days=r.randint(-3, 3))
    for _ in range(60):
        if day.weekday() < 5 and day.day <= 12 and day.day != day.month:
            return c.spec.model_copy(update={"delivery": day, "date_style": "ambiguous"})
        day += timedelta(days=1)
    return None


def _split_parts(c: LineCtx, r: random.Random, total: Decimal) -> list[tuple[Decimal, date]] | None:
    """Two or three parts adding up to `total`; dates inside or beyond the date tolerance."""
    step, n = STEP[c.po_line.unit], r.choice([2, 2, 2, 3])
    if total < step * n * 2:
        return None
    cuts = sorted(r.sample(range(1, int(total / step)), n - 1))
    sizes = [b - a for a, b in zip([0, *cuts], [*cuts, int(total / step)], strict=True)]
    late = r.random() < 0.5
    top = 4 if c.po_line.criticality == "A" else 8
    day = c.po_line.requested_date
    dates = [add_workdays(day, -r.randint(0, 3) if i == 0 else r.randint(0, 2)) for i in range(n)]
    dates[-1] = add_workdays(day, r.randint(3, top) if late else r.randint(0, 2))
    return list(zip([Decimal(s) * step for s in sizes], sorted(dates), strict=True))


def _parts_spec(c: LineCtx, r: random.Random, factor: float) -> LineSpec | None:
    step = STEP[c.po_line.unit]
    total = (c.po_line.quantity * Decimal(str(factor)) / step).to_integral_value() * step
    parts = _split_parts(c, r, total)
    if parts is None or (total == c.po_line.quantity and factor != 1):
        return None
    return c.spec.model_copy(update={"parts": parts, "qty": total, "delivery": None})


def _split(c: LineCtx, r: random.Random) -> LineSpec | None:
    return _parts_spec(c, r, 1)


def _single_qty(c: LineCtx, r: random.Random, factor: float) -> LineSpec | None:
    step = STEP[c.po_line.unit]
    qty = (c.po_line.quantity * Decimal(str(factor)) / step).to_integral_value() * step
    if qty <= 0 or qty == c.po_line.quantity:
        return None
    return c.spec.model_copy(update={"qty": qty})


def _short(c: LineCtx, r: random.Random) -> LineSpec | None:
    factor = r.uniform(0.4, 0.85)
    return _parts_spec(c, r, factor) if r.random() < 0.25 else _single_qty(c, r, factor)


def _over(c: LineCtx, r: random.Random) -> LineSpec | None:
    factor = r.uniform(1.06, 1.3)
    return _parts_spec(c, r, factor) if r.random() < 0.3 else _single_qty(c, r, factor)


def _substitute(c: LineCtx, r: random.Random) -> LineSpec | None:
    pool = [
        m
        for m in c.master.materials
        if m.category == c.material.category
        and m.unit == c.material.unit
        and m.material_id not in c.po_materials
    ]
    if not pool:
        return None
    other = r.choice(pool)
    alias = next(
        (
            a
            for a in c.master.aliases
            if a.supplier_id == c.supplier.supplier_id and a.material_id == other.material_id
        ),
        None,
    )
    if alias:
        code, desc = alias.supplier_item_code, alias.supplier_description
    else:
        code = f"{c.spec.code.split('-')[0]}-ALT{r.randint(1, 9)}"
        desc = other.description_de if c.supplier.language == "de" else other.description_en
    return c.spec.model_copy(update={"code": code, "description": desc, "substitute": True})


def _tonnes(c: LineCtx, r: random.Random) -> LineSpec | None:
    if c.material.unit != "KG" or c.po_line.quantity < 500:
        return None
    return c.spec.model_copy(update={"in_tonnes": True})


def _missing(c: LineCtx, r: random.Random) -> LineSpec | None:
    field = r.choices(["delivery_date", "unit_price", "quantity"], [6, 3, 1.5])[0]
    return c.spec.model_copy(update={"missing": [field]})


def _conflict(c: LineCtx, r: random.Random) -> LineSpec | None:
    field = r.choices(["price", "date", "qty"], [5, 4, 1.5])[0]
    if field == "price":
        other: Any = _price_up(c.po_line.unit_price, r.choice([-1, 1]) * r.uniform(0.03, 0.09))
    elif field == "date":
        other = add_workdays(c.po_line.requested_date, r.randint(3, 8))
    else:
        other = _single_qty(c, r, r.choice([0.9, 1.1, 1.2]))
        other = other.qty if other else None
    return None if other is None else c.spec.model_copy(update={"attachment": {field: other}})


SCENARIOS: dict[str, tuple[Scenario, float]] = {
    "price_in": (_price_in, 8),
    "price_out": (_price_out, 11),
    "late_wd": (_late_wd, 9),
    "late_weeks": (_late_weeks, 8),
    "early": (_early, 5),
    "kw": (_kw, 7),
    "noyear": (_noyear, 3),
    "split": (_split, 7),
    "short": (_short, 5),
    "over": (_over, 4),
    "substitute": (_substitute, 4),
    "tonnes": (_tonnes, 8),
    "missing": (_missing, 7),
    "conflict": (_conflict, 5),
    "ambiguous": (_ambiguous, 80),
}


def _date_verdict(req: date, got: date, crit: Crit, cfg: Config) -> tuple[Route, Alert]:
    """Route and alert for one confirmed date (SPEC section 6, DATE_SHIFT)."""
    if got <= req or int(np.busday_count(req, got)) <= cfg.tolerances.date_late_working_days:
        return Route.AUTO_ACCEPT, None
    over = (got - req).days > cfg.tolerances.date_max_delay_days[crit]
    return Route.BUYER_REVIEW, "escalate" if over else "warn"


def _price_route(po_price: Decimal, price: Decimal, qty: Decimal, cfg: Config) -> Route:
    delta = abs(price - po_price)
    inside = delta / po_price <= cfg.tolerances.price_pct and delta * qty <= (
        cfg.tolerances.price_abs_line_eur
    )
    return Route.AUTO_ACCEPT if inside else Route.BUYER_REVIEW


def _quantity_rules(
    spec: LineSpec, po: POLine, cfg: Config
) -> list[tuple[ExceptionType, Route, Alert]]:
    """Quantity and delivery-date exceptions of one line (single date or split parts)."""
    if spec.parts:
        verdicts = [_date_verdict(po.requested_date, d, po.criticality, cfg) for _, d in spec.parts]
        worst = max(verdicts, key=lambda v: (STRICTNESS[v[0]], v[1] == "escalate"))
        total = sum((q for q, _ in spec.parts), Decimal(0))
        if total < po.quantity:
            return [(E.SHORT_CONFIRMATION, Route.BUYER_REVIEW, "warn")]
        if total > po.quantity:
            return [(E.QTY_CHANGE, Route.BUYER_REVIEW, None)]
        return [(E.SPLIT_DELIVERY, *worst)]
    out: list[tuple[ExceptionType, Route, Alert]] = []
    if spec.qty is not None and spec.qty < po.quantity:
        out.append((E.SHORT_CONFIRMATION, Route.BUYER_REVIEW, "warn"))
    elif spec.qty is not None and spec.qty > po.quantity:
        out.append((E.QTY_CHANGE, Route.BUYER_REVIEW, None))
    if spec.delivery is not None and spec.delivery != po.requested_date:
        out.append(
            (E.DATE_SHIFT, *_date_verdict(po.requested_date, spec.delivery, po.criticality, cfg))
        )
    return out


def _rule_exceptions(
    spec: LineSpec, po: POLine, cfg: Config
) -> list[tuple[ExceptionType, Route, Alert]]:
    out: list[tuple[ExceptionType, Route, Alert]] = []
    if spec.in_tonnes:
        out.append((E.UNIT_MISMATCH, Route.AUTO_ACCEPT, None))
    out += _quantity_rules(spec, po, cfg)
    if spec.price is not None and spec.price != po.unit_price:
        route = _price_route(po.unit_price, spec.price, spec.qty or po.quantity, cfg)
        out.append((E.PRICE_CHANGE, route, None))
    return out


def line_truth(spec: LineSpec, po: POLine | None, cfg: Config) -> LineTruth:
    """The correct exceptions, route and alert for `spec` (confidence 1.0, supplier mode auto)."""
    rules: list[tuple[ExceptionType, Route, Alert]]
    if po is None:
        rules = [(E.UNMATCHED_LINE, Route.BUYER_REVIEW, None)]
    elif spec.missing:
        rules = [(E.MISSING_INFO, Route.ASK_SUPPLIER, None)]
    elif spec.attachment:
        rules = [(E.CONTRADICTION, Route.ASK_SUPPLIER, None)]
    elif spec.substitute:
        rules = [(E.ITEM_SUBSTITUTION, Route.BUYER_REVIEW, None)]
    elif spec.date_style == "ambiguous":
        rules = [(E.AMBIGUOUS_DATE, Route.BUYER_REVIEW, None)]
    else:
        rules = _rule_exceptions(spec, po, cfg)
        if spec.changed:
            rules.append((E.CONTRADICTION, Route.ASK_SUPPLIER, None))
    if not rules:
        rules = [(E.MATCH, Route.AUTO_ACCEPT, None)]
    route = max((r for _, r, _ in rules), key=STRICTNESS.__getitem__)
    levels = [a for _, _, a in rules if a]
    alert: Alert = "escalate" if "escalate" in levels else ("warn" if levels else None)
    names = {"qty": "quantity", "price": "unit_price", "date": "delivery_date"}
    blank = {*spec.missing, *(names[f] for f in spec.attachment)}
    return LineTruth(
        po_line_no=spec.po_line_no,
        raw={},
        quantity=None if "quantity" in blank else spec.qty,
        unit_price=None if "unit_price" in blank else spec.price,
        delivery_date=None if "delivery_date" in blank else spec.delivery,
        parts=[PartTruth(quantity=q, delivery_date=d) for q, d in spec.parts],
        exceptions=[e for e, _, _ in rules],
        route=route,
        alert_level=alert,
    )
