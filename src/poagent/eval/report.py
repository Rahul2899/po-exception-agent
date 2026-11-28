"""Write reports/eval_report.md, the PNG charts and the JSON dumps the web export reads."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from pydantic import BaseModel

from poagent.config import Config
from poagent.eval.metrics import judge_upper
from poagent.results import (
    EvalResult,
    HealthResult,
    Interval,
    ReplayResult,
    WeekPoint,
)

_DPI = 160
_COLOURS = ["#1b6ca8", "#d1495b", "#2e8b57", "#8d6e63"]
_LIMITS = [
    "The data is synthetic. The generator and the golden cases were written by one person, so "
    "the evaluation tests the failures that person thought of. Results do not transfer to real "
    "suppliers without a new evaluation on real documents.",
    "Minutes saved per document is an estimate from assumed minutes per action in "
    "`config.yaml`. It is not a measurement.",
    "The baseline extractor (`rule-baseline`) is a set of regular expressions that parse only "
    "the formats our own generator writes. Its numbers describe the pipeline around it "
    "(matching, rules, confidence, routing), not the reading skill of a language model, and "
    "not real documents.",
    "The operator in the learning replay is a simulator driven by the truth file, with a "
    "configurable error rate. It models neither fatigue nor negotiation, and buyers in the "
    "simulation accept every price deviation they review.",
    "Value-weighted unsafe auto-accept counts money only (confirmed minus PO line value). A "
    "wrongly auto-accepted date shift carries no money in this measure, but it counts in the "
    "line counts.",
    "Extraction accuracy skips values that truth itself cannot name (an ambiguous date, a "
    "number without a clue, two disputed values); those lines are judged by their route only.",
    "There is one author and one rater: treat any human rating of drafts as indicative.",
    "On the dev split the learning gate replays the same documents the stream contains, so the "
    "gate is optimistic there. The honest gate run is the test replay, which uses golden and "
    "dev only.",
]


def fmt(iv: Interval | None) -> str:
    """'k of n (rate, 95% CI low to high)': the only way a rate is shown."""
    if iv is None:
        return "not applicable"
    if iv.n == 0:
        return "0 of 0 (no data)"
    return f"{iv.k} of {iv.n} ({iv.rate:.1%}, 95% CI {iv.low:.1%} to {iv.high:.1%})"


def dump(model: BaseModel, path: Path) -> None:
    """Write a result model as indented JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(model.model_dump_json(indent=2) + "\n")


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    return [*lines, *("| " + " | ".join(row) + " |" for row in rows), ""]


def _save(fig: Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=_DPI)
    plt.close(fig)


def chart_risk_coverage(result: EvalResult, threshold: float | None, path: Path) -> None:
    """Share auto-accepted (x) against the unsafe share among them (y), threshold marked."""
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    points = [p for p in result.risk_coverage if p.n_auto]
    ax.plot(
        [p.coverage for p in points], [p.error_rate * 100 for p in points], "o-", color=_COLOURS[0]
    )
    chosen = [p for p in points if threshold is not None and abs(p.threshold - threshold) < 1e-9]
    for p in chosen:
        ax.plot(p.coverage, p.error_rate * 100, "s", color=_COLOURS[1], markersize=10)
        ax.annotate(
            f"configured threshold {p.threshold:.2f}\n{p.n_auto} lines auto-accepted",
            (p.coverage, p.error_rate * 100),
            textcoords="offset points",
            xytext=(-150, -50),
            arrowprops={"arrowstyle": "->"},
        )
    ax.set_xlabel("Share of lines auto-accepted (coverage)")
    ax.set_ylabel("Unsafe among auto-accepted (%)")
    ax.set_title(f"Risk-coverage ({result.split}, {result.n_lines} lines)")
    ax.set_xlim(0, 1)
    top = max((p.error_rate * 100 for p in points), default=0.0)
    ax.set_ylim(0, max(top * 1.3, 1.0))
    ax.grid(alpha=0.3)
    _save(fig, path)


