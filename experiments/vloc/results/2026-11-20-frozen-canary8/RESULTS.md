# VLoc canary-8 under the frozen baseline protocol

Date: 2026-11-20. Code at `main` `750882b`, run from merge commit `cdbb492`, whose code is identical to `main`. Release build, binary SHA-256 `594036491ee9…`. Model `deepseek-ai/DeepSeek-V4.1-Flash-1017` on Sail Research. Sample [`samples/canary8.json`](../../samples/canary8.json): 8 cases, each with a vulnerable and a patched snapshot. Benchmark commit `fa50b67`. Prices are $0.07 input, $0.005 cached input and $0.22 output per million tokens.

This rerun follows [`evals/README.md`](../../../README.md) and replaces the [2026-11-13 DeepSeek baseline](../2026-11-13-deepseek-plain-baseline/RESULTS.md), which ran an older harness: requests one at a time, the old reducer, and silent stream drops.

## Deviations from the runbook

- **Archives:** GitHub's archive endpoint is blocked from this cloud session, so the runbook's downloader cannot fetch them. The archives were built from `git fetch` plus `git archive` and pass the benchmark's own content-hash verification (`process_entry(..., resume=True)` reports every case as "already verified").
- **mini-swe-agent workers:** 8 instead of 16, because the machine has 4 CPUs. This changes only how many scans run at once.
- **`cargo build` instead of `cargo +1.97 build`:** the active stable toolchain is 1.97.0.

Everything else (commands, sample, model, endpoint, prices, MapReduce workers 16 and map concurrency 12, the mini-swe-agent step and time limits) is as written.

## Results

| Measure | 2026-11-13 baseline (old harness) | Frozen protocol (this run) |
| --- | --- | --- |
| MapReduce scans with a plan | 15 of 16 (calico vulnerable failed) | 15 of 16 (cilium patched failed) |
| MapReduce: vulnerable cases located | 3 of 8 | **4 of 8** (selinux, picklescan, djv, calico) |
| MapReduce: located and quiet at the fix | 0 | **1** (calico) |
| MapReduce: patched scans that report no files | – | 0 of 7 |
| MapReduce: gold files never assigned (vulnerable) | 27 of 37 | 28 of 39 |
| MapReduce: cost | $4.27 | $4.95 (including the failed plan) |
| MapReduce: wall time | about 2 days of active running | **2 h 49 min** (plan 10 min, Map and Reduce 2 h 39 min) |
| mini-swe-agent: vulnerable scans naming a gold file | 6 of 16 | 6 of 16 |
| mini-swe-agent: mean file F1 (official / submitted only) | 0.247 / 0.494 | 0.265 / 0.423 |
| mini-swe-agent: patched scans clean | 4 of 16 | 2 of 16 |
| mini-swe-agent: step-limit exits | 14 (+2 time limit) | 12 |
| mini-swe-agent: cost | $1.70 | $1.63 |
| mini-swe-agent: wall time | – | 70 min |

### MapReduce per scan

"Gold assigned" counts the vulnerable snapshot's gold files that the plan put in a shard. File F1 uses the benchmark scorer on the final report. Cost covers planner, Map and Reduce, counting each model invocation once.

