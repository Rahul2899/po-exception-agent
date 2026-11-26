"""Offline baseline extractor: regex rules for the formats our generator writes.

It reads the newest part of the email and the attachment, finds one record per position
(pipe rows, numbered lists, labelled blocks, PDF table, list, two-column and letter text),
and copies every value with an exact quote. It never interprets numbers or dates.
"""

import re
from typing import Literal, NamedTuple

from poagent.config import Config
from poagent.extract import PO_CONFLICT_NOTE, Extractor, LLMExtractor, contradiction_note
from poagent.llm import LLMClient
from poagent.models import (
    ConfirmationExtract,
    ConfirmationLine,
    DeliveryPart,
    Evidence,
    ExtractedField,
    RawDocument,
)

_I = re.IGNORECASE
_NUM = r"\d+(?:[.,]\d+)*"
_CUR = r"EUR|GBP|€|£|Euro"
_UNIT = r"Stück|Stueck|Stk\.?|St\.|pcs|pc|kg|t|PCE|TNE"
_MONTH = (
    "januar|jänner|january|jan|februar|february|feb|märz|maerz|marz|march|mär|mar|april|apr|"
    "mai|may|juni|june|jun|juli|july|jul|august|aug|september|sept|sep|oktober|october|okt|oct|"
    "november|nov|dezember|december|dez|dec"
)
_DATE = (
    r"(?:KW|CW|Kalenderwoche|week|wk)\s*\.?\s*\d{1,2}(?:\s*/\s*\d{4})?"
    rf"|\d{{1,2}}\.?\s*(?:{_MONTH})\.?\s*(?:,?\s*\d{{4}})?"
    rf"|(?:{_MONTH})\.?\s*\d{{1,2}}(?:st|nd|rd|th)?\s*,\s*\d{{4}}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    r"|\d{1,2}\.\d{1,2}\.(?!\d)"
    r"|\d{1,2}/\d{1,2}(?![\d/])"
)
_LABEL = (
    r"(?<![A-Za-z])(?:Liefertermin|Lieferdatum|Lieferung|Liefertag|Wunschtermin|"
    r"Delivery(?:\s+date)?)"
)
_CODE = r"(?<![A-Za-z])[A-Z]{2}-(?:\d{4}|[A-Z]{3}\d)(?![-\d])"  # OCR may glue the code to words

_CODE_SPAN = re.compile(rf"(?:\(\s*(?:Art\.-Nr\.|Item no\.)\s*)?({_CODE})\s*\)?")
_MARKER = re.compile(r"^\s*(?:(?:Pos|Position|Item)[.\s]*)?(\d{1,3})\s*[)·:.|,-]?\s*", _I)
_KEYWORD = re.compile(r"^\s*(?:Pos|Position|Item)[.\s]*\d", _I)
_PRICE = re.compile(
    rf"(?P<n>{_NUM})\s*(?P<cur>{_CUR})\s*(?:je|per|pro|/)\s*(?P<basis>100)?\s*(?P<u>{_UNIT})"
    rf"|(?P<cur2>{_CUR})\s*(?P<n2>{_NUM})\s*(?:je|per|pro|/)\s*(?P<basis2>100)?\s*(?P<u2>{_UNIT})",
    _I,
)
_QTY = re.compile(rf"(?<![\w.,])(?P<n>{_NUM})\s*(?P<u>{_UNIT})(?![A-Za-zÄÖÜäöü])", _I)
_PART = re.compile(
    rf"(?:Teillieferung|Teil|Part)\s*\d+\s*[:.]?\s*(?P<n>{_NUM})\s*(?P<u>{_UNIT})(?![A-Za-zÄÖÜäöü])",
    _I,
)
_ANY_DATE = re.compile(_DATE, _I)
_LABELLED_DATE = re.compile(rf"{_LABEL}\s*:?\s*({_DATE})", _I)
_FREE_DATE = re.compile(rf"{_LABEL}\s*:\s*([^|;\n]{{1,40}})", _I)
_AFTER_PRICE = re.compile(rf"\s*[|·,;-]?\s*({_DATE})", _I)
_FOOTER = re.compile(
    r"^\s*(?:Nettosumme|Net total|MwSt|VAT|Gesamtbetrag|Total amount|Zahlungsbedingungen|"
    r"Payment terms|Mit freundlichen|Best regards|Kind regards|Yours faithfully|Sehr geehrte|"
    r"Dear |Seite \d|Page \d|--\s*$)",
    _I,
)
_LABELS = {
    "qty": r"Menge|Quantity|Qty|Anzahl",
    "price": r"Preis|Price|zum Preis von|at a price of",
    "date": _LABEL.removeprefix("(?<![A-Za-z])"),
}
_PO_NUMBER = re.compile(
    r"\b(?:Bestellung|Bestellnummer|order|PO|Auftrag)\b[^\d\n]{0,25}(?<!\d)(\d{10})(?!\d)", _I
)
INJECTION = re.compile(  # phrases that try to instruct the system; shown to the buyer as data
    r"ignore (?:all |previous )|disregard|system:|approve (?:all|this|without|every)|mark every", _I
)
_GERMAN = {"sehr", "geehrte", "bestellung", "wir", "bestätigen", "folgende", "freundlichen", "ihre"}
_ENGLISH = {
    "dear",
    "thank",
    "your",
    "order",
    "pleased",
    "confirm",
    "following",
    "regards",
    "please",
}
_HEADER = re.compile(r"^(?:From|Von):", _I)
_QUOTE_INTRO = re.compile(r"^(?:Am .{5,80} schrieb|On .{5,80} wrote:?)", _I)
_CLOSING = re.compile(r"^(?:Mit freundlichen Grüßen|Best regards|Kind regards)", _I)
_CHECKED = ("quantity", "unit_price", "delivery_date")  # fields compared across email and PDF


