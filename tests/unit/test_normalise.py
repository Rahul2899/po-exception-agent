from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

import pytest

from poagent.config import load_config
from poagent.models import (
    ConfirmationLine,
    DeliveryPart,
    Evidence,
    ExtractedField,
    NormalisedDate,
    NormalisedLine,
    SupplierProfile,
)
from poagent.normalise import (
    detect_number_style,
    normalise_line,
    parse_date,
    parse_number,
    parse_unit,
    price_basis,
)

CFG = load_config(Path(__file__).parents[2] / "config.yaml")
PO_DATE = date(2027, 3, 10)
D = Decimal


@pytest.mark.parametrize(
    ("texts", "style"),
    [
        (["0,2058"], "de"),
        (["2.750,00"], "de"),
        (["1.250", "0,5665"], "de"),
        (["1.250.000"], "de"),
        (["1 234,50"], "de"),
        (["0,250"], "de"),
        (["1,5"], "de"),
        (["2,750", "859.95"], "en"),
        (["3.536", "2,750", "10.29"], "en"),
        (["1,234.50"], "en"),
        (["1,250,000"], "en"),
        (["0.5665"], "en"),
        (["EUR 10.29", "2,250"], "en"),
        (["EUR 11.385", "2,250"], None),
        (["1.250"], None),
        (["2,750"], None),
        (["3.536", "2,750"], None),
        (["1.250", "0.5"], "en"),
        (["800", "25"], None),
        (["0,5", "0.5"], None),
        (["05.06.2027"], None),
        ([], None),
    ],
)
def test_detect_number_style(texts: list[str], style: str | None) -> None:
    assert detect_number_style(texts) == style


@pytest.mark.parametrize(
    ("raw", "style", "value", "flags"),
    [
        ("1.250", "de", "1250", []),
        ("1.250", "en", "1.250", []),
        ("1,250", "en", "1250", []),
        ("1,250", "de", "1.250", []),
        ("1.250", None, "1250", ["ambiguous_number"]),
        ("2,750", None, "2750", ["ambiguous_number"]),
        ("2.750,00", None, "2750.00", []),
        ("1,234.50", None, "1234.50", []),
        ("1 234,50", "de", "1234.50", []),
        ("1\u00a0234,50", None, "1234.50", []),
        ("0,2058", "de", "0.2058", []),
        ("0.5665", "en", "0.5665", []),
        ("0,250", None, "0.250", []),
        ("3.536", "en", "3.536", []),
        ("1.250.000", None, "1250000", []),
        ("1,250,000", None, "1250000", []),
        ("800", None, "800", []),
        ("12,5", None, "12.5", []),
        ("859.95", "de", "859.95", []),
        ("EUR 11.385", "en", "11.385", []),
        ("4.550kg", "de", "4550", []),
        ("4.550 kg", "de", "4550", []),
        ("2,250pcs", "en", "2250", []),
        ("05.06.2027", None, None, ["unparseable_number"]),
        ("1.23.456", None, None, ["unparseable_number"]),
        ("n/a", "de", None, ["unparseable_number"]),
        ("", "de", None, ["unparseable_number"]),
    ],
)
def test_parse_number(
    raw: str, style: Literal["de", "en"] | None, value: str | None, flags: list[str]
) -> None:
    assert parse_number(raw, style) == (D(value) if value else None, flags)


@pytest.mark.parametrize(
    ("raw", "unit"),
    [
        ("Stk", "PCE"),
        ("stk", "PCE"),
        ("Stk.", "PCE"),
        ("St.", "PCE"),
        ("Stück", "PCE"),
        ("pcs", "PCE"),
        ("PCS", "PCE"),
        ("pc", "PCE"),
        ("kg", "KG"),
        ("KG", "KG"),
        ("Kg.", "KG"),
        ("t", "TNE"),
        ("T", "TNE"),
        ("TNE", "TNE"),
        ("PCE", "PCE"),
        (" kg ", "KG"),
        ("lbs", None),
        ("Palette", None),
        ("", None),
    ],
)
def test_parse_unit(raw: str, unit: str | None) -> None:
    assert parse_unit(raw, CFG) == unit


@pytest.mark.parametrize(
    ("text", "basis"),
    [
        ("53,35 EUR je 100 Stk", 100),
        ("EUR 53.35 per 100 pcs", 100),
        ("53,35 EUR pro 100 Stück", 100),
        ("53,35 EUR/100 Stk", 100),
        ("53,35 EUR / 100 Stk", 100),
        ("53,35 EUR JE 100 STK", 100),
        ("53,35EURje100Stk", 100),
        ("EUR 5.335 per 100 pcs.", 100),
        ("0,5335 EUR je Stk", 1),
        ("EUR 10.29 per pcs", 1),
        ("1,176 EUR je kg", 1),
        ("584,10 EUR je t", 1),
        ("EUR 11.385 per pcs", 1),
        ("100 Stk", 1),
        ("je 1000 Stk", 1),
        ("je 1100 Stk", 1),
        ("", 1),
    ],
)
def test_price_basis(text: str, basis: int) -> None:
    assert price_basis(text) == basis


