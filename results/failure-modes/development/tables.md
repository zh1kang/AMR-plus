# Miss attribution from saved outputs

## development / mapreduce
### Observed-read definition

1554 run-label pairs, 490 matched, 1064 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 205 | 19.3% | 13.2% |
| Plan present, no recorded read near an accepted location | 125 | 11.7% | 8.0% |
| Nearby read without a location match at Map or in the final report | 466 | 43.8% | 30.0% |
| Final location match with a rejected CWE | 234 | 22.0% | 15.1% |
| Map location match absent from the final report | 34 | 3.2% | 2.2% |

### Assignment-based definition

1554 run-label pairs, 490 matched, 1064 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 205 | 19.3% | 13.2% |
| Plan present, no accepted location in an assigned file | 220 | 20.7% | 14.2% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 371 | 34.9% | 23.9% |
| Final location match with a rejected CWE | 234 | 22.0% | 15.1% |
| Map location match absent from the final report | 34 | 3.2% | 2.2% |

### Misses without a location match: assignment against recorded read

591 misses.

| The plan | no read near | read near | Total |
|---|---:|---:|---:|
| file not assigned | 118 | 102 | 220 |
| file assigned | 7 | 364 | 371 |
| **Total** | 125 | 466 | 591 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 466 | 100.0% |
| The reads of one worker returned every label line | 461 | 98.9% |

### Observed-read definition, for each repository

| Repository | Labels | matched | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|
| fineract | 372 | 31 | 124 | 41 | 147 | 25 | 4 |
| realvuln-djangoat | 156 | 78 | 0 | 6 | 18 | 43 | 11 |
| realvuln-dvws-node | 231 | 99 | 0 | 11 | 54 | 58 | 9 |
| realvuln-juice-shop | 243 | 65 | 81 | 19 | 42 | 31 | 5 |
| realvuln-openmrs-core | 150 | 22 | 0 | 34 | 83 | 9 | 2 |
| realvuln-shopizer | 174 | 41 | 0 | 11 | 83 | 36 | 3 |
| vc-claude-code-seeded-v2-support-desk-fastapi | 102 | 74 | 0 | 0 | 11 | 17 | 0 |
| vc-codex-high-seeded-v3-hr-payroll-remix | 126 | 80 | 0 | 3 | 28 | 15 | 0 |
| **Total** | 1554 | 490 | 205 | 125 | 466 | 234 | 34 |

### Assignment-based definition, for each repository

| Repository | Labels | matched | no_plan | not_assigned | assigned_unfinished | assigned_unreported | final_cwe_rejected | map_only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| fineract | 372 | 31 | 124 | 77 | 0 | 111 | 25 | 4 |
| realvuln-djangoat | 156 | 78 | 0 | 11 | 0 | 13 | 43 | 11 |
| realvuln-dvws-node | 231 | 99 | 0 | 17 | 0 | 48 | 58 | 9 |
| realvuln-juice-shop | 243 | 65 | 81 | 25 | 0 | 36 | 31 | 5 |
| realvuln-openmrs-core | 150 | 22 | 0 | 61 | 0 | 56 | 9 | 2 |
| realvuln-shopizer | 174 | 41 | 0 | 21 | 0 | 73 | 36 | 3 |
| vc-claude-code-seeded-v2-support-desk-fastapi | 102 | 74 | 0 | 0 | 0 | 11 | 17 | 0 |
| vc-codex-high-seeded-v3-hr-payroll-remix | 126 | 80 | 0 | 8 | 0 | 23 | 15 | 0 |
| **Total** | 1554 | 490 | 205 | 220 | 0 | 371 | 234 | 34 |

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_plan | no_plan | 205 | 19.3% | 2 |
| no_read | unread_no_selector_match | 112 | 10.5% | 7 |
| no_read | unread_assigned_lines_not_read | 7 | 0.7% | 3 |
| no_read | unread_out_of_scope | 6 | 0.6% | 1 |
| nearby_read_unreported | read_in_assigned_file | 340 | 32.0% | 8 |
| nearby_read_unreported | read_in_unassigned_file | 102 | 9.6% | 7 |
| nearby_read_unreported | final_near_credited_to_other_label | 21 | 2.0% | 7 |
| nearby_read_unreported | map_near_credited_to_other_label | 3 | 0.3% | 2 |
| final_cwe_rejected | final_near_rejected_cwe | 175 | 16.4% | 8 |
| final_cwe_rejected | final_near_is_other_labels_match | 28 | 2.6% | 7 |
| final_cwe_rejected | reduce_dropped_strict_match | 25 | 2.3% | 8 |
| final_cwe_rejected | final_accepted_cwe_credited_to_other_label | 6 | 0.6% | 3 |
| map_only | map_rejected_cwe_dropped | 14 | 1.3% | 5 |
| map_only | final_near_credited_to_other_label | 12 | 1.1% | 3 |
| map_only | reduce_dropped_strict_match | 8 | 0.8% | 4 |

