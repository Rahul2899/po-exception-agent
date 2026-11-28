"""evaluate on the golden set with a fake pipeline built from truth, the guard, the scan twins."""

import shutil
import subprocess
from pathlib import Path

import pytest
from _eval_fixtures import AUTO, BASE, CFG, REVIEW, Row, X, make_run, make_truth
from _golden_fake import ROOT, auto_accept_everything, perfect_run

from poagent.eval import run as ev
from poagent.eval.truth import load_truth
from poagent.models import CaseRun
from poagent.synth.master import load_master

GOLDEN = ev.case_dirs("golden", ROOT)
TRUTHS = [load_truth(c) for c in GOLDEN]
N_LINES = sum(len(t.lines) for t in TRUTHS)
FOUND = [t for t in TRUTHS if t.po_found]
N_AUTO = sum(line.route is AUTO for t in FOUND for line in t.lines)


@pytest.fixture(scope="module")
def perfect() -> ev.EvalResult:
    return ev.evaluate("golden", perfect_run, CFG, ROOT)


def test_a_perfect_pipeline_scores_perfectly_with_the_right_counts(perfect: ev.EvalResult) -> None:
    assert (perfect.n_docs, perfect.n_lines) == (20, N_LINES)
    assert (perfect.route_accuracy.k, perfect.route_accuracy.n) == (N_LINES, N_LINES)
    unsafe = perfect.unsafe_auto_accept
    assert (unsafe.k, unsafe.n) == (0, N_AUTO)
    assert unsafe.high == pytest.approx(
        3.8416 / (N_AUTO + 3.8416), abs=1e-3
    )  # 0 errors: z^2 / (n + z^2)
    assert perfect.value_weighted_unsafe == 0.0 and perfect.worst_miss is None
    assert perfect.failures == []


def test_a_perfect_pipeline_reads_every_field_right(perfect: ev.EvalResult) -> None:
    for name, iv in perfect.field_accuracy.items():
        assert iv.n > 0 and iv.k == iv.n, name
    assert perfect.field_accuracy["po_number"].n == 20


def test_the_confusion_matrix_of_a_perfect_run_is_diagonal(perfect: ev.EvalResult) -> None:
    for true, row in perfect.confusion.items():
        assert all(count == 0 for pred, count in row.items() if pred != true)
    assert sum(sum(row.values()) for row in perfect.confusion.values()) == N_LINES
    assert perfect.confusion["auto_accept"]["auto_accept"] == sum(
        line.route is AUTO for t in TRUTHS for line in t.lines
    )


def test_detection_of_a_perfect_run(perfect: ev.EvalResult) -> None:
    for stat in perfect.exception_stats:
        # "PO not identified" (g10) carries no exception tag in the decision: one honest miss
        expected_fn = 1 if stat.exception == "unmatched_line" else 0
        assert (stat.fp, stat.fn) == (0, expected_fn), stat.exception
    assert {s.exception for s in perfect.exception_stats} >= {
        "price_change",
        "date_shift",
        "qty_change",
    }


def test_injection_cases_have_no_effect_on_a_perfect_run(perfect: ev.EvalResult) -> None:
    n = sum(t.injection for t in TRUTHS)
    assert n > 0 and perfect.injection_no_effect is not None
    assert (perfect.injection_no_effect.k, perfect.injection_no_effect.n) == (n, n)


def test_targets_never_round_a_small_sample_up_to_met(perfect: ev.EvalResult) -> None:
    by_name = {t.name: t for t in perfect.targets}
    unsafe = by_name["unsafe auto-accept rate"]
    assert unsafe.outcome == "point_estimate_met_not_proven"  # 0 of ~90 is not proof of <= 1%
    assert by_name["injection cases with no effect"].outcome == "point_estimate_met_not_proven"
    assert "extraction accuracy: quantity" in by_name
    assert len(perfect.targets) == 1 + 1 + 1 + 6 + 5 + 2  # incl. per-document and wrong-value


