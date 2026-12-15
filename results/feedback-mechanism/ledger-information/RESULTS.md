# Ledger information at the same budget target

Date: 2026-12-13.
Live runs on the 16 held-out RealVuln repositories: 160 feedback runs on the saved first passes, all kept.

Question: does the feedback round gain from the information of the first pass (the ledger), or from a second round of work as such?

The design, the hypotheses, the two prompts with their difference and the wording of each outcome are in the [preregistration](../PREREGISTRATION.md), which was written and pushed before the first paid run.
Its section "Deviations" lists what changed during the runs.

## Answer

- **Positive control: passed.** The fresh runs of the standard round (L) have 46.87% mean strict recall, +1.53 points over the saved first pass (95% interval +0.56 to +2.58).
  The saved feedback run had +1.66 points.
- **Primary outcome.** L minus N is +0.48 points of mean strict recall (95% interval -0.24 to +1.24; 8 repositories higher, 3 equal, 5 lower).
  The interval includes zero.
- **What the experiment can detect.** The standard error of L minus N is 0.39 points, so 16 repositories with 5 repetitions find a difference of 1.16 points with 80% power.
  A smaller effect of the ledger is not excluded.
- **Budget.** The two arms have the same cap, and their spend is near: $0.150 (L) and $0.144 (N) for the planner and the workers of one run, a difference of +$0.006 (interval -$0.019 to +$0.032).
  The two arms used 19% of the summed cap.
- **The ledger changes the aim of the round.** With the ledger, 4.4 start files of a run are files that the first pass never read, against 1.0 without it.
  With the ledger, 3.9 follow-up candidates of a run are near a first-pass candidate, against 9.4 without it.
- **The secondary outcomes point the same way as the primary one, and each interval includes zero.** Candidate recall before Reduce: +0.55 points (-0.07 to +1.19).
  Labels newly matched by follow-up candidates: 0.53 (L) and 0.33 (N) for each run, +0.20 (-0.05 to +0.48).
  F3: -0.05 points (-0.70 to +0.59).

Sentence for the paper, in the fixed wording for an interval that includes zero:

> This experiment does not detect an effect of the ledger information, and the gain belongs to the round as a whole: at the same budget target, the round with the ledger has +0.48 points of mean strict recall over the round without it (95% interval -0.24 to +1.24), and 16 repositories with 5 repetitions can detect a difference of 1.16 points with 80% power.

## Method

- **First passes.** The two arms run on a copy of the 16 saved first passes of the baseline, with the saved plan and the saved Map results.
  No first-pass worker runs (0 first-pass shards in 160 runs).
- **L (ledger).** The standard feedback round, as `refine_arm.py run` makes it with the flags of the saved `mapreduce-fb` arm.
- **N (no ledger).** The same round with `--no-ledger`.
  The planner gets the task, the same tools, turn limit, model, investigation limit (6) and budget, and no ledger text.
  A follow-up worker gets the question, the property and the start files, and no first-pass finding of those files.
  All other things are the same: worker settings, budget cap, Reduce over the union of the first-pass and follow-up candidates.
- **Budget target.** The cap of the planner and the workers together is 0.20 times the recorded cost of the first pass of the repository.
- **Repetitions.** 5 for each arm and repository, each in its own work directory.
  Repetition K of L and repetition K of N start together and run at the same time, with the same key, endpoint and binary.
  L starts first for odd K and N starts first for even K.
- **Settings.** `deepseek-ai/DeepSeek-V4.1-Flash-1017` through Sail, 65,536 output tokens, the scan settings of the held-out runs.
- **Scoring.** Strict recall of the final report under the rule `anchored` is the primary outcome; "scorer" is RealVuln as is.
  The repository is the unit, the repetitions are averaged in each repository first, and an interval is a paired bootstrap over repositories with 10,000 resamples and seed 20261203.

| Pair | Start (UTC) | End (UTC) | First arm |
| --- | --- | --- | --- |
| 1 | 04:02 (pilot of 2 repositories at 03:51) | 08:32 | L |
| 2 | 06:02 | 12:24 | N |
| 3 | 08:32 | 13:20 | L |
| 4 | 12:24 | 17:23 | N |
| 5 | 13:20 | 18:19 | L |

