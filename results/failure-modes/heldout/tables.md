# Miss attribution

Work directories: RUNS/heldout/amr, RUNS/heldout/amr-fb

## amr / mapreduce
### Observed-read definition

695 run-label pairs, 295 matched, 400 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no recorded read near an accepted location | 45 | 11.2% | 6.5% |
| Nearby read without a location match at Map or in the final report | 191 | 47.8% | 27.5% |
| Final location match with a rejected CWE | 136 | 34.0% | 19.6% |
| Map location match absent from the final report | 28 | 7.0% | 4.0% |

### Assignment-based definition

695 run-label pairs, 295 matched, 400 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no accepted location in an assigned file | 85 | 21.2% | 12.2% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 151 | 37.8% | 21.7% |
| Final location match with a rejected CWE | 136 | 34.0% | 19.6% |
| Map location match absent from the final report | 28 | 7.0% | 4.0% |

### Misses without a location match: assignment against recorded read

236 misses.

| The plan | no read near | read near only by other workers | read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| file not assigned | 41 | 44 | 0 | 85 |
| file assigned, shard complete | 4 | 0 | 147 | 151 |
| **Total** | 45 | 44 | 147 | 236 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 191 | 100.0% |
| The reads of one worker returned every label line | 189 | 99.0% |
| A reader held a signal within 10 lines of the label | 97 | 50.8% |
| Both | 96 | 50.3% |

### Observed-read definition, for each repository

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

### Assignment-based definition, for each repository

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

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_read | unread_no_selector_match | 41 | 10.2% | 9 |
| no_read | unread_assigned_lines_not_read | 4 | 1.0% | 2 |
| nearby_read_unreported | read_assigned_worker_complete | 101 | 25.2% | 14 |
| nearby_read_unreported | read_in_unassigned_file | 44 | 11.0% | 10 |
| nearby_read_unreported | final_near_credited_to_other_label | 17 | 4.2% | 9 |
| nearby_read_unreported | read_assigned_worker_at_turn_limit | 11 | 2.8% | 3 |
| nearby_read_unreported | reported_range_covers_label_start_outside | 11 | 2.8% | 5 |
| nearby_read_unreported | read_assigned_worker_unfinished | 5 | 1.2% | 4 |
| nearby_read_unreported | reduce_dropped_strict_match_as_unsupported | 1 | 0.2% | 1 |
| nearby_read_unreported | reduce_merged_neighbour_labels_finding | 1 | 0.2% | 1 |
| final_cwe_rejected | final_near_rejected_cwe | 118 | 29.5% | 16 |
| final_cwe_rejected | reduce_dropped_strict_match_as_duplicate | 12 | 3.0% | 7 |
| final_cwe_rejected | final_near_is_other_labels_match | 6 | 1.5% | 4 |
| map_only | final_near_credited_to_other_label | 12 | 3.0% | 8 |
| map_only | reduce_dropped_strict_match_as_duplicate | 6 | 1.5% | 5 |
| map_only | map_rejected_cwe_dropped_as_duplicate | 4 | 1.0% | 4 |
| map_only | reduce_dropped_strict_match_as_unsupported | 3 | 0.8% | 3 |
| map_only | reduce_merged_neighbour_labels_finding | 3 | 0.8% | 2 |

### Reader verdicts inside each category

| Category | Judged | match | other_anchor | different_defect | no_match |
|---|---:|---:|---:|---:|---:|
| No plan | 0 | 0 | 0 | 0 | 0 |
| Plan present, no recorded read near an accepted location | 45 | 0 | 1 | 4 | 40 |
| Nearby read without a location match at Map or in the final report | 191 | 29 | 21 | 91 | 50 |
| Final location match with a rejected CWE | 136 | 105 | 5 | 26 | 0 |
| Map location match absent from the final report | 28 | 23 | 0 | 5 | 0 |
| **Total** | 400 | 157 | 27 | 126 | 90 |

