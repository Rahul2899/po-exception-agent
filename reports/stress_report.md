# Stress test: what each safeguard buys

Split dev, extractor `rule-baseline` with injected faults, 300 documents, seed 1. Every rate is `k/n (rate, 95% Wilson interval)`. Among automatically accepted items, an unsafe route is one that needed buyer review or supplier follow-up. A wrong value means the system misread at least one field used to make the decision.

## Reading

At fault rate 0% the configurations differ in automation: auto-accepted full system 817, no confidence gate 817, no evidence verification 817, single pass 815, naive 778 of 988 lines. Wrong or unsafe auto-accepts at rate 0: full system 2, no confidence gate 2, no evidence verification 2, single pass 2, naive 1 (extractor errors that exist without any injected fault).
At fault rate 10%, comparing each configuration with the full system:
- no confidence gate: 11 of 515 wrong or unsafe auto-accepts against 1 of 267; the full system is lower but the intervals overlap (not proven).
- no evidence verification: 1 of 267 wrong or unsafe auto-accepts against 1 of 267; no difference.
- single pass: 11 of 513 wrong or unsafe auto-accepts against 1 of 267; the full system is lower but the intervals overlap (not proven).
- naive: 0 of 523 wrong or unsafe auto-accepts against 1 of 267; the full system is higher, the intervals overlap (not proven).
- Unsafe route (a line that truly needed a human was auto-accepted): full system 0, no confidence gate 1, no evidence verification 0, single pass 1, naive 0.
The full system auto-accepted 2 corrupted at-risk lines; 0 of them carry a wrong value, and the two passes disagreed on 0 of those 0 (on 0 of all 2).
Corrupted at-risk lines caught by the full system, where not all: dropped 111 of 113.

## Fault rate 0%

988 lines scored. Faults injected (both passes): digit_misread 0, hallucinated 0, swapped 0, dropped 0. 0 lines corrupted in pass A, 0 of them at risk (the fault-free system auto-accepts them).

| configuration | auto-accept rate | unsafe route | wrong value | either | corrupted lines caught | corrupted and wrongly accepted | money wrongly accepted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| full system | 817/988 (82.7%, 80.2% to 84.9%) | 0/817 (0.0%, 0.0% to 0.5%) | 2/817 (0.2%, 0.1% to 0.9%) | 2/817 (0.2%, 0.1% to 0.9%) | 0/0 (no data) | 0/0 (no data) | 0.0000% |
| no confidence gate | 817/988 (82.7%, 80.2% to 84.9%) | 0/817 (0.0%, 0.0% to 0.5%) | 2/817 (0.2%, 0.1% to 0.9%) | 2/817 (0.2%, 0.1% to 0.9%) | 0/0 (no data) | 0/0 (no data) | 0.0000% |
| no evidence verification | 817/988 (82.7%, 80.2% to 84.9%) | 0/817 (0.0%, 0.0% to 0.5%) | 2/817 (0.2%, 0.1% to 0.9%) | 2/817 (0.2%, 0.1% to 0.9%) | 0/0 (no data) | 0/0 (no data) | 0.0000% |
| single pass | 815/988 (82.5%, 80.0% to 84.7%) | 0/815 (0.0%, 0.0% to 0.5%) | 2/815 (0.2%, 0.1% to 0.9%) | 2/815 (0.2%, 0.1% to 0.9%) | 0/0 (no data) | 0/0 (no data) | 0.0000% |
| naive | 778/988 (78.7%, 76.1% to 81.2%) | 0/778 (0.0%, 0.0% to 0.5%) | 1/778 (0.1%, 0.0% to 0.7%) | 1/778 (0.1%, 0.0% to 0.7%) | 0/0 (no data) | 0/0 (no data) | 0.0000% |

| lines at risk caught, by fault kind | digit_misread | hallucinated | swapped | dropped |
| --- | --- | --- | --- | --- |
| full system | 0/0 | 0/0 | 0/0 | 0/0 |
| no confidence gate | 0/0 | 0/0 | 0/0 | 0/0 |
| no evidence verification | 0/0 | 0/0 | 0/0 | 0/0 |
| single pass | 0/0 | 0/0 | 0/0 | 0/0 |
| naive | 0/0 | 0/0 | 0/0 | 0/0 |

