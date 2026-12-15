# Plan: what to run next, and what to claim

Draft, 2026-11-28 (revised to reorder cheap probes ahead of expensive runs, add a MAP cost-efficiency check, and keep the 8-repository large rule). Written from the review of PR #21 (planner wrap-up, pass-2 flags, held-out manifests, audits). Every number below comes from the development set and is not a test result. This plan proposes changes to [CLAIM.md](CLAIM.md); it does not make them.

## Objective

Show that a coverage ledger is a real contribution to Agentic MapReduce. The ledger records, per file, what the plan assigned, what Map workers read and what got flagged.

- **Primary claim today:** on large repositories, a ledger-ranked second Map pass over unassigned files, capped at 0.25× of a run, raises recall more per dollar than running MapReduce again.
- **Secondary claim today:** the ledger and the miss breakdown show where MapReduce loses labels.

## What PR #21 changes for the experiments

- **Plans from the new binary are a different system.** The no-tools wrap-up changes every plan that reaches the turn limit, and those are on the largest repositories, where the coverage effect lives. The frozen-baseline figures (recall 0.378, the 14.7-point unassigned pool, the miss shares) were measured on old plans.
- **The miss shares move by arithmetic.** With planner failures near zero, coverage's share of the remaining misses rises from 21% to about 26%, and recognition's from 56% to about 69%, with no change in behaviour.
- **Development comparisons that reuse saved plans stay internally valid.** They no longer describe the binary that will be tested.
- **Pilot 1 stops being evidence for the method** if either pass-2 flag is adopted. Both flags are recognition changes inside the second pass, and CLAIM.md says recognition is not claimed.
- **Location-only recall overstates.** In the wrong-CWE audit, 99 of 234 pairs are a different bug inside the 10-line tolerance. In the miss audit, 8 of 32 sampled read-and-unflagged labels are scorer mismatches.

## Problems with the test as written

1. **H1 compares two things that mostly find different labels.** On the frozen baseline, take every ordered pair of planned replicates of one repository and count the labels the first missed and the second found. On the four large repositories (16 pairs, 78 labels), 56 (72%) are in files the first run had already assigned and 22 (28%) are in files it left unassigned. Across all 8 repositories (40 pairs, 196 labels) the split is 79% and 21%. Source: `miss/miss-breakdown.json` in the [frozen baseline](../realvuln/results/2026-11-23-frozen-baseline/RESULTS.md); step 1b commits the script.
2. **H1 compares efficiency at two different budgets.** The pass is measured at 0.32× and the second run at 1.30×. Any small first increment looks more efficient than a large one when returns diminish.
3. **H1 is underpowered.** The per-repository efficiency differences in pilot 1 (pass minus second run, points per run-cost) are +6.0, +2.7, −2.2 and +1.8: mean 2.1, standard deviation 3.4. If the test set repeats that exactly on 8 repositories, t is about 1.7.
4. **H2 passes trivially.** Reading more code finds more labels.
5. **The held-out manifest does not match the claim.** CLAIM.md drafts "large" as at least 1,000 eligible source files. [`holdout.json`](../realvuln/holdout.json) uses 300, and 4 of its 8 large repositories have 302–761 files. All 8 are Java. Selection used the manifest's label counts.
6. **The second pass has a low ceiling.** The unassigned pool holds 14.7 reachable points, the pass finds about 19% of what it reaches, and at 0.25× it already reaches about 12 of them. That is about 3 recall points on large repositories, however the files are ranked.
7. **Misses in assigned files mostly persist.** A label that one replicate read and did not flag is found by another replicate 10% of the time on the large repositories and 13% across all 8. Re-running with the same model and prompt is a weak recognition fix.
8. **The recall-per-dollar denominator is dominated by MAP per-shard token waste.** Across the 24 MapReduce replicates in the frozen baseline (4,156 shards, 4,318 MAP findings, $39.48 priced token spend / $40.03 recorded at $0.07/M input, $0.005/M cached input, $0.22/M output), output tokens are 50.6% of spend (90.78M tokens, $19.97, averaging 21,844 output tokens per shard for 1.04 findings), uncached input is 25.6% (144.48M, $10.11, 34,765/shard), and cached prefix replay is 23.8% (1,878.22M, $9.39, 451,929/shard, 13x uncached input) because workers spend serial `FileRead` turns paging assigned files. Cutting MAP cost in the denominator moves recall-per-dollar far more than chasing +3 recall points in the numerator, and frees budget inside the same spend for a second replicate or routed re-reading.

