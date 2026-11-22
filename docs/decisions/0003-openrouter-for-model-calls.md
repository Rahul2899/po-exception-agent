# 0003: OpenRouter for model calls

Date: 2026-11-21
Status: Accepted

## Context

The pipeline needs a strong model for extraction, a cheaper independent model for the second pass, and a cheap model for drafting. Being able to compare model families on the same eval is useful evidence.

## Decision

All model calls go through OpenRouter's OpenAI-compatible API, using the `openai` Python SDK with `base_url` set to `https://openrouter.ai/api/v1`. Model IDs live in `config.yaml`. One module, `llm.py`, owns the client.

## Alternatives considered

- **Direct Anthropic API:** slightly simpler and first-party features arrive there first, but locks the eval to one vendor.
- **Self-hosted open models:** no API cost, but GPU setup costs time and quality is lower for messy tables.

## Update (2026-11-21)
All roles now use the cheapest tier on OpenRouter (DeepSeek and Qwen flash models, config.yaml). Two different families are used for the two extraction passes so agreement is a real signal. Step up a tier only if dev accuracy misses a target.

## Consequences

- Switching or comparing models is a config change.
- Structured output support varies by model on OpenRouter, so every reply is validated with Pydantic and retried once on failure.
- Requests pass through OpenRouter and a model provider. Acceptable for synthetic data; with real data you would restrict providers and enable zero data retention.
- Cost is read from each response's usage data and summed against the budget cap.
