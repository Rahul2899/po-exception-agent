# 0006: Confidence from signals, calibrated, not self-reported

Date: 2026-11-21
Status: Accepted

## Context

Auto-accept depends on confidence. A model's own stated confidence is not reliably related to whether it's right.

## Decision

Confidence is computed in code from observable signals: evidence verified, agreement between two extraction passes, match method and score, normalisation flags, and distance from tolerance edges. The raw score is then calibrated on the dev split (isotonic regression or a lookup table) so that 0.9 means about 90% correct. Calibration is reported on the test split only.

## Alternatives considered

- **Ask the model for a confidence number:** simple, but poorly calibrated and not explainable.
- **Token log-probabilities:** not available for every model on OpenRouter, and hard to map to field-level correctness.

## Consequences

- Every confidence value comes with the signals that produced it, which the review UI shows.
- The auto-accept threshold is chosen from the risk-coverage curve on dev, not guessed.
- Two extraction passes roughly double extraction cost; the cache keeps re-runs free.