## Plan

Each step names what it decides. Live steps need a written cost estimate and approval first, as CLAIM.md requires.

Execution order: run zero-spend offline checks and ~$2-3 decision probes before committing to the $36 pass-2 development run or the $100-150 held-out test.

### Step 0. Hygiene before live experiments (post-PR #21 and PR #22)

PR #21 and PR #22 are merged; finish these before running live steps:

- **CI.** GitHub Actions did not start any job (account billing error). Record the local gate on the merged head, or re-run CI once billing is fixed.
  - **Done, 2026-11-29:** Actions still fails within seconds. Local gate on `main` (`1e5d7f3`) plus the step 0 changes, rustc 1.97.1 on macOS arm64:
    - `cargo check`, `cargo clippy -D warnings` and `cargo fmt --check` are clean.
    - `cargo test --all-targets`: 3,102 passed, 8 failed. All 8 are macOS environment cases outside AMR, as on `main`: `/etc` is a symlink, there is no `/etc/hostname`, and APFS rejects invalid UTF-8 names. They are in `permissions::grants`, `tools::bash::protected_paths`, `tools::brief` and `sandbox_integration`.
    - Record it again on the frozen commit.
- **Planner protocol marker.** Write a planner protocol version to `config.json`, so plans from before and after the wrap-up can be told apart. `agent_version` did not change.
  - **Done, 2026-11-29:** a generated plan records `planner_protocol: 2` (the turn-limit wrap-up), and `config.json` copies the plan's value, or `null` for a plan without one. A checkpoint from before the marker still resumes.
    - No plan made so far has the field. That includes the 1a and 2b plans, which the wrap-up binary made; their RESULTS name the binary.
- **Pilot directory guard.** `pilot_realvuln.py` refuses a reused `--out` only when the two new flags differ. Extend it to budget, rules, `--exclude-tests`, `--runtime-budget` and the binary hash.
  - **Done, 2026-11-29:** it now refuses when the budget, `--exclude-tests`, `--runtime-budget`, binary hash, model, output cap, either pass-2 flag, or a rule not in the earlier run differs.
    - A retry may name fewer repositories or rules.
    - A pilot directory from before this change records no model or output cap, so it is refused.
- **Audits.** Have a person check a sample of the 32 miss-audit and 234 wrong-CWE classifications before they are cited.
  - **Prepared, 2026-11-29:** [`audit-review/REVIEW.md`](../realvuln/results/audit-review/REVIEW.md) is a seeded sample with a box per item: 24 of the 32 miss-audit labels (all 17 `locally_solvable`, which 2a replayed) and 24 of the 234 wrong-CWE pairs (8 per class).
    - Still needs a person, as does the step 2a wrong-CWE check.

### Step 1. Offline, no spend

- **1a. Did the wrap-up change the pool?** Score the 8 plans from the plan-only checks in the PR #21 comment (fineract, juice-shop) against the frozen-baseline plans: label files assigned, files assigned, unassigned lines. Decides whether the development pool figures still hold for the large repositories.
  - **Done, 2026-11-28:** [results](../realvuln/results/2026-11-28-plan-pool/RESULTS.md). Re-planned fineract and juice-shop, 2 runs each, since the PR #21 plans were not kept. All 4 got a plan. Label files assigned moved 1–3 points on average, inside plan-to-plan spread. The pool figures hold for plans that exist.
- **1b. Matched-budget re-run, simulated.** From the three frozen replicates, add replicate B's findings for a subset of files costing 0.25× of replicate A, chosen at random and by a ledger rule. Compare with pilot 1's measured +2.8 to +3.3 points. Decides whether the pass beats a partial re-run at equal spend on development data. Commit the script, including the pair counts in problems 1 and 7.
  - **Done, 2026-11-28:** [results](../realvuln/results/2026-11-28-partial-rerun/RESULTS.md). A random partial re-run is 0.4–0.5 points behind the pass at equal spend, and ranked ones match or beat it. The stop rule applies.

