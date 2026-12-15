# Failure modes of AMR and AMR+ from saved traces

This is an offline analysis of saved runs.
No model API was called and no run was changed.
AMR is our implementation of the Agentic MapReduce pipeline: Plan, Select and batch, Map, Reduce.
AMR+ is AMR with one ledger-guided feedback round and a second Reduce run.
Every number here uses direct scoring: the findings of one run, deduplicated by file, start line and CWE, go through the RealVuln matcher.
With direct scoring AMR matches 295 of the 695 held-out labels and AMR+ matches 309; the common merge of the equal-spend table gives 292 and 304.

## 0. Summary for the paper

Use these numbers for RQ3 and for the feedback analysis; sections 5 to 9 hold the full tables.

**Held-out cohort (16 repositories, 695 labels, one run each).**

| Where the label is lost | AMR, 400 misses | AMR+, 386 misses |
|---|---:|---:|
| Lines not reached: no finding states the flaw, no recorded read near the label | 44 (11.0%) | 39 (10.1%) |
| Lines read, flaw not reported | 171 (42.8%) | 162 (42.0%) |
| Flaw reported, not scored (CWE not accepted, start line outside 10 lines, or another place of the same data flow) | 153 (38.2%) | 160 (41.5%) |
| Flaw reported at Map, dropped by Reduce | 32 (8.0%) | 25 (6.5%) |

- The development cohort gives the same main pattern: 41.7% of its misses are "lines read, flaw not reported" and 11.3% are "lines not reached".
- The development cohort also has 205 misses (19.3%) in two runs without a plan; the held-out cohort has none.
- "Flaw reported, not scored" is 24.6% of the development misses and 38.2% of the held-out AMR misses.
  Most of it is a finding within 10 lines of the label with a CWE outside the accepted set (97 of 153 in held-out AMR).
- Under the two coverage definitions, held-out AMR has 45 misses (11.2%) with no recorded read and 85 (21.2%) in a file that the plan did not assign.
  Name the definition with each number.
- The feedback round gains 18 labels and loses 4.
  A follow-up worker's new finding gives 8 of the gains.
  The other 10 were strict matches in the first-pass Map output that the first Reduce run dropped and the second Reduce run kept.
  The second Reduce run rejected all 4 lost labels as duplicates.

**Limits to state with these numbers.**

- A recorded read shows that the lines were returned to a worker.
  It does not show that the model considered the flaw.
- A script decides only 26 of the 400 held-out AMR misses.
  The other modes need the verdict "does a finding state the labelled flaw", which 4 model readers gave, one reader for each label.
  A blind second pass on 40 labels agreed on reported against not reported in 36.
- The development verdicts come from the project's saved model judge, so a difference between the cohorts in these modes can come from the judge.
- The counts of "flaw reported, not scored" are lower limits (section 12).
- The held-out cohort has one run for each repository, so the shares have no variance estimate.
- No person read the traces.

## 1. Inputs

- RealVuln checkout at commit `015244597a86d107f86f9574f9eda6d20928f156`.
- Development cohort: 8 repositories, 3 runs each, 1,554 run-label pairs, saved outputs in `experiments/realvuln/results/2026-11-23-frozen-baseline/`.
- Saved root-cause verdicts for the development cohort: `experiments/realvuln/results/2026-11-29-judged-recall/verdicts.json`.
- Held-out cohort: 16 repositories, 695 labels, one run each, full traces in `RUNS/heldout/amr` (AMR) and `RUNS/heldout/amr-fb` (AMR+).
- `RUNS/` stands for the folder of the full run traces, which are not in the repository; every trace path in these files starts with it.
- Secondary, script level only: the second repetition on 8 held-out repositories (`RUNS/heldout/amr2`, `RUNS/heldout/amr2-fb`) and 3 development repositories under the held-out protocol (`RUNS/dev-fb/amr`, `RUNS/dev-fb/amr-fb`).
- The raw traces of the development campaign were not available for this analysis.
- For that reason the development numbers come from the saved records, the saved read ranges and the saved verdicts.

## 2. Files

Scripts, in `evals/realvuln/analysis/`:

- `miss_modes.py` - the attribution script.
- `test_miss_modes.py` - 32 unit tests.
- `reading_packets.py`, `merge_readings.py`, `second_pass.py`, `report_modes.py` - helpers for the reader pass and for the summary tables.

Results, in this folder:

- `development/rows.jsonl`, `development/tables.md` - development cohort, from saved outputs.
- `heldout/rows.jsonl`, `heldout/tables.md`, `heldout/transitions.jsonl`, `heldout/operations.json`, `heldout/digests/` - held-out AMR and AMR+.
- `heldout/READER_RULES.md`, `heldout/reading/`, `heldout/readings.jsonl` - the written rules, the packets, the reader output and the second pass.
- `heldout/second-repetition/`, `development/heldout-protocol/` - the secondary runs.
- `summary/modes.md`, `summary/feedback.md`, `summary/operations.md` - tables across cohorts, with example traces for each mode.

## 3. Commands

All commands run from the repository root with `PYTHONDONTWRITEBYTECODE=1` and no provider key in the environment.
The deterministic steps give the committed `development/` and `heldout/` tables, rows, transitions, operations and digests byte for byte, after the absolute path of the traces is replaced with `RUNS/`.
The reader pass is the work of model readers, and a new reader pass can give other verdicts.

```
RV=/path/to/realvuln            # RealVuln at the pinned commit
RUNS=/path/to/run-traces        # full run folders, not in the repository
H=$RUNS/heldout
DV=$RUNS/dev-fb
D=experiments/realvuln/results
AN=evals/realvuln/analysis
OUT=results/failure-modes

# Unit tests
REALVULN=$RV python3 -m unittest discover -s $AN -p 'test_miss_modes.py'

# Development table (section 5) and development modes
python3 $AN/miss_modes.py saved --realvuln $RV \
  --records $D/2026-11-23-frozen-baseline/records/mapreduce \
  --reads $D/2026-11-23-frozen-baseline/miss/mapreduce-reads.json \
  --stages $D/2026-11-23-frozen-baseline/miss/miss-breakdown.json \
  --verdicts $D/2026-11-29-judged-recall/verdicts.json --name development --out $OUT/development

# Reader packets (before the reader pass), then the readings file (after it)
python3 $AN/reading_packets.py --realvuln $RV --first $H/amr --feedback $H/amr-fb --readers 4 --out $OUT/heldout/reading
python3 $AN/merge_readings.py --reading $OUT/heldout/reading --out $OUT/heldout/readings.jsonl

# Held-out tables for AMR and AMR+ (sections 6 to 8), rows, transitions, operations and digests
python3 $AN/miss_modes.py attribute --realvuln $RV --work $H/amr $H/amr-fb \
  --readings $OUT/heldout/readings.jsonl --digests --out $OUT/heldout

# Secondary runs, script level
python3 $AN/miss_modes.py attribute --realvuln $RV --work $H/amr2 $H/amr2-fb \
  --readings $OUT/heldout/readings.jsonl --digests --out $OUT/heldout/second-repetition
python3 $AN/miss_modes.py attribute --realvuln $RV --work $DV/amr $DV/amr-fb --digests --out $OUT/development/heldout-protocol

# Second pass: the sample and the agreement
python3 $AN/second_pass.py sample --reading $OUT/heldout/reading --out $OUT/heldout/reading/second-pass
python3 $AN/second_pass.py compare --reading $OUT/heldout/reading --second $OUT/heldout/reading/second-pass.jsonl

# Summary tables: final modes for each cohort and arm, feedback round, operations
python3 $AN/report_modes.py --group "Development AMR=$OUT/development/rows.jsonl" \
  --group "Held-out AMR=$OUT/heldout/rows.jsonl:amr" --group "Held-out AMR+=$OUT/heldout/rows.jsonl:amr-fb" \
  --transitions $OUT/heldout/transitions.jsonl $OUT/heldout/second-repetition/transitions.jsonl \
  --operations $OUT/heldout/operations.json $OUT/heldout/second-repetition/operations.json \
    "development-repositories=$OUT/development/heldout-protocol/operations.json" \
  --saved-records $D/2026-11-23-frozen-baseline/records/mapreduce --work-root $H --out $OUT/summary
```

