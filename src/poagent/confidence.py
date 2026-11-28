"""Stage 7: confidence from observable signals, then calibrated (ADR 0006). Pure.

The weights below are a starting point, not truth: `fit_calibration` maps the raw score to the
share of lines that were really right on the dev split, so "0.9" means about 90% correct.
"""

from bisect import bisect_left
from typing import Self

from pydantic import BaseModel, model_validator

from poagent.models import ConfidenceSignals

_WEIGHTS = {"verified": 0.3, "match": 0.4, "agree": 0.3}
_UNSURE_AGREEMENT = 0.9  # one pass only: no disagreement seen, but no confirmation either
_UNVERIFIED_CAP = 0.6  # SPEC stage 7: all fields verified is required for more than 0.8
_DISAGREEMENT_CAP = (
    0.6  # two independent passes disagree: at least one is wrong (a rule, not fitted)
)
_NEAR_TOLERANCE = 0.05
_MATCH = {"ref": 1.0, "code": 1.0, "alias": 0.97, "none": 0.0}
_FLAG_PENALTY = {
    "ambiguous_number": 0.5,
    "unparseable_number": 0.5,
    "format_ambiguous": 0.5,
    "unparseable_date": 0.5,
    "invalid_date": 0.5,
    "before_po_date": 0.4,
    "unknown_unit": 0.5,
    "unknown_currency": 0.3,
    "ocr_text": 0.25,
    "year_inferred": 0.12,
    "from_calendar_week": 0.12,
    "price_per_100": 0.02,
}


class CalibrationTable(BaseModel):
    """A step function raw -> calibrated: block i covers raw scores up to bounds[i]."""

    bounds: list[float] = []
    values: list[float] = []

    @model_validator(mode="after")
    def _is_monotone(self) -> Self:
        if len(self.bounds) != len(self.values):
            raise ValueError("bounds and values must have the same length")
        if self.bounds != sorted(self.bounds) or self.values != sorted(self.values):
            raise ValueError("bounds and values must be non-decreasing")
        if any(not 0 <= v <= 1 for v in self.values):
            raise ValueError("calibrated values must lie in 0..1")
        return self

    def apply(self, raw: float) -> float:
        """The calibrated value for a raw score; an empty table changes nothing."""
        if not self.bounds:
            return raw
        return self.values[min(bisect_left(self.bounds, raw), len(self.values) - 1)]


def _raw_score(signals: ConfidenceSignals) -> float:
    """Weighted mean of the positive signals, minus penalties for flags and tolerance edges."""
    match = _MATCH.get(signals.match_method, 0.95 * signals.match_score**10)  # fuzzy: scaled
    agree = _UNSURE_AGREEMENT if signals.passes_agree is None else signals.passes_agree
    parts = {"verified": float(signals.all_verified), "match": match, "agree": agree}
    score = sum(_WEIGHTS[k] * v for k, v in parts.items()) / sum(_WEIGHTS.values())
    score -= sum(_FLAG_PENALTY.get(f, 0.0) for f in set(signals.flags))
    score -= _NEAR_TOLERANCE if signals.near_tolerance else 0.0
    return min(score, _cap(signals))


def _cap(signals: ConfidenceSignals) -> float:
    """The ceiling a rule sets (unverified quote, missing or disagreeing pass); 1.0 if none."""
    disagree = signals.passes_agree is not None and signals.passes_agree < 1.0
    if signals.second_pass_missing or disagree:
        return _DISAGREEMENT_CAP
    return 1.0 if signals.all_verified else _UNVERIFIED_CAP


def line_confidence(signals: ConfidenceSignals, table: CalibrationTable | None = None) -> float:
    """Confidence in 0..1 that the line was read correctly; never the model's own claim.
    The caps are rules, not fitted: they apply after calibration too, so a fitted table can
    never lift a capped line over the gate."""
    raw = _raw_score(signals)
    calibrated = table.apply(raw) if table else raw
    return min(max(calibrated, 0.0), _cap(signals))


def fit_calibration(pairs: list[tuple[float, bool]]) -> CalibrationTable:
    """Isotonic regression by pooling adjacent violators: raw score -> share really correct."""
    totals: dict[float, list[float]] = {}  # raw score -> [correct, count]
    for raw, correct in pairs:
        found = totals.setdefault(raw, [0.0, 0.0])
        found[0], found[1] = found[0] + correct, found[1] + 1
    blocks: list[list[float]] = []  # each block: [correct, count, highest raw score]
    for raw in sorted(totals):
        blocks.append([*totals[raw], raw])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            top = blocks.pop()
            blocks[-1] = [blocks[-1][0] + top[0], blocks[-1][1] + top[1], top[2]]
    return CalibrationTable(bounds=[b[2] for b in blocks], values=[b[0] / b[1] for b in blocks])
