"""write_report from fixtures: files, charts, the numbers shown with counts, the Limits section."""

import re
from pathlib import Path

import pytest
from _eval_fixtures import CFG
from _eval_tree import CLEAN, WRONG, add_case, fake_run, make_tree

from poagent.eval import report as rpt
from poagent.eval.metrics import wilson
from poagent.eval.run import evaluate
from poagent.monitor import TrailLine, health
from poagent.results import (
    EvalResult,
    HealthResult,
    Interval,
    LearnEvent,
    ModelRow,
    ReplayResult,
    ToleranceProposal,
    WeekPoint,
)


@pytest.fixture(scope="module")
def result(tmp_path_factory: pytest.TempPathFactory) -> EvalResult:
    root = make_tree(tmp_path_factory.mktemp("tree"))
    add_case(root, "dev", "c1", CLEAN, "S01")
    add_case(root, "dev", "c2", WRONG, "S02")
    done = evaluate("dev", fake_run, CFG, root)
    rows = [
        ModelRow(model="a/x", status="not_run", reason="no API key"),
        ModelRow(
            model="b/y",
            status="measured",
            reason="",
            field_accuracy=wilson(9, 10),
            cost_usd_per_doc=0.01,
        ),
    ]
    return done.model_copy(update={"model_comparison": rows})


def point(week: int, k: int, n: int) -> WeekPoint:
    return WeekPoint(
        week=week,
        n_lines=10,
        auto_accept_rate=wilson(5, 10),
        unsafe_auto_accept=wilson(k, n),
        cumulative_unsafe=wilson(k, n),
        promotions=1,
        demotions=0,
    )


@pytest.fixture
def replay() -> ReplayResult:
    points = [point(1, 0, 400), point(2, 0, 50), point(3, 5, 50)]  # met, not proven, missed
    events = [
        LearnEvent(
            week=2,
            supplier_id="S02",
            kind="rejected",
            exception="match",
            reason="adds 1 unsafe auto-accept",
        ),
        LearnEvent(week=2, supplier_id="S01", kind="promote", exception="match", reason="ok"),
    ]
    proposal = ToleranceProposal(
        material_id="M001",
        current_pct=0.02,
        proposed_pct=0.03,
        n_accepted_deviations=8,
        gate_passed=False,
        status="rejected_by_gate",
        reason="adds 1 unsafe auto-accept",
    )
    return ReplayResult(
        split="dev", runs={"0%": points, "2%": points}, events=events, proposals=[proposal]
    )


@pytest.fixture
def health_result() -> HealthResult:
    trail = [
        TrailLine(
            seq=i,
            week=1 + i // 5,
            case_id=f"c{i}",
            supplier_id="S03",
            auto=False,
            human_action="accepted",
            seconds=1.0,
            confidence=0.9,
            read_ok=True,
        )
        for i in range(30)
    ]
    return health(trail, CFG)


def test_fmt_always_shows_counts_and_the_interval() -> None:
    assert rpt.fmt(wilson(1, 240)) == "1 of 240 (0.4%, 95% CI 0.1% to 2.3%)"
    assert rpt.fmt(wilson(0, 0)) == "0 of 0 (no data)"
    assert rpt.fmt(None) == "not applicable"


def test_write_report_writes_markdown_charts_and_json(
    result: EvalResult, replay: ReplayResult, health_result: HealthResult, tmp_path: Path
) -> None:
    rpt.write_report(result, replay, health_result, tmp_path, CFG)
    for name in ["eval_report.md", "eval_dev.json", "replay_dev.json", "health_dev.json"]:
        assert (tmp_path / name).stat().st_size > 100, name
    for chart in ["risk_coverage", "calibration", "confusion_matrix", "learning_curve", "health"]:
        png = (tmp_path / "charts" / f"{chart}.png").read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5_000, chart


def test_the_json_dumps_read_back_into_the_same_models(
    result: EvalResult, replay: ReplayResult, health_result: HealthResult, tmp_path: Path
) -> None:
    rpt.write_report(result, replay, health_result, tmp_path, CFG)
    assert EvalResult.model_validate_json((tmp_path / "eval_dev.json").read_text()) == result
    assert ReplayResult.model_validate_json((tmp_path / "replay_dev.json").read_text()) == replay
    assert (
        HealthResult.model_validate_json((tmp_path / "health_dev.json").read_text())
        == health_result
    )


def test_the_report_has_every_required_section(
    result: EvalResult, replay: ReplayResult, health_result: HealthResult, tmp_path: Path
) -> None:
    rpt.write_report(result, replay, health_result, tmp_path, CFG)
    text = (tmp_path / "eval_report.md").read_text()
    for heading in [
        "## Summary",
        "## Targets",
        "## Severity of unsafe auto-accepts",
        "## Baselines and ablations",
        "## Scan comparison",
        "## Risk-coverage",
        "## Per-exception detection",
        "## Route confusion matrix",
        "## Top failures",
        "## Business, cost and latency",
        "## Model comparison",
        "## Learning replay",
        "## Health",
        "## Limits",
    ]:
        assert heading in text, heading
    assert "Worst single miss: c2 line 1" in text
    assert "estimate" in text and "synthetic" in text and "rule-baseline" in text
    assert "not run: no API key" in text
    assert (
        "Rejected proposals:" in text
        and "Tolerance proposals (never applied automatically)" in text
    )


def test_no_rate_is_shown_without_its_counts(result: EvalResult, tmp_path: Path) -> None:
    rpt.write_report(result, None, None, tmp_path, CFG)
    text = (tmp_path / "eval_report.md").read_text()
    summary = text.split("## Summary")[1].split("## Targets")[0]
    rows = [line for line in summary.splitlines() if line.startswith("| ") and "---" not in line][
        1:
    ]
    assert rows
    for row in rows:
        assert re.search(r"\d+ of \d+ \(.*95% CI .* to .*\)|no data|not applicable", row), row


def test_without_replay_or_health_those_files_and_charts_are_skipped(
    result: EvalResult, tmp_path: Path
) -> None:
    rpt.write_report(result, None, None, tmp_path)
    assert (
        not (tmp_path / "replay_dev.json").exists()
        and not (tmp_path / "charts" / "health.png").exists()
    )
    assert "## Learning replay" not in (tmp_path / "eval_report.md").read_text()
    assert (tmp_path / "charts" / "risk_coverage.png").exists()


def test_the_weekly_learning_target_is_judged_on_the_wilson_upper_bound(
    result: EvalResult, replay: ReplayResult, tmp_path: Path
) -> None:
    rpt.write_report(result, replay, None, tmp_path, CFG)
    text = (tmp_path / "eval_report.md").read_text()
    assert "1 met, 1 point estimate only, 1 missed" in text


def test_the_configured_threshold_is_marked_on_the_risk_coverage_chart(
    result: EvalResult, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    notes: list[str] = []
    from matplotlib.axes import Axes

    original = Axes.annotate

    def spy(self: Axes, text: str, *args: object, **kw: object):  # type: ignore[no-untyped-def]
        notes.append(text)
        return original(self, text, *args, **kw)

    monkeypatch.setattr(Axes, "annotate", spy)
    rpt.chart_risk_coverage(result, 0.9, tmp_path / "a.png")
    assert len(notes) == 1 and "configured threshold 0.90" in notes[0]
    rpt.chart_risk_coverage(result, None, tmp_path / "b.png")
    assert len(notes) == 1  # no threshold, no marker


def test_interval_helper_type() -> None:
    assert isinstance(wilson(1, 2), Interval)