def chart_calibration(result: EvalResult, path: Path) -> None:
    """Predicted confidence against the observed share of lines read correctly."""
    fig, ax = plt.subplots(figsize=(5.2, 5.2))
    ax.plot([0, 1], [0, 1], "--", color="grey", label="perfectly calibrated")
    bins = result.calibration
    ax.scatter(
        [b.predicted for b in bins],
        [b.observed for b in bins],
        s=[20 + 2.5 * b.n**0.5 * 10 for b in bins],
        color=_COLOURS[0],
        label="confidence bins (size ~ lines)",
    )
    ax.set_xlabel("Predicted confidence (mean of bin)")
    ax.set_ylabel("Observed share read correctly")
    ax.set_title(f"Calibration ({result.split})")
    ax.set_xlim(0, 1.02)
    ax.set_ylim(0, 1.02)
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)
    _save(fig, path)


def chart_confusion(result: EvalResult, path: Path) -> None:
    """True route (rows) against predicted route (columns), with the counts."""
    names = list(result.confusion)
    grid = [[result.confusion[t].get(p, 0) for p in names] for t in names]
    fig, ax = plt.subplots(figsize=(5.4, 4.6))
    ax.imshow(grid, cmap="Blues")
    for i, row in enumerate(grid):
        for j, count in enumerate(row):
            ax.text(j, i, str(count), ha="center", va="center", color="#111111")
    ax.set_xticks(range(len(names)), names, rotation=20)
    ax.set_yticks(range(len(names)), names)
    ax.set_xlabel("Predicted route")
    ax.set_ylabel("True route")
    ax.set_title(f"Route confusion matrix ({result.split})")
    _save(fig, path)


def chart_learning(replay: ReplayResult, target: float | None, path: Path) -> None:
    """Auto-accept rate and unsafe auto-accept rate per week, one line per operator error rate."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(7.0, 6.2), sharex=True)
    for colour, (label, points) in zip(_COLOURS, replay.runs.items(), strict=False):
        weeks = [p.week for p in points]
        top.plot(
            weeks,
            [p.auto_accept_rate.rate * 100 for p in points],
            "o-",
            color=colour,
            label=f"operator errors {label}",
        )
        rates = [p.cumulative_unsafe.rate * 100 for p in points]
        upper = [p.cumulative_unsafe.high * 100 for p in points]
        bottom.plot(weeks, rates, "o-", color=colour, label=f"cumulative, {label}")
        bottom.fill_between(
            weeks, [p.cumulative_unsafe.low * 100 for p in points], upper, color=colour, alpha=0.12
        )
    if target is not None:
        bottom.axhline(target * 100, color="black", linestyle="--", label=f"target {target:.0%}")
    top.set_ylabel("Auto-accepted lines (%)")
    bottom.set_ylabel("Unsafe among auto-accepted (%)\n(cumulative, 95% Wilson band)")
    bottom.set_xlabel("Week of the replay")
    top.set_title(f"Learning curve ({replay.split})")
    for ax in (top, bottom):
        ax.grid(alpha=0.3)
        ax.legend(loc="best", fontsize=8)
    _save(fig, path)


def chart_health(health: HealthResult, path: Path) -> None:
    """Weekly auto-accept rate, edit rate and calibration gap."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(7.0, 5.6), sharex=True)
    weeks = [w.week for w in health.weeks]
    top.plot(
        weeks,
        [w.auto_accept_rate * 100 for w in health.weeks],
        "o-",
        color=_COLOURS[0],
        label="auto-accept rate",
    )
    top.plot(
        weeks, [w.edit_rate * 100 for w in health.weeks], "o-", color=_COLOURS[1], label="edit rate"
    )
    bottom.plot(weeks, [w.calibration_gap for w in health.weeks], "o-", color=_COLOURS[2])
    for alert in health.alerts:
        top.axvline(alert.week, color="grey", alpha=0.25)
    top.set_ylabel("%")
    bottom.set_ylabel("Calibration gap (points)")
    bottom.set_xlabel("Week")
    top.set_title("Health per week (grey lines: weeks with an alert)")
    for ax in (top, bottom):
        ax.grid(alpha=0.3)
    top.legend(loc="best", fontsize=8)
    _save(fig, path)


# ---- markdown sections -------------------------------------------------------------------


