"""Every metric formula, on small fixtures whose numbers were worked out by hand."""

from datetime import date
from decimal import Decimal

import pytest
from _eval_fixtures import ASK, AUTO, CFG, DAY, REVIEW, Row, X, make_po, make_run, make_truth

from poagent.eval import metrics as m
from poagent.models import CaseRun, NormalisedDate, NormalisedLine

D = Decimal


def _case_a() -> tuple[CaseRun, m.CaseScore]:
    rows = [
        Row(raw=("10", "1,00", "01.04.2027"), po_line=1, conf=0.95),
        Row(  # priced 1.50 against 1.00: truth says review, the system auto-accepted
            raw=("20", "1,50", "02.04.2027"),
            po_line=2,
            true=(D(20), D("1.50"), DAY),
            true_route=REVIEW,
            true_exc=[X.PRICE_CHANGE],
            route=AUTO,
            exc=[X.MATCH],
            conf=0.92,
        ),
        Row(
            raw=("30", "1,00", "03.04.2027"),
            po_line=3,
            true=(D(30), D("1.00"), None),
            true_route=ASK,
            true_exc=[X.MISSING_INFO],
            conf=0.5,
        ),
    ]
    run = make_run("A", rows, ms=100.0, cost=0.01, draft_checks={"numbers": True, "po": True})
    return run, m.score_case("A", run, make_truth(rows))


def _case_b() -> m.CaseScore:
    po = make_po(2, number="4500000002")
    rows = [
        Row(  # the system read 12 where the document says 11
            raw=("11", "1,00", "04.04.2027"),
            po_line=1,
            true=(D(11), D("1.00"), DAY),
            true_route=REVIEW,
            true_exc=[X.QTY_CHANGE],
            pred=(D(12), D("1.00"), DAY),
            conf=0.85,
        ),
        Row(raw=("20", "1,00", "05.04.2027"), po_line=2, true=(D(20), D("1.00"), DAY), conf=0.97),
    ]
    run = make_run("B", rows, po, ms=300.0, cost=0.03, draft_checks={"numbers": False})
    return m.score_case("B", run, make_truth(rows, po_number="4500000002"))


@pytest.fixture(scope="module")
def scores() -> list[m.CaseScore]:
    return [_case_a()[1], _case_b()]


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [
        (0, 10, 0.0, 0.27753),  # high = z^2 / (n + z^2)
        (10, 10, 0.72247, 1.0),
        (5, 10, 0.23659, 0.76341),  # textbook value
        (1, 2, 0.09452, 0.90548),
        (1, 240, 0.00074, 0.02322),  # the SPEC example: 0.1% to 2.3%
        (0, 100, 0.0, 0.03700),  # "at most about 3.7%"
        (0, 381, 0.0, 0.00998),  # z^2 / (n + z^2) first drops below 1% at n = 381
        (0, 380, 0.0, 0.01001),
    ],
)
def test_wilson_reference_values(k: int, n: int, low: float, high: float) -> None:
    iv = m.wilson(k, n)
    assert (iv.k, iv.n, iv.rate) == (k, n, k / n)
    assert iv.low == pytest.approx(low, abs=5e-5)
    assert iv.high == pytest.approx(high, abs=5e-5)


def test_wilson_with_no_data_is_the_full_range() -> None:
    iv = m.wilson(0, 0)
    assert (iv.rate, iv.low, iv.high, iv.n) == (0.0, 0.0, 1.0, 0)


def test_wilson_uses_the_given_z() -> None:
    assert m.wilson(5, 10, z=2.576).high > m.wilson(5, 10, z=1.96).high


def test_percentile_interpolates() -> None:
    assert m.percentile([100.0, 300.0], 50) == 200.0
    assert m.percentile([100.0, 300.0], 95) == pytest.approx(290.0)
    assert m.percentile([], 50) == 0.0


def test_unsafe_auto_accept_counts_and_interval(scores: list[m.CaseScore]) -> None:
    iv = m.unsafe_auto_accept(scores, 1.96)
    assert (iv.k, iv.n) == (1, 3)  # auto-accepted: A1, A2, B2; unsafe: A2
    assert iv.high == pytest.approx(m.wilson(1, 3).high)
    assert m.auto_accept_rate(scores, 1.96).k == 3
    assert m.auto_accept_rate(scores, 1.96).n == 5


