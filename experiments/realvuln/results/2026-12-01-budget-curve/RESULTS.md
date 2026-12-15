# Budget curve against mini-swe-agent, with pooled false positives

Date: 2026-12-01. Offline, no spend. Development set only: nothing here is a test result.

Question: at equal spend, does MapReduce beat pooled mini-swe-agent runs once failed plans are left out and a pooled report's false positives are counted?

## Method

[`budget_curve.py`](../../../ledger/budget_curve.py), from the [frozen baseline](../2026-11-23-frozen-baseline/RESULTS.md) records and the RealVuln checkout.

- **Budgets.** For k = 1, 2, 3, every set of k planned MapReduce replicates of a repository; the budget is their summed cost. The 2 replicates without a plan are left out, so fineract and juice-shop have no 3× cell.
- **mini-swe-agent.** As many runs, in repetition order, as fit in the budget.
- **Scoring.** Each side's findings are combined into one report and scored with RealVuln's parser and matcher. F3 is RealVuln's recall-weighted score.
- **Means.** Over cells for each repository, then over repositories.

RealVuln matches one finding to one label. A second finding on a matched label is charged as a false positive, and pooled runs repeat findings: 21 repeat hits per pooled mini-swe-agent report at 1×, against 1.4 for one MapReduce report. So the false-positive count depends on how a combined report is merged. Six rules, each applied to both arms:

| Rule | What it does |
| --- | --- |
| `scorer` | RealVuln as is, on findings deduplicated by file, start line and CWE |
| `chained` | Label-blind: same file and CWE, each start within 10 lines of the one before |
| `anchored` | Label-blind: same file and related CWE, start within 10 lines of the cluster's first finding |
| `repeats` | Recall from the unmerged findings; a repeat hit on a matched label is not a false positive |
| `repeats_family` | As `repeats`, with the remaining false positives clustered as in `anchored` |
| `repeats_location` | As `repeats_family`, clustering on file and lines only |

Two CWEs are related if they are equal or share a family in RealVuln's `config/cwe-families.json`.

## Results

Rule `repeats_family`, MapReduce / mini-swe-agent:

| Budget | Repositories | Recall | Precision | F3 | False positives per report |
| --- | ---: | --- | --- | --- | --- |
| 1× | 8 | 0.400 / 0.377 | 0.307 / 0.359 | 0.380 / 0.372 | 83 / 45 |
| 2× | 8 | 0.487 / 0.396 | 0.270 / 0.345 | 0.438 / 0.388 | 132 / 52 |
| 3× | 6 | 0.571 / 0.458 | 0.274 / 0.397 | 0.494 / 0.448 | 147 / 40 |

Repositories where MapReduce leads under that rule: on F3, 5 of 8, 7 of 8 and 6 of 6; on precision, 3 of 8, 2 of 8 and 1 of 6.

Every rule at 2×, MapReduce / mini-swe-agent:

| Rule | Recall | Precision | F3 |
| --- | --- | --- | --- |
| `scorer` | 0.487 / 0.396 | 0.220 / 0.182 | 0.423 / 0.351 |
| `chained` | 0.470 / 0.374 | 0.251 / 0.301 | 0.420 / 0.363 |
| `anchored` | 0.474 / 0.372 | 0.255 / 0.316 | 0.425 / 0.363 |
| `repeats` | 0.487 / 0.396 | 0.251 / 0.271 | 0.431 / 0.376 |
| `repeats_family` | 0.487 / 0.396 | 0.270 / 0.345 | 0.438 / 0.388 |
| `repeats_location` | 0.487 / 0.396 | 0.299 / 0.388 | 0.445 / 0.393 |

Every rule at every budget, and each repository under `repeats_family`, is in [`table.txt`](table.txt).

## Findings

- **MapReduce leads on recall and F3 at every budget, and the lead grows.** Recall is +2.3 points at 1×, +9.1 at 2× and +11.3 at 3×. At 2× the F3 lead is 4.9 to 7.2 points under every rule.
- **At 1× it is close to a tie.** F3 is 0.380 against 0.372, and MapReduce leads on 5 of 8 repositories.
- **mini-swe-agent plateaus.** Doubling its budget moves recall from 0.377 to 0.396; MapReduce goes from 0.400 to 0.487.
- **MapReduce is behind on precision under every rule but `scorer`.** `scorer` charges repeat hits as false positives, which mostly penalises the pooled runs.
- **MapReduce's false positives grow with budget; mini-swe-agent's do not.** 83 to 132 per report from 1× to 2×, against 45 to 52. fineract, openmrs-core and shopizer account for most: 108 to 181 per MapReduce replicate there.

## Limits

- **mini-swe-agent runs out of runs.** Its run counts were sized to one MapReduce replicate's mean cost. It spends under 90% of the budget in 6 of 22 cells at 1×, 14 of 20 at 2× and 6 of 6 at 3×. Only dvws-node and openmrs-core are matched at 2×; MapReduce leads there on recall, 0.550 against 0.433 and 0.200 against 0.140.
- **The 3× row covers 6 repositories,** without fineract and juice-shop. Do not compare it with the rows above.
- **2 or 3 MapReduce replicates per repository.** Gaps of a few points are inside the replicate spread.
- **The `repeats` rules use the labels** to tell a repeat from a false positive, so they bound what a merge step could reach. `anchored` is the label-blind version.
- **A MapReduce replicate's report went through Reduce, whose cost is in the budget.** The pooled mini-swe-agent report, and MapReduce's at 2× and 3×, are merged here at no cost.
- **A false positive is a finding that matches no label.** Some may be real vulnerabilities the benchmark does not label.

## Files

- `budget_curve.json`: every cell under every rule
- `table.txt`: the script's output

```sh
python3 evals/ledger/budget_curve.py --realvuln "$DEPS/realvuln" --out evals/realvuln/results/2026-12-01-budget-curve
```
