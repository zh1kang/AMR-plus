# Miss attribution

Work directories: RUNS/heldout/amr2, RUNS/heldout/amr2-fb

## amr2 / mapreduce
### Observed-read definition

303 run-label pairs, 180 matched, 123 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no recorded read near an accepted location | 7 | 5.7% | 2.3% |
| Nearby read without a location match at Map or in the final report | 39 | 31.7% | 12.9% |
| Final location match with a rejected CWE | 62 | 50.4% | 20.5% |
| Map location match absent from the final report | 15 | 12.2% | 5.0% |

### Assignment-based definition

303 run-label pairs, 180 matched, 123 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no accepted location in an assigned file | 16 | 13.0% | 5.3% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 30 | 24.4% | 9.9% |
| Final location match with a rejected CWE | 62 | 50.4% | 20.5% |
| Map location match absent from the final report | 15 | 12.2% | 5.0% |

### Misses without a location match: assignment against recorded read

46 misses.

| The plan | no read near | read near only by other workers | read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| file not assigned | 7 | 9 | 0 | 16 |
| file assigned, shard complete | 0 | 0 | 30 | 30 |
| **Total** | 7 | 9 | 30 | 46 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 39 | 100.0% |
| The reads of one worker returned every label line | 39 | 100.0% |
| A reader held a signal within 10 lines of the label | 25 | 64.1% |
| Both | 25 | 64.1% |

### Observed-read definition, for each repository

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| realvuln-dvna | 17 | 11 | 0 | 0 | 4 | 2 | 0 |
| realvuln-pygoat | 78 | 51 | 0 | 7 | 9 | 8 | 3 |
| realvuln-vulnerable-node | 21 | 11 | 0 | 0 | 4 | 5 | 1 |
| realvuln-webgoat | 57 | 18 | 0 | 0 | 11 | 24 | 4 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 24 | 0 | 0 | 3 | 2 | 0 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 19 | 0 | 0 | 4 | 7 | 2 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 16 | 0 | 0 | 1 | 6 | 2 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 30 | 0 | 0 | 3 | 8 | 3 |
| **Total** | 303 | 180 | 0 | 7 | 39 | 62 | 15 |

### Assignment-based definition, for each repository

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| realvuln-dvna | 17 | 11 | 0 | 1 | 0 | 3 | 2 | 0 |
| realvuln-pygoat | 78 | 51 | 0 | 11 | 0 | 5 | 8 | 3 |
| realvuln-vulnerable-node | 21 | 11 | 0 | 2 | 0 | 2 | 5 | 1 |
| realvuln-webgoat | 57 | 18 | 0 | 1 | 0 | 10 | 24 | 4 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 24 | 0 | 0 | 0 | 3 | 2 | 0 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 19 | 0 | 0 | 0 | 4 | 7 | 2 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 16 | 0 | 0 | 0 | 1 | 6 | 2 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 30 | 0 | 1 | 0 | 2 | 8 | 3 |
| **Total** | 303 | 180 | 0 | 16 | 0 | 30 | 62 | 15 |

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_read | unread_no_selector_match | 7 | 5.7% | 1 |
| nearby_read_unreported | read_assigned_worker_complete | 15 | 12.2% | 5 |
| nearby_read_unreported | read_in_unassigned_file | 8 | 6.5% | 4 |
| nearby_read_unreported | final_near_credited_to_other_label | 7 | 5.7% | 4 |
| nearby_read_unreported | read_assigned_worker_unfinished | 4 | 3.3% | 2 |
| nearby_read_unreported | reported_range_covers_label_start_outside | 4 | 3.3% | 4 |
| nearby_read_unreported | map_near_credited_to_other_label | 1 | 0.8% | 1 |
| final_cwe_rejected | final_near_rejected_cwe | 48 | 39.0% | 8 |
| final_cwe_rejected | reduce_dropped_strict_match_as_duplicate | 9 | 7.3% | 5 |
| final_cwe_rejected | final_near_is_other_labels_match | 4 | 3.3% | 2 |
| final_cwe_rejected | reduce_merged_neighbour_labels_finding | 1 | 0.8% | 1 |
| map_only | final_near_credited_to_other_label | 5 | 4.1% | 5 |
| map_only | map_rejected_cwe_dropped_as_duplicate | 4 | 3.3% | 4 |
| map_only | reduce_dropped_strict_match_as_duplicate | 4 | 3.3% | 4 |
| map_only | map_rejected_cwe_dropped_as_unsupported | 1 | 0.8% | 1 |
| map_only | reduce_merged_neighbour_labels_finding | 1 | 0.8% | 1 |