Label notes of the reader: ok 373, duplicate 13, scope 7, questionable 7.

### Final modes

| Mode | Misses | Share of misses | Repositories |
|---|---:|---:|---:|
| not_reported_assigned_read | 115 | 28.8% | 15 |
| same_flaw_cwe_not_accepted | 97 | 24.2% | 16 |
| not_reported_unread_no_selector_match | 40 | 10.0% | 9 |
| not_reported_incidental_read | 36 | 9.0% | 10 |
| same_flaw_outside_line_tolerance | 29 | 7.2% | 9 |
| same_flaw_other_anchor | 27 | 6.8% | 8 |
| reduce_dropped_strict_match | 26 | 6.5% | 10 |
| not_reported_assigned_read_cut_short | 20 | 5.0% | 7 |
| reduce_dropped_only_report_of_flaw | 6 | 1.5% | 3 |
| not_reported_unread_other | 4 | 1.0% | 2 |

### Final modes against the observed-read categories

| Final mode | no_read | nearby_read_unreported | final_cwe_rejected | map_only | Total |
|---|---:|---:|---:|---:|---:|
| not_reported_assigned_read | 0 | 88 | 22 | 5 | 115 |
| same_flaw_cwe_not_accepted | 0 | 7 | 84 | 6 | 97 |
| not_reported_unread_no_selector_match | 40 | 0 | 0 | 0 | 40 |
| not_reported_incidental_read | 0 | 35 | 1 | 0 | 36 |
| same_flaw_outside_line_tolerance | 0 | 21 | 5 | 3 | 29 |
| same_flaw_other_anchor | 1 | 21 | 5 | 0 | 27 |
| reduce_dropped_strict_match | 0 | 2 | 12 | 12 | 26 |
| not_reported_assigned_read_cut_short | 0 | 17 | 3 | 0 | 20 |
| reduce_dropped_only_report_of_flaw | 0 | 0 | 4 | 2 | 6 |
| not_reported_unread_other | 4 | 0 | 0 | 0 | 4 |
| **Total** | 45 | 191 | 136 | 28 | 400 |

### Where the cited finding stands, misses with a finding that states the labelled flaw

| Final mode | Verdict | Stage of the finding | Place | CWE | Misses |
|---|---|---|---|---|---:|
| reduce_dropped_only_report_of_flaw | match | Map output only | same file, start within 10 lines | not accepted | 6 |
| reduce_dropped_strict_match | match | Map output only | same file, start within 10 lines | accepted | 4 |
| reduce_dropped_strict_match | match | final report | same file, start more than 10 lines away | accepted | 5 |
| reduce_dropped_strict_match | match | final report | same file, start more than 10 lines away | not accepted | 2 |
| reduce_dropped_strict_match | match | final report | same file, start within 10 lines | accepted | 4 |
| reduce_dropped_strict_match | match | final report | same file, start within 10 lines | not accepted | 10 |
| same_flaw_cwe_not_accepted | match | final report | same file, start within 10 lines | not accepted | 97 |
| same_flaw_other_anchor | other_anchor | final report | other file | accepted | 9 |
| same_flaw_other_anchor | other_anchor | final report | other file | not accepted | 16 |
| same_flaw_other_anchor | other_anchor | final report | same file, start more than 10 lines away | accepted | 1 |
| same_flaw_other_anchor | other_anchor | final report | same file, start more than 10 lines away | not accepted | 1 |
| same_flaw_outside_line_tolerance | match | final report | same file, start more than 10 lines away | accepted | 18 |
| same_flaw_outside_line_tolerance | match | final report | same file, start more than 10 lines away | not accepted | 11 |

## amr-fb / mapreduce-fb
### Observed-read definition

695 run-label pairs, 309 matched, 386 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no recorded read near an accepted location | 40 | 10.4% | 5.8% |
| Nearby read without a location match at Map or in the final report | 183 | 47.4% | 26.3% |
| Final location match with a rejected CWE | 141 | 36.5% | 20.3% |
| Map location match absent from the final report | 22 | 5.7% | 3.2% |