For a new work directory of the same layout, run `miss_modes.py attribute --realvuln $RV --work <first pass> <feedback> --digests --out <folder>`.
Two work directories with the same folder name must go into two calls, because the folder name is the key of a run.
Without `--readings` the script gives the two category tables, the script-decided modes, the feedback transitions and the operations, and it marks the reader-decided modes as `unjudged`.

## 4. Method

### 4.1 Scoring rule

The script uses the parser and the matcher of the RealVuln checkout, with no change.
A finding matches a label when it is in the same file, its start line is within 10 lines of the label's range (primary or acceptable location) and its CWE is in the accepted set.
The matcher gives one finding to one label.
Findings are those of `results.json` and `map-results.json` of the run folder, which the runner wrote after its deduplication by file, start line and CWE.
For the saved development records the script repeats that deduplication from `record.json`.
In each run the script compares its matched labels with `scores.final.matched_labels` of the record.
The difference is 0 labels in the development cohort, in held-out AMR, in held-out AMR+ and in the four secondary runs.

### 4.2 Order of checks

The script decides one outcome for each scoring label of each run, in this order.

1. Matched: the strict matcher gives the label a final finding.
2. Final location match with a rejected CWE: a one-to-one match of the final findings by location only gives the label a finding.
3. Map location match absent from the final report: the same location-only match on the Map output gives the label a finding.
4. No plan: the last attempt has no `files.json`.
5. Nearby read: a recorded FileRead range of a worker is within 10 lines of an accepted location.
6. No recorded read, with its cause: the file is out of scope, or no selector matched it, or its shard did not finish, or its shard did not read the lines.

The observed-read definition keeps steps 5 and 6 as they are.
The assignment-based definition replaces steps 5 and 6: not assigned (no selector matched a file of the label), assigned and no shard of the file complete, assigned and a shard complete.
The two definitions differ only for the misses without a location match.

### 4.3 What is reused and what is changed

- Reused from `experiments/realvuln/realvuln.py` of the project repository: the deduplication by file, start line and CWE, and the Semgrep form of the findings.
- Changed: the copy in `miss_modes.py` does not check that the file and the line exist in the snapshot, because it is used only for saved records, where the score check finds a difference.
- Reused from `experiments/realvuln/results/2026-11-23-frozen-baseline/miss_breakdown.py` (the script of the earlier build): the order found, wrong CWE, Reduce dropped, and then the stage of each location; the location-only one-to-one match; the read window of 10 lines.
- Changed: the script reads the artifact layout of the current binary (`shard-NNNN.json`, `refine-NNNN.json`, `reduce-NNNN.json`, `files.json`, `shards.json`).
- Changed: in a feedback run, a first-pass shard that did not complete has no reads in the feedback attempt, so the script takes its reads from the parent run.
- Added: the assignment-based definition, the evidence fields, the Reduce decision of each Map finding, the script-decided modes, the merge with reader verdicts, the feedback transitions and the operations.
- For the saved development outputs, the split of the 125 unread labels into not selected, out of scope and lines not read comes from the saved `miss-breakdown.json`, because the saved read file lists only the selected files.

### 4.4 Evidence fields of a row

Each row of `rows.jsonl` holds: plan present, the status of the label's file in the plan, the signals near the label and their shards, the status and turn count of those shards, the workers with a read near the label and their ranges, whether one worker's reads returned every label line, whether a reader held a signal within 10 lines, the final and Map findings within 10 lines with CWE and strict classification, the nearest findings outside 10 lines, the Reduce decision and reason for each Map finding, the neighbour labels, and the count of findings in other files that name the label's file.

### 4.5 Reader pass

A script cannot tell if a finding describes the labelled flaw.
For that question, 4 reader subagents of this analysis session read a digest of every missed held-out label.
The readers are language-model subagents, not persons.
No script called a model API.
The readers had disjoint sets of repositories and the same written rules (`heldout/READER_RULES.md`).
The rules use the 4 verdicts of the project's rubric: `match`, `other_anchor`, `different_defect`, `no_match`.
There were 404 packets: the 400 AMR misses and the 4 labels that AMR matched and AMR+ lost.
The readers gave 400 verdicts for AMR and 176 for AMR+.
The other 210 AMR+ misses show the same findings as in AMR (same evidence fingerprint), and they reuse the AMR verdict.
The development cohort uses the saved verdicts of the project's root-cause judge (a model judge that the project ran before), because the development traces are absent.
The two cohorts thus have different judges, and a difference between cohorts in the reader-decided modes can come from the judge.

## 5. Development table

The script reproduces the development table from the saved outputs.

| Recorded outcome | Paper | This script | Share of 1,064 misses |
|---|---:|---:|---:|
| No plan | 205 | 205 | 19.3% |
| Plan present, no recorded read | 125 | 125 | 11.7% |
| Nearby read, no location match | 466 | 466 | 43.8% |
| Final location match, rejected CWE | 234 | 234 | 22.0% |
| Map location match absent from the final report | 34 | 34 | 3.2% |

There are 1,554 run-label pairs, 490 matched and 1,064 missed.
The stage of each label agrees with the saved `miss-breakdown.json` for all 1,554 pairs.
The 205 no-plan pairs are all labels of two runs: `fineract-3` (124) and `realvuln-juice-shop-3` (81).
The records of the two runs have status `plan_failed` and failure outcome `turn_limit`.

The same misses under the assignment-based definition:

