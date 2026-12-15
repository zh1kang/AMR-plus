# Reduce repeats on the saved candidates

Date: 2026-12-13.
Live runs on the 16 held-out RealVuln repositories: 160 Reduce repeats, all kept.

Question: how much does the final score change when only Reduce runs again on fixed candidates, and can this change explain the gain of the feedback round over the baseline?

The design, the hypotheses and the wording of each outcome are in the [preregistration](../PREREGISTRATION.md), which was written and pushed before the first paid run.
Its section "Deviations" lists what changed during the runs.

## Answer

- **Spread.** Between the 5 repeats, the mean strict recall over the 16 repositories has an SD of 0.22 points on the baseline candidates (45.38% to 45.93%) and 0.20 points on the candidates with the follow-up findings (46.48% to 46.94%).
- **Gain.** With the repeats averaged in each repository, the candidates with the follow-up findings give +0.94 points of recall (95% interval -0.03 to +2.02; 8 repositories higher, 4 equal, 4 lower).
- **Class of the fixed wording.** The spread is at most half of the gain, but the interval of the gain is not above zero.
  This is the middle class: the spread and the gain are reported side by side, with no claim that one explains the other.
  The class is the same with the saved gain (+1.66 points) in the place of the new gain.
- **Saved single runs.** The saved baseline run (45.34%) is below all 5 repeats of its condition, and the saved feedback run (47.01%) is above all 5 repeats of its condition.
  The saved gain (+1.66 points) is larger than the gain between each of the 25 pairs of one repeat from each condition (+0.55 to +1.56 points, mean +0.94, SD 0.27).
  No pair has a gain at or below zero.
- **Labels.** 279 labels are matched in every repeat of the two conditions.
  8 labels that no repeat of condition 1 matches are matched in every repeat of condition 2, and 5 labels that some repeats of condition 1 match are matched in no repeat of condition 2.

Sentence for the paper, in the fixed wording of the middle class:

> When only Reduce runs again 5 times on the saved candidates, the 16-repository mean strict recall changes with an SD of 0.22 points between repeats, and the candidates with the follow-up findings give +0.94 points over the baseline candidates (95% interval -0.03 to +2.02); the saved single runs gave +1.66 points.

## Method

- **Candidates.** Condition 1 is the saved `map-findings.json` of the baseline run of each repository (first-pass findings).
  Condition 2 is the saved `map-findings.json` of the feedback run (first-pass and follow-up findings).
  The candidates of each repeat have the bytes of the saved file (160 of 160).
- **Reduce.** Each repeat resumes a copy of the saved final attempt, without its reducer records, with a feedback budget of zero.
  The binary reuses each saved worker record, starts no planner and no worker, and runs only the reducers.
  The two conditions use one command, one binary and one code path.
- **Settings.** `deepseek-ai/DeepSeek-V4.1-Flash-1017` through Sail, 65,536 output tokens, the scan settings of the held-out runs.
- **Scoring.** Strict recall under the rule `anchored` is the primary outcome; "scorer" is RealVuln as is.
  The repository is the unit, the repeats are averaged in each repository first, and an interval is a paired bootstrap over repositories with 10,000 resamples and seed 20261203.
- **Stage 2** is left out.
  This build has no Stage 2 code path, and the saved Stage 2 runs used a dedup-only Reduce, so their candidates are not defined under the common reducer without new code.

## Results

Recall, precision and F3 are in percent, under `anchored` unless a column says another.

| Condition | Repeat | Recall | Recall (scorer) | Precision | F3 | Matched labels | Unmatched findings per report |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 (first-pass candidates) | 1 | 45.85 | 46.63 | 24.85 | 39.77 | 18.50 | 141.00 |
| 1 (first-pass candidates) | 2 | 45.38 | 45.87 | 24.32 | 39.30 | 18.25 | 141.12 |
| 1 (first-pass candidates) | 3 | 45.89 | 46.38 | 24.56 | 39.70 | 18.44 | 141.25 |
| 1 (first-pass candidates) | 4 | 45.77 | 46.47 | 24.78 | 39.72 | 18.50 | 141.81 |
| 1 (first-pass candidates) | 5 | 45.93 | 46.33 | 24.92 | 39.83 | 18.44 | 140.44 |
| 1, mean and SD of the 5 repeats | | 45.76, 0.22 | | | | | |
| 2 (first-pass and follow-up candidates) | 1 | 46.48 | 46.97 | 22.32 | 39.71 | 18.94 | 146.25 |
| 2 (first-pass and follow-up candidates) | 2 | 46.84 | 47.33 | 22.18 | 39.93 | 19.00 | 147.06 |
| 2 (first-pass and follow-up candidates) | 3 | 46.74 | 47.23 | 22.23 | 39.87 | 18.88 | 145.69 |
| 2 (first-pass and follow-up candidates) | 4 | 46.94 | 47.35 | 22.30 | 40.05 | 19.06 | 146.19 |
| 2 (first-pass and follow-up candidates) | 5 | 46.50 | 47.21 | 22.40 | 39.75 | 18.81 | 145.94 |
| 2, mean and SD of the 5 repeats | | 46.70, 0.20 | | | | | |

