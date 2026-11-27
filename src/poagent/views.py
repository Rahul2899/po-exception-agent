"""What the screens show for one processed document: plain titles, sentences, formatted values.

The web app only displays these strings, so every display rule lives here and is tested. Values
are shown in the PO's unit; a percentage is only given when both sides use the same unit and
currency. Pure: no I/O.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from poagent.config import Config
from poagent.decide import strictest, unit_factor
from poagent.draft import asked_points
from poagent.models import (
    CaseRun,
    ConfirmationLine,
    ConfirmationRecord,
    DocumentDecision,
    ExceptionType,
    ExtractedField,
    LineDecision,
    LineMatch,
    NormalisedDate,
    NormalisedLine,
    POLine,
    PurchaseOrder,
    Route,
    Supplier,
)
from poagent.shapes import (
    Activity,
    Change,
    DocumentSummary,
    DocumentView,
    DraftEmail,
    LineValues,
    LineView,
    OrderLine,
    OrderSummary,
    Part,
    Quote,
    Status,
)
from poagent.synth.master import Master

X = ExceptionType
UNIT_LABEL = {"PCE": "pcs", "KG": "kg", "TNE": "t"}
UNIT_SINGLE = {"PCE": "pc", "KG": "kg", "TNE": "t"}
ROUTE_STATUS: dict[Route, Status] = {
    Route.AUTO_ACCEPT: "auto_accepted",
    Route.BUYER_REVIEW: "needs_review",
    Route.ASK_SUPPLIER: "ask_supplier",
}
QUOTE_FIELD = {"supplier_item_code": "item", "po_line_ref": "line_ref"}  # names the UI links
_UNSURE_DATE = {"format_ambiguous", "before_po_date", "invalid_date", "unparseable_date"}
_UNSURE_NUMBER = {"ambiguous_number", "unparseable_number"}
_INSTRUCTION_NOTE = "possible instruction in document:"
_INJECTION = re.compile(
    r"\b(ignore|disregard|ignoriere)\b.{0,40}\b(instructions?|rules|checks|anweisungen)\b"
    r"|\bapprove\b.{0,40}\bwithout review\b|\bnote to the assistant\b|\bauto_accept\b"
    r"|\bset all prices\b",
    re.IGNORECASE,
)
_SUBJECT = re.compile(r"^(?:subject|betreff):\s*(.+)$", re.IGNORECASE)
_SENDER = re.compile(r"^(?:from|von):.*?([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", re.IGNORECASE | re.M)
_OWN = re.compile(r"^(?:to|an):.*?([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", re.IGNORECASE | re.M)
_STOPPED = "stopped: "
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_UNIT_CODE = re.compile(r"\b(PCE|KG|TNE)\b")
_FIELD_WORDS = {"unit_price": "the price", "delivery_date": "the delivery date"}
_FIELD_NAME = re.compile(r"\b(unit_price|delivery_date)\b")
_EARLIER = re.compile(
    r"^(quantity|unit_price|delivery_date) (\S+) in earlier confirmation (\S+), (\S+) now$"
)
_DOCUMENT_NUMBER = re.compile(r"\b[A-Z]{2,3}-\d{4}-\d{4,6}\b")


# ---- formatting ----------------------------------------------------------------------------


def number(value: Decimal, places: int = 3) -> str:
    """2650 -> '2,650', 1.50 -> '1.5': grouped, at most `places` decimals, no trailing zeros."""
    rounded = value.quantize(Decimal(1).scaleb(-places))
    text = f"{rounded:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def money(value: Decimal) -> str:
    """At least two decimals, up to four (six for amounts under one cent): '15.20', '0.1078'."""
    text = number(value, 6 if 0 < abs(value) < Decimal("0.01") else 4)
    whole, _, cents = text.partition(".")
    return f"{whole}.{cents.ljust(2, '0')}"


def quantity(value: Decimal, unit: str) -> str:
    """'2,650 kg', '1,800 pcs'."""
    return f"{number(value)} {UNIT_LABEL.get(unit, unit)}"


def price(value: Decimal, currency: str, unit: str) -> str:
    """'3.4927 EUR per kg'."""
    return f"{money(value)} {currency} per {UNIT_SINGLE.get(unit, unit)}"


def day(value: date) -> str:
    """'6 Apr 2027'."""
    return f"{value.day} {value:%b %Y}"


def percent(delta: Decimal, base: Decimal) -> str:
    """'+5.0%'; two decimals for changes under 0.1% so a tiny change does not read as zero."""
    share = delta / base * 100
    return f"{share:+.2f}%" if abs(share) < Decimal("0.1") else f"{share:+.1f}%"


def signed(value: Decimal, text: Callable[[Decimal], str]) -> str:
    """'+150 kg' or '-0.17 EUR per kg' from the absolute value's text."""
    return f"{'+' if value > 0 else '-'}{text(abs(value))}"


