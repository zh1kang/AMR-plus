# Revised Agentic MapReduce evaluation plan

Date: 2026-11-10  
Status: The completion mode and evaluation scripts are implemented in local commit `458ca0c`. Initial development calibration covered one repository pair twice. See [development results](2026-11-10-mapreduce-calibration/RESULTS.md) for the readiness decision.

## 1. Objective and correction

Establish a working Agentic MapReduce baseline on VLoc, then measure whether the planner's decomposition omits relevant code and whether those omissions reduce localization performance. Keep the planner model-driven. Execute its frozen plan reproducibly. Use Luna in all stages initially, with no other harness in scope.

The previous campaign completed only 4 of 96 scans. Its 90 reservation denials, 30 truncation flags, and 38 rate-limit incidents establish an execution problem. They do not establish poor model reasoning or a defective Reduce stage. Preserve that campaign as an engineering diagnostic, not the headline research baseline.

Do not launch another large campaign until execution can carry representative plans through to completion. More interrupted observations cannot repair this validity problem.

The research questions are:

1. How much benchmark-relevant source does the planner select, and how does that change across independent plans for the same case?
2. Which apparent omissions come from the planner, which come from harness restrictions, and which are recovered by workers reading beyond their assigned candidates?
3. When execution finishes, how accurately does the full pipeline localize vulnerable files and avoid reports on the patched snapshot?
4. Does expanding coverage in the same harness improve localization, and what additional computation does it require?

This is a localization experiment. SWE-sweep patch generation, cross-harness comparisons, and a model sweep remain separate work.

## 2. Define what implementation is being evaluated

Before freezing the experiment, write a short implementation-fidelity matrix against the project's chosen Cognition primary source. Identify its exact version and distinguish documented behavior, reproduction choices, and unknowns. Do not claim an exact reproduction based only on the name Agentic MapReduce.

The current implementation expresses decomposition as lexical or supported AST selectors followed by deterministic signal batching. That representation is itself an experimental constraint. The planner also initially sees the first 80 inventory paths and is prompted to prefer one or two broad selectors. Record these choices rather than attributing their effects solely to the model.

Make the complete inventory browsable through pagination, with a compact summary in the initial prompt. The initial view must not be the only accessible view. Freeze the planner prompt and selector language after development. Any change to decomposition expressiveness is an algorithm variant and requires a separate version.

Workers currently have read access throughout the repository. Retain that behavior and record it. A file omitted from initial assignment is not necessarily inaccessible to a worker, so assignment recall is not a strict upper bound on final recall.

## 3. Fix execution before evaluating quality

| Current restriction or failure | Revised behavior | Justification and required evidence |
| --- | --- | --- |
| 85,000-token shared ceiling, 30 requests, 165-second deadline | Remove these as automatic termination settings for the primary completion-oriented experiment. Track consumption and checkpoint work. A campaign resource guard pauses scheduling without manufacturing an empty answer. | These values were not calibrated to the workload. Compute efficiency remains a reported outcome. A fixed-budget experiment comes later. |
| Serialized bytes treated as input tokens in admission decisions | Separate observed usage, estimated usage, and pending reservations. Use model-appropriate token counting where available and explicitly label estimates otherwise. | A conservative byte estimate must not masquerade as measured token consumption. Unknown usage remains unknown rather than zero. |
| First 100 matches per selector per file retained | Enumerate all matches with bounded memory, stream them into additional batches, and assign stable IDs. Exact duplicate work may be coalesced only with preserved provenance. | Bound memory and prompt size by batching, not by discarding later matches. |
| Files above 1 MB skipped and hidden/ignored paths excluded | Inventory the verified snapshot explicitly. Make all benchmark-relevant source eligible, including source in hidden or ignored directories. Read large files in ranges. | File size and ignore rules are implementation choices, not relevance judgments. Preserve root confinement and handle non-text or unsupported encodings explicitly. |
| Fixed 12 Map turns and three Reduce turns | Use resumable stage execution. Set per-request output/context limits and continuation policy from development evidence. Preserve unresolved candidates when a stage needs continuation. | A request must fit the model, but the whole investigation need not fit one short interaction. |
| Too many simultaneous requests | Use one provider-wide queue across all scans and stages, bounded concurrency, provider-directed waits, exponential backoff with jitter, and checkpoint recovery. | Rate limits constrain throughput. They should not silently change the scientific answer. |
| Partial output can resemble a completed empty report | Require a validated stage terminal state and an explicit disposition for every assigned candidate. Empty findings are valid only after selected work is accounted for. | Separate negative findings, model abstention, unresolved work, and infrastructure failure. |
| Reduce output loses provenance | Require each input finding ID to be retained, merged into a named output, or rejected with a reason. Preserve the raw inputs and output. | Enables auditing whether reduction changed a finding intentionally or lost it through a parsing or execution fault. |

