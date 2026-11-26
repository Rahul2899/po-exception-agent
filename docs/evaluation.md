# Learn the Golden dataset

The Golden dataset is the set of 20 hand-written regression cases in [data/cases/golden](../data/cases/golden/). Each case isolates behavior that should survive changes to extraction or purchasing rules, such as a contradictory date, a missing field, a substituted product, or a new supplier. The generated development set is where you experiment. The held-out set measures the published result. The Golden set also participates in the replay gate for proposed supplier changes.

| Set | What it tells you | How to use it |
| --- | --- | --- |
| Golden | Did a specific behavior change? | Read the source and expected answer, then run the fixed regression. Use a copy to explore variants. |
| Development | Can a change handle new examples while preserving ordinary cases? | Write new synthetic fixtures and use this set to tune and compare. Keep experiments in a scratch workspace if you want to preserve the reference reports. |
| Held-out test | How did the frozen system perform on cases excluded from tuning? | Inspect the saved report, including its failure and uncertainty. Keep labels and numbers fixed while experimenting. |

## Step 1. Read a case in the same order as a buyer

Start with [g19_date_conflict](../data/cases/golden/g19_date_conflict/). Read the [email](../data/cases/golden/g19_date_conflict/email.txt), [attachment](../data/cases/golden/g19_date_conflict/attachment.txt) and [purchase order](../data/pos/4500000013.json). Write one sentence about which dates disagree and who can resolve that disagreement. Then open [truth.json](../data/cases/golden/g19_date_conflict/truth.json) and compare your answer.

- **`raw`** contains the source strings exactly as written.
- **Normalized values** are the quantity, price per canonical unit, and delivery date in a comparable form. Here the date is `null` because the document supplies conflicting dates.
- **`po_line_no`** identifies the item on the original purchase order. The code calls a purchase-order item a line.
- **`exceptions` and `route`** explain the expected problem and outcome. There is an expected route for each item and a route for the whole document.
- **`supplier_mode`** captures a business assumption for the case. A new supplier can legitimately go to review even when its values match.

```sh
uv run poagent run-case data/cases/golden/g19_date_conflict --supplier-mode auto
uv run pytest tests/unit/test_golden.py tests/unit/test_golden_decide.py -k g19
```

The CLI runs the pipeline with the documents and the order. The Golden tests use the answer key to check the fixture and rule behavior. The expected route is `ask_supplier` because both dates can be read and the supplier has to say which one applies.

**Check yourself:** Which date came from each source? Can the verified reading and the business decision both be right when the date remains unresolved?

## Step 2. Make a pair that differs by one input

Use a scratch copy of [g14_price_5pct_above](../data/cases/golden/g14_price_5pct_above/). The order is for 25 tonnes at €819.00 per tonne. The reference configuration requires the percentage change to be at most 2% and the total impact on that item to be at most €50. Predict what happens at €821.00 and €821.01 per tonne. Compare the absolute amounts as well as the percentages.

```sh
practice=$(mktemp -d)
fixture=data/cases/golden/g14_price_5pct_above
for case in case-a case-b; do
  mkdir "$practice/$case"
  cp data/pos/4500000063.json "$practice/$case/po.json"
done
sed 's/859\.95/821.00/' "$fixture/email.txt" > "$practice/case-a/email.txt"
sed 's/859\.95/821.01/' "$fixture/email.txt" > "$practice/case-b/email.txt"
uv run poagent run-case "$practice/case-a" --supplier-mode auto
uv run poagent run-case "$practice/case-b" --supplier-mode auto
```

<details>
<summary>Reveal the checked result after making your prediction</summary>

At €821.00 the difference is €2 × 25 = €50.00, so the case returns `auto_accept`. At €821.01 it is €2.01 × 25 = €50.25, so the case returns `buyer_review` even though the percentage is under 2% in both cases. Find the comparison in [decide.py](../src/poagent/decide.py) and the two limits in [config.yaml](../config.yaml).

</details>

**Bug hunt:** If a developer used a strict less-than sign for both limits, which expected route in this pair would change?

## Step 3. Pick the next change yourself

| Try changing this in a scratch fixture | Predict and explain |
| --- | --- |
| Change one attachment date in a copy of g19 so it agrees with the email | Which contradiction disappears? Does that alone guarantee automatic acceptance? |
| Present the same quantity or price in a different locale | Which punctuation changes the meaning, and what evidence makes the value unambiguous? |
| Reorder confirmed items while preserving supplier codes and quantities | Which identifier should keep each item matched to the right purchase-order item? |
| Run g17 with `--supplier-mode auto` and `--supplier-mode review` | What changed in the business policy while the source document and extracted values stayed the same? |
| Design an attachment that genuinely changes the delivery date and a companion attachment that only quotes an older date | Which one should affect the current confirmation, and what evidence lets you distinguish them? |

For a new development fixture, write your expected order match, normalized fields, route, and one business reason **before** running it. Include a companion case that should still pass. Then compare the first stage that diverges from your expectation. Change your own scratch label only when the source evidence or agreed policy justifies it. If you find an error in a frozen label, record the discrepancy and design a fresh regression case with the corrected expectation. Keep the published fixture and reports available for comparison.

[Truth schema](../src/poagent/eval/truth.py) · [Golden rules tests](../tests/unit/test_golden_decide.py) · [Held-out report](../reports/eval_report.md)