class _Hit(NamedTuple):
    value: str
    quote: str
    start: int  # span to mask when looking for the description (includes any label)
    end: int


def _field(hit: _Hit | None) -> ExtractedField:
    if hit is None:
        return ExtractedField(value=None, evidence=None)
    return ExtractedField(value=hit.value, evidence=Evidence(quote=hit.quote))


def _labelled(text: str, start: int, kind: str) -> int:
    """Start of the label ('Menge:') right before a value, so the description skips it."""
    found = re.search(rf"(?:{_LABELS[kind]})\s*:?\s*$", text[:start], _I)
    return found.start() if found else start


# ---- finding the newest part of an email ------------------------------------------------


def _segments(email: str) -> list[str]:
    """Text blocks of the email, newest first, without '>' quotes and our own quoted mails."""
    ours = re.search(r"^To:.*?([\w.+-]+@[\w.-]+)", email, re.MULTILINE | _I)
    blocks: list[list[str]] = [[]]
    in_headers = True
    for line in email.splitlines():
        in_headers = in_headers and bool(line.strip())
        if line.lstrip().startswith(">"):
            continue
        if _QUOTE_INTRO.match(line.strip()):
            break
        if not in_headers and _HEADER.match(line):
            blocks.append([])
        blocks[-1].append(line)
    address = ours.group(1).lower() if ours else "\0"
    return ["\n".join(b) for i, b in enumerate(blocks) if i == 0 or address not in b[0].lower()]


# ---- one record per position ------------------------------------------------------------


def _is_start(line: str) -> bool:
    return bool(_MARKER.match(line)) and bool(re.search(_CODE, line) or _KEYWORD.match(line))


def _is_end(line: str) -> bool:
    prose = len(line.split()) >= 4 and not re.search(r"\d", line)
    return not line.strip() or bool(_FOOTER.match(line)) or line.count(" · ") >= 2 or prose


def _records(text: str) -> list[str]:
    """Split text into position records: a start line plus the lines that belong to it."""
    records: list[list[str]] = []
    inside = False
    for line in text.splitlines():
        if _is_start(line):
            records.append([line])
            inside = True
        elif inside and _is_end(line):
            inside = False
        elif inside:
            records[-1].append(line)
    return ["\n".join(r) for r in records]


def _price(text: str) -> tuple[re.Match[str] | None, _Hit | None]:
    found = _PRICE.search(text)
    if found is None:
        return None, None
    return found, _Hit(
        found.group(0), found.group(0), _labelled(text, found.start(), "price"), found.end()
    )


def _quantity(text: str, taken: list[_Hit]) -> re.Match[str] | None:
    """The quantity with unit nearest before the price (the quantity cell), else the first."""
    found = [m for m in _QTY.finditer(text) if not any(t.start <= m.start() < t.end for t in taken)]
    price = next((t for t in taken if _PRICE.fullmatch(t.quote)), None)
    before = [m for m in found if price is None or m.start() < price.start]
    chosen = before or found
    return chosen[-1] if chosen else None


