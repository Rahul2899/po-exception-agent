"""The CLI commands of lane D. Lane B's CLI imports these lazily; each builds its own context.

The pipeline (lane B) is imported by name at call time: `build_context` and `run_case_dir`.
"""

import importlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import structlog
from pydantic import BaseModel, TypeAdapter

from poagent.confidence import CalibrationTable, fit_calibration
from poagent.config import Config, load_config
from poagent.erp_mock import ErpMock
from poagent.eval import metrics as m
from poagent.eval.compare import (
    compare_models,
    evaluate_complete,
    measured_row,
    missing_passes,
)
from poagent.eval.replay import RunWith, replay_with_trail
from poagent.eval.report import dump, write_report
from poagent.eval.run import PipelineFn, case_dirs, evaluate, static_profiles
from poagent.eval.truth import load_truth
from poagent.extract import LLMExtractor
from poagent.llm import make_client
from poagent.models import CaseRun, ConfirmationRecord, SupplierProfile
from poagent.monitor import TrailLine, health
from poagent.results import EvalResult, HealthResult, ModelRow, ReplayResult
from poagent.synth.master import load_master

log = structlog.get_logger()
_TRAIL = TypeAdapter(list[TrailLine])


def _paths(cfg: Config) -> tuple[Path, Path]:
    root = Path(cfg.data.root)
    return root, root.parent / "reports"


def with_mode(cfg: Config, mode: str) -> Config:
    """The same config with another extractor mode (rule, cached or live)."""
    return cfg.model_copy(update={"extractor": cfg.extractor.model_copy(update={"mode": mode})})


def _model_reports(reports: Path, split: str) -> Path:
    """Where results of a model run go, so the rule-baseline reports are never overwritten."""
    return reports / "model" / split


def _pipeline() -> Any:
    return importlib.import_module("poagent.pipeline")


def _static_run(
    cfg: Config,
    root: Path,
    calibration: CalibrationTable | None = None,
    profiles: dict[str, SupplierProfile] | None = None,
    models: Sequence[str] = (),
) -> PipelineFn:
    """Static pipeline: fixed profiles, plus the running history of earlier confirmations.
    `models` swaps in a model extractor over exactly those models (one model = one pass).
    """
    pipeline = _pipeline()
    ctx = pipeline.build_context(
        cfg, profiles=profiles or static_profiles(load_master(root), cfg), calibration=calibration
    )
    if models:
        ctx = ctx.model_copy(update={"extractor": LLMExtractor(cfg, ctx.client, models)})
    history: list[ConfirmationRecord] = []
    erp = ErpMock()

    def run(case: Path) -> CaseRun:
        result: CaseRun = pipeline.run_case_dir(
            case, ctx.model_copy(update={"history": list(history)}), root
        )
        truth = load_truth(case)
        if truth.scan_of is None and truth.received_on is not None:
            # a scan twin repeats its clean case, and a case with no date (golden) has no order
            history.extend(erp.record_run(result, truth.received_on))
        return result

    return run


def _load_optional[T: BaseModel](path: Path, model: type[T]) -> T | None:
    return model.model_validate_json(path.read_text()) if path.exists() else None


def _refresh_report(split: str, cfg: Config, reports: Path) -> None:
    """Rewrite the markdown report from whatever result files of this split exist."""
    result = _load_optional(reports / f"eval_{split}.json", EvalResult)
    if result is None:
        return
    replay = _load_optional(reports / f"replay_{split}.json", ReplayResult)
    state = _load_optional(reports / f"health_{split}.json", HealthResult)
    write_report(result, replay, state, reports, cfg)


def cmd_eval(split: str, final: bool = False, mode: str | None = None) -> None:
    """Evaluate a split with every supplier in mode auto; write the eval JSON, charts and report.

    With `mode` ("cached" replays recorded model replies) the model extractor is evaluated and
    the results go to reports/model/<split>/. The confidence calibration is the one fitted for the
    model on dev (`calibrate --mode`), or none; the rule extractor's table does not fit a model.
    The test split is refused in this form.

    If a dev replay exists, the split is evaluated a second time with the supplier profiles
    learned there (on test that is out-of-sample: the learned profiles never saw those documents).
    """
    cfg = load_config()
    root, reports = _paths(cfg)
    calibration = _load_optional(reports / "calibration.json", CalibrationTable)
    if mode is not None:
        if split == "test":
            raise ValueError("model runs on the test split are not enabled")
        calibration = _load_optional(reports / "model" / "calibration.json", CalibrationTable)
        cfg, calibration = with_mode(cfg, mode), calibration or CalibrationTable()
        return _eval_model(split, cfg, root, calibration, _model_reports(reports, split))
    result = evaluate(split, _static_run(cfg, root, calibration), cfg, root, final=final)
    learned = _load_optional(reports / "replay_dev.json", ReplayResult)
    if learned and learned.learned_profiles:
        known = {  # learned quirks only: trust levels stay at `auto`, as in the static evaluation
            sid: p.model_copy(
                update={
                    "date_locale": learned.learned_profiles[sid].date_locale,
                    "kw_weekday": learned.learned_profiles[sid].kw_weekday,
                }
            )
            for sid, p in static_profiles(load_master(root), cfg).items()
            if sid in learned.learned_profiles
        }
        run = _static_run(cfg, root, calibration, known)
        again = evaluate(split, run, cfg, root, final=final or split == "test")
        result = result.model_copy(update={"with_learned_profiles": again})
    dump(result, reports / f"eval_{split}.json")
    write_report(
        result,
        _load_optional(reports / f"replay_{split}.json", ReplayResult),
        _load_optional(reports / f"health_{split}.json", HealthResult),
        reports,
        cfg,
    )
    log.info("eval done", split=split, docs=result.n_docs, unsafe=result.unsafe_auto_accept.k)


