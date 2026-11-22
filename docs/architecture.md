# Architecture

## Context

```
 Supplier email + PDF  ──>  [ PO Exception Agent ]  ──>  Review UI (buyer)
                                   │      ▲
                        reads POs  │      │ writes decisions + audit log
                                   ▼      │
                              Mock ERP (SQLite)
                                   │
                    model calls    ▼
                              OpenRouter API
```

The agent never sends email and never writes to a real system. The mock ERP stands in for SAP or similar.

## Components

| Module | Responsibility | Pure? | Calls LLM? |
| --- | --- | --- | --- |
| `ingest.py` | Read email text and PDF text into `RawDocument` | No (file I/O) | No |
| `llm.py` | The only network client: OpenRouter calls, retries, cache, cost, budget cap | No | Yes |
| `extract.py` | Build the extraction prompt, call `llm.py` twice, parse into `ConfirmationExtract` | No | Via `llm.py` |
| `verify.py` | Check each evidence quote exists in the source text | Yes | No |
| `normalise.py` | Numbers, dates, units, currency to canonical values | Yes | No |
| `match.py` | One-to-one matching of confirmation lines to PO lines | Yes | No |
| `decide.py` | Exceptions and route per line, from config rules | Yes | No |
| `confidence.py` | Score from signals, plus calibration | Yes | No |
| `draft.py` | Supplier email via `llm.py`, then number check | No | Via `llm.py` |
| `erp_mock.py` | Read POs, write decisions and audit log | No (SQLite) | No |
| `pipeline.py` | Wires the stages for one document | No | Indirectly |
| `eval/` | Runs the pipeline on a split, compares with `truth.json`, writes the report | No | Indirectly |
| `synth/` | Generates master data, POs, confirmations and truth with a fixed seed | No | Optional |
| `app/api/` | FastAPI wrapper around `pipeline.py` for the web app (no logic) | No | Indirectly |
| `app/web/` | React frontend: review screen, public demo, evaluation page | No | No |

## Data flow for one document

```
RawDocument
  └─ extract (pass A, pass B) ──> ConfirmationExtract x2
       └─ verify ──> fields marked verified / unverified
            └─ normalise ──> typed values + flags
                 └─ match against PurchaseOrder ──> line pairs + match method + score
                      └─ decide (config) ──> LineDecision (exceptions, route, reasons, diffs)
                           └─ confidence ──> calibrated score; low score blocks AUTO_ACCEPT
                                └─ draft (only ASK_SUPPLIER) ──> checked email draft
                                     └─ DocumentDecision ──> mock ERP + review UI
```

## Two questions, in this order

1. *Did we read it right?* Confidence decides. Below the threshold nothing is written and a human gets a pre-filled guess. ([ADR 0007](decisions/0007-two-families-confidence-first.md))
2. *Is what it says acceptable?* Rules decide: tolerances and limits from `config.yaml`.

Deviations (we understood it, it differs) go through rules. Interpretations (we are not sure what it says) go through confidence. The agent records what the supplier said, but accepting it is a separate decision.

## Around the pipeline

Decision traces store every human action. Suggestions come from similar past traces. A gated loop can move a supplier from `review` to `auto` mode, or propose a profile value such as which weekday "KW" means, but only if a replay of the frozen sets shows no new unsafe auto-accept. A monitoring page watches the numbers and can only move things back toward review. ([ADR 0008](decisions/0008-suggest-and-accept-gated-learning.md))

## Design principles

1. **Language in the model, decisions in code.** Every comparison, calculation and route is plain, tested Python. ([ADR 0004](decisions/0004-llm-extracts-code-decides.md))
2. **Pure core, thin edges.** The modules that decide things have no I/O, so they're fast to test and easy to reason about.
3. **Evidence or it didn't happen.** Every extracted value carries a quote from the source; unverifiable values lower confidence.
4. **Configuration over constants.** Tolerances, thresholds and model IDs live in `config.yaml`.
5. **One door to the network.** `llm.py` owns retries, caching, cost tracking and the budget cap.
6. **Measure before claiming.** Every behaviour change is checked against the dev split and logged.

## Failure handling

| Failure | Behaviour |
| --- | --- |
| Model returns invalid JSON | Retry once with the validation error; then document is `BUYER_REVIEW`, reason "extraction failed" |
| API timeout or rate limit | Exponential backoff up to `max_retries`; then same as above |
| Budget cap reached | Stop the run, write a partial report, exit with a clear message |
| PO number not found | Document is `BUYER_REVIEW`, reason "PO not identified" |
| Ambiguous number or unknown unit | Flag lowers confidence; cannot auto-accept |
| Email draft fails number check | Regenerate once; then use a plain template |
| Date can be read two ways, or has no year | `AMBIGUOUS_DATE`: nothing written, most likely reading shown as the suggestion |
| Supplier confirms less than ordered | Confirmed parts recorded; the rest stays open as "unconfirmed"; buyer alerted |
| Learned change would add an unsafe auto-accept | Gate rejects it; the proposal is logged with the reason |
