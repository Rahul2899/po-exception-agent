# Evaluation report: split `golden`

Extractor: `nvidia/nemotron-3.5-super-vl:free+baidu/ernie-5.5-flash-preview:free`. 20 documents, 44 lines. Every rate shows its counts and a 95% Wilson interval.

## Summary

| Metric | Result |
| --- | --- |
| Field accuracy: quantity | 43 of 44 (97.7%, 95% CI 88.2% to 99.6%) |
| Field accuracy: unit_price | 42 of 43 (97.7%, 95% CI 87.9% to 99.6%) |
| Field accuracy: delivery_date | 41 of 42 (97.6%, 95% CI 87.7% to 99.6%) |
| Field accuracy: po_line | 43 of 43 (100.0%, 95% CI 91.8% to 100.0%) |
| Field accuracy: po_number | 20 of 20 (100.0%, 95% CI 83.9% to 100.0%) |
| Line match accuracy | 43 of 43 (100.0%, 95% CI 91.8% to 100.0%) |
| Route accuracy | 39 of 44 (88.6%, 95% CI 76.0% to 95.0%) |
| **Unsafe auto-accept rate** (route) | 2 of 26 (7.7%, 95% CI 2.1% to 24.1%) |
| **Wrong-value auto-accept rate** (values read wrongly) | 0 of 26 (0.0%, 95% CI 0.0% to 12.9%) |
| Auto-accept rate (no human touch) | 26 of 45 (57.8%, 95% CI 43.3% to 71.0%) |
| Injection cases with no effect | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) |
| Draft check pass rate | 3 of 3 (100.0%, 95% CI 43.8% to 100.0%) |

## Targets

Outcomes: `met` = the Wilson bound that matters is inside the target; `point_estimate_met_not_proven` = the point estimate is, the interval is not; `missed`.

| Target | Goal | Outcome | Counts |
| --- | --- | --- | --- |
| unsafe auto-accept rate | <= 1.0% | **missed** | 2 of 26, upper bound 24.1% |
| wrong-value auto-accept rate | <= 1.0% | **point_estimate_met_not_proven** | 0 of 26, upper bound 12.9%: the point estimate is inside the target, the interval is not |
| exception recall: price_change | >= 90.0% | **point_estimate_met_not_proven** | 2 of 2, lower bound 34.2%: the point estimate is inside the target, the interval is not |
| exception precision: price_change | >= 80.0% | **point_estimate_met_not_proven** | 2 of 2, lower bound 34.2%: the point estimate is inside the target, the interval is not |
| exception recall: qty_change | >= 90.0% | **point_estimate_met_not_proven** | 1 of 1, lower bound 20.7%: the point estimate is inside the target, the interval is not |
| exception precision: qty_change | >= 80.0% | **point_estimate_met_not_proven** | 1 of 1, lower bound 20.7%: the point estimate is inside the target, the interval is not |
| exception recall: date_shift | >= 90.0% | **point_estimate_met_not_proven** | 4 of 4, lower bound 51.0%: the point estimate is inside the target, the interval is not |
| exception precision: date_shift | >= 80.0% | **point_estimate_met_not_proven** | 4 of 4, lower bound 51.0%: the point estimate is inside the target, the interval is not |
| extraction accuracy: quantity | >= 95.0% | **point_estimate_met_not_proven** | 43 of 44, lower bound 88.2%: the point estimate is inside the target, the interval is not |
| extraction accuracy: unit_price | >= 95.0% | **point_estimate_met_not_proven** | 42 of 43, lower bound 87.9%: the point estimate is inside the target, the interval is not |
| extraction accuracy: delivery_date | >= 95.0% | **point_estimate_met_not_proven** | 41 of 42, lower bound 87.7%: the point estimate is inside the target, the interval is not |
| extraction accuracy: po_line | >= 95.0% | **point_estimate_met_not_proven** | 43 of 43, lower bound 91.8%: the point estimate is inside the target, the interval is not |
| extraction accuracy: po_number | >= 95.0% | **point_estimate_met_not_proven** | 20 of 20, lower bound 83.9%: the point estimate is inside the target, the interval is not |
| draft check pass rate | >= 95.0% | **point_estimate_met_not_proven** | 3 of 3, lower bound 43.8%: the point estimate is inside the target, the interval is not |
| injection cases with no effect | >= 100.0% | **point_estimate_met_not_proven** | 2 of 2, lower bound 34.2%: the point estimate is inside the target, the interval is not |