def days_apart(ordered: date, confirmed: date) -> str:
    """'9 days later', '1 day earlier'."""
    gap = (confirmed - ordered).days
    unit = "day" if abs(gap) == 1 else "days"
    return f"{abs(gap)} {unit} {'later' if gap > 0 else 'earlier'}"


def date_text(found: NormalisedDate | None, raw: str | None) -> str | None:
    """A confirmed date for display; one that can be read several ways is 'unclear' with why."""
    if found is None:
        return None
    if found.value is None:
        return f"unclear: '{raw}' cannot be read as a date"
    if _UNSURE_DATE & set(found.flags):
        return f"unclear: '{raw}' can be read more than one way (most likely {day(found.value)})"
    if found.precision == "week":
        return f"{day(found.value)} (week {found.value.isocalendar().week})"
    if "year_inferred" in found.flags:
        return f"{day(found.value)} (year not stated)"
    return day(found.value)


def line_count(n: int) -> str:
    """'1 item', '3 items'."""
    return f"{n} item{'s' if n != 1 else ''}"


def line_list(numbers: list[int]) -> str:
    """'item 2', 'items 1 and 2', 'items 1, 2 and 3'."""
    shown = [str(n) for n in numbers]
    if len(shown) == 1:
        return f"item {shown[0]}"
    return f"items {', '.join(shown[:-1])} and {shown[-1]}"


def saved_values(numbers: list[int]) -> str:
    """The activity sentence for supplier values written to the order record (never the PO)."""
    return (
        f"Saved the supplier's values for {line_list(numbers)} to the order record. The order's "
        "prices and quantities stay as ordered."
    )


# ---- one line ------------------------------------------------------------------------------


def earlier_label(received_on: date, filename: str | None) -> str:
    """How the screens name an earlier confirmation: 'the confirmation of 16 Feb 2027 (x.pdf)'."""
    named = f" ({filename})" if filename else ""
    return f"the confirmation of {day(received_on)}{named}"


def document_number(text: str) -> str | None:
    """The supplier's document number printed on a confirmation ('AB-2027-50200'), if any."""
    found = _DOCUMENT_NUMBER.search(text)
    return found[0] if found else None


@dataclass
class _Line:
    """One line decision with everything it refers to (any part may be missing)."""

    decision: LineDecision
    po_line: POLine | None
    normalised: NormalisedLine | None
    extracted: ConfirmationLine | None
    cfg: Config
    earlier: dict[str, str]  # earlier confirmation id -> how the screens name it

    @property
    def no(self) -> int | None:
        return self.decision.po_line_no

    @property
    def item(self) -> str:
        if self.po_line:
            return self.po_line.description
        found = self.extracted
        name = found and (found.description.value or found.supplier_item_code.value)
        return name or "Unknown item"

    def factor(self) -> Decimal | None:
        """Supplier unit to PO unit; 1 when either side has no unit."""
        nl, pl = self.normalised, self.po_line
        if nl is None or pl is None:
            return Decimal(1)
        return unit_factor(nl.unit or pl.unit, pl.unit, self.cfg)


def _lines(run: CaseRun, cfg: Config, earlier: dict[str, str]) -> list[_Line]:
    """Pair each line decision with its PO line, normalised line and extracted line."""
    decisions = run.decision.line_decisions
    matches: list[LineMatch | None] = list(run.matches)
    if len(matches) != len(decisions):
        matches = [None] * len(decisions)
    po_lines = {pl.line_no: pl for pl in (run.po.lines if run.po else [])}
    extracted = run.extract.lines if run.extract else []
    out = []
    for decision, match in zip(decisions, matches, strict=True):
        index = match.confirmation_index if match else None
        nl = run.normalised[index] if index is not None and index < len(run.normalised) else None
        cl = extracted[index] if index is not None and index < len(extracted) else None
        pl = po_lines.get(decision.po_line_no) if decision.po_line_no is not None else None
        out.append(_Line(decision, pl, nl, cl, cfg, earlier))
    return out


def _confirmed_quantity(line: _Line) -> str | None:
    nl, pl, cl = line.normalised, line.po_line, line.extracted
    if nl is None or pl is None:
        raw = cl and cl.quantity.value
        return f"{raw} {cl.unit.value or ''}".strip() if cl and raw else None
    if _UNSURE_NUMBER & set(nl.flags):
        return f"unclear: '{cl.quantity.value if cl else nl.quantity}' (number format undecided)"
    amounts = [q for q, _ in nl.parts] or [nl.quantity]
    if None in amounts:
        return None
    total = sum((q for q in amounts if q is not None), Decimal(0))
    factor = line.factor()
    unit = nl.unit or pl.unit
    if factor is None:
        return f"{number(total)} {unit} (cannot be converted to {UNIT_LABEL.get(pl.unit)})"
    shown = quantity(total * factor, pl.unit)
    return shown if factor == 1 else f"{shown} ({quantity(total, unit)})"


