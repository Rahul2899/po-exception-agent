"""Baselines are re-derived from a finished run: same extraction, a different stage 6 input."""

from decimal import Decimal

import pytest
from _eval_fixtures import AUTO, CFG, DAY, REVIEW, Row, X, field_of, make_po, make_run, make_truth

from poagent.decide import DecideContext, decide_document, decide_line
from poagent.eval import baselines as b
from poagent.eval import metrics as m
from poagent.models import (
    CaseRun,
    LineMatch,
    NormalisedDate,
    NormalisedLine,
    SupplierProfile,
)

D = Decimal
AUTO_PROFILE = SupplierProfile(supplier_id="S01", mode={x: "auto" for x in X})
REVIEW_PROFILE = SupplierProfile(supplier_id="S01", mode={})


def real_run(
    price: str = "1.00",
    *,
    confidence: float = 1.0,
    verified: bool = True,
    profile: SupplierProfile = AUTO_PROFILE,
) -> CaseRun:
    """A run whose single decision comes from the real decide_line."""
    po = make_po(1)
    nl = NormalisedLine(
        index=0,
        supplier_item_code=None,
        description=None,
        quantity=D(10),
        unit="PCE",
        unit_price=D(price),
        currency="EUR",
        delivery_date=NormalisedDate(value=DAY, precision="day", flags=[]),
        evidence_verified=verified,
    )
    match = LineMatch(confirmation_index=0, po_line_no=1, method="code", score=1.0)
    ctx = DecideContext(cfg=CFG, confidence=confidence, profile=profile, po_date=po.po_date)
    decision = decide_line(nl, po.lines[0], match, ctx, po)
    base = make_run("R", [Row(raw=("10", "1,00", "01.04.2027"))], po)
    return base.model_copy(
        update={
            "normalised": [nl],
            "matches": [match],
            "decision": decide_document("R", po, [decision]),
        }
    )


def route_of(run: CaseRun) -> object:
    return run.decision.line_decisions[0].route


def test_the_fixture_run_is_gated_at_low_confidence() -> None:
    assert route_of(real_run(confidence=0.5)) is REVIEW
    assert route_of(real_run(confidence=0.95)) is AUTO


def test_forcing_confidence_to_one_opens_the_gate() -> None:
    again = b.rederive_run(real_run(confidence=0.5), CFG, AUTO_PROFILE, confidence=1.0)
    assert route_of(again) is AUTO
    assert again.decision.line_decisions[0].confidence == 1.0


def test_without_an_override_the_original_confidence_is_kept() -> None:
    again = b.rederive_run(real_run(confidence=0.5), CFG, AUTO_PROFILE)
    assert route_of(again) is REVIEW and again.decision.line_decisions[0].confidence == 0.5


def test_dropping_evidence_verification_removes_the_hard_block() -> None:
    run = real_run(confidence=0.6, verified=False)
    assert route_of(run) is REVIEW
    again = b.rederive_run(run, CFG, AUTO_PROFILE, assume_verified=True)
    assert route_of(again) is AUTO
    assert again.decision.line_decisions[0].confidence == pytest.approx(0.97)


def test_verification_off_keeps_the_confidence_of_verified_lines() -> None:
    again = b.rederive_run(real_run(confidence=0.5), CFG, AUTO_PROFILE, assume_verified=True)
    assert again.decision.line_decisions[0].confidence == 0.5


def test_a_review_mode_supplier_is_lifted_by_the_auto_profile() -> None:
    run = real_run(profile=REVIEW_PROFILE)
    assert route_of(run) is REVIEW
    assert route_of(b.rederive_run(run, CFG, AUTO_PROFILE)) is AUTO


def test_a_per_material_tolerance_changes_the_price_rule() -> None:
    run = real_run(price="1.03")  # +3% is above the 2% default
    assert route_of(run) is REVIEW
    again = b.rederive_run(run, CFG, AUTO_PROFILE, material_price_pct={"M001": D("0.05")})
    assert route_of(again) is AUTO


def test_naive_auto_accepts_only_exact_matches() -> None:
    exact = b.naive_run(real_run(confidence=0.1), CFG, AUTO_PROFILE)
    assert route_of(exact) is AUTO  # the gate is ignored
    small_rise = real_run(price="1.01")  # +1%: the rules accept it, the naive rule does not
    assert route_of(small_rise) is AUTO
    assert route_of(b.naive_run(small_rise, CFG, AUTO_PROFILE)) is REVIEW


def test_a_run_without_a_po_is_returned_unchanged() -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    run = make_run("R", [row]).model_copy(update={"po": None})
    assert b.rederive_run(run, CFG, None, confidence=1.0) is run
    assert b.naive_run(run, CFG, None) is run


def test_baseline_rows_hand_counts() -> None:
    risky = Row(
        raw=("20", "1,00", "02.04.2027"),
        po_line=2,
        true_route=REVIEW,
        true_exc=[X.QTY_CHANGE],
        route=AUTO,
    )
    clean = Row(raw=("10", "1,00", "01.04.2027"))
    score = m.score_case("Z", make_run("Z", [clean, risky]), make_truth([clean, risky]))
    row = b.baseline_row("x", [score], 1.96)
    assert (row.unsafe_auto_accept.k, row.unsafe_auto_accept.n) == (1, 2)
    assert (row.auto_accept_rate.k, row.auto_accept_rate.n) == (2, 2)
    assert (row.exception_recall.k, row.exception_recall.n) == (0, 1)


@pytest.mark.parametrize(
    ("one_pass", "single", "expected"),
    [(True, None, "same as full"), (False, None, "not run"), (False, [], "")],
)
def test_single_pass_row_is_never_faked(
    one_pass: bool, single: list[m.CaseScore] | None, expected: str
) -> None:
    variants = {b.NO_VERIFY: [], b.RULES_ONLY: [], b.NAIVE: []}
    rows = b.baseline_rows([], variants, single, one_pass, 1.96)
    assert [r.name for r in rows][2:] == [b.NO_VERIFY, b.RULES_ONLY, b.NAIVE]
    assert expected in rows[1].name
    assert len(rows) == 5


def test_field_helper_builds_verified_evidence() -> None:
    assert field_of("x").evidence is not None and field_of(None).evidence is None
