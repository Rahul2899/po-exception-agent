# PO Confirmation Exception Agent

Supplier order confirmations often don't match the purchase order: a price went up, a quantity was cut, a date moved, an item was substituted. This project reads those confirmations, finds the mismatches, decides what to do with each line (auto-accept, send to the buyer, ask the supplier), drafts the supplier email, and says how sure it is and why.

**Status:** M0 (setup). See the milestone table in [SPEC.md](SPEC.md#11-milestones-and-acceptance-criteria).

> All data in this repo is synthetic. No real companies, suppliers or documents.

**New here?** Read [`docs/context/00_START_HERE.md`](docs/context/00_START_HERE.md): why this project exists, what is known about GeneralMind, the concepts, and every decision so far.

## Results

_Filled in at M7 from [`reports/eval_report.md`](reports/eval_report.md): risk-coverage chart, exception recall, unsafe auto-accept rate, cost per document._

## How it works

```
email + PDF -> extract (LLM, 2 passes, evidence quotes) -> verify quotes (code)
            -> normalise numbers/dates/units (code) -> match lines to PO (code)
            -> detect exceptions + route (code, config rules) -> confidence (code, calibrated)
            -> draft supplier email (LLM, every number checked by code) -> review UI
```

The rule behind the design: the model reads and writes language; code makes every comparison and decision. Details in [docs/architecture.md](docs/architecture.md) and the decision records in [docs/decisions/](docs/decisions/).

## Run it

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), an [OpenRouter](https://openrouter.ai) API key.

```bash
cp .env.example .env          # add your OPENROUTER_API_KEY
make setup                    # install dependencies and git hooks
make check                    # lint, type checks, tests
make data                     # generate synthetic cases (from M1)
make eval SPLIT=dev           # run the evaluation (from M7)
make app                      # review UI (from M8)
```

## Repo guide

| Path | What it is |
| --- | --- |
| `SPEC.md` | What to build, scope, milestones, acceptance criteria |
| `AGENTS.md`, `CLAUDE.md` | Rules for AI coding agents |
| `docs/playbook.md` | How the project is run day to day |
| `docs/architecture.md` | Components and data flow |
| `docs/decisions/` | Architecture decision records (why X, not Y) |
| `docs/threat-model.md` | What can go wrong and the controls |
| `DEVLOG.md` | Daily log of changes and learnings |
| `EVAL_LOG.md` | Every evaluation run, with prompt version and metrics |
| `config.yaml` | Models, tolerances, thresholds |

## License

Private until first release. The license will be chosen before the repo is made public.
