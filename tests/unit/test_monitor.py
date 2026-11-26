"""Stage 12: the weekly numbers, each alert rule, and detection of the injected layout change."""

from typing import Any

import pytest
from _eval_fixtures import CFG

from poagent.monitor import TrailLine, health, layout_change_seq


def ln(seq: int, week: int = 1, supplier: str | None = "S03", **kw: Any) -> TrailLine:
    values: dict[str, Any] = {
        "seq": seq,
        "week": week,
        "case_id": f"c{seq:03d}",
        "supplier_id": supplier,
        "auto": False,
        "human_action": "accepted",
        "seconds": 10.0,
        "confidence": 0.5,
        "read_ok": True,
    }
    return TrailLine(**(values | kw))


def test_weekly_numbers_by_hand() -> None:
    trail = [
        ln(0, auto=True, human_action="edited", changed_after_accept=True, confidence=0.9),
        ln(1, auto=True, human_action="edited", changed_after_accept=True, confidence=0.9),
        ln(2, auto=True, human_action="accepted", confidence=0.9),
        ln(3, auto=True, human_action=None, confidence=0.9),  # nobody looked
        *[ln(4 + i, human_action="accepted", confidence=0.9) for i in range(4)],
        ln(8, human_action="rejected", confidence=0.9, read_ok=False),
        ln(9, human_action="edited", confidence=0.9, read_ok=False),
    ]
    (week,) = health(trail, CFG).weeks
    assert week.auto_accept_rate == pytest.approx(4 / 10)
    assert week.edit_rate == pytest.approx(
        4 / 9
    )  # touched: 9 (one auto line was never seen); edited: 4
    assert week.post_accept_changes == pytest.approx(2 / 4)
    assert week.calibration_gap == pytest.approx((0.9 - 0.8) * 100)  # 8 of 10 read right


def test_weeks_are_reported_in_order() -> None:
    result = health([ln(0, week=3), ln(1, week=1), ln(2, week=2)], CFG)
    assert [w.week for w in result.weeks] == [1, 2, 3]


def week_of(n: int, **kw: Any) -> list[TrailLine]:
    return [ln(i, supplier=None, **kw) for i in range(n)]


def test_rubber_stamping_alert_names_the_fastest_cases() -> None:
    trail = [ln(i, supplier=None, seconds=0.5 + i / 100) for i in range(20)]
    (alert,) = health(trail, CFG).alerts
    assert alert.rule == "rubber_stamp" and alert.supplier_id is None
    assert alert.case_ids == ["c000", "c001", "c002", "c003", "c004"]
    assert "20 of 20 accepted" in alert.text


@pytest.mark.parametrize(
    ("n_lines", "edits", "seconds", "alerts"),
    [
        (20, 1, 1.0, 1),  # 95% accepted is still "near 100%"
        (20, 2, 1.0, 0),  # 90% accepted: people are reading
        (20, 0, 5.0, 0),  # accepted, but not in a hurry
        (19, 0, 1.0, 0),  # below min_cases: too few lines to judge
    ],
)
def test_rubber_stamp_rule(n_lines: int, edits: int, seconds: float, alerts: int) -> None:
    trail = [
        ln(i, supplier=None, seconds=seconds, human_action="edited" if i < edits else "accepted")
        for i in range(n_lines)
    ]
    assert len(health(trail, CFG).alerts) == alerts


def test_calibration_gap_alert_links_the_most_overconfident_wrong_lines() -> None:
    trail = [ln(i, supplier=None, confidence=0.9, read_ok=i >= 4, seconds=30.0) for i in range(20)]
    (alert,) = health(trail, CFG).alerts
    assert alert.rule == "calibration_gap"
    assert "10.0 points" in alert.text
    assert alert.case_ids == ["c000", "c001", "c002", "c003"]


def test_a_well_calibrated_week_raises_nothing() -> None:
    trail = [
        ln(i, supplier=None, confidence=0.8, read_ok=i % 5 != 0, seconds=30.0) for i in range(20)
    ]
    assert health(trail, CFG).alerts == []


