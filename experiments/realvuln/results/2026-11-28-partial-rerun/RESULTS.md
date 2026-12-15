# Matched-budget re-run, simulated

Date: 2026-11-28. Step 1b of [`PLAN.md`](../../../ledger/PLAN.md). Offline, no spend. Development set only: nothing here is a test result.

Question: at the spend of the ledger pass in [pilot 1](../2026-11-26-ledger-pilot/RESULTS.md), does a partial re-run of MapReduce add as much recall?

## Method

[`partial_rerun.py`](../../../ledger/partial_rerun.py), from committed results and the RealVuln checkout.

- **Pairs.** Every ordered pair (A, B) of planned [frozen-baseline](../2026-11-23-frozen-baseline/RESULTS.md) replicates of one repository. B stands in for a second run of A.
- **Partial re-run.** Take files B's Map workers were assigned, in an arm's order, while their cost fits the budget. Add B's final findings in those files to A's report and score with RealVuln's matcher.
- **Cost.** Each B shard's Map cost, split over its files by line count. Budgets are multiples of A's run cost: 0.25×, and each pilot cell's measured ratio (0.21–0.57×).
- **Arms.**
  - `random`: all files B assigned, random order (200 shuffles)
  - `remap_assigned`: only files A also assigned, random order. The offline analogue of re-Mapping A's shards.
  - `keywords`: pilot 1's rule over B's files
  - `unassigned_first`: files A left unassigned first, then `keywords`
- **Check.** Scoring the committed findings this way reproduces all 46 recorded scores. A full second run adds +7.8 points on the large repositories, against +7.9 in pilot 1.

## Results

Recall points over A on the 10 pilot replicates (16 pairs). Mean over B, then replicates, then repositories.

| Arm | At pilot `keywords` spend (0.32×) | At pilot `smallest_first` spend (0.33×) |
| --- | ---: | ---: |
| **Pilot 1 (ledger pass)** | **+2.8** | **+3.3** |
| `random` partial re-run | +2.4 | +2.8 |
| `remap_assigned` | +2.0 | +2.1 |
| `keywords` partial re-run | +3.0 | +3.9 |
| `unassigned_first` | +3.2 | +3.1 |

Pilot minus `random`, per repository (fineract, juice-shop, openmrs-core, shopizer): +1.8, −0.2, −0.9, +0.8 for `keywords`; −0.3, −0.4, +1.4, +1.3 for `smallest_first`.

At 0.25× on every planned replicate, `random` adds +2.2 on the large repositories and +3.3 on the small ones; `unassigned_first` adds +2.8 and +5.2. Per-repository rows are in [`table.txt`](table.txt).

## Findings

- **A partial re-run nearly matches the pass at equal spend.** Random order is 0.4–0.5 points behind, and the per-repository differences change sign. Ranked partial re-runs match or beat the pilot.
- **Re-reading A's own coverage is the weakest arm**, about 1 point behind the pilot. This fits PLAN.md problem 7: misses in assigned files mostly persist.
- **The comparison favours the re-run.** Its cost is Map only, with no planner or Reduce. The pilot's measured cost includes its Reduce.
- **Under PLAN.md's stop rule, drop "more recall per dollar than running again".** Keep the additivity claim, and test re-Map at equal spend (step 2, arm 3) on held-out data.

## Limits

- 10 replicates on 4 repositories. Differences under 1 point are inside the pilot's one-label Reduce noise.
- B's findings come after B's own Reduce over its full set. The union is scored without a joint Reduce.
- `random`, `keywords` and `unassigned_first` use B's plan, so they include B's coverage of files A never assigned. Only `remap_assigned` isolates re-reading.

## Pair counts (PLAN.md problems 1 and 7)

| Set | Pairs | First missed, second found | In files the first assigned | Read-and-unflagged in assigned files | Found by the other |
| --- | ---: | ---: | ---: | ---: | ---: |
| Large (4 repositories) | 16 | 78 | 56 (72%) | 395 | 41 (10.4%) |
| All 8 | 40 | 196 | 154 (79%) | 585 | 77 (13.2%) |

## Files

- `partial-rerun.json`: per-pair cells for every arm and budget, and the pair counts
- `table.txt`: the script's output

```sh
python3 evals/ledger/partial_rerun.py --realvuln "$DEPS/realvuln" --out evals/realvuln/results/2026-11-28-partial-rerun
```
