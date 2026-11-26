"""Stage 6: rules and routing (SPEC section 6). Pure: no I/O, no LLM, no globals.

Order inside decide_line: find the exceptions with the rules, then apply the hard block, the
confidence gate and the supplier mode, then take the strictest route. Quantities and prices are
compared in the PO's unit: the supplier's values are converted with `units.conversions`.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from poagent.config import Config
from poagent.models import (
    Alert,
    ConfirmationRecord,
    DocumentDecision,
    ExceptionType,
    LineDecision,
    LineMatch,
    NormalisedDate,
    NormalisedLine,
    POLine,
    PurchaseOrder,
    Route,
    SupplierProfile,
)

X = ExceptionType
_AUTO, _REVIEW, _ASK = Route.AUTO_ACCEPT, Route.BUYER_REVIEW, Route.ASK_SUPPLIER
_ORDER = [_AUTO, _REVIEW, _ASK]
_LEVEL = {"info": 0, "warn": 1, "escalate": 2}
_UNCERTAIN_NUMBER = {"ambiguous_number", "unparseable_number"}
_UNCERTAIN_DATE = {"format_ambiguous", "before_po_date", "invalid_date", "unparseable_date"}
# Exceptions after which the supplier's values must not be written anywhere.
_NOTHING_WRITTEN = {
    X.MISSING_INFO,
    X.CONTRADICTION,
    X.UNMATCHED_LINE,
    X.QTY_CHANGE,
    X.ITEM_SUBSTITUTION,
    X.AMBIGUOUS_DATE,
    X.AMBIGUOUS_NUMBER,
}


class DecideContext(BaseModel):
    """Everything decide_line needs besides the line itself."""

    cfg: Config
    confidence: float
    profile: SupplierProfile | None
    po_date: date
    earlier: dict[int, ConfirmationRecord] = {}  # key: PO line number
    material_price_pct: dict[str, Decimal] = {}  # approved per-material price tolerance
    second_pass_missing: bool = False  # two passes were configured and only one produced a result


def mode_for(
    profile: SupplierProfile | None, exception: ExceptionType, default: Literal["review", "auto"]
) -> Literal["review", "auto"]:
    """The supplier's mode for this exception type; the default when nothing was learned."""
    return profile.mode.get(exception, default) if profile else default


def strictest(routes: list[Route]) -> Route:
    """ASK_SUPPLIER beats BUYER_REVIEW beats AUTO_ACCEPT."""
    return max(routes, key=_ORDER.index, default=_AUTO)


def _fmt(number: Decimal) -> str:
    return format(number.normalize(), "f")


def unit_factor(source: str, target: str, cfg: Config) -> Decimal | None:
    """How many `target` units one `source` unit is, from units.conversions; None if unknown."""
    if source == target:
        return Decimal(1)
    table = cfg.units.conversions
    if (direct := table.get(f"{source}->{target}")) is not None:
        return direct
    inverse = table.get(f"{target}->{source}")
    return Decimal(1) / inverse if inverse else None


def _working_days(start: date, end: date) -> int:
    """Monday to Friday days after `start` up to and including `end`."""
    days = (start + timedelta(n) for n in range(1, (end - start).days + 1))
    return sum(1 for d in days if d.weekday() < 5)


def _price_limit(po_line: POLine, ctx: DecideContext) -> Decimal:
    return ctx.material_price_pct.get(po_line.material_id, ctx.cfg.tolerances.price_pct)


