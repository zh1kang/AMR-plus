# MAP token-efficiency A/B

Date: 2026-11-29. Step 2b of [`PLAN.md`](../../../ledger/PLAN.md). Development set only: nothing here is a test result.

Question: do the three MAP efficiency options cut spend without costing recall?

## Method

[`map_efficiency_ab.py`](../../../ledger/map_efficiency_ab.py).

- **Binary.** Release build of `e3e427f`, which adds the options (all off by default).
- **Repositories.** shopizer (large Java, where most of the baseline's spend is), juice-shop, djangoat and dvws-node.
- **Plans.** One fresh plan per repository from the same binary, shared by both arms.
- **Protocol.** Frozen RealVuln settings, DeepSeek V4.1 Flash on Sail, up to 3 attempts per replicate, each resuming unfinished shards. 2 replicates per arm.
- **Arms.**
  - `default`: no options, as in the frozen baseline
  - `lean`: `--map-exclude-tests --map-inline-code --map-wrap-up` together
- **Scoring.** RealVuln's matcher on final reports (after Reduce) and on Map findings. Cost is priced tokens, planner excluded since both arms share the plan.
- **Spend.** $9.32 for the 16 runs, plus $0.06 of planning. Some runs' accounting is a lower bound: a few requests reported no usage.

## Results

| Repository | Arm | Cost | Map cost | Output tokens per shard | Cached tokens per shard | Minutes | Strict recall | Precision |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| shopizer | default | $1.99 | $1.88 | 17,342 | 335,332 | 66 | 0.302 | 0.095 |
| shopizer | lean | $1.48 | $1.40 | 10,516 | 175,643 | 28 | 0.276 | 0.093 |
| juice-shop | default | $0.36 | $0.34 | 11,672 | 112,125 | 15 | 0.327 | 0.279 |
| juice-shop | lean | $0.36 | $0.33 | 16,026 | 133,356 | 18 | 0.340 | 0.287 |
| djangoat | default | $0.18 | $0.15 | 7,391 | 67,572 | 8 | 0.490 | 0.464 |
| djangoat | lean | $0.10 | $0.08 | 6,982 | 55,704 | 7 | 0.385 | 0.412 |
| dvws-node | default | $0.11 | $0.09 | 5,743 | 42,338 | 7 | 0.455 | 0.489 |
| dvws-node | lean | $0.08 | $0.06 | 7,042 | 28,455 | 6 | 0.487 | 0.475 |

Means over 2 replicates. All 16 runs ended `complete`.

| Repository | Cost change | Strict recall change | Default replicates' recall spread |
| --- | ---: | ---: | ---: |
| shopizer | −26% | −0.026 | 0.017 |
| juice-shop | −1% | +0.012 | 0.037 |
| djangoat | −43% | −0.106 | 0.058 |
| dvws-node | −28% | +0.032 | 0.026 |

- **Total:** lean spent $4.04 against $5.28 (−23%). Mean strict recall change −0.022.
- **Labels.** Default found 25 labels more often than lean, lean 16 more often than default (two-sided sign test p = 0.21).
- **djangoat** is the one repository where the change is outside the replicate spread. Lean lost 3 labels that both default runs found (`djangoat-016`, `-028`, `-049`). None sits in an excluded file, and the lean shards that read those files completed without reaching the turn limit: the workers read the code and did not report it.

### Where the savings come from

- **Exclusion** dropped 28 files on djangoat (`app/tests/`), 62 on juice-shop (`*.spec.ts`), 7 on dvws-node (tests and minified libraries) and none on shopizer. No label in any repository sits in an excluded file.
- **Wrap-up** fired on 238 of 750 lean shard runs (32%). Default workers used a continuation on 307 of 860 (36%). Lean had no turn-limit failures, default 4.
- **Paired shards on shopizer**, where nothing was excluded, so shard IDs match:

  | Shards | Replicate 1 | Replicate 2 |
  | --- | ---: | ---: |
  | Default used a continuation (132 and 134 shards) | −31% | −40% |
  | Default finished within 16 turns (120 and 118 shards) | +8% | +33% |

  The saving is the wrap-up cutting long shards short. Inlining makes short shards dearer: the larger first prompt is replayed as cached input on every turn.
- **juice-shop** saved nothing: excluding 62 test files was offset by more output per shard (11.7k to 16.0k tokens) once the code was inlined.
- **Wall time** fell most on shopizer, from 66 to 28 minutes, because long-tailed shards no longer run 48 turns.

## Findings

- **The bundle cuts spend by about a quarter, but not cleanly.** On the large repository it saves 26% and halves the wall time at a recall change inside noise (−0.026, Map recall unchanged at 0.310). On djangoat it costs 0.106 of recall, outside the replicate spread.
- **The three options do different things:**
  - Exclusion is free: it never touched a label.
  - Wrap-up is where the money is.
  - Inlining costs money on short shards, and may be what changes recognition.
- **PLAN.md's rule** ("hurts strict recall or precision: leave the flags off") applies to the bundle as run: djangoat lost recall beyond noise. Leave the bundle out of the held-out binary.

## Limits

- 4 repositories, 2 replicates per arm. One label is about 2 points on djangoat and juice-shop.
- The options were tested together. The per-option reading above comes from shard-level cost patterns, not separate arms.
- One plan per repository, so plan-to-plan variation (large on fineract in step 1a) is held fixed, not sampled.

## Files

- `ab-cells.json`: every run, scored and priced
- `table.txt`: the script's output

```sh
python3 evals/ledger/map_efficiency_ab.py plan --work "$RUNS/map-ab" --realvuln "$DEPS/realvuln" --agent target/release/agent --repos realvuln-shopizer realvuln-juice-shop realvuln-djangoat realvuln-dvws-node
python3 evals/ledger/map_efficiency_ab.py run --work "$RUNS/map-ab" --realvuln "$DEPS/realvuln" --agent target/release/agent --repos realvuln-shopizer realvuln-juice-shop realvuln-djangoat realvuln-dvws-node
python3 evals/ledger/map_efficiency_ab.py score --work "$RUNS/map-ab" --realvuln "$DEPS/realvuln" --repos realvuln-shopizer realvuln-juice-shop realvuln-djangoat realvuln-dvws-node --out evals/realvuln/results/2026-11-29-map-efficiency-ab
```

`plan` and `run` need `SAIL_API_KEY`.