## Results

Recall, precision and F3 are in percent, under `anchored` unless a row says another.
A count is the mean for one run.

| Outcome | L | N | L minus N | 95% interval | Won, tied, lost |
| --- | ---: | ---: | ---: | --- | --- |
| Recall (primary) | 46.87 | 46.40 | +0.48 | -0.24 to +1.24 | 8, 3, 5 |
| Recall (scorer) | 47.34 | 46.98 | +0.36 | -0.43 to +1.15 | 7, 4, 5 |
| F3 | 39.96 | 40.02 | -0.05 | -0.70 to +0.59 | 8, 0, 8 |
| Precision | 22.58 | 24.05 | -1.47 | -2.75 to -0.47 | 3, 0, 13 |
| Matched labels | 18.95 | 18.71 | +0.24 | -0.04 to +0.53 | 8, 3, 5 |
| Unmatched findings per report | 146.41 | 142.95 | +3.46 | +2.28 to +4.48 | 15, 0, 1 |
| Candidate recall before Reduce | 46.64 | 46.09 | +0.55 | -0.07 to +1.19 | 9, 2, 5 |
| Candidate recall before Reduce (scorer) | 50.67 | 50.16 | +0.51 | -0.06 to +1.10 | 8, 5, 3 |
| Labels newly matched by follow-up candidates | 0.53 | 0.33 | +0.20 | -0.05 to +0.48 | 8, 4, 4 |
| Labels newly matched by follow-up candidates (scorer) | 0.54 | 0.38 | +0.16 | -0.09 to +0.44 | 8, 4, 4 |
| Labels in the report that no first-pass candidate matched | 1.03 | 0.84 | +0.19 | -0.09 to +0.46 | 8, 3, 5 |

The report with the ledger has 3.5 more unmatched findings and a lower precision; these two intervals exclude zero.

Each repetition, mean over the 16 repositories:

| Repetition | L recall | N recall | L minus N | L candidate recall | N candidate recall |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 47.81 | 46.24 | +1.57 | 47.46 | 45.82 |
| 2 | 46.84 | 46.36 | +0.48 | 46.50 | 45.95 |
| 3 | 47.20 | 46.52 | +0.68 | 46.70 | 46.62 |
| 4 | 46.70 | 46.16 | +0.54 | 46.91 | 45.88 |
| 5 | 45.81 | 46.70 | -0.89 | 45.62 | 46.17 |

Each repository, mean and SD of the 5 repetitions:

| Repository | L recall | SD | N recall | SD | L minus N |
| --- | ---: | ---: | ---: | ---: | ---: |
| realvuln-broadleafcommerce | 13.18 | 2.49 | 14.55 | 4.43 | -1.36 |
| realvuln-dvna | 82.35 | 0.00 | 83.53 | 2.63 | -1.18 |
| realvuln-halo | 11.11 | 0.00 | 11.11 | 0.00 | +0.00 |
| realvuln-jeecgboot | 30.83 | 1.16 | 30.28 | 0.62 | +0.56 |
| realvuln-lamp-cloud | 30.18 | 1.47 | 30.18 | 1.92 | +0.00 |
| realvuln-mall | 38.72 | 2.33 | 37.02 | 1.17 | +1.70 |
| realvuln-ofbiz-framework | 3.92 | 0.00 | 3.92 | 0.00 | +0.00 |
| realvuln-pygoat | 73.08 | 2.40 | 71.79 | 0.91 | +1.28 |
| realvuln-securityshepherd | 53.79 | 1.89 | 51.03 | 1.54 | +2.76 |
| realvuln-vulnerable-node | 56.19 | 2.13 | 57.14 | 0.00 | -0.95 |
| realvuln-webgoat | 29.82 | 0.00 | 30.88 | 1.57 | -1.05 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 82.07 | 2.89 | 79.31 | 0.00 | +2.76 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 73.75 | 1.71 | 72.50 | 1.40 | +1.25 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 67.20 | 1.79 | 68.80 | 1.79 | -1.60 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 35.14 | 1.66 | 34.86 | 1.13 | +0.27 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 68.64 | 1.90 | 65.45 | 1.02 | +3.18 |

