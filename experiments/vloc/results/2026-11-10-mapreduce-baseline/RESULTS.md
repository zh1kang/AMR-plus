# Agentic MapReduce baseline on VLoc Bench

GPT-6 Luna ran on 48 fixed benchmark cases across 44 repositories. The campaign accounted for 96 snapshot trials. 0 trials lacked a verified input. The sample covers the eligible 462 of 500 cases under the 128 MiB snapshot limit, excluding the pilot repository and the unavailable repository.

## Baseline outcomes

| Outcome | Size-weighted estimate | 95% interval |
| --- | ---: | ---: |
| Vulnerable macro File F1, incomplete runs scored zero | 0.0000 | Degenerate across resamples |
| Vulnerable runs with any scored gold hit | 0.0% | 0.0%–7.4% (Wilson) |
| Vulnerable runs completed | 4.1% | 0.6%–11.6% |
| Patched runs completed | 4.1% | 0.6%–11.8% |
| Patched runs completed with zero predictions | 4.1% | 0.6%–11.8% |
| Patched runs completed with predictions | 0.0% | 0.0%–7.4% (Wilson) |
| Cases with a gold hit and a completed clean patched run | 0.0% | 0.0%–7.4% (Wilson) |

The harness completed **2/48** vulnerable scans and **2/48** patched scans. It scored a gold hit on **0/48** vulnerable trials and completed a clean patched scan on **2/48** trials. **0/48** pairs did both.

Among completed vulnerable runs, macro File F1 was **0.0000** (2 completed, including 2 empty submissions). Scoring partial predictions as a sensitivity check gave macro File F1 **0.0028** across all attempted vulnerable trials. 3 vulnerable reports contained at least one prediction, including partial reports.

Intervals use repository-cluster resampling with size-stratum weights. Wilson intervals for rare binary outcomes are approximate and unweighted. An all-zero File F1 sample produces a degenerate bootstrap interval. Use the interval for the fraction of cases with a scored gold hit to assess how much uncertainty remains.

## Where the pipeline lost coverage

| Vulnerable gold-file funnel | Count |
| --- | ---: |
| Official labels | 332 |
| Present in the vulnerable snapshot | 288 |
| Selected by the planner-generated rules | 154 |
| Reported by Map, including incomplete runs | 2 |
| Returned in the final report, including incomplete runs | 1 |

Selectors matched **53.5%** of present gold paths. 11 cases had at least one gold path absent from the vulnerable snapshot. Present-only macro File F1 was **0.0000** with incomplete runs scored zero. Gold-path matches use the benchmark labels, which can include supporting edits.

The shared token reservation check denied a request in **90/96** trials. HTTP 429 appeared in **38** trials. Selector truncation was recorded in **30** incomplete trials. These categories overlap.

| Scheduler cohort | Attempts | Completed | HTTP 429 | Token reservation denied |
| --- | ---: | ---: | ---: | ---: |
| Initial, up to eight scans | 56 | 1 | 38 | 53 |
| Resumed, up to three scans | 40 | 3 | 0 | 37 |

Scheduler cohorts are chronological and contain different cases. Their comparison is descriptive. Trials with a reservation denial finished with a median of 60,674 reported tokens. Admission also reserves estimated input and output for pending requests, so the reported total can sit below the 85,000-token ceiling.

## Size strata

| Max unpacked snapshot size | Vulnerable completion | Vulnerable macro File F1 | Patched completion | Patched clear |
| --- | ---: | ---: | ---: | ---: |
| 10–598 KiB | 2/12 | 0.0000 | 2/12 | 2/12 |
| 601–6,558 KiB | 0/12 | 0.0000 | 0/12 | 0/12 |
| 6,693–29,493 KiB | 0/12 | 0.0000 | 0/12 | 0/12 |
| 29,567–128,474 KiB | 0/12 | 0.0000 | 0/12 | 0/12 |

## Interpretation

This campaign establishes the current budgeted harness baseline. Only four scans finished, all in the smallest size stratum. Counting partial predictions changes the vulnerable macro File F1 by less than 0.003. The dominant observed bottleneck is completing the selected work under the reservation policy, with additional losses at candidate selection. Two completed vulnerable scans are insufficient to estimate Luna's localization quality independently of the harness.

## Scope and provenance

The campaign recorded **1,981** provider requests and **5,308,631** reported tokens. 59 requests had unreported usage. The subscription endpoint did not report a dollar cost.

Harness commit `109ce90bcb2e67b5212102e3b4f9ffe41fb389b6`. Benchmark commit `fa50b671aa0b954d73691d6ef8d592d42a2ac1e0`. The official file scorer ran outside the model environment. Different tools and budgets make these results a separate baseline from the published VLoc leaderboard.

[Protocol](PROTOCOL.md) · [Frozen sample](sample.json) · [Aggregate results](summary.json) · [Per-trial results](trials.json)