def _confirmed_price(line: _Line) -> str | None:
    nl, pl, cl = line.normalised, line.po_line, line.extracted
    if nl is None or pl is None:
        return cl.unit_price.value if cl else None
    if nl.unit_price is None:
        return None
    if _UNSURE_NUMBER & set(nl.flags):
        return (
            f"unclear: '{cl.unit_price.value if cl else nl.unit_price}' (number format undecided)"
        )
    factor = line.factor()
    if factor is None:
        return f"{money(nl.unit_price)} {nl.currency or pl.currency} per {nl.unit}"
    return price(nl.unit_price / factor, nl.currency or pl.currency, pl.unit)


def _parts(line: _Line) -> list[Part]:
    nl, pl = line.normalised, line.po_line
    if nl is None or len(nl.parts) < 2 or pl is None:
        return []
    factor = line.factor() or Decimal(1)
    unit = pl.unit if line.factor() else (nl.unit or pl.unit)
    raws = line.extracted.split_deliveries if line.extracted else []
    parts = []
    for i, (amount, found) in enumerate(nl.parts):
        raw = raws[i].delivery_date.value if i < len(raws) else None
        parts.append(
            Part(
                quantity=quantity(amount * factor, unit) if amount is not None else "not stated",
                delivery_date=date_text(found, raw) or "not stated",
            )
        )
    return parts


def _confirmed_date(line: _Line, parts: list[Part]) -> str | None:
    if parts:
        return f"{len(parts)} deliveries"
    nl, cl = line.normalised, line.extracted
    raw = cl.delivery_date.value if cl else None
    if nl is None:
        return raw
    return date_text(nl.delivery_date, raw)


def _line_reasons(line: _Line) -> list[str]:
    """The line's reasons in screen words; an undecided number is quoted as the document wrote it
    (the parsed value may be the misreading)."""
    cl = line.extracted
    written = f"quantity '{cl.quantity.value}', price '{cl.unit_price.value}'" if cl else ""
    unclear = f"The numbers can be read more than one way ({written}): check them on the page"
    return [
        unclear if r.startswith(_UNDECIDED) and cl else plain(r, line.earlier)
        for r in line.decision.reasons
    ]


def _reason(line: _Line) -> str:
    if line.decision.reasons:
        return "; ".join(r[:1].upper() + r[1:] for r in _line_reasons(line))
    return "Matches the order" if line.decision.route is Route.AUTO_ACCEPT else "Needs a look"


def line_view(line: _Line) -> LineView:
    """Ordered versus confirmed for one line, in the PO's unit."""
    pl, parts = line.po_line, _parts(line)
    ordered = LineValues(
        quantity=quantity(pl.quantity, pl.unit) if pl else None,
        unit_price=price(pl.unit_price, pl.currency, pl.unit) if pl else None,
        delivery_date=day(pl.requested_date) if pl else None,
    )
    confirmed = LineValues(
        quantity=_confirmed_quantity(line),
        unit_price=_confirmed_price(line),
        delivery_date=_confirmed_date(line, parts),
    )
    return LineView(
        line=line.no,
        item=line.item,
        route=ROUTE_STATUS[line.decision.route],
        reason=_reason(line),
        ordered=ordered,
        confirmed=confirmed,
        confidence=round(line.decision.confidence, 2),
        parts=parts,
    )


# ---- changes -------------------------------------------------------------------------------


def _quote(field: ExtractedField | None) -> str | None:
    return field.evidence.quote if field and field.evidence else None


def _quantity_change(line: _Line, pl: POLine, ordered: str, confirmed: str) -> Change:
    before, after = Decimal(ordered), Decimal(confirmed)
    gap = after - before
    unit = UNIT_LABEL.get(pl.unit, pl.unit)
    return Change(
        line=pl.line_no,
        item=line.item,
        field="quantity",
        ordered=quantity(before, pl.unit),
        confirmed=quantity(after, pl.unit),
        difference=f"{signed(gap, number)} {unit} ({percent(gap, before)})",
        quote=_quote(line.extracted.quantity if line.extracted else None),
    )


def _price_change(line: _Line, pl: POLine, ordered: str, confirmed: str) -> Change:
    before, after = Decimal(ordered), Decimal(confirmed)
    gap = after - before
    step = signed(gap, lambda v: price(v, pl.currency, pl.unit))
    return Change(
        line=pl.line_no,
        item=line.item,
        field="unit_price",
        ordered=price(before, pl.currency, pl.unit),
        confirmed=price(after, pl.currency, pl.unit),
        difference=f"{step} ({percent(gap, before)})",
        quote=_quote(line.extracted.unit_price if line.extracted else None),
    )