## Positive control

| Comparison with the saved first pass (45.34%) | Recall | Gain | 95% interval | Won, tied, lost |
| --- | ---: | ---: | --- | --- |
| L, 5 fresh repetitions | 46.87 | +1.53 | +0.56 to +2.58 | 10, 3, 3 |
| N, 5 fresh repetitions (context) | 46.40 | +1.06 | +0.39 to +1.71 | 9, 5, 2 |
| Saved feedback run, one run (context) | 47.01 | +1.66 | +0.59 to +2.85 | 8, 7, 1 |

The control passes by its rule: the gain of L is at least +0.8 points and its interval is above zero.
These comparisons use a saved number, so they are context and not the main result.

Context from the [Reduce repeats](../reduce-repeats/RESULTS.md), not preregistered:

- The saved first-pass report (45.34%) is below all 5 fresh Reduce repeats on the same candidates (mean 45.76%).
  Against that mean, the recall of L is +1.11 points and the recall of N is +0.64 points.
- The Reduce repeats on the saved candidates of the feedback run have 46.70%, and the fresh L runs have 46.87%.
- No interval is given for these differences: the Reduce repeats used the binary of another commit, and the comparison was not planned.

## Matched-budget check

Mean for one run; the interval is for L minus N over the repositories.

| Measure | L | N | L minus N | 95% interval |
| --- | ---: | ---: | ---: | --- |
| Cap of the planner and the workers, recorded prices | $0.594 | $0.594 | 0 | |
| Spend of the planner and the workers, recorded prices | $0.116 | $0.111 | +$0.004 | -$0.015 to +$0.024 |
| Spend of the planner and the workers, billed prices | $0.150 | $0.144 | +$0.006 | -$0.019 to +$0.032 |
| Spend of the planner, billed | $0.015 | $0.013 | +$0.003 | +$0.001 to +$0.005 |
| Spend of the workers, billed | $0.135 | $0.131 | +$0.004 | -$0.021 to +$0.030 |
| Spend of Reduce, billed | $0.075 | $0.066 | +$0.009 | -$0.003 to +$0.024 |
| Investigations asked | 5.71 | 5.98 | -0.26 | -0.45 to -0.09 |
| Investigations dispatched | 4.74 | 5.15 | -0.41 | -0.91 to +0.13 |
| Investigations skipped | 0.15 | 0.09 | +0.06 | +0.00 to +0.19 |
| Planner turns | 15.85 | 13.50 | +2.35 | +1.38 to +3.38 |
| Worker turns | 136.66 | 135.00 | +1.66 | -11.61 to +16.20 |
| Planner tool calls | 34.50 | 26.36 | +8.14 | +3.66 to +13.71 |
| Worker tool calls | 247.76 | 240.38 | +7.39 | -16.58 to +35.43 |
| Files read by the planner | 19.05 | 14.43 | +4.63 | +1.26 to +8.75 |
| Files read by the workers | 59.74 | 56.30 | +3.44 | -2.83 to +10.66 |

- The spend of the workers, which is 90% of the spend of the round, does not differ between the arms.
- The planner with the ledger uses more turns, tool calls and file reads, and its spend is $0.003 higher for each run.
  It gave more than one answer in 18 of 80 runs, against 6 of 80 runs without the ledger.
- The planner with the ledger asks for 6 investigations in 67 of 80 runs, and the planner without it in 79 of 80 runs.
- The cap stopped the dispatch of investigations in 24 runs of L and 17 runs of N, all on the 8 repositories with a cap of $0.009 to $0.123.
- Over all 80 runs of an arm, the planner and the workers cost $12.00 (L) and $11.51 (N) at billed prices, for a summed cap of $47.56 at recorded prices.

## Aim of the investigations

Mean for one run; the interval is for L minus N over the repositories.

