# Test 2: more effort per read, on unseen cases

2026-11-30. The same 17 `test_a` repositories and needle shards as [Test 1](../2026-11-30-test-1-cheap-ensemble/RESULTS.md); 25 needles. Nothing billed: the reader is Claude Haiku 5.5 on the subscription (about $22 at list, discarded runs included), the judge Sonnet 5.5.

**The design was committed before any of these runs existed** (the development log, "Test 2", commit `4f916a4`, 05:34). I read counts, not rows.

## Summary

- **One Haiku pass at effort `max` over the plan's shards flags 12 of 17 primary needles: 71% (47–88%).** A pass at `high` flags 7 (41%).
- **Paired by repository: better in 5, worse in none** (sign test p = 0.06). Over all needles: better in 6, worse in none (p = 0.03).
- **I predicted 8.** Test 1 came in under its prediction; this came in over.
- **The quick passes add nothing to it.** With one quick pass and the three specialists pooled in, the count is still 12.
- **Handed the needle's file, Haiku flags 10 of 17 at `max` and 4 at `high`** (better in 6 repositories, worse in none, p = 0.03).
- **Cost, estimated for a whole scan: about $8 a repository at list** and an hour and a half at eight workers. Cognition reports 72% (58–83%) at $90.
- **This is the Map stage on the needles' shards, on 17 repositories.** It is not yet a report from a whole scan.
- **Five of the 16 `max` scans were run twice,** after a bug in my worker adapter lost 23 of their shards. See "The adapter bug".

## What was run

- **`ns-haiku-max`:** the shards replicate 1's plan queued for the needles' files (176 shards, 16 repositories; one repository has none and counts as a miss), read once by Haiku 5.5 at `max`.
- **`probe-haiku` and `probe-haiku-max`:** each needle's file as a one-file shard (34 files), at `high` and at `max`. A probe uses the answer to pick the file, so it measures recognition and is not a method.
- **Judge and measure:** as in Test 1. Sonnet 5.5, rubric `dce0b99b2285`, on Map findings; primary needles of 17.

## Results

| Configuration | Passes | Primary needles, of 17 | Also counting `other_anchor` | All needles, averaged by repository | Line hit, primary | List price per repository, needle shards |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DeepSeek first pass, stopped (a floor) | 1 | 4 (24%; 6–47%) | 5 | 21% | 6 | – |
| Haiku x1, `high` | 1 | 7 (41%; 18–65%) | 8 | 44% | 11 | $0.08 |
| Haiku x3, `high` | 3 | 8 (47%; 24–71%) | 9 | 51% | 14 | $0.24 |
| Haiku x1 + three specialists, `high` | 4 | 9 (53%; 29–76%) | 11 | 54% | 14 | $0.42 |
| **Haiku at `max`** | 1 | **12 (71%; 47–88%)** | 13 | 69% | 15 | $0.84 |
| Haiku at `max` + Haiku x1 + three specialists | 5 | 12 (71%; 47–88%) | 14 | 69% | 15 | $1.26 |

Intervals are 95% bootstrap intervals over repositories.

**The four comparisons written down:**

| | Predicted | Found | Better / worse | Sign test |
| --- | ---: | ---: | --- | ---: |
| 1. Haiku at `max` against Haiku x1, on the shards | 8 against 7 | 12 against 7 | 5 / 0 | p = 0.06 |
| 2. With Haiku x1 and the three specialists, against those four alone | 10 against 9 | 12 against 9 | 3 / 0 | p = 0.25 |
| 3. Handed the file: probe at `max` against probe at `high` | 8 against 4 | 10 against 4 | 6 / 0 | p = 0.03 |
| 4. Escalation join: the four quick passes, then the probe at `max` on the files they flagged | 10 | 11 | | |

Over all 25 needles, comparison 1 is +25 points (8 to 44), better in 6 repositories and worse in none (p = 0.03).

## Beside the test, not written down in advance

- **Against three quick passes:** 12 against 8, better in 4, worse in none (p = 0.13).
- **Pooled with the stopped DeepSeek pass and every Haiku pass:** 13 of 17 (76%; 53–94%), 15 counting `other_anchor`.
- **The `max` pass, then the probe at `max` on the files it flagged:** 13 of 17. The `max` pass writes a finding in the needle's file for 16 of 17.

## What the readers did

| Arm | Shards accepted | Median tool calls | Median output tokens | Median seconds | List price per shard | Findings per shard |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Haiku at `high`, needle shards (Test 1) | 692 of 704 | 5 | 4,900 | 25 | $0.0065 | 0.47 |
| Haiku at `max`, needle shards | 172 of 176 | 16 | 82,800 | 361 | $0.067 | 1.37 |
| Haiku at `high`, needle files | 34 of 34 | 2 | 1,200 | 9 | $0.006 | 0.47 |
| Haiku at `max`, needle files | 34 of 34 | 20 | 91,500 | 409 | $0.078 | 2.35 |