Additional rules:

- Keep per-request context limits, regex compilation protections, filesystem confinement, and bounded-memory processing. They protect execution integrity. An exceeded limit must produce a visible status or lossless continuation, never an unreported omission.
- Keep evidence previews short if needed, but provide the full source location and accessible range reads. A clipped preview is not equivalent to inaccessible source.
- Do not silently substitute a lexical rule for an unsupported AST rule. Reject it explicitly and use a frozen, limited plan-repair policy. Log the original and repaired plans.
- Give each candidate a stable identifier, source range, selector provenance, shard assignment, and terminal disposition. Record actual files/ranges returned by read tools, including truncation, not merely requested paths.
- Checkpoint validated plans, queued and completed shards, worker state, findings, and reducer state. Resume unfinished work without regenerating the plan or rerunning successful shards.
- Infrastructure retries must reuse the same logical stage and input. Preserve every attempt, including uncertain provider consumption. A fresh model invocation after a partial response is a new attempt, not an invisible replay.
- Detect repeated no-progress loops. A model that cannot finish under the frozen continuation policy is a model/harness failure, not an infrastructure retry to repeat until successful.
- Calibrate the maximum continuation and repair policies on development cases. If they still bind materially, revise the protocol before the main campaign rather than assuming unlimited execution is feasible.

The primary mode has no intentionally tight total token budget. It still has a recorded resource forecast, operator cancellation, and a campaign pause threshold. A resource pause leaves the result pending. It does not count as either a correct negative or a localization miss.

## 4. Prove the repairs work

### Offline correctness checks

Use synthetic fixtures and fault injection before spending model calls:

1. Put a relevant match after match 100 and verify it reaches a completed worker assignment.
2. Put relevant source beyond 1 MB and in a hidden/ignored source path. Verify it remains eligible and readable.
3. Replay a saved plan on the same snapshot. Verify identical candidate IDs, coverage, and shard membership under the frozen batching policy.
4. Inject 429s, interrupted streams, and a restart after some shards finish. Verify recovery without dropped work or duplicate accepted findings.
5. Supply an empty but valid worker result, a malformed result, unresolved dispositions, and a missing reducer finding ID. Verify these produce distinct, correct statuses.
6. Exercise large output/context limits and pagination boundaries. Verify no source or candidates disappear at a boundary.
7. Test usage reconciliation with successful, failed, and unknown-usage requests. Separate waiting time from active model and tool time.
8. Verify scoring with known predictions, missing gold paths, duplicate paths, and unfinished runs. An interrupted empty output must not score as a completed clean patched scan.

Use the repository's required build, formatting, test, and strict Clippy gates when implementing. Document independently reproduced upstream failures separately.

### Development calibration

Use 12 cases from the already-exposed campaign, three from each original size quartile, covering available language and workload differences. Run both snapshots twice after repairs. This is 48 development scans, not evidence for the final baseline.

Also exercise at least two repositories above the former 128 MiB snapshot cutoff, selected by metadata before reading their outcomes. Designate their entire repositories as development data. This prevents the earlier size cap from becoming an untested assumption.

Use development observations to fix batch size, context handling, worker continuation, reducer continuation, global concurrency, and the resource forecast. Select settings for execution stability without tuning against gold-file scores. Do not change the planner to target named vulnerabilities.

Proceed only when:

- All lossless-enumeration and recovery tests pass.
- Every scheduled development candidate has an auditable disposition. No candidate is lost to a cap or queue failure.
- All infrastructure interruptions can be recovered, and all development scans reach an explicit valid terminal state. Unresolved model investigations remain visible and must be understood before scaling.
- Every input finding has an auditable reducer disposition.
- All size groups have been exercised successfully, including the former excluded size range.
- The final configuration, observed consumption distribution, and estimated campaign demand are written down.

These checks establish readiness, not a statistical guarantee of future reliability.

## 5. Separate the coverage measurements

For each vulnerable snapshot, maintain these sets outside the model environment:

- **G** — official scorer-filtered gold paths.
- **P** — gold paths physically present in the verified snapshot.
- **E** — present gold paths eligible under the documented source policy.
- **S** — eligible gold paths assigned by the planner's executed rules.
- **R** — present gold paths with source actually returned to a worker, including reads outside assigned files.
- **M** — gold paths reported by Map.
- **F** — gold paths retained in final predictions.

Report absence `G − P`, harness exclusions `P − E`, and planner assignment misses `E − S` separately. Also report excluded/unreadable source across all files, not only gold files.

The primary planner metric is per-case eligible-gold assignment recall, `|S| / |E|`, averaged across independent plans. Also report `|S| / |P|`, which exposes harness exclusions, and pooled file recall as a secondary summary. Mark empty denominators as undefined with counts, not perfect coverage.