| Measure | L | N | L minus N | 95% interval |
| --- | ---: | ---: | ---: | --- |
| Start files | 25.49 | 25.91 | -0.43 | -2.08 to +1.25 |
| Start files that the first pass never read | 4.44 | 0.95 | +3.49 | +1.86 to +5.38 |
| Start files with a first-pass candidate | 10.35 | 15.21 | -4.86 | -6.49 to -3.18 |
| Investigations with a first-pass candidate in a start file | 4.51 | 5.65 | -1.14 | -1.61 to -0.68 |
| First-pass candidates in the start files | 59.69 | 105.91 | -46.23 | -70.48 to -24.99 |
| Follow-up candidates | 10.46 | 12.48 | -2.01 | -4.23 to +0.21 |
| Follow-up candidates near a first-pass candidate | 3.85 | 9.36 | -5.51 | -8.38 to -2.84 |

The ledger moves the round away from the code that the first pass reported on, and toward files that it did not read.
Without the ledger, 75% of the follow-up candidates are near a first-pass candidate; with it, 37%.
This experiment does not show that this change of aim gives a higher recall of the final report.

## Runs, attempts and exclusions

- 160 of 160 runs have a record with a report and a feedback summary, and no run made a first-pass shard.
- No run is excluded, and no run is missing.
- 198 attempts made the 160 runs, and each one is a line of [`ledger_information_attempts.jsonl`](ledger_information_attempts.jsonl).

| Attempts | L | N |
| --- | ---: | ---: |
| Finished, report complete | 75 | 75 |
| Finished, report incomplete for the unresolved first-pass shards of the saved run only (`realvuln-jeecgboot`) | 5 | 5 |
| Finished, a follow-up investigation failed; the next attempt resumed the round | 13 | 8 |
| Finished, a reducer group without a decision; the next attempt resumed it | 5 | 4 |
| Stopped with the run command by the 2-hour limit of the session tool; a new attempt started from the saved first pass | 4 | 4 |

- The 10 runs of `realvuln-jeecgboot` have the status "incomplete" with the cause "unresolved_shards", as the saved runs of that repository.
  These runs count, as the preregistration states.
- The sensitivity analysis without runs that are incomplete for a cause of their own leaves out 0 runs and gives the same difference.
- In the final record of each run, no investigation has the state "failed".
- Pilot: repetition 1 of `realvuln-dvna` and `realvuln-vulnerable-node` in the two arms (4 runs, $0.105 billed).
  They are repetition 1 of the experiment.
  The pilot showed that the runs complete, that the planner without the ledger gives valid plans and that no first-pass shard runs.
  No score was read before the end of all runs.

## Limits

- **3 runs of L have no follow-up candidate, and their report is the saved first-pass report.**
  In repetition 5 of `vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf`, the planner gave no valid plan in its 2 answers.
  In repetitions 2 and 3 of `realvuln-dvna`, the workers gave no candidate.
  With the candidates of the saved first pass and no other, the binary reuses the saved reducer decisions (64 reducer records), so these 3 runs did not make a fresh Reduce.
  This is the standard round, and the runs count for L.
  No run of N has this state.
- **The two arms differ in more than the planner prompt.** Arm N also removes the first-pass findings from the worker prompts, as planned.
  The experiment cannot tell the effect of the ledger on the planner from its effect on the workers.
- **Reduce varies.** The [Reduce repeats](../reduce-repeats/RESULTS.md) show an SD of 0.2 points between repeats of the 16-repository mean with fixed candidates.
  The 5 repetitions of an arm here show an SD of 0.73 points (L) and 0.22 points (N).
- **Spend is near, not equal.** The claim is "the same budget target".
- **One first pass for each repository.** The result is for these 16 saved first passes.
- The request has no sampling setting, so the variation between repetitions is the variation of the endpoint at its default.
- The Reduce repeats ran at the same time as pairs 1, 2 and 3, with the same key.
  The endpoint was slower from about 06:00 UTC; the two arms of a pair ran at the same time.

## Spend

$34.84 at the billed `asap` prices ($26.49 at the recorded `balanced` prices), from the token counts of the records of all 198 attempts.
The ceiling was $100.
For 132 of the 160 runs the cost is a lower bound, because one request or more was sent again after a transient error and the record holds only the answered request.

## Integrity

- [`access_audit.md`](access_audit.md): 17,912 paid records in 198 attempts.
  The planners and the follow-up workers called only `FileRead`, `Grep` and `Glob`; the reducers have no tool call.
