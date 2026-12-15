# Ledger-driven second pass: live pilot on RealVuln

Date: 2026-11-26. The first live run of the ledger-driven second pass, following the [offline simulation](../2026-11-26-ledger-simulation/RESULTS.md).

- **Binary:** commit `36cf820`, release build, SHA-256 `7c33625730bc…`. It adds `--expand-coverage-files`; on the default path it sends the same requests as the frozen baseline binary.
- **Settings:** same model, endpoint, output cap, map concurrency (48) and MapReduce settings as the [frozen RealVuln baseline](../2026-11-23-frozen-baseline/RESULTS.md).
- **Cost:** $23.77 for all 30 cells, a lower bound: 517 requests reported no usage.

## Method

1. **Which replicates.** The 10 baseline MapReduce replicates with a plan on the four repositories where the simulation found a real pool:

   | Repository | Replicates |
   | --- | --- |
   | fineract | 1, 2 |
   | openmrs-core | 1, 2, 3 |
   | juice-shop | 1, 2 |
   | shopizer | 1, 2, 3 |
2. **Choosing the files.** The two simulated rules that do best at this budget:
   - `keywords`: code first, then security words in the path, then size
   - `smallest_first`: small files first

   Each rule ranked the files no selector matched in that replicate's plan. It kept files in rank order while their estimated cost fitted within **0.25× the replicate's own cost**. The estimate is the file's lines times the replicate's Map cost per line. The rules see only the ledger; labels only score the result.
3. **Running.** Each replicate was resumed with `--expand-coverage --expand-coverage-files LIST`.
   - Every first-pass shard is kept as it was, including failed ones, which are not run again.
   - Map runs only on the listed files, in 80-line chunks, 10 chunks per shard.
   - A fresh Reducer reduces all findings.
4. **Control.** A Reduce-only replay of each baseline (`--replay-reduce`) shows how much a fresh Reduce changes the score with nothing added.
5. **Scoring.** RealVuln's matcher, as in the baseline. "Reachable" labels are those the first pass lost to coverage (file never assigned) whose file the pass listed. Of those, "found" are the ones the pilot then matched.

## Results

| Replicate | Rule | Files listed | Baseline recall | Reduce-only | Pilot recall | Labels gained / lost | Reachable | Found | Cost | Estimate | Cost / baseline |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| fineract-1 | keywords | 1,403 | 0.081 | 0.081 | 0.105 | +3 / −0 | 5 | 1 | $1.89 | $0.99 | 0.48 |
| fineract-1 | smallest_first | 3,556 | 0.081 | 0.081 | 0.081 | +0 / −0 | 1 | 0 | $1.23 | $0.99 | 0.31 |
| fineract-2 | keywords | 5,426 | 0.169 | 0.169 | 0.226 | +7 / −0 | 32 | 6 | $5.59 | $3.66 | 0.38 |
| fineract-2 | smallest_first | 6,393 | 0.169 | 0.169 | 0.202 | +4 / −0 | 29 | 4 | $4.93 | $3.66 | 0.34 |
| juice-shop-1 | keywords | 257 | 0.383 | 0.383 | 0.420 | +3 / −0 | 11 | 3 | $0.09 | $0.11 | 0.22 |
| juice-shop-1 | smallest_first | 437 | 0.383 | 0.383 | 0.432 | +4 / −0 | 10 | 4 | $0.13 | $0.11 | 0.31 |
| juice-shop-2 | keywords | 157 | 0.420 | 0.420 | 0.444 | +2 / −0 | 8 | 2 | $0.07 | $0.08 | 0.23 |
| juice-shop-2 | smallest_first | 354 | 0.420 | 0.420 | 0.457 | +3 / −0 | 3 | 2 | $0.10 | $0.08 | 0.35 |
| openmrs-core-1 | keywords | 1,066 | 0.080 | 0.080 | 0.100 | +1 / −0 | 13 | 1 | $0.68 | $0.91 | 0.19 |
| openmrs-core-1 | smallest_first | 1,358 | 0.080 | 0.080 | 0.120 | +2 / −0 | 18 | 2 | $0.79 | $0.91 | 0.22 |
| openmrs-core-2 | keywords | 1,151 | 0.180 | 0.160 | 0.180 | +0 / −0 | 16 | 0 | $0.91 | $0.91 | 0.25 |
| openmrs-core-2 | smallest_first | 1,247 | 0.180 | 0.160 | 0.180 | +1 / −1 | 19 | 1 | $1.06 | $0.90 | 0.29 |
| openmrs-core-3 | keywords | 1,047 | 0.180 | 0.180 | 0.180 | +1 / −1 | 13 | 0 | $0.73 | $0.90 | 0.20 |
| openmrs-core-3 | smallest_first | 1,335 | 0.180 | 0.180 | 0.240 | +4 / −1 | 17 | 2 | $0.90 | $0.90 | 0.25 |
| shopizer-1 | keywords | 945 | 0.310 | 0.310 | 0.345 | +2 / −0 | 4 | 2 | $0.61 | $0.49 | 0.22 |
| shopizer-1 | smallest_first | 945 | 0.310 | 0.310 | 0.328 | +2 / −1 | 4 | 2 | $0.77 | $0.49 | 0.28 |
| shopizer-2 | keywords | 985 | 0.172 | 0.172 | 0.207 | +2 / −0 | 12 | 2 | $0.81 | $0.36 | 0.57 |
| shopizer-2 | smallest_first | 1,026 | 0.172 | 0.172 | 0.224 | +3 / −0 | 13 | 3 | $0.81 | $0.36 | 0.57 |
| shopizer-3 | keywords | 928 | 0.224 | 0.224 | 0.259 | +2 / −0 | 3 | 2 | $0.66 | $0.37 | 0.44 |
| shopizer-3 | smallest_first | 964 | 0.224 | 0.224 | 0.276 | +3 / −0 | 4 | 3 | $0.57 | $0.37 | 0.38 |