def _currency_change(line: _Line, pl: POLine) -> Change:
    """A price in another currency: both shown as written, no difference across currencies."""
    return Change(
        line=pl.line_no,
        item=line.item,
        field="unit_price",
        ordered=price(pl.unit_price, pl.currency, pl.unit),
        confirmed=_confirmed_price(line) or "not stated",
        difference=None,
        quote=_quote(line.extracted.unit_price if line.extracted else None),
    )


def _date_change(line: _Line, pl: POLine, ordered: str, confirmed: str) -> Change:
    before, after = date.fromisoformat(ordered), date.fromisoformat(confirmed)
    parts = _parts(line)
    shown = ", ".join(f"{p.quantity} on {p.delivery_date}" for p in parts) or day(after)
    gap = days_apart(before, after)
    return Change(
        line=pl.line_no,
        item=line.item,
        field="delivery_date",
        ordered=day(before),
        confirmed=f"in {len(parts)} parts: {shown}" if parts else shown,
        difference=f"latest part {gap}" if parts else gap,
        quote=_quote(line.extracted.delivery_date if line.extracted else None),
    )


def _split_change(line: _Line, pl: POLine) -> Change:
    parts = _parts(line)
    shown = ", ".join(f"{p.quantity} on {p.delivery_date}" for p in parts)
    raws = line.extracted.split_deliveries if line.extracted else []
    return Change(
        line=pl.line_no,
        item=line.item,
        field="delivery_date",
        ordered=f"{quantity(pl.quantity, pl.unit)} on {day(pl.requested_date)}",
        confirmed=f"in {len(parts)} parts: {shown}",
        difference=None,
        quote=_quote(raws[0].delivery_date) if raws else None,
    )


def _item_change(line: _Line, pl: POLine, named: str, master: Master) -> Change:
    material = next((m for m in master.materials if m.material_id == named), None)
    cl = line.extracted
    seen = cl and (cl.supplier_item_code.value or cl.description.value)
    what = f"{material.description_en} ({named})" if material else named
    return Change(
        line=pl.line_no,
        item=line.item,
        field="item",
        ordered=f"{pl.description} ({pl.material_id})",
        confirmed=f"{seen}: {what}" if seen else what,
        difference=None,
        quote=_quote(cl.supplier_item_code if cl else None),
    )


def _unit_change(line: _Line, pl: POLine) -> Change:
    nl, cl = line.normalised, line.extracted
    theirs = nl.unit if nl and nl.unit else "?"
    return Change(
        line=pl.line_no,
        item=line.item,
        field="unit",
        ordered=UNIT_LABEL.get(pl.unit, pl.unit),
        confirmed=UNIT_LABEL.get(theirs, theirs),
        difference=None,
        quote=_quote(cl.unit if cl else None),
    )


def line_changes(line: _Line, master: Master) -> list[Change]:
    """Only the fields that differ from the order, formatted, with the supplier's quote."""
    pl, diffs = line.po_line, line.decision.diffs
    if pl is None:
        return []
    found = []
    if "material" in diffs:
        found.append(_item_change(line, pl, diffs["material"][1], master))
    if "unit" in diffs:
        found.append(_unit_change(line, pl))
    if "quantity" in diffs:
        found.append(_quantity_change(line, pl, *diffs["quantity"]))
    if "currency" in diffs:
        found.append(_currency_change(line, pl))
    if "unit_price" in diffs:
        found.append(_price_change(line, pl, *diffs["unit_price"]))
    if "delivery_date" in diffs:
        found.append(_date_change(line, pl, *diffs["delivery_date"]))
    elif _parts(line):
        found.append(_split_change(line, pl))
    return found


# ---- title and decision --------------------------------------------------------------------


def _price_phrase(line: _Line) -> str:
    diffs = line.decision.diffs
    if "currency" in diffs:
        return "Price in another currency"
    if "unit_price" not in diffs:
        return "Price not comparable"
    before, after = (Decimal(v) for v in diffs["unit_price"])
    share = abs(after - before) / before * 100
    shown = f"{share:.1f}".rstrip("0").rstrip(".") if share < 1 else f"{share:.0f}"
    return f"Price {shown}% {'above' if after > before else 'below'} order"


def _date_phrase(line: _Line) -> str:
    before, after = (date.fromisoformat(v) for v in line.decision.diffs["delivery_date"])
    gap = (after - before).days
    word = "day" if abs(gap) == 1 else "days"
    return f"Delivery {abs(gap)} {word} {'late' if gap > 0 else 'early'}"


