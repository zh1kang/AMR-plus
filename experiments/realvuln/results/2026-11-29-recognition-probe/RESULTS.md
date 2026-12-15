# Recognition probe: a stronger reader on read-and-unflagged misses

Date: 2026-11-28 to 29. Step 2a of [`PLAN.md`](../../../ledger/PLAN.md). Development set only: nothing here is a test result.

Question: the [miss audit](../gate1-miss-audit/summary.json) marks 17 sampled labels as locally solvable: a DeepSeek Map worker read the vulnerable code and reported nothing. Does a stronger reader find them?

**Corrected, 2026-11-29.** The first version of this page concluded that a stronger reader does not recover more of the 17. That was wrong.
- It rested on Sonnet 5.5 run through `claude -p` with no effort level, which answers without thinking: a median of 1 tool call, 383 output tokens and 5 seconds per file, against DeepSeek's 16 tool calls, 7,234 tokens and 169 seconds.
- Fable 5.2 at high effort, run since, hits 55% of the 17 per run against 35% for DeepSeek and for Sonnet.
- The first version also read Sonnet's low flag rate on control files as precision. Sonnet reported little because it read little.

## Method

[`recognition_probe.py`](../../../ledger/recognition_probe.py).

- **Shards.** The frozen baseline did not keep its shard prompts, so each label's file is rebuilt as its own Map shard. A saved plan with one whole-file selector per file and `--batch-size 1` lets the harness build each shard itself. The 17 labels sit in 16 files.
- **Controls.** For each label file, the selected, non-test, non-minified file of the same repository, extension and kind that holds no label and is closest in length. 16 controls. A control holds no label; it may still hold a real weakness that RealVuln does not list.
- **Readers.** Every shard is replayed 3 times by each reader, with frozen Map and Reduce settings except `--batch-size 1`:

  | Reader | How it ran | Median per shard: tool calls / output tokens / seconds |
  | --- | --- | --- |
  | DeepSeek V4.1 Flash | the baseline's Map model, in process on Sail | 16 / 7,234 / 169 |
  | Sonnet 5.5 | `cc` harness (`claude -p`, read-only tools), no effort level | 1 / 383 / 5 |
  | Sonnet 5.5, high effort | `cc` harness with `--effort high` | 1 / 700 / 8 |
  | Fable 5.2, high effort | `cc` harness with `--effort high` | 6 / 2,955 / 30 |

  The first two used the release build of `53c4ed7`; the high-effort readers used a build of `main` after pull request 29, with the Map options off.
- **Scoring.** Each shard's Map findings, scored with RealVuln's matcher: strict (lines and CWE) and location-only.
- **Reference.** The frozen baseline's planned DeepSeek replicates on the same labels, on their original shards, scored on final reports.
- **Cost.** DeepSeek $0.65 (Map $0.63, Reduce $0.02). The Claude readers ran on the Max plan and report tokens only.

## Results

| Reader | Labels | Mean hit rate per run (strict) | Labels hit at least once (strict) | Mean hit rate per run (location only) | Labels located at least once |
| --- | ---: | ---: | ---: | ---: | ---: |
| DeepSeek, baseline replicates (original shards) | 17 | 29% | 10 | – | – |
| DeepSeek, rebuilt shards | 17 | 35% | 7 | 55% | 11 |
| Sonnet 5.5 | 17 | 35% | 8 | 45% | 10 |
| Sonnet 5.5, high effort | 17 | 35% | 8 | 51% | 10 |
| Fable 5.2, high effort | 17 | 55% | 11 | 67% | 13 |

- **Fable 5.2 hits 20 points more of the 17 per run than any other reader.**
  - Against DeepSeek it is better on 5 labels and worse on none (two-sided sign test p = 0.06).
  - Against Sonnet at high effort it is better on 6 and worse on none (p = 0.03).
