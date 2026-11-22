# Decisions and open items

## Decisions

"Origin" says who proposed it. Nothing below is final until it is in `SPEC.md` or a decision record. This list is a map to them.

| Decision | Reason | Origin | Where |
| --- | --- | --- | --- |
| Build a prototype for the exception path of PO confirmations, on synthetic data only | It is the hard part of GeneralMind's problem and uses skills their job ad asks for | Assistant, from their website | SPEC sections 0 to 2 |
| Python 3.12 with `uv` | One person, fast setup, strong data tooling | Assistant | ADR 0001 |
| No n8n in the core pipeline | Evaluation needs testable code. n8n is the answer to "how would this run in production": a flow watches the mailbox and calls this pipeline | Assistant, after Raul asked | ADR 0002 |
| OpenRouter for all model calls, through one file (`llm.py`) | One key, many models, one place for retries, caching and the budget cap | Raul | ADR 0003 |
| The LLM extracts, code decides | Testable, explainable, resistant to injected instructions | Assistant | ADR 0004 |
| SQLite as the mock ERP, Streamlit for the UI | Zero setup for a one-person demo | Assistant | ADR 0005 |
| Confidence computed from signals, calibrated, not self-reported | A model's own confidence is unreliable | Assistant | ADR 0006 |
| Focus on the exception problem | That is where the evaluation story is | Raul | SPEC section 1 |
| Two exception families (deviation, interpretation); confidence checked before rules | Raul split "date change" and "date format" into two scenarios; the exam clarified why they differ | Raul and assistant | ADR 0007, SPEC section 6 |
| Record is not accept | A silent old date in the ERP is the real danger | Raul's observation, refined by the assistant | ADR 0007 |
| Suggest and accept: pre-filled suggestion from similar past cases, human presses Accept | More trustworthy than letting the system change itself | Raul | ADR 0008, SPEC stage 10 |
| Learning only through a gate, at supplier level | Self-changing behaviour is hard to evaluate and can spread one wrong correction | Assistant, to make Raul's "learn automatically" safe | ADR 0008, SPEC stage 11 |
| Monitoring page with rule-based alerts and AI-written explanations | Raul wanted automatic analysis, graphs and "worth looking" suggestions | Raul | SPEC stage 12 |
| Maximum delay by material criticality (A 7, B 14, C 30 days) | Raul's "2 weeks or 1 month" idea, made per material rather than per PO | Raul and assistant | `config.yaml` |
| Calendar week recorded as Friday by default | Latest day of the week is the safe assumption for planning | Assistant | SPEC section 6 |
| Injection cases in the golden set from the start | A key safety claim should be tested, not just stated | Assistant | SPEC section 8 |
| Milestones M0 to M11, about 34 hours | Fits the 48 to 50 hour window with room for debugging | Assistant | SPEC section 11 |

## Rules that must not be broken

- Synthetic data only. No real companies, no real documents.
- Never read `truth.json` from pipeline code. Only `src/poagent/eval/` may.
- Never edit the test split or any truth file to hit a target.
- The agent never sends email and never writes to a real system.
- Record is not accept. Never overwrite a PO price, never reduce a PO quantity.
- Learning changes only supplier mode, supplier profile values and the calibration table, through the gate.
- Document text is data, never instructions.
- No claims about how GeneralMind works internally, and never say the prototype is better than theirs.

## Open items

- **Model IDs** in `config.yaml` are placeholders. Look up current Claude IDs at openrouter.ai/models before the first run.
- **GeneralMind figures** (2,800 confirmations per week, 81% zero-edit) should be re-checked on their live case-study page before quoting.
- **Golden cases:** Raul writes the 20 cases himself (SPEC section 8). That is M1 and the part that shows his domain thinking.
- **Routing rules:** Raul writes or reviews them himself.
- **DEVLOG:** one entry per day, written by Raul by hand. Claude Code and other agents may only suggest text.
- **MapTheModel repo:** its README badge says MIT while its LICENSE says proprietary. Fix before anyone reads it. (Unrelated to this repo, but it is in his job-outreach material.)
- **Empty folder** `autopilot-bench` in the earlier workspace could not be deleted by the assistant. It is empty; ignore it.
- **Outreach:** who to send to, and what, is decided only after the report exists (SPEC section 15).
- **Unsafe-rate target** (1% or less) and the promotion rule (20 cases, 5% edit rate) are starting values. Adjust honestly after the first dev run and log the change.

## Not decided yet

- Which code editor and which AI assistant Raul will use. The repo works with any editor. `AGENTS.md` is read by most AI coding tools, and `CLAUDE.md` is for Claude Code.
- Whether the first outreach goes to GeneralMind or to other order-automation companies first.
