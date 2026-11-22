# Start here

This folder holds the background for the project: why it exists, what is known about GeneralMind, what Raul has learned so far, and every decision made. Open the repo root in any code editor, then read these files in order. An AI assistant in that editor should read them before writing any code.

## Reading order

| File | What it holds |
| --- | --- |
| `01_why_this_project.md` | Who Raul is, why this project, the ideas that were dropped, what success means |
| `02_generalmind.md` | Everything known about GeneralMind: product, integrations, FAQ, case study, job ad, competitors, gaps |
| `03_the_problem_explained.md` | The business problem in plain words, with one worked example |
| `04_concepts_learned.md` | The concepts Raul worked through, the exam, and the corrections |
| `05_decisions_and_open_items.md` | Every design decision with its reason, and what is still open |
| `06_raul_messages_verbatim.md` | Raul's own messages, as he wrote or dictated them |
| `07_starter_prompt.md` | A prompt to paste into any AI code editor, plus how Raul wants it to work |

The build instructions are not in this folder. They are in `SPEC.md` (the source of truth), `AGENTS.md` (rules for any coding agent), `docs/playbook.md` (setup and daily routine), and `docs/decisions/` (decision records 0001 to 0008).

## Where the project stands (21 Nov 2026)

- M0 (setup) is done: repo, `uv`, ruff, mypy strict, pytest, CI file, pre-commit, config.
- `SPEC.md` is version 1.1. It includes the two exception families, record versus accept, split deliveries, calendar weeks, suggest-and-accept, the gated learning loop, and the monitoring page.
- Next step is M1: master data, 150 POs, the synthetic generator, and 20 golden cases that Raul writes by hand.
- Nothing has been built beyond the skeleton. There is one smoke test.

## How reliable is the GeneralMind information?

Everything about GeneralMind comes from their public website and a few third-party listings, read on 21 Nov 2026. Some pages were read through automatic page summaries, and two reads disagreed on one detail (see `02_generalmind.md`, section "What is uncertain"). Nobody on this project has seen their internal system. The spec says this explicitly: never claim to know how it works inside.