| Recorded outcome | Misses | Share of 1,064 misses |
|---|---:|---:|
| No plan | 205 | 19.3% |
| Plan present, no accepted location in an assigned file | 220 | 20.7% |
| File assigned, no location match | 371 | 34.9% |
| Final location match, rejected CWE | 234 | 22.0% |
| Map location match absent from the final report | 34 | 3.2% |

Cross table of the 591 misses without a location match:

| The plan | No read near | Read near | Total |
|---|---:|---:|---:|
| File not assigned | 118 | 102 | 220 |
| File assigned | 7 | 364 | 371 |
| Total | 125 | 466 | 591 |

The saved outputs do not tell which worker made a read or if a shard completed.
For that reason the development column "file assigned" does not split by shard status.

## 6. Held-out attribution

Denominators: 695 labels for each arm, one run for each repository; AMR has 295 matched and 400 missed, AMR+ has 309 matched and 386 missed.

### 6.1 Observed-read definition

| Recorded outcome | AMR misses | Share of 400 | AMR+ misses | Share of 386 |
|---|---:|---:|---:|---:|
| No plan | 0 | 0.0% | 0 | 0.0% |
| Plan present, no recorded read | 45 | 11.2% | 40 | 10.4% |
| Nearby read, no location match | 191 | 47.8% | 183 | 47.4% |
| Final location match, rejected CWE | 136 | 34.0% | 141 | 36.5% |
| Map location match absent from the final report | 28 | 7.0% | 22 | 5.7% |

### 6.2 Assignment-based definition

| Recorded outcome | AMR misses | Share of 400 | AMR+ misses | Share of 386 |
|---|---:|---:|---:|---:|
| No plan | 0 | 0.0% | 0 | 0.0% |
| Plan present, no accepted location in an assigned file | 85 | 21.2% | 80 | 20.7% |
| File assigned, no shard of it complete | 0 | 0.0% | 0 | 0.0% |
| File assigned and its shard complete, no location match | 151 | 37.8% | 143 | 37.0% |
| Final location match, rejected CWE | 136 | 34.0% | 141 | 36.5% |
| Map location match absent from the final report | 28 | 7.0% | 22 | 5.7% |

### 6.3 Assignment against recorded read, AMR, 236 misses without a location match

| The plan | No read near | Read near only by other workers | Read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| File not assigned | 41 | 44 | 0 | 85 |
| File assigned, shard complete | 4 | 0 | 147 | 151 |
| Total | 45 | 44 | 147 | 236 |

### 6.4 Strength of the read evidence, AMR, 191 misses with a nearby read

| Evidence | Misses | Share of 191 |
|---|---:|---:|
| The reads of one worker returned every label line | 189 | 99.0% |
| A reader held a signal within 10 lines of the label | 97 | 50.8% |
| Both | 96 | 50.3% |

### 6.5 AMR for each repository, observed-read definition

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| realvuln-broadleafcommerce | 44 | 5 | 0 | 12 | 22 | 5 | 0 |
| realvuln-dvna | 17 | 14 | 0 | 0 | 1 | 2 | 0 |
| realvuln-halo | 18 | 2 | 0 | 0 | 11 | 5 | 0 |
| realvuln-jeecgboot | 72 | 22 | 0 | 6 | 29 | 12 | 3 |
| realvuln-lamp-cloud | 57 | 18 | 0 | 1 | 18 | 17 | 3 |
| realvuln-mall | 47 | 16 | 0 | 3 | 12 | 14 | 2 |
| realvuln-ofbiz-framework | 51 | 2 | 0 | 13 | 28 | 8 | 0 |
| realvuln-pygoat | 78 | 57 | 0 | 4 | 8 | 8 | 1 |
| realvuln-securityshepherd | 29 | 14 | 0 | 2 | 3 | 7 | 3 |
| realvuln-vulnerable-node | 21 | 12 | 0 | 0 | 2 | 4 | 3 |
| realvuln-webgoat | 57 | 17 | 0 | 3 | 18 | 16 | 3 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 24 | 0 | 0 | 2 | 2 | 1 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 23 | 0 | 0 | 4 | 4 | 1 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 17 | 0 | 0 | 1 | 6 | 1 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 74 | 24 | 0 | 0 | 30 | 17 | 3 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 28 | 0 | 1 | 2 | 9 | 4 |
| **Total** | 695 | 295 | 0 | 45 | 191 | 136 | 28 |

### 6.6 AMR for each repository, assignment-based definition

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| realvuln-broadleafcommerce | 44 | 5 | 0 | 15 | 0 | 19 | 5 | 0 |
| realvuln-dvna | 17 | 14 | 0 | 0 | 0 | 1 | 2 | 0 |
| realvuln-halo | 18 | 2 | 0 | 3 | 0 | 8 | 5 | 0 |
| realvuln-jeecgboot | 72 | 22 | 0 | 6 | 0 | 29 | 12 | 3 |
| realvuln-lamp-cloud | 57 | 18 | 0 | 7 | 0 | 12 | 17 | 3 |
| realvuln-mall | 47 | 16 | 0 | 8 | 0 | 7 | 14 | 2 |
| realvuln-ofbiz-framework | 51 | 2 | 0 | 21 | 0 | 20 | 8 | 0 |
| realvuln-pygoat | 78 | 57 | 0 | 6 | 0 | 6 | 8 | 1 |
| realvuln-securityshepherd | 29 | 14 | 0 | 3 | 0 | 2 | 7 | 3 |
| realvuln-vulnerable-node | 21 | 12 | 0 | 0 | 0 | 2 | 4 | 3 |
| realvuln-webgoat | 57 | 17 | 0 | 8 | 0 | 13 | 16 | 3 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 24 | 0 | 0 | 0 | 2 | 2 | 1 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 23 | 0 | 0 | 0 | 4 | 4 | 1 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 17 | 0 | 0 | 0 | 1 | 6 | 1 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 74 | 24 | 0 | 7 | 0 | 23 | 17 | 3 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 28 | 0 | 1 | 0 | 2 | 9 | 4 |
| **Total** | 695 | 295 | 0 | 85 | 0 | 151 | 136 | 28 |

### 6.7 AMR+ for each repository, observed-read definition

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| realvuln-broadleafcommerce | 44 | 5 | 0 | 11 | 23 | 5 | 0 |
| realvuln-dvna | 17 | 14 | 0 | 0 | 1 | 2 | 0 |
| realvuln-halo | 18 | 2 | 0 | 0 | 10 | 6 | 0 |
| realvuln-jeecgboot | 72 | 22 | 0 | 6 | 28 | 14 | 2 |
| realvuln-lamp-cloud | 57 | 17 | 0 | 1 | 17 | 18 | 4 |
| realvuln-mall | 47 | 17 | 0 | 3 | 12 | 14 | 1 |
| realvuln-ofbiz-framework | 51 | 2 | 0 | 13 | 28 | 8 | 0 |
| realvuln-pygoat | 78 | 61 | 0 | 1 | 9 | 6 | 1 |
| realvuln-securityshepherd | 29 | 16 | 0 | 2 | 3 | 7 | 1 |
| realvuln-vulnerable-node | 21 | 13 | 0 | 0 | 1 | 5 | 2 |
| realvuln-webgoat | 57 | 18 | 0 | 3 | 16 | 17 | 3 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 25 | 0 | 0 | 1 | 2 | 1 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 24 | 0 | 0 | 3 | 5 | 0 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 17 | 0 | 0 | 1 | 7 | 0 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 74 | 26 | 0 | 0 | 29 | 16 | 3 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 30 | 0 | 0 | 1 | 9 | 4 |
| **Total** | 695 | 309 | 0 | 40 | 183 | 141 | 22 |