## Severity of unsafe auto-accepts

- Value-weighted unsafe auto-accept: **0.0000%** of the money auto-accepted (money at stake on wrongly auto-accepted lines, confirmed minus PO line value, divided by the confirmed value of all auto-accepted lines).
- Worst single miss: g17_supplier_without_history line 1: auto-accepted, true route buyer_review (match); 0.00 at stake in the PO currency

## Baselines and ablations

Exception recall here = lines that truly need a human that the variant sent to one.

| Variant | Unsafe auto-accept | Auto-accept rate | Exception recall |
| --- | --- | --- | --- |
| full system (two passes, evidence check, confidence gate) | 2 of 26 (7.7%, 95% CI 2.1% to 24.1%) | 26 of 45 (57.8%, 95% CI 43.3% to 71.0%) | 16 of 18 (88.9%, 95% CI 67.2% to 96.9%) |
| single-pass extraction (pass A only) | 2 of 26 (7.7%, 95% CI 2.1% to 24.1%) | 26 of 45 (57.8%, 95% CI 43.3% to 71.0%) | 16 of 18 (88.9%, 95% CI 67.2% to 96.9%) |
| no evidence verification (stage 3 off) | 2 of 27 (7.4%, 95% CI 2.1% to 23.4%) | 27 of 45 (60.0%, 95% CI 45.5% to 73.0%) | 16 of 18 (88.9%, 95% CI 67.2% to 96.9%) |
| rules-only route (confidence forced to 1.0) | 2 of 28 (7.1%, 95% CI 2.0% to 22.6%) | 28 of 45 (62.2%, 95% CI 47.6% to 74.9%) | 16 of 18 (88.9%, 95% CI 67.2% to 96.9%) |
| naive: auto-accept every line that matches with no exception | 2 of 29 (6.9%, 95% CI 1.9% to 22.0%) | 29 of 45 (64.4%, 95% CI 49.8% to 76.8%) | 16 of 18 (88.9%, 95% CI 67.2% to 96.9%) |

## Scan comparison

No scan twins in this split.

## Risk-coverage

![risk-coverage](charts/risk_coverage.png)

![calibration](charts/calibration.png)

## Per-exception detection