Record candidate count, selected-file fraction, source volume selected, total workload, and repeat-to-repeat selection overlap. A planner selecting everything has perfect assignment recall but provides no filtering benefit. Evaluate coverage together with workload.

Do not treat these sets as a necessarily nested funnel. A worker may recover a file outside S through additional reads. A returned file is evidence of access, not proof of understanding. A model's “investigated” disposition is self-report, not proof of correctness.

Keep official scoring unchanged. Present-only and eligible-only analyses are diagnostics. Patch-derived gold can contain supporting edits and can omit other real issues, so file-label overlap is not a definitive vulnerability judgment. A report on a patched snapshot counts against the benchmark's negative criterion but is not automatically proven false in the real world.

## 6. Fresh sample and number of runs

### Population and sampling unit

The pinned manifest contains 500 cases from 290 repositories. Removing the 45 repositories exposed in the earlier campaign and Chrono pilot leaves 369 cases from 245 repositories, before adding the two large-repository development cases and checking availability.

Use a **repository-balanced held-out baseline**. This avoids treating many vulnerabilities from one repository as independent evidence.

1. Exclude every development repository, not just its selected case.
2. Remove the old 128 MiB eligibility cutoff. Verify availability and archive integrity, recording every unavailable input. Do not exclude a case because it appears difficult or expensive.
3. With a recorded seed, choose one case uniformly within each remaining repository to form the sampling frame.
4. Divide that frame into four quartiles by the larger unpacked size of its two snapshots.
5. Sample 30 repositories per quartile, for **120 distinct repositories and 120 case pairs**. Freeze the sample before model inference. Use stratum population weights in analysis.

If availability leaves too few repositories for this design, revise and freeze the sample-size plan before inference. Do not silently replace failed cases after observing outcomes. State explicitly that this estimand is repository-balanced over the held-out eligible population, not the official case-weighted full-benchmark leaderboard.

### Main baseline

Run **three independent full Plan → Map → Reduce executions per snapshot** on every case. This gives **120 × 2 × 3 = 720 full scans**.

Each execution generates a new plan in an isolated history. Keep model, prompts, tools, and continuation policies fixed. Save every plan and all provider sampling settings. If the provider does not offer controllable randomness, record that fact and use fresh independent invocations without claiming deterministic seeds.

Three repetitions provide a first measurement of within-case variability and stable versus intermittent omissions. They do not provide precise failure probabilities for each individual case. The independent sample size for generalization remains 120 repositories, not 720 scans or the number of files.

### Why 120 repositories?

For a bounded proportion near 50%, the simple independent-sample approximation gives a 95% margin of about `1.96 × 0.5 / sqrt(120) = 0.089`, or nine percentage points. This is appropriate for identifying substantial baseline weaknesses, not differences of a few points. Stratification, missingness, and the observed distribution affect the actual interval.

Report repository-level, size-stratified bootstrap intervals for means and paired differences, keeping both snapshots and all repetitions together. Include finite-sample binary intervals where an all-zero bootstrap would be misleading. Do not treat repeated runs as independent repositories or select the best of three.

Freeze this sample size before examining held-out quality scores. Do not extend the sample until a desired result becomes significant. If the resulting uncertainty is too wide, report that limitation and design a subsequent experiment.

### Resource feasibility

720 scans is a proposed design, not an instruction to start spending immediately. First project its token and elapsed-time distribution from repaired development runs by size stratum, including continuations and retries. If it is infeasible, revise the sample or target precision openly before the held-out campaign. Do not preserve the nominal sample size by imposing hidden early termination.

## 7. Test whether omitted coverage matters

In a preselected, size-stratified subset of **40 held-out case pairs**, compare the main baseline's first repetition with a coverage-expanded variant of the **same harness**. Select the subset and repetition ordinal before observing results.

For the expanded variant:

- Replay the frozen plan and retain its original candidate assignments.
- Add deterministic source chunks covering eligible source files that received no assignment. Use all unselected eligible files, not gold-guided additions.
- Run the original and additional workers with the same model, task, tools, and completion policy. Preserve the original workers' completed artifacts when the execution is a strict additive extension.
- Reduce the combined findings in a fresh reducer invocation. Keep baseline findings and output immutable.
- Use the same expansion rule on both vulnerable and patched snapshots.

This requires up to **80 additional scan variants**, with original work reusable under the defined additive policy. It is a targeted file-omission intervention. It does not test missed regions within an already-selected file.

Measure paired changes in File F1, benchmark negative behavior on patched snapshots, additional source coverage, and computation. Improvement supports the proposition that supplementing omitted files helps this configured pipeline. No improvement does not prove omissions are harmless, because added workers can still fail to recognize the issue.

