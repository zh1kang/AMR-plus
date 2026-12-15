# Post-cutoff CVEs: what the Map stage of plain MapReduce finds

2026-11-30. Live, **at least $86.31 billed**. An interrupted run: read the limits before the numbers.

## Summary

- **The run was stopped before it finished.** Plain MapReduce and the single agent were started on all 53 small and medium post-cutoff repositories at once. The cost was far above what I had bounded, and I stopped everything after two and a half hours. 6 of 33 started MapReduce scans had finished. The incident is in the development log.
- **What is measured here is the Map stage,** from the 1,836 Map shards that finished across the 33 scans. A Map worker does not depend on any other worker, so a finished shard of a stopped scan is the shard a finished scan would have produced.
- **Map flagged the root cause of 12 of 33 primary needles: 36% (95% interval 22–53%).** That is a floor: shards still queued when the scans stopped could have added matches.
- **Reading is not what loses the needles.** A finished worker read the vulnerable lines of 31 of the 33. Of those 31, Map flagged 12.
- **A needle is either seen by some workers or by none.** 15 needles were flagged, by 14% of the workers that read them. 29 needles were read 621 times and flagged zero times; 18 of them had 10 or more readers. More reads of the same kind will not find those.
- **The single agent wrote no report on 19 of 20 repositories.** It stopped at its turn or output limit.
- **On five cases from Cognition's own list, all older than our scanner, Map flagged 4 of 5.** Its workers flagged them at 26% per read, against 6% on the post-cutoff cases.

## What ran

| | Post-cutoff (`dev` + `test_a`) | Cognition-listed (`anchor`) |
| --- | ---: | ---: |
| Repositories with a MapReduce scan started | 33 of 53 | 5 of 5 |
| MapReduce scans finished | 6 | 2 |
| Shards with a record | 2,544 | 812 |
| Shards accepted | 1,836 (72%) | 680 (84%) |
| Shards ended at the turn limit | 534 (21%) | 103 (13%) |
| Shards ended at the output limit | 163 (6%) | 4 |
| Shards ended otherwise (invalid output, provider error) | 11 | 25 |
| Billed, MapReduce | $69.93 | $13.27 |
| Billed per shard with a record | $0.0275 | $0.0163 |
| Single-agent scans finished | 20 | 5 |
| Billed, single agent | $2.57 | $0.54 |

- Protocol: the frozen RealVuln protocol, unchanged, with binary `agent-base` (`178d75fb…`), DeepSeek V4.1 Flash, one scan per repository.
- Cases: [`cases/2026-11-post-cutoff.json`](../../cases/2026-11-post-cutoff.json). Advisory and fix are both after 2026-10-17. The 33 repositories are the ones whose scan had a plan when the run stopped: 16 of `dev` and 17 of `test_a`.
- Judge: Claude Sonnet 5.5, rubric `dce0b99b2285`, no tools, not billed. 319 judgments.
- A plan queued 69 shards at the median, 138 on average, and in one case 29,448 (see below). A whole scan of one of these repositories therefore costs about $4.

## Map stage, post-cutoff cases

Read from every scan's shard records by [`mapstage.py`](../../mapstage.py). A needle is *planned* when a selector matched its file, *read* when a worker that finished read its lines, and *matched* when the judge says a Map finding describes its root cause.

| | Primary needle (one per repository) | All needles |
| --- | ---: | ---: |
| Needles | 33 | 50 |
| Planned | 31 (94%) | 47 (93%) |
| Read by a finished worker | 31 (94%) | 44 (93%) |
| **Map match, of all (floor)** | **12 of 33: 36% (22–53%)** | **15 of 50: 36% (21–53%)** |
| Map match, of those read | 12 of 31: 39% (24–56%) | 15 of 44: 39% (23–56%) |
| Also counting `other_anchor`, of those read | 13 of 31: 42% | 17 of 44: 44% |
| Verdicts of those read | 12 match, 1 other anchor, 2 different defect, 16 nothing | 15, 2, 2, 25 |

All-needle rates average within a repository first; their intervals are bootstrap intervals over repositories. Primary-needle intervals are Wilson intervals.

By split, primary needle: `dev` 8 of 16 (50%), `test_a` 4 of 17 (24%). The difference is not significant (Fisher p = 0.16) and no method was chosen on either yet. Only the `dev` rows were read; `test_a` enters as counts.

### One worker's read is a coin with two very different weights

With `--per-reader`, each finished worker that read a needle's lines is judged on its own findings. 44 needles were read 1,026 times in all.

| Needles | Count | Reads | Reads that flagged it | Per read |
| --- | ---: | ---: | ---: | ---: |
| Flagged by at least one reader | 15 | 405 | 58 | 14% |
| Flagged by no reader | 29 | 621 | 0 | 0% |