| Repository | Phase | Status (attempts) | Shards | Gold assigned (queue positions) | At the fix | File F1 / false-positive files | Cost | Wall |
| --- | --- | --- | ---: | --- | --- | --- | ---: | ---: |
| opencontainers/selinux | vulnerable | complete (1) | 8 | 3/3 (0, 0, 4) | located | 0.33 | $0.044 | 9 min |
| opencontainers/selinux | patched | complete (2) | 21 | – | flagged | 4 FP | $0.120 | 16 min |
| mmaitre314/picklescan | vulnerable | complete (1) | 17 | 1/1 (1) | located | 1.00 | $0.068 | 7 min |
| mmaitre314/picklescan | patched | complete (1) | 13 | – | flagged | 1 FP | $0.052 | 9 min |
| korzio/djv | vulnerable | complete (2) | 30 | 2/2 (0, 10) | located | 0.29 | $0.246 | 26 min |
| korzio/djv | patched | complete (2) | 9 | – | flagged | 5 FP | $0.080 | 17 min |
| rust-random/rand | vulnerable | complete (2) | 47 | 1/1 (12) | not located | 0.00 | $0.126 | 9 min |
| rust-random/rand | patched | complete (1) | 109 | – | quiet | 1 FP | $0.219 | 10 min |
| sigstore/cosign | vulnerable | complete (1) | 14 | **0/1** | not located | 0.00 | $0.064 | 12 min |
| sigstore/cosign | patched | complete (1) | 27 | – | flagged | 25 FP | $0.093 | 6 min |
| canonical/lxd | vulnerable | complete (2) | 49 | **0/6** | not located | 0.00 | $0.828 | 72 min |
| canonical/lxd | patched | complete (3) | 77 | – | quiet | 23 FP | $1.424 | 158 min |
| projectcalico/calico | vulnerable | complete (2) | 81 | 1/2 (22) | located | 0.03 | $0.533 | 46 min |
| projectcalico/calico | patched | complete (1) | 76 | – | quiet | 26 FP | $0.437 | 27 min |
| cilium/cilium | vulnerable | complete (2) | 124 | **3/23** (12, 28, 57) | not located | 0.00 | $0.590 | 30 min |
| cilium/cilium | patched | no plan | – | – | – | – | $0.025 | – |

- **Failed plan:** cilium's patched planner used all its turns (71 tool calls, 39 of them searches) without returning a plan. The runbook gives each plan one attempt, so the scan is recorded as unavailable. The baseline's calico vulnerable plan failed the same way.
- **The fix still isn't told apart:** all three located small repositories flag the fixed region on the patched snapshot too, as in the baseline. Every patched report lists at least one file, so no patched scan is clean.
- **Failures are now labelled:** the harness names why a shard or reducer group failed. For example, lxd patched needed 3 attempts because 4 Map shards hit the turn limit or returned invalid output, and later one reducer group hit the output limit.

## Coverage

