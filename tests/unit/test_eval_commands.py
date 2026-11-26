"""The lane D CLI commands, with a fake `poagent.pipeline` module (lane B is not needed)."""

import json
import shutil
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from _eval_fixtures import BASE
from _eval_tree import CLEAN, ROWS, WRONG, add_case, fake_run, make_tree

from poagent.confidence import CalibrationTable
from poagent.config import load_config
from poagent.eval import commands as cmd
from poagent.eval.compare import Compared
from poagent.eval.run import GuardRefusedError
from poagent.results import EvalResult, HealthResult, ModelRow, ReplayResult


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A temp project folder with config.yaml, a tiny data tree and a fake pipeline module."""
    shutil.copy(BASE / "config.yaml", tmp_path / "config.yaml")
    root = make_tree(tmp_path)
    for k in range(4):
        add_case(root, "dev", f"{k}0_ok", CLEAN, "S01", day=7 * k)
    add_case(root, "dev", "50_bad", WRONG, "S02", day=30)
    add_case(root, "test", "00_t", CLEAN, "S01", day=1)
    seen = SimpleNamespace(contexts=[], runs=0)

    def build_context(cfg, *, profiles=None, calibration=None, history=None, **_):
        ctx = SimpleNamespace(
            profiles=profiles, calibration=calibration, history=history, client=None, cfg=cfg
        )
        ctx.model_copy = lambda update: SimpleNamespace(**{**vars(ctx), **update})  # type: ignore[attr-defined]
        seen.contexts.append(ctx)
        return ctx

    def run_case_dir(case: Path, ctx: object, root: Path = Path("data")):
        seen.runs += 1
        return fake_run(case)

    module = ModuleType("poagent.pipeline")
    module.build_context, module.run_case_dir = build_context, run_case_dir  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "poagent.pipeline", module)
    monkeypatch.chdir(tmp_path)
    return SimpleNamespace(root=tmp_path, seen=seen, reports=tmp_path / "reports")


def test_cmd_eval_writes_json_charts_and_report_with_static_profiles(
    project: SimpleNamespace,
) -> None:
    cmd.cmd_eval("dev")
    result = EvalResult.model_validate_json((project.reports / "eval_dev.json").read_text())
    assert (result.n_docs, result.n_lines) == (5, 5)
    assert (result.unsafe_auto_accept.k, result.unsafe_auto_accept.n) == (1, 5)
    assert (project.reports / "eval_report.md").exists()
    assert (project.reports / "charts" / "risk_coverage.png").exists()
    profiles = project.seen.contexts[0].profiles  # every supplier in mode auto
    assert len(profiles) == 12 and all(set(p.mode.values()) == {"auto"} for p in profiles.values())


def test_cmd_replay_writes_replay_health_and_trail_and_refreshes_the_report(
    project: SimpleNamespace,
) -> None:
    cmd.cmd_eval("dev")
    cmd.cmd_replay("dev")
    replay = ReplayResult.model_validate_json((project.reports / "replay_dev.json").read_text())
    assert list(replay.runs) == ["0%", "2%", "5%"] and len(replay.runs["0%"]) == 5
    assert HealthResult.model_validate_json((project.reports / "health_dev.json").read_text()).weeks
    assert (project.reports / "trail_dev.json").exists()
    assert "## Learning replay" in (project.reports / "eval_report.md").read_text()
    histories = [len(c.history) for c in project.seen.contexts if c.history is not None]
    assert max(histories) >= 4  # the shared history list grew while the stream ran


def test_cmd_health_reuses_the_saved_trail_without_running_the_pipeline(
    project: SimpleNamespace,
) -> None:
    cmd.cmd_replay("dev")
    runs = project.seen.runs
    (project.reports / "health_dev.json").unlink()
    cmd.cmd_health("dev")
    assert project.seen.runs == runs and (project.reports / "health_dev.json").exists()


def test_cmd_health_without_a_trail_runs_the_replay(project: SimpleNamespace) -> None:
    cmd.cmd_health("dev")
    assert project.seen.runs > 0 and (project.reports / "health_dev.json").exists()
    assert not (project.reports / "replay_dev.json").exists()


def test_cmd_compare_without_a_key_writes_the_baseline_and_not_run_rows(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cmd, "make_client", lambda cfg: None)
    cmd.cmd_eval("dev")
    cmd.cmd_compare("dev", ["a/x", "b/y"])
    rows = [
        ModelRow.model_validate(r)
        for r in json.loads((project.reports / "model" / "compare_dev.json").read_text())
    ]
    assert [(r.model, r.status, r.reason) for r in rows] == [
        ("rule-baseline (offline, one pass)", "measured", ""),
        ("a/x (single pass)", "not_run", "no API key"),
        ("b/y (single pass)", "not_run", "no API key"),
    ]
    result = EvalResult.model_validate_json((project.reports / "eval_dev.json").read_text())
    assert result.model_comparison == rows
    assert "not run: no API key" in (project.reports / "eval_report.md").read_text()


def test_cmd_compare_measures_single_and_two_pass_rows_next_to_the_baseline(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cmd, "make_client", lambda cfg: object())
    cmd.cmd_compare("dev", ["a/x", "a/x+b/y"])  # no saved eval yet: the baseline is evaluated
    rows = [
        ModelRow.model_validate(r)
        for r in json.loads((project.reports / "model" / "compare_dev.json").read_text())
    ]
    assert [(r.model, r.status) for r in rows] == [
        ("rule-baseline (offline, one pass)", "measured"),
        ("a/x (single pass)", "measured"),
        ("a/x + b/y (two-pass)", "measured"),
    ]
    saved = EvalResult.model_validate_json((project.reports / "eval_dev.json").read_text())
    assert saved.extractor == "rule-baseline" and saved.model_comparison == rows


def test_cmd_eval_with_a_mode_writes_only_under_reports_model(project: SimpleNamespace) -> None:
    cmd.cmd_eval("dev", mode="cached")
    out = project.reports / "model" / "dev"
    result = EvalResult.model_validate_json((out / "eval_dev.json").read_text())
    assert result.n_docs == 5 and (out / "eval_report.md").exists()
    assert not (project.reports / "eval_dev.json").exists()
    assert project.seen.contexts[0].calibration.bounds == []  # the rule extractor's fit is not used


def test_cmd_eval_with_a_mode_refuses_the_test_split(project: SimpleNamespace) -> None:
    with pytest.raises(ValueError, match="not enabled"):
        cmd.cmd_eval("test", mode="cached")
    assert not (project.reports / "test_runs.log").exists()


def test_a_case_without_a_date_runs_and_adds_no_history(project: SimpleNamespace) -> None:
    add_case(project.root / "data", "golden", "g1", CLEAN, "S01")  # no received_on, like golden
    run = cmd._static_run(load_config(), project.root / "data")
    assert run(project.root / "data" / "cases" / "golden" / "g1").case_id == "g1"


def test_cmd_calibrate_fits_on_raw_scores_of_dev_only(project: SimpleNamespace) -> None:
    cmd.cmd_calibrate()
    table = CalibrationTable.model_validate_json((project.reports / "calibration.json").read_text())
    assert table.bounds and table.values == sorted(table.values)
    assert isinstance(project.seen.contexts[0].calibration, CalibrationTable)
    assert project.seen.contexts[0].calibration.bounds == []  # identity: raw scores, not calibrated


def test_the_test_split_goes_through_the_guard(project: SimpleNamespace) -> None:
    cmd.cmd_eval("test")
    with pytest.raises(GuardRefusedError):
        cmd.cmd_eval("test")
    cmd.cmd_eval("test", final=True)
    assert len((project.reports / "test_runs.log").read_text().splitlines()) == 2
    assert ROWS  # the fake tree stayed in use


def test_a_model_calibration_is_kept_apart_and_used_by_the_model_eval(
    project: SimpleNamespace,
) -> None:
    cmd.cmd_calibrate(mode="cached")
    saved = project.reports / "model" / "calibration.json"
    table = CalibrationTable.model_validate_json(saved.read_text())
    assert table.bounds and not (project.reports / "calibration.json").exists()
    project.seen.contexts.clear()
    cmd.cmd_eval("dev", mode="cached")
    assert project.seen.contexts[0].calibration == table


def test_cmd_compare_scores_the_rule_baseline_on_the_documents_the_models_share(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cmd, "make_client", lambda cfg: object())
    shared = [project.root / "data" / "cases" / "dev" / name for name in ("00_ok", "10_ok")]
    row = ModelRow(model="a/x (single pass)", status="measured", reason="")
    monkeypatch.setattr(cmd, "compare_models", lambda *a: Compared([row], shared))
    cmd.cmd_eval("dev")
    cmd.cmd_compare("dev", ["a/x"])
    rows = EvalResult.model_validate_json((project.reports / "eval_dev.json").read_text())
    rule = rows.model_comparison[0]
    assert rows.n_docs == 5  # the headline evaluation still covers every document
    assert rule.field_accuracy is not None and rule.field_accuracy.n == 2 * 5
    assert rule.reason.startswith("the same 2 documents")
    assert rows.model_comparison[1:] == [row]


def test_cmd_compare_on_golden_stays_under_reports_model(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cmd, "make_client", lambda cfg: object())
    add_case(project.root / "data", "golden", "g1", CLEAN, "S01")
    cmd.cmd_compare("golden", ["a/x"])
    assert (project.reports / "model" / "compare_golden.json").exists()
    assert not (project.reports / "eval_golden.json").exists()
    assert not (project.reports / "compare_golden.json").exists()
