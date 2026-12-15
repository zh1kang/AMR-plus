# Feedback round

## Feedback round: amr to amr-fb

Final report: 18 labels gained, 4 lost.
Map output before Reduce: 9 labels gained, 0 lost.
Of the 18 final gains, 10 were strict matches in the Map output of the first pass.

| Gains in the final report by | Value | Labels |
|---|---|---:|
| origin of the matching finding | feedback_worker_finding | 8 |
| origin of the matching finding | first_pass_finding_survived_second_reduce | 10 |
| first-pass Reduce decision on that finding | not_in_first_pass_map | 8 |
| first-pass Reduce decision on that finding | rejected_duplicate | 8 |
| first-pass Reduce decision on that finding | rejected_other | 2 |
| first-pass category, observed read | final_cwe_rejected | 5 |
| first-pass category, observed read | map_only | 5 |
| first-pass category, observed read | nearby_read_unreported | 5 |
| first-pass category, observed read | no_read | 3 |
| first-pass category, assignment | assigned_unreported | 5 |
| first-pass category, assignment | final_cwe_rejected | 5 |
| first-pass category, assignment | map_only | 5 |
| first-pass category, assignment | not_assigned | 3 |
| first-pass final mode | not_reported_assigned_read | 5 |
| first-pass final mode | not_reported_unread_no_selector_match | 3 |
| first-pass final mode | reduce_dropped_strict_match | 10 |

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

## Feedback round: amr2 to amr2-fb

Final report: 17 labels gained, 0 lost.
Map output before Reduce: 15 labels gained, 0 lost.
Of the 17 final gains, 2 were strict matches in the Map output of the first pass.

| Gains in the final report by | Value | Labels |
|---|---|---:|
| origin of the matching finding | feedback_worker_finding | 15 |
| origin of the matching finding | first_pass_finding_survived_second_reduce | 2 |
| first-pass Reduce decision on that finding | not_in_first_pass_map | 15 |
| first-pass Reduce decision on that finding | rejected_duplicate | 2 |
| first-pass category, observed read | final_cwe_rejected | 3 |
| first-pass category, observed read | map_only | 2 |
| first-pass category, observed read | nearby_read_unreported | 11 |
| first-pass category, observed read | no_read | 1 |
| first-pass category, assignment | assigned_unreported | 6 |
| first-pass category, assignment | final_cwe_rejected | 3 |
| first-pass category, assignment | map_only | 2 |
| first-pass category, assignment | not_assigned | 6 |
| first-pass final mode | reduce_dropped_strict_match | 2 |
| first-pass final mode | unjudged | 15 |

| Label | Final | Map | First-pass category | First-pass final mode | Origin or loss |
|---|---|---|---|---|---|
| dvna-009 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| dvna-015 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| pygoat-003 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| pygoat-004 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| pygoat-005 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| pygoat-014 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| pygoat-033 | gained | gained | map_only | unjudged | feedback_worker_finding |
| pygoat-055 | gained | gained | no_read | unjudged | feedback_worker_finding |
| pygoat-062 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| vulnerable-node-015 | gained | gained | final_cwe_rejected | unjudged | feedback_worker_finding |
| realvuln-webgoat-java-0006 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| realvuln-webgoat-java-0028 | gained | same | final_cwe_rejected | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| realvuln-webgoat-java-0052 | gained | same | map_only | reduce_dropped_strict_match | first_pass_finding_survived_second_reduce |
| vc-claude-code-seeded-v2-fintech-lending-fastapi-enrich-003 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| vc-claude-code-seeded-v2-fintech-lending-fastapi-enrich-010 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi-enrich-002 | gained | gained | final_cwe_rejected | unjudged | feedback_worker_finding |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-037 | gained | gained | nearby_read_unreported | unjudged | feedback_worker_finding |