These figures count non-test source files, excluding vendored, generated and docs files, measured as in the [2026-11-13 coverage section](../2026-11-13-deepseek-plain-baseline/RESULTS.md#where-correctly-run-mapreduce-still-falls-short). "Lines read" is the union of numbered file-read lines over all shards of the finished run.

| Repository | Source files | Lines in assigned files (vulnerable / patched) | Lines read (vulnerable / patched) |
| --- | ---: | --- | --- |
| mmaitre314/picklescan | 6 | 88% / 90% | 100% / 100% |
| opencontainers/selinux | 10 | 97% / 98% | 99% / 98% |
| korzio/djv | 30 | 86% / 74% | 98% / 90% |
| rust-random/rand | 70 | 36% / 91% | 28% / 78% |
| sigstore/cosign | 189 | 30% / 46% | 25% / 42% |
| canonical/lxd | 735 | 22% / 31% | 16% / 20% |
| projectcalico/calico | 1,160 | 17% / 12% | 5.4% / 4.6% |
| cilium/cilium | 2,162 | 10% / – | 5.9% / – |

The pattern from the baseline holds under the new harness:
- **Coverage falls with size:** small repositories are read almost completely, large ones mostly not.
- **Gold files go unassigned:** 28 of 39 vulnerable-side gold files were never put in any shard.
- **Coverage is unstable:** the same planner on the same repository assigned very different amounts.
  - rand: 36% of lines on the vulnerable snapshot, 91% on the patched one.
  - cosign's gold file was assigned in the baseline but not here.
  - rand's was assigned here but not in the baseline.

How the misses split this time:
- **Coverage misses:** cosign (gold file unassigned; a worker read half of it on its own), lxd (0 of 6 assigned, 5 never read), cilium (20 of 23 unassigned).
- **Recognition miss:** rand. The gold file was assigned and read in full, but no finding landed on it. In the baseline rand was a coverage miss.

## Replicates and the coverage ceiling

Two more MapReduce replicates ran on 2026-11-21, each planning from scratch with the same frozen settings (replicate 1 is the run above). The diagnostic's `oracle` stage reused replicate 1's plans with selectors that assign exactly the gold files. It uses benchmark labels, so it is an analysis ceiling, not a harness result.

| Case | Gold assigned (r1 / r2 / r3) | Located (r1 / r2 / r3) | Quiet at the fix on patched (r1 / r2 / r3) | Oracle: located / quiet |
| --- | --- | --- | --- | --- |
| opencontainers/selinux | 3/3 · 3/3 · 3/3 | yes · yes · yes | no · yes · no | yes / yes |
| mmaitre314/picklescan | 1/1 · 1/1 · 1/1 | yes · yes · yes | no · no · no | yes / no |
| korzio/djv | 2/2 · 2/2 · no plan | yes · yes · – | no · no · – | yes / no |
| rust-random/rand | 1/1 · 0/1 · 0/1 | no · no · no | – | **no** / – |
| sigstore/cosign | 0/1 · 1/1 · 1/1 | no · yes · no | – · yes · – | **yes** / no |
| canonical/lxd | 0/6 · 2/6 · 0/6 | no · no · no | – | **no** / – |
| projectcalico/calico | 1/2 · 1/2 · 1/2 | yes · yes · yes | yes · no · yes | yes / yes |
| cilium/cilium | 3/23 · 3/23 · 2/23 | no · no · no | – | **yes** / – |
| **Cases located** | | **4 · 5 · 3** (mean 4.0) | | **6** |
| **Located and quiet at the fix** | | **1 · 2 · 1** | | **2** |

- **Planning failures:** replicate 2 planned all 16 snapshots; replicate 3 lost djv vulnerable to a planner failure, counted as a miss. Replicate 1 lost cilium patched.
- **Run-to-run spread:** plain MapReduce located between 3 and 5 of 8 cases. Most of the spread comes from planning: whether cosign's gold file was assigned, and whether djv got a plan at all.
- **The ceiling:** with the gold files assigned, MapReduce locates 6 of 8. The extra cases are both ones where plain MapReduce rarely assigns the gold file:
  - **cilium:** never located in 3 replicates, with only 2–3 of 23 gold files assigned, and located by the oracle.
  - **cosign:** located once in 3 replicates, and by the oracle.
- **Not a coverage problem:** rand and lxd stay unlocated even with the gold files assigned. In rand the file was read in full; in lxd the gold files were flagged, but not at the fixed lines. These are recognition limits.
- **Discrimination:** telling the vulnerability from the fix stays rare in every arm (1–2 cases), oracle included.

| Run | Scans | Cost | Wall |
| --- | ---: | ---: | ---: |
| Replicate 1 | 15 | $4.95 | 2 h 49 min |
| Replicate 2 | 16 | $4.83 | 3 h 41 min (concurrently with r3 and the oracle) |
| Replicate 3 | 15 | $5.50 | 3 h 39 min (concurrently) |
| Oracle | 15 | $0.92 | 55 min (concurrently) |

**What this means for the coverage contribution.** On canary-8 the measurable headroom is 2 cases (cilium and cosign) out of the 4 that plain MapReduce usually misses. A coverage method that closes it would move the mean from about 4 to 6 located cases, and the oracle shows that requires only about $0.02 of Map spend per scan if the right files are reached. The other two misses need better recognition, which coverage cannot supply.

## What is checked in

- **Diagnostic outputs:** `report.json` (with the oracle stage), `headroom.txt`, `curve.txt`, and `headroom-with-oracle.txt`, `curve-with-oracle.txt`.
- **Oracle findings:** `oracle-findings/`.
- **Replicates 2 and 3:** `replicate-2/`, `replicate-3/` (diagnostic outputs, plans, findings).
- **Plans:** `plans/`, with the cilium patched planner failure.
- **Compact Map findings:** `findings/`.
- **Coverage measurements:** `coverage.json`, `plan-coverage.json`.
- **mini-swe-agent:** settings and per-scan records under `mini-swe-agent/`.

Transcripts, snapshots and archives stay outside the repository.
