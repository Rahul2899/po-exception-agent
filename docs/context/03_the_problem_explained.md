# The problem, in plain words

## The job today

A machine maker orders 400 parts from 60 suppliers. Each supplier replies with an **order confirmation** (in German, *Auftragsbestätigung*, AB). It arrives as a PDF, an Excel file, an email body, a portal download, or occasionally a fax. Every supplier uses a different layout and often a different language.

A person in purchasing opens each one and compares it with the original **purchase order (PO)** in the ERP (for example SAP). They check item numbers, quantities, prices and delivery dates. If everything matches, they mark it confirmed. If something is off (a later date, a higher price, a partial shipment, a substituted item), they email the supplier, fix the date in the ERP, and warn planning. Multiply that by hundreds of documents a day. The same thing happens on the sales side: customers email orders that someone types into the ERP.

## Why it persists

- The ERP only accepts structured data, and the real world sends messy documents.
- Old template-based tools break on every new layout.
- EDI works only for large partners who spent months setting it up, so the long tail of small suppliers keeps sending PDFs and emails.

## What changed

LLMs can read almost any layout, so reading documents is now cheap. Several vendors do it. Reading is no longer the product.

## What GeneralMind is really selling

The hard part is **trust**. A wrong price or date posted automatically costs real money. The problem becomes: which documents are safe to post with no human, which go to a person, and how does the system learn from the person's corrections. That is the confidence threshold and the exception routing seen on their FAQ. About 81% of lines need no edit. The rest are exceptions, and that is where the money and the difficulty are. This project targets that part.

## One worked example

PO 4500012345, line 10: 100 bearings, requested for 2 Dec, at an agreed price. The supplier confirms the same price and quantity, but gives 23 Dec as the date.

- **Record:** write 23 Dec as the confirmed date. It is a fact: the supplier said it. If this is skipped, the ERP still shows 2 Dec, planning assumes the parts arrive on time, and production is scheduled for 3 Dec. The line stops, and nobody saw it coming.
- **Accept:** whether 23 Dec is acceptable is a separate decision. The system cannot know whether production starts on 3 Dec. So it alerts the buyer or planner: "21 days later than requested." A person accepts, expedites, or sources elsewhere. If nobody answers the supplier, you have effectively agreed to the new date.

Auto-updating the ERP is fine. Doing it silently is not.

## Other cases that come up

- **Ambiguous date:** "05.06." is 5 June in German format and 6 May in US format, and it has no year.
- **Calendar week:** "KW 14" means week 14 of the year, not the 14th of a month. For a confirmation received in November 2026 it means 5 to 11 April 2027.
- **Split delivery:** 100 units ordered, 60 confirmed for 12 May and 40 for 26 May. Fine if the parts add up and every date is inside the allowed delay.
- **Short confirmation:** only 70 of 100 confirmed, nothing said about the other 30. Those 30 are unconfirmed, not cancelled.
- **Price rise:** 5% above the PO. A commercial matter for the buyer; the PO price is never overwritten.
