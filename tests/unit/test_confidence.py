import pytest
from pydantic import ValidationError

from poagent.confidence import CalibrationTable, fit_calibration, line_confidence
from poagent.models import ConfidenceSignals

GATE = 0.90  # config.yaml routing.auto_accept_min_confidence


def signals(**values: object) -> ConfidenceSignals:
    base: dict[str, object] = {
        "all_verified": True,
        "passes_agree": 1.0,
        "match_method": "code",
        "match_score": 1.0,
        "flags": [],
        "near_tolerance": False,
    }
    return ConfidenceSignals.model_validate(base | values)


def test_a_clean_verified_coded_line_scores_one() -> None:
    assert line_confidence(signals()) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "values",
    [
        {"flags": ["ambiguous_number"]},
        {"flags": ["format_ambiguous"]},
        {"flags": ["year_inferred"]},
        {"flags": ["from_calendar_week"]},
        {"flags": ["ocr_text"]},
        {"flags": ["unknown_unit"]},
        {"flags": ["before_po_date"]},
        {"flags": ["unknown_currency"]},
        {"all_verified": False},
        {"passes_agree": 0.5},
        {"match_method": "none", "match_score": 0.0},
        {"match_method": "fuzzy", "match_score": 0.85},
        {"match_method": "fuzzy", "match_score": 0.95},
        {"flags": ["ocr_text", "year_inferred"], "passes_agree": 0.8},
    ],
)
def test_a_weak_signal_keeps_the_line_below_the_auto_accept_gate(values: dict[str, object]) -> None:
    assert line_confidence(signals(**values)) < GATE


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"passes_agree": None},
        {"match_method": "ref"},
        {"match_method": "alias"},
        {"match_method": "fuzzy", "match_score": 1.0},
        {"flags": ["price_per_100"]},
        {"near_tolerance": True},
        {"flags": ["unrecognised_flag"]},
    ],
)
def test_a_mild_or_missing_signal_still_passes_the_gate(values: dict[str, object]) -> None:
    assert line_confidence(signals(**values)) >= GATE


def test_each_signal_moves_the_score_the_right_way() -> None:
    base = line_confidence(signals(passes_agree=None))
    assert (
        line_confidence(signals(passes_agree=1.0))
        > base
        > line_confidence(signals(passes_agree=0.6))
    )
    assert line_confidence(signals(match_method="code")) > line_confidence(
        signals(match_method="alias")
    )
    assert line_confidence(signals(match_method="alias")) > line_confidence(
        signals(match_method="fuzzy", match_score=1.0)
    )
    assert line_confidence(signals(near_tolerance=True)) < line_confidence(signals())
    assert line_confidence(signals(match_method="fuzzy", match_score=0.9)) > line_confidence(
        signals(match_method="fuzzy", match_score=0.86)
    )


def test_unverified_evidence_caps_the_score_whatever_else_is_true() -> None:
    assert line_confidence(signals(all_verified=False)) <= 0.6


def test_repeated_flags_count_once() -> None:
    assert line_confidence(signals(flags=["ocr_text", "ocr_text"])) == line_confidence(
        signals(flags=["ocr_text"])
    )


def test_the_score_is_clamped_to_zero_and_one() -> None:
    worst = signals(
        all_verified=False,
        passes_agree=0.0,
        match_method="none",
        match_score=0.0,
        flags=["ambiguous_number", "format_ambiguous", "unknown_unit", "ocr_text"],
        near_tolerance=True,
    )
    assert line_confidence(worst) == 0.0
    table = CalibrationTable(bounds=[0.5, 1.0], values=[0.2, 1.0])
    assert 0.0 <= line_confidence(signals(), table) <= 1.0


def test_calibration_changes_the_score_and_empty_table_changes_nothing() -> None:
    raw = line_confidence(signals())
    assert line_confidence(signals(), CalibrationTable()) == raw
    assert line_confidence(signals(), CalibrationTable(bounds=[1.0], values=[0.8])) == 0.8


