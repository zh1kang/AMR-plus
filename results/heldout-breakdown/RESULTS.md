# Held-out breakdowns: repositories, weakness classes, overlap between arms, and the source of the feedback gain

This is an offline analysis of the saved held-out runs, made after the runs, with no model call.
The analyses were chosen after the results were known, so they are descriptive and have no correction for the number of comparisons.
Sections 1 to 3 use the equal-spend pools and the `anchored` merge of [the equal-spend comparison](../heldout-equal-spend/RESULTS.md): 292 matched labels for MapReduce, 304 with the feedback round and 252 for DeLM, as in that table.
Sections 4 and 5 read the full run folders of the MapReduce baseline and of the feedback arm; section 5 uses direct scoring (`scorer`).
All numbers are in [`heldout_breakdown.json`](heldout_breakdown.json).

```bash
python3 evals/realvuln/analysis/heldout_breakdown.py --realvuln $RV --work $B/amr $B/amr-fb $B/pooled \
  --runs $RUNS/heldout/amr $RUNS/heldout/amr-fb --out results/heldout-breakdown
```

`$B` holds the repriced records of [`results/records`](../records), as in [the results index](../README.md); `$RUNS` is the folder of the full run traces, which are not in the repository.
Without `--runs` the script writes sections 1 to 3 only.

## 1. Repositories

Matched labels at equal spend. The best pooled arm is the best of the 6 DeepSeek harnesses on that repository, chosen after scoring, so that column favors the harnesses.

| Repository | Language | Written by | Labels | MapReduce | + feedback round | Best pooled arm |
| --- | --- | --- | ---: | ---: | ---: | --- |
| realvuln-broadleafcommerce | java | people | 44 | 5 (11%) | 5 (11%) | DeLM (2 agents), 10 (23%) |
| realvuln-dvna | javascript | people | 17 | 14 (82%) | 14 (82%) | DeLM (2 agents), 13 (76%) |
| realvuln-halo | java | people | 18 | 2 (11%) | 2 (11%) | DeLM (2 agents), 4 (22%) |
| realvuln-jeecgboot | java | people | 72 | 22 (31%) | 22 (31%) | mini-swe-agent, 20 (28%) |
| realvuln-lamp-cloud | java | people | 57 | 18 (32%) | 17 (30%) | DeLM (2 agents), 14 (25%) |
| realvuln-mall | java | people | 47 | 16 (34%) | 17 (36%) | Pi, 16 (34%) |
| realvuln-ofbiz-framework | java | people | 51 | 2 (4%) | 2 (4%) | DeLM (2 agents), 3 (6%) |
| realvuln-pygoat | python | people | 78 | 56 (72%) | 60 (77%) | Pi, 54 (69%) |
| realvuln-securityshepherd | java | people | 29 | 14 (48%) | 16 (55%) | Pi, 12 (41%) |
| realvuln-vulnerable-node | javascript | people | 21 | 12 (57%) | 12 (57%) | DeLM (2 agents), 13 (62%) |
| realvuln-webgoat | java | people | 57 | 16 (28%) | 17 (30%) | Qwen Code, 12 (21%) |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | python | a model | 29 | 23 (79%) | 24 (83%) | DeLM (2 agents), 24 (83%) |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | python | a model | 32 | 23 (72%) | 24 (75%) | Qwen Code, 21 (66%) |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | typescript | a model | 25 | 17 (68%) | 17 (68%) | DeLM (2 agents), 13 (52%) |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | java | a model | 74 | 24 (32%) | 25 (34%) | Pi, 27 (36%) |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | typescript | a model | 44 | 28 (64%) | 30 (68%) | mini-swe-agent, 27 (61%) |

## 2. Weakness classes

Matched labels by the category, the severity and the primary CWE that RealVuln gives each label (CWE classes with at least 12 labels). "Any harness" counts a label that at least one of the 6 DeepSeek harness pools matches; "Any" adds MapReduce.

