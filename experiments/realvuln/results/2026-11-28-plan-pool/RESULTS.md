# Did the planner wrap-up change the pool?

Date: 2026-11-28. Step 1a of [`PLAN.md`](../../../ledger/PLAN.md). Development set only: nothing here is a test result.

Question: do plans from the binary with the no-tools wrap-up (PR #21) leave a different second-pass pool than the [frozen-baseline](../2026-11-23-frozen-baseline/RESULTS.md) plans on the large repositories?

## Method

- **New plans:** `--plan-only` at the frozen settings, 2 runs each on fineract and juice-shop. Both repositories had baseline planner failures.
  - Binary: release build of commit `53c4ed7`, SHA-256 `aee29b8f3ec1…`.
  - Snapshots are exported at the RealVuln manifest's pinned commits, the same as the baseline.
  - Model, endpoint and MapReduce settings are as in the baseline.
- **Baseline plans:** the planned frozen-baseline replicates (fineract 1–2, juice-shop 1–2), from the committed ledgers.
- **Measures:** [`plan_pool.py`](../../../ledger/plan_pool.py) counts, per plan, before any dispatch:
  - files selected
  - files in queued shards
  - scoring labels whose file is assigned
  - in-scope lines left unassigned (the second pass's pool)
- **Cost:** $0.078 for the 4 plans.

## Planner runs

| Run | Attempts | Turns | Wrap-up | Cost |
| --- | --- | ---: | --- | ---: |
| fineract-1 | 1, valid | 37 | yes | $0.021 |
| fineract-2 | 1, valid | 37 | yes | $0.019 |
| juice-shop-1 | 1, valid | 25 | no | $0.011 |
| juice-shop-2 | invalid plan, then valid on retry | 37, then 25 | yes, then no | $0.027 |

In the baseline, fineract-3 failed all 3 attempts and juice-shop-1's first attempt had no plan.

## Results

| Repository | Plan | Files assigned | Label files assigned | Unassigned non-test lines |
| --- | --- | ---: | ---: | ---: |
| fineract | baseline 1 | 641 | 80 / 124 | 700,235 |
| fineract | baseline 2 | 1,217 | 87 / 124 | 606,452 |
| fineract | new 1 | 1,726 | 106 / 124 | 493,962 |
| fineract | new 2 | 620 | 67 / 124 | 697,767 |
| juice-shop | baseline 1 | 252 | 69 / 81 | 130,942 |
| juice-shop | baseline 2 | 173 | 67 / 81 | 134,680 |
| juice-shop | new 1 | 270 | 65 / 81 | 131,424 |
| juice-shop | new 2 | 159 | 73 / 81 | 171,556 |

Means of label files assigned, baseline against new: fineract 67% against 70%, juice-shop 84% against 85%.

## Findings

- **No shift in the mean on these two repositories.** The share of label files assigned moves by 1–3 points. The new plans' range is 54–85% of label files on fineract and 80–90% on juice-shop. Plan-to-plan variation is larger than any wrap-up effect.
- **The wrap-up removes the planner failures; it does not shrink the pool.** Every new run got a plan. The development pool figures still hold for plans that exist. Their share of misses changes only because "no plan" goes to near zero (PLAN.md, "the miss shares move by arithmetic").
- **The pool varies a lot from plan to plan.** On fineract, one new plan assigns 2.8× the files of the other. The second pass's headroom depends on the plan it follows, so the held-out test needs several first-pass replicates per repository.
- **Invalid plans remain.** juice-shop-2's first attempt wrote an invalid plan, as in all 4 PR #21 checks on juice-shop and calico.

## Limits

- 2 new plans per repository, 2 repositories. This rules out a large shift only.
- openmrs-core and shopizer were not re-planned. Their baseline plans did not fail, but they may also reach the wrap-up.

## Files

- `plans.json.gz`: each new plan's in-scope files with line counts, and its selected and assigned files
- `rows.json`, `table.txt`: the script's output, including all-line counts

```sh
python3 evals/ledger/plan_pool.py --realvuln "$DEPS/realvuln" --from evals/realvuln/results/2026-11-28-plan-pool/plans.json.gz
```
