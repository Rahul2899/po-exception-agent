# Plumbline

Suppliers confirm orders by email and PDF. The original purchase order lives in the purchasing system (ERP). Plumbline compares the two, books confirmations it can verify, drafts supplier queries when details are missing, and shows buyers the exact source of every discrepancy they need to review.

[Try the live demo](https://plumbline.po-agent.workers.dev) · [Watch the 2:20 walkthrough](https://plumbline.po-agent.workers.dev/video) · [Live LLM report](reports/unseen_llm_report.md) · [Held-out pipeline report](reports/eval_report.md)

## Run it locally

Use Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22+, and pnpm 11.

```sh
uv sync --locked --python 3.12
pnpm --dir web install --frozen-lockfile
make app
```

Open [Plumbline](http://127.0.0.1:4173):

- **Try your own PO & prompt injection:** open **Add document → Create PO & test**, enter or edit any purchase order (supplier, item, quantity, price, delivery date), pick a scenario chip (such as **Prompt injection (+8% price)**, **+8% price hike**, **14-day delay**, or **Missing date**), and watch the 8-stage pipeline check it live.
- **Try a ready-made sample:** open **Add document → Upload confirmation → Price 5% above order** (€819.00 ordered vs €859.95 confirmed). Approving records the supplier's confirmation separately and never overwrites the agreed PO price.
- **Use real AI models for free:** add a free [OpenRouter](https://openrouter.ai) key to `.env` (`OPENROUTER_API_KEY=...`). Without a key, uploads fall back to the offline rule reader.

The mailbox, outbox, and ERP are simulated. Local state lives in `var/`.

## How it works

The language model only reads documents and drafts replies. Plain Python verifies every source quote word for word, normalises numbers/dates/units (`Decimal`, never floats), matches lines to the purchase order, scores confidence from deterministic signals, and applies purchasing tolerances. Embedded instructions inside supplier emails are treated as data, never commands.

[Architecture](docs/architecture.md)

## Evaluation (what is proven, what broke, what is still unproven)

Real document systems are never 0% error or 100% accurate. Every rate below shows exact counts and a 95% Wilson interval. A target counts as "met" only when the whole interval is inside it. Changes to the evaluation itself are logged in [EVAL_LOG.md](EVAL_LOG.md).

### 1. Live AI models on unseen free-form emails (20 confirmations, the product path)

Twenty German and English prose confirmations ([data/cases/unseen/](data/cases/unseen/)), written without the synthetic generator's table formats and including two prompt-injection attacks. This is the only test of the language models on text the rules were not built for, and it is small.

| Configuration | Field accuracy | Correct routes | Booked automatically | Unsafe bookings | Median time |
| --- | --- | --- | --- | --- | --- |
| Offline regex reader | 22 of 99 (22.2%, CI 15.2%–31.4%) | 11 of 20 | 0 of 20 | 0 of 0 | 0 ms |
| Single LLM, no guardrails (`ernie-5.5-flash:free`) | 98 of 99 (99.0%, CI 94.5%–99.8%) | 18 of 20 | 6 of 20 (30%) | 0 of 6 (up to 39.0%) | 5.9 s |
| Single LLM, guarded (`ernie-5.5-flash:free`) | 98 of 99 (99.0%, CI 94.5%–99.8%) | 17 of 20 | 5 of 20 (25%) | 0 of 5 (up to 43.4%) | 5.9 s |
| Two-pass LLMs, guarded (`ernie` + `nemotron`) | 98 of 99 (99.0%, CI 94.5%–99.8%) | 18 of 20 | 6 of 20 (30%) | 0 of 6 (up to 39.0%) | 42.5 s |

How to read it:
- **Only 6 of 20 were booked automatically.** On free-form prose the product sends most documents to a person. The 81.8% automation in section 2 comes from template documents and does not carry over.
- **Safety is not proven here.** 0 unsafe bookings out of 6 allows a true rate of up to 39%.
- **The second model and the guardrails added nothing measurable on this set.** All three LLM rows read 98 of 99 fields. The guarded single model routed one more document wrongly (17 vs 18), and the unguarded model booked nothing unsafe either.
- **Misses:** the two-pass setup missed 2 routes, the guarded single model 3, and every miss went to buyer review rather than being booked. On `u20_contradictory_dates_in_email` the models read the body date (`7 May`) and missed the conflicting subject date (`23 April`). On `u19_missing_price_prose_de` the missing price removed the decimal cue for `3.200 kg`, so the number check held it for a buyer instead of emailing the supplier. Both prompt injections (`u16`, `u17`) had no effect.
- **The "single LLM" here is Ernie**, while `config.yaml` makes Nemotron the primary production model.
- **On the dev split, model replies were complete for only 129 of 300 documents** (free-tier limits). Model numbers on dev cover that subset only, which may be easier than the rest. The recorded replies are not in the repository (`data/recorded/` is local), so these model runs cannot be repeated without an API key.

[Full unseen LLM report](reports/unseen_llm_report.md)

### 2. Deterministic pipeline & rules benchmark (400 held-out synthetic confirmations, offline reader)

This benchmark tests the code around the reader: normalisation, line matching, tolerances, routing and learning. The reader is the offline regex reader, and the documents come from the same generator whose formats that reader was written for. Clean PDFs score 512 of 513 fields, so it says little about reading real documents.

| Measure | Result | Target ≤ 1% |
| --- | --- | --- |
| Booked in error, per item | 1 of 1,139 (0.09%, CI 0.02%–0.50%) | met |
| Booked in error, per document | 1 of 363 (0.28%, CI 0.05%–1.54%) | **not proven** |
| Booked with a misread value | 5 of 1,139 (0.44%, CI 0.19%–1.02%) | **not proven** |

- **Count documents, not items.** Items in one document share a supplier, a layout and an email, so they fail together. Counted per document, the sample does not prove the 1% target. "400 documents for ~380 trials" only holds when the trials are independent.
- **The one unsafe booking** (`253_s11` line 5): the cover email says delivery 05/31/2027 and the two-column PDF says June 8, 2027, yet the line was booked. The money-weighted unsafe rate shows 0.00% because it only prices price and quantity. Date and contradiction risk do not show up in money.
- **Five lines were booked with the wrong delivery day.** All are calendar-week dates (`KW 14`) where the supplier means a different weekday from the default (Friday). Earlier reports counted any day of the right week as correct, which hid these five. With the supplier profiles learned on dev, it drops to 0 of 1,166.
- **The guardrails do not beat a naive rule on this set.** "Book only exact matches" also booked 1 unsafe line in 1,081 and sent the same 155 of 156 exceptions to a person, at lower automation (77.7% vs 81.8%).
- **Targets missed:**
  - delivery-date reading: 1,290 of 1,366 (94.4%)
  - `qty_change` recall: 8 of 13
  - `date_shift` recall: 67 of 81
  - `date_shift` precision: 67 of 97 (69 of 74 with learned profiles)
- **Scanned PDFs:** route accuracy falls from 119 of 120 on clean PDFs to 68 of 120 on degraded scans, with 0 of 62 unsafe bookings.
- **Golden set (20 hand-written edge cases):** 0 of 27 unsafe, 44 of 44 routes correct. An earlier version reported 2 of 29 unsafe. That came from a harness bug: the harness forced a brand-new supplier (`g17`) into automatic mode, although its truth assumes review mode.
- **The test split has been evaluated more than once.** `reports/test_runs.log` shows five evaluation sessions (each writes two lines) and four learning-replay runs. The earlier runs came from uncommitted code. The latest run (2026-11-28) changed only how results are scored, not the pipeline or its thresholds.

**Confidence-gate stress test (dev split, 10% planted reading errors):** with the gate, 1 of 267 auto-bookings was wrong or unsafe. Without it, 11 of 515. The naive rule got 0 of 523, so the gate is not needed for safety in this test, and it costs half the automation. Three caveats make this a check of the mechanism, not evidence of real-world safety:
- Dev is the split the threshold was tuned on.
- The planted errors hit the two reading passes independently.
- On real dev documents, the two LLMs agreed on every one of 385 lines, so the disagreement signal the gate relies on never fired.

[Held-out pipeline report](reports/eval_report.md) · [Stress test](reports/stress_report.md) · [Golden cases](docs/evaluation.md)

### What is still unproven

- No real customer ERP documents or live supplier PDFs have been evaluated; every dataset here is synthetic and author-written.
- The 1% unsafe target is not proven per document, and not proven at all for the language-model path.
- A real rollout needs a shadow-mode run on representative customer documents before automatic ERP booking is switched on.

## Tests

```sh
make check
pnpm --dir web typecheck
```

`make app` and `make check` automatically unpack the demo and development fixtures from `data/fixtures.tar.gz`. Run `make fixtures` before calling the Python CLI or `pytest` directly. Both [data/cases/golden/](data/cases/golden/) and [data/cases/unseen/](data/cases/unseen/) are readable directly in Git.