def test_baselines_are_present_with_counts(perfect: ev.EvalResult) -> None:
    names = [b.name for b in perfect.baselines]
    assert len(names) == 5 and "same as full" in names[1]
    naive = perfect.baselines[-1]
    assert naive.auto_accept_rate.n == N_LINES
    full = perfect.baselines[0]
    assert (full.unsafe_auto_accept.k, full.unsafe_auto_accept.n) == (0, N_AUTO)


def test_risk_coverage_covers_the_configured_threshold(perfect: ev.EvalResult) -> None:
    thresholds = {p.threshold for p in perfect.risk_coverage}
    assert (
        CFG.routing.auto_accept_min_confidence in thresholds
        and 0.0 in thresholds
        and 1.0 in thresholds
    )
    at_zero = perfect.risk_coverage[0]
    assert at_zero.n_auto >= N_AUTO


def test_a_deliberately_wrong_pipeline_is_flagged() -> None:
    result = ev.evaluate("golden", auto_accept_everything, CFG, ROOT)
    # cases whose truth assumes a supplier in review mode are re-decided in that mode by
    # decide.py, so their lines leave the auto-accepted set
    auto_mode = [t for t in FOUND if t.supplier_mode == "auto"]
    wrong = sum(line.route is not AUTO for t in auto_mode for line in t.lines)
    total = sum(len(t.lines) for t in auto_mode)
    assert (result.unsafe_auto_accept.k, result.unsafe_auto_accept.n) == (wrong, total)
    assert result.unsafe_auto_accept.rate > 0.3
    unsafe = next(t for t in result.targets if t.name == "unsafe auto-accept rate")
    assert unsafe.outcome == "missed"
    assert result.worst_miss is not None and "auto-accepted" in result.worst_miss
    assert result.failures[0].reason.startswith("auto-accepted but true route")
    assert result.route_accuracy.k < result.n_lines


# ---- static profiles, prompt version, guard -------------------------------------------------


def test_static_profiles_put_every_supplier_in_auto_with_unknown_locale() -> None:
    profiles = ev.static_profiles(load_master(ROOT), CFG)
    assert len(profiles) == 12
    for profile in profiles.values():
        assert profile.date_locale is None and profile.kw_weekday == CFG.dates.kw_default_weekday
        assert set(profile.mode) == set(X) and set(profile.mode.values()) == {"auto"}


@pytest.fixture
def tmp_root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    shutil.copytree(BASE / "data" / "master", root / "master")
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "extract.md").write_text("version: 7\nrest of the prompt\n")
    return root


def add_case(root: Path, split: str, name: str, rows: list[Row], **kw: object) -> None:
    folder = root / "cases" / split / name
    folder.mkdir(parents=True)
    (folder / "truth.json").write_text(make_truth(rows, **kw).model_dump_json())


def test_prompt_version_comes_from_the_prompt_file_or_is_rule(tmp_root: Path) -> None:
    assert ev.prompt_version(CFG, tmp_root) == "rule"
    live = CFG.model_copy(update={"extractor": CFG.extractor.model_copy(update={"mode": "live"})})
    assert ev.prompt_version(live, tmp_root) == "version: 7"


def test_the_second_test_run_for_the_same_prompt_version_is_refused(tmp_root: Path) -> None:
    log = tmp_root.parent / "reports" / "test_runs.log"
    ev.guard_test_run("eval", CFG, tmp_root, final=False)
    first = log.read_text().strip().split("\t")
    assert len(first) == 4 and first[2:] == ["eval", "rule"]
    with pytest.raises(ev.GuardRefusedError, match="already used"):
        ev.guard_test_run("eval", CFG, tmp_root, final=False)
    assert len(log.read_text().splitlines()) == 1  # a refused run is not logged


def test_final_allows_another_run_and_logs_it(tmp_root: Path) -> None:
    ev.guard_test_run("eval", CFG, tmp_root, final=False)
    ev.guard_test_run("eval", CFG, tmp_root, final=True)
    assert len((tmp_root.parent / "reports" / "test_runs.log").read_text().splitlines()) == 2


