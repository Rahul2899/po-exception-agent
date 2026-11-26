# Plumbline

A purchasing workbench for reviewing supplier order confirmations. It reads emails and attachments, compares the confirmed price, quantity, and delivery date with the purchase order, and either records the confirmation, requests missing information, or asks a buyer to decide.

The buyer can jump from a changed value to its source in the supplier document. When the buyer approves a price exception, Plumbline records the supplier's value as a separate confirmation and preserves the agreed price on the purchase order. The demo uses generated supplier documents and simulated mailbox and purchasing-system connections.

[Watch the walkthrough](docs/video/README.md) · [Architecture](docs/architecture.md) · [Decisions](docs/decisions/README.md) · [Integration](integrations/n8n/README.md)

## Run locally

Use Python 3.12, uv, Node.js 26 and pnpm 11. From the repository root:

```sh
uv sync --locked --python 3.12
pnpm --dir web install --frozen-lockfile
make app
```

Open <http://127.0.0.1:4173>. Start at **Needs you** for a price exception, or open **Quality** for the saved results and the captioned demo. The backend uses an offline reader by default. The local SQLite database and uploaded files live in `var/`.

[Video transcript](docs/video/script.md) · [English subtitles](docs/video/captions.en.srt)

## How decisions are made

1. Extract values with source quotes and verify them against the supplier document.
2. Normalize values, find the corresponding purchase order items, and check the confidence of the match and reading.
3. Apply purchasing rules. The action policy records a clear confirmation, asks the supplier, or queues the case for the buyer.

The optional language model extracts information and drafts replies. Python applies the purchasing rules and chooses the route. The [architecture](docs/architecture.md) traces the workflow from intake through evidence and purchasing rules to the simulated ERP. The [decision register](docs/decisions/implementation.md) explains the trade-offs. The optional [n8n workflow](integrations/n8n/README.md) connects intake and buyer notifications to the API.

## Evaluation

The generated demo, development, and held-out fixtures and their supporting orders are bundled in `data/fixtures.tar.gz`. Run `make fixtures` before invoking the CLI or pytest directly on these datasets. The standard `make app` and `make check` targets restore the bundle automatically. The handwritten Golden cases and their purchase orders remain available as individual files.

The saved held-out run used 400 generated confirmations and the offline reader. Of 1,139 items automatically accepted, **1 should have gone to the supplier for clarification**. The estimate was 0.09% with a 95% Wilson interval of 0.02%–0.50%. The document's email and attachment gave conflicting dates. Quantity-change recall, delivery-date recall, and delivery-date precision missed their targets.

A separate development stress test perturbed 10% of extracted fields. With the confidence check, 0 of 267 automatically accepted items had a wrong value or unsafe decision (95% Wilson interval 0.0%–1.4%). Without that check, 10 of 515 automatically accepted items had a wrong value or unsafe decision (95% Wilson interval 1.1%–3.5%). The confidence check accepted fewer items automatically. These simulated results measure behavior on the included data.

[Held-out report](reports/eval_report.md) · [Development stress report](reports/stress_report.md) · [Golden dataset guide](docs/evaluation.md)

```sh
make check
pnpm --dir web typecheck
```

The saved held-out results are supplied for inspection. The recorded model replies used for the earlier experiments remain outside this package. Use the development set for tuning or experiments. To regenerate development results in a scratch copy, run `uv run poagent eval --split dev` and `uv run poagent stress --split dev`.
