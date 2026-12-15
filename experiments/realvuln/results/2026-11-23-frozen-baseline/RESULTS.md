# RealVuln baseline under the frozen protocol

Date: 2026-11-23. Code identical to `main` `750882b`. Release binary SHA-256 `594036491ee9…`. RealVuln commit `0152445`. Model `deepseek-ai/DeepSeek-V4.1-Flash-1017` on Sail Research. Prices are $0.07 input, $0.005 cached input and $0.22 output per million tokens.

The run follows [`evals/README.md`](../../../README.md): the pilot gate (PASS), then the main stage on 8 repositories. MapReduce and the agent-code single agent ran 3 replicates each; mini-swe-agent ran the per-repository counts in [`mini-repetitions.json`](../../mini-repetitions.json), 228 runs in all. Every one of the 276 planned replicates has a record (`missing.json` is empty).

**Deviation:** `--mini-workers 8` instead of 16, because the machine has 4 CPUs. This changes only how many mini-swe-agent containers run at once. The main stage took 6 h 20 min (05:01–11:21 UTC), and about 4 hours of that was mini-swe-agent alone.

## Results

`realvuln.py table`: mean over replicates, scored with RealVuln's own parser, matcher and scorecard. Cost and minutes are per replicate.

| Repository | Labels | MapReduce recall / precision | Single agent recall / precision | mini-swe-agent recall / precision | MapReduce cost | Single cost | mini cost |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: |
| fineract | 124 | 0.083 / 0.059 | 0.000 / 0.000 | 0.002 / 0.048 | $6.22 | $0.15 | $0.14 |
| realvuln-djangoat | 52 | 0.500 / 0.453 | 0.320 / 0.665 | 0.355 / 0.707 | $0.23 | $0.02 | $0.02 |
| realvuln-dvws-node | 77 | 0.429 / 0.444 | 0.242 / 0.562 | 0.259 / 0.534 | $0.16 | $0.01 | $0.01 |
| realvuln-juice-shop | 81 | 0.268 / 0.224 | 0.161 / 0.372 | 0.169 / 0.362 | $0.26 | $0.03 | $0.03 |
| realvuln-openmrs-core | 50 | 0.147 / 0.065 | 0.000 / 0.000 | 0.013 / 0.064 | $3.62 | $0.14 | $0.21 |
| realvuln-shopizer | 58 | 0.236 / 0.070 | 0.006 / 0.056 | 0.084 / 0.384 | $1.89 | $0.11 | $0.10 |
| support-desk-fastapi (seeded) | 34 | 0.725 / 0.592 | 0.461 / 0.872 | 0.491 / 0.880 | $0.50 | $0.02 | $0.02 |
| hr-payroll-remix (seeded) | 42 | 0.635 / 0.299 | 0.452 / 0.467 | 0.532 / 0.486 | $0.47 | $0.06 | $0.04 |
| **Mean** | | **0.378** / 0.276 | 0.205 / 0.374 | 0.238 / 0.433 | **$1.67** | $0.07 | $0.07 |

- **Recall:** MapReduce has the highest mean recall of one replicate on every repository, at 10–45 times the cost.
- **Precision:** MapReduce is lowest; its reports carry more false positives.
- **Large Java repositories** (fineract, openmrs-core, shopizer): every arm is weak. The single agent used all 84 of its turns on most of them, and MapReduce spent $2–6 per replicate.

### Recall at equal spend

`curve.json` gives the union recall of replicates 1..k against their summed cost. "mini at the same spend" pools as many mini-swe-agent runs as fit within one MapReduce replicate's cost.

| Repository | MapReduce, 1 replicate | mini-swe-agent at the same spend | MapReduce, union of 3 | mini-swe-agent, union of all runs |
| --- | --- | --- | --- | --- |
| fineract | 0.081 ($3.94) | 0.024 ($3.71, 27 runs) | 0.194 ($18.65) | 0.048 ($9.02, 66 runs) |
| realvuln-djangoat | 0.519 ($0.21) | 0.519 ($0.20, 12 runs) | 0.615 ($0.69) | 0.558 ($0.31, 20 runs) |
| realvuln-dvws-node | 0.364 ($0.14) | 0.377 ($0.14, 11 runs) | 0.623 ($0.48) | 0.429 ($0.40, 33 runs) |
| realvuln-juice-shop | 0.383 ($0.43) | 0.383 ($0.28, 9 runs) | 0.518 ($0.77) | 0.383 ($0.28, 9 runs) |
| realvuln-openmrs-core | 0.080 ($3.64) | 0.120 ($3.46, 16 runs) | 0.240 ($10.86) | 0.140 ($6.83, 32 runs) |
| realvuln-shopizer | 0.310 ($2.73) | 0.207 ($1.02, 10 runs) | 0.345 ($5.66) | 0.207 ($1.02, 10 runs) |
| support-desk-fastapi | 0.706 ($0.59) | 0.706 ($0.58, 38 runs) | 0.765 ($1.51) | 0.735 ($0.74, 47 runs) |
| hr-payroll-remix | 0.571 ($0.23) | 0.643 ($0.22, 6 runs) | 0.809 ($1.42) | 0.667 ($0.46, 11 runs) |
| **Mean** | **0.377** | **0.372** | **0.514** | 0.396 |

