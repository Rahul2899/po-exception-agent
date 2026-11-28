# Evaluation log

Every change to prompts, evaluation code or reported numbers gets an entry: what changed, why, and the numbers before and after. Newest first.

## 2026-11-28: scoring fixes after an end-to-end review

**Scope.** This entry covers scoring code, one confidence rule and the report text. Prompts, tolerances, thresholds, the calibration table and truth labels are unchanged. Code state: `d743384` plus uncommitted changes (logged as `d743384-dirty`).

**Changes**

1. **Per-document unsafe rate** (`metrics.unsafe_documents`, new target "unsafe auto-accept rate per document"). The lines of one document share a supplier, layout and email, so they are not independent trials. The per-line Wilson interval was too narrow.
2. **The harness respects `truth.supplier_mode`** (`run.evaluate`). The static evaluation forced every supplier into mode `auto`. Golden case `g17` (a new supplier) assumes mode `review`, so 2 correct routes were scored as unsafe. Cases in review mode are now re-decided in that mode by `decide.py` through `rederive_run`.
3. **Calendar-week dates must match the exact day** (`metrics._same_when`). Before, any day of the right ISO week counted as correct. But the system books one specific day, so a wrong weekday was hidden from both field accuracy and the wrong-value rate.
4. **Invented lines are no longer counted in exception recall** (`metrics.exception_recall`). They had been given the true route `buyer_review` and padded the denominator.
5. **Unpriced risk is visible.** `describe_miss` says when money does not measure the risk, and the report lists unsafe lines by true exception type (`metrics.unsafe_by_exception`).
6. **Confidence caps apply after calibration** (`confidence.line_confidence`). The fitted table mapped raw scores in (0.6, 0.72] to 0.972, so the cap of 0.6 on unverified lines and disagreeing passes held only because 0.6 exactly matched a table bound. Routes on dev and golden did not change.
7. **The test-run log marks uncommitted code** (`run._git_commit` appends `-dirty`). The earlier test runs all logged `c89c736`, a commit from before the pipeline existed.
8. **Stress report limits** now say the test runs on the tuning split, and that the two real models agreed on every dev line, so the pass-disagreement signal never fired on real data.

**Numbers before and after** (rule reader. The pipeline is unchanged apart from item 6, which changed no route.)

| Split | Measure | Before | After |
| --- | --- | --- | --- |
| dev | unsafe, per line | 0 of 815 | 0 of 815 |
| dev | unsafe, per document | not measured | 0 of 261 (upper 1.45%, not proven) |
| dev | wrong-value auto-accept | 0 of 815 | 2 of 815 (upper 0.89%) |
| dev | delivery-date accuracy | 949 of 971 | 926 of 971 |
| golden | unsafe, per line | 2 of 29 | 0 of 27 |
| golden | route accuracy | 42 of 44 | 44 of 44 |
| test | unsafe, per line | 1 of 1,139 (met) | 1 of 1,139 (met) |
| test | unsafe, per document | not measured | 1 of 363 (upper 1.54%, not proven) |
| test | wrong-value auto-accept | 0 of 1,139 (met) | 5 of 1,139 (upper 1.02%, not proven) |
| test | delivery-date accuracy | 1,326 of 1,366 (met) | 1,290 of 1,366 (missed) |
| test | exception recall (baselines) | 164 of 165 | 155 of 156 |
| stress dev, 10% faults | full / no gate / naive | 0/267, 10/515, 0/523 | 1/267, 11/515, 0/523 |

**Test split.** This is the fifth evaluation session on the test split (two log lines each, `--final`). The decision was made with the owner on 2026-11-28. No threshold, prompt or calibration was changed using test results.

**Not re-run.** These need recorded model replies or an API key, and `data/recorded/` is not in the repository:
- the unseen LLM evaluation (`reports/unseen_llm_*`)
- the model evaluations under `reports/model/`

Their golden numbers (2 of 26 unsafe) still include the `g17` harness bug.