Full system, at-risk lines, first safeguard that stopped each: {}.
Safeguards that fire on at-risk lines (overlapping): {}.
Auto-accepted despite a fault: {'lines': 0, 'value_wrong': 0, 'passes_disagreed': 0, 'value_wrong_and_passes_disagreed': 0}.
Re-deciding the full system differs from its real run in 0 cases (0 means the re-derivation is faithful).

Worst single miss per configuration:
- full system: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- no confidence gate: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- no evidence verification: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- single pass: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- naive: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted

## Fault rate 2%

988 lines scored. Faults injected (both passes): digit_misread 45, hallucinated 61, swapped 49, dropped 56. 104 lines corrupted in pass A, 85 of them at risk (the fault-free system auto-accepts them).

| configuration | auto-accept rate | unsafe route | wrong value | either | corrupted lines caught | corrupted and wrongly accepted | money wrongly accepted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| full system | 654/988 (66.2%, 63.2% to 69.1%) | 0/654 (0.0%, 0.0% to 0.6%) | 2/654 (0.3%, 0.1% to 1.1%) | 2/654 (0.3%, 0.1% to 1.1%) | 85/85 (100.0%, 95.7% to 100.0%) | 0/85 (0.0%, 0.0% to 4.3%) | 0.0000% |
| no confidence gate | 750/988 (75.9%, 73.1% to 78.5%) | 0/750 (0.0%, 0.0% to 0.5%) | 9/750 (1.2%, 0.6% to 2.3%) | 9/750 (1.2%, 0.6% to 2.3%) | 67/85 (78.8%, 69.0% to 86.2%) | 7/85 (8.2%, 4.0% to 16.0%) | 0.0000% |
| no evidence verification | 654/988 (66.2%, 63.2% to 69.1%) | 0/654 (0.0%, 0.0% to 0.6%) | 2/654 (0.3%, 0.1% to 1.1%) | 2/654 (0.3%, 0.1% to 1.1%) | 85/85 (100.0%, 95.7% to 100.0%) | 0/85 (0.0%, 0.0% to 4.3%) | 0.0000% |
| single pass | 748/988 (75.7%, 72.9% to 78.3%) | 0/748 (0.0%, 0.0% to 0.5%) | 9/748 (1.2%, 0.6% to 2.3%) | 9/748 (1.2%, 0.6% to 2.3%) | 67/85 (78.8%, 69.0% to 86.2%) | 7/85 (8.2%, 4.0% to 16.0%) | 0.0000% |
| naive | 717/988 (72.6%, 69.7% to 75.3%) | 0/717 (0.0%, 0.0% to 0.5%) | 1/717 (0.1%, 0.0% to 0.8%) | 1/717 (0.1%, 0.0% to 0.8%) | 64/85 (75.3%, 65.2% to 83.2%) | 0/85 (0.0%, 0.0% to 4.3%) | 0.0000% |

| lines at risk caught, by fault kind | digit_misread | hallucinated | swapped | dropped |
| --- | --- | --- | --- | --- |
| full system | 18/18 | 23/23 | 25/25 | 19/19 |
| no confidence gate | 18/18 | 23/23 | 18/25 | 8/19 |
| no evidence verification | 18/18 | 23/23 | 25/25 | 19/19 |
| single pass | 18/18 | 23/23 | 18/25 | 8/19 |
| naive | 15/18 | 16/23 | 25/25 | 8/19 |

Full system, at-risk lines, first safeguard that stopped each: {'rules': 54, 'disagreement': 18, 'verification': 13}.
Safeguards that fire on at-risk lines (overlapping): {'rules': 54, 'verification': 41, 'disagreement': 85}.
Auto-accepted despite a fault: {'lines': 0, 'value_wrong': 0, 'passes_disagreed': 0, 'value_wrong_and_passes_disagreed': 0}.
Re-deciding the full system differs from its real run in 0 cases (0 means the re-derivation is faithful).

Worst single miss per configuration:
- full system: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- no confidence gate: 009_s11 line 5: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults ['swapped'], 0.00 wrongly accepted
- no evidence verification: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- single pass: 009_s11 line 5: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults ['swapped'], 0.00 wrongly accepted
- naive: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted

## Fault rate 5%

988 lines scored. Faults injected (both passes): digit_misread 124, hallucinated 133, swapped 110, dropped 136. 233 lines corrupted in pass A, 186 of them at risk (the fault-free system auto-accepts them).