- **Effort alone did not move Sonnet.** At high effort it still made one tool call per file and hit the same 35%.
- **Missed by every reader in every run:** 5 of 17. Some reader located 4 of those with a CWE the scorer rejects; a [check of the source](wrong-cwe-check.md) finds that 2 of them, and probably a third, are the labelled bug under a different CWE. Only `fineract-java-0071` was never located, and one baseline replicate found it on its original shard.
- **Flag rates on the control files:**

  | Reader | Controls with a finding | Findings per control shard | Label shards with a finding |
  | --- | ---: | ---: | ---: |
  | DeepSeek | 17 of 47 (36%) | 0.4 | 44 of 47 (94%) |
  | Sonnet 5.5 | 4 of 48 (8%) | 0.1 | 34 of 47 (72%) |
  | Sonnet 5.5, high effort | 8 of 48 (17%) | 0.3 | 38 of 48 (79%) |
  | Fable 5.2, high effort | 16 of 48 (33%) | 0.8 | 38 of 46 (83%) |

  Fable's control findings sit in 6 of the 16 control files, and about half recur in all 3 runs: a passphrase generator that falls back to `Math.random()`, mass assignment of an `admin` field, hard-coded seed credentials. These are deliberately vulnerable applications, so many of them are likely real and unlabelled. Nobody has adjudicated them.
- 5 of 384 shard runs ended incomplete: 2 DeepSeek, 1 Sonnet and 2 Fable (both on `dvws-node-004`'s file).

Per-label rows and flag rates are in [`table.txt`](table.txt).

## Findings

- **A stronger reader does recover more.** On vulnerabilities DeepSeek read and missed, Fable 5.2 finds 55% per run where a second DeepSeek read finds 35%, and it hits 11 of the 17 at least once. PLAN.md's stop rule ("a stronger reader recovers most of the 17") is met on that count.
- **The model matters, not the effort setting.** Sonnet 5.5 hits 35% with or without it.
- **Few of these misses are out of reach.** 5 of 17 are missed by all four readers, and for most of those the reader found the bug and the scorer rejected its CWE.
- **The control files do not measure precision.** They hold no label, but a careful reader finds plausible weaknesses in them. A precision claim needs findings adjudicated by a person.

## Limits

- **17 labels, 3 runs per reader.** One label is 6 points of the hit rate, and the comparison with DeepSeek does not reach p = 0.05.
- **The labels were chosen because DeepSeek missed them.** Its 35% here is its rate on its own misses, not its rate in general. The comparison answers "what does a second reader add on the first reader's misses", which is the question for routed re-reading. It does not compare the models' recall on a repository.
- **Reader and harness change together.** The Claude readers run in Claude Code with its own read tools, DeepSeek in agent-code.
- **Rebuilt shards differ from the originals:** one file per shard, the whole file assigned, and no planner signals pointing into it. The baseline row used the originals and was scored after Reduce.
- **No cost comparison.** The Claude readers report tokens, not dollars.

## Files

- `probe.json`: the labels, their files and the matched controls
- `probe-cells.json`: every shard replay, scored
- `table.txt`: the script's output
- `wrong-cwe-check.md`: the source check of labels located under a rejected CWE

```sh
python3 evals/realvuln/realvuln.py prepare --realvuln "$DEPS/realvuln" --work "$RUNS/recognition-probe" --repos <the 8 development repositories>
python3 evals/ledger/recognition_probe.py select --realvuln "$DEPS/realvuln" --work "$RUNS/recognition-probe" --out evals/realvuln/results/2026-11-29-recognition-probe
python3 evals/ledger/recognition_probe.py plans --probe evals/realvuln/results/2026-11-29-recognition-probe/probe.json --work "$RUNS/recognition-probe"
python3 evals/ledger/recognition_probe.py run --probe evals/realvuln/results/2026-11-29-recognition-probe/probe.json --work "$RUNS/recognition-probe" --reader deepseek --agent target/release/agent
python3 evals/ledger/recognition_probe.py run ... --reader sonnet        # also sonnet-high, fable-high
python3 evals/ledger/recognition_probe.py score --probe evals/realvuln/results/2026-11-29-recognition-probe/probe.json --work "$RUNS/recognition-probe" --realvuln "$DEPS/realvuln" --out evals/realvuln/results/2026-11-29-recognition-probe
```

`deepseek` needs `SAIL_API_KEY`. The Claude readers need a `claude` sign-in; `run` passes them a clean environment.