### Reader verdicts inside each category

| Category | Judged | match | other_anchor | different_defect | no_match |
|---|---:|---:|---:|---:|---:|
| No plan | 205 | 0 | 0 | 0 | 205 |
| Plan present, no recorded read near an accepted location | 125 | 0 | 5 | 10 | 110 |
| Nearby read without a location match at Map or in the final report | 466 | 39 | 80 | 125 | 222 |
| Final location match with a rejected CWE | 234 | 141 | 15 | 55 | 23 |
| Map location match absent from the final report | 34 | 4 | 8 | 14 | 8 |
| **Total** | 1064 | 184 | 108 | 204 | 568 |

### Final modes

| Mode | Misses | Share of misses | Repositories |
|---|---:|---:|---:|
| not_reported_read_in_assigned_file | 363 | 34.1% | 8 |
| no_plan | 205 | 19.3% | 2 |
| same_flaw_cwe_not_accepted | 112 | 10.5% | 8 |
| not_reported_unread_no_selector_match | 108 | 10.2% | 7 |
| same_flaw_other_anchor | 103 | 9.7% | 7 |
| not_reported_incidental_read | 81 | 7.6% | 7 |
| same_flaw_outside_line_tolerance | 38 | 3.6% | 6 |
| reduce_dropped_strict_match | 33 | 3.1% | 8 |
| not_reported_unread_other | 12 | 1.1% | 4 |
| same_flaw_credited_to_other_label | 9 | 0.8% | 4 |

### Final modes against the observed-read categories

| Final mode | no_plan | no_read | nearby_read_unreported | final_cwe_rejected | map_only | Total |
|---|---:|---:|---:|---:|---:|---:|
| not_reported_read_in_assigned_file | 0 | 0 | 267 | 76 | 20 | 363 |
| no_plan | 205 | 0 | 0 | 0 | 0 | 205 |
| same_flaw_cwe_not_accepted | 0 | 0 | 5 | 107 | 0 | 112 |
| not_reported_unread_no_selector_match | 0 | 108 | 0 | 0 | 0 | 108 |
| same_flaw_other_anchor | 0 | 5 | 81 | 14 | 3 | 103 |
| not_reported_incidental_read | 0 | 0 | 80 | 1 | 0 | 81 |
| same_flaw_outside_line_tolerance | 0 | 0 | 29 | 6 | 3 | 38 |
| reduce_dropped_strict_match | 0 | 0 | 0 | 25 | 8 | 33 |
| not_reported_unread_other | 0 | 12 | 0 | 0 | 0 | 12 |
| same_flaw_credited_to_other_label | 0 | 0 | 4 | 5 | 0 | 9 |
| **Total** | 205 | 125 | 466 | 234 | 34 | 1064 |

### Where the cited finding stands, misses with a finding that states the labelled flaw

| Final mode | Verdict | Stage of the finding | Place | CWE | Misses |
|---|---|---|---|---|---:|
| reduce_dropped_strict_match | match | final report | same file, start more than 10 lines away | accepted | 4 |
| reduce_dropped_strict_match | match | final report | same file, start more than 10 lines away | not accepted | 1 |
| reduce_dropped_strict_match | match | final report | same file, start within 10 lines | accepted | 3 |
| reduce_dropped_strict_match | match | final report | same file, start within 10 lines | not accepted | 16 |
| reduce_dropped_strict_match | other_anchor | final report | same file, start more than 10 lines away | accepted | 6 |
| same_flaw_credited_to_other_label | match | final report | same file, start within 10 lines | accepted | 9 |
| same_flaw_cwe_not_accepted | match | final report | same file, start within 10 lines | not accepted | 112 |
| same_flaw_other_anchor | match | final report | other file | accepted | 1 |
| same_flaw_other_anchor | other_anchor | final report | other file | accepted | 61 |
| same_flaw_other_anchor | other_anchor | final report | other file | not accepted | 21 |
| same_flaw_other_anchor | other_anchor | final report | same file, start more than 10 lines away | accepted | 5 |
| same_flaw_other_anchor | other_anchor | final report | same file, start more than 10 lines away | not accepted | 14 |
| same_flaw_other_anchor | other_anchor | final report | same file, start within 10 lines | not accepted | 1 |
| same_flaw_outside_line_tolerance | match | final report | same file, start more than 10 lines away | accepted | 27 |
| same_flaw_outside_line_tolerance | match | final report | same file, start more than 10 lines away | not accepted | 11 |


Score check: 0 label(s) differ from the matched labels in record.json.

Stage check: 0 label(s) differ from the saved stage file.
