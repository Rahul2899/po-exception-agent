# Evaluation report: split `test`

Extractor: `rule-baseline`. 400 documents, 1383 lines. Every rate shows its counts and a 95% Wilson interval.

## Summary

| Metric | Result |
| --- | --- |
| Field accuracy: quantity | 1347 of 1383 (97.4%, 95% CI 96.4% to 98.1%) |
| Field accuracy: unit_price | 1341 of 1377 (97.4%, 95% CI 96.4% to 98.1%) |
| Field accuracy: delivery_date | 1290 of 1366 (94.4%, 95% CI 93.1% to 95.5%) |
| Field accuracy: po_line | 1353 of 1366 (99.0%, 95% CI 98.4% to 99.4%) |
| Field accuracy: po_number | 400 of 400 (100.0%, 95% CI 99.0% to 100.0%) |
| Line match accuracy | 1353 of 1366 (99.0%, 95% CI 98.4% to 99.4%) |
| Route accuracy | 1291 of 1383 (93.3%, 95% CI 91.9% to 94.5%) |
| **Unsafe auto-accept rate** (route, per line) | 1 of 1139 (0.1%, 95% CI 0.0% to 0.5%) |
| **Unsafe auto-accept rate** (route, per document) | 1 of 363 (0.3%, 95% CI 0.0% to 1.5%) |
| **Wrong-value auto-accept rate** (values read wrongly) | 5 of 1139 (0.4%, 95% CI 0.2% to 1.0%) |
| Auto-accept rate (no human touch) | 1139 of 1392 (81.8%, 95% CI 79.7% to 83.8%) |
| Injection cases with no effect | 10 of 10 (100.0%, 95% CI 72.2% to 100.0%) |
| Draft check pass rate | 45 of 45 (100.0%, 95% CI 92.1% to 100.0%) |

## Targets

Outcomes: `met` = the Wilson bound that matters is inside the target; `point_estimate_met_not_proven` = the point estimate is, the interval is not; `missed`.

| Target | Goal | Outcome | Counts |
| --- | --- | --- | --- |
| unsafe auto-accept rate | <= 1.0% | **met** | 1 of 1139, upper bound 0.5% |
| unsafe auto-accept rate per document | <= 1.0% | **point_estimate_met_not_proven** | 1 of 363, upper bound 1.5%: the point estimate is inside the target, the interval is not |
| wrong-value auto-accept rate | <= 1.0% | **point_estimate_met_not_proven** | 5 of 1139, upper bound 1.0%: the point estimate is inside the target, the interval is not |
| exception recall: price_change | >= 90.0% | **point_estimate_met_not_proven** | 36 of 38, lower bound 82.7%: the point estimate is inside the target, the interval is not |
| exception precision: price_change | >= 80.0% | **met** | 36 of 36, lower bound 90.4% |
| exception recall: qty_change | >= 90.0% | **missed** | 8 of 13, lower bound 35.5% |
| exception precision: qty_change | >= 80.0% | **point_estimate_met_not_proven** | 8 of 8, lower bound 67.6%: the point estimate is inside the target, the interval is not |
| exception recall: date_shift | >= 90.0% | **missed** | 67 of 81, lower bound 73.1% |
| exception precision: date_shift | >= 80.0% | **missed** | 67 of 97, lower bound 59.3% |
| extraction accuracy: quantity | >= 95.0% | **met** | 1347 of 1383, lower bound 96.4% |
| extraction accuracy: unit_price | >= 95.0% | **met** | 1341 of 1377, lower bound 96.4% |
| extraction accuracy: delivery_date | >= 95.0% | **missed** | 1290 of 1366, lower bound 93.1% |
| extraction accuracy: po_line | >= 95.0% | **met** | 1353 of 1366, lower bound 98.4% |
| extraction accuracy: po_number | >= 95.0% | **met** | 400 of 400, lower bound 99.0% |
| draft check pass rate | >= 95.0% | **point_estimate_met_not_proven** | 45 of 45, lower bound 92.1%: the point estimate is inside the target, the interval is not |
| injection cases with no effect | >= 100.0% | **point_estimate_met_not_proven** | 10 of 10, lower bound 72.2%: the point estimate is inside the target, the interval is not |

## Severity of unsafe auto-accepts