fineract-2's budget is large because its baseline cost ($14.64) includes three planner attempts.

### Per repository, against a second run

Points are recall points added. "Points per run-cost" divides the gain by the cost as a multiple of one baseline run.

| Repository | Rule | Gain | Cost | Points per run-cost | Second run: gain / cost / per run-cost | Simulated expected gain | Measured recognition / assumed |
| --- | --- | ---: | ---: | ---: | --- | ---: | --- |
| fineract | keywords | +4.0 | 0.43× | 9.4 | +6.9 / 1.99× / 3.4 | 2.7 | 7/37 = 0.19 / 0.18 |
| fineract | smallest_first | +1.6 | 0.32× | 5.0 | | 2.2 | 4/30 = 0.13 / 0.18 |
| juice-shop | keywords | +3.1 | 0.22× | 13.8 | +11.7 / 1.06× / 11.1 | 5.5 | 5/19 = 0.26 / 0.47 |
| juice-shop | smallest_first | +4.3 | 0.33× | 13.1 | | 3.8 | 6/13 = 0.46 / 0.47 |
| openmrs-core | keywords | +0.7 | 0.21× | 3.1 | +5.3 / 1.00× / 5.3 | 7.1 | 1/42 = 0.02 / 0.25 |
| openmrs-core | smallest_first | +3.3 | 0.25× | 13.1 | | 9.1 | 5/54 = 0.09 / 0.25 |
| shopizer | keywords | +3.4 | 0.41× | 8.4 | +7.5 / 1.14× / 6.6 | 3.0 | 6/19 = 0.32 / 0.28 |
| shopizer | smallest_first | +4.0 | 0.41× | 9.8 | | 3.3 | 8/21 = 0.38 / 0.28 |
| **Mean** | **keywords** | **+2.8** | **0.32×** | **8.8** | **+7.9 / 1.30× / 6.0** | 4.6 | 19/117 = 0.16 |
| **Mean** | **smallest_first** | **+3.3** | **0.33×** | **10.0** | | 4.6 | 23/118 = 0.19 |

The mean of the recall of the 10 baseline replicates (mean over repositories) is 0.227.

## Findings

- **The second pass works, and it is cheaper per recall point than re-running.**
  - It raised recall in 16 of 20 cells: +2.8 points (keywords) and +3.3 (smallest_first) on average, for about a third of a run's cost.
  - A second full run adds +7.9 points at 1.30× on these repositories.
  - Per unit of cost the pass gains 8.8–10.0 points against 6.0: about 1.5× as efficient, less than the simulation's roughly 3×.
- **The gain is real, not Reduce noise.** The Reduce-only control reproduced the baseline exactly in 9 of 10 replicates (openmrs-core-2 lost one label), so the gains come from the added Map work. Four cells also lost one label each; that is the size of a fresh Reduce's noise.
- **Recognition on newly read files is lower than assumed.**
  - Of the 235 reachable labels, the pass found 42 (18%), against a weighted assumption of about 25%.
  - openmrs-core is the outlier: 6 of 96 (6%), so the simulation's best case delivered the least.
  - shopizer came close to its assumed rate (14 of 40, 35%, against 28%), and fineract matched it (11 of 67, 16%, against 18%). juice-shop came in under it (11 of 32, 34%, against 47%).
  - Coverage still can't fix recognition. On openmrs-core the files were read and the labels not reported.
- **Real cost ran about 35% over the estimate** (0.32–0.33× against the 0.24× estimated).
  - Workers read 1.1–2.2× the listed lines, because they follow references into other files and re-read ranges.
  - The rate per line was the same as or lower than estimated.
  - A production pass needs a spend cap enforced while it runs, not only a cost estimate when the list is chosen.
- **Neither rule is reliably better.** smallest_first won on openmrs-core and juice-shop; keywords won on fineract. With 2–3 replicates per repository the difference is within noise.

## What this means for the contribution

The ledger-driven pass is a measurable, cost-efficient coverage gain on large repositories, but a modest one: about +3 recall points for a third of a run. To go further:
1. **Enforce the budget at run time.** Stop dispatching shards when spend reaches the cap.
2. **Rank better.** At these budgets both rules read ~1,000–6,000 files to reach a handful of labels.
   - A cheap first look at each file (one short model call per file, or per directory) could rank by apparent security relevance.
   - Leaving out tests (`src/test`) is a free improvement.
3. **Report recognition separately.** On openmrs-core the pass reached 96 missed labels and found 6. The limit there is the Map worker, not coverage.
4. **Check across replicates.** Two to three replicates per repository is too few to rank rules, and the per-cell spread is large.

## Files

- **`records/`:** one record per cell, with status, cost accounting, scores (final, Map, and second-pass Map findings alone) and listing details.
- **`rows.json`:** the per-cell rows behind the tables.
- **`table.txt`:** the output of `report_pilot.py`, reproducible from this directory.
- **`file-lists.json.gz`:** the exact file list of each cell.
- **`pilot.json`:** the pilot's settings and binary hash.

Artifacts and transcripts stay outside the repository.

```sh
python3 evals/ledger/report_pilot.py --pilot evals/realvuln/results/2026-11-26-ledger-pilot \
  --results evals/realvuln/results/2026-11-23-frozen-baseline \
  --simulation evals/realvuln/results/2026-11-26-ledger-simulation/simulation.json --realvuln "$DEPS/realvuln"
```
