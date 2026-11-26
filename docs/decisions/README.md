# Architecture decision records (ADRs)

Each file records one decision: the context, the choice, the alternatives, and the consequences. Decisions are not edited after they're accepted; a new ADR replaces an old one and says so.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-python-and-uv.md) | Python 3.12 with uv | Accepted |
| [0002](0002-no-n8n-in-core.md) | No n8n in the core pipeline | Accepted |
| [0003](0003-openrouter-for-model-calls.md) | OpenRouter for model calls | Accepted |
| [0004](0004-llm-extracts-code-decides.md) | The LLM extracts; code decides | Accepted |
| [0005](0005-sqlite-and-streamlit.md) | SQLite for the mock ERP, Streamlit for the UI | SQLite accepted; UI superseded by 0009 |
| [0009](0009-web-app-and-cloudflare-demo.md) | Web app (React + FastAPI) and a public demo on Cloudflare | Accepted |
| [0006](0006-confidence-from-signals.md) | Confidence from signals, calibrated, not self-reported | Accepted |
| [0007](0007-two-families-confidence-first.md) | Two exception families; confidence is checked before rules; record is not accept | Accepted |
| [0008](0008-suggest-and-accept-gated-learning.md) | Suggest and accept; learning only through a gate | Accepted |

The [implementation register](implementation.md) explains the current decisions and trade-offs. ADR 0009 records the earlier delivery plan. See the [current architecture](../architecture.md) for the locally running product.

Template for new records:

```
# NNNN: Title

Date: YYYY-MM-DD
Status: Proposed | Accepted | Replaced by NNNN

## Context
## Decision
## Alternatives considered
## Consequences
```