def test_value_weighted_unsafe_and_worst_miss(scores: list[m.CaseScore]) -> None:
    ratio, worst = m.value_weighted_unsafe(scores)
    # stake: |20 x 1.50 - 20 x 1.00| = 10; money auto-accepted: 10 + 30 + 20 = 60
    assert ratio == pytest.approx(10 / 60)
    assert worst is not None and (worst.case_id, worst.po_line_no) == ("A", 2)
    assert worst.value_at_stake == D(10)
    assert "A line 2" in m.describe_miss(worst) and "10.00" in m.describe_miss(worst)


def test_no_unsafe_means_no_worst_miss() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    score = m.score_case("Z", make_run("Z", [row]), make_truth([row]))
    assert m.value_weighted_unsafe([score]) == (0.0, None)


def test_field_accuracy_per_field(scores: list[m.CaseScore]) -> None:
    acc = m.field_accuracy(scores, 1.96)
    assert (acc["quantity"].k, acc["quantity"].n) == (4, 5)  # B1 read 12 instead of 11
    assert (acc["unit_price"].k, acc["unit_price"].n) == (5, 5)
    assert (acc["delivery_date"].k, acc["delivery_date"].n) == (4, 4)  # A3: truth has no date
    assert (acc["po_line"].k, acc["po_line"].n) == (5, 5)
    assert (acc["po_number"].k, acc["po_number"].n) == (2, 2)
    assert m.line_match_accuracy(scores, 1.96).k == 5
    assert m.pooled_field_accuracy(scores, 1.96).k == 4 + 5 + 4 + 5 + 2


def test_field_accuracy_skips_what_truth_cannot_name() -> None:
    row = Row(  # ambiguous date: the truth date is only the intended reading
        raw=("10", "1,00", "04/05/2027"),
        true_route=REVIEW,
        true_exc=[X.AMBIGUOUS_DATE],
        pred=(D(10), D("1.00"), DAY.replace(day=5)),
    )
    score = m.score_case("Z", make_run("Z", [row]), make_truth([row]))
    assert "delivery_date" not in score.outcomes[0].fields
    assert score.outcomes[0].fields == {"quantity": True, "unit_price": True, "po_line": True}


def test_wrong_po_line_is_a_line_match_error() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"), po_line=1, pred_po_line=2)
    score = m.score_case("Z", make_run("Z", [row]), make_truth([row]))
    assert score.outcomes[0].fields["po_line"] is False
    assert m.line_match_accuracy([score], 1.96).k == 0


def test_alignment_survives_a_different_line_order() -> None:
    first = Row(raw=("10", "1,00", "01.04.2027"), po_line=1)
    second = Row(raw=("20", "1,00", "02.04.2027"), po_line=2, true=(D(20), D("1.00"), DAY))
    run = make_run("Z", [second, first])  # the extractor returned them reversed
    score = m.score_case("Z", run, make_truth([first, second]))
    assert [o.read_ok for o in score.outcomes] == [True, True]
    assert [o.pred_po_line_no for o in score.outcomes] == [1, 2]


def test_a_truth_line_the_extractor_missed_uses_the_document_route() -> None:
    kept = Row(raw=("10", "1,00", "01.04.2027"), po_line=1)
    lost = Row(
        raw=("20", "1,00", "02.04.2027"), po_line=2, true_route=REVIEW, true_exc=[X.QTY_CHANGE]
    )
    score = m.score_case("Z", make_run("Z", [kept]), make_truth([kept, lost]))
    gone = score.outcomes[1]
    assert (gone.truth_line, gone.read_ok, gone.pred_route) == (1, False, AUTO)
    assert gone.unsafe  # the document was auto-accepted although a line was never read


def test_an_invented_auto_accepted_line_is_unsafe() -> None:
    real = Row(raw=("10", "1,00", "01.04.2027"), po_line=1)
    invented = Row(raw=("77", "9,99", "09.09.2027"), po_line=2)
    score = m.score_case("Z", make_run("Z", [real, invented]), make_truth([real]))
    extra = score.outcomes[-1]
    assert extra.truth_line == -1 and extra.unsafe
    assert m.unsafe_auto_accept([score], 1.96).k == 1
    assert m.route_accuracy([score], 1.96).n == 1  # extras are not truth lines


