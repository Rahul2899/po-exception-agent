# Implementation decisions

These are the decisions that explain the reference build. The numbered files in the [ADR index](README.md) record earlier architecture choices and their alternatives. The [current architecture](../architecture.md) describes the code that runs today.

| Decision | Why and what it costs |
| --- | --- |
| 1. Let the model extract values and draft replies, and let Python decide | Purchasing rules can be reproduced and tested independently of model output. The extraction still needs validation. |
| 2. Keep a rule-based reader for the generated formats | Local runs work without a model key and give an offline reference. Its performance on generated documents has limited relevance to real supplier layouts. |
| 3. Compare two extraction passes when available | Disagreement is a reason to slow down. Two calls add cost and latency and can share the same mistake. The saved model comparison did not establish that a second pass improved performance. |
| 4. Verify evidence at token boundaries | A short value must not verify merely because it is contained inside a longer number. OCR and ambiguous input still require conservative handling. |
| 5. Use decimal arithmetic for money and quantities | Exact amounts and unit conversions make tolerance boundaries reproducible. Prices remain decimals through the decision code. |
| 6. Separate interpretation problems from business deviations | Check whether a value is reliable before applying rules for a price, quantity, or date difference. Ambiguity can send a case to a buyer even if the candidate value looks acceptable. |
| 7. Fit confidence calibration on development data | Observed correctness can calibrate extracted signals. Calibration reflects only the cases it saw. |
| 8. Cap confidence when extraction passes disagree | Agreement in clean development data did not teach the calibration table what a disagreement means. A fixed cap keeps these cases out of automatic booking. |
| 9. Report counts and Wilson intervals | Small samples and zero observed errors still carry uncertainty. Targets are judged using the relevant confidence bound. |
| 10. Build separate generated development and test streams | More cases narrow uncertainty for common events. Rare exceptions still have small denominators, and all cases are synthetic. |
| 11. Guard access to held-out evaluation | Test labels and outcomes are for measurement. Exceptional runs leave a ledger entry. The frozen report and its JSON contain the results shipped with this build. |
| 12. Give the streams their own orders | Distinct orders prevent unrelated cases from appearing to contradict each other. Genuine follow-ups can deliberately reuse an order. |
| 13. Use clean/scan pairs and OCR | Paired cases show where image extraction loses reliability. A scan can cost automation when the values become uncertain. |
| 14. Keep previous confirmations separate from ordered values | History helps detect contradictions. A repeat of a price increase can still be an increase against the original order. |
| 15. Gate learned changes | Replay limits automatic changes to eligible supplier profiles, modes, and calibration. The replay is a separate evaluation from live buyer actions. |
| 16. Require approval for tolerance changes | Looser tolerances can silently allow larger deviations. The tooling reports the evidence for a proposal and requires an explicit approval step. |
| 17. Monitor changes in supplier document layouts | Accuracy alone may not expose a change in the layout of incoming documents. The replay monitors layout similarity and can demote a supplier to review. |
| 18. Use React and FastAPI for the workbench | The earliest demo plan used static exports. The current buyer workflow uses API responses and an event stream for actual state changes. Static export tooling remains available for evaluation artifacts. |
| 19. Use synthetic cases and fixtures | The project can ship reproducible orders, emails, PDFs, scans and labels without supplier data. Results establish behavior on that dataset. |
| 20. Measure model experiments from recorded replies | Recorded replies make a subset of the experiments repeatable and preserve their original scope. Missing replies and small samples limit the comparison. |
| 21. Separate the pipeline route from the action that follows | Booking needs a known order and sufficient confidence. Sending a demo inquiry needs a checked draft and recipient. The action layer can fall back to a buyer and record why. |
| 22. Keep n8n at the integration boundary | External intake and buyer notifications can be configured independently while the same Python pipeline makes every purchasing decision. |

[Current sources](../../src/poagent/) · [Evaluation report](../../reports/eval_report.md) · [Stress report](../../reports/stress_report.md) · [Recorded model comparison](../../reports/model/)