### 6.8 AMR+ for each repository, assignment-based definition

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| realvuln-broadleafcommerce | 44 | 5 | 0 | 15 | 0 | 19 | 5 | 0 |
| realvuln-dvna | 17 | 14 | 0 | 0 | 0 | 1 | 2 | 0 |
| realvuln-halo | 18 | 2 | 0 | 2 | 0 | 8 | 6 | 0 |
| realvuln-jeecgboot | 72 | 22 | 0 | 6 | 0 | 28 | 14 | 2 |
| realvuln-lamp-cloud | 57 | 17 | 0 | 6 | 0 | 12 | 18 | 4 |
| realvuln-mall | 47 | 17 | 0 | 8 | 0 | 7 | 14 | 1 |
| realvuln-ofbiz-framework | 51 | 2 | 0 | 21 | 0 | 20 | 8 | 0 |
| realvuln-pygoat | 78 | 61 | 0 | 4 | 0 | 6 | 6 | 1 |
| realvuln-securityshepherd | 29 | 16 | 0 | 3 | 0 | 2 | 7 | 1 |
| realvuln-vulnerable-node | 21 | 13 | 0 | 0 | 0 | 1 | 5 | 2 |
| realvuln-webgoat | 57 | 18 | 0 | 8 | 0 | 11 | 17 | 3 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 25 | 0 | 0 | 0 | 1 | 2 | 1 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 24 | 0 | 0 | 0 | 3 | 5 | 0 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 17 | 0 | 0 | 0 | 1 | 7 | 0 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 74 | 26 | 0 | 7 | 0 | 22 | 16 | 3 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 30 | 0 | 0 | 0 | 1 | 9 | 4 |
| **Total** | 695 | 309 | 0 | 80 | 0 | 143 | 141 | 22 |

### 6.9 Secondary runs, script level

| Run set | Labels | Matched | No read | Nearby read | Rejected CWE | Map only | Not assigned | Assigned, no match |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Second repetition, AMR, 8 held-out repositories | 303 | 180 | 7 | 39 | 62 | 15 | 16 | 30 |
| Second repetition, AMR+ | 303 | 197 | 6 | 25 | 62 | 13 | 10 | 21 |
| 3 development repositories, held-out protocol, AMR | 163 | 86 | 6 | 30 | 36 | 5 | 11 | 25 |
| 3 development repositories, held-out protocol, AMR+ | 163 | 89 | 5 | 27 | 38 | 4 | 9 | 23 |

No run of these sets has a no-plan miss.
No reader read these runs.

## 7. The feedback round (AMR to AMR+), 16 repositories

- Map output before Reduce: 321 labels matched in AMR and 330 in AMR+; 9 gained and 0 lost.
- Final report: 295 labels matched in AMR and 309 in AMR+; 18 gained and 4 lost.
- 8 of the 18 final gains come from a finding of a feedback worker that was not in the first-pass Map output.
- 10 of the 18 final gains were strict matches in the first-pass Map output; the first Reduce dropped them (8 as duplicates, 2 for another reason) and the second Reduce kept them.
- The 9th label gained at Map (`logistics-dispatch-fastify-vue-028`) is not in the final report of AMR+.
- First-pass category of the 18 gains, observed read: rejected CWE 5, Map only 5, nearby read 5, no recorded read 3.
- First-pass category of the 18 gains, assignment: rejected CWE 5, Map only 5, assigned 5, not assigned 3.
- First-pass final mode of the 18 gains: `reduce_dropped_strict_match` 10, `not_reported_assigned_read` 5, `not_reported_unread_no_selector_match` 3.
- All 4 losses are first-pass matches whose finding the second Reduce rejected as a duplicate of a finding that does not match the label.

| Label | Final | Map | First-pass category | First-pass final mode | Origin or loss |
|---|---|---|---|---|---|
| realvuln-mall-java-0008 | gained | same | final_cwe_rejected | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| pygoat-024 | gained | same | final_cwe_rejected | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| pygoat-054 | gained | gained | no_read | not_reported_unread_no_selector_match | feedback_worker_finding |
| pygoat-063 | gained | gained | no_read | not_reported_unread_no_selector_match | feedback_worker_finding |
| pygoat-071 | gained | gained | final_cwe_rejected | not_reported_assigned_read | feedback_worker_finding |
| realvuln-securityshepherd-java-0027 | gained | same | map_only | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| realvuln-securityshepherd-java-0029 | gained | same | map_only | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| vulnerable-node-020 | gained | same | map_only | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| realvuln-webgoat-java-0043 | gained | gained | nearby_read_unreported | not_reported_assigned_read | feedback_worker_finding |
| realvuln-webgoat-java-0050 | gained | same | nearby_read_unreported | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| vc-claude-code-seeded-v2-fintech-lending-fastapi-enrich-010 | gained | gained | nearby_read_unreported | not_reported_assigned_read | feedback_worker_finding |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi-enrich-011 | gained | gained | nearby_read_unreported | not_reported_assigned_read | feedback_worker_finding |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue-020 | gained | same | map_only | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf-java-0005 | gained | same | final_cwe_rejected | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf-java-0023 | gained | same | map_only | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-001 | gained | gained | no_read | not_reported_unread_no_selector_match | feedback_worker_finding |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-003 | gained | gained | nearby_read_unreported | not_reported_assigned_read | feedback_worker_finding |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-013 | gained | same | final_cwe_rejected | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| realvuln-lamp-cloud-java-0060 | lost | same | matched | - | second Reduce: rejected_duplicate, now map_only |
| realvuln-webgoat-java-0052 | lost | same | matched | - | second Reduce: rejected_duplicate, now map_only |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue-021 | lost | same | matched | - | second Reduce: rejected_duplicate, now final_cwe_rejected |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-012 | lost | same | matched | - | second Reduce: rejected_duplicate, now final_cwe_rejected |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-028 | same | gained | map_only | same_flaw_outside_line_tolerance | still map_only |

In the second repetition (8 repositories) the final report gained 17 labels and lost 0; 15 gains come from a feedback worker and 2 from a first-pass finding that the second Reduce kept.
In the 3 development repositories under the held-out protocol the final report gained 3 labels and lost 0; all 3 come from a feedback worker.