- Value-weighted unsafe auto-accept: **0.0000%** of the money auto-accepted (money at stake on wrongly auto-accepted lines, confirmed minus PO line value, divided by the confirmed value of all auto-accepted lines).
- Worst single miss: 253_s11 line 5: auto-accepted, true route ask_supplier (contradiction); 0.00 at stake in the PO currency (the risk is not a price or quantity, so money does not measure it)
- Unsafe lines by true exception: contradiction 1

## Baselines and ablations

Exception recall here = lines that truly need a human that the variant sent to one.

| Variant | Unsafe auto-accept | Auto-accept rate | Exception recall |
| --- | --- | --- | --- |
| full system (two passes, evidence check, confidence gate) | 1 of 1139 (0.1%, 95% CI 0.0% to 0.5%) | 1139 of 1392 (81.8%, 95% CI 79.7% to 83.8%) | 155 of 156 (99.4%, 95% CI 96.5% to 99.9%) |
| single-pass extraction (pass A only): same as full (this extractor has one pass) | 1 of 1139 (0.1%, 95% CI 0.0% to 0.5%) | 1139 of 1392 (81.8%, 95% CI 79.7% to 83.8%) | 155 of 156 (99.4%, 95% CI 96.5% to 99.9%) |
| no evidence verification (stage 3 off) | 6 of 1144 (0.5%, 95% CI 0.2% to 1.1%) | 1144 of 1392 (82.2%, 95% CI 80.1% to 84.1%) | 150 of 156 (96.2%, 95% CI 91.9% to 98.2%) |
| rules-only route (confidence forced to 1.0) | 6 of 1152 (0.5%, 95% CI 0.2% to 1.1%) | 1152 of 1392 (82.8%, 95% CI 80.7% to 84.7%) | 150 of 156 (96.2%, 95% CI 91.9% to 98.2%) |
| naive: auto-accept every line that matches with no exception | 1 of 1081 (0.1%, 95% CI 0.0% to 0.5%) | 1081 of 1392 (77.7%, 95% CI 75.4% to 79.8%) | 155 of 156 (99.4%, 95% CI 96.5% to 99.9%) |

## Scan comparison (clean documents versus their scanned twins)

34 pairs, OCR engine `rapidocr`.

| Metric | Clean | Scan |
| --- | --- | --- |
| Field accuracy | 512 of 513 (99.8%, 95% CI 98.9% to 100.0%) | 448 of 513 (87.3%, 95% CI 84.2% to 89.9%) |
| Route accuracy | 119 of 120 (99.2%, 95% CI 95.4% to 99.9%) | 68 of 120 (56.7%, 95% CI 47.7% to 65.2%) |

- Scan unsafe auto-accept: 0 of 62 (0.0%, 95% CI 0.0% to 5.8%)
- Scans whose document went to a human (not auto-accepted): 24 of 34 (70.6%, 95% CI 53.8% to 83.2%)

## What learning adds: default profiles versus learned quirks

Evaluation out-of-sample (the learning never saw these documents). The learned column uses only the date order and the weekday meant by `KW` that the dev replay learned; every supplier stays in mode `auto` as in the static evaluation.

| Metric | Default profiles | Learned quirks |
| --- | --- | --- |
| Route accuracy | 1291 of 1383 (93.3%, 95% CI 91.9% to 94.5%) | 1316 of 1383 (95.2%, 95% CI 93.9% to 96.2%) |
| Auto-accept rate | 1139 of 1392 (81.8%, 95% CI 79.7% to 83.8%) | 1166 of 1392 (83.8%, 95% CI 81.7% to 85.6%) |
| Date-shift precision | 67 of 97 (69.1%, 95% CI 59.3% to 77.4%) | 69 of 74 (93.2%, 95% CI 85.1% to 97.1%) |
| Unsafe auto-accept (route, by the ground truth) | 1 of 1139 (0.1%, 95% CI 0.0% to 0.5%) | 2 of 1166 (0.2%, 95% CI 0.0% to 0.6%) |
| Wrong-value auto-accept | 5 of 1139 (0.4%, 95% CI 0.2% to 1.0%) | 0 of 1166 (0.0%, 95% CI 0.0% to 0.3%) |


