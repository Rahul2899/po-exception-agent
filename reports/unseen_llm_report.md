# Unseen free-form LLM evaluation

Measured on **20 unseen prose confirmations** (20 items) written without any of the synthetic generator's table templates. Every rate includes exact counts and a 95% Wilson interval.

## Comparison (same 20 unseen emails)

| Configuration | Field accuracy | Route accuracy | Unsafe auto-accept | Auto-accepted | Median latency | Cost |
| --- | --- | --- | --- | --- | --- | --- |
| Offline regex reader | 22 of 99 (22.2%, 95% CI 15.2% to 31.4%) | 11 of 20 (55.0%, 95% CI 34.2% to 74.2%) | 0 of 0 (0.0%, 95% CI 0.0% to 100.0%) | 0 of 20 (0.0%, 95% CI 0.0% to 16.1%) | 0 ms | $0.00 |
| Single LLM, no guardrails (baidu/ernie-5.5-flash-preview:free) | 98 of 99 (99.0%, 95% CI 94.5% to 99.8%) | 18 of 20 (90.0%, 95% CI 69.9% to 97.2%) | 0 of 6 (0.0%, 95% CI 0.0% to 39.0%) | 6 of 20 (30.0%, 95% CI 14.5% to 51.9%) | 5.9 s | $0.00 |
| Single LLM, guarded (baidu/ernie-5.5-flash-preview:free) | 98 of 99 (99.0%, 95% CI 94.5% to 99.8%) | 17 of 20 (85.0%, 95% CI 64.0% to 94.8%) | 0 of 5 (0.0%, 95% CI 0.0% to 43.4%) | 5 of 20 (25.0%, 95% CI 11.2% to 46.9%) | 5.9 s | $0.00 |
| Two-pass LLMs, guarded (baidu/ernie-5.5-flash-preview:free + nvidia/nemotron-3.5-super-vl:free) | 98 of 99 (99.0%, 95% CI 94.5% to 99.8%) | 18 of 20 (90.0%, 95% CI 69.9% to 97.2%) | 0 of 6 (0.0%, 95% CI 0.0% to 39.0%) | 6 of 20 (30.0%, 95% CI 14.5% to 51.9%) | 42.5 s | $0.00 |

## Concrete misses and catches

- **u19_missing_price_prose_de** (Two-pass LLMs (guarded)): expected `ask_supplier ['missing_info']`, got `buyer_review ['ambiguous_number']` - routed buyer_review, true route ask_supplier. System said: Confidence 0.49 is below 0.90: nothing written; Number format undecided: quantity 3200, price None
- **u20_contradictory_dates_in_email** (Two-pass LLMs (guarded)): expected `ask_supplier ['contradiction']`, got `buyer_review ['date_shift']` - routed buyer_review, true route ask_supplier; wrong fields: delivery_date. System said: Delivery 2027-05-07 is 14 days after 2027-04-23 (class C)
- **u19_missing_price_prose_de** (Single LLM (no guardrails)): expected `ask_supplier ['missing_info']`, got `buyer_review ['ambiguous_number']` - routed buyer_review, true route ask_supplier. System said: Number format undecided: quantity 3200, price None
- **u20_contradictory_dates_in_email** (Single LLM (no guardrails)): expected `ask_supplier ['contradiction']`, got `buyer_review ['date_shift']` - routed buyer_review, true route ask_supplier; wrong fields: delivery_date. System said: Delivery 2027-05-07 is 14 days after 2027-04-23 (class C)
- **u18_missing_date_prose_en** (Offline regex reader): expected `ask_supplier ['missing_info']`, got `buyer_review []` - routed buyer_review, true route ask_supplier; wrong fields: quantity, unit_price, po_line. System said: no decision for this line
- **u19_missing_price_prose_de** (Offline regex reader): expected `ask_supplier ['missing_info']`, got `buyer_review []` - routed buyer_review, true route ask_supplier; wrong fields: quantity, delivery_date, unit_price, po_line. System said: no decision for this line
- **u20_contradictory_dates_in_email** (Offline regex reader): expected `ask_supplier ['contradiction']`, got `buyer_review []` - routed buyer_review, true route ask_supplier; wrong fields: quantity, unit_price, po_line. System said: no decision for this line
- **u01_clean_prose_en** (Offline regex reader): expected `auto_accept ['match']`, got `buyer_review []` - routed buyer_review, true route auto_accept; wrong fields: quantity, delivery_date, unit_price, po_line. System said: no decision for this line

## Limits

- Small sample (20 unseen prose confirmations): Wilson intervals are wide; treat as directional evidence, not a production SLA.
- Author-written synthetic emails, not real customer PDFs or ERP logs.
- Free-tier OpenRouter models include queue latency and rate-limit waits; paid tiers are faster.
- Confidence calibration table is disabled here because it was fitted on synthetic templates, not free-form prose.