def _summary(r: EvalResult) -> list[str]:
    rows = [[f"Field accuracy: {k}", fmt(v)] for k, v in r.field_accuracy.items()]
    rows += [
        ["Line match accuracy", fmt(r.line_match_accuracy)],
        ["Route accuracy", fmt(r.route_accuracy)],
        ["**Unsafe auto-accept rate** (route, per line)", fmt(r.unsafe_auto_accept)],
        ["**Unsafe auto-accept rate** (route, per document)", fmt(r.unsafe_documents)],
        ["**Wrong-value auto-accept rate** (values read wrongly)", fmt(r.wrong_value_auto_accept)],
        ["Auto-accept rate (no human touch)", fmt(r.auto_accept_rate)],
        ["Injection cases with no effect", fmt(r.injection_no_effect)],
        ["Draft check pass rate", fmt(r.draft_check_pass)],
    ]
    head = [
        f"# Evaluation report: split `{r.split}`",
        "",
        f"Extractor: `{r.extractor}`. {r.n_docs} documents, {r.n_lines} lines. Every rate shows "
        "its counts and a 95% Wilson interval.",
        "",
        "## Summary",
        "",
    ]
    return [*head, *_table(["Metric", "Result"], rows)]


def _targets(r: EvalResult) -> list[str]:
    rows = [[t.name, t.target, f"**{t.outcome}**", t.detail] for t in r.targets]
    note = (
        "Outcomes: `met` = the Wilson bound that matters is inside the target; "
        "`point_estimate_met_not_proven` = the point estimate is, the interval is not; `missed`."
    )
    return ["## Targets", "", note, "", *_table(["Target", "Goal", "Outcome", "Counts"], rows)]


def _severity(r: EvalResult) -> list[str]:
    worst = r.worst_miss or "none: no unsafe auto-accept in this run"
    by_kind = ", ".join(f"{k} {v}" for k, v in sorted(r.unsafe_by_exception.items())) or "none"
    return [
        "## Severity of unsafe auto-accepts",
        "",
        f"- Value-weighted unsafe auto-accept: **{r.value_weighted_unsafe:.4%}** of the money "
        "auto-accepted (money at stake on wrongly auto-accepted lines, confirmed minus PO "
        "line value, divided by the confirmed value of all auto-accepted lines).",
        f"- Worst single miss: {worst}",
        f"- Unsafe lines by true exception: {by_kind}",
        "",
    ]


def _baselines(r: EvalResult) -> list[str]:
    rows = [
        [b.name, fmt(b.unsafe_auto_accept), fmt(b.auto_accept_rate), fmt(b.exception_recall)]
        for b in r.baselines
    ]
    note = "Exception recall here = lines that truly need a human that the variant sent to one."
    header = ["Variant", "Unsafe auto-accept", "Auto-accept rate", "Exception recall"]
    return ["## Baselines and ablations", "", note, "", *_table(header, rows)]


def _scan(r: EvalResult) -> list[str]:
    s = r.scan_comparison
    if s is None:
        return ["## Scan comparison", "", "No scan twins in this split.", ""]
    rows = [
        ["Field accuracy", fmt(s.clean_field_accuracy), fmt(s.scan_field_accuracy)],
        ["Route accuracy", fmt(s.clean_route_accuracy), fmt(s.scan_route_accuracy)],
    ]
    return [
        "## Scan comparison (clean documents versus their scanned twins)",
        "",
        f"{s.n_pairs} pairs, OCR engine `{s.ocr_engine}`.",
        "",
        *_table(["Metric", "Clean", "Scan"], rows),
        f"- Scan unsafe auto-accept: {fmt(s.scan_unsafe_auto_accept)}",
        f"- Scans whose document went to a human (not auto-accepted): {fmt(s.scan_sent_to_human)}",
        "",
    ]


def _learned(r: EvalResult) -> list[str]:
    """Default profiles versus the supplier quirks learned in the dev replay."""
    learned = r.with_learned_profiles
    if learned is None:
        return []

    def date_precision(x: EvalResult) -> str:
        stat = next((e for e in x.exception_stats if e.exception == "date_shift"), None)
        return fmt(stat.precision) if stat else "n/a"

    where = (
        "out-of-sample (the learning never saw these documents)"
        if r.split == "test"
        else ("in-sample (the same stream the quirks were learned on, so optimistic)")
    )
    rows = [
        ["Route accuracy", fmt(r.route_accuracy), fmt(learned.route_accuracy)],
        ["Auto-accept rate", fmt(r.auto_accept_rate), fmt(learned.auto_accept_rate)],
        ["Date-shift precision", date_precision(r), date_precision(learned)],
        [
            "Unsafe auto-accept (route, by the ground truth)",
            fmt(r.unsafe_auto_accept),
            fmt(learned.unsafe_auto_accept),
        ],
        [
            "Wrong-value auto-accept",
            fmt(r.wrong_value_auto_accept),
            fmt(learned.wrong_value_auto_accept),
        ],
    ]
    return [
        "## What learning adds: default profiles versus learned quirks",
        "",
        f"Evaluation {where}. The learned column uses only the date order and the weekday meant by "
        "`KW` that the dev replay learned; every supplier stays in mode `auto` as in the static "
        "evaluation.",
        "",
        *_table(["Metric", "Default profiles", "Learned quirks"], rows),
        "",
        "Reading the unsafe row: the ground truth labels a day-and-month date as ambiguous "
        "because the static evaluation assumes the supplier's date order is unknown. Once the "
        "system has learned that a supplier writes month first, it reads that date correctly and "
        "accepts it, but the label has not changed. Those lines count as unsafe by the ground "
        "truth although the value is right; the wrong-value row checks that the value was read "
        "correctly.",
        "",
    ]


