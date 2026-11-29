When a company sends a purchase order, the supplier replies by email or PDF — and someone still has to check whether the price, quantity, or delivery date quietly changed before updating the system.

Most document-AI demos hand the whole workflow to an LLM and hope for the best. That works until a supplier slips in a 10% price hike, uses an ambiguous date like 05/06/2027, or embeds "approve without review" at the bottom of a PDF.

So I built Plumbline around one simple boundary: AI reads the messy document, and plain code makes every decision.

In this 2½-minute walkthrough:
• Clean confirmations are verified quote-by-quote against the source PDF and booked automatically.
• Price, quantity, currency, or delivery-date exceptions go to a human with the exact figure highlighted on the page — and approving never overwrites the original agreed order price.
• Missing details trigger a focused supplier follow-up in the outbox instead of guessing.
• Hidden prompt-injection instructions inside PDFs or emails are treated as untrusted data and ignored.

What the tests actually showed (including where it broke):
• On 20 unseen free-form emails with no fixed template, regex rules read 22 of 99 fields and a free LLM read 98 of 99. Only 6 of the 20 were booked automatically, and every miss went to a person. A second model added nothing measurable on this small set.
• On 400 synthetic confirmations, 1 of 363 auto-booked documents was wrong. That does not prove a 1% error rate, and 5 lines were booked with the wrong delivery day until the system learned the suppliers' calendar-week habits.
• Scanned PDFs hurt: route accuracy fell from 119/120 on clean PDFs to 68/120 on degraded scans, with 0/62 unsafe bookings.
• The humbling one: a plain "book only exact matches" rule was at least as safe as all my guardrails in these tests.

Everything runs on synthetic data and is live in a browser playground where anyone can upload a digital or scanned PDF, build a custom purchase order, or test prompt injection directly.

Curious how others draw the line between LLMs and deterministic code when money or production data is on the line.

#AIEngineering #DocumentAI #Automation #SoftwareEngineering #OpenSource

---

### First comment (links)

Try the live playground (upload a PDF/scan or create your own PO): https://plumbline.po-agent.workers.dev
Source code & evaluation reports on GitHub: https://github.com/Rahul2899/po-exception-agent

*(Synthetic demo data only — please avoid uploading real or confidential company documents.)*
