# Ablations of the feedback round

Two questions on the 16 held-out RealVuln repositories: does the gain of the feedback round survive repeated runs of Reduce, and does the ledger contribute to it?
The runs were made from 2026-12-13 to 2026-12-15 with the earlier build of this project, on DeepSeek V4.1 Flash.

[`table.md`](table.md) has the numbers.
Recall is mean strict recall in percent under the common merge, and an interval is a 95% paired bootstrap over repositories.
Repeated runs are averaged in each repository first.

- **Follow-up candidates.** Reduce calls a model, so it can keep other findings when it runs again.
  Each condition holds its candidates fixed (the first pass, or the first pass with the follow-up findings) and runs only Reduce.
  The repeats were made in two batches of 5, and the pooled row was chosen after both were known.
  The merge without a model (`--reduce-deterministic`) has no variation between runs.
- **Ledger.** The complete round ran 5 times with the ledger and 5 times without it, from the same first passes and at the same spending target.
  With 16 repositories and 5 runs for each arm, the design detects a difference of 1.14 points at 80% power, which is more than the observed difference.

| File | Contents |
| --- | --- |
| `reduce_runs.jsonl` | One row for each of the 480 Reduce repeats: arm `C` is the standard prompt, arm `P` is a prompt that only merges duplicates |
| `merge_without_model.json` | Recall of each repository with the merge without a model |
| `ledger_runs.jsonl` | One row for each of the 160 complete rounds |

```bash
python3 evals/realvuln/analysis/feedback_ablations.py --rows results/feedback-ablations --out results/feedback-ablations
```