@pytest.mark.parametrize(
    ("pairs", "bounds", "values"),
    [
        ([(0.2, False), (0.4, False), (0.6, True), (0.8, True)], [0.4, 0.8], [0.0, 1.0]),
        ([(0.2, True), (0.4, False), (0.6, True), (0.8, True)], [0.4, 0.8], [0.5, 1.0]),
        ([(0.2, True), (0.4, False)], [0.4], [0.5]),
        ([(0.9, True), (0.8, False)], [0.8, 0.9], [0.0, 1.0]),  # unsorted input
        ([(0.5, True), (0.5, False)], [0.5], [0.5]),  # equal scores share a block
        ([(0.1, True), (0.5, True), (0.9, True)], [0.9], [1.0]),
        ([(0.1, False), (0.5, False), (0.9, False)], [0.9], [0.0]),
        ([(0.3, False), (0.5, True), (0.7, False), (0.9, True)], [0.3, 0.7, 0.9], [0.0, 0.5, 1.0]),
        ([(0.3, True)], [0.3], [1.0]),
        ([], [], []),
    ],
)
def test_fit_calibration_pools_adjacent_violators(
    pairs: list[tuple[float, bool]], bounds: list[float], values: list[float]
) -> None:
    table = fit_calibration(pairs)
    assert table.bounds == bounds
    assert table.values == pytest.approx(values)


def test_fitted_table_is_monotone_for_noisy_data() -> None:
    pairs = [(i / 40, (i * 7) % 5 != 0 or i > 30) for i in range(41)]
    table = fit_calibration(pairs)
    mapped = [table.apply(i / 100) for i in range(101)]
    assert mapped == sorted(mapped)
    assert all(0 <= v <= 1 for v in mapped)


def test_fitted_table_makes_a_score_mean_the_observed_share_correct() -> None:
    pairs = [(0.95, True)] * 9 + [(0.95, False)] + [(0.6, True)] * 2 + [(0.6, False)] * 8
    table = fit_calibration(pairs)
    assert table.apply(0.95) == pytest.approx(0.9)
    assert table.apply(0.6) == pytest.approx(0.2)


def test_scores_between_and_beyond_the_blocks_use_the_next_block_or_the_last() -> None:
    table = CalibrationTable(bounds=[0.4, 0.8], values=[0.1, 0.9])
    assert [table.apply(x) for x in (0.0, 0.4, 0.41, 0.8, 1.0)] == [0.1, 0.1, 0.9, 0.9, 0.9]


def test_calibration_table_survives_json_round_trip() -> None:
    table = fit_calibration([(0.2, False), (0.6, True), (0.9, True)])
    assert CalibrationTable.model_validate_json(table.model_dump_json()) == table


@pytest.mark.parametrize(
    "bad",
    [
        {"bounds": [0.5], "values": []},
        {"bounds": [0.8, 0.4], "values": [0.1, 0.9]},
        {"bounds": [0.4, 0.8], "values": [0.9, 0.1]},
        {"bounds": [0.4], "values": [1.5]},
    ],
)
def test_invalid_calibration_tables_are_rejected(bad: dict[str, list[float]]) -> None:
    with pytest.raises(ValidationError):
        CalibrationTable(**bad)


@pytest.mark.parametrize("agree", [0.0, 0.5, 0.95])
def test_any_disagreement_between_the_passes_blocks_auto_accept(agree: float) -> None:
    assert line_confidence(signals(passes_agree=agree)) < GATE
    assert line_confidence(signals(passes_agree=1.0)) >= GATE


@pytest.mark.parametrize("weak", [{"all_verified": False}, {"passes_agree": 0.8}])
def test_a_fitted_table_cannot_lift_a_capped_line_over_the_gate(weak: dict[str, object]) -> None:
    lifts_everything = CalibrationTable(bounds=[0.0, 0.5], values=[0.99, 1.0])
    assert line_confidence(signals(**weak), lifts_everything) <= 0.6 < GATE
