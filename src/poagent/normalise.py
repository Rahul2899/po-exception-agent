"""Stage 4: turn raw extracted text into numbers, dates and units. Pure: no I/O, no globals."""

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Literal

from poagent.config import Config
from poagent.models import (
    ConfirmationLine,
    ExtractedField,
    NormalisedDate,
    NormalisedLine,
    SupplierProfile,
)

Style = Literal["de", "en"]

_SPACES = "\u00a0\u202f "
_NUMBER = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*")
_BASIS = re.compile(r"(?:je|per|pro|/)\s*100(?!\d)", re.IGNORECASE)
_WEEK = re.compile(
    r"(?<![a-z])(?:(20\d\d)[\s/-]*)?(?:kalenderwoche|woche|week|kw|cw|wk|w)\s*\.?\s*(\d{1,2})(?!\d)"
    r"(?:\s*[/-]\s*(20\d\d))?",
    re.IGNORECASE,
)
_NUMERIC_DATE = re.compile(
    r"(?<![\d.])(\d{1,4})\s*[./-]\s*(\d{1,2})(?:\s*[./-]\s*(\d{2,4}))?(?!\d)"
)
_MONTH_NAMES = [
    "jan january januar jänner jän",
    "feb february februar",
    "mar march märz maerz mär mrz",
    "apr april",
    "may mai",
    "jun june juni",
    "jul july juli",
    "aug august",
    "sep sept september",
    "oct october okt oktober",
    "nov november",
    "dec december dez dezember",
]
_MONTHS = {name: number for number, names in enumerate(_MONTH_NAMES, 1) for name in names.split()}
_CURRENCIES = {"€": "EUR", "euro": "EUR", "£": "GBP", "pound": "GBP", "pfund": "GBP", "$": "USD"}
# A symbol, a word, or any three capitals (USD, CHF, SEK ...); known units (PCE, KG) are skipped.
_CURRENCY_IN_TEXT = re.compile(r"[€£$]|\b(?i:euro|pound|pfund)\b|\b[A-Z]{3}\b")
_UNPARSEABLE_DATE = NormalisedDate(value=None, precision="day", flags=["unparseable_date"])


def _clue(token: str) -> Style | None:
    """Which number style does this one token prove? None if it fits both."""
    t = token.translate(str.maketrans("", "", _SPACES))
    if "," in t and "." in t:
        return "de" if t.rfind(",") > t.rfind(".") else "en"
    sep = "," if "," in t else "."
    head, *groups = t.split(sep)
    if not groups:
        return None
    if len(groups) == 1 and (len(groups[0]) != 3 or head == "0"):
        return "de" if sep == "," else "en"
    if len(groups) > 1 and all(len(g) == 3 for g in groups):
        return "en" if sep == "," else "de"
    return None


def detect_number_style(texts: list[str]) -> Style | None:
    """Decide the number style of a whole document from the numbers that prove it, else None."""
    clues = {_clue(token) for text in texts for token in _NUMBER.findall(text)} - {None}
    return clues.pop() if len(clues) == 1 else None


def _canonical(token: str, style: Style | None) -> tuple[str | None, list[str]]:
    """The number as plain digits with '.' as decimal point; None if it is not a number."""
    kinds = {c for c in token if c in ".,"}
    if not kinds:
        return token, []
    if kinds == {".", ","}:
        decimal = "," if token.rfind(",") > token.rfind(".") else "."
        thousands = "," if decimal == "." else "."
        return token.replace(thousands, "").replace(decimal, "."), []
    sep = kinds.pop()
    head, *groups = token.split(sep)
    if len(groups) > 1:  # a repeated separator can only group thousands (1.250.000)
        grouped = all(len(g) == 3 for g in groups) and len(head) <= 3
        return (head + "".join(groups) if grouped else None), []
    tail = groups[0]
    if len(tail) != 3 or head == "0":
        return f"{head}.{tail}", []
    if style is None:  # "1.250" with no clue: guess thousands, flag it
        return head + tail, ["ambiguous_number"]
    thousands_sep = "." if style == "de" else ","
    return (head + tail if sep == thousands_sep else f"{head}.{tail}"), []