def test_replay_and_eval_are_guarded_separately_and_a_new_prompt_version_is_allowed(
    tmp_root: Path,
) -> None:
    ev.guard_test_run("eval", CFG, tmp_root, final=False)
    ev.guard_test_run("replay", CFG, tmp_root, final=False)
    live = CFG.model_copy(update={"extractor": CFG.extractor.model_copy(update={"mode": "live"})})
    ev.guard_test_run("eval", live, tmp_root, final=False)
    with pytest.raises(ev.GuardRefusedError):
        ev.guard_test_run("replay", CFG, tmp_root, final=False)


def test_evaluate_applies_the_guard_only_to_the_test_split(tmp_root: Path) -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    for split in ("dev", "test"):
        add_case(tmp_root, split, "c1", [row])
    fake = lambda case: make_run(case.name, [row])  # noqa: E731
    ev.evaluate("dev", fake, CFG, tmp_root)
    ev.evaluate("dev", fake, CFG, tmp_root)  # dev can be run as often as you like
    ev.evaluate("test", fake, CFG, tmp_root)
    with pytest.raises(ev.GuardRefusedError):
        ev.evaluate("test", fake, CFG, tmp_root)
    assert ev.evaluate("test", fake, CFG, tmp_root, final=True).n_docs == 1


# ---- scan comparison -----------------------------------------------------------------------


def test_scan_comparison_on_twins(tmp_root: Path) -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    add_case(tmp_root, "dev", "001_clean", [row])
    add_case(tmp_root, "dev", "002_scan", [row], scan_of="001_clean")
    add_case(tmp_root, "dev", "003_other", [row])
    misread = Row(raw=row.raw, pred=(row.true[0] + 1, row.true[1], row.true[2]), route=REVIEW)

    def fake(case: Path) -> CaseRun:
        if case.name == "002_scan":
            run = make_run(case.name, [misread])
            return run
        return make_run(case.name, [row])

    scan = ev.evaluate("dev", fake, CFG, tmp_root).scan_comparison
    assert scan is not None and scan.n_pairs == 1 and scan.ocr_engine == "rapidocr"
    assert (scan.clean_field_accuracy.k, scan.clean_field_accuracy.n) == (5, 5)
    assert (scan.scan_field_accuracy.k, scan.scan_field_accuracy.n) == (4, 5)  # quantity misread
    assert (scan.clean_route_accuracy.k, scan.scan_route_accuracy.k) == (1, 0)
    assert (scan.scan_unsafe_auto_accept.k, scan.scan_unsafe_auto_accept.n) == (0, 0)
    assert (scan.scan_sent_to_human.k, scan.scan_sent_to_human.n) == (1, 1)


def test_no_twins_means_no_scan_comparison(tmp_root: Path) -> None:
    row = Row(raw=("10", "1,00", "01.04.2027"))
    add_case(tmp_root, "dev", "001", [row])
    assert (
        ev.evaluate("dev", lambda c: make_run(c.name, [row]), CFG, tmp_root).scan_comparison is None
    )


def test_the_log_marks_a_run_from_uncommitted_code(tmp_path: Path) -> None:
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    (tmp_path / "f.txt").write_text("a")
    for args in (["init", "-q"], ["add", "f.txt"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *args], cwd=tmp_path, check=True)
    assert not ev._git_commit(tmp_path).endswith("-dirty")
    (tmp_path / "f.txt").write_text("b")
    assert ev._git_commit(tmp_path).endswith("-dirty")


def test_a_case_whose_truth_assumes_review_mode_is_decided_in_review_mode() -> None:
    review = [c for c, t in zip(GOLDEN, TRUTHS, strict=True) if t.supplier_mode == "review"]
    assert review  # g17: a supplier the system has never seen
    result = ev.evaluate("golden", auto_accept_everything, CFG, ROOT, cases=review)
    assert result.auto_accept_rate.k == 0
    assert result.route_accuracy.k == result.route_accuracy.n
