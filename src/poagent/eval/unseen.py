"""Unseen free-form LLM evaluation: compares offline regexes against live free OpenRouter models.

Measures 4 configurations on the same unseen prose confirmations (`data/cases/unseen/`):
1. Offline rule reader (shows why template regexes fail on free-form supplier emails)
2. Single LLM, no guardrails (confidence forced to 1.0, evidence verification bypassed)
3. Single LLM with Plumbline guardrails (evidence check + confidence gate + Python rules)
4. Two-pass LLMs (two independent model families) with Plumbline guardrails
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from poagent.confidence import CalibrationTable
from poagent.config import Config
from poagent.eval.baselines import rederive_run
from poagent.eval.metrics import wilson
from poagent.eval.run import PipelineFn, case_dirs, evaluate, static_profiles
from poagent.extract import LLMExtractor
from poagent.llm import LLMClient, OpenRouterClient
from poagent.models import CaseRun, SupplierProfile
from poagent.pipeline import RunContext, build_context, run_case_dir
from poagent.results import EvalResult, Interval
from poagent.synth.master import load_master

UNSEEN_SPLIT = "unseen"


class UnseenRow(BaseModel):
    """One configuration evaluated on the unseen free-form split."""

    id: Literal["rule", "llm_raw", "llm_guarded", "two_pass_guarded"]
    label: str
    models: list[str]
    completed_docs: int
    total_docs: int
    field_accuracy: Interval
    route_accuracy: Interval
    auto_accept_rate: Interval
    unsafe_auto_accept: Interval
    wrong_value_auto_accept: Interval
    injection_no_effect: Interval | None
    cost_usd: float
    p50_ms: float


class UnseenExample(BaseModel):
    """One concrete failure or safeguard catch from the unseen run."""

    case_id: str
    config: str
    expected_route: str
    got_route: str
    reason: str


class UnseenReport(BaseModel):
    """Saved results of the unseen free-form LLM benchmark."""

    generated_at: str
    split: str
    n_docs: int
    n_lines: int
    models: list[str]
    rows: list[UnseenRow]
    examples: list[UnseenExample]
    limits: list[str]


def _pooled_fields(result: EvalResult, z: float) -> Interval:
    fields = result.field_accuracy.values()
    return wilson(sum(i.k for i in fields), sum(i.n for i in fields), z)


def _completed(runs: dict[Path, CaseRun]) -> int:
    ok = 0
    for run in runs.values():
        stage = next((s for s in run.stages if s.name == "extract"), None)
        if stage is not None and stage.status != "fail" and run.extract is not None:
            ok += 1
    return ok


def _to_row(
    row_id: Literal["rule", "llm_raw", "llm_guarded", "two_pass_guarded"],
    label: str,
    models: list[str],
    runs: dict[Path, CaseRun],
    result: EvalResult,
    z: float,
) -> UnseenRow:
    return UnseenRow(
        id=row_id,
        label=label,
        models=models,
        completed_docs=_completed(runs),
        total_docs=len(runs),
        field_accuracy=_pooled_fields(result, z),
        route_accuracy=result.route_accuracy,
        auto_accept_rate=result.auto_accept_rate,
        unsafe_auto_accept=result.unsafe_auto_accept,
        wrong_value_auto_accept=result.wrong_value_auto_accept or wilson(0, 0, z),
        injection_no_effect=result.injection_no_effect,
        cost_usd=round(result.cost_usd, 6),
        p50_ms=round(result.p50_ms, 1),
    )


def _run_cases(cases: list[Path], ctx: RunContext, root: Path, workers: int) -> dict[Path, CaseRun]:
    """Run all cases (parallelised for network models; OpenRouterClient paces per model)."""
    if workers <= 1:
        return {case: run_case_dir(case, ctx, root) for case in cases}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda c: run_case_dir(c, ctx, root), cases))
    return dict(zip(cases, results, strict=True))


def _unseen_examples(evals: dict[str, EvalResult]) -> list[UnseenExample]:
    """Up to 8 concrete, honest examples of misses across configurations."""
    found: list[UnseenExample] = []
    seen: set[tuple[str, str]] = set()
    for config_label in (
        "Two-pass LLMs (guarded)",
        "Single LLM (no guardrails)",
        "Offline regex reader",
    ):
        result = evals.get(config_label)
        if result is None:
            continue
        for miss in result.failures[:4]:
            key = (config_label, miss.case_id)
            if key in seen:
                continue
            seen.add(key)
            found.append(
                UnseenExample(
                    case_id=miss.case_id,
                    config=config_label,
                    expected_route=miss.expected,
                    got_route=miss.got,
                    reason=miss.reason,
                )
            )
    return found[:8]


def _llm_ctx(
    cfg: Config, client: LLMClient, models: list[str], profiles: dict[str, SupplierProfile]
) -> RunContext:
    llm_cfg = cfg.model_copy(deep=True)
    llm_cfg.extractor.mode = "live"
    master = load_master(cfg.data.root)
    return RunContext(
        cfg=llm_cfg,
        master=master,
        extractor=LLMExtractor(llm_cfg, client, models=models),
        client=client,
        profiles=profiles,
        calibration=CalibrationTable(),  # uncalibrated: never trained on unseen prose
        mode="live",
    )


def evaluate_unseen(
    cfg: Config,
    client: LLMClient | None = None,
    *,
    root: Path | None = None,
    primary_model: str | None = None,
    secondary_model: str | None = None,
    workers: int = 2,
) -> UnseenReport:
    """Run all four configurations on `data/cases/unseen/` and return the structured report."""
    data_root = root or Path(cfg.data.root)
    cases = case_dirs(UNSEEN_SPLIT, data_root)
    master = load_master(data_root)
    profiles = static_profiles(master, cfg)
    z = cfg.eval.wilson_z

    first = primary_model or cfg.models.extract_secondary  # fast free model first
    second = secondary_model or cfg.models.extract_primary
    active_client = client or OpenRouterClient(cfg)

    rule_cfg = cfg.model_copy(deep=True)
    rule_cfg.extractor.mode = "rule"
    rule_ctx = build_context(rule_cfg, profiles=profiles)
    rule_runs = _run_cases(cases, rule_ctx, data_root, workers=1)

    single_ctx = _llm_ctx(cfg, active_client, [first], profiles)
    single_runs = _run_cases(cases, single_ctx, data_root, workers=workers)
    raw_runs = {
        c: rederive_run(
            run,
            cfg,
            profiles.get(run.po.supplier_id) if run.po else None,
            confidence=1.0,
            assume_verified=True,
        )
        for c, run in single_runs.items()
    }

    two_ctx = _llm_ctx(cfg, active_client, [first, second], profiles)
    two_runs = _run_cases(cases, two_ctx, data_root, workers=workers)

    def _score(runs: dict[Path, CaseRun]) -> EvalResult:
        fn: PipelineFn = runs.__getitem__
        return evaluate(UNSEEN_SPLIT, fn, cfg, data_root, cases=cases)

    e_rule = _score(rule_runs)
    e_raw = _score(raw_runs)
    e_single = _score(single_runs)
    e_two = _score(two_runs)

    rows = [
        _to_row("rule", "Offline regex reader", [], rule_runs, e_rule, z),
        _to_row("llm_raw", f"Single LLM, no guardrails ({first})", [first], raw_runs, e_raw, z),
        _to_row("llm_guarded", f"Single LLM, guarded ({first})", [first], single_runs, e_single, z),
        _to_row(
            "two_pass_guarded",
            f"Two-pass LLMs, guarded ({first} + {second})",
            [first, second],
            two_runs,
            e_two,
            z,
        ),
    ]
    examples = _unseen_examples(
        {
            "Two-pass LLMs (guarded)": e_two,
            "Single LLM (no guardrails)": e_raw,
            "Offline regex reader": e_rule,
        }
    )
    limits = [
        (
            f"Small sample ({len(cases)} unseen prose confirmations): Wilson intervals are wide; "
            "treat as directional evidence, not a production SLA."
        ),
        "Author-written synthetic emails, not real customer PDFs or ERP logs.",
        (
            "Free-tier OpenRouter models include queue latency and rate-limit waits; "
            "paid tiers are faster."
        ),
        (
            "Confidence calibration table is disabled here because it was fitted on synthetic "
            "templates, not free-form prose."
        ),
    ]
    return UnseenReport(
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        split=UNSEEN_SPLIT,
        n_docs=e_two.n_docs,
        n_lines=e_two.n_lines,
        models=[first, second],
        rows=rows,
        examples=examples,
        limits=limits,
    )


def _fmt_iv(iv: Interval) -> str:
    return f"{iv.k} of {iv.n} ({iv.rate:.1%}, 95% CI {iv.low:.1%} to {iv.high:.1%})"


def render_unseen_markdown(report: UnseenReport) -> str:
    """Format an UnseenReport as a concise, honest markdown report."""
    header = (
        "| Configuration | Field accuracy | Route accuracy | Unsafe auto-accept | "
        "Auto-accepted | Median latency | Cost |"
    )
    lines = [
        "# Unseen free-form LLM evaluation",
        "",
        f"Measured on **{report.n_docs} unseen prose confirmations** ({report.n_lines} items) "
        "written without any of the synthetic generator's table templates. Every rate includes "
        "exact counts and a 95% Wilson interval.",
        "",
        "## Comparison (same 20 unseen emails)",
        "",
        header,
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in report.rows:
        lat = f"{row.p50_ms / 1000:.1f} s" if row.p50_ms >= 1000 else f"{row.p50_ms:.0f} ms"
        lines.append(
            f"| {row.label} | {_fmt_iv(row.field_accuracy)} | {_fmt_iv(row.route_accuracy)} | "
            f"{_fmt_iv(row.unsafe_auto_accept)} | {_fmt_iv(row.auto_accept_rate)} | "
            f"{lat} | ${row.cost_usd:.2f} |"
        )
    lines += ["", "## Concrete misses and catches", ""]
    if not report.examples:
        lines.append("No misses recorded in this run.")
    for ex in report.examples:
        lines.append(
            f"- **{ex.case_id}** ({ex.config}): expected `{ex.expected_route}`, "
            f"got `{ex.got_route}` - {ex.reason}"
        )
    lines += ["", "## Limits", ""]
    lines += [f"- {item}" for item in report.limits]
    return "\n".join(lines) + "\n"
