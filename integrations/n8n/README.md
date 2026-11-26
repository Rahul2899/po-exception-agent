# n8n intake workflow

An importable workflow that watches a mailbox, uploads each supplier confirmation to Plumbline, waits until it is read, and branches on the document's status. It sits at the edge of the system ([ADR 0002](../../docs/decisions/0002-no-n8n-in-core.md)): the pipeline itself stays plain Python.

```
IMAP mailbox (raw) -> Mail as .eml file -> POST /api/documents (multipart, files[]=mail.eml) -> 202 {id}
  -> GET /api/documents/{id}/events (returns when the stream ends with "done" or "error";
     "done" comes after the agent has acted)
  -> GET /api/documents/{id} -> Route (status)
       |- posted           -> Booked by the agent, nothing to do
       |- waiting_supplier -> Agent asked the supplier, wait for the reply
       |- needs_review     -> Tell the buyer: needs you (email to your buyer with the reason and a link)
       |- approved         -> Settled by a person, nothing to do
       |- rejected         -> Settled by a person, nothing to do
       '- anything else (failed) -> Tell the buyer: needs you

Every evening at 18:00 -> GET /api/overview -> Daily summary to the buyer
  (received, handled automatically with the automation rate, booked, asked suppliers, waiting for you)
```

The agent decides and acts inside Plumbline as described in the [architecture](../../docs/architecture.md): it books confident confirmations to the ERP (`posted`), writes a checked supplier query to the simulated outbox (`waiting_supplier`), and leaves the rest for a person (`needs_review`). The workflow only carries mail in and tells your buyer what needs them. A supplier's reply to a query is just another mail and comes in the same way.

Use either this workflow or the app's own demo mailbox connector (`var/mailbox/inbox/`), not both on the same mailbox: an upload is not checked against the mailbox's duplicate list, so the same mail would become two documents.

For a live view instead of mail, `GET /api/events` streams every `document` and `activity` change for the whole app (Server-Sent Events); n8n has no node that keeps such a stream open, so the workflow uses the per-document events and the overview.

## What it never does
- It never sends anything to a supplier. Both emails go to your own buyer. Queries to suppliers are the agent's job (its outbox, simulated in this build).
- It never edits a PO and never takes an action (approve, reject, ask supplier, reopen) on the document. The buyer does that in the Plumbline app.
- It never runs the mail text. The Code node only wraps the raw mail as a `.eml` file; the API parses it as data. An instruction inside a mail stays data.

## Set it up

1. Start the API: `uv run poagent serve --port 8000` (http://127.0.0.1:8000). Without `OPENROUTER_API_KEY` it reads with the offline rule reader. It is meant for local use; do not expose it to the internet. Every POST carries the header `X-Plumbline-Client` (the workflow sends `n8n`); without it the API answers 403.
2. In n8n choose **Import from file** and pick `workflow.json`.
3. Add credentials: an IMAP account on the first node, an SMTP account on "Tell the buyer: needs you" and "Daily summary to the buyer".
4. Set environment variables for n8n: `PLUMBLINE_API_URL` (default `http://127.0.0.1:8000` for n8n running on the same host), `PLUMBLINE_APP_URL` (the web app, default `http://127.0.0.1:5173`, used for the links), `BUYER_EMAIL`, `PLUMBLINE_FROM_EMAIL`.
5. Run it once by hand against a synthetic test email before activating it. The workflow is saved inactive.

The default API listens on loopback. If n8n runs in a container, verify that its network can reach the API before importing a mailbox. The Python tests verify the workflow's routes, status handling, and recipient configuration.

```sh
uv run pytest tests/unit/test_n8n.py
```

## Limits

- The first PDF or image attachment only: the API reads the first one and notes the others in the activity log.
- The events request waits up to 10 minutes. A model read is given up after `autonomy.read_timeout_s` (150 s) and read again by the rule reader, so the stream ends well within that.
- Uploads over `intake.max_upload_kb` (config.yaml, 2048 KB) are refused with HTTP 413. The HTTP node then fails, which is what you want: a person looks at the mail.
- The API reads the PO number from the document. A mail without one ends as `needs_review` with a reason.
- Not tested against a live n8n instance in this build. The JSON follows the node schemas of n8n 1.x (IMAP v2 with the raw format, Code, HTTP Request v4.2 with multipart form data, Switch v3 with a fallback output, Send Email v2.1, Schedule Trigger v1.2); expect to re-select credentials after import.
