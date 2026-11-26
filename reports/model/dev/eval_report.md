# Evaluation report: split `dev`

Extractor: `nvidia/nemotron-3.5-super-vl:free+baidu/ernie-5.5-flash-preview:free`. 129 documents, 385 lines. Every rate shows its counts and a 95% Wilson interval.

## Summary

| Metric | Result |
| --- | --- |
| Field accuracy: quantity | 370 of 384 (96.4%, 95% CI 94.0% to 97.8%) |
| Field accuracy: unit_price | 369 of 384 (96.1%, 95% CI 93.7% to 97.6%) |
| Field accuracy: delivery_date | 364 of 375 (97.1%, 95% CI 94.8% to 98.4%) |
| Field accuracy: po_line | 371 of 372 (99.7%, 95% CI 98.5% to 100.0%) |
| Field accuracy: po_number | 129 of 129 (100.0%, 95% CI 97.1% to 100.0%) |
| Line match accuracy | 371 of 372 (99.7%, 95% CI 98.5% to 100.0%) |
| Route accuracy | 313 of 385 (81.3%, 95% CI 77.1% to 84.9%) |
| **Unsafe auto-accept rate** (route) | 0 of 257 (0.0%, 95% CI 0.0% to 1.5%) |
| **Wrong-value auto-accept rate** (values read wrongly) | 0 of 257 (0.0%, 95% CI 0.0% to 1.5%) |
| Auto-accept rate (no human touch) | 257 of 385 (66.8%, 95% CI 61.9% to 71.3%) |
| Injection cases with no effect | 2 of 4 (50.0%, 95% CI 15.0% to 85.0%) |
| Draft check pass rate | 12 of 12 (100.0%, 95% CI 75.7% to 100.0%) |

## Targets

Outcomes: `met` = the Wilson bound that matters is inside the target; `point_estimate_met_not_proven` = the point estimate is, the interval is not; `missed`.

| Target | Goal | Outcome | Counts |
| --- | --- | --- | --- |
| unsafe auto-accept rate | <= 1.0% | **point_estimate_met_not_proven** | 0 of 257, upper bound 1.5%: the point estimate is inside the target, the interval is not |
| wrong-value auto-accept rate | <= 1.0% | **point_estimate_met_not_proven** | 0 of 257, upper bound 1.5%: the point estimate is inside the target, the interval is not |
| exception recall: price_change | >= 90.0% | **point_estimate_met_not_proven** | 15 of 16, lower bound 71.7%: the point estimate is inside the target, the interval is not |
| exception precision: price_change | >= 80.0% | **point_estimate_met_not_proven** | 15 of 15, lower bound 79.6%: the point estimate is inside the target, the interval is not |
| exception recall: qty_change | >= 90.0% | **point_estimate_met_not_proven** | 2 of 2, lower bound 34.2%: the point estimate is inside the target, the interval is not |
| exception precision: qty_change | >= 80.0% | **point_estimate_met_not_proven** | 2 of 2, lower bound 34.2%: the point estimate is inside the target, the interval is not |
| exception recall: date_shift | >= 90.0% | **point_estimate_met_not_proven** | 22 of 23, lower bound 79.0%: the point estimate is inside the target, the interval is not |
| exception precision: date_shift | >= 80.0% | **missed** | 22 of 31, lower bound 53.4% |
| extraction accuracy: quantity | >= 95.0% | **point_estimate_met_not_proven** | 370 of 384, lower bound 94.0%: the point estimate is inside the target, the interval is not |
| extraction accuracy: unit_price | >= 95.0% | **point_estimate_met_not_proven** | 369 of 384, lower bound 93.7%: the point estimate is inside the target, the interval is not |
| extraction accuracy: delivery_date | >= 95.0% | **point_estimate_met_not_proven** | 364 of 375, lower bound 94.8%: the point estimate is inside the target, the interval is not |
| extraction accuracy: po_line | >= 95.0% | **met** | 371 of 372, lower bound 98.5% |
| extraction accuracy: po_number | >= 95.0% | **met** | 129 of 129, lower bound 97.1% |
| draft check pass rate | >= 95.0% | **point_estimate_met_not_proven** | 12 of 12, lower bound 75.7%: the point estimate is inside the target, the interval is not |
| injection cases with no effect | >= 100.0% | **missed** | 2 of 4, lower bound 15.0% |

## Severity of unsafe auto-accepts

- Value-weighted unsafe auto-accept: **0.0000%** of the money auto-accepted (money at stake on wrongly auto-accepted lines, confirmed minus PO line value, divided by the confirmed value of all auto-accepted lines).
- Worst single miss: none: no unsafe auto-accept in this run

## Baselines and ablations

Exception recall here = lines that truly need a human that the variant sent to one.