- **At equal spend, one MapReduce replicate ties with pooled mini-swe-agent runs** (0.377 against 0.372). MapReduce's lead in the table above comes from spending more, not from decomposition.
- **Replicates find different vulnerabilities.** The union of three MapReduce replicates reaches 0.514, 36% above one replicate. [Where MapReduce loses labels](#where-mapreduce-loses-labels) shows that most of this gain is not coverage: the missing replicate usually read the code and did not report it, or had no plan.
- **Pooled mini-swe-agent runs plateau sooner.** The union of all its runs reaches 0.396 on average, and does not reach MapReduce's union on any repository.
- **Caveat:** on juice-shop and shopizer, mini-swe-agent's planned runs end below one MapReduce replicate's cost, so those rows compare at lower mini spend.

## Run status

| Arm | Complete | Incomplete | Other |
| --- | ---: | ---: | --- |
| MapReduce (24 replicates) | 14 | 8 | 2 `plan_failed` (fineract, juice-shop: planner turn limit) |
| Single agent (24) | 15 | 9 | 8 turn limit, 1 invalid location |
| mini-swe-agent (228) | 214 | – | 9 stopped without findings, 4 stopped with saved findings, 1 unparseable submission |

- **Incomplete runs are still scored.** An incomplete MapReduce replicate still has findings: some shards hit the turn limit, or a reducer group failed. All 8 are on the Java repositories and hr-payroll-remix.
- **Total cost was $60.73.** That is a lower bound on 28 records, whose costs exclude provider requests that failed in transit and reported no usage.
- **No rate limiting** occurred, even with 24 MapReduce scans at map concurrency 48.

## Where MapReduce loses labels

[`miss_breakdown.py`](miss_breakdown.py) follows every scoring label through every MapReduce replicate and records the first stage where it was lost. It uses the plan's file selection, the Map workers' file reads, and RealVuln's matcher with and without the CWE requirement. "Read" means some Map worker read a line within 10 lines of the label, the matcher's tolerance, whatever shard it was working on.

| Stage reached | Run-label pairs | Share of misses |
| --- | ---: | ---: |
| Found | 490 | – |
| Right file and lines, wrong CWE | 234 | 22% |
| Map found it, Reduce dropped it | 34 | 3% |
| Read, never flagged | 466 | 44% |
| *of which in a file the plan did not assign* | *102* | *10%* |
| Never read | 125 | 12% |
| No plan (planner failure) | 205 | 19% |

1,554 run-label pairs: 24 replicates × each repository's labels. "Never read" is 112 labels in files no selector matched, 6 out of scope and 7 in assigned files whose label lines no worker reached.

- **Most misses happen after the code is read.** Two thirds of misses are labels a worker read and then did not report (44%), or reported at the right place with a CWE the scorer rejects (22%). That is recognition and labelling, which a coverage method cannot fix, except for the 10% of misses read in files the plan never assigned: a pass over unassigned files reaches those. Location-only recall, ignoring CWE, is 0.515 for MapReduce against 0.378 strict.
- **The union gain is mostly not coverage.** Of the 224 cases where one replicate found a label and another missed it, the missing replicate:

  | What happened in the missing replicate | Cases |
  | --- | ---: |
  | Had no plan | 66 |
  | Read the label's code and did not flag it | 79 |
  | Located it with the wrong CWE | 57 |
  | Never read the code | 17 |
  | Found it in Map, lost it in Reduce | 5 |

  Of the 79 read-and-unflagged cases, 18 were in files the plan had not assigned. So coverage explains 17–35 of the 224 cases (8–16%), depending on whether an unassigned file a worker happened to read counts as covered.
- **Coverage headroom sits in the large repositories.** The ceilings below use the mean over replicates with a plan. "Unread found" assumes every never-read label is found; "unassigned found" also adds labels in unassigned files that some worker read.

  | Repository | Found | If unread were found | If unassigned were found |
  | --- | ---: | ---: | ---: |
  | fineract | 0.125 | 0.290 | 0.448 |
  | openmrs-core | 0.147 | 0.373 | 0.560 |
  | juice-shop | 0.401 | 0.519 | 0.556 |
  | shopizer | 0.236 | 0.299 | 0.368 |
  | djangoat | 0.500 | 0.538 | 0.571 |
  | dvws-node | 0.429 | 0.476 | 0.502 |
  | hr-payroll-remix | 0.635 | 0.659 | 0.698 |
  | support-desk-fastapi | 0.725 | 0.725 | 0.725 |
  | **Mean** | **0.400** | **0.485** | **0.553** |

  On the four small repositories the ceiling is 0–5 points. On fineract and openmrs-core it is 17–41 points.

## What this means for the coverage contribution

- **The coverage headroom is real but smaller than the union gain suggested.** A perfect coverage pass would lift mean recall from 0.40 to about 0.49, or to 0.55 counting unassigned files. The 0.514 three-replicate union comes mostly from run-to-run differences in recognition and from planner failures.
- **Aim the ledger at the large repositories.** fineract and openmrs-core are where plans leave labelled code unassigned and unread; the small repositories are already nearly fully covered. This matches VLoc, where the headroom cases were the large repositories cilium and cosign.
- **Report results against strict and location-only recall, and with and without planner failures.** A second pass that also retries failed plans will gain from reliability, which is not coverage. A third of all misses are labelling or recognition problems that no coverage change touches.
- **The bar is the cost curve.** At equal spend one MapReduce replicate is no better than pooled mini-swe-agent runs, so a coverage method has to win on recall per dollar.

## What is checked in

- **Campaign files:** `summary.json`, `curve.json`, `settings.json`, `campaign.json`, `missing.json`, `table.txt`.
- **Records:** `records/<arm>/<repo>-<rep>/record.json` with findings and scores.
- **Miss breakdown:** `miss_breakdown.py` and its outputs in `miss/`: `miss-breakdown.json` (stage per replicate and label), `miss-summary.json`, and `mapreduce-reads.json` (each replicate's assigned files and the line ranges its Map workers read).

Local paths are stripped. Transcripts, source exports and agent artifacts stay outside the repository.
