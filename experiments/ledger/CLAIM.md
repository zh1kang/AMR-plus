# The claim, and how it will be tested

Draft, 2026-11-26; amended 2026-11-28 after [PLAN.md](PLAN.md) step 1, and 2026-11-29 after step 2. This states what the coverage-ledger work claims and how a held-out test will decide it. Every number below comes from the development set (the 8 RealVuln repositories of the [frozen baseline](../realvuln/results/2026-11-23-frozen-baseline/RESULTS.md) and VLoc canary-8), which every design choice has seen. None of it is a test result.

**What the amendment changes.** The primary claim was that the pass raises recall more per dollar than running MapReduce again. Step 1b retired it: a partial re-run at the pass's spend adds nearly as much ([matched-budget re-run](../realvuln/results/2026-11-28-partial-rerun/RESULTS.md)), and the per-repository differences change sign. The primary claim is now additivity: the pass finds labels a second run does not. The test set follows the frozen manifest, and the comparators are set at equal spend.

**What the second amendment changes.** It was written before any held-out run, like the first.
- **Both rules decide H1.** `keywords` was made the deciding rule when the claim was recall per dollar. On the claim as amended, `smallest_first` is the stronger rule on development data (+2.8 points on top of a second run against +1.7). H1 now holds if either rule passes at a level corrected for testing two.
- **The interval is Student's t, not a percentile bootstrap.** With 8 repositories the bootstrap interval is too narrow: simulated with no true effect, it lies above zero about 6% of the time where its level says 2.5%. The t interval holds 2.5%.
- **The union and the replicates that count are spelled out** under H1.
- **The Map loop is the default one.** The [step 2b](../realvuln/results/2026-11-29-map-efficiency-ab/RESULTS.md) options stay off.
- **The analysis is code.** [`heldout.py`](heldout.py) `analyze` decides H1 and reports the rest. On the development results it reproduces the additivity analysis cell for cell.

## What we claim

**Primary.** On large repositories, a second Map pass over the in-scope files the plan never assigned adds recall on top of a second MapReduce run. The pass reads the files in an order set by a rule that sees only the first pass's coverage ledger, and stops its Map spend at 0.25× the first run's cost.

**Secondary, descriptive.** Most of MapReduce's misses happen after the code is read, so coverage alone has a low ceiling. On RealVuln, counting a label as covered only when the plan assigned its file, which is the pool the second pass reads:
- **Coverage:** 21% of misses are in files the plan never assigned or lines no worker reached. 12% were never read at all; the other 10% are in unassigned files a worker read while working on something else.
- **Recognition:** 34% were assigned, read and not reported, and 22% were reported with a CWE the scorer rejects.
- **Planning:** 19% had no plan.