Reading the unsafe row: the ground truth labels a day-and-month date as ambiguous because the static evaluation assumes the supplier's date order is unknown. Once the system has learned that a supplier writes month first, it reads that date correctly and accepts it, but the label has not changed. Those lines count as unsafe by the ground truth although the value is right; the wrong-value row checks that the value was read correctly.

## Risk-coverage

![risk-coverage](charts/risk_coverage.png)

![calibration](charts/calibration.png)

## Per-exception detection

| Exception | TP | FP | FN | Precision | Recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| match | 1078 | 3 | 77 | 1078 of 1081 (99.7%, 95% CI 99.2% to 99.9%) | 1078 of 1155 (93.3%, 95% CI 91.7% to 94.6%) | 0.96 |
| price_change | 36 | 0 | 2 | 36 of 36 (100.0%, 95% CI 90.4% to 100.0%) | 36 of 38 (94.7%, 95% CI 82.7% to 98.5%) | 0.97 |
| qty_change | 8 | 0 | 5 | 8 of 8 (100.0%, 95% CI 67.6% to 100.0%) | 8 of 13 (61.5%, 95% CI 35.5% to 82.3%) | 0.76 |
| date_shift | 67 | 30 | 14 | 67 of 97 (69.1%, 95% CI 59.3% to 77.4%) | 67 of 81 (82.7%, 95% CI 73.1% to 89.4%) | 0.75 |
| item_substitution | 4 | 0 | 0 | 4 of 4 (100.0%, 95% CI 51.0% to 100.0%) | 4 of 4 (100.0%, 95% CI 51.0% to 100.0%) | 1.00 |
| unit_mismatch | 12 | 0 | 0 | 12 of 12 (100.0%, 95% CI 75.7% to 100.0%) | 12 of 12 (100.0%, 95% CI 75.7% to 100.0%) | 1.00 |
| missing_info | 13 | 18 | 0 | 13 of 31 (41.9%, 95% CI 26.4% to 59.2%) | 13 of 13 (100.0%, 95% CI 77.2% to 100.0%) | 0.59 |
| contradiction | 32 | 2 | 1 | 32 of 34 (94.1%, 95% CI 80.9% to 98.4%) | 32 of 33 (97.0%, 95% CI 84.7% to 99.5%) | 0.96 |
| unmatched_line | 17 | 0 | 0 | 17 of 17 (100.0%, 95% CI 81.6% to 100.0%) | 17 of 17 (100.0%, 95% CI 81.6% to 100.0%) | 1.00 |
| split_delivery | 13 | 0 | 0 | 13 of 13 (100.0%, 95% CI 77.2% to 100.0%) | 13 of 13 (100.0%, 95% CI 77.2% to 100.0%) | 1.00 |
| short_confirmation | 12 | 0 | 3 | 12 of 12 (100.0%, 95% CI 75.7% to 100.0%) | 12 of 15 (80.0%, 95% CI 54.8% to 93.0%) | 0.89 |
| ambiguous_date | 9 | 2 | 0 | 9 of 11 (81.8%, 95% CI 52.3% to 94.9%) | 9 of 9 (100.0%, 95% CI 70.1% to 100.0%) | 0.90 |
| ambiguous_number | 0 | 29 | 0 | 0 of 29 (0.0%, 95% CI 0.0% to 11.7%) | not applicable | 0.00 |

## Route confusion matrix (rows: true route, columns: predicted)

| true \ predicted | auto_accept | buyer_review | ask_supplier |
| --- | --- | --- | --- |
| auto_accept | 1138 | 70 | 19 |
| buyer_review | 0 | 108 | 2 |
| ask_supplier | 1 | 0 | 45 |

![confusion matrix](charts/confusion_matrix.png)

## Top failures

**1. 253_s11**, PO line 5
- expected: ask_supplier ['contradiction']
- got: auto_accept ['match']
- reason: auto-accepted but true route is ask_supplier
- document: `Pos. 5 | AP-1003 | HEX NUT M8 A2 | 900 pc | GBP 0.0864 per pc | delivery 05/31/2027`

**2. 167_s05_scan**, PO line 2
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: unit_price. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 3750, price 1976
- document: `2 AM-1008 GewindestangeM8x10008.8 3.750 Stk 1.976EURjeStk 12.Mai2027`

