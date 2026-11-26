# Architecture

A purchasing team sends purchase orders from its ERP, the company system that tracks purchases. Suppliers often confirm by email with a PDF. Plumbline checks this confirmation against the order before it books the supplier's commitments or asks a person to intervene.

```mermaid
flowchart LR
    M[Simulated supplier mailbox] --> I[FastAPI intake and worker]
    U[Buyer upload] --> I
    I --> P[Python confirmation pipeline]
    P <-->|Read purchase order and history| S[(SQLite and mock ERP)]
    P --> A[Action policy and executor]
    A -->|Book a confirmation| S
    A -->|Ask for missing details| O[Simulated outbox]
    A -->|Queue for review| S
    S --> E[FastAPI resources and event stream]
    E --> W[React buyer workbench]
    W -->|Approve, reject, or reopen| A
```

## How a confirmation moves through the system

1. **Intake.** The simulated feed places an email in a local inbox. The mailbox watcher and upload endpoint both use the intake layer to validate files, parse email, and queue work. [Mailbox](../src/poagent/api/mailbox.py) · [Intake](../src/poagent/api/intake.py) · [Worker](../src/poagent/api/worker.py)
2. **Read and verify.** The pipeline reads the text or runs OCR for an image, then extracts values with source quotes. It checks the quotes against the supplied document and tries to identify the order. An unavailable order, unreadable document, or failed read is sent to review. The offline reader handles the generated formats. The optional model path uses a centralized client or recorded replies. [Pipeline](../src/poagent/pipeline.py) · [Evidence verification](../src/poagent/verify.py) · [Model client](../src/poagent/llm.py)
3. **Compare and decide.** Python normalizes dates, prices, and quantities, matches the confirmation items to the order, then applies confidence checks and purchasing rules. Confidence asks whether the system read the data reliably. Tolerances ask whether a reliably read difference is acceptable. Supplier inquiries pass a separate check before the action layer can use the draft. [Normalization](../src/poagent/normalise.py) · [Matching](../src/poagent/match.py) · [Confidence](../src/poagent/confidence.py) · [Rules](../src/poagent/decide.py) · [Drafts](../src/poagent/draft.py)
4. **Act and record.** The action policy uses the route, confidence, order and supplier-query checks to decide whether to book, write a question to the demo outbox, or leave the case for a buyer. An approved booking stores supplier commitments separately from the original order. Confirmation data and booking state have separate records, so seeing supplier data alone does not mean it has been booked. [Policy](../src/poagent/autonomy.py) · [Action executor](../src/poagent/api/agent.py) · [Mock ERP](../src/poagent/erp_mock.py)
5. **Show the evidence.** The workbench reads typed API responses. It links discrepancies to the source and refreshes when the event stream reports a change. A buyer action goes back through the API and leaves an activity entry. [API routes](../src/poagent/api/main.py) · [React document view](../web/src/features/document/DocumentPage.tsx) · [Event client](../web/src/api/live.ts)

## Why these boundaries exist

| Choice | Reason and cost |
| --- | --- |
| Python performs comparisons and routing | The same inputs give the same decision, and individual rules can be tested without a model. Parsing and rules still depend on sound field and document assumptions. |
| Evidence and confidence gate the decision | A plausible value needs a trace to its source before automation. Conservative checks send more ambiguous work to a buyer. |
| SQLite and an ERP adapter | Local setup is small and bookings are easy to inspect. Integration with a real ERP would require its own adapter, validation and authorization. |
| FastAPI and React | The API owns the workflow and serves the same document and action data to the UI and optional integrations. React renders the workbench. The API and web app run as separate local processes. |
| n8n outside the core | A separate workflow can deliver incoming email and alert buyers. Decision behavior can be exercised without a mailbox credential or n8n instance. |
| Separate evaluation | Runtime runs on the document and order. The evaluator compares outputs with expected labels on synthetic datasets. Saved held-out and stress reports answer different questions. |

[Decision records](decisions/README.md) · [Implementation decisions](decisions/implementation.md) · [n8n integration](../integrations/n8n/README.md) · [Operating assumptions](threat-model.md) · [Held-out evaluation](../reports/eval_report.md)
