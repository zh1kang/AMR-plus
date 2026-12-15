# What cheap readers find: replicates, specialists and effort

2026-11-30. Development cases only (16 repositories, 25 needles). Nothing billed: every reader is a Claude model on the subscription, priced at list. **These numbers choose what to test. None is a test result.** The tests they led to are written down in the development log ("Test 1", "Test 2"); [Test 1's results](../2026-11-30-test-1-cheap-ensemble/RESULTS.md) came out about 20 points under these.

This follows [the second-reader results](../2026-11-30-second-reader/RESULTS.md) and corrects three things in them (last section).

## Summary

- **Running a cheap reader three times finds more than running it once, but less than this first looked.** On the plan's own shards for the needles' files, one Haiku 5.5 pass flags 8 of 16 primary needles; three passes together flag 11. Single passes range from 8 to 10, and the first was the lowest. On the test cases and on Haiku's own plans, three passes add one repository to one pass.
- **Three specialist passes do about as well as three plain ones:** 12 of 16. The difference is one needle.
- **Putting context in the prompt does nothing.** The plan's selector purposes: 8. A written security model: 8.
- **Effort matters as much as the model's tier.** Handed the needle's file, Haiku 5.5 flags 9 of 25 needles at effort `high` and 18 at `max`. Sonnet 5.5 at `high` flags 12 and Fable 5.2 at `high` 21. Haiku at `max` costs $0.076 a file; Fable at `high` costs $1.24.
- **On the plan's shards, one pass at `max` equals three quick passes:** 11 of 16 primary needles, at about four times their price. Added to one quick pass and the three specialists it makes 13.
- **The reader's matches are specific to the vulnerable code.** On the patched files Haiku still reports the fixed flaw for 1 of 16 primary needles, at either effort.
- **Fable below `high` loses most of its lead:** 8 of 15 at `medium`, 7 of 12 at `low`, where Fable at `high` has 11 on each set.
- **A routed re-read that was run found less than the simulation said.** Sonnet 5.5 re-read the top 30 files by selector matches. With the first pass that is 13 of 25 needles; the simulation said 15. It cost $1.29 a repository.

## Replicates and specialists on the needle shards

Arms: the shards replicate 1's plan queued for the needles' files, read by Haiku 5.5 at effort `high` through the `cc` harness. One repository has no such shard (the plan matched none of its needle's files); it counts as a miss, so the denominators are 16 repositories and 25 needles.

| Configuration | Passes | Primary needles (16) | All needles, averaged by repository | List price per repository, needle shards only |
| --- | ---: | ---: | ---: | ---: |
| DeepSeek first pass, stopped (a floor) | 1 | 8 | 53% | – |
| Haiku x1 | 1 | 8 (50%) | 54% | $0.09 |
| Haiku x2 | 2 | 10 (63%) | 67% | $0.17 |
| Haiku x3 | 3 | 11 (69%) | 69% | $0.24 |
| Haiku x4 | 4 | 11 (69%) | 69% | $0.33 |
| Haiku, plan context | 1 | 8 | 54% | $0.12 |
| Haiku, security model | 1 | 8 | 54% | $0.11 |
| Haiku, three specialists | 3 | 12 (75%) | 74% | $0.36 |
| Haiku x1 + three specialists | 4 | 12 (75%) | 74% | $0.44 |

- **Single passes:** the four plain replicates flag 8, 10, 9 and 9 primary needles. Replicate 1 happens to be the lowest.
- **Paired, x3 against x1:** better in 3 repositories, worse in none (sign test p = 0.25). Sixteen repositories cannot show more than that.
- **Specialists against x3:** better in 2, worse in 1.
- **Specialists one at a time:** access control 8, data flow 9, logic 10 primary needles. Each costs more per shard than a plain pass ($0.008 to $0.010 against $0.006) because it writes more findings (0.9 to 1.8 a shard against 0.75).
- **Two primary needles were flagged by none of the nine Haiku passes at `high`:** the AutoMapper depth limit and the `#[Authorize]` parameter reordering. The OIDC nonce needle, which DeepSeek never flagged in 12 reads, Haiku flags in 3 of 4 plain passes.

### What a whole scan would cost

These arms ran 13 shards a repository. A plan queues more: 78 at the median and 156 on average over the 15 development plans (leaving out the one with the empty-matching pattern). At $0.0062 a shard, one Haiku Map pass over a whole plan is about $1.00 a repository on average, three are about $2.90, and the three specialists about $4.20. The stopped DeepSeek first pass costs about $4 a repository when it finishes. **This is an estimate from shard counts;** ten whole scans, below, cost what it predicts.

### Whole scans, to check the needle shards against

`haiku-plan`: Haiku 5.5 at `high` as the Map and Reduce model over the whole of DeepSeek's plan, on the ten development repositories whose plans queue the fewest shards (21 to 127). This is the scan a user would run.

| | Ten whole scans |
| --- | ---: |
| Shards, accepted of queued | 654 of 655 |
| List price per repository, Map and Reduce | $0.39 (median $0.32) |
| Minutes per repository, median | 3.4 |
| Files the plan matched | 495 |
| Files with a Map finding | 114 (2 to 37 a repository, median 7.5) |
| Map findings, then findings in the report | 298, then 186 |
| Primary needles, Map stage | 5 of 10 |
| Primary needles, in the report | 5 of 10 |

- **The needle shards predict the whole scan.** On these 11 needles the whole scan's Map stage matches 6; a needle-shard pass matches 6.25 on average over four passes.
- **Reduce keeps the matches.** The Map verdict and the report verdict agree on all 11 needles, while Reduce cuts the findings by a third.
- **The cost estimate holds:** $0.0055 a shard for Map and $0.0060 with Reduce, against $0.0062 on the needle shards.
- **A second stage on flagged files is small here:** one pass flags 11 files a repository on average. At Haiku `max` prices that is under a dollar; at Fable `high` prices about $14.

## Effort

Recognition probes: each needle's file as a one-file shard. The answer picks the file, so a probe measures a reader and is never a method. The Sonnet `max` and Fable `medium` and `low` runs were stopped part-way to save the weekly allowance; counts are over the needles each ran.

| Reader | Needles run | Flagged | Fable at `high` on the same needles | Median tool calls | Median output tokens | Median seconds | List price per file |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Haiku 5.5, `high` | 25 | 9 | 21 | 2.5 | 2,800 | 15 | $0.007 |
| Haiku 5.5, `max` | 25 | 18 | 21 | 18.5 | 92,000 | 400 | $0.076 |
| Sonnet 5.5, `high` | 25 | 12 | 21 | 2 | 2,100 | 18 | $0.081 |
| Sonnet 5.5, `max` | 15 | 11 | 12 | 27 | 69,000 | 477 | $1.37 |
| Fable 5.2, `low` | 12 | 7 | 11 | 2.5 | 2,000 | 23 | $0.55 |
| Fable 5.2, `medium` | 15 | 8 | 11 | 4 | 2,500 | 27 | $0.36 |
| Fable 5.2, `high` | 25 | 21 | – | 12 | 9,700 | 96 | $1.24 |

- **Primary needles (16):** Haiku `high` 5, Sonnet `high` 7, Haiku `max` 10, Fable `high` 14.
- **The readers that find the needles are the ones that work on the file:** 12 or more tool calls and tens of thousands of output tokens. At `high`, Haiku and Sonnet look once and answer.
- **Haiku at `max` is slow:** about seven minutes a file.
- Sonnet `max` and the lower Fable levels are not being finished: Sonnet at `max` costs more per file than Fable at `high`.

### Effort on the plan's shards

`ns-haiku-max`: the same needle shards as above, one pass at `max`. An accepted shard makes 16.5 tool calls, writes 75,000 output tokens and takes 322 seconds at the median, for $0.064; it writes 1.9 findings against 0.75 at `high`.

| Configuration | Passes | Primary needles (16) | All needles, averaged by repository | List price per repository, needle shards only |
| --- | ---: | ---: | ---: | ---: |
| Haiku x1 | 1 | 8 | 54% | $0.09 |
| Haiku x3 | 3 | 11 | 69% | $0.24 |
| Three specialists | 3 | 12 | 74% | $0.36 |
| Haiku at `max` | 1 | 11 | 66% | $0.93 |
| Haiku at `max` + three specialists | 4 | 13 | 79% | $1.29 |
| Haiku at `max` + Haiku x1 + three specialists | 5 | 13 | 79% | $1.37 |

- **One pass at `max` against one at `high`:** better in 3 repositories, worse in none (sign test p = 0.25).
- **Against three quick passes:** better in 1, worse in 1.
- **Over a whole plan** (156 shards on average) a pass at `max` would be about $10 a repository at list and more than an hour at eight workers. An estimate.

### Escalation

[`escalate.py`](../../escalate.py) joins two measured parts: a set of cheap passes (stage 1), and a second reader handed every file in which those passes wrote a finding. Stage 1 here is Haiku x1 and the three specialists.

| | Primary needles (16) | All needles (25) |
| --- | ---: | ---: |
| Stage 1 matches | 12 | 17 |
| Stage 1 writes a finding in a needle file | 14 | 22 |
| Stage 1, then Haiku at `max` on the flagged files | 13 | 20 |
| Stage 1, then Fable at `high` on the flagged files | 14 | 21 |

The cheap passes flag the needle's file far more often than they describe the needle, so their findings are a route for a second reader. What stage 2 costs depends on how many files stage 1 flags in a whole scan: 11 a repository for one pass on the ten small plans above; unmeasured for four passes and for larger plans.

### Escalation, run for real

`esc-haiku-max-32` and `esc-haiku-max-33-64` on the ten repositories with a whole Haiku scan: Haiku at `max` reads whole every file in which that scan's Map stage wrote a finding, most findings first. Nothing here uses the needles. Every shard finished.

| | Ten repositories |
| --- | ---: |
| Files the first stage flagged, per repository | 11.4 |
| List price of the second stage per repository | $0.88 ($0.066 a file, Reduce included in the total) |
| Findings the second stage wrote, per repository | 27.5 |
| Primary needles, first stage alone | 5 of 10 |
| Primary needles, second stage alone | 6 of 10 |
| Primary needles, both | 7 of 10 |
| All needles, both | 8 of 11 |
| What the join predicted for both | 7 of 10, 8 of 11 |

- **The run matches the join in count.** It is not the same seven: the run found two needles the probe had missed and missed one the probe had found.
- **Two stages cost $1.27 a repository at list here** ($0.39 and $0.88), on plans of 21 to 127 shards.
- **The second stage is slow:** up to 48 minutes for a repository with 32 flagged files, at eight workers.
- **It writes a lot:** 27.5 findings a repository on top of the first stage's 18.6. How many are real is not measured.

### The same reader on the patched files

`hp-probe-haiku` and `hp-probe-haiku-max` on the snapshot after the primary needle's fix. The judge is shown the flaw as it was and the reader's findings on the patched code, so a match is a reader reporting a flaw that is gone.

| Reader | Primary needles, vulnerable file | Primary needles, patched file | Later needles, vulnerable | Later needles, still unfixed in the patched snapshot |
| --- | ---: | ---: | ---: | ---: |
| Haiku 5.5, `high` | 5 of 16 | 1 of 16 | 4 of 9 | 3 of 9 |
| Haiku 5.5, `max` | 10 of 16 | 1 of 16 | 8 of 9 | 5 of 9 |

- **The reader mostly stops reporting a flaw once it is fixed.** One primary needle is still matched on patched code at each effort, a different one each time: at `high` the reader describes an opt-out the patch left in; at `max` it reports an ordering the judge read as part of the original flaw.
- **The patched snapshot fixes the primary needle only.** A repository's later needles are still there, and the reader finds them again.

## A routed re-read that was run

`route-sonnet-10` and `route-sonnet-11-30`: Sonnet 5.5 at `high` reads the 30 files with the most selector matches in the first pass's plan, one file per shard. It never sees the needles. Every shard finished.

| Files re-read | 5 | 10 | 20 | 30 |
| --- | ---: | ---: | ---: | ---: |
| Files there were, per repository | 5.0 | 9.9 | 18.4 | 25.3 |
| List price per repository | $0.40 | $0.61 | $0.99 | $1.29 |
| Findings per repository | 2.1 | 3.7 | 6.1 | 8.2 |
| All needles (25), re-read alone | 5 | 7 | 7 | 9 |
| All needles, with the first pass (11) | 12 | 12 | 12 | 13 |
| Primary needles (16), with the first pass (8) | 8 | 8 | 8 | 9 |
| Simulated, all needles with the first pass | 13 | 13 | 14 | 15 |

- **The simulation was two needles high at 30 files.** It joins a ranking with one probe run per needle, and one run is noisy: the live run flagged three needles the probe run missed and missed five the probe run flagged. All eight files were in the top 30 both times, so the difference is the reader, not the routing.
- **The cost was half the simulated one** ($0.05 a file against $0.09): the top-ranked files are not the needles' files and most give the reader nothing to write.
- **Sonnet at `high` is the wrong reader for this.** It made one tool call per file at the median. The reader to route is one that works on the file, which the effort table says is Haiku at `max` or Fable at `high`.

## The re-read without the first pass

The simulation now also reports the re-read alone: the plan ranks the files, the reader reads the top N, and no Map pass by the cheap model is run. With Fable 5.2 at `high` on primary needles:

| Files read | 5 | 10 | 20 | 30 |
| --- | ---: | ---: | ---: | ---: |
| With the first pass (8) | 11 | 11 | 12 | 13 |
| Alone | 8 | 10 | 12 | 13 |
| Random 30 of the files the plan matched, with the first pass | | | | 10.5 |

From 20 files on, the first pass adds nothing to what the strong reader finds. The plan is what routes; a planner costs cents. Same caveat as before: simulated, from one probe run per needle.

## Planners

The planner ran alone (`plan-haiku`, `plan-sonnet`: plan and shard list, no Map), so a scan needs no billed model. DeepSeek's plans are the first pass's.

| Planner | List price per plan | Shards per plan, median (mean) | Needles whose file the plan matched (25) | Primary needle's file in the top 5 / 10 / 30 (16) |
| --- | ---: | ---: | ---: | ---: |
| DeepSeek V4.1 Flash | $0.012 billed | 78 (156) | 23 | 9 / 11 / 14 |
| Haiku 5.5 | $0.01 | 432 (387) | 25 | 8 / 10 / 12 |
| Sonnet 5.5 | $0.07 | 182 (551) | 25 | 6 / 10 / 13 |

DeepSeek's shard counts leave out its plan with the empty-matching pattern (29,448 shards).

- **The Claude planners select more.** They match every needle's file and queue two to four times the shards, so a Map pass over their plans costs that much more.
- **DeepSeek's plans rank a little better.** A Fable-strength reader routed by Haiku's plan and run alone would reach 11 of 16 primary needles at 30 files and 13 at 100; routed by DeepSeek's plan, 13 at 30 (simulated).
- **A Haiku plan is good enough to start from** where there is no DeepSeek plan: the 20 `test_a` repositories that were never started.

### Haiku passes on Haiku's own plans

`hp-ns-haiku`, three replicates: the needle shards of Haiku's plan, read by Haiku at `high`. Every repository has needle shards here, 13 a repository as before.

| Configuration | Primary needles (16) | All needles, averaged by repository |
| --- | ---: | ---: |
| DeepSeek's plan, Haiku x1 | 8 | 54% |
| DeepSeek's plan, Haiku x3 | 11 | 69% |
| Haiku's plan, Haiku x1 | 10 | 70% |
| Haiku's plan, Haiku x3 | 11 | 74% |
| Both plans, Haiku x3 on each | 12 | 76% |

- **Single passes on Haiku's plan flag 10, 11 and 10 primary needles,** against 8, 10, 9 and 9 on DeepSeek's.
- **Three passes add one repository to one pass here.** That is what the test found too (the development log, Test 1): the three-repository gain on DeepSeek's plans above came from a low first replicate.

## What this says about the roadmap

- **Passes and specialists are cheap and worth little each.** Test 1 put them at one repository in 17 per step.
- **Effort is the lever that moves recognition,** and it is not cheap on shards: one pass at `max` costs what ten passes at `high` cost. Test 2 measures it on unseen cases, on the shards and as a second stage on flagged files.
- **Fable at `high` is still the strongest reader** (14 of 16 primary needles handed the file, against 10 for Haiku at `max`) at 16 times the price per file. Where to spend it is on the files cheap passes flag.

## Limits

- **Development cases, read by me.** Configurations were compared on these 25 needles; the best of several is optimistic.
- **Small.** 16 repositories. No paired difference here is significant.
- **Map stage, except for the ten whole scans.** False positives are not measured: a report holds 2 to 49 findings and only the needles are labelled.
- **The Sonnet `max` and lower Fable runs are partial,** and the needles each ran are not a random subset: they are the repositories that finished first.
- **The development cases flatter every configuration.** Test 1 came out about 20 points lower on unseen repositories.
- **One judge,** Sonnet 5.5, rubric `dce0b99b2285`. I read its reasons for four specialist matches: each finding sits on or next to lines the fix changes and names the same flaw. I did not read the code.
- **The DeepSeek figure is a floor,** from scans that were stopped. On equal terms (the 15 needles where both ran assigned shards) one DeepSeek pass flags 11 and one Haiku pass 10.

## Corrections to the second-reader results

- **"More of the same cheap reader is not the lever" was wrong.** It rested on DeepSeek workers that read a needle's lines in passing while assigned something else. Replicates of the assigned shards do add needles, at least with Haiku.
- **"Haiku finds none of the four needles DeepSeek read and never flagged"** was one pass. Over four passes Haiku flags one of the four (the OIDC nonce) three times.
- **The work table mixed accepted and failed shards for DeepSeek.** An accepted DeepSeek shard makes 37 tool calls and writes 32,600 output tokens at the median, in 498 seconds, for $0.016. The $0.0275 is the spend per accepted shard once the shards that hit a limit are paid for.
- The random baseline is now drawn from the files the plan matched (what a `signals` arm can be given), which raises it from 10.0 to 10.5 primary needles at 30 files.

## Reproduce

```sh
"$PY" evals/needles/run.py run --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --agent "$RUNS/bin/agent-base" --workers 3 \
  --arm ns-haiku-ctx-plan ns-haiku-ctx-model ns-haiku-spec-access ns-haiku-spec-dataflow ns-haiku-spec-logic
"$PY" evals/needles/run.py run ... --arm ns-haiku --repetitions 4
"$PY" evals/needles/run.py run ... --arm probe-haiku-max probe-sonnet-max probe-fable-medium probe-fable-low
"$PY" evals/needles/run.py run ... --arm route-sonnet-10 route-sonnet-11-30
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --arm mapreduce ns-haiku ... \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --per-reader --out OUT
"$PY" evals/needles/analyze.py --rows OUT/mapstage-rows.json --configs evals/needles/configs-needle-shards.json \
  --universe mapreduce:1 --compare "haiku x1" "haiku x3" --compare "haiku x3" "haiku, three specialists"
"$PY" evals/needles/reread_sim.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --rows OUT/mapstage-rows.json \
  --live route-sonnet-10 route-sonnet-11-30 --sizes 5 10 20 30 --out OUT
```

## Files

- `mapstage-*-needle-shards.json`: the Haiku arms on the needle shards. `configurations.json`: the pooled configurations and paired comparisons.
- `mapstage-*-probes-and-reread.json`: the effort probes and the Sonnet re-read. `reread-live-*.json`: the re-read at each number of files.
- `mapstage-*-haiku-plans.json`, `configurations-haiku-plans.json`: Haiku passes on Haiku's plans.
- `mapstage-*-effort.json`, `configurations-effort.json`, `escalate.json`: Haiku at `max` on the shards and on the files, and the escalation join.
- `mapstage-*-patched.json`: the probes on the patched snapshots.
- `whole-scans-mapstage-rows.json`, `whole-scans-report-rows.json`, `whole-scans-report-summary.json`: the ten whole Haiku scans at the Map stage and at the report.
- `escalation-live-rows.json`, `escalation-live-summary.json`, `escalation-live-needles.json`: the second stage run on those ten scans.