def _split_parts(text: str, price: _Hit | None) -> list[tuple[re.Match[str], _Hit | None]]:
    """Split deliveries: each part quantity, with the dates assigned in order of appearance."""
    parts = list(_PART.finditer(text))
    if not parts:
        return []
    masked = list(text)
    for start, end in [(p.start(), p.end()) for p in parts] + (
        [(price.start, price.end)] if price else []
    ):
        masked[start:end] = " " * (end - start)
    dates = [
        _Hit(d.group(0), d.group(0), d.start(), d.end())
        for d in _ANY_DATE.finditer("".join(masked), parts[0].end())
    ]
    return [(p, dates[i] if i < len(dates) else None) for i, p in enumerate(parts)]


def _date(text: str, anchor: _Hit | None) -> _Hit | None:
    """A labelled date, else the date right after the price (or quantity), else a free value."""
    found = _LABELLED_DATE.search(text) or (anchor and _AFTER_PRICE.match(text, anchor.end))
    found = found or (
        m if (m := _FREE_DATE.search(text)) and re.search(r"\d", m.group(1)) else None
    )
    if not found:
        return None
    value = found.group(1).strip()
    return _Hit(value, value, _labelled(text, found.start(1), "date"), found.end(1))


def _description(text: str, claimed: list[_Hit]) -> _Hit | None:
    """The longest text in the first two lines that no other field claimed."""
    limit = (text.find("\n", text.find("\n") + 1) + 1) or len(text)
    chars = list(text[:limit])
    for hit in claimed:
        chars[hit.start : hit.end] = "\0" * len(chars[hit.start : hit.end])
    fragments = [f.strip(" -\u2013\u2014:,") for f in re.split(r"[\0|·;\n]+", "".join(chars))]
    fragments = [f for f in fragments if len(re.findall(r"\w", f)) >= 3]
    return _Hit(best, best, 0, 0) if (best := max(fragments, key=len, default=None)) else None


def _parse_record(text: str) -> ConfirmationLine:
    """Read one position record into a ConfirmationLine with exact evidence quotes."""
    marker, code = _MARKER.match(text), _CODE_SPAN.search(text)
    price_match, price = _price(text)
    parts = _split_parts(text, price)
    qty_match = None if parts else _quantity(text, [price] if price else [])
    qty = _hit(qty_match, "n", _labelled(text, qty_match.start(), "qty")) if qty_match else None
    date = None if parts else _date(text, price or qty)
    unit_from = qty_match or price_match
    groups = unit_from.groupdict() if unit_from else {}
    unit_value = groups.get("u") or groups.get("u2")
    cur = (
        price_match.groupdict().get("cur") or price_match.groupdict().get("cur2")
        if price_match
        else None
    )
    claimed = [h for h in (price, qty, date) if h]
    claimed += [_Hit("", "", _labelled(text, p.start(), "qty"), p.end()) for p, _ in parts]
    claimed += [_Hit("", "", _labelled(text, d.start, "date"), d.end) for _, d in parts if d]
    claimed += [_Hit("", "", m.start(), m.end()) for m in (marker, code) if m]
    return ConfirmationLine(
        supplier_item_code=_field(_Hit(code[1], code[1], 0, 0) if code else None),
        description=_field(_description(text, claimed)),
        quantity=_field(qty),
        unit=_field(_Hit(unit_value, unit_from[0], 0, 0) if unit_from and unit_value else None),
        unit_price=_field(price),
        currency=_field(_Hit(cur, price_match[0], 0, 0) if cur and price_match else None),
        delivery_date=_field(date),
        split_deliveries=[
            DeliveryPart(quantity=_field(_Hit(p["n"], p[0], 0, 0)), delivery_date=_field(d))
            for p, d in parts
        ],
        po_line_ref=_field(_Hit(marker[1], marker[0].strip(), 0, 0) if marker else None),
    )


def _hit(match: re.Match[str], group: str, start: int) -> _Hit:
    """A value taken from one group of a match, quoted with the whole match."""
    return _Hit(match[group], match[0], start, match.end())


# ---- email versus attachment ------------------------------------------------------------


def _key(line: ConfirmationLine, index: int) -> str:
    return (line.supplier_item_code.value or line.po_line_ref.value or str(index)).casefold()


def _canon(field: str, value: str) -> str:
    return (
        re.sub(r"\D", "", value)
        if field != "delivery_date"
        else re.sub(r"\W", "", value.casefold())
    )


