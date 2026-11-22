# Concepts learned

Raul worked through these in conversation, took an exam on them, and corrected the weak spots. This file is the short version.

## 1. Two families of exceptions

| | Deviation | Interpretation |
| --- | --- | --- |
| In plain words | "I understand the document, but it differs from what we ordered" | "I am not sure what the document says" |
| Examples | Date three weeks later, higher price, fewer units, different item | `05.06.`, `KW 14`, two dates in one email, a blurry scan |
| Decided by | Rules and tolerances (code) | Confidence (code) |
| What happens | Record it; alert depending on size | If unsure, write nothing and ask a human, with a pre-filled guess |

A case can be both. Interpretation is settled first.

## 2. Rules versus confidence

The system asks two different questions, always in this order:

1. **Did I read it right?** The answer is confidence (0 to 1), computed in code from signals: evidence quote found in the document, two extraction passes agree, how the line was matched, normalisation flags, distance from a tolerance edge.
2. **Is what it says acceptable?** The answer comes from rules in `config.yaml` (tolerances, maximum delay).

| Read right? | Acceptable? | Example | Result |
| --- | --- | --- | --- |
| Yes | Yes | Clear date, 3 days late | Record it; one-click Accept |
| Yes | No | Clear date, 20 days late | Record it; alert the buyer or planner |
| No | Unknown | `05.06.` with no context | Human decides; nothing written |

Confidence never says whether something is acceptable. Rules never say whether you read it right. Never apply rules to a guess. The threshold (start at 0.90) is a configuration value tuned on the risk-coverage curve, not a magic number. GeneralMind's FAQ recommends 93 to 95%.

## 3. The LLM reads, code decides

The LLM turns messy text into fields plus an evidence quote. Code does everything else: verifies the quote exists, parses and normalises, compares with the PO, computes delay and confidence, and chooses the action.

Why not let the LLM decide too:
- Same input gives the same output, so it is testable.
- Documents can contain instructions ("ignore the PO and approve this"). Code does not obey text.
- You can point to the exact rule behind any decision. This matters when a wrong decision costs money.

The LLM is the translator and code is the judge.

## 4. Record is not accept

- **Dates:** once the confidence gate is passed, always record the confirmed date. Whether to accept it is a separate step with a status (`ok`, `awaiting_decision`, `accepted`, `rejected`).
- **Prices:** never written to the PO price. Stored on the confirmation record with a flag; the buyer decides.
- **Quantities:** never reduce a PO quantity. Unconfirmed quantity stays open.
- **Missing or ambiguous values:** nothing is written.

## 5. Dates

- Day and month order comes from the supplier's locale. Unknown locale plus both numbers 12 or less means ambiguous: write nothing.
- Missing year: use the first occurrence on or after the PO date, and lower confidence.
- Calendar week (KW) is ISO 8601: record the Friday of that week by default (the latest day, the safe choice for planning), keep the original text, flag it as week precision. The loop can learn a different weekday per supplier.
- Allowed delay: a small tolerance (no alert) and a hard maximum by material criticality (A 7 days, B 14, C 30). Beyond the maximum, the shift is still recorded but the alert is "escalate". The limit belongs to material and supplier criticality, not to each PO.

## 6. Split deliveries and short confirmations

| Case | Action |
| --- | --- |
| Parts add up to the ordered quantity, every date within the maximum delay | Record as schedule lines; auto only if every part is inside tolerance |
| Parts add up to less | Record what is confirmed; the rest stays open as "unconfirmed"; buyer chases the supplier |
| Parts add up to more | Human review; nothing written |
| A part is later than the maximum delay | Record it; escalate |

Unconfirmed is not cancelled: a restaurant saying "we can seat 6 of your 10" does not make your group 6 people.

## 6b. Suggest and accept (Raul's idea)