At `max` the reader makes three times the tool calls and writes seventeen times the tokens. It costs ten times as much per shard and writes three times the findings.

## What a whole scan would cost

An estimate, not a measurement. These plans queue 122 shards a repository. At $0.067 a shard a whole `max` pass is about $8.20 a repository at list, and at eight workers about an hour and a half. On the development cases ten whole Haiku scans at `high` cost what the same arithmetic predicted, matched the needles their needle shards matched, and lost no match in Reduce ([results](../2026-11-30-cheap-readers/RESULTS.md)).

## The adapter bug

- **What it was.** A worker that tries a tool it was not given gets a `system` event whose message is text. `harnesses/cli_agents.py` read it as an object, raised, and recorded the worker as failed, answer and all.
- **What it cost here.** 23 of 176 `max` shards in 5 scans, and 1 of 34 probe files. Test 1's seven passes had lost 11 of 1,232 shards in 8 scans.
- **Found before any Test 2 result was read,** from the count of failed shards. Fixed in `d9454ab`, with a test.
- **What was done.** Each affected scan was run again from scratch with the fixed adapter; the old runs are kept under `postcutoff/pre-adapter-fix/`. The scanner would not resume them, because a checkpoint is bound to the adapter that wrote it. A fresh run draws every shard of the scan again, not only the lost ones.
- **Test 1 with its eight scans replaced:** the same counts as first reported (7, 8 and 9 of 17; single passes 7, 6, 7, 7).

## What it means

- **Effort per read is the lever.** The same model on the same shards goes from 41% to 71% when it works on each shard for six minutes in place of half a minute. Three quick passes, three specialists and a second cheap model did not do that.
- **It holds across both sets.** On the development cases the `max` pass flagged 11 of 16 (69%); on the unseen cases 12 of 17 (71%). The quick pass dropped from 50% to 41%.
- **The frozen protocol starves the reader in a different way.** Its DeepSeek worker makes 42 tool calls on a shard and ends at a turn or output limit on a quarter of them. Whether more room helps that model is a billed experiment that has not been run.
- **The figure to beat is 72% at $90.** This is 71% at about $8, with three things still owed before the two can be put side by side: a whole scan's report, a count of false positives, and more repositories.

## Limits

- **17 repositories.** The interval runs from 47% to 88%. They are the repositories whose first pass had started when the baseline run was stopped, not a random draw.
- **Map stage, needle shards.** No Reduce, no whole scan at `max`, and the whole-scan cost is an estimate.
- **False positives are not measured.** A `max` shard writes 1.37 findings, about 170 over a whole plan. On the development cases the same reader, handed the patched file, still reported the fixed flaw for 1 of 16 primary needles.
- **One judge,** of the same model family as the reader. Line hits, which need no judge, move the same way: 11 of 17 at `high`, 15 at `max`.
- **Five `max` scans are second runs.** They replaced scans that had lost shards to the bug, and nothing of the first runs was scored.
- **The DeepSeek figure is a floor,** not a control.
- **One pass.** No replicate at `max`, so no spread.

## Reproduce

```sh
"$PY" evals/needles/run.py run --cases evals/needles/cases/2026-11-post-cutoff.json --splits test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --agent "$RUNS/bin/agent-base" \
  --bin "$RUNS/bin" --workers 4 --arm probe-haiku probe-haiku-max ns-haiku-max
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" \
  --arm mapreduce ns-haiku ns-haiku-spec-access ns-haiku-spec-dataflow ns-haiku-spec-logic ns-haiku-max \
  probe-haiku probe-haiku-max --judge claude:sonnet --cache "$RUNS/judge-cache" --out OUT
"$PY" evals/needles/analyze.py --rows OUT/mapstage-rows.json --configs evals/needles/configs-effort.json \
  --universe mapreduce:1 --compare "haiku x1" "haiku at max" \
  --compare "haiku x1 + three specialists" "haiku at max + haiku x1 + three specialists" --out OUT
"$PY" evals/needles/analyze.py --rows OUT/mapstage-rows.json --configs evals/needles/configs-probes.json \
  --universe mapreduce:1 --compare "probe, haiku at high" "probe, haiku at max"
"$PY" evals/needles/escalate.py --rows OUT/mapstage-rows.json \
  --stage1 ns-haiku:1 ns-haiku-spec-access:1 ns-haiku-spec-dataflow:1 ns-haiku-spec-logic:1 \
  --readers probe-haiku probe-haiku-max --out OUT
```

## Files

- `configurations.json`, `configurations.txt`, `configurations-probes.json`: every configuration and paired comparison.
- `escalate.json`: the escalation join.
- `mapstage-summary.json`, `mapstage-scans.json`, `mapstage-rows.json`: the Map stage per arm, per scan and per needle, with Test 1's arms as they stand after the adapter fix.
