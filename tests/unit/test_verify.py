"""verify.py: every evidence quote must be found in the document text."""

import pytest

from poagent.models import (
    ConfirmationExtract,
    ConfirmationLine,
    DeliveryPart,
    Evidence,
    ExtractedField,
)
from poagent.verify import unverified_fields, verify_extract

TEXT = "Pos. 1 | VK-1002 | Stahlblech | 4.400 kg | 1,188 EUR je kg | Liefertermin 12. April 2027"


def field(value: str | None, quote: str | None = None) -> ExtractedField:
    evidence = Evidence(quote=quote if quote is not None else value or "") if value else None
    return ExtractedField(value=value, evidence=evidence)


def extract(**line_fields: ExtractedField) -> ConfirmationExtract:
    empty = field(None)
    values = dict.fromkeys(ConfirmationLine.model_fields, empty) | line_fields
    line = ConfirmationLine(
        **values | {"split_deliveries": line_fields.get("split_deliveries", [])}
    )  # type: ignore[arg-type]
    return ConfirmationExtract(
        doc_id="x", po_number=empty, supplier_name=empty, confirmation_date=empty,
        language="de", lines=[line], notes=[],
    )  # fmt: skip


@pytest.mark.parametrize(
    ("value", "quote", "verified"),
    [
        ("4.400", "4.400 kg", True),
        ("4.400", "4.400kg", True),  # OCR drops spaces
        ("12. April 2027", "LIEFERTERMIN 12.APRIL 2027", True),  # case-insensitive
        ("12. April 2027", "12.  April\n2027", True),  # wrapped line
        ("4.500", "4.500 kg", False),  # quote not in the document
        ("4.500", "4.400 kg", False),  # real quote, but it does not contain the value
        ("1,188", "", False),  # empty quote
    ],
)
def test_quote_must_exist_and_contain_the_value(value: str, quote: str, verified: bool) -> None:
    line = ExtractedField(value=value, evidence=Evidence(quote=quote))
    checked = verify_extract(extract(quantity=line), TEXT)
    assert checked.lines[0].quantity.evidence is not None
    assert checked.lines[0].quantity.evidence.verified is verified
    assert unverified_fields(checked) == ([] if verified else ["line1.quantity"])


def test_missing_values_need_no_evidence_and_the_input_is_not_changed() -> None:
    original = extract(quantity=field("4.400", "4.400 kg"))
    checked = verify_extract(original, TEXT)
    assert original.lines[0].quantity.evidence is not None
    assert original.lines[0].quantity.evidence.verified is False
    assert unverified_fields(checked) == []  # the empty fields carry no value


def test_value_without_evidence_is_unverified() -> None:
    checked = verify_extract(extract(unit=ExtractedField(value="kg", evidence=None)), TEXT)
    assert unverified_fields(checked) == ["line1.unit"]


def test_split_parts_are_checked_too() -> None:
    good = DeliveryPart(quantity=field("4.400", "4.400 kg"), delivery_date=field("12. April 2027"))
    bad = DeliveryPart(quantity=field("9", "9 kg"), delivery_date=field(None))
    checked = verify_extract(extract(split_deliveries=[good, bad]), TEXT)  # type: ignore[arg-type]
    assert unverified_fields(checked) == ["line1.part2.quantity"]