| Category | Labels | MapReduce | + feedback round | DeLM | Any harness | Any |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| other | 456 | 123 (27%) | 127 (28%) | 103 (23%) | 147 (32%) | 171 (38%) |
| data_exposure | 61 | 35 (57%) | 40 (66%) | 32 (52%) | 42 (69%) | 46 (75%) |
| auth | 57 | 33 (58%) | 32 (56%) | 29 (51%) | 36 (63%) | 43 (75%) |
| injection | 56 | 53 (95%) | 53 (95%) | 51 (91%) | 53 (95%) | 55 (98%) |
| session_config | 48 | 34 (71%) | 37 (77%) | 24 (50%) | 29 (60%) | 38 (79%) |
| xss | 17 | 14 (82%) | 15 (88%) | 13 (76%) | 14 (82%) | 15 (88%) |

| Severity | Labels | MapReduce | + feedback round | DeLM | Any harness | Any |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| unrated | 449 | 119 (27%) | 123 (27%) | 99 (22%) | 143 (32%) | 166 (37%) |
| high | 155 | 108 (70%) | 113 (73%) | 102 (66%) | 118 (76%) | 128 (83%) |
| medium | 69 | 46 (67%) | 49 (71%) | 34 (49%) | 42 (61%) | 55 (80%) |
| critical | 17 | 16 (94%) | 16 (94%) | 16 (94%) | 16 (94%) | 16 (94%) |
| low | 5 | 3 (60%) | 3 (60%) | 1 (20%) | 2 (40%) | 3 (60%) |

| Primary CWE | Labels | MapReduce | + feedback round | DeLM | Any harness | Any |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CWE-639 | 73 | 27 (37%) | 28 (38%) | 30 (41%) | 43 (59%) | 44 (60%) |
| CWE-862 | 68 | 21 (31%) | 21 (31%) | 11 (16%) | 22 (32%) | 28 (41%) |
| CWE-840 | 61 | 0 (0%) | 0 (0%) | 2 (3%) | 3 (5%) | 3 (5%) |
| CWE-798 | 55 | 26 (47%) | 28 (51%) | 23 (42%) | 28 (51%) | 35 (64%) |
| CWE-307 | 30 | 8 (27%) | 9 (30%) | 3 (10%) | 4 (13%) | 9 (30%) |
| CWE-215 | 22 | 3 (14%) | 3 (14%) | 3 (14%) | 4 (18%) | 4 (18%) |
| CWE-352 | 19 | 9 (47%) | 11 (58%) | 4 (21%) | 8 (42%) | 14 (74%) |
| CWE-79 | 19 | 15 (79%) | 16 (84%) | 14 (74%) | 16 (84%) | 17 (89%) |
| CWE-89 | 17 | 14 (82%) | 16 (94%) | 15 (88%) | 17 (100%) | 17 (100%) |
| CWE-200 | 16 | 6 (38%) | 7 (44%) | 2 (12%) | 5 (31%) | 7 (44%) |
| CWE-1188 | 13 | 0 (0%) | 0 (0%) | 0 (0%) | 0 (0%) | 0 (0%) |
| CWE-1004 | 12 | 7 (58%) | 6 (50%) | 3 (25%) | 4 (33%) | 7 (58%) |
| CWE-434 | 12 | 9 (75%) | 9 (75%) | 6 (50%) | 7 (58%) | 9 (75%) |

- MapReduce matches 53 of the 56 injection labels and none of the 61 labels with primary CWE-840 (business logic errors); the 7 DeepSeek arms together match 3 of those 61.
- No arm matches any of the 13 labels with primary CWE-1188.
- The labels without a severity rating are 449 of the 695, and every arm matches fewer of them.

## 3. Overlap between arms

- MapReduce matches 292 labels; the 6 DeepSeek harness pools together match 321, at up to 6 times the budget.
- 47 labels are matched by MapReduce alone, and 76 by one or more harness pools and not by MapReduce.
- The 7 DeepSeek arms together match 368 of the 695 labels; no arm matches 327, and all 7 match 143.
- Labels by the number of the 7 arms that match them, from 0 to 7: 327, 75, 29, 24, 25, 25, 47, 143.
- Under this merge the feedback round gains 16 labels and loses 4.

