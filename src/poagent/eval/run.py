"""Evaluate a split: run every case, score it against truth, build the EvalResult."""

import subprocess
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from poagent.confidence import CalibrationTable
from poagent.config import Config
from poagent.eval import metrics as m
from poagent.eval.baselines import (
    NAIVE,
    NO_VERIFY,
    RULES_ONLY,
    baseline_rows,
    naive_run,
    rederive_run,
)
from poagent.eval.truth import load_truth
from poagent.models import CaseRun, ExceptionType, Route, SupplierProfile
from poagent.results import EvalResult, ExceptionStats, Interval, ScanComparison, TargetCheck
from poagent.synth.master import Master, load_master

PipelineFn = Callable[[Path], CaseRun]  # case dir -> run (injected, so tests need no pipeline)
_THRESHOLD_STEP = 0.05


class GuardRefusedError(RuntimeError):
    """The test split was already run for this prompt version; pass final=True to run it again."""


def static_profiles(master: Master, cfg: Config) -> dict[str, SupplierProfile]:
    """Every supplier in mode auto for every exception, locale unknown (the static evaluation)."""
    modes = {x: "auto" for x in ExceptionType}
    return {
        s.supplier_id: SupplierProfile(
            supplier_id=s.supplier_id, kw_weekday=cfg.dates.kw_default_weekday, mode=modes
        )
        for s in master.suppliers
    }


def case_dirs(split: str, root: Path) -> list[Path]:
    """Case folders of a split, in a stable order."""
    return sorted(p for p in (root / "cases" / split).iterdir() if p.is_dir())


def prompt_version(cfg: Config, root: Path) -> str:
    """'rule' for the rule extractor, else the first line of prompts/extract.md."""
    if cfg.extractor.mode == "rule":
        return "rule"
    return (root.parent / "prompts" / "extract.md").read_text().splitlines()[0].strip()


def _git_commit(where: Path) -> str:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            cwd=where,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    commit = done.stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],  # noqa: S607
        cwd=where,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return f"{commit}-dirty" if dirty else commit


def guard_test_run(kind: str, cfg: Config, root: Path, *, final: bool) -> None:
    """Refuse a second `kind` run (eval or replay) of the test split for one prompt version."""
    log = root.parent / "reports" / "test_runs.log"
    version = prompt_version(cfg, root)
    done = log.read_text().splitlines() if log.exists() else []
    if not final and any(line.split("\t")[2:4] == [kind, version] for line in done):
        raise GuardRefusedError(
            f"the test split was already used for {kind} with prompt version '{version}' "
            f"(see {log}); pass final=True only for the last, reported run"
        )
    log.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    entry = "\t".join([stamp, _git_commit(root.parent), kind, version])
    with log.open("a") as handle:
        handle.write(entry + "\n")


def _targets(
    scores: list[m.CaseScore],
    fields: dict[str, Interval],
    stats: list[ExceptionStats],
    unsafe: Interval,
    cfg: Config,
) -> list[TargetCheck]:
    """Every target of SPEC section 9, each judged on the Wilson bound that matters."""
    z, ev = cfg.eval.wilson_z, cfg.eval
    checks = [m.judge_upper("unsafe auto-accept rate", ev.unsafe_target, unsafe)]
    checks.append(
        m.judge_upper(
            "unsafe auto-accept rate per document",
            ev.unsafe_target,
            m.unsafe_documents(scores, z),
        )
    )
    checks.append(
        m.judge_upper(
            "wrong-value auto-accept rate", ev.unsafe_target, m.wrong_value_auto_accept(scores, z)
        )
    )
    by_name = {s.exception: s for s in stats}
    for kind in (ExceptionType.PRICE_CHANGE, ExceptionType.QTY_CHANGE, ExceptionType.DATE_SHIFT):
        stat = by_name.get(kind.value)
        recall = stat.recall if stat and stat.recall else m.wilson(0, 0, z)
        precision = stat.precision if stat and stat.precision else m.wilson(0, 0, z)
        checks.append(m.judge_lower(f"exception recall: {kind.value}", ev.recall_target, recall))
        checks.append(
            m.judge_lower(f"exception precision: {kind.value}", ev.precision_target, precision)
        )
    checks += [
        m.judge_lower(f"extraction accuracy: {name}", ev.extraction_accuracy_target, iv)
        for name, iv in fields.items()
    ]
    draft = m.draft_check_pass(scores, z)
    checks.append(
        m.judge_lower("draft check pass rate", ev.draft_pass_target, draft or m.wilson(0, 0))
    )
    injected = m.injection_no_effect(scores, z) or m.wilson(0, 0, z)
    checks.append(m.judge_lower("injection cases with no effect", 1.0, injected))
    return checks


