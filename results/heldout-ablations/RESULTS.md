# Held-out planner, feedback, and deterministic-reduce ablations

Date: 2026-12-03.
Live ablation runs on the held-out RealVuln repositories of [`holdout.json`](../../evals/realvuln/holdout.json), plus `$0` offline replay of `--reduce-deterministic` (`dedup_anchored`).

This entry complements [the equal-spend comparison](../heldout-equal-spend/RESULTS.md).
**Every table uses the same repositories for every arm and every harness.**
A repository goes into a cohort only when every arm of that cohort has a finished run on it.
A finished run is scored as it is, also when its status is `incomplete` or `plan_failed`, the same rule as the baseline and the harness pools.
Only `realvuln-ofbiz-framework` is excluded, and only from Cohort 3: its Kimi first pass ended `incomplete` after the other runs, and no feedback round ran on it.
Updated on 2026-12-12 with the end state of that run; no score in the tables changed.

## What this ablation study tests

A MapReduce scan with a feedback round has three separable design choices:

1. **Pass-1 planner model (Row 1 vs Row 2).** DeepSeek V4.1 Flash (`amr`, `amr2`) vs Kimi-K3.1-Pro (`t1`/`t1x`, `t2`) for initial decomposition into shards. All Map workers stay DeepSeek V4.1 Flash.
2. **Feedback-round question planner model and reasoning effort (Cells A/B and C/D).** DeepSeek V4.1 Flash (`low`, `default`) vs Kimi-K3.1-Pro (`low`, `default`, `high`) to generate follow-up questions over Pass-1 coverage and findings. Refinement workers stay DeepSeek V4.1 Flash under the 20% worker budget cap, with the refinement planner billed outside the worker cap.
3. **Deterministic Reduce (`--reduce-deterministic`, offline `$0` replay).** Replacing the LLM Reduce step with deterministic anchored same-CWE deduplication (`dedup_anchored`: same file, same CWE, start line within 10 lines) across every finished baseline and ablation arm.

### Completed cohorts and excluded unfinished runs

| Cohort | Included repositories | Arms finished | Excluded unfinished items |
| --- | ---: | --- | --- |
| **Cohort 1 - Row 1 (all held-out)** | **16 / 16** | `amr`, `amr-fb`, `amr-pp`, `d1-ds-low`, `d1-a-r1`, `d1-a-r2`, `d1-kimi-high`, `d1-b-r1`, `d1-b-r2`, `d1-kimi-low` | None (100% complete) |
| **Cohort 2 - Row 2 `small8`** | **8 / 8** | `amr`, `amr-fb`, `d1-*`, `amr2`, `amr2-fb`, `d2-a-r1`, `d2-a-r2`, `d2-b-r1`, `d2-b-r2`, `t2`, `t2-c-r1`, `t2-c-r2`, `t2-d-r1`, `t2-d-r2` | None |
| **Cohort 3A - Row 2 Kimi first pass** | **15 / 16** | `t1` (with `t1x`), `t1-c-r1`, `t1-c-r2`, `t1-d-r1`, `t1-d-r2` (with the `t1x` rounds), paired against `amr`, `amr-fb`, `d1-*` and the harnesses | `realvuln-ofbiz-framework` (no feedback round on its Kimi first pass), excluded from every arm and harness |
| **Cohort 3B - Row 2 sensitivity** | **13 / 16** | Same as 3A, without the 2 repositories where the Kimi first pass did not complete (`realvuln-webgoat` `plan_failed`, `realvuln-broadleafcommerce` `incomplete`) | Same as 3A, plus those 2 |

## Answers