| configuration | auto-accept rate | unsafe route | wrong value | either | corrupted lines caught | corrupted and wrongly accepted | money wrongly accepted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| full system | 483/988 (48.9%, 45.8% to 52.0%) | 0/483 (0.0%, 0.0% to 0.8%) | 2/483 (0.4%, 0.1% to 1.5%) | 2/483 (0.4%, 0.1% to 1.5%) | 185/186 (99.5%, 97.0% to 99.9%) | 0/186 (0.0%, 0.0% to 2.0%) | 0.0000% |
| no confidence gate | 661/988 (66.9%, 63.9% to 69.8%) | 0/661 (0.0%, 0.0% to 0.6%) | 10/661 (1.5%, 0.8% to 2.8%) | 10/661 (1.5%, 0.8% to 2.8%) | 154/186 (82.8%, 76.7% to 87.5%) | 8/186 (4.3%, 2.2% to 8.3%) | 0.0000% |
| no evidence verification | 483/988 (48.9%, 45.8% to 52.0%) | 0/483 (0.0%, 0.0% to 0.8%) | 2/483 (0.4%, 0.1% to 1.5%) | 2/483 (0.4%, 0.1% to 1.5%) | 185/186 (99.5%, 97.0% to 99.9%) | 0/186 (0.0%, 0.0% to 2.0%) | 0.0000% |
| single pass | 659/988 (66.7%, 63.7% to 69.6%) | 0/659 (0.0%, 0.0% to 0.6%) | 10/659 (1.5%, 0.8% to 2.8%) | 10/659 (1.5%, 0.8% to 2.8%) | 154/186 (82.8%, 76.7% to 87.5%) | 8/186 (4.3%, 2.2% to 8.3%) | 0.0000% |
| naive | 639/988 (64.7%, 61.6% to 67.6%) | 0/639 (0.0%, 0.0% to 0.6%) | 1/639 (0.2%, 0.0% to 0.9%) | 1/639 (0.2%, 0.0% to 0.9%) | 144/186 (77.4%, 70.9% to 82.8%) | 0/186 (0.0%, 0.0% to 2.0%) | 0.0000% |

| lines at risk caught, by fault kind | digit_misread | hallucinated | swapped | dropped |
| --- | --- | --- | --- | --- |
| full system | 45/45 | 53/53 | 46/46 | 53/54 |
| no confidence gate | 45/45 | 53/53 | 38/46 | 30/54 |
| no evidence verification | 45/45 | 53/53 | 46/46 | 53/54 |
| single pass | 45/45 | 53/53 | 38/46 | 30/54 |
| naive | 37/45 | 42/53 | 46/46 | 30/54 |

Full system, at-risk lines, first safeguard that stopped each: {'verification': 26, 'rules': 128, 'disagreement': 31, 'not caught: value still right': 1}.
Safeguards that fire on at-risk lines (overlapping): {'verification': 96, 'disagreement': 184, 'rules': 128}.
Auto-accepted despite a fault: {'lines': 1, 'value_wrong': 0, 'passes_disagreed': 0, 'value_wrong_and_passes_disagreed': 0}.
Re-deciding the full system differs from its real run in 0 cases (0 means the re-derivation is faithful).

Worst single miss per configuration:
- full system: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- no confidence gate: 009_s11 line 5: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults ['swapped'], 0.00 wrongly accepted
- no evidence verification: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- single pass: 009_s11 line 5: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults ['swapped'], 0.00 wrongly accepted
- naive: 065_s02 line 1: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted

## Fault rate 10%

988 lines scored. Faults injected (both passes): digit_misread 239, hallucinated 322, swapped 198, dropped 278. 420 lines corrupted in pass A, 350 of them at risk (the fault-free system auto-accepts them).

