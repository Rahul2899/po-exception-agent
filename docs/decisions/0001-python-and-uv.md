# 0001: Python 3.12 with uv

Date: 2026-11-21
Status: Accepted

## Context

The project is mostly data handling, PDF work, evaluation and charts, built by one person in a 48-hour sprint.

## Decision

Python 3.12, dependencies managed with `uv` (one lockfile, fast installs), Pydantic v2 for data models, ruff for lint and format, mypy in strict mode, pytest.

## Alternatives considered

- **TypeScript/Node:** good for the UI, weaker for PDF parsing, evaluation and charts.
- **pip + requirements.txt:** no lockfile by default; slower; easier to drift.
- **Poetry:** fine, but slower than uv and no advantage here.

## Consequences

- One language end to end, including the UI (Streamlit).
- Strict typing catches interface mismatches before runtime.
- Anyone can reproduce the environment with `uv sync`.
