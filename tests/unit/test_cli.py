"""cli.py: thin commands; lane-D commands are imported lazily with a clear message if missing."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from poagent import cli

BASE = Path(__file__).parents[2]
GOLDEN = BASE / "data" / "cases" / "golden"
runner = CliRunner()


def test_run_case_prints_stages_decision_and_the_draft() -> None:
    result = runner.invoke(cli.app, ["run-case", str(GOLDEN / "g01_email_vs_attachment_price")])
    assert result.exit_code == 0, result.output
    for stage in (
        "ingest",
        "extract",
        "verify",
        "normalise",
        "match",
        "decide",
        "confidence",
        "draft",
    ):
        assert stage in result.output
    assert "DOCUMENT ROUTE: ask_supplier" in result.output
    assert "Bestellung 4500000005" in result.output  # the supplier email draft


def test_run_case_supplier_mode_review_never_auto_accepts() -> None:
    args = ["run-case", str(GOLDEN / "g02_german_thousands"), "--supplier-mode", "review"]
    assert "DOCUMENT ROUTE: buyer_review" in runner.invoke(cli.app, args).output
    assert "DOCUMENT ROUTE: buyer_review" in runner.invoke(cli.app, args[:2]).output  # the default
    auto = [*args[:2], "--supplier-mode", "auto"]
    assert "DOCUMENT ROUTE: auto_accept" in runner.invoke(cli.app, auto).output


@pytest.mark.parametrize(
    ("args", "name", "expected"),
    [
        (["eval", "--split", "dev"], "cmd_eval", ("dev", False, None)),
        (["eval", "--split", "test", "--final"], "cmd_eval", ("test", True, None)),
        (["eval", "--split", "dev", "--mode", "cached"], "cmd_eval", ("dev", False, "cached")),
        (["replay", "--split", "dev"], "cmd_replay", ("dev", False)),
        (["replay", "--split", "test", "--final"], "cmd_replay", ("test", True)),
        (["health", "--split", "dev"], "cmd_health", ("dev",)),
        (["calibrate"], "cmd_calibrate", (None,)),
        (["calibrate", "--mode", "cached"], "cmd_calibrate", ("cached",)),
        (
            ["compare-models", "--split", "dev", "--models", "a/x, b/y", "--mode", "live"],
            "cmd_compare",
            ("dev", ["a/x", "b/y"], "live"),
        ),
        (
            ["compare-models", "--split", "dev", "--models", "a/x, b/y"],
            "cmd_compare",
            ("dev", ["a/x", "b/y"], "cached"),
        ),
    ],
)
def test_lane_commands_are_called_with_the_contract_arguments(
    monkeypatch: pytest.MonkeyPatch, args: list[str], name: str, expected: tuple[Any, ...]
) -> None:
    calls: list[tuple[str, tuple[Any, ...]]] = []
    monkeypatch.setattr(
        cli, "_lane", lambda module, fn: lambda *a: calls.append((f"{module}.{fn}", a))
    )
    assert runner.invoke(cli.app, args).exit_code == 0
    assert calls == [(f"poagent.eval.commands.{name}", expected)]


def test_a_missing_lane_module_gives_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> None:
        raise ImportError(f"No module named '{name}'")

    monkeypatch.setattr(cli.importlib, "import_module", missing)
    result = runner.invoke(cli.app, ["eval", "--split", "dev"])
    assert result.exit_code == 2
    assert "poagent.eval.commands.cmd_eval is not available yet" in result.output


def test_record_needs_a_key_and_guards_the_test_split(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(BASE)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("poagent.llm.dotenv_values", lambda _path: {})
    no_key = runner.invoke(cli.app, ["record", "--split", "golden"])
    assert no_key.exit_code == 1 and "OPENROUTER_API_KEY is not set" in no_key.output
    guarded = runner.invoke(cli.app, ["record", "--split", "test"])
    assert guarded.exit_code == 2 and "--final" in guarded.output


def test_export_and_synth_call_the_lane_functions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        cli, "_lane", lambda module, fn: lambda *a: calls.append(f"{module}.{fn}:{len(a)}")
    )
    assert runner.invoke(cli.app, ["synth"]).exit_code == 0
    assert runner.invoke(cli.app, ["export", "--out", str(tmp_path)]).exit_code == 0
    assert calls == ["poagent.synth.generate.generate_all:2", "poagent.eval.export.export_bundle:4"]


def _fake_run(passes: int | None) -> Any:
    """A CaseRun stand-in: passes None means the extract stage was skipped."""
    detail = {} if passes is None else {"passes": passes}
    stage = SimpleNamespace(
        name="extract", status="skipped" if passes is None else "ok", detail=detail
    )
    decision = SimpleNamespace(route=SimpleNamespace(value="buyer_review"))
    return SimpleNamespace(stages=[stage], decision=decision, cost_usd=0.0)


@pytest.mark.parametrize(
    ("passes", "exit_code"),
    [([2, 2, 2, 2], 0), ([2, 1, 0, 0, 2], 1), ([1, 0, 2, 1, 0, 2, 1], 0), ([None] * 4, 0)],
)
def test_record_stops_after_documents_in_a_row_lose_a_pass(
    monkeypatch: pytest.MonkeyPatch, passes: list[int | None], exit_code: int
) -> None:
    runs = iter(_fake_run(p) for p in passes)
    monkeypatch.chdir(BASE)
    monkeypatch.setattr(
        "poagent.eval.run.case_dirs", lambda _s, _r: [Path(f"c{i}") for i in passes]
    )
    monkeypatch.setattr("poagent.pipeline.run_case_dir", lambda *_: next(runs))
    monkeypatch.setattr(
        "poagent.pipeline.build_context",
        lambda *a, **k: SimpleNamespace(model_copy=lambda **_: None),
    )
    monkeypatch.setattr(
        "poagent.llm.OpenRouterClient", lambda *a, **k: SimpleNamespace(api_key=lambda: "k")
    )
    monkeypatch.setattr("poagent.extract.LLMExtractor", lambda *a: None)
    result = runner.invoke(cli.app, ["record", "--split", "dev", "--stop-after", "3"])
    assert result.exit_code == exit_code, result.output
    assert ("Stopped" in result.output) == (exit_code == 1)


@pytest.mark.parametrize(("flags", "first"), [([], "c0"), (["--reverse"], "c2")])
def test_record_reverse_starts_with_the_last_case(
    monkeypatch: pytest.MonkeyPatch, flags: list[str], first: str
) -> None:
    seen: list[str] = []

    def run_case_dir(case: Path, *_: Any) -> Any:
        seen.append(case.name)
        return _fake_run(2)

    monkeypatch.chdir(BASE)
    monkeypatch.setattr(
        "poagent.eval.run.case_dirs", lambda _s, _r: [Path(f"c{i}") for i in range(3)]
    )
    monkeypatch.setattr("poagent.pipeline.run_case_dir", run_case_dir)
    monkeypatch.setattr(
        "poagent.pipeline.build_context",
        lambda *a, **k: SimpleNamespace(model_copy=lambda **_: None),
    )
    monkeypatch.setattr(
        "poagent.llm.OpenRouterClient", lambda *a, **k: SimpleNamespace(api_key=lambda: "k")
    )
    monkeypatch.setattr("poagent.extract.LLMExtractor", lambda *a: None)
    assert runner.invoke(cli.app, ["record", "--split", "dev", *flags]).exit_code == 0
    assert seen[0] == first and len(seen) == 3