def parse_number(raw: str, style: Style | None) -> tuple[Decimal | None, list[str]]:
    """Read the first number in the text; an undecidable 1.250 is flagged, not guessed silently."""
    found = _NUMBER.search(raw)
    if found is None:
        return None, ["unparseable_number"]
    digits, flags = _canonical(found.group().translate(str.maketrans("", "", _SPACES)), style)
    if digits is None:
        return None, ["unparseable_number"]
    return Decimal(digits), flags


def parse_unit(raw: str, cfg: Config) -> str | None:
    """Map a written unit (Stk, pcs, kg, t) to the canonical unit; None if unknown."""
    table = {k.casefold(): v for k, v in cfg.units.equivalents.items()}
    table |= {v.casefold(): v for v in cfg.units.equivalents.values()}
    key = raw.strip().casefold()
    return table.get(key) or table.get(key.rstrip("."))


def price_basis(text: str) -> int:
    """100 if the price is quoted per 100 units ('je 100 Stk', 'per 100 pcs'), else 1."""
    return 100 if _BASIS.search(text) else 1


def _plain_date(year: int, month: int, day: int, po_date: date) -> NormalisedDate:
    """A calendar date, flagged if it is before the PO date; invalid dates such as 31.02. fail."""
    try:
        value = date(year, month, day)
    except ValueError:
        return NormalisedDate(value=None, precision="day", flags=["invalid_date"])
    flags = ["before_po_date"] if value < po_date else []
    return NormalisedDate(value=value, precision="day", flags=flags)


def _next_occurrence(month: int, day: int, po_date: date) -> NormalisedDate:
    """No year written: the first such day on or after the PO date (Feb 29 skips to a leap year)."""
    for year in range(po_date.year, po_date.year + 5):
        try:
            value = date(year, month, day)
        except ValueError:
            continue
        if value >= po_date:
            return NormalisedDate(value=value, precision="day", flags=["year_inferred"])
    return NormalisedDate(value=None, precision="day", flags=["invalid_date"])


def _calendar_week(found: re.Match[str], po_date: date, weekday: str) -> NormalisedDate:
    """ISO week to the supplier's weekday; with no year, the first such week on or after the PO."""
    stated = found.group(1) or found.group(3)
    first_year = po_date.isocalendar().year
    for year in [int(stated)] if stated else [first_year, first_year + 1]:
        try:
            value = date.fromisocalendar(year, int(found.group(2)), 5 if weekday == "friday" else 1)
        except ValueError:
            continue
        if stated or value >= po_date:
            flags = ["from_calendar_week"] + (["before_po_date"] if value < po_date else [])
            return NormalisedDate(value=value, precision="week", flags=flags)
    return NormalisedDate(value=None, precision="week", flags=["invalid_date"])


def _day_month_year(text: str, month: int, po_date: date) -> NormalisedDate:
    """A date written with a month name: never ambiguous, whatever the word order."""
    numbers = re.findall(r"\d+", text)
    day = next((int(n) for n in numbers if len(n) <= 2), None)
    year = next((int(n) for n in numbers if len(n) == 4), None)
    if day is None:
        return _UNPARSEABLE_DATE
    return _plain_date(year, month, day, po_date) if year else _next_occurrence(month, day, po_date)


def _day_and_month(a: int, b: int, locale: str | None) -> tuple[int, int, bool]:
    """(day, month, ambiguous) from two numbers; only a known locale settles a/b both <= 12."""
    if a > 12:  # only day-first fits
        return a, b, False
    if b > 12:  # only month-first fits
        return b, a, False
    if a == b or locale:  # same date either way, or the supplier's locale decides
        return (b, a, False) if locale == "mdy" else (a, b, False)
    return a, b, True  # unknown locale: guess day first and flag it