@dataclass
class _Check:
    """Findings for one matched line. Each method checks one thing and records what it found."""

    nl: NormalisedLine
    pl: POLine
    match: LineMatch
    ctx: DecideContext
    routes: dict[ExceptionType, Route] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    diffs: dict[str, tuple[str, str]] = field(default_factory=dict)
    alerts: list[Alert] = field(default_factory=list)
    disputed: set[str] = field(default_factory=set)  # fields we cannot judge (two values)
    factor: Decimal | None = Decimal(1)  # supplier unit -> PO unit; None: not convertible
    confirmed: Decimal | None = None  # confirmed quantity in the PO unit
    price: Decimal | None = None  # confirmed price per PO unit
    date_value: date | None = None  # the single confirmed date, if clear
    dates_open: bool = True
    late: bool = False
    split_review: bool = False  # some part of a split is later than the tolerance

    @property
    def deliveries(self) -> list[tuple[Decimal | None, NormalisedDate | None]]:
        return self.nl.parts or [(self.nl.quantity, self.nl.delivery_date)]

    @property
    def unsure_number(self) -> bool:
        return bool(_UNCERTAIN_NUMBER & set(self.nl.flags))

    def add(self, exception: ExceptionType, route: Route, reason: str) -> None:
        self.routes[exception] = strictest([self.routes.get(exception, _AUTO), route])
        self.reasons.append(reason)

    def alert(
        self, audience: Literal["buyer", "planner"], level: Literal["warn", "escalate"], text: str
    ) -> None:
        self.alerts.append(Alert(audience=audience, level=level, text=text))

    def run(self) -> None:
        self.units()
        self.prepare()
        self.contradictions()
        self.interpretation()
        self.substitution()
        self.quantity()
        self.price_change()
        self.dates()

    def units(self) -> None:
        nl, pl = self.nl, self.pl
        if "unknown_unit" in nl.flags:
            self.factor = None
            self.add(
                X.UNIT_MISMATCH, _ASK, "Unit not recognised: cannot compare quantity and price"
            )
        elif nl.unit and nl.unit != pl.unit:
            self.factor = unit_factor(nl.unit, pl.unit, self.ctx.cfg)
            self.diffs["unit"] = (pl.unit, nl.unit)
            if self.factor is None:
                self.add(X.UNIT_MISMATCH, _ASK, f"Unit {nl.unit} cannot be converted to {pl.unit}")
            else:
                self.add(
                    X.UNIT_MISMATCH,
                    _AUTO,
                    f"Unit {nl.unit} converted to {pl.unit} (x{_fmt(self.factor)})",
                )

    def prepare(self) -> None:
        """The confirmed values in the PO's unit, or None where they are missing or unsure."""
        nl, factor = self.nl, self.factor
        amounts = [q for q, _ in self.deliveries]
        if factor is not None and not self.unsure_number:
            if None not in amounts:
                self.confirmed = sum((q for q in amounts if q is not None), Decimal(0)) * factor
            if nl.unit_price is not None:
                self.price = nl.unit_price / factor
        only = self.deliveries[0][1] if len(self.deliveries) == 1 else None
        if only and only.value and not _UNCERTAIN_DATE & set(only.flags):
            self.date_value = only.value

    def contradictions(self) -> None:
        """Two values in this document, or a disagreement with an earlier confirmation."""
        for name in self.nl.contradictions:
            self.disputed.add(name)
            self.add(X.CONTRADICTION, _ASK, f"{name} has two different values in the document")
        earlier = self.ctx.earlier.get(self.pl.line_no)
        if earlier is None:
            return
        now = {
            "quantity": self.confirmed,
            "unit_price": self.price,
            "delivery_date": self.date_value,
        }
        then = {
            "quantity": earlier.quantity,
            "unit_price": earlier.unit_price,
            "delivery_date": earlier.delivery_date,
        }
        for name, value in now.items():
            if value is not None and then[name] is not None and value != then[name]:
                self.disputed.add(name)
                self.add(
                    X.CONTRADICTION,
                    _ASK,
                    f"{name} {then[name]} in earlier confirmation {earlier.doc_id}, {value} now",
                )

    def interpretation(self) -> None:
        if self.unsure_number:
            self.add(
                X.AMBIGUOUS_NUMBER,
                _REVIEW,
                f"Number format undecided: quantity {self.nl.quantity}, price {self.nl.unit_price}",
            )

    def substitution(self) -> None:
        named, ordered = self.match.named_material_id, self.pl.material_id
        if named and named != ordered:
            seen = self.nl.supplier_item_code or self.nl.description
            self.diffs["material"] = (ordered, named)
            self.add(
                X.ITEM_SUBSTITUTION,
                _REVIEW,
                f"Supplier item {seen} is material {named}, not ordered {ordered}",
            )

    def quantity(self) -> None:
        pl = self.pl
        if "quantity" in self.disputed or self.unsure_number or self.factor is None:
            return
        if self.confirmed is None:
            return self.add(X.MISSING_INFO, _ASK, "Quantity missing")
        ordered, confirmed = pl.quantity, self.confirmed
        if confirmed == ordered:
            return
        self.diffs["quantity"] = (_fmt(ordered), _fmt(confirmed))
        if self.factor != 1:
            self.dates_open = False
            self.add(
                X.UNIT_MISMATCH,
                _ASK,
                f"After unit conversion {_fmt(confirmed)} {pl.unit} vs {_fmt(ordered)} ordered",
            )
        elif confirmed > ordered:
            self.dates_open = False
            self.add(
                X.QTY_CHANGE,
                _REVIEW,
                f"Quantity {_fmt(ordered)} -> {_fmt(confirmed)} {pl.unit}, more than ordered",
            )
        else:
            self.add(
                X.SHORT_CONFIRMATION,
                _REVIEW,
                f"Only {_fmt(confirmed)} of {_fmt(ordered)} {pl.unit} confirmed",
            )
            self.alert(
                "buyer",
                "warn",
                f"Only {_fmt(confirmed)} of {_fmt(ordered)} {pl.unit} confirmed: chase the rest",
            )

    def price_change(self) -> None:
        nl, pl = self.nl, self.pl
        if "unit_price" in self.disputed or self.unsure_number or self.factor is None:
            return
        if self.price is None:
            return self.add(X.MISSING_INFO, _ASK, "Unit price missing")
        if "unknown_currency" in nl.flags:
            return self.add(
                X.PRICE_CHANGE, _REVIEW, "Price currency not recognised: cannot compare"
            )
        if nl.currency and nl.currency != pl.currency:
            self.diffs["currency"] = (pl.currency, nl.currency)
            return self.add(X.PRICE_CHANGE, _REVIEW, f"Currency {pl.currency} -> {nl.currency}")
        delta = self.price - pl.unit_price
        if delta == 0:
            return
        limit, quantity = _price_limit(pl, self.ctx), self.confirmed or pl.quantity
        line_delta, max_line = abs(delta) * quantity, self.ctx.cfg.tolerances.price_abs_line_eur
        within_pct = abs(delta) <= pl.unit_price * limit
        pct = delta / (pl.unit_price or Decimal(1))
        text = f"Price {_fmt(pl.unit_price)} -> {_fmt(self.price)} {pl.currency} ({pct:+.2%})"
        if not within_pct:
            text += f", above {_fmt(limit * 100)}% tolerance"
        elif line_delta > max_line:
            text += f", line total changes by {line_delta:.2f}, above the {_fmt(max_line)} limit"
        self.diffs["unit_price"] = (_fmt(pl.unit_price), _fmt(self.price))
        self.add(X.PRICE_CHANGE, _AUTO if within_pct and line_delta <= max_line else _REVIEW, text)

    def dates(self) -> None:
        if not self.dates_open or "delivery_date" in self.disputed:
            return
        split = len(self.nl.parts) > 1
        for _, found in self.deliveries:
            if found is None:
                self.missing_date(split)
            elif found.value is None or _UNCERTAIN_DATE & set(found.flags):
                self.add(X.AMBIGUOUS_DATE, _REVIEW, self.ambiguous_date_text(found))
            else:
                self.judge_date(found.value, split)
        dated = all(found for _, found in self.deliveries)
        if split and dated and self.confirmed == self.pl.quantity:
            self.add(
                X.SPLIT_DELIVERY,
                _REVIEW if self.split_review else _AUTO,
                f"Delivery split into {len(self.nl.parts)} parts",
            )

    def missing_date(self, split: bool) -> None:
        if split:
            self.add(X.SHORT_CONFIRMATION, _REVIEW, "A delivery part has no date")
            self.alert("buyer", "warn", "A delivery part has no date: ask the supplier")
        else:
            self.add(X.MISSING_INFO, _ASK, "Delivery date missing")

    def ambiguous_date_text(self, found: NormalisedDate) -> str:
        if found.value is None:
            return "Delivery date cannot be read"
        hint = self.judge_hint(found.value)
        return f"Delivery date can be read more than one way (most likely {found.value}); {hint}"

    def judge_hint(self, value: date) -> str:
        late = (value - self.pl.requested_date).days
        return f"on that reading it is {late} days after the requested {self.pl.requested_date}"

    def judge_date(self, value: date, split: bool) -> None:
        pl, tol = self.pl, self.ctx.cfg.tolerances
        late = (value - pl.requested_date).days
        beyond_tolerance = (
            late > 0 and _working_days(pl.requested_date, value) > tol.date_late_working_days
        )
        beyond_limit = late > tol.date_max_delay_days[pl.criticality]
        text = f"Delivery {value} is {late} days after {pl.requested_date} (class {pl.criticality})"
        if beyond_tolerance:
            self.late = self.split_review = True
            self.diffs.setdefault(
                "delivery_date", (pl.requested_date.isoformat(), value.isoformat())
            )
            self.alert("planner", "escalate" if beyond_limit else "warn", text)
        if split and not beyond_limit:
            if beyond_tolerance:
                self.reasons.append(text)
            return
        if late != 0 or beyond_limit:
            self.diffs["delivery_date"] = (pl.requested_date.isoformat(), value.isoformat())
            self.add(
                X.DATE_SHIFT,
                _REVIEW if beyond_tolerance else _AUTO,
                text if late > 0 else f"Delivery {value} is {-late} days earlier than requested",
            )


