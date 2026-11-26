# Plumbline

Suppliers confirm orders by email and PDF. The original purchase order lives in the purchasing system (ERP). Plumbline compares the two, records confirmations it can verify, and shows buyers the source of any discrepancy they need to review.

[Watch the 3:10 captioned walkthrough](docs/video/README.md)

## Run it locally

Use Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 26, and pnpm 11.

```sh
uv sync --locked --python 3.12
pnpm --dir web install --frozen-lockfile
make app
```

Open [Plumbline](http://127.0.0.1:4173). Choose **Add document → Price 5% above order**. The buyer ordered at €819.00 per tonne and the supplier confirmed €859.95. The app sends the confirmation to review. Approving it records the supplier's price separately and leaves the original purchase order at €819.00 per tonne. The video shows the same review workflow with a PDF and highlights the quoted price in the source.

The mailbox, outbox, and ERP are simulated. The default reader works offline without an API key. Local state goes in `var/`.

## How it works

The reader extracts prices, quantities, delivery dates, and source quotes. Python verifies the quotes, matches each confirmed item to the order, and applies the purchasing rules. The optional model can read documents and draft questions. The rules decide whether to record the confirmation, ask the supplier, or wait for a buyer.

[Architecture](docs/architecture.md) · [Design decisions](docs/decisions/implementation.md) · [Optional n8n integration](integrations/n8n/README.md)

## What the tests showed

The frozen evaluation used an offline reader and 400 synthetic confirmations held back from tuning. Of **1,139 automatically accepted items**, **one needed clarification** because the email and PDF gave different delivery dates (95% Wilson interval **0.02%–0.50%**). The system missed the quantity-change recall target and both delivery-date detection targets.

In a separate development stress test with reading errors, **0 of 267** automatically accepted items had a wrong value or unsafe decision with the confidence check (95% Wilson interval **0.0%–1.4%**). Without it, **10 of 515** did (95% Wilson interval **1.1%–3.5%**). The check allowed fewer items through automatically.

[Held-out results and failures](reports/eval_report.md) · [Development stress test](reports/stress_report.md) · [Golden cases](docs/evaluation.md)

```sh
make check
pnpm --dir web typecheck
```

`make app` and `make check` unpack the demo and development fixtures. Run `make fixtures` before using the Python CLI or pytest directly. The [handwritten Golden cases](data/cases/golden/) are readable in Git.

The 400 held-out confirmations belong to the separate frozen evaluation. The repository includes the saved report and counts that the **Quality** tab displays.