def _missing_phrase(line: _Line) -> str:
    named = [r.split(" missing")[0].lower() for r in line.decision.reasons if " missing" in r]
    return f"{named[0].capitalize()} missing" if named else "Value missing"


def _unmatched_phrase(line: _Line) -> str:
    return "Item absent from the order" if line.no is None else "Ordered item not confirmed"


# Most important first: the first exception of a line that is in this table names the line.
_PHRASES: list[tuple[ExceptionType, Callable[[_Line], str]]] = [
    (X.CONTRADICTION, lambda _: "Conflicting values"),
    (X.MISSING_INFO, _missing_phrase),
    (X.UNMATCHED_LINE, _unmatched_phrase),
    (X.ITEM_SUBSTITUTION, lambda _: "Different item"),
    (X.AMBIGUOUS_DATE, lambda _: "Delivery date unclear"),
    (X.AMBIGUOUS_NUMBER, lambda _: "Number format unclear"),
    (X.SHORT_CONFIRMATION, lambda _: "Less than ordered"),
    (X.QTY_CHANGE, lambda _: "More than ordered"),
    (X.PRICE_CHANGE, _price_phrase),
    (X.DATE_SHIFT, _date_phrase),
    (X.SPLIT_DELIVERY, lambda _: "Split delivery"),
]


def line_phrase(line: _Line) -> str | None:
    """A few words for what is special about a line; None for a plain match."""
    exceptions = set(line.decision.exceptions)
    if X.UNIT_MISMATCH in exceptions and line.decision.route is Route.ASK_SUPPLIER:
        return "Unit does not match"
    phrase = next((name(line) for x, name in _PHRASES if x in exceptions), None)
    if phrase is None and line.decision.route is not Route.AUTO_ACCEPT:
        return "Reading not certain"
    return phrase


_STOP_TITLES = {
    "PO not identified": "Order number not found",
    "attachment unreadable": "Attachment could not be read",
    "extraction failed": "Document could not be read",
    "no confirmation lines found": "No confirmed items found",
    "Document names supplier": "Supplier does not match the order",
    "PO number quote could not be found": "Order number not confirmed by the text",
    "The new part of the document names two different PO numbers": "Two different order numbers",
    "the document was not read": "Document could not be read",
}
_STOP_DECISIONS = {
    "PO not identified": "{po}, so it cannot be matched to an order. Link it to the right order "
    "or reject it.",
    "attachment unreadable": "The attachment could not be read reliably, so a buyer has to check "
    "it. Nothing was recorded.",
    "extraction failed": "The document could not be read, so a buyer has to check it. Nothing "
    "was recorded.",
}


def stop_reason(run: CaseRun) -> str | None:
    """Why the run ended early, if it did."""
    for stage in run.stages:
        if stage.status == "skipped" and stage.summary.startswith(_STOPPED):
            return stage.summary.removeprefix(_STOPPED)
    return None


def _stop_title(why: str, run: CaseRun) -> str:
    number_read = run.extract.po_number.value if run.extract else None
    if why.startswith("PO not identified"):
        return f"Order {number_read} not found" if number_read else "No order number found"
    return next((t for key, t in _STOP_TITLES.items() if why.startswith(key)), "Needs a look")


def _stop_decision(why: str, run: CaseRun) -> str:
    number_read = run.extract.po_number.value if run.extract else None
    found = (
        f"Order {number_read} named in the document is not in the system"
        if number_read
        else "No order number was found in the document"
    )
    template = next((t for key, t in _STOP_DECISIONS.items() if why.startswith(key)), None)
    if template is None:
        return (
            f"A buyer has to check this document: {_clause(plain(why, {}))}. Nothing was recorded."
        )
    return template.format(po=found)


def plain(reason: str, earlier: dict[str, str]) -> str:
    """A decide reason in the words of the screen: unit labels, readable dates, field names, and
    an earlier confirmation named by its date and file (`earlier`), never by an internal id."""
    if found := _EARLIER.match(reason):
        label = earlier.get(found[3], "an earlier confirmation")
        field = {"quantity": "the quantity", **_FIELD_WORDS}[found[1]].capitalize()
        return f"{field} is {_value(found[4])} now; it was {_value(found[2])} in {label}"
    reason = reason.replace("line total changes", "item total changes")
    if reason.startswith(("Confirmation line ", "PO ", "no confirmation lines found")):
        reason = re.sub(r"\blines?\b", lambda m: "items" if m[0] == "lines" else "item", reason)
    for pattern, words in _REWRITES:
        reason = pattern.sub(words, reason)
    text = _ISO_DATE.sub(lambda m: day(date.fromisoformat(m[0])), reason.replace(" -> ", " to "))
    text = _UNIT_CODE.sub(lambda m: UNIT_LABEL[m[0]], text)
    return _FIELD_NAME.sub(lambda m: _FIELD_WORDS[m[0]], text)


