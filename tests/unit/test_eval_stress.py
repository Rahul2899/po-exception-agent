"""Stress test: catch attribution, per-configuration metrics, the variants, and the whole run."""

import shutil
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import typer
from _eval_fixtures import ASK, AUTO, BASE, CFG, REVIEW, Row, X, field_of, make_run, make_truth
from _eval_tree import CLEAN, ROWS, WRONG, add_case, make_tree

from poagent.confidence import CalibrationTable
from poagent.eval import metrics as m
from poagent.eval import stress as s
from poagent.eval.faults import FaultyExtractor
from poagent.eval.stress_commands import cmd_stress, write_stress_chart, write_stress_report
from poagent.eval.stress_schema import StressResult
from poagent.models import RawDocument, Route, SupplierProfile

D = Decimal
DAY_EARLY = date(2027, 3, 30)
AUTO_PROFILES = {"S01": SupplierProfile(supplier_id="S01", mode={x: "auto" for x in X})}


def outcome(
    pred: Route = AUTO, true: Route = AUTO, ok: bool = True, accepted: str = "10", stake: str = "0"
) -> m.LineOutcome:
    base = m.score_case("c", make_run("c", [CLEAN]), make_truth([CLEAN])).outcomes[0]
    return base.model_copy(
        update={
            "pred_route": pred,
            "true_route": true,
            "read_ok": ok,
            "fields": {"quantity": ok},
            "value_accepted": D(accepted),
            "value_at_stake": D(stake),
        }
    )


def line(
    index: int = 0,
    *,
    kinds: tuple[str, ...] = (),
    risk: bool = False,
    evidence_ok: bool = True,
    agreement: float | None = 1.0,
    error: int = 0,
    **kw: Any,
) -> s._Line:
    """A scored line; the keyword arguments left over describe its outcome."""
    return s._Line(
        "c", index, outcome(**kw), frozenset(kinds), risk, evidence_ok, agreement, D(error)
    )


def test_attribution_names_the_first_safeguard_that_stops_each_at_risk_line() -> None:
    full = [
        line(0, risk=True, pred=REVIEW),  # rules also stop it
        line(1, risk=True, pred=REVIEW, evidence_ok=False),
        line(2, risk=True, pred=REVIEW, agreement=0.8),
        line(3, risk=True, pred=REVIEW),  # no safeguard but the gate
        line(4, risk=True),  # slips, value still right
        line(5, risk=True, ok=False, agreement=0.6),  # slips, wrong, passes disagreed
        line(6, pred=REVIEW),  # not at risk: ignored
    ]
    rules_route = {0: REVIEW, 1: AUTO, 2: AUTO, 3: AUTO, 4: AUTO, 5: AUTO, 6: REVIEW}
    rules: dict[s.Key, s._Line] = {("c", i): line(i, pred=rules_route[i]) for i in rules_route}
    first, fired, slipped = s._attribute(full, rules)
    assert dict(first) == {
        "rules": 1,
        "verification": 1,
        "disagreement": 1,
        "confidence gate (other signals)": 1,
        "not caught: value still right": 1,
        "not caught: value wrong": 1,
    }
    assert dict(fired) == {"rules": 1, "verification": 1, "disagreement": 2}
    assert dict(slipped) == {
        "lines": 2,
        "value_wrong": 1,
        "passes_disagreed": 1,
        "value_wrong_and_passes_disagreed": 1,
    }


def test_row_counts_unsafe_wrong_and_caught_lines_with_wilson_intervals() -> None:
    lines = [
        line(0, risk=True, kinds=("swapped",)),  # slips, harmless
        line(1, risk=True, kinds=("swapped",), ok=False, error=5, accepted="50"),
        line(2, true=REVIEW, stake="20", error=20, accepted="30"),  # unsafe route
        line(3, risk=True, kinds=("dropped",), pred=REVIEW),
        line(4, pred=ASK, true=ASK),
    ]
    row = s._row("x", lines, 1.96)
    assert (row.auto_accept_rate.k, row.auto_accept_rate.n) == (3, 5)
    assert (row.unsafe_route.k, row.unsafe_route.n) == (1, 3)
    assert (row.wrong_value.k, row.unsafe_any.k) == (1, 2)
    assert (row.corrupted_caught.k, row.corrupted_caught.n) == (1, 3)
    assert (row.corrupted_wrong.k, row.corrupted_wrong.n) == (1, 3)
    assert [(k, v.k, v.n) for k, v in row.caught_by_kind.items()] == [
        ("digit_misread", 0, 0),
        ("hallucinated", 0, 0),
        ("swapped", 0, 2),
        ("dropped", 1, 1),
    ]
    assert row.value_weighted_unsafe == pytest.approx(25 / 90)
    assert row.worst_miss is not None and "20.00 wrongly accepted" in row.worst_miss
    assert row.unsafe_route.low < row.unsafe_route.rate < row.unsafe_route.high


