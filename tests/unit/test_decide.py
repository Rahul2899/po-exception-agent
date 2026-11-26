from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from poagent.config import load_config
from poagent.decide import (
    DecideContext,
    decide_document,
    decide_line,
    mode_for,
    near_tolerance,
    strictest,
)
from poagent.models import (
    ConfirmationRecord,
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

CFG = load_config(Path(__file__).parents[2] / "config.yaml")
X, D = ExceptionType, Decimal
AUTO, REVIEW, ASK = Route.AUTO_ACCEPT, Route.BUYER_REVIEW, Route.ASK_SUPPLIER
REQUESTED = date(2027, 4, 14)  # a Wednesday


def po_line(quantity: int = 1000, criticality: str = "B", unit: str = "KG") -> POLine:
    return POLine.model_validate(
        {
            "line_no": 1,
            "material_id": "M002",
            "description": "Stahlblech",
            "quantity": quantity,
            "unit": unit,
            "unit_price": "1.00",
            "currency": "EUR",
            "requested_date": REQUESTED,
            "criticality": criticality,
        }
    )


PO = PurchaseOrder(
    po_number="4500000001", supplier_id="S06", po_date=date(2027, 3, 1), lines=[po_line()]
)
MATCH = LineMatch(
    confirmation_index=0, po_line_no=1, method="code", score=1.0, named_material_id="M002"
)


def when(value: date | str, *flags: str) -> NormalisedDate:
    day = value if isinstance(value, date) else date.fromisoformat(value)
    return NormalisedDate(value=day, precision="day", flags=list(flags))


def line(**values: object) -> NormalisedLine:
    base: dict[str, object] = {
        "index": 0,
        "supplier_item_code": "DW-1001",
        "description": None,
        "quantity": D(1000),
        "unit": "KG",
        "unit_price": D("1.00"),
        "currency": "EUR",
        "delivery_date": when(REQUESTED),
    }
    return NormalisedLine.model_validate(base | values)


def ctx(confidence: float = 1.0, mode: str = "auto", **values: object) -> DecideContext:
    profile = SupplierProfile(supplier_id="S06", mode={x: mode for x in ExceptionType})
    base: dict[str, object] = {
        "cfg": CFG,
        "confidence": confidence,
        "profile": profile,
        "po_date": PO.po_date,
    }
    return DecideContext.model_validate(base | values)


def decide(
    nl: NormalisedLine, pl: POLine | None = None, match: LineMatch = MATCH, **kwargs: object
) -> LineDecision:
    return decide_line(nl, pl or po_line(), match, ctx(**kwargs), PO)  # type: ignore[arg-type]


def kinds(decision: LineDecision) -> set[ExceptionType]:
    return set(decision.exceptions)


def test_clean_line_is_a_match_and_is_recorded() -> None:
    d = decide(line())
    assert (d.exceptions, d.route, d.record_confirmed, d.date_status, d.alert) == (
        [X.MATCH],
        AUTO,
        True,
        "ok",
        None,
    )
    assert (d.po_line_no, d.reasons, d.diffs) == (1, [], {})


@pytest.mark.parametrize(
    ("price", "quantity", "route"),
    [
        ("1.00", 1000, AUTO),
        ("1.02", 1000, AUTO),  # exactly 2%
        ("0.98", 1000, AUTO),  # cheaper, inside tolerance
        ("1.0201", 1000, REVIEW),  # just above 2%
        ("1.05", 1000, REVIEW),
        ("0.90", 1000, REVIEW),  # a big price drop is also a change
        ("1.02", 3000, REVIEW),  # 2% but 60 EUR on the line: above the 50 EUR limit
        ("1.016", 3000, AUTO),  # 48 EUR on the line
    ],
)
def test_price_tolerance(price: str, quantity: int, route: Route) -> None:
    d = decide(line(unit_price=D(price), quantity=D(quantity)), po_line(quantity))
    assert d.route == route
    assert X.MATCH not in d.exceptions or price == "1.00"
    assert d.record_confirmed  # recorded, never written over the PO price
    assert price == "1.00" or d.diffs["unit_price"] == ("1", format(D(price).normalize(), "f"))


def test_price_reason_names_both_values_and_the_tolerance() -> None:
    d = decide(line(unit_price=D("1.05")))
    assert d.exceptions == [X.PRICE_CHANGE]
    assert d.reasons == ["Price 1 -> 1.05 EUR (+5.00%), above 2% tolerance"]


def test_approved_material_tolerance_replaces_the_global_one() -> None:
    changed = line(unit_price=D("1.04"))
    assert decide(changed).route == REVIEW
    assert decide(changed, material_price_pct={"M002": D("0.05")}).route == AUTO
    assert decide(changed, material_price_pct={"M009": D("0.05")}).route == REVIEW


def test_other_currency_is_a_price_change_for_the_buyer() -> None:
    d = decide(line(currency="GBP"))
    assert (d.exceptions, d.route, d.diffs["currency"]) == (
        [X.PRICE_CHANGE],
        REVIEW,
        ("EUR", "GBP"),
    )


@pytest.mark.parametrize(
    ("confirmed", "route", "alert", "status"),
    [
        ("2027-04-14", AUTO, None, "ok"),
        ("2027-04-07", AUTO, None, "ok"),  # earlier: recorded, no alert
        ("2027-04-15", AUTO, None, "ok"),  # 1 working day late
        ("2027-04-16", AUTO, None, "ok"),  # 2 working days late: the tolerance
        ("2027-04-19", REVIEW, "warn", "awaiting_decision"),  # 3 working days late
        ("2027-04-28", REVIEW, "warn", "awaiting_decision"),  # 14 days: exactly the limit for B
        ("2027-04-29", REVIEW, "escalate", "awaiting_decision"),  # 15 days: beyond the limit
        ("2027-06-30", REVIEW, "escalate", "awaiting_decision"),
    ],
)
def test_date_tolerance_and_limits(
    confirmed: str, route: Route, alert: str | None, status: str
) -> None:
    d = decide(line(delivery_date=when(confirmed)))
    assert d.route == route
    assert (d.alert.level if d.alert else None) == alert
    assert (d.record_confirmed, d.date_status) == (True, status)
    assert d.exceptions == ([X.MATCH] if confirmed == "2027-04-14" else [X.DATE_SHIFT])


@pytest.mark.parametrize(
    ("criticality", "confirmed", "level"),
    [
        ("A", "2027-04-21", "warn"),
        ("A", "2027-04-22", "escalate"),
        ("C", "2027-05-14", "warn"),
        ("C", "2027-05-15", "escalate"),
    ],
)
def test_the_delay_limit_depends_on_criticality(
    criticality: str, confirmed: str, level: str
) -> None:
    d = decide(line(delivery_date=when(confirmed)), po_line(criticality=criticality))
    assert d.alert is not None
    assert (d.alert.audience, d.alert.level) == ("planner", level)


def test_the_two_working_days_skip_the_weekend() -> None:
    friday = po_line().model_copy(update={"requested_date": date(2027, 4, 16)})
    assert decide(line(delivery_date=when("2027-04-20")), friday).route == AUTO  # Fri -> Tue
    assert decide(line(delivery_date=when("2027-04-21")), friday).route == REVIEW  # Fri -> Wed


@pytest.mark.parametrize(
    ("values", "kind"),
    [
        ({"unit_price": None}, X.MISSING_INFO),
        ({"quantity": None}, X.MISSING_INFO),
        ({"delivery_date": None}, X.MISSING_INFO),
    ],
)
def test_missing_values_ask_the_supplier_and_write_nothing(
    values: dict[str, object], kind: ExceptionType
) -> None:
    d = decide(line(**values))
    assert (d.exceptions, d.route, d.record_confirmed, d.date_status) == (
        [kind],
        ASK,
        False,
        "none",
    )


def test_a_field_with_two_values_is_a_contradiction_not_missing() -> None:
    d = decide(line(unit_price=None, contradictions=["unit_price"]))
    assert (d.exceptions, d.route, d.record_confirmed) == ([X.CONTRADICTION], ASK, False)
    assert "unit_price" in d.reasons[0]


def earlier(**values: object) -> dict[int, ConfirmationRecord]:
    base: dict[str, object] = {
        "doc_id": "doc-1",
        "po_number": "4500000001",
        "po_line_no": 1,
        "received_on": date(2027, 3, 20),
        "quantity": D(1000),
        "unit_price": D("1.00"),
        "delivery_date": REQUESTED,
    }
    return {1: ConfirmationRecord.model_validate(base | values)}


@pytest.mark.parametrize(
    ("changed", "field"),
    [
        ({"unit_price": D("1.01")}, "unit_price"),
        ({"quantity": D(900)}, "quantity"),
        ({"delivery_date": date(2027, 4, 21)}, "delivery_date"),
    ],
)
def test_a_later_confirmation_that_disagrees_is_a_contradiction(
    changed: dict[str, object], field: str
) -> None:
    d = decide(line(), earlier=earlier(**changed))
    assert (d.exceptions, d.route, d.record_confirmed) == ([X.CONTRADICTION], ASK, False)
    assert field in d.reasons[0]
    assert "doc-1" in d.reasons[0]


def test_an_identical_repeat_is_a_match() -> None:
    d = decide(line(), earlier=earlier())
    assert (d.exceptions, d.route) == ([X.MATCH], AUTO)


def test_an_identical_repeat_of_a_deviation_is_still_judged_against_the_po() -> None:
    d = decide(line(unit_price=D("1.05")), earlier=earlier(unit_price=D("1.05")))
    assert (d.exceptions, d.route) == ([X.PRICE_CHANGE], REVIEW)


def test_earlier_confirmation_for_another_po_line_is_ignored() -> None:
    other = {2: earlier(unit_price=D("9"))[1]}
    assert decide(line(), earlier=other).exceptions == [X.MATCH]


def test_substitute_item_goes_to_the_buyer_and_nothing_is_written() -> None:
    d = decide(line(), match=MATCH.model_copy(update={"named_material_id": "M012"}))
    assert (d.exceptions, d.route, d.record_confirmed) == ([X.ITEM_SUBSTITUTION], REVIEW, False)
    assert d.diffs["material"] == ("M002", "M012")


def test_unknown_named_material_is_not_a_substitution() -> None:
    assert decide(
        line(), match=MATCH.model_copy(update={"named_material_id": None})
    ).exceptions == [X.MATCH]


@pytest.mark.parametrize(
    ("values", "pl", "kinds_", "route"),
    [
        (
            {"unit": "TNE", "quantity": D(1), "unit_price": D(1000)},
            po_line(1000),
            {X.UNIT_MISMATCH},
            AUTO,
        ),
        (
            {"unit": "KG", "quantity": D(31000), "unit_price": D("0.5841")},
            po_line(31, unit="TNE"),
            {X.UNIT_MISMATCH, X.PRICE_CHANGE},
            REVIEW,
        ),
        (
            {"unit": "TNE", "quantity": D(2), "unit_price": D(1000)},
            po_line(1000),
            {X.UNIT_MISMATCH},
            ASK,
        ),
        ({"unit": "PCE"}, po_line(1000), {X.UNIT_MISMATCH}, ASK),
        ({"unit": None, "flags": ["unknown_unit"]}, po_line(1000), {X.UNIT_MISMATCH}, ASK),
        ({"unit": None}, po_line(1000), {X.MATCH}, AUTO),
    ],
)
def test_units(
    values: dict[str, object], pl: POLine, kinds_: set[ExceptionType], route: Route
) -> None:
    d = decide(line(**values), pl)
    assert (kinds(d), d.route) == (kinds_, route)


def test_unit_conversion_compares_price_per_po_unit() -> None:
    d = decide(line(unit="TNE", quantity=D(1), unit_price=D(1000)), po_line(1000))
    assert d.diffs["unit"] == ("KG", "TNE")
    assert d.record_confirmed


def parts(
    *items: tuple[int | None, str | None],
) -> list[tuple[Decimal | None, NormalisedDate | None]]:
    return [(D(q) if q is not None else None, when(d) if d else None) for q, d in items]


@pytest.mark.parametrize(
    ("items", "kinds_", "route", "alert"),
    [
        ([(600, "2027-04-14"), (400, "2027-04-15")], {X.SPLIT_DELIVERY}, AUTO, None),
        ([(600, "2027-04-14"), (400, "2027-04-21")], {X.SPLIT_DELIVERY}, REVIEW, "warn"),
        (
            [(600, "2027-04-14"), (400, "2027-05-20")],
            {X.SPLIT_DELIVERY, X.DATE_SHIFT},
            REVIEW,
            "escalate",
        ),
        ([(600, "2027-04-14"), (300, "2027-04-14")], {X.SHORT_CONFIRMATION}, REVIEW, "warn"),
        ([(600, "2027-04-14"), (300, None)], {X.SHORT_CONFIRMATION}, REVIEW, "warn"),
        ([(600, "2027-04-14"), (400, None)], {X.SHORT_CONFIRMATION}, REVIEW, "warn"),
        ([(600, "2027-04-14"), (500, "2027-04-14")], {X.QTY_CHANGE}, REVIEW, None),
        ([(600, "2027-04-14"), (None, "2027-04-14")], {X.MISSING_INFO}, ASK, None),
    ],
)
def test_split_deliveries(
    items: list[tuple[int | None, str | None]],
    kinds_: set[ExceptionType],
    route: Route,
    alert: str | None,
) -> None:
    d = decide(line(quantity=None, delivery_date=None, parts=parts(*items)))
    assert (kinds(d), d.route) == (kinds_, route)
    assert (d.alert.level if d.alert else None) == alert


def test_split_parts_are_recorded_but_over_confirmation_writes_nothing() -> None:
    split = decide(
        line(
            quantity=None, delivery_date=None, parts=parts((600, "2027-04-14"), (400, "2027-04-21"))
        )
    )
    over = decide(
        line(
            quantity=None, delivery_date=None, parts=parts((600, "2027-04-14"), (500, "2027-04-14"))
        )
    )
    assert (split.record_confirmed, split.date_status) == (True, "awaiting_decision")
    assert (over.record_confirmed, over.date_status) == (False, "none")
    assert "2415" not in over.reasons[0] and over.diffs["quantity"] == ("1000", "1100")


def test_short_single_line_is_recorded_and_the_buyer_is_alerted() -> None:
    d = decide(line(quantity=D(700)))
    assert (d.exceptions, d.route, d.record_confirmed) == ([X.SHORT_CONFIRMATION], REVIEW, True)
    assert d.alert is not None and d.alert.audience == "buyer"
    assert d.reasons == ["Only 700 of 1000 KG confirmed"]


def test_more_than_ordered_is_a_quantity_change_and_writes_nothing() -> None:
    d = decide(line(quantity=D(1200)))
    assert (d.exceptions, d.route, d.record_confirmed, d.alert) == (
        [X.QTY_CHANGE],
        REVIEW,
        False,
        None,
    )


@pytest.mark.parametrize("flag", ["ambiguous_number", "unparseable_number"])
def test_an_unsure_number_writes_nothing_and_is_not_judged(flag: str) -> None:
    d = decide(line(quantity=D(1250), unit_price=D("9"), flags=[flag]))
    assert (d.exceptions, d.route, d.record_confirmed) == ([X.AMBIGUOUS_NUMBER], REVIEW, False)


@pytest.mark.parametrize("flag", ["format_ambiguous", "before_po_date", "invalid_date"])
def test_an_unsure_date_writes_nothing_and_shows_the_reading_as_a_hint(flag: str) -> None:
    d = decide(line(delivery_date=when("2027-05-04", flag)))
    assert (d.exceptions, d.route, d.record_confirmed, d.date_status) == (
        [X.AMBIGUOUS_DATE],
        REVIEW,
        False,
        "none",
    )
    assert "2027-05-04" in d.reasons[0] and "20 days after" in d.reasons[0]
    assert d.alert is None


def test_a_date_that_could_not_be_read_is_ambiguous_not_missing() -> None:
    d = decide(
        line(delivery_date=NormalisedDate(value=None, precision="day", flags=["unparseable_date"]))
    )
    assert kinds(d) == {X.AMBIGUOUS_DATE}


def test_an_inferred_year_or_calendar_week_is_not_an_exception() -> None:
    inferred = decide(line(delivery_date=when(REQUESTED, "year_inferred")))
    week = decide(
        line(
            delivery_date=NormalisedDate(
                value=REQUESTED, precision="week", flags=["from_calendar_week"]
            )
        )
    )
    assert (inferred.exceptions, week.exceptions) == ([X.MATCH], [X.MATCH])


def test_other_fields_are_still_judged_next_to_an_ambiguous_date() -> None:
    d = decide(line(unit_price=D("1.50"), delivery_date=when("2027-05-04", "format_ambiguous")))
    assert kinds(d) == {X.AMBIGUOUS_DATE, X.PRICE_CHANGE}
    assert d.route == REVIEW


@pytest.mark.parametrize(
    ("confidence", "route"),
    [(1.0, AUTO), (0.90, AUTO), (0.8999, REVIEW), (0.5, REVIEW), (0.0, REVIEW)],
)
def test_confidence_gate(confidence: float, route: Route) -> None:
    d = decide(line(), confidence=confidence)
    assert d.route == route
    assert d.confidence == confidence
    assert (d.record_confirmed, d.date_status) == (
        (route == AUTO),
        "ok" if route == AUTO else "none",
    )


def test_confidence_gate_never_lowers_ask_supplier() -> None:
    d = decide(line(unit_price=None, delivery_date=when("2027-06-30")), confidence=0.5)
    assert d.route == ASK  # the gate only raises AUTO to review; it must not lower a stricter route
    assert kinds(d) == {X.MISSING_INFO, X.DATE_SHIFT}
    assert d.alert is None and not d.record_confirmed
    assert d.reasons[0] == "Confidence 0.50 is below 0.90: nothing written"


def test_unverified_evidence_is_a_hard_block_even_with_full_confidence() -> None:
    d = decide(line(evidence_verified=False))
    assert (d.route, d.record_confirmed) == (REVIEW, False)
    assert "evidence not verified" in d.reasons[0]


@pytest.mark.parametrize(
    ("mode", "values", "route"),
    [
        ("review", {}, REVIEW),
        ("auto", {}, AUTO),
        ("review", {"unit_price": D("1.01")}, REVIEW),
        ("review", {"unit_price": None}, ASK),  # the strictest route still wins
        ("auto", {"unit_price": None}, ASK),
    ],
)
def test_supplier_mode_only_holds_back_auto_accept(
    mode: str, values: dict[str, object], route: Route
) -> None:
    assert decide(line(**values), mode=mode).route == route


def test_mode_is_per_exception_type() -> None:
    profile = SupplierProfile(supplier_id="S06", mode={X.PRICE_CHANGE: "review", X.MATCH: "auto"})
    price = decide_line(line(unit_price=D("1.01")), po_line(), MATCH, ctx(profile=profile), PO)
    clean = decide_line(line(), po_line(), MATCH, ctx(profile=profile), PO)
    shift = decide_line(
        line(delivery_date=when("2027-04-15")), po_line(), MATCH, ctx(profile=None), PO
    )
    assert (price.route, clean.route) == (REVIEW, AUTO)
    assert shift.route == REVIEW  # no profile: the config default start_mode is "review"


@pytest.mark.parametrize(
    ("profile", "exception", "default", "expected"),
    [
        (None, X.MATCH, "review", "review"),
        (None, X.MATCH, "auto", "auto"),
        (SupplierProfile(supplier_id="S", mode={X.MATCH: "auto"}), X.MATCH, "review", "auto"),
        (
            SupplierProfile(supplier_id="S", mode={X.MATCH: "auto"}),
            X.PRICE_CHANGE,
            "review",
            "review",
        ),
        (SupplierProfile(supplier_id="S", mode={X.MATCH: "review"}), X.MATCH, "auto", "review"),
        (SupplierProfile(supplier_id="S"), X.DATE_SHIFT, "auto", "auto"),
    ],
)
def test_mode_for(
    profile: SupplierProfile | None, exception: ExceptionType, default: str, expected: str
) -> None:
    assert mode_for(profile, exception, default) == expected  # type: ignore[arg-type]


def test_a_po_line_nobody_confirmed_goes_to_the_buyer() -> None:
    d = decide_line(
        None,
        po_line(),
        LineMatch(confirmation_index=None, po_line_no=1, method="none", score=0),
        ctx(),
        PO,
    )
    assert (d.exceptions, d.route, d.po_line_no, d.record_confirmed) == (
        [X.UNMATCHED_LINE],
        REVIEW,
        1,
        False,
    )


def test_a_confirmation_line_without_po_line_goes_to_the_buyer() -> None:
    d = decide_line(
        line(),
        None,
        LineMatch(confirmation_index=0, po_line_no=None, method="none", score=0),
        ctx(),
        PO,
    )
    assert (d.exceptions, d.route, d.po_line_no) == ([X.UNMATCHED_LINE], REVIEW, None)
    assert "Confirmation line 1" in d.reasons[0]


def test_deciding_nothing_is_an_error() -> None:
    with pytest.raises(ValueError, match="needs a confirmation line"):
        decide_line(None, None, MATCH, ctx(), PO)


def test_document_route_is_the_strictest_line_and_confidence_the_lowest() -> None:
    lines = [
        decide(line()),
        decide(line(unit_price=D("1.5")), confidence=0.95),
        decide(line(unit_price=None), confidence=0.97),
    ]
    doc = decide_document("d1", PO, lines, supplier_draft="Dear supplier")
    assert (doc.route, doc.confidence, doc.po_number, doc.supplier_email_draft) == (
        ASK,
        0.95,
        PO.po_number,
        "Dear supplier",
    )
    assert doc.line_decisions == lines


def test_unknown_po_blocks_the_whole_document() -> None:
    doc = decide_document("d2", None, [])
    assert (doc.route, doc.po_number, doc.confidence) == (REVIEW, None, 0.0)
    assert doc.line_decisions[0].reasons == ["PO not identified"]


def test_known_po_without_any_line_decision_goes_to_the_buyer() -> None:
    assert decide_document("d3", PO, []).route == REVIEW


@pytest.mark.parametrize(
    ("routes", "expected"),
    [
        ([], AUTO),
        ([AUTO], AUTO),
        ([AUTO, REVIEW], REVIEW),
        ([REVIEW, ASK, AUTO], ASK),
        ([ASK, REVIEW], ASK),
    ],
)
def test_strictest(routes: list[Route], expected: Route) -> None:
    assert strictest(routes) == expected


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"unit_price": D("1.019")}, True),  # 1.9% against a 2% tolerance
        ({"unit_price": D("1.021")}, True),
        ({"unit_price": D("1.00")}, False),
        ({"unit_price": D("1.01")}, False),
        ({"unit_price": D("1.10")}, False),
        ({"delivery_date": when("2027-04-16")}, True),  # exactly the 2 working days
        ({"delivery_date": when("2027-04-15")}, False),
        ({"delivery_date": when("2027-04-28")}, True),  # the 14-day limit
        ({"delivery_date": when("2027-05-30")}, False),
        ({"delivery_date": None}, False),
    ],
)
def test_near_tolerance(values: dict[str, object], expected: bool) -> None:
    assert near_tolerance(line(**values), po_line(), ctx()) == expected