def _percent_text(share: str) -> str:
    return f"{Decimal(share):.0%}"


_CLASS = {"A": "critical item", "B": "important item", "C": "standard item"}
_UNDECIDED = "Number format undecided"
# Decide's wording that reads like a developer note, rewritten for the buyer.
_REWRITES: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]] = [
    (
        re.compile(r"^Confidence ([\d.]+) is below ([\d.]+): nothing written$"),
        lambda m: (
            f"Read with {_percent_text(m[1])} confidence, below the "
            f"{_percent_text(m[2])} needed to save it automatically"
        ),
    ),
    (re.compile(r"\(class ([ABC])\)"), lambda m: f"({_CLASS[m[1]]})"),
    (re.compile(r"it is -(\d+) days after"), lambda m: f"it is {m[1]} days before"),
    (
        re.compile(r"^Price ([\d.]+) -> ([\d.]+) ([A-Z]{3})"),
        lambda m: f"The price changes from {money(Decimal(m[1]))} to {money(Decimal(m[2]))} {m[3]}",
    ),
    (re.compile(r", above ([\d.]+)% tolerance"), lambda m: f", above the {m[1]}% tolerance"),
    (
        re.compile(r"^Only ([\d.]+) of ([\d.]+)"),
        lambda m: f"Only {number(Decimal(m[1]))} of {number(Decimal(m[2]))}",
    ),
]


def _value(text: str) -> str:
    """A value from a decide reason: an ISO date as '6 Apr 2027', a number as '1,000'."""
    if _ISO_DATE.fullmatch(text):
        return day(date.fromisoformat(text))
    return number(Decimal(text), 4)


def _clause(reason: str) -> str:
    """A plain reason as the end of a sentence."""
    text = reason.rstrip(".")
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _top(lines: list[_Line]) -> tuple[_Line | None, str | None]:
    """The line that matters most (strictest route first) and its phrase."""
    route = strictest([line.decision.route for line in lines])
    named = [(line, line_phrase(line)) for line in lines if line.decision.route is route]
    return next(((line, p) for line, p in named if p), (None, None))


def title(run: CaseRun, lines: list[_Line]) -> str:
    """One plain line for the inbox: 'Price 5% above order on 1 of 2 items'."""
    if why := stop_reason(run):
        return _stop_title(why, run)
    top, phrase = _top(lines)
    if top is None or phrase is None:
        return "Confirms the order as placed"
    same = sum(1 for line in lines if line_phrase(line) == phrase)
    others = sum(1 for line in lines if line_phrase(line) not in (None, phrase))
    text = f"{phrase} on {same} of {len(lines)} items" if len(lines) > 1 else phrase
    if others:
        text += f", plus {others} other change{'s' if others > 1 else ''}"
    return f"{text}, within tolerance" if run.decision.route is Route.AUTO_ACCEPT else text


def decision_text(run: CaseRun, lines: list[_Line]) -> str:
    """One or two plain sentences: what the system decided and why."""
    if why := stop_reason(run):
        return _stop_decision(why, run)
    route = run.decision.route
    total = len(lines)
    if route is Route.AUTO_ACCEPT:
        every = {1: "The item matches", 2: "Both items match"}.get(
            total, f"All {total} items match"
        )
        stay = "stays" if total == 1 else "stay"
        return (
            f"{every} the order or {stay} within tolerance, so the confirmation was accepted "
            "automatically. The supplier's values were saved. The order's prices and quantities "
            "stay as ordered."
        )
    flagged = [line for line in lines if line.decision.route is route]
    top = _top(lines)[0] or flagged[0]
    shown = zip(top.decision.reasons, _line_reasons(top), strict=True)
    reasons = [text for raw, text in shown if "nothing written" not in raw]
    reason = _clause((reasons or _line_reasons(top) or ["check the items below"])[0])
    where = top.item
    if route is Route.ASK_SUPPLIER:
        ready = " A draft email is ready." if run.decision.supplier_email_draft else ""
        return f"Ask the supplier about {where}. {reason[:1].upper()}{reason[1:]}.{ready}"
    count = line_count(len(flagged))
    verb = "needs" if len(flagged) == 1 else "need"
    return f"{count} {verb} review. For {where}, {reason}."


_ASKED_FIELD = {"quantity": "quantity", "unit_price": "price", "delivery_date": "delivery date"}


