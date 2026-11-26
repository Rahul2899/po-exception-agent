from decimal import Decimal

import pytest
from pydantic import ValidationError

from poagent.models import (
    FAMILY_OF,
    ConfirmationExtract,
    ConfirmationLine,
    ExceptionType,
    ExtractedField,
    Family,
    LineDecision,
    POLine,
    Route,
)


def field(value: str | None = None) -> ExtractedField:
    return ExtractedField(value=value, evidence=None)


def po_line(**overrides: object) -> POLine:
    base = dict(line_no=1, material_id="M1", description="Bolt", quantity=Decimal("1250"),
                unit="PCE", unit_price=Decimal("0.10"), currency="EUR",
                requested_date="2027-03-05", criticality="A")  # fmt: skip
    return POLine(**{**base, **overrides})


def test_every_exception_type_has_a_family() -> None:
    assert set(FAMILY_OF) == set(ExceptionType)


@pytest.mark.parametrize("t", [ExceptionType.AMBIGUOUS_DATE, ExceptionType.AMBIGUOUS_NUMBER])
def test_ambiguity_is_interpretation(t: ExceptionType) -> None:
    assert FAMILY_OF[t] is Family.INTERPRETATION


def test_price_change_is_deviation() -> None:
    assert FAMILY_OF[ExceptionType.PRICE_CHANGE] is Family.DEVIATION


def test_invalid_criticality_is_rejected() -> None:
    with pytest.raises(ValidationError):
        po_line(criticality="Z")


def test_decimal_survives_json_round_trip() -> None:
    line = po_line()
    assert POLine.model_validate_json(line.model_dump_json()).quantity == Decimal("1250")


def test_confirmation_extract_round_trips() -> None:
    cl = ConfirmationLine(
        supplier_item_code=field("A1"), description=field(), quantity=field("1.250"),
        unit=field(), unit_price=field(), currency=field(), delivery_date=field("KW 14"),
        split_deliveries=[], po_line_ref=field(),
    )  # fmt: skip
    doc = ConfirmationExtract(
        doc_id="d1", po_number=field("4500001"), supplier_name=field(),
        confirmation_date=field(), language="de", lines=[cl], notes=[],
    )  # fmt: skip
    assert ConfirmationExtract.model_validate_json(doc.model_dump_json()) == doc


def test_missing_required_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ConfirmationExtract.model_validate({"doc_id": "d1"})


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_confidence_must_be_between_0_and_1(confidence: float) -> None:
    with pytest.raises(ValidationError):
        LineDecision(po_line_no=1, exceptions=[], route=Route.AUTO_ACCEPT, confidence=confidence,
                     reasons=[], diffs={}, record_confirmed=False, date_status="none",
                     alert=None)  # fmt: skip