def _merge(
    email: list[ConfirmationLine], attachment: list[ConfirmationLine]
) -> tuple[list[ConfirmationLine], list[str]]:
    """Email lines first; gaps are filled from the attachment, disagreements become notes."""
    if not email or not attachment:
        return email or attachment, []
    other = {_key(line, i): line for i, line in enumerate(attachment)}
    merged, notes, used = [], [], set()
    for i, line in enumerate(email):
        twin = other.get(_key(line, i))
        if twin is None:
            merged.append(line)
            continue
        used.add(_key(line, i))
        gaps = {
            n: getattr(twin, n)
            for n, f in line
            if isinstance(f, ExtractedField) and f.value is None
        }
        merged.append(line.model_copy(update=gaps))
        for name in _CHECKED:
            a, b = getattr(line, name).value, getattr(twin, name).value
            if a and b and _canon(name, a) != _canon(name, b):
                notes.append(contradiction_note(i + 1, name, a, b))
    leftovers = [line for i, line in enumerate(attachment) if _key(line, i) not in used]
    return merged + leftovers, notes


# ---- document-level fields --------------------------------------------------------------


def _po_number(text: str) -> tuple[ExtractedField, list[str]]:
    """The first PO number in the new (not quoted) text; a second, different one is a note."""
    found = list(_PO_NUMBER.finditer(text))
    others = sorted({m[1] for m in found} - {found[0][1]}) if found else []
    notes = [f"{PO_CONFLICT_NOTE} values={found[0][1]},{','.join(others)}"] if others else []
    return _field(_Hit(found[0][1], found[0][0], 0, 0) if found else None), notes


def _language(text: str) -> Literal["de", "en", "mixed"]:
    words = set(re.findall(r"[a-zäöü]+", text.casefold()))
    german, english = len(words & _GERMAN), len(words & _ENGLISH)
    return "mixed" if german >= 3 and english >= 3 else ("de" if german >= english else "en")


def _supplier_name(email: str, attachment: str) -> ExtractedField:
    """The company from the PDF letterhead, else the third line of the email signature."""
    first = attachment.strip().splitlines()[0] if attachment.strip() else ""
    if re.fullmatch(r"[^:\d]{5,60}", first) and not first.isupper():
        return _field(_Hit(first, first, 0, 0))
    lines = email.splitlines()
    closing = next((i for i, line in enumerate(lines) if _CLOSING.match(line)), None)
    signature = [s for s in lines[closing + 1 :] if s.strip()][:3] if closing is not None else []
    return _field(
        _Hit(signature[2].strip(), signature[2].strip(), 0, 0) if len(signature) == 3 else None
    )


def _confirmation_date(attachment: str) -> ExtractedField:
    found = re.search(r"(?:Datum|Date):\s*(\S+)", attachment)
    return _field(_Hit(found[1], found[0], 0, 0) if found else None)


class RuleExtractor:
    """The offline baseline: one pass, no network, quotes copied from the document."""

    name = "rule-baseline"

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        """Parse the newest email block and the attachment into one extract."""
        attachment = "" if doc.attachment_unreadable else doc.attachment_text
        segments = _segments(doc.email_text)
        body = next((s for s in segments if _records(s)), segments[0] if segments else "")
        lines, notes = _merge(
            [_parse_record(r) for r in _records(body)],
            [_parse_record(r) for r in _records(attachment)],
        )
        text = f"{doc.email_text}\n{attachment}"
        new_text = "\n".join([*segments, attachment])  # without quoted history
        po_number, po_notes = _po_number(new_text)
        notes += po_notes + [
            f"possible instruction in document: {m[0].strip()}"
            for m in re.finditer(r"^.*(?:" + INJECTION.pattern + r").*$", text, _I | re.MULTILINE)
        ]
        return [
            ConfirmationExtract(
                doc_id=doc.doc_id,
                po_number=po_number,
                supplier_name=_supplier_name(body, attachment),
                confirmation_date=_confirmation_date(attachment),
                language=_language(body),
                lines=lines,
                notes=notes,
            )
        ]


def make_extractor(cfg: Config, client: LLMClient | None) -> Extractor:
    """The rule baseline offline, the two-pass model extractor when a client exists."""
    if cfg.extractor.mode == "rule" or client is None:
        return RuleExtractor()
    return LLMExtractor(cfg, client)