## 8. Final failure modes

### 8.1 Counts

Each cell gives misses, share of the misses of that column, and repositories.
The development column counts run-label pairs of 3 runs for each repository.

| Group | Final mode | Development AMR | Held-out AMR | Held-out AMR+ |
|---|---|---:|---:|---:|
| | Run-label pairs | 1554 | 695 | 695 |
| | Matched | 490 | 295 | 309 |
| | Missed | 1064 | 400 | 386 |
| No plan | no_plan | 205 (19.3%, 2) | 0 (0.0%, 0) | 0 (0.0%, 0) |
| No plan | **all** | **205 (19.3%)** | **0 (0.0%)** | **0 (0.0%)** |
| Flaw not reported, lines not reached | not_reported_unread_no_selector_match | 108 (10.2%, 7) | 40 (10.0%, 9) | 35 (9.1%, 7) |
| Flaw not reported, lines not reached | not_reported_unread_other | 12 (1.1%, 4) | 4 (1.0%, 2) | 4 (1.0%, 2) |
| Flaw not reported, lines not reached | **all** | **120 (11.3%)** | **44 (11.0%)** | **39 (10.1%)** |
| Flaw not reported, lines read | not_reported_incidental_read | 81 (7.6%, 7) | 36 (9.0%, 10) | 35 (9.1%, 10) |
| Flaw not reported, lines read | not_reported_read_in_assigned_file | 363 (34.1%, 8) | 135 (33.8%, 16) | 127 (32.9%, 16) |
| Flaw not reported, lines read | **all** | **444 (41.7%)** | **171 (42.8%)** | **162 (42.0%)** |
| Flaw reported, not scored | same_flaw_cwe_not_accepted | 112 (10.5%, 8) | 97 (24.2%, 16) | 103 (26.7%, 16) |
| Flaw reported, not scored | same_flaw_outside_line_tolerance | 38 (3.6%, 6) | 29 (7.2%, 9) | 31 (8.0%, 9) |
| Flaw reported, not scored | same_flaw_other_anchor | 103 (9.7%, 7) | 27 (6.8%, 8) | 26 (6.7%, 8) |
| Flaw reported, not scored | same_flaw_credited_to_other_label | 9 (0.8%, 4) | 0 (0.0%, 0) | 0 (0.0%, 0) |
| Flaw reported, not scored | **all** | **262 (24.6%)** | **153 (38.2%)** | **160 (41.5%)** |
| Flaw reported at Map, dropped by Reduce | reduce_dropped_strict_match | 33 (3.1%, 8) | 26 (6.5%, 10) | 21 (5.4%, 10) |
| Flaw reported at Map, dropped by Reduce | reduce_dropped_only_report_of_flaw | 0 (0.0%, 0) | 6 (1.5%, 3) | 4 (1.0%, 2) |
| Flaw reported at Map, dropped by Reduce | **all** | **33 (3.1%)** | **32 (8.0%)** | **25 (6.5%)** |

The line not_reported_read_in_assigned_file holds two modes that only full traces can split:

| Final mode | Development AMR | Held-out AMR | Held-out AMR+ |
|---|---:|---:|---:|
| not_reported_assigned_read | not in the saved outputs | 115 (28.8%, 15) | 107 (27.7%, 15) |
| not_reported_assigned_read_cut_short | not in the saved outputs | 20 (5.0%, 7) | 20 (5.2%, 7) |

### 8.2 Rules

The checks run in this order, and the first that holds gives the mode.

1. `no_plan`, decided by script: the last attempt of the run has no plan.
2. `reduce_dropped_strict_match`, decided by script: the strict matcher gives the label a finding of the Map output, and the label has no strict match in the final report.
3. `reduce_dropped_only_report_of_flaw`, decided by reader: the reader's verdict is `match` or `other_anchor`, and the finding that the reader cites is in the Map output and not in the final report.
4. `same_flaw_other_anchor`, decided by reader: the verdict is `other_anchor`, or the verdict is `match` and the cited final finding is in another file.
5. `same_flaw_outside_line_tolerance`, decided by reader: the verdict is `match`, and the cited final finding is in the label's file and starts more than 10 lines from the label.
6. `same_flaw_credited_to_other_label`, decided by reader: the verdict is `match`, and the cited final finding is within 10 lines with an accepted CWE; the matcher gave it to another label.
7. `same_flaw_cwe_not_accepted`, decided by reader: the verdict is `match`, and the cited final finding is within 10 lines with a CWE outside the accepted set.
8. `not_reported_unread_no_selector_match`, decided by reader and script: the verdict is `different_defect` or `no_match`; no recorded read near the label; no selector matched the file.
9. `not_reported_unread_other`, decided by reader and script: as 8, but the file is out of scope, or the shard of the file did not read the lines.
10. `not_reported_incidental_read`, decided by reader and script: the verdict is `different_defect` or `no_match`; a worker read near the label in a file that no selector matched.
11. `not_reported_assigned_read`, decided by reader and script: as 10, but a complete worker that held a signal in the file read near the label inside its turn limit.
12. `not_reported_assigned_read_cut_short`, decided by reader and script: as 11, but every such worker ended at its turn limit or did not complete.
13. `not_reported_read_in_assigned_file`, decided by reader and script, saved outputs only: as 11 and 12 together, because the saved outputs do not name the worker.

The rules of the script-decided modes inside each category are in `summary/modes.md`.

### 8.3 Sub-modes that a script decides

Reduce, held-out AMR, 26 labels that were strict matches at Map and are not matched in the final report:

| What Reduce did | AMR | AMR+ |
|---|---:|---:|
| Rejected the matching finding as a duplicate of a finding that does not match the label | 18 | 15 |
| Rejected the matching finding for another reason (not supported by the evidence) | 4 | 2 |
| Kept the matching finding and merged the finding of a neighbour label into it; the matcher gives the one finding left to the neighbour | 4 | 4 |
| Total | 26 | 21 |

In the development cohort 33 pairs were strict matches at Map and not in the final report; the saved outputs do not hold the Reduce decisions.

Reported and not scored, held-out AMR, where the cited finding stands:

| Final mode | Place of the cited final finding | CWE of the finding | Misses |
|---|---|---|---:|
| `same_flaw_cwe_not_accepted` | Same file, start within 10 lines | Not accepted | 97 |
| `same_flaw_outside_line_tolerance` | Same file, start more than 10 lines away | Accepted | 18 |
| `same_flaw_outside_line_tolerance` | Same file, start more than 10 lines away | Not accepted | 11 |
| `same_flaw_other_anchor` | Other file | Accepted | 9 |
| `same_flaw_other_anchor` | Other file | Not accepted | 16 |
| `same_flaw_other_anchor` | Same file, start more than 10 lines away | Accepted or not | 2 |
| `reduce_dropped_only_report_of_flaw` | Map output only, start within 10 lines | Not accepted | 6 |