Gain of condition 2 over condition 1, with the repeats averaged in each repository:

| Outcome | Condition 1 | Condition 2 | Gain | 95% interval | Won, tied, lost |
| --- | ---: | ---: | ---: | --- | --- |
| Recall | 45.76 | 46.70 | +0.94 | -0.03 to +2.02 | 8, 4, 4 |
| Recall (scorer) | 46.34 | 47.22 | +0.88 | -0.12 to +2.00 | 8, 4, 4 |
| Precision | 24.69 | 22.28 | -2.40 | -5.47 to -0.33 | 2, 0, 14 |
| F3 | 39.66 | 39.86 | +0.20 | -0.85 to +1.27 | 8, 0, 8 |
| Matched labels | 18.43 | 18.94 | +0.51 | +0.06 to +1.09 | 8, 4, 4 |
| Unmatched findings per report | 141.12 | 146.22 | +5.10 | +3.66 to +6.57 | 16, 0, 0 |

Place of the saved single runs:

| Saved single run | Recall | Repeats below | Repeats above | Inside the range of the repeats |
| --- | ---: | ---: | ---: | --- |
| 1 (first-pass candidates) | 45.34 | 0 | 5 | no |
| 2 (first-pass and follow-up candidates) | 47.01 | 5 | 0 | no |

The saved runs were made on 2026-12-02, and the repeats on 2026-12-13.
This experiment cannot tell if the place of the saved runs outside the range is a chance draw or a change of the endpoint between these dates.

Labels (695 in the 16 repositories):

| Condition | Matched in every repeat | In some repeats | In no repeat |
| --- | ---: | ---: | ---: |
| 1 (first-pass candidates) | 283 | 21 | 391 |
| 2 (first-pass and follow-up candidates) | 294 | 15 | 386 |

| Class in condition 1 -> class in condition 2 | Labels |
| --- | ---: |
| never -> never | 381 |
| never -> stable | 8 |
| never -> unstable | 2 |
| stable -> stable | 279 |
| stable -> unstable | 4 |
| unstable -> never | 5 |
| unstable -> stable | 7 |
| unstable -> unstable | 9 |

The table for each repository, with the SD and the range of its 5 repeats, is in [`reduce_repeats.md`](reduce_repeats.md).
8 repositories of condition 1 and 6 of condition 2 have the same recall in all 5 repeats.
The largest SD of one repository is 3.78 points (`realvuln-securityshepherd`, condition 1).

## Runs, attempts and exclusions

- 160 of 160 repeats have a report and pass the three checks: the candidates have the bytes of the saved file, 0 tokens are in records other than reducer records, and each reported finding is a saved candidate with only the severity changed.
- No repeat is excluded, and no repeat is missing.
- 187 attempts made the 160 repeats, and each one is a line of [`reduce_repeats_attempts.jsonl`](reduce_repeats_attempts.jsonl).

| Attempts | Condition 1 | Condition 2 |
| --- | ---: | ---: |
| Finished, report complete | 75 | 75 |
| Finished, report incomplete for the unresolved first-pass shards of the saved run only (`realvuln-jeecgboot`) | 5 | 5 |
| Finished, a reducer group without a decision; the next attempt resumed it | 7 | 12 |
| Stopped with the run command by the 2-hour limit of the session tool; a new attempt started from the seed | 4 | 4 |

- The 10 repeats of `realvuln-jeecgboot` have the status "incomplete" with the cause "unresolved_shards", because the saved first pass has shards without an answer.
  The saved runs of that repository have the same status, and these repeats count, as the preregistration states.
- The sensitivity analysis without repeats that are incomplete for a cause of their own leaves out 0 repeats and gives the same gain.
- Pilot: repeat 1 of `realvuln-dvna` and `realvuln-vulnerable-node` in the two conditions (4 repeats, $0.045 billed).
  They are repeat 1 of the experiment, and no score was read before the main runs.

