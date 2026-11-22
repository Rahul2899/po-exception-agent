# 0009: Web app (React + FastAPI) and a public demo on Cloudflare
Date: 2026-11-21
Status: Accepted. Supersedes the UI part of [0005](0005-sqlite-and-streamlit.md); SQLite stays.

## Context
The project is judged on the backend and the evaluation, but a recruiter also looks at the demo. A markdown report does not show the pipeline working. The owner wants a polished UI, hosted publicly on Cloudflare, where a visitor picks a sample case and sees a run and a report.

## Decision
- Frontend: React (Vite) on Cloudflare Pages.
- Backend: FastAPI around `pipeline.py` and `erp_mock.py`, in a container on a small host chosen in the M8 plan, with Cloudflare in front.
- Demo runs in `replay` (cached model responses, default) or `live` (rate-limited) mode, always labelled.
- Samples only: an allow-list of case IDs, no uploads.
- The core pipeline and evaluation stay plain Python and headless. The UI is built after M7.

## Alternatives considered
- **Keep Streamlit:** fastest, but it cannot run on Cloudflare Pages or Workers and looks like a prototype.
- **Everything on Cloudflare Workers (Python):** one vendor, but the PDF and SciPy stack (pdfplumber, reportlab, scipy) is unlikely to run there. Unverified; revisit only if the host choice becomes a problem.
- **Run on the laptop and expose it with a tunnel:** free, but the demo is down whenever the laptop is off.

## Consequences
- ADR 0005 estimated one to two extra days for this route. M8 grows from 4 h to 12 h and the total plan to about 42 h.
- A public endpoint with a paid API key needs a key credit limit, rate limits and an allow-list. See the threat model.
- `streamlit` is removed from dependencies and `make app` is changed when M8 starts, not before.
- A new API layer must not hold logic. Every decision still happens in the pure modules.
