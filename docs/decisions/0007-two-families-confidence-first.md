# 0007: Two exception families; confidence first; record is not accept

Date: 2026-11-21
Status: Accepted

## Context

Two different questions were mixed together: "did we read the document right?" and "is what it says acceptable?". A date read with 99% confidence can still be too late, and a date read with 60% confidence tells us nothing about lateness. A late confirmation that is never written to the ERP also leaves a silent wrong date behind, because planning keeps trusting the old one.

## Decision

1. Exceptions belong to one of two families. **Deviation:** we understood the document and it differs from the PO; rules and tolerances decide. **Interpretation:** we are not sure what it says; confidence decides.
2. Inside `decide()` the order is: hard blocks, confidence gate, rules, supplier mode. Rules are never applied to a guess; the result may be shown as a hint.
3. **Record is not accept.** Once the confidence gate is passed, the confirmed date and quantities are always recorded as confirmations. Accepting them is a separate, human-visible step with a status. The PO price is never overwritten and a PO quantity is never reduced. Unconfirmed quantity stays open.

## Alternatives considered

- **One score for everything:** simpler, but a clearly read but unacceptable value and a badly read value need different responses (alert versus ask a human).
- **Let the LLM judge acceptability:** violates ADR 0004 and cannot be tested deterministically.
- **Update the ERP only after a human accepts:** safe, but it keeps the old date visible to planning while the decision is pending.

## Consequences

- More exception types (`SPLIT_DELIVERY`, `SHORT_CONFIRMATION`, `AMBIGUOUS_DATE`, `AMBIGUOUS_NUMBER`) and a `date_status` field in the mock ERP.
- Milestone M3 tests `decide()` twice: with confidence 1.0 (rules only) and with low confidence (the gate).
- The allowed delay is set by the material's criticality, not per PO.