def test_row_without_any_auto_accept_has_no_data_instead_of_a_division_by_zero() -> None:
    row = s._row("x", [line(0, pred=REVIEW)], 1.96)
    assert row.unsafe_any.n == 0 and row.value_weighted_unsafe == 0.0 and row.worst_miss is None


def case_of(row: Row, *, disagree: bool = False) -> s._Case:
    run = make_run("c", [row])
    other = run.extract.model_copy(deep=True) if run.extract else None
    assert run.extract is not None and other is not None
    if disagree:  # three of the five compared fields differ: agreement 0.4
        other.lines[0].quantity = field_of("99")
        other.lines[0].unit_price = field_of("9,99")
        other.lines[0].delivery_date = field_of("09.09.2027")
    return s._Case("c", run, make_truth([row]), {}, [run.extract, other], [], None)


def route_of(c: s._Case, variant: s.Variant) -> Route:
    run = s._redecide(c, variant, CFG, AUTO_PROFILES, None)
    return run.decision.line_decisions[0].route


def test_each_variant_keeps_exactly_the_safeguards_it_names() -> None:
    unverified = case_of(Row(raw=("10", "1,00", "01.04.2027"), verified=False))
    assert route_of(unverified, s.VARIANTS[s.FULL]) is REVIEW
    assert route_of(unverified, s.VARIANTS[s.NO_GATE]) is REVIEW  # the hard block stays
    assert route_of(unverified, s.VARIANTS[s.NO_EVIDENCE]) is AUTO
    assert route_of(unverified, s.VARIANTS[s.NAIVE]) is AUTO
    split = case_of(CLEAN, disagree=True)
    assert route_of(split, s.VARIANTS[s.FULL]) is REVIEW  # agreement 0.4 lowers confidence to 0.82
    assert route_of(split, s.VARIANTS[s.NO_EVIDENCE]) is REVIEW
    assert route_of(split, s.VARIANTS[s.NO_GATE]) is AUTO
    assert route_of(split, s.VARIANTS[s.SINGLE]) is AUTO  # no second pass, no disagreement
    assert route_of(split, s.VARIANTS[s.NAIVE]) is AUTO