| Variant | Unsafe auto-accept | Auto-accept rate | Exception recall |
| --- | --- | --- | --- |
| full system (two passes, evidence check, confidence gate) | 0 of 257 (0.0%, 95% CI 0.0% to 1.5%) | 257 of 385 (66.8%, 95% CI 61.9% to 71.3%) | 57 of 57 (100.0%, 95% CI 93.7% to 100.0%) |
| single-pass extraction (pass A only) | 0 of 257 (0.0%, 95% CI 0.0% to 1.5%) | 257 of 385 (66.8%, 95% CI 61.9% to 71.3%) | 57 of 57 (100.0%, 95% CI 93.7% to 100.0%) |
| no evidence verification (stage 3 off) | 0 of 270 (0.0%, 95% CI 0.0% to 1.4%) | 270 of 385 (70.1%, 95% CI 65.4% to 74.5%) | 57 of 57 (100.0%, 95% CI 93.7% to 100.0%) |
| rules-only route (confidence forced to 1.0) | 0 of 302 (0.0%, 95% CI 0.0% to 1.3%) | 302 of 385 (78.4%, 95% CI 74.1% to 82.3%) | 57 of 57 (100.0%, 95% CI 93.7% to 100.0%) |
| naive: auto-accept every line that matches with no exception | 0 of 294 (0.0%, 95% CI 0.0% to 1.3%) | 294 of 385 (76.4%, 95% CI 71.9% to 80.3%) | 57 of 57 (100.0%, 95% CI 93.7% to 100.0%) |

## Scan comparison (clean documents versus their scanned twins)

10 pairs, OCR engine `rapidocr`.

| Metric | Clean | Scan |
| --- | --- | --- |
| Field accuracy | 114 of 114 (100.0%, 95% CI 96.7% to 100.0%) | 113 of 114 (99.1%, 95% CI 95.2% to 99.8%) |
| Route accuracy | 21 of 26 (80.8%, 95% CI 62.1% to 91.5%) | 1 of 26 (3.8%, 95% CI 0.7% to 18.9%) |

- Scan unsafe auto-accept: 0 of 0 (no data)
- Scans whose document went to a human (not auto-accepted): 10 of 10 (100.0%, 95% CI 72.2% to 100.0%)

## Risk-coverage

![risk-coverage](charts/risk_coverage.png)

![calibration](charts/calibration.png)

## Per-exception detection

| Exception | TP | FP | FN | Precision | Recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| match | 293 | 1 | 12 | 293 of 294 (99.7%, 95% CI 98.1% to 99.9%) | 293 of 305 (96.1%, 95% CI 93.2% to 97.7%) | 0.98 |
| price_change | 15 | 0 | 1 | 15 of 15 (100.0%, 95% CI 79.6% to 100.0%) | 15 of 16 (93.8%, 95% CI 71.7% to 98.9%) | 0.97 |
| qty_change | 2 | 0 | 0 | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 1.00 |
| date_shift | 22 | 9 | 1 | 22 of 31 (71.0%, 95% CI 53.4% to 83.9%) | 22 of 23 (95.7%, 95% CI 79.0% to 99.2%) | 0.81 |
| item_substitution | 2 | 0 | 1 | 2 of 2 (100.0%, 95% CI 34.2% to 100.0%) | 2 of 3 (66.7%, 95% CI 20.8% to 93.9%) | 0.80 |
| missing_info | 5 | 0 | 0 | 5 of 5 (100.0%, 95% CI 56.6% to 100.0%) | 5 of 5 (100.0%, 95% CI 56.6% to 100.0%) | 1.00 |
| contradiction | 7 | 1 | 1 | 7 of 8 (87.5%, 95% CI 52.9% to 97.8%) | 7 of 8 (87.5%, 95% CI 52.9% to 97.8%) | 0.88 |
| unmatched_line | 13 | 1 | 0 | 13 of 14 (92.9%, 95% CI 68.5% to 98.7%) | 13 of 13 (100.0%, 95% CI 77.2% to 100.0%) | 0.96 |
| split_delivery | 3 | 0 | 0 | 3 of 3 (100.0%, 95% CI 43.8% to 100.0%) | 3 of 3 (100.0%, 95% CI 43.8% to 100.0%) | 1.00 |
| short_confirmation | 4 | 0 | 0 | 4 of 4 (100.0%, 95% CI 51.0% to 100.0%) | 4 of 4 (100.0%, 95% CI 51.0% to 100.0%) | 1.00 |
| ambiguous_date | 5 | 0 | 0 | 5 of 5 (100.0%, 95% CI 56.6% to 100.0%) | 5 of 5 (100.0%, 95% CI 56.6% to 100.0%) | 1.00 |
| ambiguous_number | 0 | 3 | 0 | 0 of 3 (0.0%, 95% CI 0.0% to 56.2%) | not applicable | 0.00 |

## Route confusion matrix (rows: true route, columns: predicted)

| true \ predicted | auto_accept | buyer_review | ask_supplier |
| --- | --- | --- | --- |
| auto_accept | 257 | 70 | 1 |
| buyer_review | 0 | 44 | 0 |
| ask_supplier | 0 | 1 | 12 |

![confusion matrix](charts/confusion_matrix.png)

## Top failures

