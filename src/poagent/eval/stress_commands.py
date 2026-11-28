"""`poagent stress`: run the fault-injection test on dev and write JSON, markdown and a chart."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import structlog
import typer

from poagent.config import load_config
from poagent.eval.report import dump
from poagent.eval.stress import FULL, NAIVE, NO_EVIDENCE, NO_GATE, SINGLE, stress
from poagent.eval.stress_schema import ConfigRow, RateRow, StressResult
from poagent.results import Interval

log = structlog.get_logger()
_COLOURS = ["#1b6ca8", "#d1495b", "#2e8b57", "#8d6e63", "#7b5ea7"]
_LIMITS = [
    "This runs on dev, the split the confidence threshold and the calibration were fitted on, so "
    "it is optimistic; it is a check of the mechanism, not a held-out result.",
    "Here the confidence gate catches faults mostly because the two passes disagree, and the "
    "faults hit each pass independently. On real model replies for dev (reports/model/"
    "compare_dev.json) the two passes agreed on every line both read, so that disagreement "
    "never fired on real data.",
    "The faults are simulated: five fields are damaged by four fixed recipes, independently and "
    "at random. Real model errors are correlated, depend on the layout and are not uniform over "
    "fields, so the absolute numbers here do not predict real error rates.",
    "Both passes damage the same fault-free reading of one extractor. Two real models would also "
    "share some mistakes (a misread scan), which this test cannot show.",
    "The extractor is the offline rule extractor on synthetic documents. 'Caught' means sent to a "
    "human; it includes harmless faults (a dropped unit or item code that the system could do "
    "without), so look at 'wrong value auto-accepted' for harm.",
    "Lines are lined up with truth on the fault-free extract (a fault must not change which truth "
    "line a line is). 'At risk' means the fault-free system auto-accepts that line.",
    "The configurations are re-decided from one run per rate: extraction, matching and "
    "normalisation are shared, and the earlier-confirmation history comes from the full system.",
    "A hallucinated quote is the real quote with the value replaced; it is not checked against "
    "the document text, so in rare cases it could coincide with real text.",
    "Dev only: the calibration table was fitted on dev, so these numbers are in-sample for it.",
]


def _cell(iv: Interval) -> str:
    """'k/n (rate, low to high)': counts and the Wilson interval, never a bare percentage."""
    if iv.n == 0:
        return "0/0 (no data)"
    return f"{iv.k}/{iv.n} ({iv.rate:.1%}, {iv.low:.1%} to {iv.high:.1%})"


def _table(row: RateRow) -> list[str]:
    head = "| configuration | auto-accept rate | unsafe route | wrong value | either |"
    tail = " corrupted lines caught | corrupted and wrongly accepted | money wrongly accepted |"
    lines = [head + tail, "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    lines += [
        f"| {c.config} | {_cell(c.auto_accept_rate)} | {_cell(c.unsafe_route)} | "
        f"{_cell(c.wrong_value)} | {_cell(c.unsafe_any)} | {_cell(c.corrupted_caught)} | "
        f"{_cell(c.corrupted_wrong)} | {c.value_weighted_unsafe:.4%} |"
        for c in row.configs
    ]
    return lines


def _kind_table(row: RateRow) -> list[str]:
    kinds = list(row.faults_injected)
    lines = ["| lines at risk caught, by fault kind | " + " | ".join(kinds) + " |"]
    lines.append("| --- |" + " --- |" * len(kinds))
    lines += [
        f"| {c.config} | "
        + " | ".join(f"{c.caught_by_kind[k].k}/{c.caught_by_kind[k].n}" for k in kinds)
        + " |"
        for c in row.configs
    ]
    return lines


def _section(row: RateRow) -> list[str]:
    faults = ", ".join(f"{k} {v}" for k, v in row.faults_injected.items())
    out = [
        f"## Fault rate {row.rate:.0%}",
        "",
        f"{row.n_lines} lines scored. Faults injected (both passes): {faults}. "
        f"{row.lines_corrupted} lines corrupted in pass A, {row.lines_at_risk} of them at risk "
        "(the fault-free system auto-accepts them).",
        "",
        *_table(row),
        "",
        *_kind_table(row),
        "",
        f"Full system, at-risk lines, first safeguard that stopped each: {row.catch_breakdown}.",
        f"Safeguards that fire on at-risk lines (overlapping): {row.signals_fired}.",
        f"Auto-accepted despite a fault: {row.slipped}.",
        f"Re-deciding the full system differs from its real run in {row.reproduction_mismatches} "
        "cases (0 means the re-derivation is faithful).",
    ]
    worst = [f"- {c.config}: {c.worst_miss}" for c in row.configs if c.worst_miss]
    return [*out, "", "Worst single miss per configuration:", *worst, ""]


def _apart(better: Interval, worse: Interval) -> bool:
    """True when the two Wilson intervals do not overlap (the difference is not just noise)."""
    return better.high < worse.low


def _compare(name: str, full: ConfigRow, other: ConfigRow) -> str:
    a, b = other.unsafe_any, full.unsafe_any
    counts = f"{name}: {a.k} of {a.n} wrong or unsafe auto-accepts against {b.k} of {b.n}"
    if _apart(b, a):
        return f"{counts}; the full system is clearly better (intervals do not overlap)."
    if _apart(a, b):
        return f"{counts}; the full system is clearly worse (intervals do not overlap)."
    if a.rate > b.rate:
        return f"{counts}; the full system is lower but the intervals overlap (not proven)."
    if a.rate < b.rate:
        return f"{counts}; the full system is higher, the intervals overlap (not proven)."
    return f"{counts}; no difference."


def _reading(result: StressResult) -> list[str]:
    """Plain statements computed from the numbers; they say 'not proven' where intervals overlap."""
    top, base = result.rates[-1], result.rates[0]
    by = {c.config: c for c in top.configs}
    floor = {c.config: c for c in base.configs}
    out = [
        f"At fault rate {base.rate:.0%} the configurations differ in automation: auto-accepted "
        + ", ".join(f"{n} {floor[n].auto_accept_rate.k}" for n in floor)
        + f" of {base.n_lines} lines. Wrong or unsafe auto-accepts at rate 0: "
        + ", ".join(f"{n} {floor[n].unsafe_any.k}" for n in floor)
        + " (extractor errors that exist without any injected fault).",
        f"At fault rate {top.rate:.0%}, comparing each configuration with the full system:",
        *(f"- {_compare(n, by[FULL], by[n])}" for n in (NO_GATE, NO_EVIDENCE, SINGLE, NAIVE)),
        "- Unsafe route (a line that truly needed a human was auto-accepted): "
        + ", ".join(f"{n} {by[n].unsafe_route.k}" for n in by)
        + ".",
    ]
    full = by[FULL]
    slip = top.slipped
    out.append(
        f"The full system auto-accepted {slip['lines']} corrupted at-risk lines; "
        f"{slip['value_wrong']} of them carry a wrong value, and the two passes disagreed on "
        f"{slip['value_wrong_and_passes_disagreed']} of those {slip['value_wrong']} "
        f"(on {slip['passes_disagreed']} of all {slip['lines']})."
    )
    weak = [f"{k} {iv.k} of {iv.n}" for k, iv in full.caught_by_kind.items() if iv.k < iv.n]
    out.append(
        "Corrupted at-risk lines caught by the full system, where not all: "
        + "; ".join(weak or ["all"])
        + "."
    )
    return out


def write_stress_report(result: StressResult, out_dir: Path) -> None:
    """reports/stress_report.md: a table per rate, the reading and the limits."""
    head = [
        "# Stress test: what each safeguard buys",
        "",
        f"Split {result.split}, extractor `{result.extractor}` with injected faults, "
        f"{result.n_docs} documents, seed {result.seed}. Every rate is `k/n (rate, 95% Wilson "
        "interval)`. Among automatically accepted items, an unsafe route is one that needed "
        "buyer review or supplier follow-up. A wrong value means the system misread at least "
        "one field used to make the decision.",
        "",
    ]
    reading = ["## Reading", "", *_reading(result), ""]
    limits = ["## Limits", "", *(f"- {x}" for x in _LIMITS), ""]
    body = [line for row in result.rates for line in _section(row)]
    (out_dir / "stress_report.md").write_text("\n".join([*head, *reading, *body, *limits]))


def write_stress_chart(result: StressResult, path: Path) -> None:
    """Unsafe or wrong auto-accept rate with Wilson bars against the injected fault rate."""
    fig, ax = plt.subplots(figsize=(8, 4.5))
    names = [c.config for c in result.rates[0].configs]
    for i, name in enumerate(names):
        points = [
            next(c for c in row.configs if c.config == name).unsafe_any for row in result.rates
        ]
        x = [row.rate * 100 + (i - 2) * 0.12 for row in result.rates]
        rate = [p.rate * 100 for p in points]
        err = [
            [r - p.low * 100 for r, p in zip(rate, points, strict=True)],
            [p.high * 100 - r for r, p in zip(rate, points, strict=True)],
        ]
        ax.errorbar(x, rate, yerr=err, marker="o", capsize=3, label=name, color=_COLOURS[i])
    ax.set_xlabel("injected fault rate (% of fields, each pass)")
    ax.set_ylabel("auto-accepted lines wrong or unsafe (%), 95% Wilson")
    ax.set_title("Stress test, dev split")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def cmd_stress(split: str) -> None:
    """Run the stress test on dev (never test) and write its JSON, markdown report and chart."""
    if split != "dev":
        typer.echo(
            f"The stress test runs on the dev split only (got '{split}'): "
            "it must never touch the test split.",
            err=True,
        )
        raise typer.Exit(2)
    cfg = load_config()
    root = Path(cfg.data.root)
    reports = root.parent / "reports"
    result = stress(split, cfg, root)
    dump(result, reports / f"stress_{split}.json")
    write_stress_report(result, reports)
    write_stress_chart(result, reports / "charts" / "stress_unsafe.png")
    log.info("stress done", split=split, rates=[r.rate for r in result.rates])