The expanded arm receives more work and generally more compute. It is not a compute-matched comparison, and its effect must not be described as the pure causal effect of planner intelligence. Forty paired repositories support a diagnostic comparison of substantial effects. Report uncertainty and treat small or inconclusive differences accordingly.

For a separate estimate of downstream randomness, preselect 12 of these cases, three per size quartile, and rerun Map/Reduce once with the baseline's first plan frozen on each snapshot. These **24 replay executions** help distinguish changing plans from changing worker/reducer outputs. They are diagnostic, not additional independent cases.

## 8. Scoring, missingness, and launch safeguards

Report four distinct outcome groups:

| Group | Required measures |
| --- | --- |
| Planner behavior | Macro assignment recall, total eligibility loss, candidate workload, repeat variability, and worker recovery outside assignments |
| Completed pipeline quality | Official vulnerable File F1, precision/recall, patched negative rate, and paired localized-and-clear rate |
| Execution reliability | Valid terminal states, unresolved model work, infrastructure interruptions, resumptions, and permanent failures by stage and size |
| Efficiency | Observed tokens by stage, unknown usage, requests, active execution time, queue/backoff time, and source volume investigated |

Model abstentions and valid empty answers are scored according to the benchmark. For unresolved executions, do not claim their hypothetical completed answer was empty or correct. Report the operational all-attempt score separately, with failures counted as zero where appropriate, and report complete-case scores with their selection limitation.

For bounded metrics such as F1, also give all-sample worst/best bounds by assigning unresolved observations 0 and 1, using the frozen weights. This exposes how much missingness can change the conclusion without assuming missingness is random.

Aim for no unresolved infrastructure failures. If their weighted share exceeds **2% overall or in either phase/any size stratum**, pause the campaign and fix execution before interpreting quality. The 2% threshold limits the corresponding worst/best mean-score uncertainty to at most two percentage points for that group. It does not permit silent truncation or justify ignoring missing cases.

Start the held-out schedule with two cases per size quartile and inspect execution telemetry only. These eight cases remain in the frozen sample. If a semantic harness change is needed, declare a new protocol version and rerun affected evaluations consistently. Scheduling and retry changes may preserve artifacts only when they do not change logical model inputs or accepted outputs, and must be documented.

Freeze and record before launch:

- Harness and benchmark commits, artifact schema, model identifier, prompt and tool versions, and scorer version.
- Sampling seed, development exclusions, availability ledger, case IDs, and stratum weights.
- Continuation, malformed-output repair, retry, and no-progress policies.
- Identical task wording for paired snapshots, opaque roots, and isolation of gold labels, advisories, patches, and phase identities from agents.
- Randomized/interleaved scheduling across cases, phases, and repetitions to reduce provider-time confounding. Keep the model version stable where possible and log any drift.
- Planned analyses and the coverage-expansion subset. No headline comparison to the old failed campaign as though only one variable changed.

## 9. Deliverables and implementation order

1. **Coverage and fidelity audit** — inventory policy, planner representation, prompt constraints, observed losses, and source-fidelity matrix.
2. **Lossless execution changes** — complete selector enumeration, accessible large source, stable candidate IDs, and paginated inventory.
3. **Recovery and accounting changes** — provider-wide scheduling, resumable stages, truthful usage accounting, and complete disposition tracking.
4. **Verified development report** — correctness checks, representative completed scans, frozen settings, and campaign resource forecast.
5. **Frozen evaluation package** — protocol, held-out sample, ablation/replay subsets, scorer checks, and runnable evaluation commands.
6. **Baseline report** — repository-level uncertainty, planner coverage/workload, completed quality, unresolved-result bounds, expansion comparison, and explicit limits on attribution.

Store immutable raw artifacts in a durable experiment directory outside `/tmp`, with attempt histories and content hashes. Keep source snapshots and transcripts out of the source-code repository. Commit the protocol, configuration, analysis code, and compact result tables when implementation is requested. Preserve the previous experiment unchanged.

The first implementation step is the coverage/recovery work followed by development calibration. The 720-run baseline begins only after those gates pass.

## Evidence used to draft this plan

- [Previous results](2026-11-10-mapreduce-baseline/RESULTS.md) and [previous protocol](2026-11-10-mapreduce-baseline/PROTOCOL.md).
- [Frozen prior sample](2026-11-10-mapreduce-baseline/sample.json) and [aggregate diagnostics](2026-11-10-mapreduce-baseline/summary.json).
- Local harness inspection of `plan.rs`, `selectors.rs`, `shard.rs`, `budget.rs`, `agent.rs`, and `orchestrator.rs` under `crates/lib/src/amr/`.
- Local pinned VLoc manifest and official scorer under `<vloc>/`. Counts above were checked against that manifest. This document does not claim that implementation fidelity to Cognition has already been verified.
