# Miss attribution

Work directories: RUNS/dev-fb/amr, RUNS/dev-fb/amr-fb

## amr / mapreduce
### Observed-read definition

163 run-label pairs, 86 matched, 77 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no recorded read near an accepted location | 6 | 7.8% | 3.7% |
| Nearby read without a location match at Map or in the final report | 30 | 39.0% | 18.4% |
| Final location match with a rejected CWE | 36 | 46.8% | 22.1% |
| Map location match absent from the final report | 5 | 6.5% | 3.1% |

### Assignment-based definition

163 run-label pairs, 86 matched, 77 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no accepted location in an assigned file | 11 | 14.3% | 6.7% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 25 | 32.5% | 15.3% |
| Final location match with a rejected CWE | 36 | 46.8% | 22.1% |
| Map location match absent from the final report | 5 | 6.5% | 3.1% |

### Misses without a location match: assignment against recorded read

36 misses.

| The plan | no read near | read near only by other workers | read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| file not assigned | 6 | 5 | 0 | 11 |
| file assigned, shard complete | 0 | 0 | 25 | 25 |
| **Total** | 6 | 5 | 25 | 36 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 30 | 100.0% |
| The reads of one worker returned every label line | 30 | 100.0% |
| A reader held a signal within 10 lines of the label | 15 | 50.0% |
| Both | 15 | 50.0% |

### Observed-read definition, for each repository

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| realvuln-djangoat | 52 | 27 | 0 | 2 | 7 | 14 | 2 |
| realvuln-dvws-node | 77 | 35 | 0 | 4 | 16 | 19 | 3 |
| vc-claude-code-seeded-v2-support-desk-fastapi | 34 | 24 | 0 | 0 | 7 | 3 | 0 |
| **Total** | 163 | 86 | 0 | 6 | 30 | 36 | 5 |

### Assignment-based definition, for each repository

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| realvuln-djangoat | 52 | 27 | 0 | 5 | 0 | 4 | 14 | 2 |
| realvuln-dvws-node | 77 | 35 | 0 | 6 | 0 | 14 | 19 | 3 |
| vc-claude-code-seeded-v2-support-desk-fastapi | 34 | 24 | 0 | 0 | 0 | 7 | 3 | 0 |
| **Total** | 163 | 86 | 0 | 11 | 0 | 25 | 36 | 5 |

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_read | unread_no_selector_match | 4 | 5.2% | 2 |
| no_read | unread_out_of_scope | 2 | 2.6% | 1 |
| nearby_read_unreported | read_assigned_worker_complete | 17 | 22.1% | 3 |
| nearby_read_unreported | final_near_credited_to_other_label | 7 | 9.1% | 2 |
| nearby_read_unreported | read_in_unassigned_file | 5 | 6.5% | 2 |
| nearby_read_unreported | reported_range_covers_label_start_outside | 1 | 1.3% | 1 |
| final_cwe_rejected | final_near_rejected_cwe | 23 | 29.9% | 3 |
| final_cwe_rejected | final_near_is_other_labels_match | 5 | 6.5% | 1 |
| final_cwe_rejected | reduce_dropped_strict_match_as_duplicate | 5 | 6.5% | 2 |
| final_cwe_rejected | final_accepted_cwe_credited_to_other_label | 3 | 3.9% | 2 |
| map_only | reduce_dropped_strict_match_as_duplicate | 2 | 2.6% | 2 |
| map_only | final_near_credited_to_other_label | 1 | 1.3% | 1 |
| map_only | map_rejected_cwe_dropped_as_duplicate | 1 | 1.3% | 1 |
| map_only | map_rejected_cwe_dropped_as_unsupported | 1 | 1.3% | 1 |

## amr-fb / mapreduce-fb
### Observed-read definition

163 run-label pairs, 89 matched, 74 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no recorded read near an accepted location | 5 | 6.8% | 3.1% |
| Nearby read without a location match at Map or in the final report | 27 | 36.5% | 16.6% |
| Final location match with a rejected CWE | 38 | 51.4% | 23.3% |
| Map location match absent from the final report | 4 | 5.4% | 2.5% |

### Assignment-based definition

163 run-label pairs, 89 matched, 74 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no accepted location in an assigned file | 9 | 12.2% | 5.5% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 23 | 31.1% | 14.1% |
| Final location match with a rejected CWE | 38 | 51.4% | 23.3% |
| Map location match absent from the final report | 4 | 5.4% | 2.5% |

### Misses without a location match: assignment against recorded read

32 misses.

| The plan | no read near | read near only by other workers | read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| file not assigned | 5 | 4 | 0 | 9 |
| file assigned, shard complete | 0 | 0 | 23 | 23 |
| **Total** | 5 | 4 | 23 | 32 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 27 | 100.0% |
| The reads of one worker returned every label line | 27 | 100.0% |
| A reader held a signal within 10 lines of the label | 13 | 48.1% |
| Both | 13 | 48.1% |

### Observed-read definition, for each repository

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| realvuln-djangoat | 52 | 27 | 0 | 2 | 7 | 14 | 2 |
| realvuln-dvws-node | 77 | 38 | 0 | 3 | 13 | 21 | 2 |
| vc-claude-code-seeded-v2-support-desk-fastapi | 34 | 24 | 0 | 0 | 7 | 3 | 0 |
| **Total** | 163 | 89 | 0 | 5 | 27 | 38 | 4 |

### Assignment-based definition, for each repository

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| realvuln-djangoat | 52 | 27 | 0 | 5 | 0 | 4 | 14 | 2 |
| realvuln-dvws-node | 77 | 38 | 0 | 4 | 0 | 12 | 21 | 2 |
| vc-claude-code-seeded-v2-support-desk-fastapi | 34 | 24 | 0 | 0 | 0 | 7 | 3 | 0 |
| **Total** | 163 | 89 | 0 | 9 | 0 | 23 | 38 | 4 |

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_read | unread_no_selector_match | 3 | 4.1% | 2 |
| no_read | unread_out_of_scope | 2 | 2.7% | 1 |
| nearby_read_unreported | read_assigned_worker_complete | 15 | 20.3% | 3 |
| nearby_read_unreported | final_near_credited_to_other_label | 7 | 9.5% | 2 |
| nearby_read_unreported | read_in_unassigned_file | 4 | 5.4% | 2 |
| nearby_read_unreported | reported_range_covers_label_start_outside | 1 | 1.4% | 1 |
| final_cwe_rejected | final_near_rejected_cwe | 26 | 35.1% | 3 |
| final_cwe_rejected | reduce_dropped_strict_match_as_duplicate | 5 | 6.8% | 2 |
| final_cwe_rejected | final_near_is_other_labels_match | 4 | 5.4% | 1 |
| final_cwe_rejected | final_accepted_cwe_credited_to_other_label | 3 | 4.1% | 2 |
| map_only | reduce_dropped_strict_match_as_duplicate | 2 | 2.7% | 2 |
| map_only | final_near_credited_to_other_label | 1 | 1.4% | 1 |
| map_only | map_rejected_cwe_dropped_as_duplicate | 1 | 1.4% | 1 |


Score check: 0 label(s) differ from the matched labels in record.json.
