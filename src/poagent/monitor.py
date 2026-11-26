"""Stage 12: monitoring. Alert rules are code, thresholds come from `cfg.monitoring`.

Monitoring can only push toward more review (the replay demotes a supplier on its alerts). It
never loosens anything. The input is the trail of the replay: one `TrailLine` per line.
"""

import re
from itertools import pairwise
from statistics import median
from typing import Literal

from pydantic import BaseModel

from poagent.config import Config
from poagent.eval.metrics import wilson
from poagent.results import HealthAlert, HealthResult, HealthWeek

_FIVE = 5  # an alert links to its five most affected cases


class TrailLine(BaseModel):
    """What the replay saw for one line: the system's route and what the human did."""

    seq: int  # position of the case in the stream (0, 1, 2, ...)
    week: int
    case_id: str
    supplier_id: str | None
    layout: str | None = None  # truth layout: evaluation only, never read by the alert rules
    auto: bool  # the system auto-accepted the line
    human_action: Literal["accepted", "edited", "rejected"] | None = None  # None: nobody looked
    seconds: float | None = None
    confidence: float
    read_ok: bool
    changed_after_accept: bool = False  # an auto-accepted line a human later corrected
    fingerprint: tuple[str, ...] | None = None  # layout tokens of the text layer; None: none


def _touched(lines: list[TrailLine]) -> list[TrailLine]:
    return [x for x in lines if x.human_action is not None]


def _edited(x: TrailLine) -> bool:
    return x.human_action in ("edited", "rejected")


def _ids(lines: list[TrailLine]) -> list[str]:
    """Up to five distinct case ids, in the order given."""
    return list(dict.fromkeys(x.case_id for x in lines))[:_FIVE]


def _week(week: int, lines: list[TrailLine]) -> HealthWeek:
    auto = [x for x in lines if x.auto]
    touched = _touched(lines)
    gap = sum(x.confidence - x.read_ok for x in lines) / len(lines) * 100
    return HealthWeek(
        week=week,
        auto_accept_rate=len(auto) / len(lines),
        edit_rate=sum(map(_edited, touched)) / len(touched) if touched else 0.0,
        post_accept_changes=sum(x.changed_after_accept for x in auto) / len(auto) if auto else 0.0,
        calibration_gap=gap,
    )


def _week_alerts(week: int, lines: list[TrailLine], cfg: Config) -> list[HealthAlert]:
    """Calibration gap and rubber-stamping, for one week with at least `min_cases` lines."""
    rules = cfg.monitoring
    alerts: list[HealthAlert] = []
    if len(lines) < rules.min_cases:
        return alerts
    gap = _week(week, lines).calibration_gap
    if gap > rules.calibration_gap_points:
        worst = sorted((x for x in lines if not x.read_ok), key=lambda x: -x.confidence)
        text = (
            f"Predicted confidence is {gap:.1f} points above observed accuracy "
            f"(limit {rules.calibration_gap_points})"
        )
        alerts.append(
            HealthAlert(
                week=week, supplier_id=None, rule="calibration_gap", text=text, case_ids=_ids(worst)
            )
        )
    touched = _touched(lines)
    accepted = [x for x in touched if x.human_action == "accepted"]
    near_all = touched and len(accepted) / len(touched) >= 1 - cfg.learning.promote_max_edit_rate
    times = [x.seconds for x in accepted if x.seconds is not None]
    if near_all and times and median(times) < rules.rubber_stamp_seconds:
        text = (
            f"{len(accepted)} of {len(touched)} accepted, median {median(times):.1f}s "
            f"(limit {rules.rubber_stamp_seconds}s)"
        )
        fastest = sorted(accepted, key=lambda x: x.seconds or 0.0)
        alerts.append(
            HealthAlert(
                week=week, supplier_id=None, rule="rubber_stamp", text=text, case_ids=_ids(fastest)
            )
        )
    return alerts


