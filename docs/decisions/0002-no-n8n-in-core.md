# 0002: No n8n in the core pipeline

Date: 2026-11-21
Status: Accepted

## Context

n8n is a strong tool for wiring services together (mailboxes, webhooks, APIs), and I use it in production. This project, though, is judged on how reliably it decides and how honestly that's measured: fixed test sets, repeatable runs, unit tests on every rule, regression checks in CI.

## Decision

The core pipeline (extract, verify, normalise, match, decide, confidence, draft) and the evaluation are plain Python. n8n is not used in the core.

## Alternatives considered

- **Pipeline built in n8n:** quick to demo, but rules spread across nodes are hard to unit test, diff in Git, and run 200 times in a row for evaluation.
- **n8n for ingestion only:** a sensible production pattern (watch a mailbox, send each confirmation to the pipeline's API). Not needed for a synthetic-data demo. Listed in `IDEAS.md`.

## Consequences

- Every decision is testable and reviewable as code.
- If asked "how would this run in production?", the answer is: an n8n or similar flow handles the mailbox and calls this pipeline as a service.