### Reader verdicts inside each category

| Category | Judged | match | other_anchor | different_defect | no_match |
|---|---:|---:|---:|---:|---:|
| No plan | 0 | 0 | 0 | 0 | 0 |
| Plan present, no recorded read near an accepted location | 4 | 0 | 0 | 2 | 2 |
| Nearby read without a location match at Map or in the final report | 0 | 0 | 0 | 0 | 0 |
| Final location match with a rejected CWE | 0 | 0 | 0 | 0 | 0 |
| Map location match absent from the final report | 0 | 0 | 0 | 0 | 0 |
| **Total** | 4 | 0 | 0 | 2 | 2 |

Label notes of the reader: ok 4.

### Final modes

| Mode | Misses | Share of misses | Repositories |
|---|---:|---:|---:|
| unjudged | 104 | 84.6% | 8 |
| reduce_dropped_strict_match | 15 | 12.2% | 6 |
| not_reported_unread_no_selector_match | 4 | 3.3% | 1 |

### Final modes against the observed-read categories

| Final mode | no_read | nearby_read_unreported | final_cwe_rejected | map_only | Total |
|---|---:|---:|---:|---:|---:|
| unjudged | 3 | 39 | 52 | 10 | 104 |
| reduce_dropped_strict_match | 0 | 0 | 10 | 5 | 15 |
| not_reported_unread_no_selector_match | 4 | 0 | 0 | 0 | 4 |
| **Total** | 7 | 39 | 62 | 15 | 123 |

## amr2-fb / mapreduce-fb
### Observed-read definition

303 run-label pairs, 197 matched, 106 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no recorded read near an accepted location | 6 | 5.7% | 2.0% |
| Nearby read without a location match at Map or in the final report | 25 | 23.6% | 8.3% |
| Final location match with a rejected CWE | 62 | 58.5% | 20.5% |
| Map location match absent from the final report | 13 | 12.3% | 4.3% |

### Assignment-based definition

303 run-label pairs, 197 matched, 106 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no accepted location in an assigned file | 10 | 9.4% | 3.3% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 21 | 19.8% | 6.9% |
| Final location match with a rejected CWE | 62 | 58.5% | 20.5% |
| Map location match absent from the final report | 13 | 12.3% | 4.3% |

### Misses without a location match: assignment against recorded read

31 misses.

| The plan | no read near | read near only by other workers | read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| file not assigned | 6 | 4 | 0 | 10 |
| file assigned, shard complete | 0 | 0 | 21 | 21 |
| **Total** | 6 | 4 | 21 | 31 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 25 | 100.0% |
| The reads of one worker returned every label line | 25 | 100.0% |
| A reader held a signal within 10 lines of the label | 18 | 72.0% |
| Both | 18 | 72.0% |

### Observed-read definition, for each repository

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| realvuln-dvna | 17 | 13 | 0 | 0 | 0 | 4 | 0 |
| realvuln-pygoat | 78 | 58 | 0 | 6 | 4 | 8 | 2 |
| realvuln-vulnerable-node | 21 | 12 | 0 | 0 | 4 | 4 | 1 |
| realvuln-webgoat | 57 | 21 | 0 | 0 | 9 | 24 | 3 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 26 | 0 | 0 | 1 | 2 | 0 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 20 | 0 | 0 | 4 | 6 | 2 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 16 | 0 | 0 | 1 | 6 | 2 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 31 | 0 | 0 | 2 | 8 | 3 |
| **Total** | 303 | 197 | 0 | 6 | 25 | 62 | 13 |