def _first_weeks(lines: list[TrailLine], cfg: Config) -> set[int]:
    """The supplier's own first `baseline_weeks` weeks in the stream: its baseline."""
    return set(sorted({x.week for x in lines})[: cfg.monitoring.baseline_weeks])


def _edit_jump_alerts(
    supplier_id: str, lines: list[TrailLine], cfg: Config
) -> list[tuple[HealthAlert, int]]:
    """Rolling edit rate against the supplier's baseline; (alert, stream position).

    Alert when the Wilson lower bound of the last `min_cases` touched lines is above
    `edit_rate_jump_factor` x the baseline rate (floor `promote_max_edit_rate`): the recent rate
    is then above the limit with high confidence, not just by chance in a small window.
    """
    rules = cfg.monitoring
    touched = _touched(sorted(lines, key=lambda x: x.seq))
    first_weeks = _first_weeks(lines, cfg)
    base = [x for x in touched if x.week in first_weeks]
    if len(base) < rules.min_cases:
        return []
    base_edits = sum(map(_edited, base))
    floor = cfg.learning.promote_max_edit_rate
    limit = rules.edit_rate_jump_factor * max(base_edits / len(base), floor)
    alerts, firing = [], False
    for end in range(rules.min_cases, len(touched) + 1):
        window = touched[end - rules.min_cases : end]
        if window[-1].week in first_weeks:
            continue
        recent = wilson(sum(map(_edited, window)), len(window), cfg.eval.wilson_z)
        firing, was_firing = recent.low > limit, firing
        if not firing or was_firing:
            continue
        text = (
            f"{recent.k} of {recent.n} recent lines edited ({recent.rate:.0%}, Wilson "
            f"{recent.low:.1%} to {recent.high:.1%}); lower bound above {limit:.1%} = "
            f"{rules.edit_rate_jump_factor} x baseline {base_edits} of {len(base)} "
            f"(floor {floor:.0%})"
        )
        edited = [x for x in reversed(window) if _edited(x)]
        alert = HealthAlert(
            week=window[-1].week,
            supplier_id=supplier_id,
            rule="edit_rate_jump",
            text=text,
            case_ids=_ids(edited),
        )
        alerts.append((alert, window[-1].seq))
    return alerts


def _shape(text: str) -> str:
    """Abstract text: no spaces, digits to 9, letters to a, layout punctuation kept, no repeats."""
    shape = re.sub(r"[^\W\d_]", "a", re.sub(r"\d", "9", "".join(text.split())))
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a9:·|%+]", "", shape))


def layout_fingerprint(attachment_text: str) -> frozenset[str]:
    """Template tokens of a document (line shapes, line starts and their order), never values."""
    lines = [x for x in attachment_text.splitlines() if x.strip()]
    starts = [_shape("".join(x.split()[:2])) for x in lines]
    return frozenset(
        {f"line:{_shape(x)}" for x in lines}
        | {f"start:{x}" for x in starts}
        | {f"next:{a}>{b}" for a, b in pairwise(starts)}
    )


def layout_similarity(a: frozenset[str], b: frozenset[str]) -> float:
    """Jaccard overlap of two fingerprints; two empty fingerprints are identical."""
    union = a | b
    return len(a & b) / len(union) if union else 1.0