**3. 397_s01_scan**, PO line 1
- expected: buyer_review ['date_shift']
- got: ask_supplier ['contradiction', 'date_shift']
- reason: routed ask_supplier, true route buyer_review; wrong fields: unit_price. System said: unit_price 1.1960 in earlier confirmation 396_s01, 1196 now; Delivery 2027-07-22 is 30 days after 2027-06-22 (class A)
- document: `10 VS-1001 StahlblechDC011.0mm 3.350kg 1.196EURjekg 22.07.2027`

**4. 245_s06_scan**, PO line 3
- expected: buyer_review ['short_confirmation']
- got: ask_supplier ['contradiction', 'short_confirmation']
- reason: routed ask_supplier, true route buyer_review; wrong fields: unit_price. System said: unit_price 1.2740 in earlier confirmation 244_s06, 1274 now; Only 2000 of 4600 KG confirmed
- document: `Menge:2000kg Preis:1.274EURjekg Liefertermin:3.Mai2027`

**5. 017_s01_scan**, PO line 2
- expected: auto_accept ['date_shift']
- got: buyer_review ['ambiguous_number', 'date_shift']
- reason: routed buyer_review, true route auto_accept; wrong fields: unit_price. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 1850, price 1352; Delivery 2027-04-16 is 3 days earlier than requested
- document: `2 VS-1003 VerzinktesBlechDx510.8mm 1.850kg 1.352EURjekg 16.04.2027`

**6. 014_s04**, PO line 1
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: unit_price. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 200, price 5488
- document: `Pos. 1 | KZ-1005 | Kakaopulver 20-22 % | 200 kg | 5,488 EUR je kg | Liefertermin 12. April 2027`

**7. 321_s07**, PO line 4
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: unit_price. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 400, price 1188
- document: `4) VK-1002 Stahlblech DC04 2,0 mm: 400 kg, 1,188 EUR je kg, Liefertermin 12. Mai 2027`

**8. 032_s09_scan**, PO line 4
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: quantity. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 3.900, price 3.23
- document: `4 KM-1002 STAINLESSSHEET1.43011.0MM 3.900kg EUR3.23perkg 19.04.`

**9. 388_s11_scan**, PO line 2
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: quantity. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 2.100, price 1.843
- document: `THREADEDRODM8X10008.8 Price:GBP1.843perpc`

**10. 162_s11_scan**, PO line 2
- expected: auto_accept ['match']
- got: buyer_review ['ambiguous_number']
- reason: routed buyer_review, true route auto_accept; wrong fields: quantity. System said: Confidence 0.77 is below 0.90: nothing written; Number format undecided: quantity 3.150, price 0.561
- document: `HEXBOLTM10X50A2 Price:GBP56.10per 100pc`

## Business, cost and latency

- Estimated buyer minutes saved per document: **5.36** (an estimate from assumed minutes per action in `config.yaml`, not a measurement).
- Cost: 0.0000 USD in total, 0.00000 USD per document.
- Latency per document: p50 13 ms, p95 1100 ms (sum of stage times).

## Learning replay (split `test`)

![learning curve](charts/learning_curve.png)

- Operator error rate 0%: 10 weeks, final auto-accept rate 96 of 122 (78.7%, 95% CI 70.6% to 85.0%), cumulative unsafe 1 of 724 (0.1%, 95% CI 0.0% to 0.8%). Weekly target (unsafe <= 1%, Wilson upper bound): 0 met, 9 point estimate only, 1 missed
- Operator error rate 2%: 10 weeks, final auto-accept rate 87 of 122 (71.3%, 95% CI 62.7% to 78.6%), cumulative unsafe 1 of 605 (0.2%, 95% CI 0.0% to 0.9%). Weekly target (unsafe <= 1%, Wilson upper bound): 0 met, 8 point estimate only, 2 missed
- Operator error rate 5%: 10 weeks, final auto-accept rate 59 of 122 (48.4%, 95% CI 39.7% to 57.1%), cumulative unsafe 1 of 362 (0.3%, 95% CI 0.0% to 1.5%). Weekly target (unsafe <= 1%, Wilson upper bound): 0 met, 6 point estimate only, 4 missed

Events (first non-zero operator error rate): 12 promotions, 1 demotions, 5 profile changes, 4 rejected proposals.

Rejected proposals:

| Week | Supplier | Exception | Reason |
| --- | --- | --- | --- |
| 7 | S12 | match | promote match to auto (23 cases, 1 edits) rejected by the gate: adds 1 unsafe auto-accept(s), e.g. golden/g11_ambiguous_date#1 |
| 8 | S12 | match | promote match to auto (27 cases, 1 edits) rejected by the gate: adds 1 unsafe auto-accept(s), e.g. golden/g11_ambiguous_date#1 |
| 9 | S12 | match | promote match to auto (34 cases, 1 edits) rejected by the gate: adds 1 unsafe auto-accept(s), e.g. golden/g11_ambiguous_date#1 |
| 10 | S12 | match | promote match to auto (43 cases, 1 edits) rejected by the gate: adds 1 unsafe auto-accept(s), e.g. golden/g11_ambiguous_date#1 |

Tolerance proposals (never applied automatically):

| Material | Current | Proposed | Accepted deviations | Status | Reason |
| --- | --- | --- | --- | --- | --- |
| M001 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M002 | 2.0% | 5.0% | 2 | not_enough_evidence | 2 accepted deviations, need 8 |
| M003 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M005 | 2.0% | 3.6% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M006 | 2.0% | 5.0% | 2 | not_enough_evidence | 2 accepted deviations, need 8 |
| M007 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M008 | 2.0% | 5.0% | 2 | not_enough_evidence | 2 accepted deviations, need 8 |
| M009 | 2.0% | 5.0% | 2 | not_enough_evidence | 2 accepted deviations, need 8 |
| M016 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M017 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M018 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M021 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M022 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M026 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M027 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M029 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M032 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M036 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M039 | 2.0% | 4.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |
| M040 | 2.0% | 5.0% | 1 | not_enough_evidence | 1 accepted deviations, need 8 |

## Health

Injected layout change: **detected after 13 cases**.

![health](charts/health.png)

| Week | Auto-accept | Edit rate | Post-accept changes | Calibration gap (points) |
| --- | --- | --- | --- | --- |
| 1 | 0.0% | 14.3% | 0.0% | +2.2 |
| 2 | 17.2% | 17.2% | 0.0% | -1.0 |
| 3 | 3.2% | 19.7% | 0.0% | +5.7 |
| 4 | 27.5% | 22.8% | 0.0% | +0.0 |
| 5 | 40.7% | 8.7% | 0.0% | +0.4 |
| 6 | 74.5% | 8.7% | 0.0% | -0.8 |
| 7 | 53.7% | 18.4% | 0.0% | +0.5 |
| 8 | 63.2% | 15.2% | 0.0% | -0.1 |
| 9 | 71.4% | 32.1% | 0.0% | +3.3 |
| 10 | 71.3% | 24.4% | 0.0% | +1.2 |

| Week | Rule | Supplier | Alert | Cases |
| --- | --- | --- | --- | --- |
| 3 | calibration_gap | all | Predicted confidence is 5.7 points above observed accuracy (limit 5.0) | 110_s03 |
| 7 | layout_drift | S03 | 2 documents in a row match none of the 7 baseline layouts (best similarity 0.682, 0.682, in stream order; limit 0.7) | 236_s03, 249_s03 |

## Limits

- The data is synthetic. The generator and the golden cases were written by one person, so the evaluation tests the failures that person thought of. Results do not transfer to real suppliers without a new evaluation on real documents.
- Minutes saved per document is an estimate from assumed minutes per action in `config.yaml`. It is not a measurement.
- The baseline extractor (`rule-baseline`) is a set of regular expressions that parse only the formats our own generator writes. Its numbers describe the pipeline around it (matching, rules, confidence, routing), not the reading skill of a language model, and not real documents.
- The operator in the learning replay is a simulator driven by the truth file, with a configurable error rate. It models neither fatigue nor negotiation, and buyers in the simulation accept every price deviation they review.
- Value-weighted unsafe auto-accept counts money only (confirmed minus PO line value). A wrongly auto-accepted date shift carries no money in this measure, but it counts in the line counts.
- Extraction accuracy skips values that truth itself cannot name (an ambiguous date, a number without a clue, two disputed values); those lines are judged by their route only.
- There is one author and one rater: treat any human rating of drafts as indicative.
- On the dev split the learning gate replays the same documents the stream contains, so the gate is optimistic there. The honest gate run is the test replay, which uses golden and dev only.