In 11 AMR misses the range of a finding covers the first line of the label, and the finding starts more than 10 lines before it.
The 6 findings of `reduce_dropped_only_report_of_flaw` have a CWE outside the accepted set, so the strict matcher would reject them also if Reduce kept them.

A different issue at the label's lines, held-out AMR:
of the 136 misses with a final location match and a rejected CWE, the reader found the labelled flaw in 110 (105 `match`, 5 `other_anchor`) and a different flaw in 26.
Of the 28 misses with a Map-only location match, the reader found the labelled flaw in 23 and a different flaw in 5.

Turn limit, held-out AMR:
298 of 4,117 first-pass shards ended at the turn limit.
For 11 misses, every complete assigned worker that read near the label ended at its turn limit, and for 5 misses the assigned worker that read near the label did not complete.
After the reader verdicts, 20 misses are in `not_reported_assigned_read_cut_short`.

### 8.4 Who decided what

| Cohort and arm | Misses | Decided by script only | Decided with a reader verdict |
|---|---:|---:|---:|
| Development AMR | 1,064 | 238 (205 no plan, 33 Reduce) | 826 (saved judge) |
| Held-out AMR | 400 | 26 | 374 (4 reader subagents) |
| Held-out AMR+ | 386 | 21 | 365 (176 new verdicts, the others reused from AMR) |

Each held-out miss had one reader.
Confidence that the readers gave for the 576 verdicts: high 337, medium 191, low 48.
Label notes of the readers for the 400 AMR misses: 13 duplicate of a neighbour label, 7 out of scope (test, documentation or example file), 7 questionable (the code at the label lines does not show the labelled flaw), 373 no note.
The notes do not change a mode.

### 8.5 Second pass

The lead agent of this analysis read a random sample of 40 labels (10 for each reader, seed 20261212) and gave its verdicts before it saw the reader verdicts.
The sample packets had no plan section and no read section.

| Measure | First-pass verdict, 40 labels | AMR+ verdict, 21 labels |
|---|---:|---:|
| Same group (flaw reported against flaw not reported) | 36 (90.0%) | 18 (85.7%) |
| Same verdict of the 4 | 28 (70.0%) | 11 (52.4%) |
| Same cited finding, when the two say that the flaw is reported | 13 of 13 | - |

The group differs for 4 labels (`pygoat-042`, `pygoat-065`, `pygoat-fp-023`, `realvuln-webgoat-java-0004`); 3 of them also have an AMR+ verdict.
In each of the 4, the reader cited a finding that the sample packet did not show, because a packet shows at most 3 findings outside 10 lines and 3 findings of other files.
The second reader then read the 4 cited findings in `map-findings.json` and agreed with the reader in all 4.
The other differences are `different_defect` against `no_match`, which give the same mode.
The modes thus depend on the split between reported and not reported, and not on the split between the 4 verdicts.

### 8.6 Example traces, held-out AMR

Examples for the development cohort and for AMR+ are in `summary/modes.md`.

- `not_reported_assigned_read` (115)
  - `realvuln-broadleafcommerce-java-0009` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/cart/BroadleafCartController.java:274` - `RUNS/heldout/amr/runs/mapreduce/realvuln-broadleafcommerce-1/attempt-1/shard-0198.json`; digest `heldout/digests/amr/realvuln-broadleafcommerce-1.txt`
  - `dvna-009` (run 1) at `core/passport.js:35` - `RUNS/heldout/amr/runs/mapreduce/realvuln-dvna-1/attempt-2/report.json (f-0033)`; digest `heldout/digests/amr/realvuln-dvna-1.txt`
  - `realvuln-halo-java-0008` (run 1) at `application/src/main/java/run/halo/app/core/user/service/impl/EmailPasswordRecoveryServiceImpl.java:78` - `RUNS/heldout/amr/runs/mapreduce/realvuln-halo-1/attempt-0/report.json (f-0050)`; digest `heldout/digests/amr/realvuln-halo-1.txt`
- `same_flaw_cwe_not_accepted` (97)
  - `realvuln-broadleafcommerce-java-0034` (run 1) at `core/broadleaf-profile-web/src/main/java/org/broadleafcommerce/profile/web/core/security/RestApiCustomerStateFilter.java:73` - `RUNS/heldout/amr/runs/mapreduce/realvuln-broadleafcommerce-1/attempt-1/report.json (f-0165)`; digest `heldout/digests/amr/realvuln-broadleafcommerce-1.txt`
  - `dvna-008` (run 1) at `core/authHandler.js:78` - `RUNS/heldout/amr/runs/mapreduce/realvuln-dvna-1/attempt-2/report.json (f-0030)`; digest `heldout/digests/amr/realvuln-dvna-1.txt`
  - `realvuln-halo-java-0001` (run 1) at `application/src/main/java/run/halo/app/theme/finders/impl/CommentPublicQueryServiceImpl.java:56` - `RUNS/heldout/amr/runs/mapreduce/realvuln-halo-1/attempt-0/report.json (f-0094)`; digest `heldout/digests/amr/realvuln-halo-1.txt`
- `not_reported_unread_no_selector_match` (40)
  - `realvuln-broadleafcommerce-java-0004` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/checkout/BroadleafPaymentInfoController.java:197` - `RUNS/heldout/amr/runs/mapreduce/realvuln-broadleafcommerce-1/attempt-1/files.json`; digest `heldout/digests/amr/realvuln-broadleafcommerce-1.txt`
  - `realvuln-jeecgboot-java-0053` (run 1) at `jeecg-boot/jeecg-server-cloud/jeecg-cloud-nacos/docs/DEFAULT_GROUP/jeecg.yaml:6` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/files.json`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0044` (run 1) at `A极其重要/01-docs/dockerfile/mysql8/start.sh:10` - `RUNS/heldout/amr/runs/mapreduce/realvuln-lamp-cloud-1/attempt-1/files.json`; digest `heldout/digests/amr/realvuln-lamp-cloud-1.txt`
- `not_reported_incidental_read` (36)
  - `realvuln-broadleafcommerce-java-0003` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/checkout/BroadleafPaymentInfoController.java:91` - `RUNS/heldout/amr/runs/mapreduce/realvuln-broadleafcommerce-1/attempt-1/shard-0194.json`; digest `heldout/digests/amr/realvuln-broadleafcommerce-1.txt`
  - `realvuln-halo-java-0011` (run 1) at `application/src/main/resources/application.yaml:80` - `RUNS/heldout/amr/runs/mapreduce/realvuln-halo-1/attempt-0/report.json (f-0070)`; digest `heldout/digests/amr/realvuln-halo-1.txt`
  - `realvuln-jeecgboot-java-0066` (run 1) at `jeecg-boot/jeecg-server-cloud/jeecg-visual/jeecg-cloud-xxljob/src/main/resources/application.properties:79` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/shard-1113.json`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