| Arm | Matched | Also matched by MapReduce | MapReduce only | Arm only |
| --- | ---: | ---: | ---: | ---: |
| DeLM (2 agents) | 252 | 210 | 82 | 42 |
| Claude Code, Haiku 5.5 (reference) | 256 | 216 | 76 | 40 |
| Pi | 247 | 204 | 88 | 43 |
| Qwen Code | 237 | 203 | 89 | 34 |
| Prime Agent | 234 | 206 | 86 | 28 |
| mini-swe-agent | 237 | 198 | 94 | 39 |
| agent-code single | 214 | 188 | 104 | 26 |

## 4. The first pass on each repository

Over the 16 runs: 41,084 signals in 4,086 files, 4,117 shards of which 4,113 were accepted and 298 ended at their turn limit, 5,919 files opened by workers of which 1,952 hold no signal, and 4,494 Map findings of which Reduce kept 2,619.

| Repository | Selectors | Signals | Files with a signal | Shards | Ended at turn limit | Files opened | Opened without a signal | Map findings | Final findings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| realvuln-broadleafcommerce | 18 | 2,202 | 430 | 221 | 19 | 685 | 268 | 170 | 105 |
| realvuln-dvna | 20 | 103 | 10 | 11 | 0 | 23 | 13 | 48 | 23 |
| realvuln-halo | 19 | 911 | 222 | 92 | 48 | 595 | 374 | 103 | 71 |
| realvuln-jeecgboot | 15 | 11,634 | 942 | 1,164 | 25 | 1,106 | 190 | 799 | 520 |
| realvuln-lamp-cloud | 22 | 1,944 | 498 | 195 | 7 | 661 | 173 | 313 | 180 |
| realvuln-mall | 18 | 1,880 | 391 | 188 | 3 | 418 | 87 | 377 | 237 |
| realvuln-ofbiz-framework | 23 | 10,847 | 763 | 1,085 | 167 | 1,384 | 621 | 719 | 539 |
| realvuln-pygoat | 24 | 594 | 41 | 60 | 0 | 59 | 18 | 190 | 117 |
| realvuln-securityshepherd | 24 | 5,825 | 341 | 583 | 29 | 394 | 60 | 633 | 281 |
| realvuln-vulnerable-node | 15 | 355 | 20 | 36 | 0 | 24 | 4 | 104 | 26 |
| realvuln-webgoat | 20 | 791 | 175 | 80 | 0 | 236 | 63 | 182 | 115 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 19 | 522 | 30 | 53 | 0 | 38 | 8 | 89 | 43 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 22 | 587 | 37 | 59 | 0 | 47 | 10 | 99 | 37 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 24 | 852 | 26 | 86 | 0 | 42 | 16 | 216 | 112 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 18 | 778 | 123 | 78 | 0 | 162 | 39 | 149 | 81 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 21 | 1,259 | 37 | 126 | 0 | 45 | 8 | 303 | 132 |

## 5. The feedback round

- The feedback planner asked 94 investigations; workers answered 93, with 174 findings, and 14 answers have no finding.
- The investigations name 423 start files; 90 of them are application source files that no first-pass worker opened.
- 60 investigations start only from files that a worker already opened, and 4 start only from unopened files.
- First-pass workers opened 5,329 of the 15,204 application source files of the ledgers.
- The follow-up workers added 139 findings that are not in the first-pass Map output.
- Direct scoring: the Map output matches 321 labels before the round and 330 after it; the final report matches 295 and 309.
- Of the 18 labels gained in the final report, 8 come from a new finding of a follow-up worker.
  The other 10 were matched in the first-pass Map output, dropped by the first Reduce run, not reported by a follow-up worker, and kept by the second Reduce run.
- The 4 labels lost in the final report have no follow-up report; the second Reduce run dropped a finding that the first one kept.
- The same split, label by label and with the Reduce decisions, is in [the failure analysis](../failure-modes/RESULTS.md), section 7.
