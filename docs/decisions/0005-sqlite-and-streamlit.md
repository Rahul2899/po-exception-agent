# 0005: SQLite for the mock ERP, Streamlit for the UI

Date: 2026-11-21
Status: Accepted for SQLite. The UI choice (Streamlit) is superseded by [0009](0009-web-app-and-cloudflare-demo.md).

## Context

The demo needs somewhere to read POs and write decisions with an audit log, and a review screen good enough for a 2-minute recording.

## Decision

SQLite as the mock ERP (POs, decisions, audit log). Streamlit for the review UI.

## Alternatives considered

- **Postgres in Docker:** closer to production, but adds setup with no benefit for a single-user demo.
- **Next.js + FastAPI:** a nicer UI, but a day or two of extra work that doesn't improve the core result.

## Consequences

- Zero infrastructure; the demo runs with `make app`.
- The ERP boundary is one module (`erp_mock.py`), so swapping in a real connector later touches only that file.
