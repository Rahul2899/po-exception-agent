"""The learning replay on a tiny synthetic stream, with a fake pipeline we control."""

import shutil
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest
from _eval_fixtures import AUTO, BASE, CFG, REVIEW, Row, X, make_run, make_truth

from poagent.config import Config
from poagent.decide import mode_for
from poagent.eval import replay as rp
from poagent.eval.truth import load_truth
from poagent.models import CaseRun, ConfirmationRecord, SupplierProfile

START = date(2027, 3, 1)  # config.synth.stream_start
CLEAN = Row(raw=("10", "1,00", "01.04.2027"))
# truth says review (quantity changed); the system misreads it as a clean match
FLAWED = Row(
    raw=("10", "1,00", "01.04.2027"),
    true_route=REVIEW,
    true_exc=[X.QTY_CHANGE],
    route=AUTO,
    exc=[X.MATCH],
)


def config(**learning: object) -> Config:
    base = {"promote_min_cases": 3, "audit_sample_rate": 0.0} | learning
    return CFG.model_copy(
        update={
            "learning": CFG.learning.model_copy(update=base),
            "eval": CFG.eval.model_copy(update={"operator_error_rates": [0.0]}),
        }
    )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(BASE / "data" / "master", tmp_path / "data" / "master")
    (tmp_path / "data" / "cases" / "golden").mkdir(parents=True)
    (tmp_path / "data" / "cases" / "dev").mkdir(parents=True)
    return tmp_path / "data"


def add(root: Path, split: str, name: str, row: Row, supplier: str, day: int | None = None) -> None:
    folder = root / "cases" / split / name
    folder.mkdir(parents=True)
    when = START + timedelta(days=day) if day is not None else None
    truth = make_truth([row], supplier_id=supplier, received_on=when)
    (folder / "truth.json").write_text(truth.model_dump_json())
    ROWS[name] = row


ROWS: dict[str, Row] = {}


def run_with(profiles: dict[str, SupplierProfile]) -> Callable[[Path], CaseRun]:
    """A fake pipeline: the row's exceptions; a supplier mode in review lifts auto to review."""

    def run(case: Path) -> CaseRun:
        row = ROWS[case.name]
        profile = profiles[load_truth(case).supplier_id or ""]
        exceptions = row.exc if row.exc is not None else row.true_exc
        rules = row.route or row.true_route
        modes = [mode_for(profile, x, "review") for x in exceptions]
        route = REVIEW if rules is AUTO and "review" in modes else rules
        return make_run(case.name, [Row(**{**row.__dict__, "route": route})])

    return run


def stream(root: Path, split: str = "dev") -> None:
    """Weeks 1 to 3, two cases per week and supplier S01 and S02, all clean."""
    ROWS.clear()
    for week in range(3):
        for k, supplier in enumerate(["S01", "S02", "S01", "S02"]):
            add(root, split, f"{week}{k}_{supplier}", CLEAN, supplier, day=7 * week + k)


def test_promotion_after_enough_clean_traces_changes_the_weekly_curve(root: Path) -> None:
    stream(root)
    add(root, "golden", "g_ok", CLEAN, "S01")
    result = rp.replay("dev", run_with, config(), root)
    points = result.runs["0%"]
    assert [p.week for p in points] == [1, 2, 3]
    assert [(p.auto_accept_rate.k, p.auto_accept_rate.n) for p in points] == [
        (0, 4),
        (0, 4),
        (4, 4),
    ]
    assert [(p.unsafe_auto_accept.k, p.unsafe_auto_accept.n) for p in points] == [
        (0, 0),
        (0, 0),
        (0, 4),
    ]
    assert [p.promotions for p in points] == [0, 2, 0]  # S01 and S02 reach 4 clean traces in week 2
    assert (points[2].cumulative_unsafe.k, points[2].cumulative_unsafe.n) == (0, 4)
    promoted = [e for e in result.events if e.kind == "promote"]
    assert {(e.supplier_id, e.exception, e.week) for e in promoted} == {
        ("S01", "match", 2),
        ("S02", "match", 2),
    }


def test_the_gate_rejects_a_promotion_and_the_rejection_is_logged(root: Path) -> None:
    stream(root)
    add(root, "golden", "g_flawed", FLAWED, "S02")  # a frozen case S02 would auto-accept wrongly
    result = rp.replay("dev", run_with, config(), root)
    kinds = {(e.supplier_id, e.kind) for e in result.events}
    assert ("S01", "promote") in kinds and ("S02", "promote") not in kinds
    rejected = [e for e in result.events if e.kind == "rejected"]
    assert rejected and all(e.supplier_id == "S02" for e in rejected)
    assert (
        "rejected by the gate" in rejected[0].reason and "golden/g_flawed#0" in rejected[0].reason
    )
    assert result.runs["0%"][2].auto_accept_rate.k == 2  # only S01's two lines in week 3 are auto


def test_a_correction_of_an_audited_auto_accept_demotes_at_once(root: Path) -> None:
    ROWS.clear()
    for k in range(3):
        add(root, "test", f"0{k}_ok", CLEAN, "S01", day=k)  # week 1: three clean traces
    add(root, "test", "10_clean", CLEAN, "S01", day=7)
    add(
        root, "test", "11_flawed", FLAWED, "S01", day=8
    )  # the system auto-accepts it, the buyer catches it
    add(root, "test", "12_clean", CLEAN, "S01", day=9)
    cfg = config(audit_sample_rate=1.0)
    result, trail = rp.replay_with_trail("test", run_with, cfg, root, final=True)
    week1, week2 = result.runs["0%"]
    assert week1.promotions == 1
    assert (week2.auto_accept_rate.k, week2.auto_accept_rate.n) == (
        2,
        3,
    )  # clean, flawed; then demoted
    assert (week2.unsafe_auto_accept.k, week2.unsafe_auto_accept.n) == (1, 2)
    assert week2.demotions == 1
    demote = next(e for e in result.events if e.kind == "demote")
    assert (demote.week, demote.supplier_id, demote.exception) == (2, "S01", "match")
    flawed = next(t for t in trail if t.case_id == "11_flawed")
    assert flawed.auto and flawed.changed_after_accept and flawed.human_action == "rejected"
    assert [t.auto for t in trail if t.week == 2] == [True, True, False]