def _unmatched(po_line_no: int | None, reason: str, ctx: DecideContext) -> LineDecision:
    return LineDecision(
        po_line_no=po_line_no,
        exceptions=[X.UNMATCHED_LINE],
        route=_REVIEW,
        confidence=ctx.confidence,
        reasons=[reason],
        diffs={},
        record_confirmed=False,
        date_status="none",
        alert=None,
    )


def decide_line(
    nl: NormalisedLine | None,
    po_line: POLine | None,
    match: LineMatch,
    ctx: DecideContext,
    po: PurchaseOrder,
) -> LineDecision:
    """Apply the SPEC section 6 rules to one line: exceptions, route, record flag, alert."""
    if nl is None and po_line is not None:
        return _unmatched(
            po_line.line_no,
            f"PO {po.po_number} line {po_line.line_no} has no confirmation line",
            ctx,
        )
    if po_line is None and nl is not None:
        return _unmatched(
            None, f"Confirmation line {nl.index + 1} matches no line of PO {po.po_number}", ctx
        )
    if nl is None or po_line is None:
        raise ValueError("decide_line needs a confirmation line, a PO line, or both")
    check = _Check(nl, po_line, match, ctx)
    check.run()
    return _finish(check)


def _gate_reason(nl: NormalisedLine, ctx: DecideContext) -> str | None:
    """Hard block (unverified quote) or low confidence: a human looks and nothing is written."""
    if not nl.evidence_verified:
        return "A quote could not be found in the document (evidence not verified): nothing written"
    if ctx.second_pass_missing:
        return "Second pass missing: only one model read this document: nothing written"
    minimum = ctx.cfg.routing.auto_accept_min_confidence
    if ctx.confidence < minimum:
        return f"Confidence {ctx.confidence:.2f} is below {minimum:.2f}: nothing written"
    return None