- `same_flaw_outside_line_tolerance` (29)
  - `realvuln-broadleafcommerce-java-0002` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/account/BroadleafManageCustomerPaymentsController.java:124` - `RUNS/heldout/amr/runs/mapreduce/realvuln-broadleafcommerce-1/attempt-1/report.json (f-0141)`; digest `heldout/digests/amr/realvuln-broadleafcommerce-1.txt`
  - `realvuln-jeecgboot-java-0002` (run 1) at `jeecg-boot/jeecg-boot-module/jeecg-boot-module-airag/src/main/java/org/jeecg/modules/airag/llm/controller/AiragKnowledgeController.java:365` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/report.json (f-0154)`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0033` (run 1) at `lamp-system/lamp-system-controller/src/main/java/top/tangyh/lamp/system/controller/tenant/DefUserController.java:205` - `RUNS/heldout/amr/runs/mapreduce/realvuln-lamp-cloud-1/attempt-1/report.json (f-0294)`; digest `heldout/digests/amr/realvuln-lamp-cloud-1.txt`
- `same_flaw_other_anchor` (27)
  - `realvuln-jeecgboot-java-0025` (run 1) at `jeecg-boot/jeecg-boot-module/jeecg-boot-module-airag/src/main/java/org/jeecg/modules/airag/llm/service/impl/AiragKnowledgeDocServiceImpl.java:94` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/report.json (f-0154)`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0011` (run 1) at `lamp-base/lamp-base-biz/src/main/java/top/tangyh/lamp/file/service/impl/FileServiceImpl.java:86` - `RUNS/heldout/amr/runs/mapreduce/realvuln-lamp-cloud-1/attempt-1/report.json (f-0082)`; digest `heldout/digests/amr/realvuln-lamp-cloud-1.txt`
  - `realvuln-mall-java-0016` (run 1) at `mall-admin/src/main/resources/application.yml:46` - `RUNS/heldout/amr/runs/mapreduce/realvuln-mall-1/attempt-0/report.json (f-0016)`; digest `heldout/digests/amr/realvuln-mall-1.txt`
- `reduce_dropped_strict_match` (26)
  - `realvuln-jeecgboot-java-0045` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-biz/src/main/java/org/jeecg/modules/openapi/controller/OpenApiController.java:201` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/map-findings.json (f-0228)`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0019` (run 1) at `lamp-oauth/lamp-oauth-controller/src/main/java/top/tangyh/lamp/oauth/controller/GeneralController.java:36` - `RUNS/heldout/amr/runs/mapreduce/realvuln-lamp-cloud-1/attempt-1/report.json (f-0192)`; digest `heldout/digests/amr/realvuln-lamp-cloud-1.txt`
  - `realvuln-mall-java-0008` (run 1) at `mall-portal/src/main/java/com/macro/mall/portal/service/impl/OmsPortalOrderReturnApplyServiceImpl.java:21` - `RUNS/heldout/amr/runs/mapreduce/realvuln-mall-1/attempt-0/report.json (f-0326)`; digest `heldout/digests/amr/realvuln-mall-1.txt`
- `not_reported_assigned_read_cut_short` (20)
  - `realvuln-halo-java-0003` (run 1) at `application/src/main/java/run/halo/app/security/device/DeviceServiceImpl.java:102` - `RUNS/heldout/amr/runs/mapreduce/realvuln-halo-1/attempt-0/shard-0076.json`; digest `heldout/digests/amr/realvuln-halo-1.txt`
  - `realvuln-jeecgboot-java-0012` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-biz/src/main/java/org/jeecg/modules/system/controller/SysDictController.java:844` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/report.json (f-0293)`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0041` (run 1) at `lamp-base/lamp-base-controller/src/main/java/top/tangyh/lamp/file/controller/FileAnyoneController.java:63` - `RUNS/heldout/amr/runs/mapreduce/realvuln-lamp-cloud-1/attempt-1/report.json (f-0081)`; digest `heldout/digests/amr/realvuln-lamp-cloud-1.txt`
- `reduce_dropped_only_report_of_flaw` (6)
  - `realvuln-jeecgboot-java-0072` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-biz/src/main/java/org/jeecg/modules/system/service/impl/SysUserServiceImpl.java:332` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/map-findings.json (f-0394)`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-mall-java-0015` (run 1) at `mall-portal/src/main/java/com/macro/mall/portal/service/impl/UmsMemberServiceImpl.java:120` - `RUNS/heldout/amr/runs/mapreduce/realvuln-mall-1/attempt-0/map-findings.json (f-0358)`; digest `heldout/digests/amr/realvuln-mall-1.txt`
  - `seeded-v2-campaign-1-023` (run 1) at `backend/app/seller_operations.py:32` - `RUNS/heldout/amr/runs/mapreduce/vc-claude-code-seeded-v2-marketplace-commerce-fastapi-1/attempt-0/map-findings.json (f-0034)`; digest `heldout/digests/amr/vc-claude-code-seeded-v2-marketplace-commerce-fastapi-1.txt`
- `not_reported_unread_other` (4)
  - `realvuln-jeecgboot-java-0063` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-start/src/main/resources/application-postgresql.yml:40` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/files.json`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`
  - `realvuln-securityshepherd-java-0001` (run 1) at `src/main/resources/database/coreSchema.sql:830` - `RUNS/heldout/amr/runs/mapreduce/realvuln-securityshepherd-1/attempt-1/files.json`; digest `heldout/digests/amr/realvuln-securityshepherd-1.txt`
  - `realvuln-jeecgboot-java-0064` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-start/src/main/resources/application-docker.yml:40` - `RUNS/heldout/amr/runs/mapreduce/realvuln-jeecgboot-1/attempt-2/files.json`; digest `heldout/digests/amr/realvuln-jeecgboot-1.txt`

## 9. Operational failures

Held-out AMR, 16 runs:

- 15 runs have status `complete`; `realvuln-jeecgboot-1` has status `incomplete` after 3 attempts.
- 27 attempts: 8 runs completed in the first attempt; 3 attempts have status `plan_failed` (dvna, lamp-cloud, vulnerable-node) and 9 attempts have status `incomplete`.
- The planner made 27 calls, and validation rejected 11 plans: unknown AST node (3), planner did not return a JSON object (2), unknown field in a selector (2), invalid path prefix (2), invalid regex (1), unsupported AST language (1).
- Every run ended with a valid plan, so there is no no-plan label in the held-out cohort.
- 4 of 4,117 first-pass shards were not accepted, all in jeecgboot: `shard-0374` (invalid location), `shard-0687` and `shard-1090` (unresolved signals), `shard-1074` (provider error: the request was larger than the context of the model).
- 13 signals in 3 shards are unresolved.
- 298 shards ended at the turn limit.
- 1 finding was rejected as invalid; 126 FileRead calls returned an error.
- 1 Reduce group failed (`reduce-0177` of jeecgboot, invalid output); its 3 findings passed through without a Reduce decision.
- 1,136 of 73,653 requests (1.5%) have no usage data, in 14 runs; the records of those 14 runs say `accounting: lower_bound`.