### Step 2. Cheap decision probes on development data, about $2-3 plus a stronger model's tokens

Run both probes before spending $36 on Step 4 or $100-150 on Step 5, because either result can change what binary and method get frozen.

- **2a. Recognition probe (~$1 plus stronger-reader tokens).** The miss audit marks 17 sampled misses as locally solvable: the worker read the vulnerable code and reported nothing. Replay the shard that read each one, three times with the same model and once with a stronger reader, with matched shards that hold no label as controls.
  - Decides whether read-and-unflagged misses persist under a different reader, as they do under re-running, and whether to pivot effort from pass-2 coverage to routed re-reading before running Step 4.
  - Needs a script that replays one saved shard prompt. A stronger model through the `cc` harness reports tokens, not dollars.
  - **Done, 2026-11-29:** [results](../realvuln/results/2026-11-29-recognition-probe/RESULTS.md), $0.65 of DeepSeek plus Claude readers on the Max plan. The shard prompts were not kept, so each label's file was rebuilt as a one-file shard. On the same shards, DeepSeek hit 35% of the 17 per run and Fable 5.2 at high effort 55%: better on 5 labels and worse on none (p = 0.06). 5 of 17 were missed by every reader.
    - **Corrected the same day.** The first reading used Sonnet 5.5 through `claude -p` with no effort level, which answers without thinking, and concluded that a stronger reader buys precision, not recall. That was wrong. Sonnet hits 35% at high effort too; the model is what matters.
    - **The stop rule is met:** Fable hit 11 of the 17 at least once. Step 4 was already skipped. Whether to build ledger-routed re-reading by a stronger reader is open again, and needs a decision.
    - 17 labels is a small sample, chosen because DeepSeek missed them. A larger probe would settle the size of the gap.
- **2b. MAP token-efficiency A/B (~$0.50-2).** Reuse saved rep-1 plans on fast development repositories to measure token, cost, wall-time, strict recall, and precision deltas from reducing per-shard MAP waste: deterministic test/vendored-asset exclusion, pre-inlining assigned shard code on Turn 1, and replacing MAP's two generic completion continuations with a tighter turn cap plus a 1-turn no-tools wrap-up.
  - Decides whether to lock a leaner MAP path into the single test binary before the held-out evaluation. CLAIM.md is already amended (Step 3), so adopting the leaner path means updating its binary and baseline-settings lines before Step 5.
  - **Done, 2026-11-29:** [results](../realvuln/results/2026-11-29-map-efficiency-ab/RESULTS.md), $9.38. The three options, run together on shopizer, juice-shop, djangoat and dvws-node (2 replicates per arm), cut spend 23% and shopizer's wall time from 66 to 28 minutes. Mean strict recall fell 0.022; djangoat fell 0.106, outside its replicate spread. By the stop rule the bundle stays out of the held-out binary.
    - Test exclusion never touched a label, and the MAP wrap-up carries the saving: long shards cost 31–40% less.
    - Inlining made short shards 8–33% dearer.
    - A wrap-up-and-exclusion arm without inlining is the one option left worth testing (about $4 on the same plans).

### Before Step 5

Step 3 is done and Step 4 is skipped. Preliminary held-out results are due Friday 2026-12-04, so the run starts by Tuesday.

**Done, 2026-11-29:**

- **The MAP path is the default loop.** The wrap-up-and-exclusion arm is not run before the test.
  - Two replicates cannot show that a recall change is zero: one repository's three baseline replicates span 0.17 to 0.31.
  - The saving is against this reproduction's own loop, so it is a development result either way.
- **CLAIM.md is amended a second time.** Either rule decides H1 at a corrected level, and the interval is Student's t.
  - With 8 repositories the percentile bootstrap is too narrow: with no true effect it passes about 6% of the time for one rule and about 7.5% for either of two, against at most 2.5% for the t interval.
  - At the development effects the amended test passes over 99% of the time, and 65–70% at half of them.