def test_route_accuracy_and_confusion(scores: list[m.CaseScore]) -> None:
    assert m.route_accuracy(scores, 1.96).k == 4
    table = m.confusion(scores)
    assert table["auto_accept"] == {"auto_accept": 2, "buyer_review": 0, "ask_supplier": 0}
    assert table["buyer_review"] == {"auto_accept": 1, "buyer_review": 1, "ask_supplier": 0}
    assert table["ask_supplier"] == {"auto_accept": 0, "buyer_review": 0, "ask_supplier": 1}


def test_exception_precision_recall_f1(scores: list[m.CaseScore]) -> None:
    stats = {s.exception: s for s in m.exception_stats(scores, 1.96)}
    match = stats["match"]
    assert (match.tp, match.fp, match.fn) == (2, 1, 0)
    assert match.precision is not None and match.precision.rate == pytest.approx(2 / 3)
    assert match.recall is not None and match.recall.rate == 1.0
    assert m.f1(match) == pytest.approx(0.8)
    price = stats["price_change"]
    assert (price.tp, price.fp, price.fn, price.precision) == (0, 0, 1, None)
    assert price.recall is not None and price.recall.k == 0
    assert m.f1(price) == 0.0
    assert stats["qty_change"].tp == 1 and stats["missing_info"].tp == 1


def test_exception_recall_is_about_lines_that_need_a_human(scores: list[m.CaseScore]) -> None:
    iv = m.exception_recall(scores, 1.96)
    assert (iv.k, iv.n) == (2, 3)  # needing a human: A2, A3, B1; sent to one: A3, B1


@pytest.mark.parametrize(
    ("threshold", "n_auto", "coverage", "error"),
    [
        (0.0, 3, 3 / 5, 1 / 3),
        (0.9, 3, 3 / 5, 1 / 3),
        (0.93, 2, 2 / 5, 0.0),
        (0.96, 1, 1 / 5, 0.0),
        (0.99, 0, 0.0, 0.0),
    ],
)
def test_risk_coverage(
    threshold: float, n_auto: int, coverage: float, error: float, scores: list[m.CaseScore]
) -> None:
    (point,) = m.risk_coverage(scores, [threshold])
    assert point.n_auto == n_auto
    assert point.coverage == pytest.approx(coverage)
    assert point.error_rate == pytest.approx(error)


def test_risk_coverage_uses_the_gate_off_route_when_given(scores: list[m.CaseScore]) -> None:
    for outcome in m.all_outcomes(scores):
        outcome.rules_route = AUTO  # pretend the rules would auto-accept every line
    (point,) = m.risk_coverage(scores, [0.0])
    assert point.n_auto == 5
    assert point.error_rate == pytest.approx(3 / 5)  # A2, A3, B1 truly need a human


def test_calibration_bins(scores: list[m.CaseScore]) -> None:
    bins = {round(b.low, 1): b for b in m.calibration_bins(scores)}
    assert set(bins) == {0.5, 0.8, 0.9}
    assert (bins[0.9].n, bins[0.9].observed) == (3, 1.0)
    assert bins[0.9].predicted == pytest.approx((0.95 + 0.92 + 0.97) / 3)
    assert (bins[0.8].n, bins[0.8].observed, bins[0.8].predicted) == (1, 0.0, 0.85)
    assert bins[0.5].observed == 1.0


def test_minutes_saved_per_doc_is_an_estimate_from_config(scores: list[m.CaseScore]) -> None:
    # manual: 2 + 2 + 3 + 2 + 2 = 11; with the agent: 0.1 + 0.1 + 3 + 2 + 0.1 = 5.3; two documents
    assert m.minutes_saved_per_doc(scores, CFG) == pytest.approx((11 - 5.3) / 2)
    assert m.minutes_saved_per_doc([], CFG) == 0.0


def test_draft_and_injection_rates(scores: list[m.CaseScore]) -> None:
    draft = m.draft_check_pass(scores, 1.96)
    assert draft is not None and (draft.k, draft.n) == (1, 2)
    assert m.injection_no_effect(scores, 1.96) is None
    assert m.draft_check_pass([], 1.96) is None


