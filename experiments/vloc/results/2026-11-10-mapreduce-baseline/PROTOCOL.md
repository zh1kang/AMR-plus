# VLoc baseline protocol

Frozen before inference on November 10, 2026.

The target is the end-to-end file-localization performance of the current Agentic MapReduce harness with GPT-6 Luna under fixed limits. The evaluation uses the official VLoc file scorer with the harness's native read-only tools and run limits. It measures this configuration rather than reproducing the leaderboard's tool budget.

## Sample

Draw 48 cases with seed 20261110, 12 from each quartile of maximum unpacked snapshot size. The eligible population is 462 of the 500 manifest rows. Both snapshots must be at most 128 MiB unpacked. Exclude the previous Chrono pilot repository and the unavailable repository. The fixed sample contains 44 repositories. Keep failures in the sample and record availability. Use the paired vulnerable and patched snapshots for each case, with a fresh planner and no cache sharing.

A sample of 48 gives roughly ±14 percentage points for a proportion near 50% under simple random sampling. The measured intervals use size-stratified estimates with repository-cluster resampling. One run per snapshot measures performance across cases and includes the randomness of one planning and worker draw per case. It does not estimate repeatability on individual cases. Results apply to the eligible population and are most useful for detecting large performance gaps.

## Inputs and run limits

Verify both snapshots against the pinned benchmark manifest. Use opaque scan roots and randomize run order. Provide the same generic CWE description to both snapshots. Keep advisory text, patch data, gold paths, and phase labels outside the scan roots. Limit the task to read-only source localization and collect file predictions and aggregate stage metrics.

Use the same model in every stage. The settings in sample.json are frozen. A Map worker can take up to 12 turns, and the harness groups at most 10 signals per shard. The run allows at most two concurrent Map workers, 30 provider requests, 85,000 reserved tokens, and 165 seconds of model-call time. Use the standard harness stop reasons. Do not rerun a completed or budget-limited trial. Record infrastructure failures separately.

## Outcomes

- Primary vulnerable outcome is macro File F1 across attempted cases, with incomplete runs assigned zero. Report official file precision and recall, coverage completion, and the corresponding complete-case scores separately.
- Primary patched outcome is the proportion of attempted runs that completed with an empty file list. Report incomplete runs and completed runs with predictions separately. Also show the clean fraction among completed runs.
- Report stratum-weighted point estimates and repository-cluster bootstrap intervals. Use 5,000 seeded bootstrap draws with a shared random weight per repository and reweight each size quartile to its manifest population share. For rare binary outcomes, show a Wilson interval alongside the bootstrap interval to avoid a zero-width interval.
- Diagnose vulnerable results using the counts of official gold files present, selected, reported by Map, and returned after Reduce. Report recall and File F1 with present-only gold as sensitivity metrics. Keep those separate from official scores. Treat patch-derived labels as benchmark labels, since a changed file can be a supporting edit.
- The paired experiment gives a baseline and failure breakdown. It does not identify the causal effect of the model, the planner, or a scheduling policy. A later experiment can hold the model and total budget fixed and vary candidate selection.

SWE-sweep requires patch output and is outside this file-localization evaluation.

## Scheduler adjustment

The campaign initially allowed eight scans to run simultaneously. After observing repeated HTTP 429 responses, the scheduler paused new launches, drained the active trials, and resumed the same sample at three simultaneous scans. Model and per-scan settings stayed fixed. All trials launched before the adjustment remain in the main analysis and receive an initial-cohort flag. This adjustment was operational and is not a randomized comparison of scheduler settings.

## Reproduce the analysis

The sample lists every case ID and pins the harness, benchmark, and manifest. The raw harness artifacts stayed in a temporary run directory. The saved per-trial results contain scores and stage counts for analysis without the source excerpts or model transcripts.

For a fresh replication, build the pinned harness and run the evaluator with the pinned VLoc checkout and a new working directory. Use three simultaneous scans to match the resumed scheduler.

```bash
python3.11 run.py --benchmark /path/to/vloc-checkout \
  --harness /path/to/mapreduce-checkout --agent /path/to/agent \
  --work /tmp/vloc-baseline-replication --parallel 3

python3.11 analyze.py --records /tmp/vloc-baseline-replication/records \
  --output /tmp/vloc-baseline-replication-results
```