def test_naive_refuses_any_line_with_a_finding_even_when_the_rules_would_allow_it() -> None:
    early = Row(  # an earlier date than requested is allowed by the rules, but it is not a MATCH
        raw=("10", "1,00", "30.03.2027"),
        true=(D(10), D("1.00"), DAY_EARLY),
    )
    c = case_of(early)
    assert route_of(c, s.RULES) is AUTO and route_of(c, s.VARIANTS[s.NAIVE]) is REVIEW


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A tiny data tree, config.yaml and a fake pipeline that triggers the damaged extractor."""
    shutil.copy(BASE / "config.yaml", tmp_path / "config.yaml")
    root = make_tree(tmp_path)
    for k in range(3):
        add_case(root, "dev", f"{k}0_ok", CLEAN, "S01", day=7 * k)
    add_case(root, "dev", "50_bad", WRONG, "S02", day=30)

    class Inner:
        name = "fake"

        def extract(self, doc: RawDocument) -> list[Any]:
            return [make_run(doc.doc_id, [ROWS[doc.doc_id]]).extract]

    class Ctx:
        extractor: Any

        def __init__(self, **kw: Any) -> None:
            self.__dict__.update(kw)

        def model_copy(self, update: dict[str, Any]) -> "Ctx":
            return Ctx(**{**self.__dict__, **update})

    def run_case_dir(case: Path, ctx: Ctx, root: Path = Path("data")) -> Any:
        run = make_run(case.name, [ROWS[case.name]])
        ctx.extractor.extract(run.document)
        return run

    module = ModuleType("poagent.pipeline")
    module.build_context = lambda cfg, *, profiles=None, **_: Ctx(  # type: ignore[attr-defined]
        extractor=Inner(), calibration=None, history=[]
    )
    module.run_case_dir = run_case_dir  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "poagent.pipeline", module)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_stress_run_aggregates_clean_and_fully_damaged_extractions(project: Path) -> None:
    result = s.stress("dev", CFG, project / "data", [0.0, 1.0])
    clean, damaged = result.rates
    assert (result.n_docs, result.extractor, [r.rate for r in result.rates]) == (4, "fake", [0, 1])
    assert [c.config for c in clean.configs] == list(s.VARIANTS)
    assert sum(clean.faults_injected.values()) == 0 and clean.lines_corrupted == 0
    assert clean.reproduction_mismatches == 0 and clean.n_lines == 4
    full = clean.configs[0]
    assert (full.auto_accept_rate.k, full.unsafe_route.k, full.unsafe_route.n) == (4, 1, 4)
    assert sum(damaged.faults_injected.values()) == 4 * 2 * 4  # documents, passes, fields present
    assert (damaged.lines_corrupted, damaged.lines_at_risk) == (4, 4)
    # The fake run ignores the damage and the full system is the real run, so it accepts all four;
    # the re-derivation (which does see the two passes disagree) differs, and the check says so.
    assert damaged.catch_breakdown == {"not caught: value still right": 4}
    assert damaged.reproduction_mismatches == 4
    caught = {c.config: c.corrupted_caught.k for c in damaged.configs}
    assert caught == {s.FULL: 0, s.NO_GATE: 0, s.NO_EVIDENCE: 4, s.SINGLE: 0, s.NAIVE: 0}
    assert StressResult.model_validate_json(result.model_dump_json()) == result


def test_stress_is_repeatable(project: Path) -> None:
    first = s.stress("dev", CFG, project / "data", [0.5])
    assert first == s.stress("dev", CFG, project / "data", [0.5])


def test_report_and_chart_are_written_with_counts_and_limits(project: Path) -> None:
    result = s.stress("dev", CFG, project / "data", [0.0, 1.0])
    write_stress_report(result, project)
    write_stress_chart(result, project / "charts" / "stress_unsafe.png")
    text = (project / "stress_report.md").read_text()
    assert "## Fault rate 100%" in text and "## Reading" in text and "## Limits" in text
    assert "4/4 (100.0%" in text and "95% Wilson" in text
    assert (project / "charts" / "stress_unsafe.png").stat().st_size > 1000


def test_cmd_stress_writes_json_report_and_chart_on_dev(project: Path) -> None:
    cmd_stress("dev")
    reports = project / "reports"
    result = StressResult.model_validate_json((reports / "stress_dev.json").read_text())
    assert [r.rate for r in result.rates] == CFG.eval.stress_rates
    assert (reports / "stress_report.md").exists()
    assert (reports / "charts" / "stress_unsafe.png").exists()


@pytest.mark.parametrize("split", ["test", "golden", "demo"])
def test_cmd_stress_refuses_every_split_but_dev(project: Path, split: str) -> None:
    with pytest.raises(typer.Exit) as stopped:
        cmd_stress(split)
    assert stopped.value.exit_code == 2 and not (project / "reports").exists()


def test_the_damaged_extractor_runs_through_the_real_pipeline_on_the_golden_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from poagent.eval.run import case_dirs, static_profiles
    from poagent.pipeline import build_context, run_case_dir
    from poagent.synth.master import load_master

    monkeypatch.chdir(BASE)
    ctx = build_context(
        CFG,
        profiles=static_profiles(load_master(Path("data")), CFG),
        calibration=CalibrationTable(),
    )
    ctx = ctx.model_copy(update={"extractor": FaultyExtractor(ctx.extractor, 0.5, 1)})
    for case in case_dirs("golden", Path("data")):
        run = run_case_dir(case, ctx, Path("data"))
        assert run.extractor.endswith("+faults@0.5") and run.decision.line_decisions
