# Playbook: how this project is run

This is the human guide. `SPEC.md` says what to build; this file says how you work, which tools you use, and why each file exists.

## 1. Your questions, answered

**VS Code or something else?** VS Code. It's your editor; Claude Code runs inside it (extension or terminal). Recommended extensions are listed in `.vscode/extensions.json`, and VS Code offers to install them when you open the folder.

**n8n?** Not in the core. Evaluation needs repeatable, testable code (ADR 0002). n8n is the right answer if they ask how it would run in production: a flow watches the mailbox and calls this pipeline.

**OpenRouter?** Yes. One key, any model, OpenAI-compatible API (ADR 0003). All calls go through one module, `llm.py`.

**Is version control needed?** Yes, always. Git gives you:
- a history you can read back ("why did this change?"),
- a safe undo when the agent breaks something,
- CI that checks every push,
- the public repo you'll send. A clean history of small, well-named commits is itself evidence of how you work.

**Will this impress them?** The files show you work the way a careful team works. That helps, but it isn't what wins the interview. What wins is the eval report with honest numbers, and you explaining any line of code without looking it up. A tidy repo you can't explain looks worse than a small one you can. So the rule is: you write the parts that need judgment (golden cases, routing rules, the report summary), and you understand everything else.

## 2. What every file is for

| File | Purpose | Who writes it |
| --- | --- | --- |
| `SPEC.md` | What to build, scope, milestones, acceptance criteria | You (done) |
| `AGENTS.md` | Permanent rules for any coding agent | You (done); update when the agent repeats a mistake |
| `CLAUDE.md` | Claude Code entry point; pulls in AGENTS.md | You (done) |
| `.claude/settings.json` | What Claude Code may and may not run or read | You (done) |
| `README.md` | Front page for anyone visiting the repo | You; update at M7 and M11 |
| `CONTRIBUTING.md` | Branch, commit and review workflow | You (done) |
| `DEVLOG.md` | Daily: what changed, why, what you learned | **You, every day, by hand** |
| `EVAL_LOG.md` | One row per eval run | You, after each run |
| `CHANGELOG.md` | User-facing changes per version | You, at each tag |
| `IDEAS.md` | Out-of-scope ideas parked | You or the agent |
| `docs/architecture.md` | Components, data flow, failure handling | You (done); update if the design changes |
| `docs/decisions/*.md` | Why X and not Y | You; new ADR for any big change |
| `docs/threat-model.md` | What can go wrong and the controls | You (done); review at M8 and M10 |
| `docs/context/` | Background pack: why, GeneralMind facts, concepts, decisions, your own messages, starter prompt | You; add to it as you learn |
| `config.yaml` | Models, tolerances, thresholds | You |
| `pyproject.toml` | Dependencies and tool settings (ruff, mypy, pytest) | Agent adds deps with `uv add` |
| `Makefile` | Short commands: `make check`, `make eval` | Done |
| `.pre-commit-config.yaml` | Checks before every commit, incl. secret scanning | Done |
| `.github/workflows/ci.yml` | Lint, types, tests on every push | Done |
| `.github/pull_request_template.md` | Checklist for every merge | Done |
| `.gitignore`, `.env.example`, `.editorconfig` | Hygiene | Done |

## 3. Day 0 setup (about 1 hour)

1. Install: VS Code, Git, [uv](https://docs.astral.sh/uv/), Claude Code.
2. Create a **private** GitHub repo `po-exception-agent`. Copy these files in.
3. Get an OpenRouter key. Set a monthly spend limit in the OpenRouter dashboard (for example 20 EUR) as a second safety net.
4. In the repo folder:
   ```bash
   cp .env.example .env        # paste the key into .env
   make setup                  # uv sync + pre-commit hooks
   make check                  # should pass: smoke test only
   git add . && git commit -m "chore: project setup (M0)"
   git push -u origin main
   ```
5. Check the CI run is green on GitHub. M0 is done.
6. Look up current model IDs on openrouter.ai/models and replace the placeholders in `config.yaml`.

Note: `pyproject.toml` declares the `poagent` command, which points to `cli.py`. That file arrives in M1, so `poagent` (and `make data` / `make eval`) won't work until then.

## 4. The daily loop

1. `git checkout -b m<N>/<short-task-name>`
2. Start Claude Code. Prompt: "Read SPEC.md and the latest DEVLOG entry. Plan milestone M<N>, task: <task>. Don't write code until I approve."
3. Read the plan. Push back on anything outside scope or anything you don't understand.
4. Let it implement. Then **read the diff yourself** in VS Code's Source Control view.
5. For any line you can't explain: ask "explain this line and why it's needed". If the answer doesn't satisfy you, simplify it.
6. `make check`. Fix until green.
7. Commit in small pieces with clear messages (see CONTRIBUTING.md).
8. Write today's DEVLOG entry **by hand**.
9. Open a PR to `main`, fill the template, merge when CI is green.

## 5. How you keep understanding the code

- **DEVLOG is mandatory.** The "How it works" paragraph in your own words is the test: if you can't write it, you don't understand it yet.
- **Tests as documentation.** Read the tests before the code; they show what each function promises.
- **One milestone, one sitting.** Don't let the agent run ahead across modules.
- **Explain-back rule.** Before merging, explain the change out loud (or to Claude chat) in two minutes without looking. Gaps go in "Not sure yet".
- **Weekly reading.** Once a week, read one module end to end without the agent.

## 6. Interview prep (start at M5)

Be ready to answer, with your own numbers:

- Why doesn't the model see the PO during extraction?
- How is confidence calculated, and how do you know 0.9 means 90%?
- What's your unsafe auto-accept rate, and at what auto-accept rate?
- Which exception type fails most, and why?
- What happens if a supplier email contains a prompt injection?
- How would you run this in production with SAP and a shared mailbox? (n8n or an email service, a queue, the pipeline as a service, connector to the ERP, monitoring of drift)
- What would you build next with two more weeks?

## 7. Definition of done for the whole project

- CI green on `main`, tag `v1.0.0`.
- `reports/eval_report.md` generated from the test split, failures included.
- README shows the chart and three headline numbers.
- 2-minute recording made.
- DEVLOG has an entry for every working day.
- Message sent (SPEC.md section 15).