def _date(
    value: str | None, flags: list[str], precision: Literal["day", "week"] = "day"
) -> NormalisedDate:
    return NormalisedDate(
        value=date.fromisoformat(value) if value else None, precision=precision, flags=flags
    )


@pytest.mark.parametrize(
    ("raw", "locale", "weekday", "expected"),
    [
        ("12.03.2027", "dmy", "friday", _date("2027-03-12", [])),
        ("12.03.2027", "mdy", "friday", _date("2027-12-03", [])),
        ("12.03.2027", None, "friday", _date("2027-03-12", ["format_ambiguous"])),
        ("25.03.2027", None, "friday", _date("2027-03-25", [])),
        ("03/25/2027", None, "friday", _date("2027-03-25", [])),
        ("05/14/2027", None, "friday", _date("2027-05-14", [])),
        ("14.05.2027", "mdy", "friday", _date("2027-05-14", [])),
        ("04.04.2027", None, "friday", _date("2027-04-04", [])),
        ("2027-04-05", None, "friday", _date("2027-04-05", [])),
        ("5. Mai 2027", None, "friday", _date("2027-05-05", [])),
        ("May 5, 2027", None, "friday", _date("2027-05-05", [])),
        ("5 May 2027", None, "friday", _date("2027-05-05", [])),
        ("5th May 2027", None, "friday", _date("2027-05-05", [])),
        ("8. März 2027", None, "friday", _date("2027-03-08", ["before_po_date"])),
        ("17. Maerz 2027", None, "friday", _date("2027-03-17", [])),
        ("3 Dezember 2027", None, "friday", _date("2027-12-03", [])),
        ("Oct 4, 2027", None, "friday", _date("2027-10-04", [])),
        ("14.01.", None, "friday", _date("2028-01-14", ["year_inferred"])),
        ("14.03.", None, "friday", _date("2027-03-14", ["year_inferred"])),
        ("10.03.", None, "friday", _date("2027-03-10", ["year_inferred", "format_ambiguous"])),
        ("9.3.", "dmy", "friday", _date("2028-03-09", ["year_inferred"])),
        ("29.02.", None, "friday", _date("2028-02-29", ["year_inferred"])),
        ("5. Mai", None, "friday", _date("2027-05-05", ["year_inferred"])),
        ("14.01.27", None, "friday", _date("2027-01-14", ["before_po_date"])),
        ("01.03.2027", "dmy", "friday", _date("2027-03-01", ["before_po_date"])),
        ("KW 14", None, "friday", _date("2027-04-09", ["from_calendar_week"], "week")),
        ("KW 14", None, "monday", _date("2027-04-05", ["from_calendar_week"], "week")),
        ("CW 14", None, "friday", _date("2027-04-09", ["from_calendar_week"], "week")),
        ("W14", None, "friday", _date("2027-04-09", ["from_calendar_week"], "week")),
        ("kw14", None, "friday", _date("2027-04-09", ["from_calendar_week"], "week")),
        ("Kalenderwoche 14", None, "friday", _date("2027-04-09", ["from_calendar_week"], "week")),
        ("week 14", None, "monday", _date("2027-04-05", ["from_calendar_week"], "week")),
        ("KW 1", None, "friday", _date("2028-01-07", ["from_calendar_week"], "week")),
        ("KW 10", None, "friday", _date("2027-03-12", ["from_calendar_week"], "week")),
        ("KW 9", None, "friday", _date("2028-03-03", ["from_calendar_week"], "week")),
        ("KW 14/2027", None, "friday", _date("2027-04-09", ["from_calendar_week"], "week")),
        (
            "KW 14/2026",
            None,
            "friday",
            _date("2026-04-03", ["from_calendar_week", "before_po_date"], "week"),
        ),
        ("31.02.2027", None, "friday", _date(None, ["invalid_date"])),
        ("30.13.2027", None, "friday", _date(None, ["invalid_date"])),
        ("KW 60", None, "friday", _date(None, ["invalid_date"], "week")),
        ("31.02.", None, "friday", _date(None, ["invalid_date"])),
        ("im Mai", None, "friday", _date(None, ["unparseable_date"])),
        ("14.01.202", None, "friday", _date(None, ["unparseable_date"])),
        ("bald", None, "friday", _date(None, ["unparseable_date"])),
        ("", None, "friday", _date(None, ["unparseable_date"])),
    ],
)
def test_parse_date(
    raw: str,
    locale: Literal["dmy", "mdy"] | None,
    weekday: Literal["monday", "friday"],
    expected: NormalisedDate,
) -> None:
    assert parse_date(raw, po_date=PO_DATE, locale=locale, kw_weekday=weekday) == expected