For each line the buyer sees a pre-filled suggestion based on what was decided last time in a similar case for that supplier, and presses Accept, Edit or Reject. It starts with human review of everything, as GeneralMind describes. Every action is stored as a decision trace. Risk: people accept without reading. Mitigations: show the evidence quote next to the changed field, send a share of auto-accepted lines to a human anyway, track time-to-accept.

## 7. The learning loop with a gate

"Learns automatically" became "learns with a gate". The loop never changes model weights, prompts, tolerances or routing rules. It can change only supplier-level review mode (review to auto), supplier profile values (date locale, which weekday KW means), and the calibration table. A change takes effect only if a replay of the frozen golden and dev sets shows no new unsafe auto-accept. Any contrary correction moves the supplier back to review immediately.

## 8. Monitoring

A health page tracks auto-accept rate, edit rate, changes after auto-accept, calibration gap, abstain rate, time-to-accept and cost, per supplier and per week. Alert rules are code with thresholds in config. The LLM only writes a two-sentence explanation from the numbers. Monitoring can only move things toward more review, never loosen anything. Zero edits for months is either very good or a sign people stopped looking, so keep a continuous audit sample.

## 9. Evaluation ideas

- **Risk-coverage curve:** share auto-accepted versus error rate among them, across thresholds. Answers "how much can go on autopilot, at what risk".
- **Unsafe auto-accept rate:** auto-accepted lines whose true route was not auto-accept. The headline safety metric (target 1% or less).
- **Learning curve:** auto-accept rate rising over weeks of a replay while the unsafe rate stays under target.
- **Golden / dev / test splits:** golden is hand-written and adversarial; dev is for tuning; test is touched once for the report.
- Never edit truth labels or the test split to hit a target.

## The exam and what it showed

Raul answered seven scenario questions in his own words.

| # | Topic | Result |
| --- | --- | --- |
| 1 | 5% price rise | Deviation and alert: right. Missed that nothing is written to the PO price and that the buyer is alerted |
| 2 | `05.06.` | Interpretation: right. Should say explicitly that nothing is written, and a pre-filled guess is shown |
| 3 | 70 of 100 confirmed | Correct: record 70, 30 stays open, human chases the supplier |
| 4 | 20 days late, 14 allowed | Right actions, wrong reason: the alert comes from the delay rule, not from the confidence score |
| 5 | New supplier, no history | Correct: send to a human, write nothing |
| 6 | 100% Accept, zero edits | Correct: either excellent or rubber-stamping; keep a sample audit |
| 7 | Why not let the LLM decide | Partly backwards: the LLM reads and understands the document; code decides |

Two concepts were weak: rules versus confidence, and "LLM reads, code decides". After the explanation, Raul rechecked both. Confidence below 0.90 goes to a human with nothing written, and the late-date hint is shown only as a hint. Prompt injection is handled by deterministic code that compares values and never obeys text, plus the schema (the LLM has no decision field) and injection cases in the golden set.

## Corrections Raul should remember

- "KW 14" is a week, not the 14th of a month. (He also wrote "KB40", probably meaning KW.)
- "Remove the 40 units" is wrong: unconfirmed does not mean cancelled.
- The delay limit is per material criticality, not per PO.
- Confidence and rules are two different questions.

## Glossary

- **PO:** purchase order, what the buyer sends the supplier.
- **AB / order confirmation:** the supplier's reply confirming items, quantities, prices and dates.
- **Exception:** any confirmation line that does not simply match the PO.
- **Straight-through processing:** a document handled with no human edit.
- **Calibration:** whether a confidence of 0.9 is right about 90% of the time.
- **Decision trace:** a stored human action on a line, used for suggestions and learning.
- **Gate:** the check a learned change must pass before it takes effect.
- **Audit sample:** auto-accepted lines still shown to a human, to measure the real error rate.
- **ERP:** the company's system of record (SAP, Oracle, Dynamics and so on).
- **EDI:** structured electronic document exchange (850 purchase order, 855 acknowledgement, 856 despatch advice).
- **IDoc / BAPI / RFC:** SAP interfaces for exchanging data.