- **The analysis is frozen.** [`heldout.py`](heldout.py) `analyze` reproduces the additivity analysis cell for cell on the development results.
- **The cost is estimated** at about $146, and $60 to $266 across the development range. The manifest's Map formula ran low on the development Java repositories.
- **The commands are in [HELDOUT.md](HELDOUT.md).** The baseline is staged: one replicate of every repository first, to measure the cost.
- **`pass2-prereg.json`** names the held-out arm, both rules and the pass's flags.
- **The runbook is rehearsed.** HELDOUT.md steps 2 to 6 ran end to end on juice-shop for $2.67: [results](../realvuln/results/2026-11-29-heldout-rehearsal/RESULTS.md).
  - The cap stops new shards, not a running one: 1 of 6 cells spent 1.9 times a $0.09 cap on one shard. CLAIM.md now says so.
  - Replicates took 26 to 44 minutes, and one needed all 3 attempts.
- **The no-spend preflight passed** on all 16 held-out repositories, in a separate directory:
  - each matches RealVuln's pinned commit and exports with no answer-bearing path;
  - the scorer runs on each, and its label counts match the manifest's;
  - the scanner's inventory accepts each snapshot (run against a dead endpoint, so no model saw the code);
  - a pass with an empty file list finishes cleanly, checked on a rehearsal replicate.
- **The cost can be projected 15 minutes into a baseline stage.** `heldout.py project` prices it from the shards the plans queued. The runner has no dollar limit, and a plan decides the shard count.
- **Counting the lines the scanner treats as in scope gives the same estimate.** The 8 large repositories hold 3.4 million, against 2.0 million for the three development Java repositories, whose Map cost $7 to $14 a replicate.

**Left:**

1. **Freeze.** Merge the open pull requests, record the CI gate on that commit, build it in its own worktree and tag it.
2. **Approve the cost.**
3. **Run [HELDOUT.md](HELDOUT.md)** steps 2 to 6 on a computer that stays awake. A sleeping computer fails the attempts in flight, and a replicate has only 3.
4. **Have a person check** the [audit review sample](../realvuln/results/audit-review/REVIEW.md) and the [probe wrong-CWE](../realvuln/results/2026-11-29-recognition-probe/wrong-cwe-check.md) classifications before the write-up cites them. This does not block the run.
5. **VLoc.** CLAIM.md reports the VLoc held-out manifest descriptively. It is a separate, smaller run and decides nothing; do it after RealVuln.

**What to expect.** H1 can come out inconclusive even if the pass works where it has files to read. The held-out repositories also have fewer labels each (18 to 72), so one label moves a repository's recall by up to 5.6 points and the gains vary more than on development data: with a spread of 2.0 points instead of 1.3, the test passes 86% of the time at the development effects and 33% at half of them. Four of the 8 large repositories have 302 to 761 files; if their plans assign nearly every file, the pass has nothing to add there and the mean falls. `analyze` prints each repository's unassigned pool beside its gain, so the result reads either way.

### Step 3. Amend CLAIM.md, before any held-out run

- **Comparators at equal marginal spend.** At +0.25× of the first run, compare three arms on the same first pass:
  1. the ledger pass, ranked
  2. unassigned files in random order (the live form of H3)
  3. a re-Map of first-pass shards with the saved plan, under the same cap
- **Primary endpoint.** The paired per-repository difference in recall gain between arm 1 and each of arms 2 and 3, with a bootstrap interval over repositories. State the smallest difference the test can detect.
- **Additivity endpoint.** Recall of first run plus second run plus pass, against first run plus second run. This tests the claim the development data supports: the pass finds labels a re-run does not.
- **Large rule.** Amend CLAIM.md to match the frozen [`holdout.json`](../realvuln/holdout.json) threshold (at least 300 eligible source files, N = 8 large Java repositories, with `medium` and `small` reported by stratum). Shrinking the primary test to at least 1,000 files leaves only N = 4 repositories (`realvuln-broadleafcommerce`, `realvuln-halo`, `realvuln-jeecgboot`, `realvuln-ofbiz-framework`), making any paired test severely underpowered. Report the 4 repositories with at least 1,000 files alongside as a sensitivity breakdown.
- **One binary.** Baseline and every arm run on the same named commit, with the wrap-up (and any Step 2b efficiency options that pass the dev gate).
- **Metrics.** Strict recall stays primary and CWE-family recall is reported beside it. Location-only recall is a footnote. Precision is reported, not gated, until a sample of false positives is adjudicated.
- **Done, 2026-11-28:** [CLAIM.md](CLAIM.md) amended, with the [additivity analysis](../realvuln/results/2026-11-28-additivity/RESULTS.md). It departs from this list in three places:
  - Additivity is the primary endpoint, not the equal-spend difference. Step 1b put that difference at 0.4–0.5 points, too small for 8 repositories.
  - The equal-spend comparison is H2, against a partial third run simulated from the third baseline replicate. Arms 2 and 3 are not run live.
  - The large rule is the manifest's, with the 4 repositories of at least 1,000 files as a sensitivity breakdown.

