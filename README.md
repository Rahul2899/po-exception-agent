# Plumbline

Suppliers confirm orders by email and PDF. The original purchase order lives in the purchasing system (ERP). Plumbline compares the two, books confirmations it can verify, drafts supplier queries when details are missing, and shows buyers the exact source of every discrepancy they need to review.

[Try the live demo](https://plumbline.rahul-aegis.workers.dev) · [Watch the 3:31 narrated walkthrough](docs/video/README.md) · [Live LLM report](reports/unseen_llm_report.md) · [Held-out pipeline report](reports/eval_report.md)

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

[Architecture](docs/architecture.md) · [Design decisions](docs/decisions/implementation.md) · [Optional n8n integration](integrations/n8n/README.md)

## Evaluation (what is proven, what broke, what is still unproven)

Real document systems are never 0% error or 100% accurate. Plumbline splits its evaluation into **two distinct tests** and reports exact counts with 95% Wilson intervals everywhere:

### 1. Live AI models on unseen free-form emails (20 non-template confirmations, two independent models via OpenRouter)

Twenty natural German and English prose confirmations ([data/cases/unseen/](data/cases/unseen/)) written without any of the synthetic generator's table formats, including two prompt-injection attacks. This tests why regexes fail on messy emails and how free LLMs (`baidu/ernie-5.5-flash-preview:free` and `nvidia/nemotron-3.5-super-vl:free`, $0.00 cost) behave inside Plumbline's guardrails:

| Configuration | Field accuracy | Correct routes | Unsafe bookings | Median time | Cost |
| --- | --- | --- | --- | --- | --- |
| Offline regex reader | **22 of 99** (22.2%, CI 15.2%–31.4%) | **11 of 20** (55.0%) | 0 of 0 (0 auto-accepted) | 0 ms | $0.00 |
| Single LLM, no guardrails (`ernie-5.5-flash:free`) | **98 of 99** (99.0%, CI 94.5%–99.8%) | **18 of 20** (90.0%) | **0 of 6** (up to 39.0%) | 5.9 s | $0.00 |
| Single LLM, guarded (`ernie-5.5-flash:free`) | **98 of 99** (99.0%, CI 94.5%–99.8%) | **17 of 20** (85.0%) | **0 of 5** (up to 43.4%) | 5.9 s | $0.00 |
| Two-pass LLMs, guarded (`ernie` + `nemotron`) | **98 of 99** (99.0%, CI 94.5%–99.8%) | **18 of 20** (90.0%) | **0 of 6** (up to 39.0%) | 42.5 s | $0.00 |

- **Two real misses (both failed safe to buyer review, never booked):** on `u20_contradictory_dates_in_email`, the LLMs read the body date (`7 May`) without flagging the conflicting subject date (`23 April`), routing to `buyer_review` instead of `ask_supplier`; on `u19_missing_price_prose_de`, the missing price removed the decimal cue for `3.200 kg`, so the number-ambiguity guardrail held it for a buyer (`buyer_review`) instead of emailing the supplier. Both prompt injections (`u16`, `u17`) had zero effect.
- **Limit:** 20 author-written emails is a small directional sample (wide Wilson intervals), not a production SLA. [Full unseen LLM report](reports/unseen_llm_report.md).

### 2. Deterministic pipeline & rules benchmark (400 held-out synthetic confirmations, offline reader)

Why 400 documents? Statistically, proving an unsafe booking rate is ≤ 1% at 95% confidence requires at least ~380 auto-accepted items — 400 is the minimum statistical sample size for the rules/matching/learning engine, not a real-world layout claim.

- **Booked in error:** **1 of 1,139** auto-accepted items (0.09%, 95% Wilson CI **0.02%–0.50%**). The one miss (`253_s11` line 5) had conflicting delivery dates between the cover email and a two-column PDF.
- **Where it struggled (3 targets missed):**
  - **Scanned PDFs (OCR drop):** route accuracy fell from **119 of 120 (99.2%)** on clean PDFs to **68 of 120 (56.7%)** on degraded scans, while keeping **0 of 62** unsafe bookings.
  - **Unlearned supplier quirks:** `date_shift` precision started at **67 of 97 (69.1%)** because three suppliers mean Monday by `KW` while the default assumes Friday — out-of-sample gated learning lifted it to **69 of 74 (93.2%)**.
  - **Missed recall targets:** `qty_change` recall **8 of 13 (61.5%)** and `date_shift` recall **67 of 81 (82.7%)**.
- **Confidence-gate mechanism check (dev split, 10% planted reading errors):** **0 of 267** wrong or unsafe auto-accepts with the confidence check (CI 0.0%–1.4%) versus **10 of 515** without it (CI 1.1%–3.5%), trading automation for safety.

[Held-out pipeline report](reports/eval_report.md) · [Development stress test](reports/stress_report.md) · [Golden cases](docs/evaluation.md)

### What is still unproven

- No real customer ERP documents or live supplier PDFs have been evaluated yet; every dataset here is synthetic.
- A real rollout requires a shadow-mode run on representative customer documents before enabling automatic ERP booking.

## Tests

```sh
make check
pnpm --dir web typecheck
```

`make app` and `make check` automatically unpack the demo and development fixtures from `data/fixtures.tar.gz`. Run `make fixtures` before calling the Python CLI or `pytest` directly. Both [data/cases/golden/](data/cases/golden/) and [data/cases/unseen/](data/cases/unseen/) are readable directly in Git.
