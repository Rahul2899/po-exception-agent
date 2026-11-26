"""Model comparison: the same split with each model. Without replies no number is made up."""

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from poagent.config import Config
from poagent.eval.metrics import wilson
from poagent.eval.run import PipelineFn, case_dirs, evaluate
from poagent.llm import LLMClient, LLMError
from poagent.models import CaseRun
from poagent.results import EvalResult, Interval, ModelRow

PipelineFor = Callable[[str], PipelineFn]


def missing_passes(run: CaseRun, passes: int) -> bool:
    """True when extraction failed or fewer than `passes` model passes gave a valid result."""
    stage = next((s for s in run.stages if s.name == "extract"), None)
    if stage is None or stage.status == "skipped":
        return False
    return stage.status == "fail" or int(stage.detail.get("passes", passes)) < passes


class Complete(NamedTuple):
    result: EvalResult
    left_out: int
    runs: list[CaseRun]  # the runs that were evaluated


class Compared(NamedTuple):
    rows: list[ModelRow]
    cases: list[Path]  # the documents every measured model has complete replies for


def _extract_detail(run: CaseRun, key: str, default: object = None) -> object:
    stage = next((s for s in run.stages if s.name == "extract"), None)
    return default if stage is None else stage.detail.get(key, default)


def untimed(runs: list[CaseRun]) -> int:
    """Documents with a model extraction but no recorded model time (replies saved before `ms`)."""
    return sum(
        1 for r in runs if _extract_detail(r, "passes") and not _extract_detail(r, "model_ms")
    )


def pass_agreement(runs: list[CaseRun], z: float) -> Interval:
    """Lines on which both passes read every key field alike, over lines of two-pass documents."""
    shares = [
        s
        for r in runs
        for stage in r.stages
        if stage.name == "verify"
        for s in stage.detail.get("pass_agreement") or []
    ]
    return wilson(sum(1 for s in shares if s == 1.0), len(shares), z)


def evaluate_complete(
    split: str,
    run: PipelineFn,
    passes: int,
    cfg: Config,
    root: Path,
    *,
    single_pass: PipelineFn | None = None,
) -> Complete:
    """Evaluate only the documents that have all `passes` model replies; count the others.
    A document whose reply is missing (not recorded yet, or the call failed) would be scored as
    a model that gave up, which is not what the model said; it is left out and counted instead.
    """
    runs = {case: run(case) for case in case_dirs(split, root)}
    kept = [case for case, result in runs.items() if not missing_passes(result, passes)]
    result = evaluate(split, runs.__getitem__, cfg, root, cases=kept, single_pass=single_pass)
    return Complete(result, len(runs) - len(kept), [runs[case] for case in kept])


def measured_row(
    label: str, result: EvalResult, cfg: Config, note: str = "", *, timed: bool = True
) -> ModelRow:
    """A model-comparison row from an evaluation: pooled field accuracy, unsafe, cost, latency.
    `timed` False means some replies carry no model time, so no latency is claimed (None).
    """
    fields = result.field_accuracy.values()
    pooled = wilson(sum(i.k for i in fields), sum(i.n for i in fields), cfg.eval.wilson_z)
    return ModelRow(
        model=label,
        status="measured",
        reason=note,
        field_accuracy=pooled,
        unsafe_auto_accept=result.unsafe_auto_accept,
        cost_usd_per_doc=result.cost_usd / result.n_docs if result.n_docs else 0.0,
        p50_ms=result.p50_ms if timed else None,
    )


def _label(spec: str) -> str:
    return f"{spec.replace('+', ' + ')} ({'two-pass' if '+' in spec else 'single pass'})"


def _model_row(
    split: str,
    spec: str,
    runs: dict[Path, CaseRun],
    kept: list[Path],
    cfg: Config,
    root: Path,
) -> ModelRow:
    """One measured row, scored on the documents all models share."""
    result = evaluate(split, runs.__getitem__, cfg, root, cases=kept)
    kept_runs = [runs[case] for case in kept]
    notes = [
        f"scored on {len(kept)} of {len(runs)} documents with a complete reply from every model"
    ]
    if no_time := untimed(kept_runs):
        notes.append(f"no latency: {no_time} of {len(kept)} documents have no recorded model time")
    if (agree := pass_agreement(kept_runs, cfg.eval.wilson_z)).n:
        notes.append(f"pass agreement {agree.k} of {agree.n} lines")
    return measured_row(_label(spec), result, cfg, "; ".join(notes), timed=not no_time)


def compare_models(
    split: str,
    specs: list[str],
    cfg: Config,
    client: LLMClient | None,
    root: Path,
    pipeline_for: PipelineFor,
) -> Compared:
    """Run the split once per spec: "a" is one model alone, "a+b" is two models in two passes.
    Every row is scored on the same documents: those where each model that ran has all its
    replies. A spec is `not_run` with its reason if it cannot run, or if no document is complete.
    The test split is refused: choosing a model by test numbers is tuning on test.
    """
    if split == "test":
        raise ValueError(
            "compare models on dev: choosing a model by test results is tuning on test"
        )
    if client is None:
        rows = [ModelRow(model=_label(s), status="not_run", reason="no API key") for s in specs]
        return Compared(rows, [])
    cases = case_dirs(split, root)
    runs: dict[str, dict[Path, CaseRun]] = {}
    failed: dict[str, str] = {}
    for spec in specs:
        pipeline = pipeline_for(spec)
        try:
            runs[spec] = {case: pipeline(case) for case in cases}
        except LLMError as error:
            failed[spec] = str(error)
    kept = [
        case
        for case in cases
        if runs and all(not missing_passes(r[case], s.count("+") + 1) for s, r in runs.items())
    ]
    rows = []
    for spec in specs:
        if spec in failed:
            rows.append(ModelRow(model=_label(spec), status="not_run", reason=failed[spec]))
        elif not kept:
            reason = "no document has a complete reply"
            rows.append(ModelRow(model=_label(spec), status="not_run", reason=reason))
        else:
            rows.append(_model_row(split, spec, runs[spec], kept, cfg, root))
    return Compared(rows, kept)