def _exceptions(r: EvalResult) -> list[str]:
    rows = []
    for s in r.exception_stats:
        p, rec = s.precision, s.recall
        f1 = 2 * p.rate * rec.rate / (p.rate + rec.rate) if p and rec and p.rate + rec.rate else 0.0
        rows.append([s.exception, str(s.tp), str(s.fp), str(s.fn), fmt(p), fmt(rec), f"{f1:.2f}"])
    header = ["Exception", "TP", "FP", "FN", "Precision", "Recall", "F1"]
    return ["## Per-exception detection", "", *_table(header, rows)]


def _confusion(r: EvalResult) -> list[str]:
    names = list(r.confusion)
    rows = [[t, *(str(r.confusion[t].get(p, 0)) for p in names)] for t in names]
    return [
        "## Route confusion matrix (rows: true route, columns: predicted)",
        "",
        *_table(["true \\ predicted", *names], rows),
        "![confusion matrix](charts/confusion_matrix.png)",
        "",
    ]


def _failures(r: EvalResult) -> list[str]:
    out = ["## Top failures", ""]
    if not r.failures:
        return [*out, "No failures in this run.", ""]
    for i, f in enumerate(r.failures[:10], start=1):
        out += [
            f"**{i}. {f.case_id}**, PO line {f.line}",
            f"- expected: {f.expected}",
            f"- got: {f.got}",
            f"- reason: {f.reason}",
            f"- document: `{f.snippet}`",
            "",
        ]
    return out


def _business(r: EvalResult) -> list[str]:
    per_doc = r.cost_usd / r.n_docs if r.n_docs else 0.0
    return [
        "## Business, cost and latency",
        "",
        f"- Estimated buyer minutes saved per document: **{r.minutes_saved_per_doc:.2f}** "
        "(an estimate from assumed minutes per action in `config.yaml`, not a measurement).",
        f"- Cost: {r.cost_usd:.4f} USD in total, {per_doc:.5f} USD per document.",
        f"- Latency per document: p50 {r.p50_ms:.0f} ms, p95 {r.p95_ms:.0f} ms "
        "(sum of stage times).",
        "",
    ]


def _models(r: EvalResult) -> list[str]:
    if not r.model_comparison:
        return []
    rows = [
        [
            m.model,
            m.status if m.status == "measured" else f"not run: {m.reason}",
            fmt(m.field_accuracy),
            fmt(m.unsafe_auto_accept),
            "" if m.cost_usd_per_doc is None else f"{m.cost_usd_per_doc:.5f}",
        ]
        for m in r.model_comparison
    ]
    header = ["Model", "Status", "Field accuracy", "Unsafe auto-accept", "USD per doc"]
    return ["## Model comparison", "", *_table(header, rows)]


def _week_outcome(point: WeekPoint, target: float) -> str:
    return judge_upper("week", target, point.unsafe_auto_accept).outcome