- Among the 15, the share of readers that flagged the needle ran from 1.7% to 60%, with a median of 15%. Most finds needed many readers. A scan finds these needles because its shards overlap: a needle was read by 23 workers on average.
- Among the 29, 5 had 1 or 2 readers, 6 had 3 to 9, 11 had 10 to 29 and 7 had 30 or more. With zero flags in 621 reads, the pooled per-read rate is under 0.5% at 95% confidence. Another full scan adds about 20 reads per needle.
- So a second run of the same scan helps the first group (a needle seen by 2% of readers is easily missed by one scan) and does almost nothing for the second. The second group is 29 of 44 needles. It needs a reader that reasons differently: another model, another prompt, or more context.

A "reader" is any accepted shard whose file reads overlap the needle's lines within 10 lines, whether or not the shard was assigned that file.

## Finished scans: the report

Scored by `run.py score`, as planned before the run.

| Arm | Repositories | Primary needle, judged match | Mean billed per scan |
| --- | ---: | ---: | ---: |
| Plain MapReduce, post-cutoff | 6 | 2 of 6 | $0.82 |
| Single agent, post-cutoff | 20 | 0 of 20 | $0.13 |
| Plain MapReduce, Cognition-listed | 2 | 2 of 2 | $0.37 |
| Single agent, Cognition-listed | 5 | 3 of 5 | $0.11 |

- The six finished MapReduce scans had small plans (5 to 72 shards); they are not a sample of the 53.
- On those six the report and the Map stage get the same verdict on all 7 needles: Reduce dropped nothing that mattered.
- The single agent finished 1 of 20 post-cutoff scans. 12 stopped at the 84-turn limit and 7 at the 16,384-token output limit; a scan that stops there writes no report. On the Cognition-listed cases it finished 3 of 5 and found the needle in all 3.

## Cognition-listed cases

Five of the nine cases Cognition's post lists could be built under our rules. All five are older than our scanner (2023-08 to 2026-06), so they say nothing about unseen code.

- Map matched 4 of 5 (archive, ruby-jwe, marten, redshift driver; not dex, whose scan was stopped with one of its three shards unfinished).
- Per read: 41 flags in 156 reads, 26%. On post-cutoff cases: 58 in 1,026, 6%.
- Five cases cannot separate "older and public" from "smaller and easier". It is a reason to keep publication dates strict, not a measurement of memorisation.

## Against Cognition's table

| System | Root cause found | Cases | Cost per scan |
| --- | ---: | --- | ---: |
| Security Swarm (Cognition) | 72% (58–83%) | their 50 | $90.23 |
| Claude Security | 68% | their 50 | $131.87 |
| Codex Security | 48% | their 50 | not given |
| Cursor Security | 26% | their 50 | $4.60 |
| Plain MapReduce, DeepSeek V4.1 Flash, **Map stage, floor** | 36% (22–53%) | our 33 | about $4, estimated |

This is not a like-for-like row. Theirs is the final report on their cases; ours is the Map stage of stopped scans on other cases, with stricter dates. It places the baseline; it is not a result to quote against theirs.

## Limits

- **Map stage, not the report.** Reduce can merge or drop a finding. On the six finished scans it changed no needle's verdict.
- **A floor.** 23 of the 33 primary needles still had shards queued for their file when the scans stopped.
- **The judge has not been checked by a person on CVE cases.** It was validated on RealVuln audits. I read its 25 `dev` verdicts: each match names the function and the flaw the advisory describes.
- **Wall time means nothing here.** Up to 700 requests were in flight and the median shard took over 12 minutes, against 217 seconds in the frozen RealVuln run.
- **The 20 `test_a` repositories without a plan were not scanned at all.**

## What this changes

- **Coverage is not the lever on these repositories.** The plan missed the file of 2 of 33 primary needles. The ledger pass and `--expand-coverage` have at most those to gain.
- **A second run is not the lever for most misses.** It can only help needles that some reader already sees.
- **The lever is a different reader.** The candidates are a second cheap model on the same shards, a routed re-read by a stronger model, and Map prompts that carry a security model or a specialist's brief. They are the next experiments.
- **Experiments on needles should run needle shards, not whole scans.** The shards the plans queue for the needles' files are 199 on `dev` and 183 on the 17 planned `test_a` repositories: about $5.50 per arm and replicate, against about $65 for whole scans of the same 16 repositories.

## Two defects the run exposed

- **A plan can queue unbounded work.** A selector `(secure_compare|Base64|…|==)?` matches the empty string at every position. Under `--completion` that became 293,064 matches and 29,448 shards for a 183-file repository. Fixed in `4fbbfac`: plan validation rejects such a pattern, and the matcher keeps one zero-width match per line.
- **The runner's spend cap could not hold.** It counted finished scans and was checked when a scan started. It now counts every worker record on disk, stops scans in flight, and takes a per-scan cap and a shard cap ([`README`](../../README.md#spend)).

## Reproduce

```sh
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --arm mapreduce \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --per-reader --out OUT
"$PY" evals/needles/run.py score --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --arm mapreduce agent-code-single \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --out OUT
```

## Files

- `mapstage-summary.json`, `mapstage-rows.json`, `mapstage-scans.json`: the Map stage on post-cutoff cases, per needle and per scan.
- `finished-scans-summary.json`, `finished-scans-rows.json`: the reports of the scans that finished.
- `anchor-*.json`: the same for the Cognition-listed cases.
