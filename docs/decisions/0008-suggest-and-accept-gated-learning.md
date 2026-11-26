# 0008: Suggest and accept; learning only through a gate

Date: 2026-11-21
Status: Accepted

## Context

The goal is a system buyers can trust and that needs less review over time. Letting a system change itself from feedback is the risky part: one wrong correction can spread, and the behaviour can no longer be evaluated against a fixed baseline.

## Decision

1. **Suggest and accept.** For each line the buyer sees a pre-filled suggestion built from the last few decisions for the same supplier and situation, and presses Accept, Edit or Reject. Every action is stored as a decision trace.
2. **Learning is limited.** The loop can change only supplier mode (`review` to `auto`), supplier profile values (date locale, which weekday "KW" means, price-per-100 habit) and the calibration table. It never changes model weights, prompts, tolerances or routing rules.
3. **The gate.** A change takes effect only if a replay of the frozen golden and dev sets shows no new unsafe auto-accept. Changes are logged with their justifying traces and can be reverted in one click. A contrary correction demotes a supplier back to `review` immediately.
4. **Monitoring** is rule-based code with an LLM-written explanation. It can only move behaviour toward more review.
5. **Against rubber-stamping:** evidence is shown next to the changed field, a share of auto-accepted lines still goes to a human, and time-to-accept is tracked.

## Alternatives considered

- **Fine-tune or re-prompt automatically:** hard to evaluate, hard to roll back, and it can drift.
- **Embedding search over past cases:** more flexible, but a plain lookup by supplier and exception type is enough and is easier to explain and test.
- **No learning:** simplest, but it drops the part of the problem that makes autopilot trustworthy.

## Consequences

- The synthetic data needs a time-ordered stream, supplier quirks and an operator simulator (section 8 of the spec).
- Two new milestones (M9 replay, M10 monitoring), about ten extra hours.
- A new failure to measure: buyers accepting suggestions without reading. The monitoring page and audit sample address it.
