# Test 1: replicates and specialists of a cheap reader, on unseen cases

2026-11-30. 17 `test_a` repositories, 25 needles. Nothing billed: the reader is Claude Haiku 5.5 on the subscription ($10.74 at list), the judge Sonnet 5.5.

**The design was written down and committed before any of these runs existed** (the development log, "Test 1", commit `eb564c4`, 03:09). I read counts, not rows.

## Summary

- **One Haiku pass flags 7 of 17 primary needles (41%). Three passes flag 8 (47%). Three specialist passes flag 9 (53%).**
- **The prediction was too high.** From the development cases I predicted about 50% for one pass and about 70% for three.
- **Neither written-down comparison shows a difference.** Three passes against one: better in 1 repository, worse in none. Specialists against three passes: better in 1, worse in none.
- **The readers reach the right lines far more often than they describe the flaw.** With three passes a finding sits within 10 lines of the fix in 14 of 17 repositories; a judged match is there in 8.
- **This is below what Cognition reports** (72%) and below what the development cases suggested.

## What was run

- **Repositories:** the 17 `test_a` repositories with a first-pass plan. The other 20 were never started.
- **Shards:** the shards replicate 1's plan queued for the needles' files: 176 shards in 16 repositories. In one repository the plan matched none of the needle's files; that needle has no shard and counts as a miss.
- **Reader:** Haiku 5.5, `cc` harness, effort `high`, frozen task and settings. Four plain replicates; one pass each as an access-control, a data-flow and a logic specialist.
- **Judge:** Sonnet 5.5, rubric `dce0b99b2285`, on Map findings.

## Results

| Configuration | Passes | Primary needles, of 17 | Also counting `other_anchor` | All needles, averaged by repository | Line hit, primary | List price per repository, needle shards |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DeepSeek first pass, stopped (a floor) | 1 | 4 (24%; 6–47%) | 5 | 21% | 6 | – |
| Haiku x1 | 1 | 7 (41%; 18–65%) | 8 | 44% | 10 | $0.08 |
| Haiku x2 | 2 | 7 (41%) | 8 | 45% | 11 | $0.16 |
| Haiku x3 | 3 | 8 (47%; 24–71%) | 9 | 51% | 14 | $0.24 |
| Haiku x4 | 4 | 8 (47%) | 9 | 51% | 14 | $0.31 |
| Three specialists | 3 | 9 (53%; 29–76%) | 11 | 51% | 14 | $0.32 |
| Haiku x1 + three specialists | 4 | 9 (53%; 29–76%) | 11 | 54% | 14 | $0.40 |

Intervals are 95% bootstrap intervals over repositories.

**Single passes.** Plain: 7, 6, 7, 7. Specialists: access control 4, data flow 7, logic 7.

**The two comparisons written down, paired by repository:**

| Comparison | Primary needles | Better / worse | Sign test | All needles, difference |
| --- | --- | --- | ---: | --- |
| Three passes against one | 7 → 8 | 1 / 0 | p = 1.0 | +7 points (0 to +20) |
| Three specialists against three passes | 8 → 9 | 1 / 0 | p = 1.0 | 0 points (−9 to +9) |

**Predictions against outcomes.**

| | Predicted from `dev` | On `test_a` |
| --- | ---: | ---: |
| One pass | about 50% | 41% |
| Three passes | about 70% | 47% |
| Specialists against three passes | about equal | 53% against 47% |

## Beside the test, not written down in advance

- **DeepSeek's stopped first pass pooled with Haiku x1 and the three specialists** (five passes, two models): 10 of 17 primary needles (59%; 35–82%), 12 counting `other_anchor`.
- **Haiku x1 against the stopped DeepSeek pass:** better in 4 repositories, worse in 1 (sign test p = 0.38). The DeepSeek figure is a floor: its scans were stopped with 1,199 of 2,068 shards not run.

## What the readers did

| Arm | Shards accepted, of 176 a pass | Median tool calls | Median output tokens | Median seconds | List price per shard | Findings per shard |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Haiku, plain (four passes) | 171 to 175 | 5 | 4,900 | 25 | $0.0065 | 0.47 |
| Haiku, access control | 173 | 5 | 4,600 | 24 | $0.0075 | 0.66 |
| Haiku, data flow | 166 | 6 | 6,900 | 34 | $0.0083 | 0.84 |
| Haiku, logic | 166 | 7 | 10,700 | 51 | $0.0114 | 1.35 |
| DeepSeek first pass, accepted shards | 518 of 869 run | 42 | 48,700 | 736 | $0.020 billed | 0.53 |

A shard that is not accepted (the worker left candidates unresolved, or failed) contributes no findings, as in a scan. That was 1 to 5 shards a plain pass and 3 to 10 a specialist pass.

## What it means

- **A cheap ensemble is worth about one repository in 17 per step,** and 17 repositories cannot tell that from nothing. The same step was worth three repositories on the development cases, where the first replicate happened to be the lowest of four.
- **The development cases were easier.** One Haiku pass: 50% there, 41% here. Three: 69% there, 47% here. The stopped DeepSeek pass: 50% there, 24% here.
- **The gap to close is recognition, not reach.** Fourteen of 17 repositories get a finding at the needle's lines; in five or six of them no finding describes the flaw. More passes of the same quick reader do not close that gap. A reader that works on the code longer might: on the development cases Haiku at effort `max` flagged twice what it flags at `high`. That is the next thing to test.
- **Cost is not the constraint.** An estimate, not a measurement: these plans queue 122 shards a repository, so Haiku x1 plus the three specialists over a whole plan is about $4 a repository at list.

## Limits

- **Map stage, needle shards.** No Reduce, no false-positive count, no whole scan.
- **17 repositories,** the ones whose first pass had started when the baseline run was stopped. They are not a random draw from `test_a`.
- **One judge.** Line hits need no judge and are shown beside it.
- **The DeepSeek figure is a floor** and not a same-model control. The control (DeepSeek on the same needle shards, three times) is billed and has not been run.
- **Launch error.** The specialists were first launched without `--bin`; all 51 scans failed before any model call and were relaunched unchanged at 03:52.

## Reproduce

```sh
"$PY" evals/needles/run.py run --cases evals/needles/cases/2026-11-post-cutoff.json --splits test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --agent "$RUNS/bin/agent-base" \
  --bin "$RUNS/bin" --workers 3 --arm ns-haiku --repetitions 4
"$PY" evals/needles/run.py run ... --arm ns-haiku-spec-access ns-haiku-spec-dataflow ns-haiku-spec-logic
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" \
  --arm mapreduce ns-haiku ns-haiku-spec-access ns-haiku-spec-dataflow ns-haiku-spec-logic \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --out OUT
"$PY" evals/needles/analyze.py --rows OUT/mapstage-rows.json --configs evals/needles/configs-needle-shards.json \
  --universe mapreduce:1 --compare "haiku x1" "haiku x3" --compare "haiku x3" "haiku, three specialists" --out OUT
```

## Files

- `configurations.json`, `configurations.txt`: every configuration and paired comparison.
- `mapstage-summary.json`, `mapstage-scans.json`, `mapstage-rows.json`: the Map stage per arm, per scan and per needle.