## Limits

- A candidate has the field `shard_id`, which is `refine-NNNN` for a follow-up candidate (174 of the 4,664 candidates of condition 2).
  So the reducer input of condition 2 shows which candidates came from the follow-up round, in this experiment as in the saved runs.
  The input has no other name of an arm, no label and no score.
- On `realvuln-jeecgboot`, condition 1 has 799 candidates and condition 2 has 809: the saved feedback run did not have 2 first-pass candidates that the saved baseline run had, and it has 12 follow-up candidates.
  Two saved first-pass records of that repository had no checkpoint, and the seed gives them the checkpoint that their own fields state, so that the candidates of condition 1 are the 799 saved ones.
- The request has no sampling setting, so the variation between repeats is the variation of the endpoint at its default.
- The experiment ran at the same time as the ledger experiment, with the same key.

## Spend

$9.84 at the billed `asap` prices ($7.26 at the recorded `balanced` prices), from the token counts of the records of all 187 attempts.
The ceiling was $75.
For 123 of the 160 repeats the cost is a lower bound, because one request or more was sent again after a transient error and the record holds only the answered request.

## Integrity

[`access_audit.md`](access_audit.md): 15,282 paid records in 187 attempts, all reducer records, with 0 tool calls, 0 file reads and 0 text matches for benchmark answers, run files or the home folder.
The runner reads no label and computes no score.
The only endpoint in the settings is `https://api.sailresearch.com/v1`.

## Commands

The runs used the binary of commit `6c32deadcbb66bfdba6ac387e85d729e03bbc170` (sha256 `96430fd8f0633efe7735040d963e4034c88891b1541985a1db62103835ba2222`) and the runner of commit `80a55efd23aea4fdef205421d80322646c3b679a`.

```bash
cd evals/realvuln
python reduce_repeats.py copy --parent $SAVED/amr --out $RUNS/heldout/amr
python reduce_repeats.py copy --parent $SAVED/amr-fb --out $RUNS/heldout/amr-fb
python reduce_repeats.py run --parent $RUNS/heldout/amr    --work $RUNS/a/amr    --agent $DEPS/bin/amr-6c32dea --repetitions 5
python reduce_repeats.py run --parent $RUNS/heldout/amr-fb --work $RUNS/a/amr-fb --agent $DEPS/bin/amr-6c32dea --repetitions 5
python3 analysis/feedback_mechanism.py reduce-repeats --realvuln $REALVULN --first $RUNS/a/amr --second $RUNS/a/amr-fb \
  --saved-first $RUNS/heldout/amr --saved-second $RUNS/heldout/amr-fb --out results/feedback-mechanism/reduce-repeats
python3 analysis/access_audit.py --out results/feedback-mechanism/reduce-repeats $RUNS/a/amr $RUNS/a/amr-fb
python3 analysis/pack_runs.py --root $RUNS --out results/records/feedback-mechanism-reduce-repeats-amr.tar.gz $RUNS/a/amr
python3 analysis/pack_runs.py --root $RUNS --out results/records/feedback-mechanism-reduce-repeats-amr-fb.tar.gz $RUNS/a/amr-fb
```

The analysis ran with Python 3.13.

## Files

| File | Content |
| --- | --- |
| [`reduce_repeats.md`](reduce_repeats.md), [`reduce_repeats.json`](reduce_repeats.json) | all tables, and each number with the matched labels of each repeat |
| [`reduce_repeats_runs.jsonl`](reduce_repeats_runs.jsonl) | one line for each repeat: status, attempts, checks, cost and scores |
| [`reduce_repeats_attempts.jsonl`](reduce_repeats_attempts.jsonl) | one line for each attempt, finished or stopped |
| [`access_audit.md`](access_audit.md), [`access_audit.json`](access_audit.json) | the audit of the records |
| [`reduce_inputs.md`](reduce_inputs.md), [`reduce_inputs.json`](reduce_inputs.json) | the check of the archive before the runs: the reducer requests of a dry run of all 32 repeats against the saved runs, with no model call |
| [`../../records/`](../../records) `feedback-mechanism-reduce-repeats-amr.tar.gz`, `feedback-mechanism-reduce-repeats-amr-fb.tar.gz` | the work directories of the two conditions with every attempt and each reducer record, without the files that an attempt copied |
| [`../../records/`](../../records) `feedback-mechanism-reduce-repeats-logs.tar.gz` | the logs of the run commands |