### Assignment-based definition

695 run-label pairs, 309 matched, 386 missed.

| Recorded outcome | Misses | Share of misses | Share of pairs |
|---|---:|---:|---:|
| No plan | 0 | 0.0% | 0.0% |
| Plan present, no accepted location in an assigned file | 80 | 20.7% | 11.5% |
| File assigned, no shard of it complete | 0 | 0.0% | 0.0% |
| File assigned and its shard complete, no location match at Map or in the final report | 143 | 37.0% | 20.6% |
| Final location match with a rejected CWE | 141 | 36.5% | 20.3% |
| Map location match absent from the final report | 22 | 5.7% | 3.2% |

### Misses without a location match: assignment against recorded read

223 misses.

| The plan | no read near | read near only by other workers | read near by an assigned worker | Total |
|---|---:|---:|---:|---:|
| file not assigned | 36 | 42 | 2 | 80 |
| file assigned, shard complete | 4 | 0 | 139 | 143 |
| **Total** | 40 | 42 | 141 | 223 |

### Strength of the read evidence, misses with a nearby read

| Evidence | Misses | Share |
|---|---:|---:|
| A read within 10 lines of the label | 183 | 100.0% |
| The reads of one worker returned every label line | 182 | 99.5% |
| A reader held a signal within 10 lines of the label | 89 | 48.6% |
| Both | 89 | 48.6% |

### Observed-read definition, for each repository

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

### Assignment-based definition, for each repository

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

### Script-decided modes inside each observed-read category

| Category | Mode | Misses | Share of misses | Repositories |
|---|---|---:|---:|---:|
| no_read | unread_no_selector_match | 36 | 9.3% | 8 |
| no_read | unread_assigned_lines_not_read | 4 | 1.0% | 2 |
| nearby_read_unreported | read_assigned_worker_complete | 97 | 25.1% | 12 |
| nearby_read_unreported | read_in_unassigned_file | 43 | 11.1% | 10 |
| nearby_read_unreported | final_near_credited_to_other_label | 14 | 3.6% | 8 |
| nearby_read_unreported | reported_range_covers_label_start_outside | 12 | 3.1% | 6 |
| nearby_read_unreported | read_assigned_worker_at_turn_limit | 10 | 2.6% | 3 |
| nearby_read_unreported | read_assigned_worker_unfinished | 5 | 1.3% | 4 |
| nearby_read_unreported | map_near_credited_to_other_label | 1 | 0.3% | 1 |
| nearby_read_unreported | reduce_merged_neighbour_labels_finding | 1 | 0.3% | 1 |
| final_cwe_rejected | final_near_rejected_cwe | 126 | 32.6% | 16 |
| final_cwe_rejected | reduce_dropped_strict_match_as_duplicate | 10 | 2.6% | 7 |
| final_cwe_rejected | final_near_is_other_labels_match | 5 | 1.3% | 3 |
| map_only | final_near_credited_to_other_label | 10 | 2.6% | 6 |
| map_only | reduce_dropped_strict_match_as_duplicate | 5 | 1.3% | 5 |
| map_only | reduce_merged_neighbour_labels_finding | 3 | 0.8% | 2 |
| map_only | map_rejected_cwe_dropped_as_duplicate | 2 | 0.5% | 2 |
| map_only | reduce_dropped_strict_match_as_unsupported | 2 | 0.5% | 2 |

### Reader verdicts inside each category

| Category | Judged | match | other_anchor | different_defect | no_match |
|---|---:|---:|---:|---:|---:|
| No plan | 0 | 0 | 0 | 0 | 0 |
| Plan present, no recorded read near an accepted location | 40 | 0 | 1 | 3 | 36 |
| Nearby read without a location match at Map or in the final report | 183 | 29 | 21 | 89 | 44 |
| Final location match with a rejected CWE | 141 | 111 | 5 | 25 | 0 |
| Map location match absent from the final report | 22 | 17 | 0 | 5 | 0 |
| **Total** | 386 | 157 | 27 | 122 | 80 |

