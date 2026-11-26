from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from poagent.config import load_config
from poagent.match import match_lines
from poagent.models import NormalisedLine, POLine, PurchaseOrder
from poagent.synth.master import load_master

BASE = Path(__file__).parents[2]
CFG = load_config(BASE / "config.yaml")
MASTER = load_master(BASE / "data")


def po_line(no: int, material: str, quantity: int = 1000) -> POLine:
    material_row = next(m for m in MASTER.materials if m.material_id == material)
    return POLine(
        line_no=no,
        material_id=material,
        description=material_row.description_de,
        quantity=Decimal(quantity),
        unit=material_row.unit,
        unit_price=Decimal(1),
        currency="EUR",
        requested_date=date(2027, 4, 1),
        criticality=material_row.criticality,
    )


# S06 sells M002 (DW-1001), M006 (DW-1002), M007 (DW-1003)
PO = PurchaseOrder(
    po_number="4500000099",
    supplier_id="S06",
    po_date=date(2027, 3, 1),
    lines=[po_line(1, "M002", 4300), po_line(2, "M007", 1550), po_line(3, "M006", 3000)],
)


def conf(index: int = 0, **values: object) -> NormalisedLine:
    base: dict[str, object] = {
        "supplier_item_code": None,
        "description": None,
        "quantity": None,
        "unit": None,
        "unit_price": None,
        "currency": None,
        "delivery_date": None,
    }
    return NormalisedLine(index=index, **(base | values))


@pytest.mark.parametrize(
    ("line", "method", "po_line_no", "named"),
    [
        (conf(po_line_ref=2), "ref", 2, None),
        (conf(po_line_ref=2, supplier_item_code="DW-1001"), "ref", 2, "M002"),
        (conf(supplier_item_code="DW-1002"), "code", 3, "M006"),
        (conf(supplier_item_code="dw-1002"), "code", 3, "M006"),
        (conf(supplier_item_code="DW-1003", description="whatever"), "code", 2, "M007"),
        (conf(description="VERZINKTES BLECH DX51 0,8 MM"), "alias", 3, "M006"),
        (conf(description="verzinktes blech dx51 0,8 mm"), "alias", 3, "M006"),
        (conf(description="Verzinktes Blech DX51 0.8 mm"), "fuzzy", 3, "M006"),
        (conf(description="Stahlblech DC01 1,5 mm (neu)"), "fuzzy", 1, "M002"),
        (
            conf(supplier_item_code="XX-9", description="Stahlblech DC01 1,5 mm neu"),
            "fuzzy",
            1,
            "M002",
        ),
        (conf(supplier_item_code="XX-9", description="Schrauben M8"), "none", None, None),
        (conf(description="Kaffeemaschine"), "none", None, None),
        (conf(), "none", None, None),
        (conf(po_line_ref=10, supplier_item_code="DW-1001"), "code", 1, "M002"),
        (conf(po_line_ref=7, description="Kaffeemaschine"), "none", None, None),
    ],
)
def test_one_line_methods(
    line: NormalisedLine, method: str, po_line_no: int | None, named: str | None
) -> None:
    first = match_lines([line], PO, MASTER, CFG)[0]
    assert (first.method, first.po_line_no, first.named_material_id) == (method, po_line_no, named)
    assert first.confirmation_index == 0


def test_ref_beats_code_beats_alias() -> None:
    lines = [
        conf(0, po_line_ref=1, supplier_item_code="DW-1002"),
        conf(1, supplier_item_code="DW-1002"),
        conf(2, description="VERZINKTES BLECH DX51 1,5 MM"),
    ]
    found = {
        m.confirmation_index: (m.method, m.po_line_no) for m in match_lines(lines, PO, MASTER, CFG)
    }
    assert found == {0: ("ref", 1), 1: ("code", 3), 2: ("alias", 2)}


def test_lines_in_another_order_and_numbering_still_match() -> None:
    lines = [
        conf(0, supplier_item_code="DW-1002"),
        conf(1, supplier_item_code="DW-1001"),
        conf(2, supplier_item_code="DW-1003"),
    ]
    assert [m.po_line_no for m in match_lines(lines, PO, MASTER, CFG)] == [3, 1, 2]


def test_one_to_one_second_claim_on_the_same_po_line_is_unmatched() -> None:
    lines = [
        conf(0, supplier_item_code="DW-1001", quantity=Decimal(4300)),
        conf(1, supplier_item_code="DW-1001"),
    ]
    found = match_lines(lines, PO, MASTER, CFG)
    assert [(m.confirmation_index, m.po_line_no) for m in found[:2]] == [(0, 1), (1, None)]
    assert found[1].method == "none"


def test_equal_quantity_breaks_the_tie_between_lines_of_one_material() -> None:
    twin = PurchaseOrder(
        po_number="4500000098",
        supplier_id="S06",
        po_date=date(2027, 3, 1),
        lines=[po_line(1, "M002", 1000), po_line(2, "M002", 2500)],
    )
    line = conf(supplier_item_code="DW-1001", quantity=Decimal(2500))
    assert match_lines([line], twin, MASTER, CFG)[0].po_line_no == 2


def test_unmatched_po_lines_are_reported_after_the_confirmation_lines() -> None:
    found = match_lines([conf(0, supplier_item_code="DW-1001")], PO, MASTER, CFG)
    assert [(m.confirmation_index, m.po_line_no, m.method) for m in found] == [
        (0, 1, "code"),
        (None, 2, "none"),
        (None, 3, "none"),
    ]


def test_no_confirmation_lines_leaves_every_po_line_unmatched() -> None:
    found = match_lines([], PO, MASTER, CFG)
    assert [(m.confirmation_index, m.po_line_no) for m in found] == [
        (None, 1),
        (None, 2),
        (None, 3),
    ]


def test_confirmation_index_is_kept_not_the_list_position() -> None:
    found = match_lines([conf(5, supplier_item_code="DW-1003")], PO, MASTER, CFG)
    assert (found[0].confirmation_index, found[0].po_line_no) == (5, 2)


def test_fuzzy_match_is_refused_when_quantity_is_off_by_more_than_ten_times() -> None:
    line = conf(description="Stahlblech DC01 1,5 mm neu", quantity=Decimal(43), unit="KG")
    assert match_lines([line], PO, MASTER, CFG)[0].method == "none"


def test_substitute_item_is_matched_by_wording_but_named_as_another_material() -> None:
    po = PurchaseOrder(
        po_number="4500000097",
        supplier_id="S02",
        po_date=date(2027, 3, 1),
        lines=[po_line(1, "M011")],
    )
    line = conf(
        supplier_item_code="HA-ALT1",
        description="Sechskantschraube M8x40 verzinkt (Alternative statt A2)",
    )
    found = match_lines([line], po, MASTER, CFG)[0]
    assert (found.method, found.po_line_no, found.named_material_id) == ("fuzzy", 1, "M012")


def test_code_of_another_material_names_that_material() -> None:
    line = conf(supplier_item_code="DW-1003", description="Stahlblech DC01 1,5 mm")
    found = match_lines([line], PO, MASTER, CFG)[0]
    assert found.named_material_id == "M007"