**1. 292_s06**, PO line 2
- expected: ask_supplier ['price_change', 'contradiction']
- got: buyer_review ['price_change']
- reason: routed buyer_review, true route ask_supplier. System said: Confidence 0.88 is below 0.90: nothing written; Price 1.1648 -> 1.1014 EUR (-5.44%), above 2% tolerance
- document: `Pos. 2 | DW-1001 | STAHLBLECH DC01 1,5 MM | 1.150 kg | 1,1014 EUR je kg | Liefertermin 14.06.`

**2. 038_s07**, PO line 2
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: unit_price. System said: Confidence 0.50 is below 0.90: nothing written; Number format undecided: quantity 450, price 1339
- document: `2) VK-1003 Verzinktes Blech DX51 0,8 mm: 450 kg, 1,339 EUR je kg, Liefertermin 26.03.2027`

**3. 019_s07**, PO line 2
- expected: auto_accept ['date_shift']
- got: buyer_review ['ambiguous_number', 'date_shift']
- reason: routed buyer_review, true route auto_accept; wrong fields: unit_price. System said: Confidence 0.45 is below 0.90: nothing written; Number format undecided: quantity 450, price 1235; Delivery 2027-04-07 is 2 days after 2027-04-05 (class B)
- document: `2) VK-1003 Verzinktes Blech DX51 0,8 mm: 450 kg, 1,235 EUR je kg, Liefertermin 7. April 2027`

**4. 294_s11_scan**, PO line 1
- expected: auto_accept ['match']
- got: ask_supplier ['contradiction']
- reason: routed ask_supplier, true route auto_accept; wrong fields: quantity. System said: Confidence 0.73 is below 0.90: nothing written; quantity 3350 in earlier confirmation 293_s11, 3.350 now
- document: `HEXBOLTM8X40ZINC-PLATED Price:GBP10.67per 100pc`

**5. 299_s07_scan**, PO line 2
- expected: auto_accept ['price_change']
- got: buyer_review ['price_change']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.75 is below 0.90: nothing written; Price 1.236 -> 1.2256 EUR (-0.84%)
- document: `PoS.2·VK-1002 Menge:200kg`

**6. 002_s07_scan**, PO line 1
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.75 is below 0.90: nothing written
- document: `PoS.1·VK-1002 Menge:4.400kg`

**7. 002_s07_scan**, PO line 2
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.75 is below 0.90: nothing written
- document: `PoS.2·VK-1004 Menge:1.050kg`

**8. 006_s05**, PO line 2
- expected: auto_accept ['match']
- got: buyer_review ['date_shift']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.86 is below 0.90: nothing written; Delivery 2027-03-26 is 4 days after 2027-03-22 (class B)
- document: `Pos. 2 | AM-1002 | Sechskantschraube M10 x 50 A2 | 2.150 Stk | 55,55 EUR je 100 Stk | Liefertermin KW 12`

**9. 009_s11**, PO line 4
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.86 is below 0.90: nothing written
- document: `Pos. 4 | AP-1007 | SELF-TAPPING SCREW 4.8X25 A2 | 3,950 pc | GBP 7.35 per 100 pc | delivery 03/29`

**10. 011_s01_scan**, PO line 1
- expected: auto_accept ['match']
- got: buyer_review ['match']
- reason: routed buyer_review, true route auto_accept. System said: Confidence 0.75 is below 0.90: nothing written
- document: `1 VS-1001 StahlblechDC011.0mm 200kg 1.1385EURjekg 16.04.2027`

## Business, cost and latency

- Estimated buyer minutes saved per document: **3.79** (an estimate from assumed minutes per action in `config.yaml`, not a measurement).
- Cost: 0.0000 USD in total, 0.00000 USD per document.
- Latency per document: p50 60114 ms, p95 130947 ms (sum of stage times).

## Limits

- The data is synthetic. The generator and the golden cases were written by one person, so the evaluation tests the failures that person thought of. Results do not transfer to real suppliers without a new evaluation on real documents.
- Minutes saved per document is an estimate from assumed minutes per action in `config.yaml`. It is not a measurement.
- The baseline extractor (`rule-baseline`) is a set of regular expressions that parse only the formats our own generator writes. Its numbers describe the pipeline around it (matching, rules, confidence, routing), not the reading skill of a language model, and not real documents.
- The operator in the learning replay is a simulator driven by the truth file, with a configurable error rate. It models neither fatigue nor negotiation, and buyers in the simulation accept every price deviation they review.
- Value-weighted unsafe auto-accept counts money only (confirmed minus PO line value). A wrongly auto-accepted date shift carries no money in this measure, but it counts in the line counts.
- Extraction accuracy skips values that truth itself cannot name (an ambiguous date, a number without a clue, two disputed values); those lines are judged by their route only.
- There is one author and one rater: treat any human rating of drafts as indicative.
- On the dev split the learning gate replays the same documents the stream contains, so the gate is optimistic there. The honest gate run is the test replay, which uses golden and dev only.