Label notes of the reader: ok 359, duplicate 13, scope 7, questionable 7.

### Final modes

| Mode | Misses | Share of misses | Repositories |
|---|---:|---:|---:|
| not_reported_assigned_read | 107 | 27.7% | 15 |
| same_flaw_cwe_not_accepted | 103 | 26.7% | 16 |
| not_reported_incidental_read | 35 | 9.1% | 10 |
| not_reported_unread_no_selector_match | 35 | 9.1% | 7 |
| same_flaw_outside_line_tolerance | 31 | 8.0% | 9 |
| same_flaw_other_anchor | 26 | 6.7% | 8 |
| reduce_dropped_strict_match | 21 | 5.4% | 10 |
| not_reported_assigned_read_cut_short | 20 | 5.2% | 7 |
| not_reported_unread_other | 4 | 1.0% | 2 |
| reduce_dropped_only_report_of_flaw | 4 | 1.0% | 2 |

### Final modes against the observed-read categories

| Final mode | no_read | nearby_read_unreported | final_cwe_rejected | map_only | Total |
|---|---:|---:|---:|---:|---:|
| not_reported_assigned_read | 0 | 81 | 21 | 5 | 107 |
| same_flaw_cwe_not_accepted | 0 | 6 | 92 | 5 | 103 |
| not_reported_incidental_read | 0 | 34 | 1 | 0 | 35 |
| not_reported_unread_no_selector_match | 35 | 0 | 0 | 0 | 35 |
| same_flaw_outside_line_tolerance | 0 | 23 | 6 | 2 | 31 |
| same_flaw_other_anchor | 1 | 20 | 5 | 0 | 26 |
| reduce_dropped_strict_match | 0 | 1 | 10 | 10 | 21 |
| not_reported_assigned_read_cut_short | 0 | 17 | 3 | 0 | 20 |
| not_reported_unread_other | 4 | 0 | 0 | 0 | 4 |
| reduce_dropped_only_report_of_flaw | 0 | 1 | 3 | 0 | 4 |
| **Total** | 40 | 183 | 141 | 22 | 386 |

### Where the cited finding stands, misses with a finding that states the labelled flaw

| Final mode | Verdict | Stage of the finding | Place | CWE | Misses |
|---|---|---|---|---|---:|
| reduce_dropped_only_report_of_flaw | match | Map output only | same file, start within 10 lines | not accepted | 3 |
| reduce_dropped_only_report_of_flaw | other_anchor | Map output only | other file | not accepted | 1 |
| reduce_dropped_strict_match | match | Map output only | same file, start within 10 lines | accepted | 2 |
| reduce_dropped_strict_match | match | final report | same file, start more than 10 lines away | accepted | 3 |
| reduce_dropped_strict_match | match | final report | same file, start more than 10 lines away | not accepted | 3 |
| reduce_dropped_strict_match | match | final report | same file, start within 10 lines | accepted | 3 |
| reduce_dropped_strict_match | match | final report | same file, start within 10 lines | not accepted | 9 |
| same_flaw_cwe_not_accepted | match | final report | same file, start within 10 lines | not accepted | 103 |
| same_flaw_other_anchor | other_anchor | final report | other file | accepted | 8 |
| same_flaw_other_anchor | other_anchor | final report | other file | not accepted | 16 |
| same_flaw_other_anchor | other_anchor | final report | same file, start more than 10 lines away | accepted | 1 |
| same_flaw_other_anchor | other_anchor | final report | same file, start more than 10 lines away | not accepted | 1 |
| same_flaw_outside_line_tolerance | match | final report | same file, start more than 10 lines away | accepted | 21 |
| same_flaw_outside_line_tolerance | match | final report | same file, start more than 10 lines away | not accepted | 10 |


Score check: 0 label(s) differ from the matched labels in record.json.