def _drift_alerts(
    supplier_id: str, lines: list[TrailLine], cfg: Config
) -> list[tuple[HealthAlert, int]]:
    """`layout_drift_min_docs` documents in a row unlike every baseline document of the supplier.

    Only documents with a text layer have a fingerprint; the others are skipped and do not break
    a streak. A document similar to the baseline ends the streak.
    """
    rules = cfg.monitoring
    by_case = {x.case_id: x for x in sorted(lines, key=lambda x: x.seq)}
    docs = [(x, frozenset(x.fingerprint)) for x in by_case.values() if x.fingerprint is not None]
    first_weeks = _first_weeks(lines, cfg)
    base = [f for x, f in docs if x.week in first_weeks]
    if not base:
        return []
    alerts: list[tuple[HealthAlert, int]] = []
    streak: list[tuple[float, TrailLine]] = []
    for doc, fingerprint in docs:
        best = max(layout_similarity(fingerprint, b) for b in base)
        if doc.week in first_weeks or best >= rules.layout_drift_similarity:
            streak = []
            continue
        streak.append((best, doc))
        if len(streak) != rules.layout_drift_min_docs:
            continue
        found = ", ".join(f"{s:.3f}" for s, _ in streak)
        text = (
            f"{len(streak)} documents in a row match none of the {len(base)} baseline layouts "
            f"(best similarity {found}, in stream order; limit {rules.layout_drift_similarity})"
        )
        worst = [x for _, x in sorted(streak, key=lambda sx: sx[0])]
        alert = HealthAlert(
            week=doc.week,
            supplier_id=supplier_id,
            rule="layout_drift",
            text=text,
            case_ids=_ids(worst),
        )
        alerts.append((alert, doc.seq))
    return alerts


def _post_accept_alerts(lines: list[TrailLine]) -> list[tuple[HealthAlert, int]]:
    """A human correction of an auto-accepted line: one alert per supplier and week."""
    groups: dict[tuple[str, int], list[TrailLine]] = {}
    for x in lines:
        if x.changed_after_accept and x.supplier_id:
            groups.setdefault((x.supplier_id, x.week), []).append(x)
    return [
        (
            HealthAlert(
                week=week,
                supplier_id=supplier,
                rule="post_accept_change",
                text=f"{len(found)} auto-accepted line(s) corrected by a human",
                case_ids=_ids(found),
            ),
            max(x.seq for x in found),
        )
        for (supplier, week), found in sorted(groups.items())
    ]


def layout_change_seq(lines: list[TrailLine]) -> tuple[str, int] | None:
    """(supplier, stream position) of the first case with a layout unlike the supplier's last."""
    last: dict[str, str] = {}
    for x in sorted(lines, key=lambda x: x.seq):
        if x.supplier_id is None or x.layout is None:
            continue
        if last.get(x.supplier_id, x.layout) != x.layout:
            return x.supplier_id, x.seq
        last[x.supplier_id] = x.layout
    return None


def layout_detection_delay(
    change: tuple[str, int] | None, located: list[tuple[HealthAlert, int]]
) -> int | None:
    """Stream cases from the layout change to the first `layout_drift` alert on that supplier."""
    if change is None:
        return None
    supplier, start = change
    hits = [
        seq
        for alert, seq in located
        if alert.rule == "layout_drift" and alert.supplier_id == supplier and seq >= start
    ]
    return min(hits) - start if hits else None


def health(trail: list[TrailLine], cfg: Config) -> HealthResult:
    """Weekly numbers, rule-based alerts with case ids, and detection of the layout change."""
    by_week: dict[int, list[TrailLine]] = {}
    for x in trail:
        by_week.setdefault(x.week, []).append(x)
    weeks = [_week(w, lines) for w, lines in sorted(by_week.items())]
    alerts = [a for w, lines in sorted(by_week.items()) for a in _week_alerts(w, lines, cfg)]
    by_supplier: dict[str, list[TrailLine]] = {}
    for x in trail:
        if x.supplier_id:
            by_supplier.setdefault(x.supplier_id, []).append(x)
    located = _post_accept_alerts(trail)
    for supplier, lines in sorted(by_supplier.items()):
        located += _edit_jump_alerts(supplier, lines, cfg) + _drift_alerts(supplier, lines, cfg)
    alerts += [a for a, _ in located]
    return HealthResult(
        weeks=weeks,
        alerts=sorted(alerts, key=lambda a: (a.week, a.rule, a.supplier_id or "")),
        layout_change_detected_after_cases=layout_detection_delay(
            layout_change_seq(trail), located
        ),
    )
