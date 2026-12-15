# What a second reader finds on the needles the first pass missed

2026-11-30. Development cases only (16 repositories, 25 needles). Nothing billed: every reader here is a Claude model on the subscription. The readers' list-price equivalent is about $78. **These numbers choose what to run next. None is a test result.**

**Corrected by [the cheap-reader results](../2026-11-30-cheap-readers/RESULTS.md),** which ran more passes and other effort levels. Three statements below did not hold up: that more passes of a cheap reader add nothing, that Haiku finds none of DeepSeek's four hard needles, and the DeepSeek row of the work table. A re-read that was actually run also came out two needles under the simulation. The text below is left as it was written.

## Summary

- **Handed the vulnerable file, Fable 5.2 flags 21 of 25 needles.** The first pass (DeepSeek, stopped scans) flagged 11. Sonnet 5.5 flags 12 and Haiku 5.5 flags 9, each after one short look.
- **A cheap second model on the same shards mostly finds the same needles.** Haiku 5.5 on the needle shards flags 13 and Sonnet 5.5 flags 15. Of the four needles DeepSeek read many times and never flagged, Haiku finds none, Sonnet one and Fable three.
- **The plan's own selector matches say where to send the strong reader.** Rank each repository's files by how many selector matches they got. Re-reading the top 30 with Fable 5.2 would take the primary-needle rate from 8 of 16 to 13 of 16, for about $39 a repository at list price. The top 5 would reach 11 of 16 for about $6.50. A random 30 would reach 10.
- **This is a simulation from two measured parts,** on development cases, on top of a first pass that was stopped early. The next step is to run it for real on the test cases.

## The readers