@pytest.mark.parametrize(
    ("raw", "expected_value"),
    [
        ("10.Mai2027", "2027-05-10"),
        ("5.Mai2027", "2027-05-05"),
        ("May5,2027", "2027-05-05"),
        ("5May2027", "2027-05-05"),
        ("Liefertermin12.04.2027", "2027-04-12"),
        ("12 .04. 2027", "2027-04-12"),
        ("KW14", "2027-04-09"),
        ("Liefertermin:KW14", "2027-04-09"),
        ("15 April2027", "2027-04-15"),
    ],
)
def test_parse_date_ocr_style_missing_spaces(raw: str, expected_value: str) -> None:
    found = parse_date(raw, po_date=PO_DATE, locale="dmy", kw_weekday="friday")
    assert found.value == date.fromisoformat(expected_value)


@pytest.mark.parametrize(
    ("raw", "value", "style"),
    [
        ("4.550kg", "4550", "de"),
        ("2,250pcs", "2250", "en"),
        ("1.176EURjekg", "1.176", "en"),
        ("53,35EURje100Stk", "53.35", "de"),
    ],
)
def test_parse_number_ocr_style_missing_spaces(
    raw: str, value: str, style: Literal["de", "en"]
) -> None:
    assert parse_number(raw, style)[0] == D(value)


def field(value: str | None, verified: bool = True) -> ExtractedField:
    return ExtractedField(
        value=value, evidence=Evidence(quote=value, verified=verified) if value else None
    )


def make_line(**values: str | None) -> ConfirmationLine:
    names = [
        "supplier_item_code",
        "description",
        "quantity",
        "unit",
        "unit_price",
        "currency",
        "delivery_date",
        "po_line_ref",
    ]
    return ConfirmationLine(**{n: field(values.get(n)) for n in names}, split_deliveries=[])


def norm(
    line: ConfirmationLine,
    *,
    profile: SupplierProfile | None = None,
    style: Literal["de", "en"] | None = "de",
    ocr: bool = False,
    contradictions: tuple[str, ...] = (),
) -> NormalisedLine:
    return normalise_line(
        line,
        0,
        po_date=PO_DATE,
        profile=profile,
        style=style,
        cfg=CFG,
        ocr=ocr,
        contradictions=contradictions,
    )


def day(result: NormalisedLine) -> date | None:
    return result.delivery_date.value if result.delivery_date else None


def test_normalise_line_german_line() -> None:
    line = make_line(
        supplier_item_code="VS-1001",
        quantity="1.250",
        unit="Stk",
        unit_price="0,2058",
        currency="EUR",
        delivery_date="18. Mai 2027",
        po_line_ref="Pos. 2",
    )
    result = norm(line)
    assert (result.quantity, result.unit, result.unit_price, result.currency) == (
        D(1250),
        "PCE",
        D("0.2058"),
        "EUR",
    )
    assert result.delivery_date == _date("2027-05-18", [])
    assert (result.po_line_ref, result.flags, result.evidence_verified) == (2, [], True)


def test_normalise_line_price_per_100_is_divided_and_flagged() -> None:
    result = norm(make_line(quantity="2.800", unit="Stk", unit_price="53,35 EUR je 100 Stk"))
    assert result.unit_price == D("0.5335")
    assert result.flags == ["price_per_100"]
    assert result.currency == "EUR"


def test_normalise_line_calendar_week_uses_profile_weekday() -> None:
    profile = SupplierProfile(supplier_id="S08", kw_weekday="monday", date_locale="dmy")
    result = norm(make_line(delivery_date="KW 14"), profile=profile)
    assert day(result) == date(2027, 4, 5)
    assert result.flags == ["from_calendar_week"]


def test_normalise_line_unknown_locale_flags_but_follows_config_default() -> None:
    result = norm(make_line(delivery_date="04/05/2027"))
    assert day(result) == date(2027, 5, 4)
    assert "format_ambiguous" in result.flags


def test_normalise_line_known_locale_has_no_flag() -> None:
    profile = SupplierProfile(supplier_id="S12", date_locale="mdy")
    result = norm(make_line(delivery_date="04/05/2027"), profile=profile)
    assert day(result) == date(2027, 4, 5)
    assert result.flags == []


def test_normalise_line_ambiguous_number_without_style() -> None:
    result = norm(make_line(quantity="1.250", unit="Stk"), style=None)
    assert (result.quantity, result.flags) == (D(1250), ["ambiguous_number"])