Counting any read as covered instead gives 12% coverage and 44% recognition, as in the [miss breakdown](../realvuln/results/2026-11-23-frozen-baseline/RESULTS.md#where-mapreduce-loses-labels). The planner wrap-up removes most planning failures, so on the test binary these shares move by arithmetic: about 26% coverage and 69% recognition of the remaining misses. The held-out test checks whether the shares repeat.

The tools that measure this (ledger, miss breakdown) are part of the contribution.

## What we do not claim

- **More recall per dollar than running again.** At the pass's spend, a random partial re-run adds +2.4 to +2.8 points against the pass's +2.8 to +3.3. This comparison is reported, not claimed.
- **Better recognition, or a better model.** A stronger Map model is a separate question with its own baselines.
- **Planner fixes.** Failed plans are reported separately and never credited to coverage.
- **A cheaper Map loop.** On development repositories the step 2b options cut spend 23% and lost recall on one repository beyond its replicate spread. They are not part of the test.
- **A stronger reader.** The test uses one Map model throughout. In [step 2a](../realvuln/results/2026-11-29-recognition-probe/RESULTS.md), Fable 5.2 at high effort found more of the labels DeepSeek read and missed (55% per run against 35%, on 17 labels). Re-reading routed to a stronger reader is separate work.
- **Better ranking than other ranking methods.** At the budgets tested, a simple ledger-only rule already reaches most of the reachable labels: about 12 of the 14.7 points the whole pool holds, at 0.25× (see [the development analysis](../realvuln/results/2026-11-26-dev-analysis/RESULTS.md)).

## Development evidence

| Measure | Development result |
| --- | --- |
| Second pass, live, 0.25× budget (pilot 1, 4 repositories) | +2.8 to +3.3 recall points at 0.32–0.33× a run |
| Second full run on the same repositories | +7.9 points at 1.30× |
| Partial re-run at the pass's spend, simulated (step 1b) | random order +2.4 to +2.8; re-Map of the first run's files +2.0 to +2.1 |
| Pass on top of a second run (16 ordered pairs per rule) | `keywords` +1.7, `smallest_first` +2.8: 62% and 86% of the pass's gain survives the second run |
| Pass on top of two runs, against a partial third run at equal spend (openmrs-core and shopizer only, 12 cells per rule) | pass +2.1 and +4.2 against +1.2 and +1.3 for a random partial third run |
| Reduce-only control | Matched the baseline in 9 of 10 replicates |
| Found rate on reached labels | 18% (42 of 235); openmrs-core 6% |
| Spending cap (pilot 2, partial) | Extra Map spend holds within 0–12% of the cap; with the uncapped fresh Reduce, total cost is 0.26–0.38× a run |

The two additivity rows are from the [additivity analysis](../realvuln/results/2026-11-28-additivity/RESULTS.md). Per repository, the pass's gain on top of a second run has a standard deviation of about 1.3 points.

## Hypotheses for the held-out test

Every repository runs 3 baseline replicates, and the pass runs on each. A combination of runs finds a label if any of their final reports matches it: the union of matched labels. On development data this equals scoring the combined findings in every cell checked.

1. **H1 (primary, additivity).** For each ordered pair of baseline replicates (A, B) of a repository, the gain is recall(B and the pass on A) minus recall(A and B). The estimate is the mean over pairs, then over repositories, for each rule.
   - **The pass's report replaces A's.** The pass reduces A's Map findings again together with its own, so a label that Reduce drops counts against the pass.
   - **Decision.** H1 holds if, for either rule, the Student's t interval over repositories at 97.5% lies above zero. That level is 1 − 0.05/2, a Bonferroni correction for two rules.
   - **Error rates,** simulated with 8 repositories and the development spread of 1.3 points ([`heldout.py`](heldout.py) `power`):
     - With no true effect under either rule, the test passes at most 2.5% of the time.
     - At the development effects (+1.7 and +2.8) it passes over 99% of the time; at half of them, 65–70%.
     - One rule alone needs about +1.75 points for 80% power.
     - These depend on the spread. The held-out repositories have fewer labels each than the development ones (18 to 72, against 50 to 124), so their gains are coarser: one label is 5.6 points on the smallest. With a spread of 2.0 points the test passes 86% of the time at the development effects and 33% at half of them; with 2.5, 68% and 22%.
     - A smaller true effect is reported as inconclusive, not as negative.
   - **Replicates that count.** A replicate counts if its final attempt wrote a report (status `complete` or `incomplete`). The primary estimate leaves out replicates without one, and pass cells that did not finish. An end-to-end estimate is reported beside it: a replicate without a report finds nothing, and a pass that did not run adds nothing.
   - **Also printed.** The 95% t interval for each rule, and the 95% percentile bootstrap interval (10,000 resamples) this document named before the second amendment. Neither decides.
2. **H2 (secondary, equal spend).** For each ordered triple of baseline replicates (A, B, C), the pass on A adds more recall on top of A and B than a partial run C at the pass's measured spend. The partial run is simulated as in [`partial_rerun.py`](partial_rerun.py): C's files in random order while their Map cost fits, with re-Map of A's files as a second comparator. The development estimate rests on 2 repositories, so H2 is reported with its interval, for each rule, and is not powered.
3. **H3.** A ledger-only rule reaches more coverage-lost labels than a random order at 0.1×. Checked offline from the same runs' ledgers, for each rule.

Also reported, without a hypothesis:
- the pass's gain over A alone, beside a partial second run B at the pass's measured spend
- the Reduce-only control
- the pass's gain per run-cost beside a full second run's
- precision with and without the pass, and added false positives per added true positive

## Metrics and reporting

- **Recall:** RealVuln's own matcher. Strict recall (file, lines within 10, acceptable CWE) is primary, with CWE-family recall beside it. Location-only recall is a footnote: in the wrong-CWE audit, 99 of 234 pairs are a different bug inside the tolerance.
- **Precision:** reported, not gated, until a sample of false positives is adjudicated.
- **Cost:** the RealVuln runner's accounting at the stated prices, marked as a lower bound where requests reported no usage.
- **Planner and provider failures:** primary results use replicates with a report; end-to-end results, with the others counted as finding nothing, are reported too.
- **Completeness:** every variant run on the test set is reported, including ones that lose.

## The method to freeze before testing

- **Binary:** one release build of a named commit, with the planner wrap-up. The baseline and every arm run on it.
- **Pool:** in-scope files no selector matched, with test files removed by `simulate_realvuln.is_test`.
- **Map loop:** the default one. `--map-exclude-tests`, `--map-inline-code` and `--map-wrap-up` stay off.
- **Rules:** `keywords` and `smallest_first`, as in [`pass2-prereg.json`](../realvuln/pass2-prereg.json). Each runs on every replicate, and either decides H1.
- **Second-pass settings:** `control_unmodified` from `pass2-prereg.json`, with both pass-2 recognition options off. The pass-2 development runs (PLAN.md step 4) are not run: step 1b retired the per-dollar claim they were meant to serve.
- **Cap:** the second pass's Map spend stops at 0.25× the replicate's own cost, enforced at run time (`--runtime-budget`); each shard in flight reserves the first pass's 90th-percentile shard cost. The fresh Reduce is not capped and counts in the reported total.
  - The cap stops new shards from starting; a shard already running finishes. A cell overshoots when one shard costs far more than the reserve. In the [rehearsal](../realvuln/results/2026-11-29-heldout-rehearsal/RESULTS.md), 1 of 6 cells spent 1.9 times a $0.09 cap that way.
  - The measured spend is reported, and H2 matches the partial run to it.
- **Baseline settings:** frozen-protocol settings for every baseline replicate; model, endpoint, prices and output cap unchanged.
- **Attempts:** up to 3 per baseline replicate, each resuming unfinished shards, as in the frozen protocol. Up to 3 per pass cell. A second attempt at a pass starts again from the first pass's checkpoint with a fresh cap, and every attempt's cost is counted.
- **Commands and checks:** [`HELDOUT.md`](HELDOUT.md).

## Test set

The test set is the frozen [RealVuln held-out manifest](../realvuln/holdout.json), drawn by a rule written down before any test run. H1–H3 are decided on its `large` stratum: 8 repositories with 300 to 10,000 non-test source files, outside dependency, build, vendored and label-like paths, and an estimated Map cost of at most $5.00 per replicate, drawn in seeded order. All 8 are human-authored Java.

- **Sensitivity:** the 4 large repositories with at least 1,000 files (`realvuln-broadleafcommerce`, `realvuln-halo`, `realvuln-jeecgboot`, `realvuln-ofbiz-framework`) are reported on their own. The other 4 have 302–761 files. If their unassigned pools are small, they lower the mean gain.
- **Other strata:** `medium` and `small` are reported by stratum, descriptively.
- **VLoc:** the frozen [VLoc held-out manifest](../vloc/holdout.json) is reported descriptively, as cases located and patched cases flagged, the way canary-8 is. H1–H3 are stated in RealVuln recall and decided on RealVuln alone.

The manifest replaces the earlier draft rule of at least 1,000 eligible source files. That rule leaves 4 repositories, too few for a paired test.

Before anything runs, the cost is estimated and the estimate is approved. [`heldout.py`](heldout.py) `estimate` gives about $146, and $60 to $266 across the range the development replicates showed.
- **Map.** The manifest prices it at $0.007 per 1,000 source lines, times 1.35: $45.49 for 3 replicates of the whole manifest. On the development Java replicates the measured Map cost was 0.5 to 2.6 times that formula's figure, 1.37 times at the geometric mean.
- **Planner and Reduce** added 37% on top of Map there.
- **The pass** cost 0.32× of a run under each rule in pilot 1, and the Reduce-only control 0.03×.
- **Staging.** One replicate of every repository runs first, about $29. Its measured cost replaces the estimate before the other two start. The check is on cost and failures only; nothing about the method changes after it.
