# VLoc completion mode development results

The initial Luna calibration completed three of four scans on one verified development repository. The fourth scan remained unresolved after a worker cited paths that did not exist in the snapshot. The readiness gate rejected held-out sampling. The remaining 52 development scans and the 720-scan held-out campaign have not run.

| Snapshot and repetition | Status | Map shards | Reported tokens | Wall seconds | Official score |
| --- | --- | ---: | ---: | ---: | --- |
| Vulnerable 1 | Complete | 4 | 93,172 | 79 | File F1 0 |
| Vulnerable 2 | Complete | 2 | 72,665 | 54 | File F1 0 |
| Patched 1 | Complete | 2 | 40,231 | 36 | True negative |
| Patched 2 | Unresolved | 8 | 250,579 | 198 | Unscored |

The two vulnerable plans each assigned one of the three eligible gold files. Neither produced a Map finding. The first vulnerable execution consumed more tokens than the old 85,000-token ceiling and still completed. This case demonstrates both planner omission and a localization miss after completed work. One repository cannot establish their prevalence.

The second patched plan produced eight shards. Seven completed. The remaining worker returned all ten candidate dispositions but included seven findings with nonexistent file paths. The harness retained valid partial findings and marked the overall report incomplete. This scan used more than six times the tokens of the first patched repetition. The sample is too narrow to forecast the larger campaign.

The development sample is frozen at 14 case pairs and two repetitions. The next calibration step is to make invalid finding paths easier to diagnose, evaluate a bounded output correction policy on development data, and test completion and resource use across size strata before freezing the held-out sample.

## Implementation and verification

- Local commit `458ca0c` adds completion mode, lossless match enumeration, paginated inventory and source reads, provider queuing and retry, stage checkpoint recovery, and the evaluation runner and summarizer.
- The live pilot used a development build identified by the binary hash in `binary.json`. The final commit additionally records a checkpoint schema version and rejects conflicting fixed-budget flags in completion mode.
- Offline tests cover ignored visible files above 1 MB, matches past 100, shard replay after an interruption, provider rate-limit retry, and reducer dispositions. The full workspace suite reported the same 37 failing test names on the previous commit and the implementation commit in this environment.
- Hidden paths remain excluded by the existing read scope. Selector matches and the serialized work queue still occupy memory, although active workers are bounded. Process restart resumes from completed stage artifacts. It reruns unfinished stages and does not restore their in-flight conversations.

[Frozen development sample](sample.json) · [Aggregate results](summary.json) · [Per-scan records](records)