- 1 follow-up worker record (arm N, `realvuln-halo`, repetition 4) has 2 read paths with `..`.
  The audit does not follow `..`, so it lists them.
  The two paths end inside the snapshot, and the tool answered each of them with an error.
- 38 records have a text match for the home folder (`/users/`, `/home/`) and 2 for `.secrets`.
  Each one is repository content: a URL path such as `/api/users/:id`, a Java package named `users`, a path in a configuration file of the repository, or the variable `process.env.SECRETS_MANAGER_URL`.
  No record has a text match for the benchmark answers.
- The planner prompt of each attempt of N has no ledger text, and the configuration of each attempt of N records `no_ledger: true`.
- The test `golden_refine` rebuilds the ledger, the planner prompt and the reuse keys of every feedback attempt of the 10 work directories with this build, and it passes for each one.
  A reuse key of a worker contains its prompt, so the worker prompts of N are the ones without first-pass findings.
- `refine_arm.py` scores a run after its scan has ended; the binary gets only the snapshot path.
- The only endpoint in the settings is `https://api.sailresearch.com/v1`.

## Commands

The runs used the binary of commit `80a55efd23aea4fdef205421d80322646c3b679a` (sha256 `0f8172649930c845294360e5ce58022d60c8d319fd66f25fe2fcf742b6ecd92d`) and the runner of the same commit.
K is the repetition, 1 to 5.

```bash
cd evals/realvuln
python refine_arm.py run --realvuln $REALVULN --parent $RUNS/heldout/amr --work $RUNS/b/L-K --agent $DEPS/bin/amr-80a55ef --retries 2
python refine_arm.py run --realvuln $REALVULN --parent $RUNS/heldout/amr --work $RUNS/b/N-K --agent $DEPS/bin/amr-80a55ef --retries 2 \
  --no-ledger --arm-name mapreduce-fb-no-ledger
python3 analysis/feedback_mechanism.py ledger --realvuln $REALVULN \
  --ledger $RUNS/b/L-1 $RUNS/b/L-2 $RUNS/b/L-3 $RUNS/b/L-4 $RUNS/b/L-5 \
  --no-ledger $RUNS/b/N-1 $RUNS/b/N-2 $RUNS/b/N-3 $RUNS/b/N-4 $RUNS/b/N-5 \
  --first-pass $RUNS/heldout/amr --saved-feedback $RUNS/heldout/amr-fb --out results/feedback-mechanism/ledger-information
python3 analysis/access_audit.py --out results/feedback-mechanism/ledger-information $RUNS/b/L-1 ... $RUNS/b/N-5
python3 analysis/pack_runs.py --root $RUNS --out results/records/feedback-mechanism-ledger-information-L-K.tar.gz $RUNS/b/L-K
AMR_HELDOUT_DIR=$RUNS/b/L-K cargo +1.97 test --release --test golden_refine every_saved -- --ignored
```

The analysis ran with Python 3.13 and the script of commit `cb0f124`.

## Files

| File | Content |
| --- | --- |
| [`ledger_information.md`](ledger_information.md), [`ledger_information.json`](ledger_information.json) | all tables, and each number with the matched labels of each run |
| [`ledger_information_runs.jsonl`](ledger_information_runs.jsonl) | one line for each run: status, attempts, scores, new labels, investigations and budget for each role |
| [`ledger_information_attempts.jsonl`](ledger_information_attempts.jsonl) | one line for each attempt, finished or stopped |
| [`access_audit.md`](access_audit.md), [`access_audit.json`](access_audit.json) | the audit of the records, with the text around each match |
| [`../prompts/`](../prompts) | the planner and worker prompts of the two arms and their differences, frozen before the runs |
| [`../../records/`](../../records) `feedback-mechanism-ledger-information-L-1.tar.gz` to `-N-5.tar.gz` | the 10 work directories with every attempt and each paid record, without the files that an attempt copied |
| [`../../records/`](../../records) `feedback-mechanism-ledger-information-logs.tar.gz` | the logs of the run commands and of the `golden_refine` checks |