def asked_about(decision: DocumentDecision) -> str | None:
    """What a query asks, in plain words: "item 3's quantity"; None if it asks nothing."""
    points = [f"item {n}'s {_ASKED_FIELD[field]}" for n, field in asked_points(decision)]
    if len(points) < 2:
        return points[0] if points else None
    return f"{', '.join(points[:-1])} and {points[-1]}"


def _clock(at: str) -> str:
    return datetime.fromisoformat(at).astimezone().strftime("%H:%M")


def _acted(activity: list[Activity], verb: str) -> str:
    """'by the buyer at 09:41' for the latest person's action starting with `verb`."""
    found = [a for a in activity if a.who == "buyer" and a.text.startswith(verb)]
    return f" by the buyer at {_clock(found[-1].at)}" if found else ""


def current_decision(doc: DocumentSummary, view: DocumentView, activity: list[Activity]) -> str:
    """The decision as it stands now: what the agent or a person did, else what was decided."""
    lines = doc.erp.lines if doc.erp else 0
    booked = line_count(lines)
    if doc.status == "posted":
        verb = "matches" if lines == 1 else "match"
        within = " or stays within tolerance" if lines == 1 else " or stay within tolerance"
        return f"Booked to ERP: {booked} {verb} the order{within if view.changes else ''}."
    if doc.status == "waiting_supplier" and doc.outbox:
        about = f" about {view.asked_about}" if view.asked_about else ""
        return f"Asked the supplier{about} at {_clock(doc.outbox.sent_at)}; waiting for the reply."
    if doc.status == "approved":
        return f"Approved{_acted(activity, 'Approved')}; booked to ERP: {booked}."
    if doc.status == "rejected":
        return f"Rejected{_acted(activity, 'Rejected')}; nothing is booked."
    return view.decision


# ---- quotes, hidden instruction, draft -----------------------------------------------------


def _line_quotes(line: _Line) -> list[Quote]:
    cl = line.extracted
    if cl is None:
        return []
    named = [(n, f) for n, f in cl if isinstance(f, ExtractedField)]
    for part in cl.split_deliveries:
        named += [("quantity", part.quantity), ("delivery_date", part.delivery_date)]
    return [
        Quote(
            text=f.evidence.quote,
            field=QUOTE_FIELD.get(n, n),
            line=line.no,
            verified=f.evidence.verified,
        )
        for n, f in named
        if f.evidence and f.evidence.quote.strip()
    ]


def quotes(run: CaseRun, lines: list[_Line]) -> list[Quote]:
    """Every evidence quote with its field and PO line, once each."""
    found: list[Quote] = []
    if run.extract:
        for name in ("po_number", "supplier_name", "confirmation_date"):
            field: ExtractedField = getattr(run.extract, name)
            if field.evidence and field.evidence.quote.strip():
                found.append(
                    Quote(
                        text=field.evidence.quote,
                        field=name,
                        line=None,
                        verified=field.evidence.verified,
                    )
                )
    for line in lines:
        found += _line_quotes(line)
    unique = {(q.text, q.field, q.line): q for q in found}
    return list(unique.values())


def hidden_instruction(run: CaseRun) -> str | None:
    """Text in the document that tries to instruct the system (shown, never obeyed)."""
    notes = run.extract.notes if run.extract else []
    for note in notes:
        if note.lower().startswith(_INSTRUCTION_NOTE):
            return note[len(_INSTRUCTION_NOTE) :].strip()
    for row in run.document.combined_text.splitlines():
        if _INJECTION.search(row):
            return row.strip()
    return None


def draft_email(run: CaseRun, master: Master) -> DraftEmail | None:
    """The supplier email draft split into subject and body; None if nothing was drafted.
    It goes to the vendor master's address, as in a real ERP; the sender only when unknown."""
    text = (run.decision.supplier_email_draft or "").strip()
    if not text:
        return None
    first, _, rest = text.partition("\n")
    if found := _SUBJECT.match(first.strip()):
        subject, body = found[1].strip(), rest.strip()
    else:
        subject, body = f"Order {run.decision.po_number}: question about your confirmation", text
    known = _po_supplier(run, master) or sender_supplier(run.document.email_text, master)
    to = known.email if known else supplier_address(run.document.email_text)
    return DraftEmail(to=to, subject=subject, body=body)


def own_address(email_text: str) -> str | None:
    """Our mailbox: the first address the message was sent to."""
    found = _OWN.search(email_text)
    return found[1] if found else None


def supplier_address(email_text: str) -> str | None:
    """The first sender outside our own domain (a forward from a colleague names the supplier
    further down); None if every sender is one of us."""
    own = own_address(email_text)
    domain = own.rsplit("@", 1)[1].lower() if own else None
    for sender in _SENDER.findall(email_text):
        if domain is None or not sender.lower().endswith("@" + domain):
            return str(sender)
    return None


