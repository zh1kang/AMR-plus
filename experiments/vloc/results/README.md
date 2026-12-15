# VLoc results

Evaluation runs of the Agentic MapReduce harness and a single-agent baseline on [VLoc Bench](https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark) (commit `fa50b67`), listed in the order they ran. Runs through 2026-11-11 used the ChatGPT subscription, so no API bill accrued; the 2026-11-13 run used Sail Research's API. Where dollar figures appear, they are reported tokens priced at API rates. [EVALUATION_PLAN.md](EVALUATION_PLAN.md) is the evaluation plan written after the first baseline.

| Run | Question | Headline |
| --- | --- | --- |
| [2026-11-10 pilot](2026-11-10-pilot/README.md) | Does one VLoc pair run end to end? | The vulnerable scan completed with no prediction. The patched scan completed on a saved-plan retry. |
| [2026-11-10 MapReduce baseline](2026-11-10-mapreduce-baseline/RESULTS.md) | Budgeted MapReduce, 48 cases | 4 of 96 scans completed and file F1 was 0. A 30-request, 85,000-token budget stopped the scans after a few shards. |
| [2026-11-10 completion calibration](2026-11-10-mapreduce-calibration/RESULTS.md) | Completion mode, which runs the whole queue | 3 of 4 scans on one repository completed. Map assigned and read the vulnerable file and found nothing. |
| [2026-11-11 single-agent canary](2026-11-11-single-agent-canary/RESULTS.md) | One mini-swe-agent agent at $0.10 per scan, 10 cases | gpt-5.6-luna file F1 0.11, gpt-6-luna 0.00. Neither names fixed files more often on vulnerable than on patched code. |
| [2026-11-11 coverage diagnostic](2026-11-11-mapreduce-coverage-diagnostic/RESULTS.md) | How much can better coverage recover over plain MapReduce? | The planner selected 21 of 50 gold files, and the queue reaches most of them only after hundreds of shards. With the gold files assigned, mappers localized and discriminated 1 (gpt-6-luna) or 2 (gpt-5.6-luna) of 10 cases. Plain MapReduce at $0.10 reaches neither of those two. |
| [2026-11-13 DeepSeek plain baseline](2026-11-13-deepseek-plain-baseline/RESULTS.md) | Plain full-queue MapReduce and a single agent with DeepSeek V4.1 Flash, 8 cases | MapReduce, run to completion on all 15 scans, located 3 of 7 planned cases (selinux, picklescan, djv) but flagged the fix on every patched run. Completed runs read 93–100% of source in small repositories but only 4–20% in lxd, calico and cilium, and 27 of 37 vulnerable-side gold files were never assigned. The single agent named a gold file in 6 of 16 vulnerable scans and was clean on 4 of 16 patched scans, and 14 of 32 scans hit the step limit. |
| [2026-11-20 frozen canary-8](2026-11-20-frozen-canary8/RESULTS.md) | The 8 canary cases under the frozen protocol in `evals/README.md` | MapReduce located 4 of 8 cases and stayed quiet at the fix on 1 (calico); 28 of 39 vulnerable-side gold files were never assigned. mini-swe-agent named a gold file in 6 of 16 vulnerable scans. MapReduce took 2 h 49 min, down from about 2 days. |

## Takeaways for the coverage-ledger proposal

- Plain MapReduce loses gold files at selection (lexical selectors over API names) and through path-ordered queues that a fixed budget cuts off. Up to half of queued candidates are test files.
- Mapper recognition caps the gain from better coverage. With the gold files assigned, gpt-5.6-luna localized the vulnerability without flagging the fix in 2 of 10 cases (calico, cosign). Plain MapReduce at $0.10 per scan localizes neither. So the measured headroom is 2 cases, too few to establish a rate.
- To show the contribution's effect, first find the cases a mapper can recognize. Use the cheap oracle stage of [`coverage_diagnostic.py`](../coverage_diagnostic.py), at about $0.05–0.15 per case. Then compare plain and ledger-directed MapReduce at equal budgets on those cases, and report all cases as well.

## What is checked in

Summaries, per-scan scores and predictions, saved plans, the per-file coverage ledger, and compact Map findings. Model transcripts, source snapshots, benchmark archives and code evidence stay outside the repository. Local paths are relative to the original work directories.