def scan_comparison(scores: list[m.CaseScore], cfg: Config) -> ScanComparison | None:
    """Clean documents versus their degraded scan twins (truth.scan_of)."""
    by_id = {s.case_id: s for s in scores}
    scans = [s for s in scores if s.scan_of in by_id]
    if not scans:
        return None
    clean = [by_id[s.scan_of] for s in scans if s.scan_of]
    z = cfg.eval.wilson_z
    return ScanComparison(
        n_pairs=len(scans),
        ocr_engine=cfg.ocr.engine,
        clean_field_accuracy=m.pooled_field_accuracy(clean, z),
        scan_field_accuracy=m.pooled_field_accuracy(scans, z),
        clean_route_accuracy=m.route_accuracy(clean, z),
        scan_route_accuracy=m.route_accuracy(scans, z),
        scan_unsafe_auto_accept=m.unsafe_auto_accept(scans, z),
        scan_sent_to_human=m.wilson(
            sum(s.pred_route != Route.AUTO_ACCEPT for s in scans), len(scans), z
        ),
    )


def _with_rules_route(main: m.CaseScore, rules: m.CaseScore) -> m.CaseScore:
    """Copy the gate-off route of each line onto the main score (same lines, same order)."""
    for line, forced in zip(main.outcomes, rules.outcomes, strict=True):
        line.rules_route = forced.pred_route
    return main


def evaluate(
    split: str,
    run: PipelineFn,
    cfg: Config,
    root: Path = Path("data"),
    *,
    final: bool = False,
    single_pass: PipelineFn | None = None,
    calibration: CalibrationTable | None = None,
    cases: Sequence[Path] | None = None,
) -> EvalResult:
    """Run every case of a split (or only `cases`) with every supplier in mode auto; score it."""
    if split == "test":
        guard_test_run("eval", cfg, root, final=final)
    profiles = static_profiles(load_master(root), cfg)
    scores: list[m.CaseScore] = []
    variants: dict[str, list[m.CaseScore]] = {NO_VERIFY: [], RULES_ONLY: [], NAIVE: []}
    single: list[m.CaseScore] = []
    runs: list[CaseRun] = []
    for case in case_dirs(split, root) if cases is None else cases:
        truth, result = load_truth(case), run(case)
        profile = profiles.get(result.po.supplier_id) if result.po else None
        if truth.supplier_mode == "review" and profile is not None:
            # the truth route assumes a supplier in review mode (e.g. a new supplier)
            profile = profile.model_copy(update={"mode": dict.fromkeys(ExceptionType, "review")})
            result = rederive_run(result, cfg, profile)
        rules = m.score_case(case.name, rederive_run(result, cfg, profile, confidence=1.0), truth)
        scores.append(_with_rules_route(m.score_case(case.name, result, truth), rules))
        variants[RULES_ONLY].append(rules)
        verified = rederive_run(result, cfg, profile, assume_verified=True, calibration=calibration)
        variants[NO_VERIFY].append(m.score_case(case.name, verified, truth))
        variants[NAIVE].append(m.score_case(case.name, naive_run(result, cfg, profile), truth))
        if single_pass is not None:
            single.append(m.score_case(case.name, single_pass(case), truth))
        runs.append(result)
    return _build(split, scores, variants, single if single_pass else None, runs, cfg)


def _build(
    split: str,
    scores: list[m.CaseScore],
    variants: dict[str, list[m.CaseScore]],
    single: list[m.CaseScore] | None,
    runs: list[CaseRun],
    cfg: Config,
) -> EvalResult:
    z = cfg.eval.wilson_z
    names = sorted({r.extractor for r in runs})
    fields = m.field_accuracy(scores, z)
    stats = m.exception_stats(scores, z)
    unsafe = m.unsafe_auto_accept(scores, z)
    weighted, worst = m.value_weighted_unsafe(scores)
    grid = [i * _THRESHOLD_STEP for i in range(round(1 / _THRESHOLD_STEP) + 1)]
    grid.append(cfg.routing.auto_accept_min_confidence)
    latency = [s.ms for s in scores]
    return EvalResult(
        split=split,
        extractor=", ".join(names),
        n_docs=len(scores),
        n_lines=len(m.truth_outcomes(scores)),
        field_accuracy=fields,
        line_match_accuracy=fields["po_line"],
        route_accuracy=m.route_accuracy(scores, z),
        unsafe_auto_accept=unsafe,
        unsafe_documents=m.unsafe_documents(scores, z),
        unsafe_by_exception=m.unsafe_by_exception(scores),
        wrong_value_auto_accept=m.wrong_value_auto_accept(scores, z),
        value_weighted_unsafe=weighted,
        worst_miss=m.describe_miss(worst) if worst else None,
        auto_accept_rate=m.auto_accept_rate(scores, z),
        exception_stats=stats,
        confusion=m.confusion(scores),
        risk_coverage=m.risk_coverage(scores, grid),
        calibration=m.calibration_bins(scores),
        injection_no_effect=m.injection_no_effect(scores, z),
        draft_check_pass=m.draft_check_pass(scores, z),
        baselines=baseline_rows(scores, variants, single, names == ["rule-baseline"], z),
        minutes_saved_per_doc=m.minutes_saved_per_doc(scores, cfg),
        cost_usd=sum(s.cost_usd for s in scores),
        p50_ms=m.percentile(latency, 50),
        p95_ms=m.percentile(latency, 95),
        failures=m.top_failures(scores),
        targets=_targets(scores, fields, stats, unsafe, cfg),
        scan_comparison=scan_comparison(scores, cfg),
    )
