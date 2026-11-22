# GeneralMind: everything known

Collected on 21 Nov 2026 from their public website and third-party listings. Nothing here comes from inside the company.

## What they are

- A Berlin company. They describe themselves as an AI "System of Action" for the operational work that keeps orders and invoices moving, also described as an AI autopilot for back-office workflows. (Third-party listings; one competitor's blog calls them a Berlin company building an AI autopilot.)
- Two workflow families on their homepage: **Procure to Pay (P2P)** and **Order to Cash (O2C)**. Their listing says there are more than 20 use cases, and most customers start with one and expand.
- Third-party listings describe it as converting unstructured data into ERP-ready records, covering RFQ coordination, purchase order creation, accounts-payable processing, four-way matching, and claims management.
- Their pitch on documents: they arrive in hundreds of layouts (PDFs, email bodies, EDI, portal downloads, scans) in several languages.

## What they say publicly about the problem

- **Case study (Kloeckner):** about 2,800 PO confirmation emails per week, and 81% of lines booked with zero edits. Supplier confirmations come in many formats, can be late, and can contain contradictory information.
- **Homepage pains:** price or delivery-term discrepancies between confirmations and POs, asking suppliers for missing information, claims, four-way matching.
- **Senior AI Engineer job ad:** asks for someone who builds the evaluation harness (offline evals, regression suites, human-in-the-loop review) and thinks in failure modes such as hallucinations and silent drift.

## The integrations page (https://www.generalmind.com/integrations)

66+ integrations in 10 categories. The page mostly says what data moves, not how it connects ("Not specified").

| Category (count) | Integrations |
| --- | --- |
| ERP systems (20) | SAP, SAP S/4HANA, SAP Business One, Oracle, Oracle NetSuite, JD Edwards, Microsoft Dynamics 365, Dynamics 365 Business Central (also older NAV), Infor, Sage, proALPHA, abas, Epicor (Kinetic, Prophet 21, Eclipse), IFS, Workday, weclapp, Odoo, QuickBooks, Xero, DATEV |
| Supply chain planning (5) | Blue Yonder, Kinaxis, o9 Solutions, Logility, SAP IBP |
| Procurement and spend (3) | Coupa, SAP Ariba, SAP Concur |
| Email (4) | Outlook, Gmail, IMAP and SMTP, Yahoo Mail |
| Messaging (9) | Microsoft Teams, Slack, WhatsApp, SMS, Telegram, WeChat, Apple Messages, Signal, Messenger |
| More channels (3) | Fax, Phone, Web Portals |
| CRM (2) | Salesforce, HubSpot |
| Ticketing and service (2) | Freshdesk, Zendesk |
| Documents and files (16) | Excel, Word, PowerPoint, PDF, CSV, Scans and Images, Voice and Audio files, E-Invoicing (XRechnung and ZUGFeRD), EDI (850, 855, 856), SharePoint, Google Sheets, Google Docs, Google Drive, OneDrive, Dropbox, Notion |
| Custom and API (2) | SFTP, Custom integration (lightweight REST API) |

Connection methods stated on that page:
- SAP: BAPI, RFC, IDoc. SAP S/4HANA: a standard interface layer, no migration.
- Oracle: runs against the existing Oracle instance. JD Edwards: adapts to the existing interface. proALPHA: follows the interface the installation exposes.
- Email: mailbox monitoring (Outlook), shared inbox (Gmail), IMAP for reading and SMTP for replies.
- Web Portals: retrieves purchase orders, uploads confirmations, keeps delivery status current.
- Phone: call notes and recordings turned into structured orders. Fax: fax-to-email documents.
- Custom integration: a lightweight REST API.
- Everything else: "Not specified".

### The four layers the integrations fall into

| Layer | Integrations | Role |
| --- | --- | --- |
| Intake | Email, Messaging, Fax, Phone, Web Portals, Documents and Files | Get the document in, reply in the same thread or chat |
| System of record | ERP | Read and write orders, confirmations, invoices; sync master data both ways; read status back |
| Context and downstream | CRM, Ticketing, Procurement and Spend, Supply chain planning | Add context to a match, or pass confirmed dates and quantities on |
| Human and custom | Teams and Slack (as approval channels), SFTP, custom API | Approvals and edge cases |

Observations: every ERP row follows the same loop (read master data, validate, write, read status back). Teams and Slack appear under Messaging but also serve as the human approval channel: Slack posts exceptions, asks for a decision when confidence is low, and writes approvals back to the ERP. Ariba handles network transactions, while GeneralMind handles off-network email orders and books them to the same ERP.

## The FAQ (https://www.generalmind.com/faq)

- **ERP coverage:** all major ERPs, naming SAP, Oracle, Microsoft Dynamics and others.
- **Connection methods:** middleware, OData/REST, IDoc/EDI, or direct APIs, chosen with the customer's IT team.
- **Implementation:** their forward-deployment team owns it after an architecture alignment session. The customer needs to provide architecture alignment, system access and security approvals, and IT should expect about 1 to 3 hours per week during setup. Typical deployment is 6 to 8 weeks.
- **Security:** EU-hosted, SOC 2 Type II, ISO 27001, GDPR compliant. Customer data is not used to train models or shared between customers. Processing happens in isolated, encrypted environments.
- **Human in the loop:** at first, customers typically review all cases. A transaction moves to autopilot once its confidence score reaches the recommended 93 to 95% threshold. Items are shown to people only when the system is genuinely uncertain. Operator corrections, approvals and escalations are captured as "decision traces" and fed back into the system. Exceptions are routed to the responsible team and later steps resume once resolved.
- **Scale mentioned:** from a few hundred to several hundred thousand article numbers per use case.
- **Not stated:** read versus write access, and which systems are in production.

## Competitors (from a competitor's blog, so treat as biased)

A "10 GeneralMind alternatives" article by Lleverage lists Lleverage, Ventura (sales-call to ERP quote), Workist (order entry from email, PDF, Excel), Rossum (document data capture), and Esker (order-to-cash and procure-to-pay). Reading documents is no longer the differentiator. Safe automation, ERP depth, and exception handling are.

## What is uncertain

- Two reads of the FAQ disagreed on whether it lists BAPI, data extracts and file sharing as connection methods. The integrations page does name BAPI, RFC and IDoc for SAP, so trust that.
- The case-study figures (2,800 per week, 81% zero-edit) were taken from their case-study page earlier in the project. Re-check them on the live page before quoting them in any message.
- The integrations page said most connection methods are "not specified". Do not claim to know them.
- The 93 to 95% threshold is a recommendation shown in their FAQ, not proof of their internal numbers.

## Sources

- https://www.generalmind.com/
- https://www.generalmind.com/integrations
- https://www.generalmind.com/faq
- https://www.generalmind.com/case-studies/kloeckner
- Senior AI Engineer job ad: https://join.com/companies/generalmindcom/16939853-senior-ai-engineer-all-genders
- Third-party listings: https://www.softwareadvice.co.uk/software/559671/GeneralMind and https://www.getapp.com.au/software/2105781/generalmind
- Competitor blog: https://www.lleverage.ai/company/blog/10-generalmind-alternatives-in-2026

## Their product demo, as seen in one screenshot ("AI PO Creation" screen)
Source: a screenshot of their interactive demo, supplied by Raul on 22 Nov 2026. Their site is rendered with JavaScript and cannot be read by our tools, so only what is visible in that image is recorded. Demo data, not real customer data.
- **Shell:** product name "GeneralMind", workspace "Procure to Pay", company code selector (Germany 2310), language selector (EN), "Start tour" button, an **AutoPilot toggle** (off), and a "+ New PO" button.
- **Left navigation, four groups:**
  - Purchase Orders: RFQs, PO Creation, **PO Confirmation**, PO Follow Up.
  - Inbound Logistics: Freight Tracking, Quality, Customs.
  - Invoices and Claims: AP Processing, AP Freight, 4 Way Match, Claims.
  - Command Center: Open Actions, Emails, X Way Match, DocPilot, **Shared Memory**.
- **User chip:** a named AP clerk with a stage label (Stage 1).
- **This screen:** tabs "All Suppliers (4)", "All PO Draft Lines (6)", "Emails (56)". Four summary cards: suppliers, total POs, POs pending review, POs sent to vendor. A search box (PO, supplier, demand ref) and filters: Supplier, Status, Demand Source, More Filters.
- **Table, one row per supplier:** supplier name and short code with an "Open items" link; vendor type (Distributor, Manufacturer, Wholesaler); the latest inbound email with subject, date and a **channel tag (EDI, PORTAL, EMAIL)**; an email category ("PO Creation"); PO value in EUR; a "Next action" button ("View PO Lines"). Pagination with rows per page.

### What this suggests for our project (our reading, not facts from them)
- Our project is the **PO Confirmation** module of that menu. We have not seen that screen, which is the one that matters most.
- **AutoPilot** looks like a global or per-scope switch between manual and automatic handling. Our counterpart is the per-supplier mode `review` / `auto` in the gated learning loop.
- **Shared Memory** may be where learned supplier knowledge lives. Our counterpart is supplier profiles and decision traces. This is a guess.
- The work is organised **per supplier, with the channel (email, EDI, portal) shown on each message**. A per-supplier inbox with a visible channel tag and a "next action" column is a pattern worth considering for our UI. Copy the idea, not the design (SPEC guardrail 2: no GeneralMind branding or look).
- The demo's own data looks inconsistent (a "Dispute" email subject filed under "PO Creation"). Do not read detail into the sample data.
- Supplier names in the demo must not be reused in our data (SPEC guardrail 1).

### Still missing
Screenshots of: the PO Confirmation screen, Open Actions, Emails, Shared Memory, DocPilot, and each step of "Start tour".