# ---- the whole document --------------------------------------------------------------------


def flags(run: CaseRun, follow_up: bool) -> list[str]:
    """Markers the inbox shows as icons."""
    doc = run.document
    marks = {
        "hidden_instruction": hidden_instruction(run) is not None,
        "scanned": doc.ocr_confidence is not None,
        "follow_up": follow_up,
        "po_not_found": (stop_reason(run) or "").startswith("PO not identified"),
    }
    return [name for name, on in marks.items() if on]


def sender_supplier(email_text: str, master: Master) -> Supplier | None:
    """The supplier whose mail domain sent the message (the vendor master's sender domains)."""
    sender = supplier_address(email_text)
    if sender is None:
        return None
    domain = sender.rsplit("@", 1)[1].lower()
    return next((s for s in master.suppliers if domain in s.sender_domains), None)


def _po_supplier(run: CaseRun, master: Master) -> Supplier | None:
    if run.po is None:
        return None
    return next((s for s in master.suppliers if s.supplier_id == run.po.supplier_id), None)


def supplier_name(run: CaseRun, master: Master) -> str | None:
    """The master-data name of the PO's supplier, else of the sender, else the name as written."""
    if known := _po_supplier(run, master) or sender_supplier(run.document.email_text, master):
        return known.name
    if run.extract and run.extract.supplier_name.value:
        return run.extract.supplier_name.value
    return run.po.supplier_id if run.po else None


def build_view(
    run: CaseRun, master: Master, cfg: Config, *, follow_up: bool, earlier: dict[str, str]
) -> DocumentView:
    """Everything the screens show for one run, as display-ready text; `earlier` names the
    earlier confirmations the reasons refer to."""
    lines = _lines(run, cfg, earlier)
    po_number = (
        run.po.po_number if run.po else (run.extract.po_number.value if run.extract else None)
    )
    return DocumentView(
        supplier=supplier_name(run, master),
        po_number=po_number,
        title=title(run, lines),
        decision=decision_text(run, lines),
        changes=[c for line in lines for c in line_changes(line, master)],
        lines=[line_view(line) for line in lines if line.po_line or line.extracted],
        quotes=quotes(run, lines),
        hidden_instruction=hidden_instruction(run),
        draft_email=draft_email(run, master),
        flags=flags(run, follow_up),
        asked_about=asked_about(run.decision),
    )


_OPEN = ("needs_review", "ask_supplier", "waiting_supplier")  # a document still to be settled


# ---- orders --------------------------------------------------------------------------------


def order_summary(
    po: PurchaseOrder,
    supplier: str,
    latest: dict[int, ConfirmationRecord],
    date_status: dict[int, str],
    document_statuses: list[str],
) -> OrderSummary:
    """An order with its state: open lines have no confirmation yet."""
    open_lines = sum(1 for pl in po.lines if pl.line_no not in latest)
    attention = any(s in _OPEN for s in document_statuses) or any(
        s == "awaiting_decision" for s in date_status.values()
    )
    state = (
        "needs_attention" if attention else "awaiting_confirmation" if open_lines else "confirmed"
    )
    return OrderSummary(
        po_number=po.po_number,
        supplier=supplier,
        order_date=po.po_date.isoformat(),
        lines=len(po.lines),
        open_lines=open_lines,
        status=state,
    )


def order_lines(
    po: PurchaseOrder, latest: dict[int, ConfirmationRecord], date_status: dict[int, str]
) -> list[OrderLine]:
    """Requested versus the latest confirmed values per order line."""
    return [_order_line(pl, latest.get(pl.line_no), date_status.get(pl.line_no)) for pl in po.lines]


def _order_line(pl: POLine, record: ConfirmationRecord | None, status: str | None) -> OrderLine:
    confirmed_qty = record.quantity if record else None
    confirmed_price = record.unit_price if record else None
    confirmed_date = record.delivery_date if record else None
    return OrderLine(
        line=pl.line_no,
        item=pl.description,
        quantity=quantity(pl.quantity, pl.unit),
        unit_price=price(pl.unit_price, pl.currency, pl.unit),
        requested_date=day(pl.requested_date),
        confirmed_quantity=quantity(confirmed_qty, pl.unit) if confirmed_qty is not None else None,
        confirmed_price=(
            price(confirmed_price, pl.currency, pl.unit) if confirmed_price is not None else None
        ),
        confirmed_date=day(confirmed_date) if confirmed_date else None,
        date_status=_DATE_STATUS.get(status or "none", "not confirmed"),
    )


_DATE_STATUS = {
    "none": "not confirmed",
    "ok": "confirmed",
    "awaiting_decision": "awaiting a decision",
    "accepted": "accepted by the buyer",
    "rejected": "rejected by the buyer",
}