def _eval_model(
    split: str, cfg: Config, root: Path, calibration: CalibrationTable, out: Path
) -> None:
    """Model extractor on a split: documents with both replies, the single-pass baseline too."""
    single = _static_run(cfg, root, calibration, models=[cfg.models.extract_primary])
    result, left_out, _ = evaluate_complete(
        split, _static_run(cfg, root, calibration), 2, cfg, root, single_pass=single
    )
    write_report(result, None, None, out, cfg)
    log.info("model eval done", split=split, docs=result.n_docs, left_out=left_out, out=str(out))


def _run_with(cfg: Config, root: Path, history: list[ConfirmationRecord]) -> RunWith:
    """Pipelines for the replay: the supplier profiles change, the history list is shared."""
    pipeline = _pipeline()

    def run_with(profiles: dict[str, SupplierProfile]) -> PipelineFn:
        ctx = pipeline.build_context(cfg, profiles=profiles, history=list(history))
        return lambda case: pipeline.run_case_dir(case, ctx, root)

    return run_with


def cmd_replay(split: str, final: bool = False) -> None:
    """Run the learning replay; write the replay JSON, the health JSON and the saved trail."""
    cfg = load_config()
    root, reports = _paths(cfg)
    history: list[ConfirmationRecord] = []
    result, trail = replay_with_trail(
        split, _run_with(cfg, root, history), cfg, root, history=history, final=final
    )
    dump(result, reports / f"replay_{split}.json")
    (reports / f"trail_{split}.json").write_bytes(_TRAIL.dump_json(trail, indent=2))
    dump(health(trail, cfg), reports / f"health_{split}.json")
    _refresh_report(split, cfg, reports)
    log.info("replay done", split=split, rates=list(result.runs))


def cmd_health(split: str) -> None:
    """Weekly health and alerts from the replay trail (re-run only if no trail was saved)."""
    cfg = load_config()
    root, reports = _paths(cfg)
    saved = reports / f"trail_{split}.json"
    if saved.exists():
        trail = _TRAIL.validate_json(saved.read_text())
    else:
        history: list[ConfirmationRecord] = []
        _, trail = replay_with_trail(
            split, _run_with(cfg, root, history), cfg, root, history=history
        )
    result = health(trail, cfg)
    dump(result, reports / f"health_{split}.json")
    _refresh_report(split, cfg, reports)
    log.info("health done", split=split, alerts=len(result.alerts))


def _rule_result(split: str, cfg: Config, root: Path, reports: Path) -> EvalResult:
    """The rule baseline's saved evaluation of this split, or a fresh one if none is saved."""
    saved = _load_optional(reports / f"eval_{split}.json", EvalResult)
    if saved is not None and saved.extractor == "rule-baseline":
        return saved
    calibration = _load_optional(reports / "calibration.json", CalibrationTable)
    return evaluate(split, _static_run(cfg, root, calibration), cfg, root)


def cmd_compare(split: str, models: list[str], mode: str = "cached") -> None:
    """Rule baseline plus each model spec ("a" or "a+b") on one split, all on the same documents.
    Models run on recorded replies (`mode` "cached") or live; a row without replies says so.
    The rows go to reports/model/compare_<split>.json. Only the dev split is merged into its
    eval JSON; golden stays under reports/model/ (the rule baseline's eval there is complete).
    """
    cfg = load_config()
    root, reports = _paths(cfg)
    model_cfg, rule_cfg = with_mode(cfg, mode), with_mode(cfg, "rule")
    compared = compare_models(
        split,
        models,
        model_cfg,
        make_client(model_cfg),
        root,
        lambda spec: _static_run(model_cfg, root, CalibrationTable(), models=spec.split("+")),
    )
    if compared.cases:  # like for like: the same documents, no calibration for either side
        run = _static_run(rule_cfg, root, CalibrationTable())
        rule = evaluate(split, run, rule_cfg, root, cases=compared.cases)
        note = f"the same {len(compared.cases)} documents as the model rows, no calibration"
    else:
        rule, note = _rule_result(split, rule_cfg, root, reports), ""
    rows = [measured_row("rule-baseline (offline, one pass)", rule, cfg, note), *compared.rows]
    out = _model_reports(reports, split).parent / f"compare_{split}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(TypeAdapter(list[ModelRow]).dump_json(rows, indent=2))
    if split == "dev":
        saved = _rule_result(split, rule_cfg, root, reports)
        dump(saved.model_copy(update={"model_comparison": rows}), reports / f"eval_{split}.json")
        _refresh_report(split, cfg, reports)
    log.info("compare done", split=split, measured=sum(r.status == "measured" for r in rows))


def cmd_calibrate(mode: str | None = None) -> None:
    """Fit the confidence calibration on dev only; write reports/calibration.json.

    With `mode` the model extractor is calibrated on its own scores (documents with both
    replies only) and the table goes to reports/model/calibration.json.
    """
    cfg = load_config()
    root, reports = _paths(cfg)
    out = reports / "calibration.json"
    if mode is not None:
        cfg, out = with_mode(cfg, mode), reports / "model" / "calibration.json"
    run = _static_run(cfg, root, calibration=CalibrationTable())  # identity: fit on raw scores
    runs = {c: run(c) for c in case_dirs("dev", root)}
    kept = [c for c, r in runs.items() if mode is None or not missing_passes(r, 2)]
    scores = [m.score_case(c.name, runs[c], load_truth(c)) for c in kept]
    pairs = [(o.confidence, o.read_ok) for o in m.all_outcomes(scores)]
    table = fit_calibration(pairs)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(table.model_dump_json(indent=2) + "\n")
    log.info("calibration written", lines=len(pairs), steps=len(table.bounds), out=str(out))