### Assignment-based definition, for each repository

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| realvuln-dvna | 17 | 13 | 0 | 0 | 0 | 0 | 4 | 0 |
| realvuln-pygoat | 78 | 58 | 0 | 6 | 0 | 4 | 8 | 2 |
| realvuln-vulnerable-node | 21 | 12 | 0 | 2 | 0 | 2 | 4 | 1 |
| realvuln-webgoat | 57 | 21 | 0 | 1 | 0 | 8 | 24 | 3 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 29 | 26 | 0 | 0 | 0 | 1 | 2 | 0 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 32 | 20 | 0 | 0 | 0 | 4 | 6 | 2 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 25 | 16 | 0 | 0 | 0 | 1 | 6 | 2 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 44 | 31 | 0 | 1 | 0 | 1 | 8 | 3 |
| **Total** | 303 | 197 | 0 | 10 | 0 | 21 | 62 | 13 |

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_read | unread_no_selector_match | 6 | 5.7% | 1 |
| nearby_read_unreported | read_assigned_worker_complete | 10 | 9.4% | 3 |
| nearby_read_unreported | final_near_credited_to_other_label | 8 | 7.5% | 3 |
| nearby_read_unreported | read_in_unassigned_file | 3 | 2.8% | 2 |
| nearby_read_unreported | reported_range_covers_label_start_outside | 3 | 2.8% | 3 |
| nearby_read_unreported | read_assigned_worker_unfinished | 1 | 0.9% | 1 |
| final_cwe_rejected | final_near_rejected_cwe | 49 | 46.2% | 8 |
| final_cwe_rejected | reduce_dropped_strict_match_as_duplicate | 9 | 8.5% | 5 |
| final_cwe_rejected | final_near_is_other_labels_match | 4 | 3.8% | 2 |
| map_only | final_near_credited_to_other_label | 5 | 4.7% | 5 |
| map_only | map_rejected_cwe_dropped_as_duplicate | 3 | 2.8% | 3 |
| map_only | reduce_dropped_strict_match_as_duplicate | 3 | 2.8% | 3 |
| map_only | map_rejected_cwe_dropped_as_unsupported | 1 | 0.9% | 1 |
| map_only | reduce_merged_neighbour_labels_finding | 1 | 0.9% | 1 |

### Reader verdicts inside each category

| Category | Judged | match | other_anchor | different_defect | no_match |
|---|---:|---:|---:|---:|---:|
| No plan | 0 | 0 | 0 | 0 | 0 |
| Plan present, no recorded read near an accepted location | 4 | 0 | 0 | 2 | 2 |
| Nearby read without a location match at Map or in the final report | 0 | 0 | 0 | 0 | 0 |
| Final location match with a rejected CWE | 0 | 0 | 0 | 0 | 0 |
| Map location match absent from the final report | 0 | 0 | 0 | 0 | 0 |
| **Total** | 4 | 0 | 0 | 2 | 2 |

Label notes of the reader: ok 4.

### Final modes

| Mode | Misses | Share of misses | Repositories |
|---|---:|---:|---:|
| unjudged | 89 | 84.0% | 8 |
| reduce_dropped_strict_match | 13 | 12.3% | 6 |
| not_reported_unread_no_selector_match | 4 | 3.8% | 1 |

### Final modes against the observed-read categories

| Final mode | no_read | nearby_read_unreported | final_cwe_rejected | map_only | Total |
|---|---:|---:|---:|---:|---:|
| unjudged | 2 | 25 | 53 | 9 | 89 |
| reduce_dropped_strict_match | 0 | 0 | 9 | 4 | 13 |
| not_reported_unread_no_selector_match | 4 | 0 | 0 | 0 | 4 |
| **Total** | 6 | 25 | 62 | 13 | 106 |


Score check: 0 label(s) differ from the matched labels in record.json.