def _numeric_date(found: re.Match[str], po_date: date, locale: str | None) -> NormalisedDate:
    """dd.mm.yyyy, mm/dd/yyyy, yyyy-mm-dd, 14.01. : the locale decides only when both orders fit."""
    first, second, third = found.groups()
    if len(first) == 4:
        return (
            _plain_date(int(first), int(second), int(third), po_date)
            if third
            else _UNPARSEABLE_DATE
        )
    day, month, ambiguous = _day_and_month(int(first), int(second), locale)
    if third is None:
        result = _next_occurrence(month, day, po_date)
    elif len(third) in (2, 4):
        result = _plain_date(int(third) + 2000 * (len(third) == 2), month, day, po_date)
    else:
        return _UNPARSEABLE_DATE
    flags = result.flags + (["format_ambiguous"] if ambiguous else [])
    return result.model_copy(update={"flags": flags})


def _month_in_date(raw: str) -> int | None:
    """The month named as part of a date ('12. April', 'April 12'); a stray 'may' is not one."""
    text = raw.casefold()
    for word in re.finditer(r"[a-zäöü]+", text):
        number = _MONTHS.get(word.group())
        day_before = re.search(r"\d+(?:st|nd|rd|th|\.)?\s*(?:of\s+|[-/])?$", text[: word.start()])
        day_after = re.match(r"\.?\s*[-/,]?\s*\d", text[word.end() :])
        if number and (day_before or day_after):
            return number
    return None


def parse_date(
    raw: str,
    *,
    po_date: date,
    locale: Literal["dmy", "mdy"] | None,
    kw_weekday: Literal["monday", "friday"],
) -> NormalisedDate:
    """Read a delivery date; anything readable two ways is flagged, never guessed silently."""
    if week := _WEEK.search(raw):
        return _calendar_week(week, po_date, kw_weekday)
    numeric, month = _NUMERIC_DATE.search(raw), _month_in_date(raw)
    if numeric and (numeric.group(3) or not month):  # a full numeric date beats any month word
        result = _numeric_date(numeric, po_date, locale)
        if month and result.value and result.value.month != month:
            return result.model_copy(update={"flags": [*result.flags, "format_ambiguous"]})
        return result
    return _day_month_year(raw, month, po_date) if month else _UNPARSEABLE_DATE


def _value(field: ExtractedField) -> str | None:
    """The field's text, or None when it is absent or blank."""
    return field.value.strip() or None if field.value else None


def _currency(line: ConfirmationLine, cfg: Config) -> tuple[str | None, list[str]]:
    """EUR, € and Euro become EUR; a code or symbol in the price text counts too."""
    in_price = (m.group() for m in _CURRENCY_IN_TEXT.finditer(line.unit_price.value or ""))
    raw = _value(line.currency) or next((w for w in in_price if parse_unit(w, cfg) is None), None)
    if raw is None:
        return None, []
    key = raw.casefold()
    code = _CURRENCIES.get(key) or (key.upper() if re.fullmatch(r"[a-z]{3}", key) else None)
    return code, [] if code else ["unknown_currency"]


def _price(raw: str, style: Style | None) -> tuple[Decimal | None, list[str]]:
    """A price per canonical unit: a 'per 100' basis is divided out and flagged."""
    value, flags = parse_number(_BASIS.sub("", raw), style)
    if value is None or price_basis(raw) == 1:
        return value, flags
    return value / 100, [*flags, "price_per_100"]


def _delivery_date(
    raw: str | None, po_date: date, profile: SupplierProfile | None, cfg: Config
) -> NormalisedDate | None:
    """Parse with the supplier's locale; unknown keeps the flag but follows the config default."""
    if raw is None:
        return None
    locale = profile.date_locale if profile else None
    weekday = profile.kw_weekday if profile else cfg.dates.kw_default_weekday
    parsed = parse_date(raw, po_date=po_date, locale=locale, kw_weekday=weekday)
    if locale is not None or "format_ambiguous" not in parsed.flags:
        return parsed
    guess = parse_date(raw, po_date=po_date, locale=cfg.dates.default_locale, kw_weekday=weekday)
    return guess.model_copy(update={"flags": parsed.flags})