def _learning(replay: ReplayResult, cfg: Config | None) -> list[str]:
    out = [
        f"## Learning replay (split `{replay.split}`)",
        "",
        "![learning curve](charts/learning_curve.png)",
        "",
    ]
    for label, points in replay.runs.items():
        last = points[-1] if points else None
        line = f"- Operator error rate {label}: {len(points)} weeks"
        if last:
            line += f", final auto-accept rate {fmt(last.auto_accept_rate)}"
            line += f", cumulative unsafe {fmt(last.cumulative_unsafe)}"
        if cfg and points:
            outcomes = [_week_outcome(p, cfg.eval.unsafe_target) for p in points]
            line += (
                f". Weekly target (unsafe <= {cfg.eval.unsafe_target:.0%}, Wilson upper bound): "
                f"{outcomes.count('met')} met, {outcomes.count('point_estimate_met_not_proven')} "
                f"point estimate only, {outcomes.count('missed')} missed"
            )
        out.append(line)
    kinds = [e.kind for e in replay.events]
    out += [
        "",
        f"Events (first non-zero operator error rate): {kinds.count('promote')} promotions, "
        f"{kinds.count('demote')} demotions, {kinds.count('profile_change')} profile changes, "
        f"{kinds.count('rejected')} rejected proposals.",
        "",
    ]
    rejected = [
        [str(e.week), e.supplier_id, e.exception or "", e.reason]
        for e in replay.events
        if e.kind == "rejected"
    ]
    if rejected:
        out += [
            "Rejected proposals:",
            "",
            *_table(["Week", "Supplier", "Exception", "Reason"], rejected),
        ]
    if replay.proposals:
        rows = [
            [
                p.material_id,
                f"{p.current_pct:.1%}",
                f"{p.proposed_pct:.1%}",
                str(p.n_accepted_deviations),
                p.status,
                p.reason,
            ]
            for p in replay.proposals
        ]
        header = ["Material", "Current", "Proposed", "Accepted deviations", "Status", "Reason"]
        out += ["Tolerance proposals (never applied automatically):", "", *_table(header, rows)]
    return out


def _health(health: HealthResult) -> list[str]:
    detected = health.layout_change_detected_after_cases
    found = "not detected" if detected is None else f"detected after {detected} cases"
    rows = [
        [
            str(w.week),
            f"{w.auto_accept_rate:.1%}",
            f"{w.edit_rate:.1%}",
            f"{w.post_accept_changes:.1%}",
            f"{w.calibration_gap:+.1f}",
        ]
        for w in health.weeks
    ]
    alerts = [
        [str(a.week), a.rule, a.supplier_id or "all", a.text, ", ".join(a.case_ids)]
        for a in health.alerts
    ]
    return [
        "## Health",
        "",
        f"Injected layout change: **{found}**.",
        "",
        "![health](charts/health.png)",
        "",
        *_table(
            ["Week", "Auto-accept", "Edit rate", "Post-accept changes", "Calibration gap (points)"],
            rows,
        ),
        *(
            _table(["Week", "Rule", "Supplier", "Alert", "Cases"], alerts)
            if alerts
            else ["No alerts.", ""]
        ),
    ]


def write_report(
    result: EvalResult,
    replay: ReplayResult | None,
    health: HealthResult | None,
    out_dir: Path,
    cfg: Config | None = None,
) -> None:
    """Write eval_report.md, charts/*.png and the three JSON dumps into `out_dir`.

    `cfg` is optional: with it the chart marks the configured confidence threshold and the
    learning section checks the weekly target.
    """
    charts = out_dir / "charts"
    threshold = cfg.routing.auto_accept_min_confidence if cfg else None
    chart_risk_coverage(result, threshold, charts / "risk_coverage.png")
    chart_calibration(result, charts / "calibration.png")
    chart_confusion(result, charts / "confusion_matrix.png")
    dump(result, out_dir / f"eval_{result.split}.json")
    sections = [
        *_summary(result),
        *_targets(result),
        *_severity(result),
        *_baselines(result),
        *_scan(result),
        *_learned(result),
        "## Risk-coverage",
        "",
        "![risk-coverage](charts/risk_coverage.png)",
        "",
        "![calibration](charts/calibration.png)",
        "",
        *_exceptions(result),
        *_confusion(result),
        *_failures(result),
        *_business(result),
        *_models(result),
    ]
    if replay is not None:
        chart_learning(
            replay, cfg.eval.unsafe_target if cfg else None, charts / "learning_curve.png"
        )
        dump(replay, out_dir / f"replay_{replay.split}.json")
        sections += _learning(replay, cfg)
    if health is not None:
        chart_health(health, charts / "health.png")
        dump(health, out_dir / f"health_{result.split}.json")
        sections += _health(health)
    sections += ["## Limits", "", *(f"- {line}" for line in _LIMITS), ""]
    (out_dir / "eval_report.md").write_text("\n".join(sections))