def stream(change_at: int = 25, bad: int = 10) -> list[TrailLine]:
    """S03: 25 lines in weeks 1-4 (one edit, the first), then `bad` lines that are all edited."""
    weeks = [1] * 7 + [2] * 6 + [3] * 6 + [4] * 6
    lines = [
        ln(i, week=weeks[i], layout="two_column", human_action="edited" if i == 0 else "accepted")
        for i in range(25)
    ]
    lines += [ln(change_at + i, week=5, layout="table", human_action="edited") for i in range(bad)]
    return lines


def test_an_edit_rate_jump_is_found_on_the_wilson_lower_bound() -> None:
    result = health(stream(), CFG)
    (alert,) = [a for a in result.alerts if a.rule == "edit_rate_jump"]
    # limit = 3 x max(1/25, 0.05) = 15%; Wilson lower bound of 6/20 is 14.5%, of 7/20 is 18.1%
    assert alert.supplier_id == "S03" and alert.week == 5
    assert alert.case_ids == ["c031", "c030", "c029", "c028", "c027"]
    assert "7 of 20 recent lines edited" in alert.text and "18.1% to 56.7%" in alert.text
    assert "above 15.0%" in alert.text and "baseline 1 of 25" in alert.text
    assert result.layout_change_detected_after_cases is None  # an edit alert is not a detection


@pytest.mark.parametrize(
    ("bad", "alerts"),
    [
        (4, 0),  # 4 of 20 = 20%: the old ratio rule fired here; lower bound 8.1% is below 15%
        (6, 0),  # lower bound 14.5%, just below the limit
        (7, 1),  # lower bound 18.1%, above the limit
    ],
)
def test_edit_rate_rule_by_hand_computed_wilson_bounds(bad: int, alerts: int) -> None:
    found = [a for a in health(stream(bad=bad), CFG).alerts if a.rule == "edit_rate_jump"]
    assert len(found) == alerts


def test_one_alert_per_streak_and_a_new_one_after_recovery() -> None:
    lines = stream()
    lines += [ln(35 + i, week=6, layout="table") for i in range(25)]  # recovered
    lines += [ln(60 + i, week=7, layout="table", human_action="edited") for i in range(8)]  # 8/20
    alerts = [a for a in health(lines, CFG).alerts if a.rule == "edit_rate_jump"]
    assert [a.week for a in alerts] == [5, 7]


def test_a_flat_edit_rate_gives_no_alert_and_no_detection() -> None:
    lines = stream(bad=0) + [ln(25 + i, week=5, layout="table") for i in range(10)]
    result = health(lines, CFG)
    assert [a for a in result.alerts if a.rule == "edit_rate_jump"] == []
    assert result.layout_change_detected_after_cases is None


def test_a_supplier_without_enough_baseline_lines_is_not_judged() -> None:
    lines = [ln(i, week=1, layout="two_column") for i in range(10)]
    lines += [ln(10 + i, week=5, layout="table", human_action="edited") for i in range(30)]
    assert health(lines, CFG).alerts == []


def test_a_correction_of_an_auto_accepted_line_is_an_alert_with_its_case() -> None:
    trail = [
        ln(0, week=2, supplier="S01", auto=True, human_action="edited", changed_after_accept=True),
        ln(1, week=2, supplier="S01", auto=True, human_action="accepted"),
    ]
    (alert,) = health(trail, CFG).alerts
    assert (alert.rule, alert.week, alert.supplier_id, alert.case_ids) == (
        "post_accept_change",
        2,
        "S01",
        ["c000"],
    )


def test_layout_change_is_the_first_case_unlike_the_suppliers_last_layout() -> None:
    lines = [
        ln(0, layout=None),  # an email-only case says nothing about the layout
        ln(1, layout="two_column"),
        ln(2, supplier="S05", layout="table"),
        ln(3, layout=None),
        ln(4, layout="two_column"),
        ln(5, layout="table"),
        ln(6, layout="list"),
    ]
    assert layout_change_seq(lines) == ("S03", 5)
    assert layout_change_seq(lines[:5]) is None
