# VLoc Bench pilot, November 10, 2026

Ran one official VLoc case (`9hCXYau5`, `chronotope/chrono`, CWE-476) with GPT-6 Luna. Both pinned source snapshots passed the benchmark downloader's content verification. The harness received the generic weakness description and the same read-only review instructions for both snapshots. Gold labels and advisory information stayed outside the scan roots.

| Trial | Completion | File predictions | VLoc result | Requests | Reported tokens |
| --- | --- | ---: | --- | ---: | ---: |
| Vulnerable snapshot | Complete | 0 | Precision, recall, and File F1 all 0.000 | 9 | 23,419 |
| Patched snapshot, initial run | Incomplete | 0 | Unscored. The worker reached its six-turn cap before submitting. | 11 | 24,417 |
| Patched snapshot, saved-plan retry | Complete | 0 | True negative on this case | 7 | 23,142 |

On the vulnerable snapshot the planner selected four files, including **2 of 13** gold files. Map produced no findings, so there was nothing for Reduce to synthesize. The patched snapshot selected 12 files into one shard. The retry reproduced that shard byte-for-byte, skipped planning, and raised the worker limit from six to 12 turns. Its outcome is a diagnostic follow-up with a different turn budget.

The campaign used 27 requests and 70,978 provider-reported tokens. The subscription endpoint did not report dollar cost. All three reports recorded unchanged source snapshots.

## Configuration and interpretation

- Harness commit `109ce90bcb2e67b5212102e3b4f9ffe41fb389b6`.
- [VLoc manifest and scorer](https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark/tree/fa50b671aa0b954d73691d6ef8d592d42a2ac1e0).
- Initial runs used fresh plans, at most two workers concurrently, and 18 signals per shard. Each run had limits of 75,000 reserved tokens, 30 requests, and 150 seconds. The same limits applied to the retry.
- File predictions were evaluated with VLoc's scorer. This pilot used MapReduce's tools and budgets and treated incomplete runs as unscored, so the result should not be compared directly with the leaderboard. A single pair is diagnostic rather than an estimate of aggregate performance.
- SWE-sweep requires a patch for its evaluator. The current read-only localization harness has no patch submission path. [SWE-sweep evaluator](https://github.com/facebookresearch/swe-sweep#evaluate-a-single-task)

[Machine-readable results and pinned snapshot commits](results.json)