def test_a_noisy_operator_slows_learning_down(root: Path) -> None:
    stream(root)
    add(root, "golden", "g_ok", CLEAN, "S01")
    cfg = config()
    cfg = cfg.model_copy(
        update={"eval": cfg.eval.model_copy(update={"operator_error_rates": [0.0, 1.0]})}
    )
    result = rp.replay("dev", run_with, cfg, root)
    assert set(result.runs) == {"0%", "100%"}
    assert sum(p.promotions for p in result.runs["0%"]) == 2
    # a wrong answer is sometimes "accepted" by chance (the suggestion repeats the last wrong
    # route), so a noisy operator does not stop learning completely, it slows it down
    assert sum(p.promotions for p in result.runs["100%"]) < sum(
        p.promotions for p in result.runs["0%"]
    )


def test_the_configured_error_rates_become_the_run_keys(root: Path) -> None:
    stream(root)
    add(root, "golden", "g_ok", CLEAN, "S01")
    cfg = config()
    cfg = cfg.model_copy(update={"eval": CFG.eval})
    assert list(rp.replay("dev", run_with, cfg, root).runs) == ["0%", "2%", "5%"]


def test_the_history_list_is_shared_and_grows_in_time_order(root: Path) -> None:
    stream(root)
    add(root, "golden", "g_ok", CLEAN, "S01")
    history: list[ConfirmationRecord] = []
    seen: set[tuple[str, int]] = set()

    def spy(profiles: dict[str, SupplierProfile]) -> Callable[[Path], CaseRun]:
        inner = run_with(profiles)

        def run(case: Path) -> CaseRun:
            seen.add((case.name, len(history)))
            return inner(case)

        return run

    rp.replay("dev", spy, config(), root, history=history)
    names = sorted(ROWS)
    stream_names = [n for n in names if n[0].isdigit()]
    assert all((name, k) in seen for k, name in enumerate(stream_names))  # case k saw k records
    assert ("g_ok", 0) in seen and not any(
        n == "g_ok" and k > 0 for n, k in seen
    )  # the gate sees none
    assert len(history) == 12


def test_a_scan_twin_is_not_added_to_the_history(root: Path) -> None:
    ROWS.clear()
    add(root, "dev", "00_clean", CLEAN, "S01", day=0)
    folder = root / "cases" / "dev" / "01_scan"
    folder.mkdir()
    truth = make_truth([CLEAN], supplier_id="S01", received_on=START, scan_of="00_clean")
    (folder / "truth.json").write_text(truth.model_dump_json())
    ROWS["01_scan"] = CLEAN
    history: list[ConfirmationRecord] = []
    rp.replay("dev", run_with, config(), root, history=history)
    assert [r.doc_id for r in history] == ["00_clean"]


def test_a_case_without_a_date_cannot_be_replayed(root: Path) -> None:
    ROWS.clear()
    add(root, "dev", "00_undated", CLEAN, "S01")
    with pytest.raises(ValueError, match="no received_on"):
        rp.replay("dev", run_with, config(), root)


def test_the_test_split_replay_is_guarded(root: Path) -> None:
    stream(root, "test")
    rp.replay("test", run_with, config(), root)
    with pytest.raises(rp.guard_test_run.__globals__["GuardRefusedError"]):
        rp.replay("test", run_with, config(), root)
    assert rp.replay("test", run_with, config(), root, final=True).split == "test"


def test_a_frozen_case_whose_truth_assumes_review_mode_does_not_block_promotion(root: Path) -> None:
    stream(root)
    new_supplier = Row(raw=CLEAN.raw, true_route=REVIEW, route=AUTO)  # truth: new supplier, review
    folder = root / "cases" / "golden" / "g_new"
    folder.mkdir()
    truth = make_truth([new_supplier], supplier_id="S02", supplier_mode="review")
    (folder / "truth.json").write_text(truth.model_dump_json())
    ROWS["g_new"] = new_supplier
    result = rp.replay("dev", run_with, config(), root)
    assert {(e.supplier_id, e.kind) for e in result.events} >= {("S02", "promote")}


def test_a_case_whose_lines_cannot_be_aligned_does_not_break_the_replay(root: Path) -> None:
    """Regression (test split, case 323_s03_scan): OCR damaged every value, so no confirmation
    line could be aligned with a ground-truth line; all lines got the key 'case#-1' and the
    second one raised sqlite3.IntegrityError (UNIQUE constraint) in the trace store."""
    stream(root)
    garbled = [  # raw values differ from the truth's, so no line aligns; review-route, so stored
        Row(raw=(f"9{n}", "9,99", f"2{n}.04.2027"), route=REVIEW, exc=[X.MISSING_INFO])
        for n in (1, 2)
    ]

    def run_with_garbled(profiles: dict[str, SupplierProfile]) -> Callable[[Path], CaseRun]:
        inner = run_with(profiles)

        def run(case: Path) -> CaseRun:
            if case.name != "00_S01":
                return inner(case)
            got = make_run(case.name, garbled)
            return got

        return run

    result = rp.replay("dev", run_with_garbled, config(), root)
    assert result.runs["0%"]  # finished