def _finish(check: _Check) -> LineDecision:
    """Turn the findings into a decision: supplier mode, hard block, confidence gate."""
    ctx = check.ctx
    routes = dict(check.routes) or {X.MATCH: _AUTO}
    default = ctx.cfg.learning.start_mode
    held = [
        x for x, r in routes.items() if r is _AUTO and mode_for(ctx.profile, x, default) == "review"
    ]
    route = strictest([_REVIEW if x in held else r for x, r in routes.items()])
    gate = _gate_reason(check.nl, ctx)
    reasons = [gate, *check.reasons] if gate else check.reasons
    if held and not reasons:
        reasons = [f"Supplier is still in review mode for {x.value}" for x in held]
    if gate:
        route = strictest([route, _REVIEW])
    nothing_written = (
        bool(gate) or bool(_NOTHING_WRITTEN & set(routes)) or routes.get(X.UNIT_MISMATCH) is _ASK
    )
    alert = None if gate else max(check.alerts, key=lambda a: _LEVEL[a.level], default=None)
    return LineDecision(
        po_line_no=check.pl.line_no,
        exceptions=list(routes),
        route=route,
        confidence=ctx.confidence,
        reasons=reasons,
        diffs=check.diffs,
        record_confirmed=not nothing_written,
        date_status="none" if nothing_written else ("awaiting_decision" if check.late else "ok"),
        alert=alert,
    )


def decide_document(
    doc_id: str,
    po: PurchaseOrder | None,
    decisions: list[LineDecision],
    *,
    supplier_draft: str | None = None,
) -> DocumentDecision:
    """The document route is the strictest line route; an unknown PO blocks the whole document."""
    if po is None:
        decisions = [
            LineDecision(
                po_line_no=None,
                exceptions=[],
                route=_REVIEW,
                confidence=0.0,
                reasons=["PO not identified"],
                diffs={},
                record_confirmed=False,
                date_status="none",
                alert=None,
            )
        ]
    route = strictest([d.route for d in decisions]) if decisions else _REVIEW
    confidence = min((d.confidence for d in decisions), default=0.0)
    return DocumentDecision(
        doc_id=doc_id,
        po_number=po.po_number if po else None,
        line_decisions=decisions,
        route=route,
        confidence=confidence,
        supplier_email_draft=supplier_draft,
    )


def near_tolerance(nl: NormalisedLine, po_line: POLine, ctx: DecideContext) -> bool:
    """True if a price change or delay sits within 10% of a tolerance edge (confidence signal)."""
    tol = ctx.cfg.tolerances
    factor = unit_factor(nl.unit or po_line.unit, po_line.unit, ctx.cfg)
    if factor and nl.unit_price is not None and po_line.unit_price:
        pct = abs(nl.unit_price / factor - po_line.unit_price) / po_line.unit_price
        limit = _price_limit(po_line, ctx)
        if limit * Decimal("0.9") <= pct <= limit * Decimal("1.1") and pct > 0:
            return True
    limit_days = tol.date_max_delay_days[po_line.criticality]
    for _, found in nl.parts or [(None, nl.delivery_date)]:
        if found is None or found.value is None:
            continue
        late = (found.value - po_line.requested_date).days
        if late > 0 and (
            _working_days(po_line.requested_date, found.value) == tol.date_late_working_days
            or abs(late - limit_days) <= limit_days / 10
        ):
            return True
    return False
