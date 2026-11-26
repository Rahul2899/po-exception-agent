import random
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from synth_helpers import MASTER, POS, ROOT, config_for

from poagent.models import ExceptionType, POLine, Route
from poagent.synth.generate import _base_spec
from poagent.synth.profiles import QUIRKS
from poagent.synth.scenarios import SCENARIOS, LineCtx, LineSpec, add_workdays, kw_date, line_truth

CFG = config_for(ROOT / "data")
PO = POLine(
    line_no=1,
    material_id="M001",
    description="x",
    quantity=Decimal(1000),
    unit="KG",
    unit_price=Decimal("1.0000"),
    currency="EUR",
    requested_date=date(2027, 4, 7),
    criticality="B",
)
E = ExceptionType


def spec(**changes: Any) -> LineSpec:
    base: dict[str, Any] = {
        "po_line_no": 1,
        "code": "C",
        "description": "d",
        "unit": "KG",
        "qty": Decimal(1000),
        "price": Decimal("1.0000"),
        "delivery": date(2027, 4, 7),
    }
    return LineSpec.model_validate(base | changes)


SPLIT_OK = [(Decimal(600), date(2027, 4, 6)), (Decimal(400), date(2027, 4, 8))]
SPLIT_LATE = [(Decimal(600), date(2027, 4, 6)), (Decimal(400), date(2027, 4, 15))]
SPLIT_OVER = [(Decimal(600), date(2027, 4, 7)), (Decimal(500), date(2027, 4, 8))]
CASES: list[tuple[dict[str, Any], list[ExceptionType], Route, str | None]] = [
    ({}, [E.MATCH], Route.AUTO_ACCEPT, None),
    ({"price": Decimal("1.0150")}, [E.PRICE_CHANGE], Route.AUTO_ACCEPT, None),
    ({"price": Decimal("1.0500")}, [E.PRICE_CHANGE], Route.BUYER_REVIEW, None),
    ({"price": Decimal("0.9500")}, [E.PRICE_CHANGE], Route.BUYER_REVIEW, None),
    ({"delivery": date(2027, 4, 9)}, [E.DATE_SHIFT], Route.AUTO_ACCEPT, None),
    ({"delivery": date(2027, 4, 12)}, [E.DATE_SHIFT], Route.BUYER_REVIEW, "warn"),
    ({"delivery": date(2027, 5, 7)}, [E.DATE_SHIFT], Route.BUYER_REVIEW, "escalate"),
    ({"delivery": date(2027, 4, 2)}, [E.DATE_SHIFT], Route.AUTO_ACCEPT, None),
    ({"qty": Decimal(700)}, [E.SHORT_CONFIRMATION], Route.BUYER_REVIEW, "warn"),
    ({"qty": Decimal(1200)}, [E.QTY_CHANGE], Route.BUYER_REVIEW, None),
    ({"in_tonnes": True}, [E.UNIT_MISMATCH], Route.AUTO_ACCEPT, None),
    ({"substitute": True}, [E.ITEM_SUBSTITUTION], Route.BUYER_REVIEW, None),
    ({"missing": ["delivery_date"]}, [E.MISSING_INFO], Route.ASK_SUPPLIER, None),
    ({"attachment": {"price": Decimal("1.2")}}, [E.CONTRADICTION], Route.ASK_SUPPLIER, None),
    ({"date_style": "ambiguous"}, [E.AMBIGUOUS_DATE], Route.BUYER_REVIEW, None),
    (
        {"changed": True, "price": Decimal("1.0100")},
        [E.PRICE_CHANGE, E.CONTRADICTION],
        Route.ASK_SUPPLIER,
        None,
    ),
    ({"delivery": None, "parts": SPLIT_OK}, [E.SPLIT_DELIVERY], Route.AUTO_ACCEPT, None),
    ({"delivery": None, "parts": SPLIT_LATE}, [E.SPLIT_DELIVERY], Route.BUYER_REVIEW, "warn"),
    ({"delivery": None, "parts": SPLIT_OVER}, [E.QTY_CHANGE], Route.BUYER_REVIEW, None),
]


@pytest.mark.parametrize(("changes", "exceptions", "route", "alert"), CASES)
def test_line_truth_follows_spec_section_6(
    changes: dict[str, Any], exceptions: list[ExceptionType], route: Route, alert: str | None
) -> None:
    truth = line_truth(spec(**changes), PO, CFG)
    assert (truth.exceptions, truth.route, truth.alert_level) == (exceptions, route, alert)


def test_unknown_po_line_is_unmatched() -> None:
    truth = line_truth(spec(), None, CFG)
    assert truth.exceptions == [E.UNMATCHED_LINE]
    assert truth.route == Route.BUYER_REVIEW


def test_contradiction_hides_the_disputed_value() -> None:
    truth = line_truth(spec(attachment={"price": Decimal("1.2")}), PO, CFG)
    assert truth.unit_price is None
    assert truth.delivery_date == date(2027, 4, 7)


@pytest.mark.parametrize(
    ("start", "n", "end"),
    [
        (date(2027, 4, 9), 1, date(2027, 4, 12)),
        (date(2027, 4, 7), 2, date(2027, 4, 9)),
        (date(2027, 4, 12), -1, date(2027, 4, 9)),
        (date(2027, 4, 7), 0, date(2027, 4, 7)),
    ],
)
def test_add_workdays_skips_weekends(start: date, n: int, end: date) -> None:
    assert add_workdays(start, n) == end


@pytest.mark.parametrize(
    ("weekday", "expected"), [("friday", date(2027, 4, 9)), ("monday", date(2027, 4, 5))]
)
def test_kw_date_uses_the_suppliers_weekday(weekday: str, expected: date) -> None:
    assert kw_date(date(2027, 4, 7), weekday) == expected  # type: ignore[arg-type]


def test_every_scenario_yields_a_judgeable_spec_on_every_po() -> None:
    mats = {m.material_id: m for m in MASTER.materials}
    sups = {s.supplier_id: s for s in MASTER.suppliers}
    rng = random.Random(1)
    produced = set()
    for po in POS:
        for line in po.lines:
            ctx = LineCtx(
                spec=_base_spec(line, MASTER, po.supplier_id),
                po_line=line,
                material=mats[line.material_id],
                supplier=sups[po.supplier_id],
                quirk=QUIRKS[po.supplier_id],
                master=MASTER,
                po_materials=[ln.material_id for ln in po.lines],
                cfg=CFG,
            )
            for name, (fn, _) in SCENARIOS.items():
                if (result := fn(ctx, rng)) is not None:
                    line_truth(result, line, CFG)
                    produced.add(name)
    assert produced == set(SCENARIOS)