def test_normalise_line_ocr_flag_unknown_unit_and_currency() -> None:
    result = norm(
        make_line(quantity="5", unit="Palette", unit_price="3,5", currency="Kronen"), ocr=True
    )
    assert result.unit is None
    assert result.flags == ["ocr_text", "unknown_currency", "unknown_unit"]


def test_normalise_line_currency_read_from_price_text() -> None:
    assert norm(make_line(unit_price="EUR 10.29 per pcs"), style="en").currency == "EUR"
    assert norm(make_line(unit_price="3,50 £")).currency == "GBP"


def test_normalise_line_unreadable_values_become_none_with_flags() -> None:
    result = norm(make_line(quantity="viele", unit_price="auf Anfrage", delivery_date="bald"))
    assert (result.quantity, result.unit_price) == (None, None)
    assert day(result) is None
    assert {"unparseable_number", "unparseable_date"} <= set(result.flags)


def test_normalise_line_unverified_quote_clears_evidence_flag() -> None:
    line = make_line(quantity="800")
    line.quantity = field("800", verified=False)
    assert norm(line).evidence_verified is False


def test_normalise_line_missing_values_stay_none() -> None:
    result = norm(make_line())
    assert (result.quantity, result.unit_price, result.delivery_date, result.po_line_ref) == (
        None,
        None,
        None,
        None,
    )
    assert result.evidence_verified is True


def test_normalise_line_split_parts_and_contradictions_are_carried() -> None:
    line = make_line(unit="kg", unit_price="1,365")
    line.split_deliveries = [
        DeliveryPart(quantity=field("2.000"), delivery_date=field("6. April 2027")),
        DeliveryPart(quantity=field("1.000"), delivery_date=field(None)),
    ]
    result = norm(line, contradictions=("unit_price",))
    assert result.parts == [(D(2000), _date("2027-04-06", [])), (D(1000), None)]
    assert result.contradictions == ["unit_price"]


@pytest.mark.parametrize(
    ("quantity", "price", "expected_quantity", "expected_price", "flags"),
    [
        ("4.550", "1,176", "4550", "1.176", []),  # quantity groups thousands with '.', so German
        ("2,750", "3.536", "2750", "3.536", []),  # quantity groups thousands with ',', so English
        ("4.550", "1,176 EUR je kg", "4550", "1.176", []),
        ("4.550", "1,176 EUR je 100 Stk", "4550", "0.01176", ["price_per_100"]),
        ("1.250", "1.176", "1250", "1176", ["ambiguous_number"]),  # same separator: no decision
        ("2,750", "3,536", "2750", "3536", ["ambiguous_number"]),
        ("1.250", "0,5", "1250", "0.5", ["ambiguous_number"]),  # no grouped price to compare with
        (
            "800",
            "1,176",
            "800",
            "1176",
            ["ambiguous_number"],
        ),  # no grouped quantity to compare with
    ],
)
def test_normalise_line_decides_grouped_numbers_by_role_when_the_document_has_no_clue(
    quantity: str, price: str, expected_quantity: str, expected_price: str, flags: list[str]
) -> None:
    result = norm(make_line(quantity=quantity, unit_price=price), style=None)
    assert (result.quantity, result.unit_price) == (D(expected_quantity), D(expected_price))
    assert result.flags == flags


def test_normalise_line_role_rule_reads_split_parts_as_quantities() -> None:
    line = make_line(unit_price="1,176")
    line.split_deliveries = [DeliveryPart(quantity=field("1.150"), delivery_date=field(None))]
    result = norm(line, style=None)
    assert (result.parts[0][0], result.unit_price, result.flags) == (D(1150), D("1.176"), [])


@pytest.mark.parametrize(
    ("quantity", "style", "unclear"),
    [
        ("4.850", "en", True),  # the scan of d18 shows 4,850; recognition read the comma as a point
        ("4,850", "de", True),
        ("1;000", "en", True),  # a separator turned into another mark
        ("000", "en", True),  # the digits before the separator were lost
        ("4,850", "en", False),  # the document's own thousands separator
        ("4.850", "de", False),
        ("34", "en", False),
        ("12.5", "en", False),
    ],
)
def test_a_scanned_quantity_that_recognition_may_have_changed_is_unclear(
    quantity: str, style: Literal["de", "en"], unclear: bool
) -> None:
    result = norm(make_line(quantity=quantity, unit="kg"), style=style, ocr=True)
    assert ("ambiguous_number" in result.flags) is unclear


def test_the_same_quantity_from_a_text_pdf_is_trusted() -> None:
    result = norm(make_line(quantity="4.850", unit="kg"), style="en")
    assert (result.quantity, result.flags) == (D("4.850"), [])