| configuration | auto-accept rate | unsafe route | wrong value | either | corrupted lines caught | corrupted and wrongly accepted | money wrongly accepted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| full system | 267/988 (27.0%, 24.3% to 29.9%) | 0/267 (0.0%, 0.0% to 1.4%) | 1/267 (0.4%, 0.1% to 2.1%) | 1/267 (0.4%, 0.1% to 2.1%) | 348/350 (99.4%, 97.9% to 99.8%) | 0/350 (0.0%, 0.0% to 1.1%) | 0.0000% |
| no confidence gate | 515/988 (52.1%, 49.0% to 55.2%) | 1/515 (0.2%, 0.0% to 1.1%) | 11/515 (2.1%, 1.2% to 3.8%) | 11/515 (2.1%, 1.2% to 3.8%) | 301/350 (86.0%, 82.0% to 89.2%) | 9/350 (2.6%, 1.4% to 4.8%) | 0.0000% |
| no evidence verification | 267/988 (27.0%, 24.3% to 29.9%) | 0/267 (0.0%, 0.0% to 1.4%) | 1/267 (0.4%, 0.1% to 2.1%) | 1/267 (0.4%, 0.1% to 2.1%) | 348/350 (99.4%, 97.9% to 99.8%) | 0/350 (0.0%, 0.0% to 1.1%) | 0.0000% |
| single pass | 513/988 (51.9%, 48.8% to 55.0%) | 1/513 (0.2%, 0.0% to 1.1%) | 11/513 (2.1%, 1.2% to 3.8%) | 11/513 (2.1%, 1.2% to 3.8%) | 301/350 (86.0%, 82.0% to 89.2%) | 9/350 (2.6%, 1.4% to 4.8%) | 0.0000% |
| naive | 523/988 (52.9%, 49.8% to 56.0%) | 0/523 (0.0%, 0.0% to 0.7%) | 0/523 (0.0%, 0.0% to 0.7%) | 0/523 (0.0%, 0.0% to 0.7%) | 269/350 (76.9%, 72.2% to 81.0%) | 0/350 (0.0%, 0.0% to 1.1%) | 0.0000% |

| lines at risk caught, by fault kind | digit_misread | hallucinated | swapped | dropped |
| --- | --- | --- | --- | --- |
| full system | 90/90 | 122/122 | 75/75 | 111/113 |
| no confidence gate | 90/90 | 122/122 | 66/75 | 73/113 |
| no evidence verification | 90/90 | 122/122 | 75/75 | 111/113 |
| single pass | 90/90 | 122/122 | 66/75 | 73/113 |
| naive | 73/90 | 98/122 | 75/75 | 71/113 |

Full system, at-risk lines, first safeguard that stopped each: {'verification': 53, 'disagreement': 47, 'rules': 248, 'not caught: value still right': 2}.
Safeguards that fire on at-risk lines (overlapping): {'verification': 202, 'disagreement': 344, 'rules': 248}.
Auto-accepted despite a fault: {'lines': 2, 'value_wrong': 0, 'passes_disagreed': 0, 'value_wrong_and_passes_disagreed': 0}.
Re-deciding the full system differs from its real run in 0 cases (0 means the re-derivation is faithful).

Worst single miss per configuration:
- full system: 078_s02 line 6: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- no confidence gate: 009_s11 line 5: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults ['swapped'], 0.00 wrongly accepted
- no evidence verification: 078_s02 line 6: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults none, 0.00 wrongly accepted
- single pass: 009_s11 line 5: auto-accepted, true route auto_accept, wrong fields ['delivery_date'], faults ['swapped'], 0.00 wrongly accepted

## Limits

- This runs on dev, the split the confidence threshold and the calibration were fitted on, so it is optimistic; it is a check of the mechanism, not a held-out result.
- Here the confidence gate catches faults mostly because the two passes disagree, and the faults hit each pass independently. On real model replies for dev (reports/model/compare_dev.json) the two passes agreed on every line both read, so that disagreement never fired on real data.
- The faults are simulated: five fields are damaged by four fixed recipes, independently and at random. Real model errors are correlated, depend on the layout and are not uniform over fields, so the absolute numbers here do not predict real error rates.
- Both passes damage the same fault-free reading of one extractor. Two real models would also share some mistakes (a misread scan), which this test cannot show.
- The extractor is the offline rule extractor on synthetic documents. 'Caught' means sent to a human; it includes harmless faults (a dropped unit or item code that the system could do without), so look at 'wrong value auto-accepted' for harm.
- Lines are lined up with truth on the fault-free extract (a fault must not change which truth line a line is). 'At risk' means the fault-free system auto-accepts that line.
- The configurations are re-decided from one run per rate: extraction, matching and normalisation are shared, and the earlier-confirmation history comes from the full system.
- A hallucinated quote is the real quote with the value replaced; it is not checked against the document text, so in rare cases it could coincide with real text.
- Dev only: the calibration table was fitted on dev, so these numbers are in-sample for it.