Held-out AMR+, 16 feedback rounds:

- All 16 feedback plans were accepted; 3 were reused from an earlier attempt.
- No feedback plan is empty: 14 rounds asked 6 investigations and 2 rounds asked 5, 94 in total.
- 1 investigation was skipped for budget (`refine-0005` of dvna); the other 93 were accepted.
- 29 investigations ended at the turn limit.
- The 4 first-pass shards of jeecgboot that did not complete were not run again.
- 3 rounds stopped at the spending cap, and the same 3 spent more than the cap: dvna (0.0098 USD against 0.0086, 113.9% of the cap), pygoat (0.0318 against 0.0234, 136.0%), vulnerable-node (0.0300 against 0.0217, 138.4%).
- The records of those 3 runs have `over_cap: true` and `within_cap: false`.
- The cap is 0.20 of the first-pass cost and covers the feedback workers; the second Reduce is not in it.
- The feedback workers of those 3 rounds spent 22.8%, 27.2% and 27.7% of the first-pass cost.
- The total increment (feedback workers and second Reduce) is above 20% of the first-pass cost in 5 records: dvna 39.13%, pygoat 48.26%, vulnerable-node 36.58%, property-management 21.92%, logistics-dispatch 22.32%.
- The last 2 of those records have `within_cap: true`.
- 189 of 4,099 requests of the feedback increments (4.6%) have no usage data, in 15 runs.

Second repetition: 2 `plan_failed` attempts and 5 interrupted attempts in AMR; 2 of 8 feedback rounds spent more than the cap (pygoat 152.9% of the cap, vulnerable-node 112.5%); 1 investigation had invalid output.
3 development repositories under the held-out protocol: 13 of 18 investigations were skipped for budget, and 2 of 3 rounds spent more than the cap.
Development cohort, saved records: 14 runs complete, 8 incomplete, 2 `plan_failed` with failure outcome `turn_limit`.
The full table and the details of each run are in `summary/operations.md`.

## 10. The reviewer's five problems

1. Mixed definitions and the number 102 of 466.
The number is correct: of the 466 development misses with a nearby read, 102 are in files that the plan did not select and 364 are in assigned files.
The paper must give each table under one named definition: observed read gives 125 and 466, assignment gives 220 and 371 (section 5).

2. A read is access and not recognition.
The traces hold only the line ranges that FileRead returned; they hold no per-turn transcript.
The evidence supports "the label lines were returned to a worker" (99.0% of the held-out nearby-read misses), and it does not support "the model considered the flaw".
Of the 191 held-out AMR misses with a nearby read, 140 have no finding that states the flaw, 49 have a finding that states the flaw and that the matcher did not score, and 2 were dropped by Reduce.

3. The rejected-CWE category.
The number is correct: the saved judge gave `match` to 141 of the 234 development misses with a rejected CWE, and `other_anchor` to 15.
The other 78 (55 `different_defect`, 23 `no_match`) report a different issue at the label's lines.
In held-out AMR the reader found the labelled flaw in 110 of 136 such misses and a different flaw in 26.
The category thus holds two modes, and most of it is a scoring mismatch on CWE and not a failure to find the flaw.

4. The 11.7% unread category leaves out the no-plan cases.
This is correct: 125 is 11.7% of 1,064, and the 205 no-plan pairs are in a different row.
With them, 330 development misses (31.0%) have no recorded read near the label, and 425 (39.9%) had no assigned worker (no plan, or file not assigned).
In the held-out cohort there is no no-plan run; 45 AMR misses (11.2%) have no recorded read and 85 (21.2%) had no assigned worker.

5. The failure analysis was only on development data.
Sections 6 to 9 give the held-out analysis for AMR and AMR+ over all 695 labels.
The same main pattern shows in the two cohorts: about 42% of the misses are "lines read, flaw not reported" and about 10% to 11% are "lines not reached".
The held-out cohort has one run for each repository, so these shares have no variance estimate.

## 11. Reviewer numbers

| Number | Result |
|---|---|
| Development table 205 / 125 / 466 / 234 / 34 | Confirmed |
| 102 of the 466 nearby reads are in files the plan did not select | Confirmed |
| About 21% and 34% under the assignment view | Confirmed as 227 (21.3%, unread or read in an unassigned file) and 364 (34.2%); the file-assignment split gives 220 (20.7%) and 371 (34.9%), and the difference is 7 unread labels in assigned files |
| 141 of the 234 rejected-CWE misses credited by the judge | Confirmed |
| Map output 321 to 330, 9 gained and 0 lost | Confirmed |
| Final report 295 to 309, 18 gained and 4 lost | Confirmed |
| 10 of the 18 gains were matched in the first-pass Map output | Confirmed |
| Three records flag spending above the feedback target | Confirmed: dvna, pygoat, vulnerable-node; 2 more records have a total increment above 20% with no flag (section 9) |

## 12. What the evidence does not establish

- A recorded read shows that lines were returned to a worker; it does not show what the model did with them.
- Grep output is not recorded as a read, and the evidence line of a signal in the worker prompt is not a read; a label with "no recorded read" can have lines that a worker saw in that way.
- A finding that matches no label can be a valid vulnerability that the benchmark does not label; this analysis did not judge that.
- The verdict "flaw not reported" means that no finding in the packet, and no finding that the reader found by a search, states the flaw; the counts of "flaw reported, not scored" are thus lower limits.
- The readers are model subagents with one reader for each label; the second pass covers 40 of 404 labels.
- No person read the traces.
- The label notes (duplicate, scope, questionable) are reader opinions and not an audit of the ground truth.
- The development modes use a different judge than the held-out modes.

## 13. What could not be checked

- The raw traces of the development campaign (binary 594036491ee9) were not available, so there are no development digests, no per-worker reads, no shard states and no Reduce decisions for that cohort.
- The new run of the rebuilt binary was not read; the script takes any work directory of this layout.
- A model judge was not run; a judge over all findings of a run (not only those near the label) would decide the lower-limit question of section 12, and a judge of the unmatched findings would decide if they are valid.
- In the 3 AMR+ records with a reused feedback plan (halo, ofbiz-framework, securityshepherd), `refinement.cost_usd` is lower than the feedback spending in `increment_split` (0.060 against 0.420 USD, 0.0 against 0.111, 0.0 against 0.145).
- The meaning of that field after a resumed attempt was not checked; with the `increment_split` values the 3 rounds are also below their caps.
- The AMR+ records count 40 unresolved signals against 13 in AMR, because they count every signal of the 4 shards that the round did not run again.
- The saved excerpts were scanned for API keys and Authorization headers, with 0 hits in all files; the code excerpts quote benchmark source lines, which include the demonstration credentials that some labels point at.
