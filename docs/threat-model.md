# Operating assumptions and safeguards

The reference build runs locally using synthetic documents, a simulated mailbox, a simulated supplier outbox and a SQLite-backed ERP. The optional model mode sends input through the configured model provider when a key is available. The default source package runs without a key.

| Concern | Current behavior |
| --- | --- |
| A supplier document contains an instruction | Supplier content is treated as data. Python chooses the route and action. Tests exercise visible and hidden instructions. |
| An extracted amount or date is wrong | Quotes are checked against source text, and uncertainty or other hard stops can route a case to a buyer. The held-out report includes a missed date contradiction. |
| A buyer approves a price exception | The confirmed price is kept in the confirmation. The original order price is preserved, and the booking has an activity record. |
| An inquiry contains invented figures | The code checks the draft against the issue details. The local demo writes the result to a simulated outbox. |
| An evaluator uses expected labels when deciding | The evaluator reads labels after processing. The live pipeline works from the documents and purchase order data. |
| An external client tries to use the local API | The service binds to loopback by default. The client header and origin checks support local browser use. They are not user authentication. |
| A secret reaches the repository | Local environment files and runtime data are ignored. The example environment files contain configuration names and placeholders. |

[Architecture](architecture.md) · [Held-out failures](../reports/eval_report.md) · [n8n boundaries](../integrations/n8n/README.md)