### Step 4. Conditional pass-2 development runs, about $36

Run only if Step 1b does not retire the pass-2 efficiency claim and Step 2a does not pivot the method to routed re-reading.

On the 10 development replicates of [`pass2-prereg.json`](../realvuln/pass2-prereg.json), each arm capped at $12.54:

- **4a. Run `control_unmodified` twice.** No second-pass cell has been run twice, so the noise in net true positives is unknown. Every later gate is read against this.
- **4b. Run `plan_context`.** It costs and takes the same as the control.
- **Skip the 40-line arms for now.** They queue thousands of shards and are slow under small caps. Run them only if 4b shows a gain outside the noise from 4a.
- **Decision.** If `plan_context` beats the control by more than the 4a noise, freeze it. If not, freeze the control and stop recognition work inside the second pass.

Amend the pre-registration to this arm list before running.

### Step 5. Held-out test, roughly $100-150 (or less if Step 2b cuts MAP cost)

- Baseline, 3 replicates on the manifest ($15.16 of Map per replicate by the manifest's estimate under baseline MAP settings, plus planner and Reduce).
- The ledger pass on each replicate, under `keywords` and `smallest_first`, as the amended [CLAIM.md](CLAIM.md) freezes it. The equal-spend comparators (Step 3's arms 2 and 3) are not run live: CLAIM.md's H2 simulates a partial third run from the other replicates.
- The other replicates serve as the second run, as in the frozen baseline.
- Report the miss breakdown on the held-out set. This is the test of the secondary claim: do the shares repeat?

## Direction

Keep the ledger. Change what leads.

- **The second pass is real and bounded.** About 3 points on large repositories will not carry the work alone, and the held-out test of H1 as written is unlikely to be decisive.
- **Lead with stage-attributed loss accounting.** The ledger's main result so far is the finding: planner reliability (19% of misses), coverage (21%) and misses after the code is read (56%), with the last mostly persistent. Confirm the shares on held-out data.
- **Make the method a ledger-driven allocator for the marginal dollar.** Three actions: read unassigned files, re-Map assigned shards, plan again. Show it as recall against spend, compared with running again and with pooled single agents at equal spend. The second pass becomes one arm.
- **Fix the denominator alongside allocation.** At equal spend one MapReduce replicate ties pooled mini-swe-agent (0.377 against 0.372), while the union of three replicates reaches 0.514 against 0.396 for all pooled mini-swe-agent runs, ahead on all 8 repositories (mini-swe-agent's spend was lower on some repositories, so this needs a matched check). Reducing per-shard MAP waste (Step 2b) shifts the whole recall-versus-spend curve and buys budget inside the same spend for a second replicate or routed re-reading.
- **Recognition is the open question.** Step 2a says up front whether ledger-routed re-reading by a different reader is worth building.

## When to stop

- **Step 1b shows a partial re-run matches the pass at equal spend:** drop "more recall per dollar than running again" and keep only the additivity claim.
- **Step 2a shows a stronger reader recovers most of the 17:** move effort from pass-2 coverage to routed re-reading and skip Step 4.
- **Step 2b hurts strict recall or precision:** leave the MAP token-efficiency flags off and freeze the baseline MAP loop for Step 5; if it cuts spend materially with neutral or better recall, adopt it into the single test binary before Step 5.
- **Step 5 shows the pass does not beat random order:** the ledger's ranking is not a contribution. Report the pass as coverage expansion and the ledger as measurement.

## Where things stand, 2026-11-29

For anyone picking this up. The goal is results that beat this repository's reproduction of Cognition's Agentic MapReduce, the frozen baseline. Preliminary results are due Friday 2026-12-04.

### Decided

- **The held-out run goes ahead as [HELDOUT.md](HELDOUT.md) describes,** on the default Map loop.
- **The second-pass recognition options are not run.** `--expand-coverage-max-lines` and `--expand-coverage-plan-context` stay off, and Step 4 stays skipped.
- **The three Map efficiency options stay off** (Step 2b).

### Open decisions

1. **The most to spend on the held-out run.** The estimate is about $146, and $60 to $266 across the development range. Needed before HELDOUT.md step 3.
2. **Where it runs.** It needs 12 to 20 hours on a computer that stays awake.
3. **A larger recognition probe.** About 60 labels in place of 17, to size the stronger reader's gain. About $2 on Sail for the DeepSeek half, plus Claude tokens.
4. **Whether to test the two post-processing passes below.**

### What to expect from the pass

Not a sweeping win. Development data predicts about 2 to 3 recall points, and H1 may come out inconclusive (see Before Step 5). The pass is one result among several, not the headline.

### Candidate contributions

Lead with the accounting of where MapReduce loses labels, and stack one fix for each stage. Shares are of development misses, from the [frozen baseline](../realvuln/results/2026-11-23-frozen-baseline/RESULTS.md#where-mapreduce-loses-labels).

| Where the miss happens | Share | Fix | Status |
| --- | ---: | --- | --- |
| Read the code, reported nothing | 44% | Re-reading routed to a stronger reader | Open again after the Step 2a correction |
| Right place, wrong CWE | 22% | A relabelling pass over reported findings | Untested idea |
| The planner failed | 19% | Planner wrap-up | In the binary |
| Never read | 12% | The ledger pass | The held-out test |
| Reduce dropped it | 3% | – | – |
| False positives | – | A verify pass over reported findings | Untested idea |
| Cost | – | Map wrap-up | Development only |

- **Re-reading routed to a stronger reader.** On 17 labels DeepSeek read and missed, Fable 5.2 at high effort found 55% per run against 35% for a second DeepSeek read ([Step 2a](../realvuln/results/2026-11-29-recognition-probe/RESULTS.md)). This is the largest row, so it has the most upside. Three things are missing:
  - a larger probe, since 17 labels do not reach p = 0.05;
  - a routing rule. Sending every file to the strong reader is just a better Map model, which CLAIM.md does not claim. The ledger would have to choose the files;
  - cost in dollars. The Claude readers report tokens only.
- **Relabelling.** Re-read each reported finding and choose its CWE again.
  - Size: the wrong-CWE row is worth about 13 recall points. The [audit](../realvuln/results/cwe-audit/summary.json) calls 99 of its 234 pairs a different bug, which leaves at most about 8 points to recover. A guess at what a pass would get is 2 to 4.
  - Risk: it can look like fitting the benchmark's taxonomy. The rubric has to be generic, and the audit's policy is that CWE guidance belongs in the shared task for every arm.
  - The audit is model-made and not yet checked by a person.
- **Verifying.** Re-read each reported finding and reject the ones that do not hold up. Precision is 0.06 to 0.07 on the large Java repositories in the frozen baseline, and the pass added 15 to 17 false positives for each true one in pilot 1. No data yet on how many true findings a verifier would reject. Step 2a's control files do not measure precision; this needs findings a person has adjudicated.
- **Planner wrap-up.** If the two failed development replicates had planned like their siblings, mean recall would be about 2.2 points higher (fineract 0.083 to about 0.125, juice-shop 0.268 to about 0.40). That is arithmetic, not a controlled test. The held-out run will show how many plans fail with the wrap-up; plan-only runs of the earlier binary on the same repositories would give the comparison for about $1.
- **Both post-processing passes read findings that already exist.** They can be tested offline on the 22 development replicates for about $1, and then scored on the held-out replicates after the run, on the same runs with and without the pass. Each has to be frozen on development data before it touches held-out findings.

### Two things learned the hard way

- **Only paired comparisons are resolvable with 8 repositories.** One repository's three baseline replicates span 0.17 to 0.31 recall, so a comparison between different first runs needs far more replicates than a comparison on the same run with and without a change.
- **A Claude reader through the `cc` harness does not think unless given an effort level.** Before comparing readers, compare the work each did for a shard: tool calls, output tokens and seconds.