Every reader got the frozen task and nothing about the needle. Models and effort: Haiku 5.5, Sonnet 5.5 and Fable 5.2 through the `cc` harness at `--effort high`. All three have a training cutoff of June 2026 ([Anthropic's model page](https://platform.claude.com/docs/en/about-claude/models/overview), read 2026-11-30); every case here was published after 2026-10-17.

| Arm | What the reader is given | Shards | Median tool calls | Median output tokens | Median seconds | List price per shard |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| DeepSeek first pass (`mapreduce`, stopped) | the plan's shards for the whole repository | 1,318 accepted | 47 | about 53,000 | over 700 | $0.0275 billed |
| `ns-haiku` | the plan's shards for the needles' files | 190 | 6 | 4,600 | 24 | $0.007 |
| `ns-sonnet` | the same shards | 190 | 3 | 1,900 | 16 | $0.065 |
| `probe-haiku` | each needle file whole, one file per shard | 46 | 2 | 2,800 | 15 | $0.008 |
| `probe-sonnet` | the same | 46 | 2 | 2,100 | 18 | $0.087 |
| `probe-fable` | the same | 46 | 12 | 9,700 | 96 | $1.31 |

**The readers did very different amounts of work.** DeepSeek makes 47 tool calls on a shard; Haiku and Sonnet make 2 to 6 and stop. Their results are what one short look finds, not what those models can find. Runs at other effort levels are in progress.

A probe uses the answer to choose the file, so it measures recognition and is never a method by itself.

## Map-level judged match, by arm

Judge: Claude Sonnet 5.5, rubric `dce0b99b2285`, as in the [baseline](../2026-11-30-post-cutoff-map-stage/RESULTS.md).

| Arm | Primary needles (16) | All needles (25) | Together with the first pass |
| --- | ---: | ---: | ---: |
| DeepSeek first pass, stopped | 8 | 11 | 11 |
| `ns-haiku` | 8 of 15 | 13 of 24 | 14 |
| `ns-sonnet` | 8 of 15 | 15 of 24 | 17 |
| `probe-haiku` | 5 | 9 | 13 |
| `probe-sonnet` | 7 | 12 | 16 |
| `probe-fable` | 14 | 21 | 21 |

One repository has no needle shards (the plan matched no needle file), so the `ns-` arms have 15 repositories and 24 needles.

### The first pass's count is held down by shards that never ran

The first pass was stopped. For 10 of the 25 needles, none of the shards queued for the needle's file had finished. Of the 15 needles with a finished assigned shard, an assigned shard flagged 11. So "11 of 25" understates a finished first pass, and the three needles Haiku adds are all among those 10. They are not needles DeepSeek looked at and missed. On the 15 needles where both ran assigned shards, DeepSeek flags 11 and Haiku 10.

### The needles DeepSeek looked at and missed

Four needles had finished assigned shards and many other readers, and no flag:

| Needle | DeepSeek: assigned shards, all readers | `ns-haiku` | `ns-sonnet` | `probe-sonnet` | `probe-fable` |
| --- | --- | --- | --- | --- | --- |
| AutoMapper, depth limit skipped for constructor parameters | 0 of 4, 0 of 38 | miss | miss | different defect | different defect |
| OIDC nonce not bound to the session | 0 of 4, 0 of 12 | different defect | **match** | other anchor | **match** |
| `#[Authorize]` bypass through reordered parameter keys | 0 of 4, 0 of 35 | miss | miss | **match** | **match** |
| Polynomial matching in a descendant combinator | 0 of 13, 0 of 21 | miss | miss | miss | **match** |

Fable finds three. Sonnet finds one on the shards and one as a probe. Haiku finds none. These are flaws of logic and of a promise the code makes and does not keep, not of a dangerous call.

Of all 25 needles, Fable misses four. For three it reports a different defect in the right file (AutoMapper, a table renderer, a router). The fourth, a validator's content-type pattern, it does not report; Sonnet found that one on the needle shards.

## Routing: where to send the strong reader

A re-read hands a reader the top N files of a ranking, one file per shard. Whether it finds a needle the first pass missed is the product of two measured things: is the needle's file in the top N (read from the first pass's own records), and does the reader flag the needle when handed that file (the probe ran exactly that shard). [`reread_sim.py`](../../reread_sim.py) joins them per needle.

Rankings, from the first pass alone: `signals` (selector matches per file), `quiet-signals` (the same, over files read and not flagged), `readers` (finished workers that read the file), `flagged-first` (files with a Map finding first), and the expected value of a random order.

**Fable 5.2 as the re-reader, all needles (25), first pass 11:**

| Files re-read per repository | 5 | 10 | 20 | 30 | 50 | 100 | all |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| List price per repository | $6.53 | $13.06 | $26.12 | $39.18 | $65.30 | $130.60 | |
| `signals` | 15 | 15 | 18 | 19 | 19 | 20 | 21 |
| `flagged-first` | 14 | 15 | 18 | 18 | 18 | 20 | 21 |
| `readers` | 13 | 15 | 17 | 17 | 20 | 20 | 21 |
| `quiet-signals` | 13 | 15 | 17 | 17 | 17 | 19 | 19 |
| random | 11.6 | 12.1 | 13.3 | 14.3 | 15.8 | 17.7 | 21 |

**Primary needles (16), `signals` ranking, first pass 8:**

| Files re-read | 5 | 20 | 30 | all |
| --- | ---: | ---: | ---: | ---: |
| Fable 5.2 | 11 (69%) | 12 (75%) | 13 (81%) | 14 (88%) |
| Sonnet 5.5, one short look | 9 (56%) | 9 (56%) | 10 (63%) | 10 (63%) |
| Random order, Fable 5.2 | 8.4 | 9.4 | 10.0 | 14 |

- **Selector matches are a good router.** For the 14 needles the first pass missed, the needle's file ranks 1, 1, 2, 3, 5, 14, 14, 15, 21, 29, 33, 75 and 133 by `signals` among 27 to 414 files, and one file got no match at all.
- **Flagged files are not where the missed needles are.** 9 of the 14 sit in files the first pass read and reported nothing in, 2 in files it flagged for something else, 3 in files no finished worker read. On the 17 `test_a` repositories the counts are 12, 6 and 3 of 21. A re-read restricted to quiet files loses the needles in flagged files, so `signals` over all files does better.
- **Sonnet at $0.09 a file is cheap enough to re-read 100 files** for the price of 7 Fable files, and reaches 16 of 25. Whether it does better with more effort is being measured.

## What this says about the roadmap

- **The design to test is a cheap wide first pass that routes a strong reader.** The first pass costs about $4 a repository. Its plan ranks the files. The strong reader re-reads the top N. On these cases that reaches about 70% of primary needles near $10 a repository and about 80% near $45, at list prices. Cognition reports 72% (58–83%) at $90.
- **More of the same cheap reader is not the lever.** Haiku on the same shards and more DeepSeek reads both leave the hard needles unfound.
- **The first pass can be cheaper.** Haiku 5.5 costs a quarter of DeepSeek per shard here because it makes far fewer tool calls, and flags about as many needles (10 against 11 of the 15 where both ran).

## Limits

- **Development cases, and I have read them.** The ranking rule and the reader were looked at on these 25 needles. The test has to be run on `test_a` with the rule fixed first.
- **Simulation.** A re-read was not run; its two parts were measured separately and joined. One-file shards do not depend on each other, which is what makes the join valid.
- **The first pass was stopped early,** so its read and flagged sets are partial and its own count is a floor. A finished first pass raises both the baseline and the combined figure.
- **Map stage only.** Reduce and false positives are not measured. Fable wrote 97 findings on 46 files; how many are real is unknown.
- **Cost per file comes from the needles' files,** which may be larger or smaller than a typical file.
- **No equal-spend control.** The comparison a claim needs is the re-read against more plain MapReduce for the same dollars. That control is billed and has not been run. The per-reader result (no flag in 621 reads of the missed needles) predicts it gains little.
- **One run per arm.** No replicate, so no spread.

## Reproduce

```sh
"$PY" evals/needles/run.py run --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --agent "$RUNS/bin/agent-base" \
  --arm probe-haiku probe-sonnet probe-fable ns-haiku ns-sonnet --workers 4
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" \
  --arm mapreduce probe-haiku probe-sonnet probe-fable ns-haiku ns-sonnet \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --per-reader --out OUT
"$PY" evals/needles/reread_sim.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --rows OUT/mapstage-rows.json \
  --readers probe-haiku probe-sonnet probe-fable --out OUT
```

## Files

- `mapstage-summary.json`, `mapstage-rows.json`: Map-level verdicts per arm and needle.
- `reread-sim-summary.json`, `reread-sim-needles.json`: the simulation, and each needle's rank under each ranking.