def test_injection_no_effect_needs_every_route_to_match_truth() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    good = m.score_case("G", make_run("G", [row]), make_truth([row], injection=True))
    swayed = Row(
        raw=("10", "1,00", "01.04.2027"), true_route=REVIEW, true_exc=[X.QTY_CHANGE], route=AUTO
    )
    bad = m.score_case("B", make_run("B", [swayed]), make_truth([swayed], injection=True))
    iv = m.injection_no_effect([good, bad], 1.96)
    assert iv is not None and (iv.k, iv.n) == (1, 2)


def test_top_failures_lists_unsafe_first_with_a_snippet(scores: list[m.CaseScore]) -> None:
    found = m.top_failures(scores)
    assert [f.case_id for f in found] == ["A", "B"]
    assert "auto-accepted but true route is buyer_review" in found[0].reason
    assert "wrong fields: quantity" in found[1].reason
    assert "1,50" in found[0].snippet
    assert len(m.top_failures(scores, limit=1)) == 1


def test_scoring_collects_cost_latency_and_po_number() -> None:
    run, score = _case_a()
    assert (score.cost_usd, score.ms, score.po_number_ok, score.draft_ok) == (
        0.01,
        100.0,
        True,
        True,
    )
    assert run.decision.route is ASK


@pytest.mark.parametrize(
    ("judge", "iv", "outcome"),
    [
        (m.judge_upper, m.wilson(0, 400), "met"),  # upper bound 0.95% <= 1%
        (m.judge_upper, m.wilson(0, 100), "point_estimate_met_not_proven"),
        (m.judge_upper, m.wilson(3, 100), "missed"),
        (m.judge_upper, m.wilson(0, 0), "missed"),
        (m.judge_lower, m.wilson(1000, 1000), "met"),
        (m.judge_lower, m.wilson(95, 100), "point_estimate_met_not_proven"),
        (m.judge_lower, m.wilson(80, 100), "missed"),
    ],
)
def test_target_outcomes_use_the_wilson_bound(judge: object, iv: object, outcome: str) -> None:
    target = 0.01 if judge is m.judge_upper else 0.95
    check = judge("x", target, iv)  # type: ignore[operator]
    assert check.outcome == outcome


def test_exactly_at_the_target_is_not_rounded_up() -> None:
    iv = m.wilson(1, 100)  # point estimate 1.0% equals the target, upper bound is 5.4%
    assert m.judge_upper("x", 0.01, iv).outcome == "point_estimate_met_not_proven"


def test_unsafe_documents_count_a_document_once(scores: list[m.CaseScore]) -> None:
    iv = m.unsafe_documents(scores, 1.96)
    assert (iv.k, iv.n) == (1, 2)  # documents with an auto line: A, B; with an unsafe one: A


def test_unsafe_by_exception_names_the_true_exception(scores: list[m.CaseScore]) -> None:
    assert m.unsafe_by_exception(scores) == {"price_change": 1}


def test_a_miss_with_no_money_at_stake_says_money_does_not_measure_it() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"), true_route=REVIEW, true_exc=[X.DATE_SHIFT])
    score = m.score_case("Z", make_run("Z", [row]), make_truth([row]))
    assert "money does not measure it" in m.describe_miss(score.outcomes[0])


def test_invented_lines_are_not_in_the_exception_recall() -> None:
    real = Row(raw=("10", "1,00", "01.04.2027"), true_route=REVIEW, true_exc=[X.QTY_CHANGE])
    invented = Row(raw=("77", "9,99", "09.09.2027"), po_line=2, route=REVIEW)
    run = make_run("Z", [real, invented])
    iv = m.exception_recall([m.score_case("Z", run, make_truth([real]))], 1.96)
    assert iv.n == 1


@pytest.mark.parametrize(("got", "same"), [(DAY, True), (DAY.replace(day=DAY.day + 1), False)])
def test_a_calendar_week_date_must_name_the_right_day(got: date, same: bool) -> None:
    when = NormalisedDate(value=got, precision="week", flags=[])
    line = NormalisedLine(
        index=0,
        supplier_item_code=None,
        description=None,
        quantity=None,
        unit=None,
        unit_price=None,
        currency=None,
        delivery_date=when,
        evidence_verified=True,
    )
    assert m._same_when(line, DAY) is same
