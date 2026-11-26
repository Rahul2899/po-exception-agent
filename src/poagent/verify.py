"""Stage 3: check that every evidence quote really is in the document. Pure."""

import re
from collections.abc import Iterator

from poagent.models import ConfirmationExtract, ExtractedField

_SPACE = re.compile(r"\s+")
_NUMERIC = re.compile(r"[\d\s.,/-]+")  # a value without letters


def _squash(text: str) -> str:
    """Whitespace-insensitive, case-insensitive form (OCR drops spaces, PDFs wrap lines)."""
    return _SPACE.sub("", text).casefold()


def _fields(extract: ConfirmationExtract) -> Iterator[tuple[str, ExtractedField]]:
    yield "po_number", extract.po_number
    yield "supplier_name", extract.supplier_name
    yield "confirmation_date", extract.confirmation_date
    for i, line in enumerate(extract.lines, 1):
        for name, field in line:
            if isinstance(field, ExtractedField):
                yield f"line{i}.{name}", field
        for j, part in enumerate(line.split_deliveries, 1):
            yield f"line{i}.part{j}.quantity", part.quantity
            yield f"line{i}.part{j}.delivery_date", part.delivery_date


def _has_token(quote: str, value: str) -> bool:
    """The value stands in the quote on its own digit-run boundaries ('00' is not in '1003').

    Spacing and case are free (PDFs wrap, suppliers glue units: '4.400kg', '12.APRIL 2027').
    """
    words = r"\s*".join(re.escape(w) for w in value.split())
    return re.search(rf"(?<![\d.,]){words}(?!\d|[.,]\d)", quote, re.I) is not None


def verify_extract(
    extract: ConfirmationExtract, text: str, *, strict: bool = True, min_quote: int = 4
) -> ConfirmationExtract:
    """Mark each quote verified if it occurs in the text and contains the extracted value.

    `strict` requires the value as a whole token inside the quote; OCR text loses spaces, so
    scans use the whitespace-insensitive substring test instead. A strict quote that is only a
    number shorter than `min_quote` characters ('5' in 'tel 5 5') proves nothing unless the
    document contains it exactly once (line references are exempt: their quote is a marker).
    """
    checked = extract.model_copy(deep=True)
    haystack = _squash(text)
    for name, field in _fields(checked):
        if field.value is None or field.evidence is None:
            continue
        quote = _squash(field.evidence.quote)
        inside = (
            _has_token(field.evidence.quote, field.value)
            if strict
            else _squash(field.value) in quote
        )
        bare = quote == _squash(field.value) and len(quote) < min_quote
        marker = name.endswith(".po_line_ref")  # a bare list marker is its own quote
        weak = strict and bare and not marker and _NUMERIC.fullmatch(field.value)
        found = haystack.count(quote) == 1 if weak else quote in haystack
        field.evidence.verified = bool(quote) and found and inside
    return checked


def unverified_fields(extract: ConfirmationExtract) -> list[str]:
    """Names of fields that carry a value without a verified quote."""
    return [
        name
        for name, field in _fields(extract)
        if field.value is not None and not (field.evidence and field.evidence.verified)
    ]
