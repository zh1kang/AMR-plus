# Ledger-driven second pass, simulated on the RealVuln baseline

Date: 2026-11-26. Inputs: the 22 MapReduce replicates of the [frozen RealVuln baseline](../2026-11-23-frozen-baseline/RESULTS.md) that have a plan (fineract-3 and juice-shop-3 had none), their artifacts and snapshots, and the [miss breakdown](../2026-11-23-frozen-baseline/RESULTS.md#where-mapreduce-loses-labels). Tools: [`evals/ledger`](../../../ledger/README.md). No model calls; nothing here is a measured second pass.

## Method

1. **Ledger.** For each replicate, `ledger.py` records, for every in-scope file:
   - whether a selector picked it
   - which dispatched Map shards were assigned it
   - the lines any Map worker read
   - whether Map flagged it

   `ledgers.json.gz` holds all 22 ledgers.
2. **Pool.** The files the second pass may read:
   - **unassigned:** every in-scope file no shard was assigned. This is exactly what the existing `--expand-coverage` arm adds.
   - **unread:** only in-scope files no worker read at all.
3. **Targeting rules.** A rule orders the pool. Every rule sees only the ledger (paths, sizes, what was assigned, read and flagged), never the labels:

   | Rule | Order |
   | --- | --- |
   | random | Mean of 100 shuffles |
   | smallest_first | By line count |
   | code_first | Source code before markup and configuration, before everything else (docs, lockfiles, assets); then by size |
   | keywords | code_first's tiers, then the number of generic security words in the path (auth, login, controller, upload, sql, …) |
   | near_flagged | Tiers, then how many leading directories the file shares with a file Map flagged |
   | near_assigned | Tiers, then how many leading directories the file shares with an assigned file |
   | keywords_near_flagged | Both scores together |

   The rules and the keyword list were written once, before the first simulation run. There is no held-out set, so small differences between rules mean little.
4. **Budget.** The pass reads whole files in rule order until the budget, a fraction of the replicate's own cost, runs out.
   - Cost is lines read times the replicate's own Map cost per line read.
   - Across the baseline's 4,089 completed Map shards, cost is linear in lines read: about $0.007 per 1,000 lines on every repository, with no measurable fixed cost per shard.
5. **Scoring.** Only labels the first pass lost to coverage count as recoverable: their file was never assigned, or their lines were never reached. Labels lost to recognition, CWE labelling, Reduce or a missing plan are not.
   - **Reachable:** recoverable labels whose file the pass reads. An upper bound, as if the pass recognised everything it read.
   - **Expected:** reachable × the repository's recognition rate, the share of labels MapReduce found when an assigned worker read their lines.
6. **Comparison.** A second full replicate: the labels another planned replicate of the same repository adds, at its cost. On average this adds **+8.3 recall points at 1.22× the first run's cost**.

All figures are means over replicates, then over the 8 repositories. Recall points are percentages of each repository's labels. Mean recall of the 22 planned replicates is 0.400.

## Results

### Unassigned pool

| Rule | Reachable at 0.1× | Reachable at 0.25× | Reachable at 0.5× | Reachable, whole pool | Expected at 0.1× | Expected at 0.25× | Expected at 0.5× | Expected, whole pool |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| random | 3.6 | 6.3 | 9.4 | 14.7 | 1.5 | 2.3 | 3.1 | 4.6 |
| smallest_first | 5.5 | **10.8** | 12.1 | 14.7 | 2.1 | 3.6 | 3.9 | 4.6 |
| code_first | 5.3 | 10.7 | 12.5 | 14.7 | 2.2 | 3.6 | **4.1** | 4.6 |
| keywords | 6.7 | 10.5 | 12.2 | 14.7 | **2.7** | 3.6 | 4.0 | 4.6 |
| near_flagged | **7.9** | 9.9 | 12.1 | 14.7 | 2.6 | 3.1 | 3.8 | 4.6 |
| near_assigned | 5.8 | 10.0 | 12.0 | 14.7 | 2.1 | 3.1 | 3.7 | 4.6 |
| keywords_near_flagged | 7.7 | 9.9 | **12.7** | 14.7 | 2.6 | 3.2 | 4.0 | 4.6 |
| *Cost actually spent* | *0.09×* | *0.19×* | *0.33×* | *0.92×* | | | | |

The cost row is the mean spent, not the cap. On small repositories the pool runs out before the budget does.

### Unread pool

Treating any read as covered leaves out the files workers only glanced at while working on something else. This pool reaches far less:

| Rule | Reachable at 0.25× | Reachable, whole pool | Expected at 0.25× | Expected, whole pool |
| --- | ---: | ---: | ---: | ---: |
| random | 2.8 | 6.6 | 1.0 | 2.2 |
| keywords | 4.4 | 6.6 | 1.7 | 2.2 |
| *Cost actually spent* | *0.18×* | *0.87×* | | |

### Per repository

Rule `keywords`, unassigned pool. Each budget column gives reachable / expected recall points, at the cost actually spent.

| Repository | Recognition rate | Labels lost to coverage | Pool files | Second replicate | Budget 0.25× | Whole pool |
| --- | ---: | ---: | ---: | --- | --- | --- |
| fineract | 0.18 | 32.7% | 7,015 | +6.9 at 1.99× | 14.9 / 2.7 at 0.25× | 31.0 / 5.7 at 1.44× |
| openmrs-core | 0.25 | 41.3% | 1,430 | +5.3 at 1.00× | 28.0 / **7.1** at 0.25× | 40.7 / 10.3 at 0.83× |
| juice-shop | 0.47 | 15.4% | 788 | +11.7 at 1.06× | 11.7 / 5.5 at 0.25× | 15.4 / 7.3 at 3.86× |
| shopizer | 0.28 | 13.2% | 1,016 | +7.5 at 1.14× | 10.9 / 3.0 at 0.23× | 12.1 / 3.3 at 0.29× |
| djangoat | 0.54 | 7.1% | 139 | +8.3 at 1.02× | 7.1 / 3.8 at 0.17× | 7.1 / 3.8 at 0.17× |
| hr-payroll-remix | 0.68 | 6.3% | 20 | +11.9 at 1.36× | 6.3 / 4.3 at 0.13× | 6.3 / 4.3 at 0.24× |
| dvws-node | 0.46 | 4.8% | 38 | +12.1 at 1.04× | 4.8 / 2.2 at 0.17× | 4.8 / 2.2 at 0.45× |
| support-desk-fastapi | 0.73 | 0.0% | 38 | +2.9 at 1.11× | 0.0 / 0.0 | 0.0 / 0.0 |

## Findings

- **A ranked, budgeted pass is cheaper per recall point than a second run, but smaller.**
  - At a quarter of a run's budget, a size-aware rule reaches about 10.8 points and is expected to add 3.6, spending 0.19× on average. That is about 19 expected points per run-cost.
  - A second replicate adds 8.3 points at 1.22×, about 7 points per run-cost.
  - Even reading the whole pool is expected to add only 4.6, below a second replicate. The pass is the better buy at small budgets, not a substitute for re-running.
- **Ranking matters most at small budgets.**
  - At 0.1×, near_flagged reaches 7.9 points against random's 3.6; at 0.25×, smallest_first reaches 10.8 against 6.3.
  - Most of the gain comes from reading small source files before large or generated ones. Which non-random rule wins varies with the budget, and the differences between them are within what 8 repositories can resolve.
- **Coverage should mean assignment, not reads.** Treating a file a worker happened to glance at as covered halves what the pass can reach: 6.6 points against 14.7 for the whole pool. The ledger should count a file as covered only when a worker was assigned it.
- **Recognition caps the gain where coverage headroom is largest.**
  - The large Java repositories have the most coverage-lost labels: 33% on fineract, 41% on openmrs-core.
  - But MapReduce recognises only 18–25% of the labels it does read there.
  - **openmrs-core is the clear win:** +7.1 expected at 0.25× against +5.3 for a second run at 1.0×.
  - **fineract still favours re-running:** +2.7 at 0.25× against +6.9 at 2×.
- **Little to gain on the small repositories.** There the plan already assigns nearly everything, and re-running wins.

## Caveats

- **Expected gains assume second-pass files are recognised as often as selector-matched files.** They could be harder, because no selector matched them, or easier, because they are often small controllers and templates. Only a live run measures this.
- **The cost model is linear in lines read, priced from the same replicate.** A live worker may also read other files to follow references, which adds cost.
- **Reduce and CWE labelling aren't modelled.** In the baseline, Reduce dropped 3% of misses and a rejected CWE accounted for 22%. A live pass loses some reachable labels there too.
- **Only replicates with a plan are included.** A pass after a planner failure would cover the whole repository and is a separate variant.

## Next step

**A live pilot on saved plans.**
- **Where:** openmrs-core, fineract, juice-shop and shopizer, the repositories with a real pool.
- **What:** resume each baseline replicate with the unassigned pool ranked by keywords or smallest_first, capped at 0.25× of that replicate's cost, then Reduce over all findings.
- **Measures:** the recognition rate on second-pass files, the recall added and the real cost, against the simulated figures above.
- **What it needs:** a ranked, budgeted variant of `--expand-coverage`, which today adds the whole pool in file order. That is a Rust change in `crates/lib/src/amr/shard.rs` and the orchestrator.
- **Cost:** about $9 across the four repositories' 10 planned replicates.

## Files

- **`simulation.json`:** per replicate, the ledger summary, the coverage-lost labels, every pool, rule and budget cell, the second-replicate comparison, and the recognition rates.
- **`ledgers.json.gz`:** the 22 ledgers.
- **`tables.txt`:** the output of `report_simulation.py`.