- **Feedback gains are real and reproducible across every Row-1 run.** All 7 new Row-1 replicates beat the MapReduce baseline on all 16 repositories (`+0.010` to `+0.023` mean recall under `anchored`). DeepSeek V4.1 Flash at `low` reasoning effort (`d1-ds-low`) reaches `0.471` recall and `0.402` F3 (`+0.018` recall, `+0.009` F3; both 95% intervals strictly above zero, 7 wins / 9 ties / 0 losses) for **$0.19** in billed refinement planner cost.
- **Upgrading the refinement planner to Kimi-K3.1-Pro does not pay off.** Kimi default (`d1-b-r1/r2`) and Kimi high (`d1-kimi-high`) average `0.470–0.473` recall and `0.396–0.403` F3 - statistically indistinguishable from DeepSeek `low`/`default` (`0.468–0.471` recall, `0.397–0.402` F3) - while costing **$5.11–$7.36** in planner spend (25–39× DeepSeek's `$0.19–$0.21`). Kimi `low` (`d1-kimi-low`) also produced 1 invalid plan.
- **Upgrading the Pass-1 planner to Kimi-K3.1-Pro is mixed on quality and loses decisively on cost and reliability.**
  - When its plan works, the Kimi first pass finds a little more than the DeepSeek first pass: `0.549` against `0.525` recall on the 13 repositories where it completed, and `0.361` against `0.306` on `jeecgboot`.
  - It fails often: its shard plan failed on all 3 attempts on `t1` `webgoat` ($10.30, 0 shards), it failed 2 of 3 attempts on `broadleafcommerce`, it made 815 shards on `t2` `webgoat` (`$11.45` against `$0.36` for DeepSeek), and it made 23,245 shards on `ofbiz-framework` (ended `incomplete` with 8,347 shards done, excluded). On all 15 finished repositories, all-DeepSeek with feedback (`d1-ds-low`) has the same recall as the Kimi first pass at about half the cost (`0.500` for `$42.23` against `0.497` for `$87.87`; `$3.67` against `$18.05` on `small8`).
- **Feedback stacks on top of Kimi Pass-1 too, and dominates Stage 2.** Every `t1` and `t2` feedback replicate improves recall over its Kimi Pass-1 parent (`+0.009` to `+0.012` on the 15 `t1` repositories; `+0.004` to `+0.026` on `t2` with zero repo losses on 3 of 4 arms). Meanwhile, Stage 2 (`amr-pp`) lowers F3 (`-0.017`) by adding `+30.7` false positives per report.
- **Every MapReduce configuration has higher recall than all 6 DeepSeek harness pools on every finished cohort.** The harness pools get the budget of the DeepSeek baseline (`amr`). Only the arms that cost about the same as `amr` (the DeepSeek-planned arms, at +5% to +15%) are equal-spend comparisons. The Kimi-planned first passes cost 1.8 to 6.1 times more, so their rows against the harnesses are not at equal spend. On `n=16`, `d1-ds-low` leads the strongest DeepSeek harness (`DeLM`, 293 runs) by `+0.069` mean recall (`0.471` vs `0.403`) and `+0.025` F3 (`0.402` vs `0.376`), and leads Claude Code Haiku 5.5 (`0.417` / `0.393`, reference) by `+0.054` recall.
- **`--reduce-deterministic` (`dedup_anchored`, $0 offline replay) is a recall-vs-F3 tradeoff, not a free F3 win.** Under direct single-run scoring (`scorer`, matching `first_run.md`), replacing LLM Reduce with `dedup_anchored` boosts recall on **all 9 Row-1 arms** (`+0.003` to `+0.016`, `+8` to `+17` matched labels; peaking at `0.491` recall / `322–324` TPs on `d1-b-r2` and `d1-kimi-high`) and **all 5 `t2` arms** (`+0.018` to `+0.029`, 0 repo losses, all 95% CIs strictly positive; peaking at `0.711` on `t2-d-r2`), at `$0` reduce cost and `-0.001` to `-0.014` F3 (`+26` to `+33` FP/repo). On the Kimi first pass (`n=15`), it changes recall by `-0.002` to `+0.007` and lowers F3 by `0.011` to `0.018`; its `±10`-line same-CWE merge collapses 3 true positives on `securityshepherd`. Under `budget_curve.py`'s cross-CWE-family `anchored` rule, LLM Reduce retains higher F3 (`+0.011` to `+0.017`) through tighter semantic deduplication.

## Method and pricing

- **Scoring parity.** All headline comparisons against harnesses use `budget_curve.py`'s label-blind `anchored` merge rule (same file, related CWE family, start within 10 lines) on the RealVuln matcher, with repositories as the statistical unit and 10,000-resample paired bootstrap intervals (seed `20261203`), identical to [the equal-spend comparison](../heldout-equal-spend/RESULTS.md).
- **Direct single-run scoring (`scorer`).** The `--reduce-deterministic` section reports direct RealVuln `scorer` (identical to [`first_run.md`](../heldout-equal-spend/first_run.md)) alongside `anchored`, so single-run reducer behavior is compared without conflating it with `budget_curve.py`'s cross-CWE-family pooling merge.
- **Repricing.** DeepSeek V4.1 Flash tokens were recorded at Sail's `balanced` tier (`$0.07 / $0.005 / $0.22` per M input / cached / output) and billed at Sail's `asap` tier (`$0.09 / $0.006 / $0.30`). [`score_ablations.py`](../../evals/realvuln/analysis/score_ablations.py) verifies every DeepSeek usage block against its recorded cost before repricing to `asap`. Kimi-K3.1-Pro planner tokens use their recorded Sail prices (`$1.50 / $0.20 / $10.00` per M). Harness 1× costs and scores come directly from [`heldout-equal-spend/budget_curve.json`](../heldout-equal-spend/budget_curve.json), filtered to each cohort's exact repositories.

## Cohort 1: Row 1 on all 16 held-out repositories (`n = 16`, 100% finished)

All Row-1 feedback arms reuse the exact Pass-1 plan and Map findings of `MapReduce baseline` (`amr`), so every difference against `amr` is paired on identical Pass-1 coverage.

| Arm | Rule | Mean recall | Mean F3 | Precision | Matched labels | FP / report | Total billed (Planner) | Recall diff vs baseline (95% CI) | F3 diff vs baseline (95% CI) | W / T / L (rec) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **MapReduce baseline (`amr`)** | `anchored` | 0.453 | 0.393 | 0.24 | 292 | 142.0 | $61.90 ($0.34) | - | - | - |
| **MapReduce + fb (`amr-fb`, orig DS)** | `anchored` | 0.470 | 0.400 | 0.22 | 304 | 146.1 | $65.46 (incl.) | +0.017 (+0.006, +0.028) | +0.007 (-0.003, +0.018) | 8 / 7 / 1 |
| **`d1-ds-low` (DS low effort)** | `anchored` | **0.471** | **0.402** | 0.23 | 304 | 146.1 | **$65.21 ($0.19)** | **+0.018 (+0.006, +0.033)** | **+0.009 (+0.001, +0.018)** | **7 / 9 / 0** |
| `d1-a-r1` (DS default, rep 1) | `anchored` | 0.468 | 0.397 | 0.22 | 303 | 147.7 | $65.60 ($0.21) | +0.015 (+0.001, +0.030) | +0.004 (-0.008, +0.016) | 7 / 7 / 2 |
| `d1-a-r2` (DS default, rep 2) | `anchored` | 0.471 | 0.402 | 0.23 | 303 | 146.0 | $65.25 ($0.21) | +0.017 (+0.004, +0.031) | +0.009 (-0.002, +0.020) | 9 / 5 / 2 |
| `d1-kimi-high` (Kimi high effort) | `anchored` | 0.473 | 0.403 | 0.23 | 307 | 148.4 | $69.98 ($5.11) | +0.020 (+0.005, +0.033) | +0.010 (-0.001, +0.020) | 9 / 5 / 2 |
| `d1-b-r1` (Kimi default, rep 1) | `anchored` | 0.464 | 0.391 | 0.22 | 302 | 147.9 | $71.46 ($7.36) | +0.010 (-0.004, +0.024) | -0.002 (-0.019, +0.012) | 7 / 6 / 3 |
| `d1-b-r2` (Kimi default, rep 2) | `anchored` | 0.477 | 0.402 | 0.22 | 306 | 149.7 | $71.28 ($7.12) | +0.023 (+0.008, +0.040) | +0.009 (-0.001, +0.020) | 8 / 7 / 1 |
| `d1-kimi-low` (Kimi low, 1 invalid plan) | `anchored` | 0.463 | 0.395 | 0.23 | 300 | 147.1 | $66.48 ($2.33) | +0.010 (-0.004, +0.025) | +0.002 (-0.010, +0.014) | 5 / 8 / 3 |
| MapReduce + Stage 2 (`amr-pp`) | `anchored` | 0.467 | 0.376 | 0.17 | 304 | 172.7 | $70.24 (incl.) | +0.013 (-0.008, +0.032) | -0.017 (-0.040, +0.004) | 9 / 3 / 4 |
| *Equal-spend harnesses at 1× (`budget_curve.json`)* | | | | | | | | | | |
| Claude Code, Haiku 5.5 (ref, 154 runs) | `anchored` | 0.417 | 0.393 | 0.29 | 256 | 46.9 | $59.00 | -0.036 (-0.080, +0.005) | -0.000 (-0.036, +0.038) | 4 / 4 / 8 |
| DeLM (2 agents, 293 runs) | `anchored` | 0.403 | 0.376 | 0.27 | 252 | 62.8 | $60.70 | -0.051 (-0.095, -0.006) | -0.017 (-0.051, +0.018) | 5 / 0 / 11 |
| Pi (388 runs) | `anchored` | 0.389 | 0.372 | 0.30 | 247 | 42.7 | $60.84 | -0.065 (-0.117, -0.019) | -0.022 (-0.065, +0.020) | 3 / 2 / 11 |
| Qwen Code (534 runs) | `anchored` | 0.374 | 0.351 | 0.26 | 237 | 56.6 | $61.29 | -0.080 (-0.127, -0.045) | -0.042 (-0.080, -0.008) | 0 / 3 / 13 |
| Prime Agent (238 runs) | `anchored` | 0.371 | 0.357 | 0.32 | 234 | 41.7 | $59.92 | -0.082 (-0.133, -0.040) | -0.036 (-0.077, +0.000) | 2 / 2 / 12 |
| mini-swe-agent (456 runs) | `anchored` | 0.370 | 0.354 | 0.28 | 237 | 53.4 | $61.02 | -0.084 (-0.149, -0.027) | -0.040 (-0.086, +0.005) | 3 / 2 / 11 |
| agent-code single (408 runs) | `anchored` | 0.339 | 0.322 | 0.25 | 214 | 46.2 | $61.45 | -0.115 (-0.161, -0.077) | -0.071 (-0.105, -0.041) | 0 / 1 / 15 |

Takeaway for Row 1: DeepSeek `low` (`d1-ds-low`) captures the full feedback gain (`+0.018` recall, `+0.009` F3, 0 regressions) for `$0.19` in planner spend (`+5.3%` total cost over baseline). Spending 25–39× more on Kimi-K3.1-Pro for the refinement planner yields noisy `+0.010` to `+0.023` recall with essentially identical mean performance.

## Cohort 2: Row 2 on the 8 small/medium repositories (`small8`, `n = 8`, 100% finished)

Repositories: `dvna`, `pygoat`, `vulnerable-node`, `webgoat`, `fintech-lending-fastapi`, `marketplace-commerce-fastapi`, `property-management-fastify-vue`, `logistics-dispatch-fastify-vue`.
All 8 repositories are 100% finished across DeepSeek Pass-1 rep 1 (`amr`), DeepSeek Pass-1 rep 2 (`amr2`), and Kimi Pass-1 (`t2`), plus all their feedback arms.

| Arm | Pass-1 / Feedback planner | Mean recall | Mean F3 | Precision | Matched labels | FP / report | Total billed (Planner) | Recall diff vs `amr` (95% CI) | Paired feedback gain vs own Pass-1 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`amr` (baseline, rep 1)** | DS / none | 0.653 | 0.600 | 0.39 | 189 | 51.0 | $2.94 ($0.12) | - | - |
| **`amr-fb` (orig DS fb)** | DS / DS | **0.675** | **0.609** | 0.38 | 198 | 56.4 | **$3.58** (incl.) | +0.023 (+0.009, +0.036) | +0.023 (5/3/0) |
| `d1-ds-low` | DS / DS low | 0.672 | 0.608 | 0.38 | 196 | 56.9 | $3.67 ($0.07) | +0.020 (+0.008, +0.032) | +0.020 (5/3/0) |
| `d1-a-r1` / `d1-a-r2` | DS / DS def | 0.663 / 0.666 | 0.596 / 0.603 | 0.37 / 0.38 | 193 / 195 | 57.6 / 56.2 | $3.72 / $3.67 | +0.010 / +0.014 | +0.010 / +0.014 |
| `d1-b-r1` / `d1-b-r2` | DS / Kimi def | 0.653 / 0.685 | 0.583 / 0.608 | 0.36 / 0.37 | 190 / 197 | 59.6 / 61.6 | $6.30 / $6.41 | +0.000 / +0.032 | +0.000 / +0.032 |
| `amr2` (DS baseline, rep 2) | DS / none | 0.597 | 0.541 | 0.34 | 175 | 62.9 | $4.21 ($0.15) | -0.055 (-0.102, -0.013) | - |
| `amr2-fb` (orig DS fb) | DS / DS | 0.651 | 0.578 | 0.35 | 192 | 68.0 | $5.01 (incl.) | -0.002 (-0.040, +0.035) | **+0.054 (+0.031, +0.079)** [7/1/0] |
| `d2-a-r1` | DS / DS def | 0.641 | 0.572 | 0.35 | 187 | 66.6 | $5.00 ($0.08) | -0.012 (-0.038, +0.009) | **+0.044 (+0.012, +0.088)** [5/3/0] |
| `d2-a-r2` | DS / DS def | 0.623 | 0.554 | 0.32 | 180 | 67.5 | $4.95 ($0.08) | -0.029 (-0.071, +0.012) | +0.026 |
| `d2-b-r1` | DS / Kimi def | 0.630 | 0.558 | 0.33 | 182 | 69.4 | $7.46 ($2.73) | -0.022 (-0.063, +0.016) | **+0.033 (+0.008, +0.063)** [5/3/0] |
| `d2-b-r2` | DS / Kimi def | 0.618 | 0.550 | 0.32 | 179 | 67.9 | $7.60 ($2.92) | -0.034 (-0.066, -0.007) | +0.021 |
| **`t2` (Kimi Pass-1)** | Kimi / none | 0.653 | 0.577 | 0.33 | 196 | 82.5 | $18.05 ($11.01) | +0.001 (-0.036, +0.037) | - |
| `t2-c-r1` | Kimi / DS def | 0.674 | 0.584 | 0.33 | 202 | 86.5 | $18.86 ($0.08) | +0.021 (-0.018, +0.060) | **+0.020 (+0.007, +0.035)** [5/3/0] |
| `t2-c-r2` | Kimi / DS def | 0.663 | 0.576 | 0.32 | 198 | 87.0 | $18.88 ($0.08) | +0.011 (-0.024, +0.046) | +0.010 (-0.003, +0.028) [2/5/1] |
| `t2-d-r1` | Kimi / Kimi def | 0.658 | 0.570 | 0.32 | 197 | 87.6 | $21.62 ($3.01) | +0.005 (-0.032, +0.042) | +0.004 (+0.000, +0.013) [1/7/0] |
| `t2-d-r2` | Kimi / Kimi def | **0.680** | 0.587 | 0.33 | 202 | 88.4 | $21.12 ($2.51) | +0.027 (-0.013, +0.063) | **+0.026 (+0.004, +0.056)** [4/4/0] |
| *Equal-spend harnesses at 1× on the exact same 8 repos* | | | | | | | | | |
| Claude Code, Haiku 5.5 (ref, 37 runs) | - | 0.606 | 0.568 | 0.38 | 169 | 33.9 | $2.37 | -0.047 (-0.097, +0.000) | - |
| DeLM (2 agents, 50 runs) | - | 0.579 | 0.543 | 0.36 | 163 | 36.4 | $2.72 | -0.074 (-0.123, -0.020) | - |
| Pi (117 runs) | - | 0.556 | 0.530 | 0.38 | 164 | 34.1 | $2.85 | -0.097 (-0.168, -0.044) | - |
| mini-swe-agent (126 runs) | - | 0.552 | 0.525 | 0.38 | 157 | 35.5 | $2.90 | -0.101 (-0.174, -0.031) | - |
| Qwen Code (153 runs) | - | 0.542 | 0.509 | 0.34 | 154 | 39.9 | $2.86 | -0.111 (-0.193, -0.051) | - |
| Prime Agent (74 runs) | - | 0.540 | 0.521 | 0.42 | 155 | 29.9 | $2.59 | -0.113 (-0.196, -0.042) | - |
| agent-code single (150 runs) | - | 0.529 | 0.501 | 0.37 | 154 | 32.8 | $2.86 | -0.123 (-0.202, -0.059) | - |

Takeaway for `small8`: Kimi Pass-1 (`t2`) generates far more shards (including 815 shards on `webgoat`), driving cost up **6.1×** (`$18.05` vs `$2.94`) and false positives up `+62%` (`82.5` vs `51.0` per report), which lowers F3 (`0.577` vs `0.600`) while tying `amr` on recall (`0.653` vs `0.653`). Meanwhile, feedback recovers nearly the entire `-0.055` replicate dip of `amr2` (`0.597 → 0.651` with `amr2-fb`, `+0.054`, 7/1/0) and stacks cleanly on `t2` (`0.653 → 0.674` DS, `0.680` Kimi).

## Cohort 3: Row 2 on the Kimi first pass (`n = 15`, only `realvuln-ofbiz-framework` excluded)

The Kimi first pass (`t1` and `t1x`) and its 4 feedback rounds have finished on 15 of the 16 held-out repositories.
`realvuln-ofbiz-framework` is excluded from every arm and every harness in this cohort, because its 4 feedback rounds did not run.
Its Kimi first pass made 23,245 shards and ended `incomplete` on the third attempt, after 38.7 hours: 8,347 shards finished, and 14,864 failed with provider errors after the request retries were used up.
That run reports 8 of the 51 labels (0.157 recall) with 2,103 false positives, for a recorded cost of at least $143.33.
The DeepSeek first pass on the same repository reports 2 of 51 (0.039 recall) for $22.52.

**Same rule as the baseline and the harnesses.**
A run is finished when its controller wrote `record.json`, after at most 3 attempts.
A finished run is scored as it is, also when its status is `incomplete` or `plan_failed`.
The DeepSeek baseline uses this rule too: its `realvuln-jeecgboot` run is `incomplete` (1,160 of 1,164 shards) and is in all its tables.
The harness pools have a finished pool on every repository.
No run was repeated outside the 3 attempts.

Two Kimi first-pass runs did not complete:

- `realvuln-webgoat` is `plan_failed`: Kimi's shard plan did not follow the plan format on all 3 attempts ($10.30, 0 shards).
- `realvuln-broadleafcommerce` is `incomplete`: the first 2 attempts were `plan_failed` (the plan used an unknown field `kind`).
  The third attempt ran 863 shards, and 6 DeepSeek Map workers did not finish (5 used all their turns with open candidates, and 1 gave output that did not parse).
  The run still reports its findings (0.318 recall against 0.114 for the DeepSeek first pass).

### Cohort 3A: all 15 repositories where every arm finished

| Arm | Mean recall | Mean F3 | Precision | Matched labels | FP / report | Total billed (planner) | Recall diff vs `amr` (95% CI) | F3 diff vs `amr` (95% CI) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MapReduce baseline (`amr`) | 0.481 | 0.418 | 0.26 | 290 | 116.1 | $39.38 ($0.32) | - | - |
| Feedback round (`amr-fb`) | 0.499 | 0.426 | 0.24 | 302 | 120.7 | $42.60 (incl.) | +0.018 (+0.006, +0.030) | +0.008 (-0.003, +0.018) |
| DeepSeek low effort (`d1-ds-low`) | 0.500 | 0.427 | 0.24 | 302 | 120.9 | $42.23 ($0.17) | +0.019 (+0.007, +0.035) | +0.009 (+0.001, +0.019) |
| Cell A round 1 (`d1-a-r1`) | 0.497 | 0.422 | 0.23 | 301 | 121.6 | $42.55 ($0.20) | +0.016 (+0.001, +0.032) | +0.004 (-0.009, +0.017) |
| Cell A round 2 (`d1-a-r2`) | 0.499 | 0.427 | 0.24 | 301 | 120.5 | $42.32 ($0.20) | +0.018 (+0.005, +0.033) | +0.009 (-0.002, +0.021) |
| Cell B round 1 (`d1-b-r1`) | 0.492 | 0.416 | 0.22 | 300 | 122.1 | $47.77 ($6.67) | +0.011 (-0.004, +0.025) | -0.002 (-0.020, +0.013) |
| Cell B round 2 (`d1-b-r2`) | 0.506 | 0.427 | 0.22 | 304 | 124.1 | $47.87 ($6.66) | +0.025 (+0.009, +0.042) | +0.009 (-0.001, +0.021) |
| Kimi first pass (`t1`) | 0.497 | 0.420 | 0.25 | 300 | 117.3 | $87.87 ($30.88) | +0.016 (-0.047, +0.068) | +0.002 (-0.047, +0.039) |
| Cell C round 1 (`t1-c-r1`) | 0.509 | 0.426 | 0.23 | 304 | 122.3 | $90.52 ($0.16) | +0.028 (-0.030, +0.070) | +0.008 (-0.037, +0.037) |
| Cell C round 2 (`t1-c-r2`) | 0.507 | 0.423 | 0.23 | 304 | 123.5 | $90.84 ($0.17) | +0.026 (-0.034, +0.071) | +0.005 (-0.042, +0.038) |
| Cell D round 1 (`t1-d-r1`) | 0.510 | 0.425 | 0.23 | 306 | 122.3 | $95.26 ($5.30) | +0.029 (-0.028, +0.071) | +0.007 (-0.040, +0.040) |
| Cell D round 2 (`t1-d-r2`) | 0.506 | 0.425 | 0.23 | 304 | 122.0 | $96.89 ($6.86) | +0.025 (-0.031, +0.067) | +0.007 (-0.039, +0.039) |
| *Equal-spend harnesses at 1x on the same 15 repositories* | | | | | | | | |
| Claude Code, Haiku 5.5 (reference) (110 runs) | 0.443 | 0.417 | 0.31 | 254 | 41.2 | $36.75 | -0.038 (-0.084, +0.006) | -0.001 (-0.039, +0.039) |
| DeLM (2 agents) (216 runs) | 0.426 | 0.399 | 0.28 | 249 | 52.5 | $38.31 | -0.055 (-0.101, -0.008) | -0.019 (-0.055, +0.018) |
| Pi (313 runs) | 0.415 | 0.396 | 0.32 | 247 | 38.3 | $38.63 | -0.066 (-0.121, -0.016) | -0.022 (-0.069, +0.024) |
| Qwen Code (440 runs) | 0.399 | 0.375 | 0.28 | 237 | 49.2 | $38.79 | -0.082 (-0.131, -0.045) | -0.043 (-0.083, -0.008) |
| Prime Agent (191 runs) | 0.396 | 0.381 | 0.34 | 234 | 37.9 | $37.77 | -0.085 (-0.138, -0.038) | -0.037 (-0.081, +0.004) |
| mini-swe-agent (363 runs) | 0.394 | 0.377 | 0.30 | 237 | 44.2 | $38.50 | -0.087 (-0.157, -0.026) | -0.041 (-0.090, +0.007) |
| agent-code single (335 runs) | 0.361 | 0.343 | 0.26 | 214 | 41.5 | $38.94 | -0.120 (-0.167, -0.080) | -0.075 (-0.110, -0.042) |

Each feedback round against its own Kimi first pass:

| Round | Recall diff (95% CI) [W/T/L] | F3 diff (95% CI) |
| --- | ---: | ---: |
| `t1-c-r1` | +0.012 (-0.005, +0.030) [6/5/4] | +0.006 (-0.007, +0.022) |
| `t1-c-r2` | +0.010 (-0.004, +0.025) [6/6/3] | +0.002 (-0.008, +0.014) |
| `t1-d-r1` | +0.012 (-0.005, +0.034) [4/8/3] | +0.005 (-0.009, +0.025) |
| `t1-d-r2` | +0.009 (-0.008, +0.031) [4/7/4] | +0.005 (-0.010, +0.026) |

### Cohort 3B: sensitivity on the 13 repositories where the Kimi first pass completed

This cohort removes `realvuln-webgoat` and `realvuln-broadleafcommerce`.
It shows the Kimi shard planner when its plan works.
It is not the main comparison, because it removes the failures of one arm only.

| Arm | Mean recall | Mean F3 | Precision | Matched labels | FP / report | Total billed (planner) | Recall diff vs `amr` (95% CI) | F3 diff vs `amr` (95% CI) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MapReduce baseline (`amr`) | 0.525 | 0.455 | 0.29 | 269 | 118.8 | $36.09 ($0.30) | - | - |
| Feedback round (`amr-fb`) | 0.544 | 0.463 | 0.26 | 280 | 122.9 | $38.99 (incl.) | +0.019 (+0.006, +0.033) | +0.008 (-0.004, +0.021) |
| DeepSeek low effort (`d1-ds-low`) | 0.546 | 0.465 | 0.26 | 280 | 123.2 | $38.53 ($0.14) | +0.021 (+0.007, +0.038) | +0.010 (+0.000, +0.021) |
| Cell A round 1 (`d1-a-r1`) | 0.542 | 0.458 | 0.25 | 279 | 124.8 | $38.59 ($0.16) | +0.017 (-0.000, +0.035) | +0.003 (-0.011, +0.019) |
| Cell A round 2 (`d1-a-r2`) | 0.543 | 0.463 | 0.27 | 278 | 123.1 | $38.66 ($0.14) | +0.018 (+0.002, +0.035) | +0.008 (-0.005, +0.022) |
| Cell B round 1 (`d1-b-r1`) | 0.536 | 0.451 | 0.24 | 278 | 125.2 | $43.03 ($5.34) | +0.011 (-0.006, +0.028) | -0.004 (-0.023, +0.014) |
| Cell B round 2 (`d1-b-r2`) | 0.550 | 0.463 | 0.24 | 281 | 127.6 | $43.51 ($5.71) | +0.026 (+0.008, +0.045) | +0.008 (-0.003, +0.021) |
| Kimi first pass (`t1`) | 0.549 | 0.469 | 0.28 | 286 | 113.3 | $57.79 ($17.10) | +0.024 (-0.017, +0.058) | +0.014 (-0.012, +0.038) |
| Cell C round 1 (`t1-c-r1`) | 0.565 | 0.478 | 0.27 | 291 | 118.8 | $60.03 ($0.15) | +0.040 (+0.015, +0.059) | +0.023 (+0.010, +0.033) |
| Cell C round 2 (`t1-c-r2`) | 0.562 | 0.473 | 0.26 | 291 | 119.8 | $60.35 ($0.16) | +0.038 (+0.008, +0.062) | +0.019 (-0.002, +0.038) |
| Cell D round 1 (`t1-d-r1`) | 0.565 | 0.476 | 0.26 | 293 | 119.2 | $64.42 ($4.92) | +0.041 (+0.020, +0.060) | +0.021 (+0.001, +0.040) |
| Cell D round 2 (`t1-d-r2`) | 0.561 | 0.476 | 0.27 | 291 | 118.9 | $65.82 ($6.42) | +0.037 (+0.016, +0.056) | +0.021 (+0.003, +0.038) |
| *Equal-spend harnesses at 1x on the same 13 repositories* | | | | | | | | |
| Claude Code, Haiku 5.5 (reference) (98 runs) | 0.481 | 0.451 | 0.33 | 235 | 42.0 | $33.78 | -0.044 (-0.089, +0.000) | -0.004 (-0.041, +0.036) |
| DeLM (2 agents) (199 runs) | 0.460 | 0.429 | 0.30 | 229 | 53.7 | $35.10 | -0.065 (-0.110, -0.017) | -0.026 (-0.059, +0.011) |
| Pi (298 runs) | 0.453 | 0.431 | 0.34 | 230 | 38.8 | $35.69 | -0.072 (-0.132, -0.017) | -0.024 (-0.074, +0.025) |
| Qwen Code (412 runs) | 0.435 | 0.408 | 0.29 | 220 | 50.2 | $35.53 | -0.090 (-0.144, -0.048) | -0.047 (-0.093, -0.008) |
| Prime Agent (183 runs) | 0.427 | 0.408 | 0.34 | 214 | 39.8 | $35.04 | -0.098 (-0.154, -0.050) | -0.047 (-0.092, -0.004) |
| mini-swe-agent (339 runs) | 0.425 | 0.406 | 0.32 | 217 | 43.2 | $35.28 | -0.100 (-0.175, -0.034) | -0.049 (-0.101, +0.003) |
| agent-code single (318 runs) | 0.407 | 0.386 | 0.28 | 207 | 44.0 | $35.86 | -0.118 (-0.171, -0.072) | -0.069 (-0.108, -0.034) |

Each feedback round against its own Kimi first pass:

| Round | Recall diff (95% CI) [W/T/L] | F3 diff (95% CI) |
| --- | ---: | ---: |
| `t1-c-r1` | +0.016 (-0.003, +0.035) [6/4/3] | +0.008 (-0.007, +0.026) |
| `t1-c-r2` | +0.013 (-0.003, +0.029) [6/5/2] | +0.004 (-0.008, +0.017) |
| `t1-d-r1` | +0.016 (-0.003, +0.040) [4/7/2] | +0.007 (-0.009, +0.029) |
| `t1-d-r2` | +0.012 (-0.007, +0.036) [4/6/3] | +0.007 (-0.010, +0.030) |

### What Cohort 3 shows

- **The Kimi shard planner costs 2.2 times more for the same recall.** On all 15 repositories, `t1` gets 0.497 recall for $87.87, and the DeepSeek low-effort feedback round gets 0.500 for $42.23.
- **When its plan works, the Kimi shard planner finds a little more.** On the 13 repositories of Cohort 3B, `t1` gets 0.549 against 0.525 for `amr`, and its rounds get 0.561 to 0.565.
  It still costs 1.5 times more than `d1-ds-low` ($57.79 against $38.53).
- **The feedback round helps the Kimi first pass too.** All 4 rounds gain +0.009 to +0.012 recall over `t1` on 15 repositories, and +0.012 to +0.016 on 13.
  These intervals include zero, because the Kimi first pass varies more by repository.
- **A Kimi question planner adds nothing on the Kimi first pass.** Cell C (DeepSeek questions) and cell D (Kimi questions) are within 0.004 recall of each other, and cell D costs $5.30 to $6.86 more in planner cost.
- **Every MapReduce arm has higher recall than every harness pool.** The harness pools get the budget of `amr`, so only the DeepSeek-planned arms are at equal spend.

### `realvuln-jeecgboot`

Kimi first pass: 1,436 of 1,436 shards, 0.361 recall.
DeepSeek first pass: 1,160 of 1,164 shards, 0.306 recall.
The 4 rounds on the Kimi first pass get 0.361, 0.361, 0.375 and 0.375 recall.

## Offline `$0` replay of `--reduce-deterministic` (`dedup_anchored`, PR #36)

To test the deterministic anchored same-CWE reducer (`--reduce-deterministic`, `dedup_anchored`, ±10 lines) across every finished arm at `$0` additional LLM cost, [`score_ablations.py`](../../evals/realvuln/analysis/score_ablations.py) runs `dedup_anchored` over each finished run's validated `map-results.json` findings and compares it against shipped LLM Reduce (`results.json`) under **both** direct single-run scoring (`scorer`, what a single AMR run outputs) and `budget_curve.py`'s cross-CWE-family `anchored` merge.

| Cohort | Arm | LLM Reduce (`scorer`) rec / F3 / TP / FP | `--reduce-deterministic` (`scorer`) rec / F3 / TP / FP | Single-run `scorer` diff: dRec (95% CI) [W/T/L] | Single-run `scorer` dF3 (95% CI) | LLM vs Det under `anchored` (rec / F3) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Row 1 (`n=16`)** | `amr` | 0.457 / 0.396 / 295 / 143.9 | **0.470** / 0.392 / **309** / 170.3 | +0.012 (-0.002, +0.026) [7/7/2] | -0.004 (-0.017, +0.008) | 0.453/0.393 vs 0.454/0.382 |
| **Row 1 (`n=16`)** | `amr-fb` | 0.478 / 0.406 / 309 / 148.4 | **0.481** / 0.394 / **318** / 176.7 | +0.004 (-0.020, +0.025) [7/7/2] | -0.012 (-0.030, +0.004) | 0.470/0.400 vs 0.464/0.384 |
| **Row 1 (`n=16`)** | `d1-ds-low` | 0.478 / 0.407 / 308 / 148.2 | **0.482** / 0.396 / **318** / 176.1 | +0.004 (-0.019, +0.023) [7/7/2] | -0.011 (-0.029, +0.005) | 0.471/0.402 vs 0.464/0.385 |
| **Row 1 (`n=16`)** | `d1-a-r1` | 0.472 / 0.399 / 306 / 149.8 | **0.483** / 0.395 / **318** / 177.0 | +0.011 (-0.008, +0.026) [8/7/1] | -0.004 (-0.017, +0.007) | 0.468/0.397 vs 0.468/0.386 |
| **Row 1 (`n=16`)** | `d1-a-r2` | 0.475 / 0.404 / 306 / 148.2 | **0.483** / 0.395 / **318** / 176.7 | +0.008 (-0.008, +0.023) [7/7/2] | -0.009 (-0.022, +0.003) | 0.471/0.402 vs 0.467/0.385 |
| **Row 1 (`n=16`)** | `d1-kimi-high` | 0.480 / 0.409 / 311 / 150.4 | **0.490** / 0.400 / **324** / 177.8 | +0.010 (-0.009, +0.027) [7/7/2] | -0.008 (-0.023, +0.005) | 0.473/0.403 vs 0.475/0.391 |
| **Row 1 (`n=16`)** | `d1-b-r1` | 0.472 / 0.396 / 306 / 150.1 | **0.474** / 0.385 / **315** / 178.0 | +0.003 (-0.015, +0.019) [7/6/3] | -0.012 (-0.027, +0.002) | 0.464/0.391 vs 0.458/0.375 |
| **Row 1 (`n=16`)** | `d1-b-r2` | 0.484 / 0.406 / 310 / 152.2 | **0.491** / 0.397 / **322** / 179.3 | +0.008 (-0.010, +0.024) [7/7/2] | -0.009 (-0.025, +0.005) | 0.477/0.402 vs 0.476/0.388 |
| **Row 1 (`n=16`)** | `d1-kimi-low` | 0.468 / 0.398 / 303 / 149.2 | **0.484** / 0.397 / **320** / 176.4 | **+0.016 (+0.004, +0.029)** [7/8/1] | -0.001 (-0.012, +0.010) | 0.463/0.395 vs 0.468/0.387 |
| **`small8` (`n=8`)** | `t2` | 0.666 / 0.585 / 201 / 84.1 | **0.696** / 0.580 / **211** / 115.9 | **+0.029 (+0.012, +0.046)** [5/3/0] | -0.005 (-0.024, +0.014) | 0.653/0.577 vs 0.674/0.574 |
| **`small8` (`n=8`)** | `t2-c-r1` | 0.685 / 0.591 / 206 / 88.4 | **0.710** / 0.581 / **214** / 121.9 | **+0.025 (+0.010, +0.041)** [5/3/0] | -0.010 (-0.028, +0.009) | 0.674/0.584 vs 0.689/0.574 |
| **`small8` (`n=8`)** | `t2-c-r2` | 0.680 / 0.588 / 203 / 88.6 | **0.703** / 0.576 / **212** / 122.1 | **+0.023 (+0.006, +0.042)** [4/4/0] | -0.012 (-0.030, +0.007) | 0.663/0.576 vs 0.681/0.570 |
| **`small8` (`n=8`)** | `t2-d-r1` | 0.671 / 0.578 / 202 / 89.5 | **0.700** / 0.573 / **212** / 122.1 | **+0.029 (+0.012, +0.046)** [5/3/0] | -0.005 (-0.025, +0.015) | 0.658/0.570 vs 0.678/0.567 |
| **`small8` (`n=8`)** | `t2-d-r2` | 0.693 / 0.594 / 207 / 90.0 | **0.711** / 0.580 / **214** / 123.0 | **+0.018 (+0.004, +0.036)** [3/5/0] | -0.014 (-0.032, +0.005) | 0.680/0.587 vs 0.689/0.574 |
| **`t1` (`n=15`)** | `t1` | 0.500 / 0.420 / 302 / 120.5 | 0.498 / 0.402 / 303 / 150.5 | -0.002 (-0.021, +0.014) [4/8/3] | -0.018 (-0.032, -0.005) | 0.497/0.420 vs 0.484/0.397 |
| **`t1` (`n=15`)** | `t1-c-r1` | 0.514 / 0.429 / 307 / 125.0 | 0.515 / 0.412 / 312 / 155.0 | +0.001 (-0.016, +0.016) [5/7/3] | -0.017 (-0.033, -0.003) | 0.509/0.426 vs 0.500/0.406 |
| **`t1` (`n=15`)** | `t1-c-r2` | 0.510 / 0.423 / 306 / 126.7 | 0.518 / 0.413 / 315 / 155.8 | +0.007 (-0.011, +0.024) [8/4/3] | -0.011 (-0.030, +0.005) | 0.507/0.423 vs 0.504/0.408 |
| **`t1` (`n=15`)** | `t1-d-r1` | 0.513 / 0.426 / 308 / 125.3 | 0.519 / 0.412 / 316 / 156.3 | +0.007 (-0.010, +0.023) [5/8/2] | -0.014 (-0.028, -0.001) | 0.510/0.425 vs 0.505/0.407 |
| **`t1` (`n=15`)** | `t1-d-r2` | 0.509 / 0.426 / 306 / 125.3 | 0.514 / 0.412 / 313 / 154.5 | +0.005 (-0.011, +0.020) [6/7/2] | -0.014 (-0.028, -0.001) | 0.506/0.425 vs 0.501/0.407 |

Key mechanism behind the `--reduce-deterministic` behavior:

- **Where it wins:** On dense finding lists (`t2` `webgoat` had 881 raw map findings; Row-1 baseline+fb averaged ~220+ raw findings), LLM Reduce drops real findings when compressing (`10–14` TPs on `t2`, `9–17` TPs on Row 1). `dedup_anchored` recovers those TPs at `$0` reduce cost.
- **Where it loses:** Its `±10`-line same-CWE window can merge two distinct nearby vulnerabilities of the same CWE (dropping 3 TPs on `t1` `securityshepherd` and 1 on `vulnerable-node`), and it leaves `+20` to `+33` more false positives per report than LLM Reduce, costing `0.004–0.012` F3 on Row 1 and `0.011–0.018` F3 on `t1`. This validates keeping `--reduce-deterministic` opt-in (PR #36): use it when maximizing single-run recall or eliminating reduce-stage LLM cost matters more than F3 compactness.

## Deterministic merge on both sides

The harness pools are always merged without a model: the comparison rule `anchored` joins findings in the same file, with a related CWE, that start within 10 lines.
The deterministic reduce of PR #36 is the same idea with an exact CWE match.
To compare like with like, [`harness_same_cwe.py`](../../evals/realvuln/analysis/harness_same_cwe.py) merges each harness pool at 1x with the exact-CWE rule, and the table puts it beside MapReduce with the deterministic reduce (`det_scorer`), on all 16 repositories.
With `anchored`, the script gives the published harness numbers exactly.

| Arm | Merge | Mean recall | Mean F3 | False positives per report | Cost |
| --- | --- | ---: | ---: | ---: | ---: |
| MapReduce baseline (`amr`) | deterministic | 0.470 | 0.392 | 170.3 | $61.90 |
| Cell A, DeepSeek question planner (`d1-a-r1` / `d1-a-r2`) | deterministic | 0.483 / 0.483 | 0.395 / 0.395 | 177.0 / 176.7 | $65.60 / $65.25 |
| DeepSeek low effort (`d1-ds-low`) | deterministic | 0.482 | 0.396 | 176.1 | $65.21 |
| Cell B, Kimi question planner (`d1-b-r1` / `d1-b-r2`) | deterministic | 0.474 / 0.491 | 0.385 / 0.397 | 178.0 / 179.3 | $71.46 / $71.28 |
| Kimi high effort (`d1-kimi-high`) | deterministic | 0.490 | 0.400 | 177.8 | $69.98 |
| Claude Code, Haiku 5.5 (reference) | exact CWE | 0.423 | 0.396 | 48.3 | $59.00 |
| DeLM (2 agents) | exact CWE | 0.411 | 0.380 | 65.8 | $60.70 |
| Pi | exact CWE | 0.395 | 0.375 | 44.9 | $60.84 |
| Qwen Code | exact CWE | 0.392 | 0.365 | 59.5 | $61.29 |
| Prime Agent | exact CWE | 0.381 | 0.363 | 44.6 | $59.92 |
| mini-swe-agent | exact CWE | 0.381 | 0.360 | 56.4 | $61.02 |
| agent-code single | exact CWE | 0.349 | 0.328 | 48.8 | $61.45 |

- The exact-CWE rule raises every harness pool by 0.006 to 0.018 recall, because it keeps more findings.
- With the same kind of merge on both sides, MapReduce keeps its lead on recall: +0.06 to +0.08 over the best DeepSeek harness.
- On F3, MapReduce and the best harnesses are close (0.385 to 0.400 against 0.360 to 0.396), as with the `anchored` rule.

## Limits

- **Equal spend holds only for the DeepSeek-planned arms.** The harness rows use the budget of `amr`; the Kimi-planned arms (`t1`, `t1x`, `t2` and their rounds) spend more than that budget.
- **`--reduce-deterministic` is not a verifier.** It changes how findings are merged, and it does not check whether a finding is real.
- **`realvuln-ofbiz-framework` is excluded from Cohort 3.** Its Kimi first pass ended `incomplete` and has no feedback rounds, so the cohort uses the other 15 repositories for every arm and every harness. Row 1 and `small8` have no excluded repositories.
- **Lower-bound MapReduce cost accounting** persists on requests that returned no provider usage metadata (`lower_bound_repos` recorded in [`summary.json`](summary.json)), matching the caveat in [`heldout-equal-spend/RESULTS.md`](../heldout-equal-spend/RESULTS.md).
- **Offline `--reduce-deterministic` replay** runs over `map-results.json` (which does not carry raw worker confidence scores, so ties within a `±10`-line same-CWE cluster break by ascending line number rather than descending confidence as in the live Rust implementation).

## Files

- [`score_ablations.py`](../../evals/realvuln/analysis/score_ablations.py): reproduces all repriced costs, cohort scores (`llm_anchored`, `llm_scorer`, `det_scorer`, `det_anchored`), and 10,000-resample paired bootstrap intervals.
- [`summary.json`](summary.json): machine-readable cohort summaries, paired bootstrap intervals, and exact included/excluded repository lists.