def _verified(line: ConfirmationLine) -> bool:
    """Every value that is present carries a verified quote."""
    fields = [
        line.supplier_item_code,
        line.description,
        line.quantity,
        line.unit,
        line.unit_price,
        line.currency,
        line.delivery_date,
        line.po_line_ref,
    ]
    for part in line.split_deliveries:
        fields += [part.quantity, part.delivery_date]
    return all(f.value is None or (f.evidence is not None and f.evidence.verified) for f in fields)


def _number(field: ExtractedField, style: Style | None, flags: list[str]) -> Decimal | None:
    """Parse one quantity field, adding any flags to the line's flag list."""
    raw = _value(field)
    if raw is None:
        return None
    value, found = parse_number(raw, style)
    flags += found
    return value


_GROUPED = re.compile(r"\d{1,3}([.,])\d{3}(?!\d)")


def _role_style(quantities: list[str | None], price: str | None) -> Style | None:
    """No document clue: a grouped quantity (4.550) is thousands, a grouped price (1,176) decimals.

    Only different separators decide it; the same separator in both places stays undecided.
    """
    texts = [t or "" for t in quantities]
    q = {m.group(1) for t in texts for m in _GROUPED.finditer(t)}
    p = {m.group(1) for m in _GROUPED.finditer(_BASIS.sub("", price or ""))}
    if len(q) == 1 and len(p) == 1 and q != p:
        return "de" if q == {"."} else "en"
    return None


_OCR_GROUP = re.compile(r"\d([^\d\s])\d{3}(?!\d)")
_THOUSANDS: dict[Style | None, str] = {"en": ",", "de": "."}


def _ocr_doubt(raw: str, style: Style | None) -> bool:
    """A scanned quantity that text recognition may have changed: '.' and ',' are easily
    swapped ('4,850' read as '4.850'), a separator can turn into another mark ('1;000'), and
    the digits before a separator can be lost ('000'). Such a value is unclear, not a fact."""
    if re.match(r"0\d", raw.strip()):
        return True
    return any(m[1] != _THOUSANDS.get(style) for m in _OCR_GROUP.finditer(raw))


def normalise_line(
    line: ConfirmationLine,
    index: int,
    *,
    po_date: date,
    profile: SupplierProfile | None,
    style: Style | None,
    cfg: Config,
    ocr: bool = False,
    contradictions: Sequence[str] = (),
) -> NormalisedLine:
    """Stage 4 for one line. Quantity and price stay in the supplier's unit (decide converts)."""
    flags: list[str] = ["ocr_text"] if ocr else []
    raw_price = _value(line.unit_price)
    quantities = [_value(line.quantity), *(_value(p.quantity) for p in line.split_deliveries)]
    style = style or _role_style(quantities, raw_price)
    if ocr and any(_ocr_doubt(q, style) for q in quantities if q):
        flags.append("ambiguous_number")
    quantity = _number(line.quantity, style, flags)
    price, price_flags = _price(raw_price, style) if raw_price else (None, [])
    raw_unit = _value(line.unit)
    unit = parse_unit(raw_unit, cfg) if raw_unit else None
    currency, currency_flags = _currency(line, cfg)
    date_ = _delivery_date(_value(line.delivery_date), po_date, profile, cfg)
    parts = [
        (
            _number(p.quantity, style, flags),
            _delivery_date(_value(p.delivery_date), po_date, profile, cfg),
        )
        for p in line.split_deliveries
    ]
    flags += price_flags + currency_flags + (["unknown_unit"] if raw_unit and unit is None else [])
    for found in [date_, *(d for _, d in parts)]:
        flags += found.flags if found else []
    ref = re.search(r"\d+", line.po_line_ref.value or "")
    return NormalisedLine(
        index=index,
        supplier_item_code=_value(line.supplier_item_code),
        description=_value(line.description),
        quantity=quantity,
        unit=unit,
        unit_price=price,
        currency=currency,
        delivery_date=date_,
        parts=parts,
        po_line_ref=int(ref.group()) if ref else None,
        flags=list(dict.fromkeys(flags)),
        evidence_verified=_verified(line),
        contradictions=list(contradictions),
    )