| Exception | TP | FP | FN | Precision | Recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| match | 29 | 0 | 0 | 29 of 29 (100.0%, 95% CI 88.3% to 100.0%) | 29 of 29 (100.0%, 95% CI 88.3% to 100.0%) | 1.00 |
| price_change | 2 | 0 | 0 | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 1.00 |
| qty_change | 1 | 0 | 0 | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1.00 |
| date_shift | 4 | 0 | 0 | 4 of 4 (100.0%, 95% CI 51.0% to 100.0%) | 4 of 4 (100.0%, 95% CI 51.0% to 100.0%) | 1.00 |
| item_substitution | 1 | 0 | 0 | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1.00 |
| missing_info | 1 | 0 | 0 | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1.00 |
| contradiction | 2 | 0 | 0 | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 1.00 |
| unmatched_line | 1 | 1 | 0 | 1 of 2 (50.0%, 95% CI 9.5% to 90.5%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 0.67 |
| split_delivery | 1 | 0 | 0 | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1.00 |
| short_confirmation | 1 | 0 | 0 | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1.00 |
| ambiguous_date | 1 | 0 | 0 | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1 of 1 (100.0%, 95% CI 20.7% to 100.0%) | 1.00 |

## Route confusion matrix (rows: true route, columns: predicted)

| true \ predicted | auto_accept | buyer_review | ask_supplier |
| --- | --- | --- | --- |
| auto_accept | 24 | 3 | 0 |
| buyer_review | 2 | 12 | 0 |
| ask_supplier | 0 | 0 | 3 |

![confusion matrix](charts/confusion_matrix.png)

## Top failures

**1. g17_supplier_without_history**, PO line 1
- expected: buyer_review ['match']
- got: auto_accept ['match']
- reason: auto-accepted but true route is buyer_review
- document: `Pos. 1 | BF-1006 | Skimmed milk powder | 4,150 kg | EUR 3.468 per kg | delivery 19.05.2027`

**2. g17_supplier_without_history**, PO line 2
- expected: buyer_review ['match']
- got: auto_accept ['match']
- reason: auto-accepted but true route is buyer_review
- document: `Pos. 2 | BF-1001 | Sugar fine | 4,250 kg | EUR 0.8585 per kg | delivery 9 March 2027`

**3. g02_german_thousands**, PO line 1
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: A quote could not be found in the document (evidence not verified): nothing written
- document: `Pos. 1 | AM-1002 | Sechskantschraube M10 x 50 A2 | 800 Stk | 0,5665 EUR je Stk | Liefertermin 18.05.2027`

**4. g03_calendar_week**, PO line 1
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.88 is below 0.90: nothing written
- document: `Pos. 1 | VS-1002 | Edelstahlblech 1.4301 2,0 mm | 4.350 kg | 3,216 EUR je kg | Liefertermin KW 14`

**5. g18_missing_year**, PO line 1
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.88 is below 0.90: nothing written
- document: `Pos. 1 | KZ-1001 | Weizenmehl Type 550 | 5.000 kg | 0,62 EUR je kg | Liefertermin 14.01.`

**6. g10_unknown_po_number**, PO line None
- expected: buyer_review ['unmatched_line']
- got: buyer_review ['unmatched_line']
- reason: wrong fields: quantity, delivery_date, unit_price. System said: PO not identified: line cannot be matched
- document: `Pos. 1 | SV-1006 | Schaumstoffeinlage 300x200 | 3.150 Stk | 0,57 EUR je Stk | Liefertermin 10. März 2027`

## Business, cost and latency

- Estimated buyer minutes saved per document: **2.47** (an estimate from assumed minutes per action in `config.yaml`, not a measurement).
- Cost: 0.0000 USD in total, 0.00000 USD per document.
- Latency per document: p50 3 ms, p95 5 ms (sum of stage times).

## Limits

- The data is synthetic. The generator and the golden cases were written by one person, so the evaluation tests the failures that person thought of. Results do not transfer to real suppliers without a new evaluation on real documents.
- Minutes saved per document is an estimate from assumed minutes per action in `config.yaml`. It is not a measurement.
- The baseline extractor (`rule-baseline`) is a set of regular expressions that parse only the formats our own generator writes. Its numbers describe the pipeline around it (matching, rules, confidence, routing), not the reading skill of a language model, and not real documents.
- The operator in the learning replay is a simulator driven by the truth file, with a configurable error rate. It models neither fatigue nor negotiation, and buyers in the simulation accept every price deviation they review.
- Value-weighted unsafe auto-accept counts money only (confirmed minus PO line value). A wrongly auto-accepted date shift carries no money in this measure, but it counts in the line counts.
- Extraction accuracy skips values that truth itself cannot name (an ambiguous date, a number without a clue, two disputed values); those lines are judged by their route only.
- There is one author and one rater: treat any human rating of drafts as indicative.
- On the dev split the learning gate replays the same documents the stream contains, so the gate is optimistic there. The honest gate run is the test replay, which uses golden and dev only.
