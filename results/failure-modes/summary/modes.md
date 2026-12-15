# Final failure modes

## Final modes, all cohorts and arms

Each cell: misses, share of the misses of that column, repositories.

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

## Rules of the final modes

The checks run in this order, and the first that holds gives the mode.

1. `no_plan` - Script. The run has no plan.
2. `reduce_dropped_strict_match` - Script. The label is a strict match in the Map output and not in the final report.
3. `unjudged` - No reader judgment for this miss.
4. `reduce_dropped_only_report_of_flaw` - Reader. The only finding that describes the labelled flaw is a Map finding that is not a strict match and that Reduce dropped.
5. `same_flaw_other_anchor` - Reader. A final finding describes the labelled flaw at other code: a caller, a route, a configuration or another file.
6. `same_flaw_outside_line_tolerance` - Reader. A final finding in the label's file describes the labelled flaw in the label's code; it starts more than 10 lines from the label.
7. `same_flaw_credited_to_other_label` - Reader. A final finding within 10 lines with an accepted CWE describes the labelled flaw; the one-to-one matcher gave it to another label.
8. `same_flaw_cwe_not_accepted` - Reader. A final finding within 10 lines describes the labelled flaw; its CWE is outside the accepted set.
9. `not_reported_unread_no_selector_match` - Reader and script. No finding describes the flaw; no recorded read near the label; no selector matched the file.
10. `not_reported_unread_other` - Reader and script. No finding describes the flaw; no recorded read near the label; the file is out of scope, or its shard did not finish, or the shard did not read the lines.
11. `not_reported_incidental_read` - Reader and script. No finding describes the flaw; the only reads near the label are by workers that held no signal in the file.
12. `not_reported_read_in_assigned_file` - Reader and script. No finding describes the flaw; a worker read near the label in an assigned file (saved outputs: the worker is not known).
13. `not_reported_assigned_read` - Reader and script. No finding describes the flaw; a complete assigned worker read near the label inside its turn limit.
14. `not_reported_assigned_read_cut_short` - Reader and script. No finding describes the flaw; the assigned workers that read near the label ended at the turn limit or did not complete.

## Rules of the script-decided modes

- `no_plan` - The last attempt of the run has no files.json: the planner gave no valid plan.
- `reduce_dropped_strict_match_as_duplicate` - The strict matcher gives the label a finding of the Map output, and Reduce rejected that finding as a duplicate of a finding that does not match the label.
- `reduce_dropped_strict_match_as_unsupported` - The strict matcher gives the label a finding of the Map output, and Reduce rejected that finding for a reason other than a duplicate.
- `reduce_dropped_strict_match_no_decision` - The strict matcher gives the label a finding of the Map output that has no Reduce decision.
- `reduce_merged_neighbour_labels_finding` - The strict matcher gives the label a finding of the Map output that Reduce accepted, and Reduce rejected the Map finding of a neighbour label as its duplicate; in the final report the one-to-one matcher gives the one finding left to the neighbour label.
- `reduce_dropped_strict_match` - The strict matcher gives the label a finding of the Map output that is absent from the final report; the Reduce decision is not in the saved outputs.
- `final_accepted_cwe_credited_to_other_label` - A final finding within 10 lines has an accepted CWE, and the one-to-one matcher gave every such finding to another label.
- `final_near_is_other_labels_match` - Every final finding within 10 lines has a CWE the label rejects and is the strict match of another label.
- `final_near_rejected_cwe` - A final finding within 10 lines has a CWE the label rejects and is the strict match of no label.
- `map_rejected_cwe_dropped_as_duplicate` - Only Map findings are within 10 lines, each with a CWE the label rejects, and Reduce rejected them as duplicates.
- `map_rejected_cwe_dropped_as_unsupported` - Only Map findings are within 10 lines, each with a CWE the label rejects, and Reduce rejected them for a reason other than a duplicate.
- `map_rejected_cwe_dropped` - Only Map findings are within 10 lines, each with a CWE the label rejects; the Reduce decision is not in the saved outputs.
- `final_near_credited_to_other_label` - A final finding is within 10 lines, and the one-to-one location-only matcher gave every such finding to another label.
- `map_near_credited_to_other_label` - A Map finding is within 10 lines and none is in the final report there; the one-to-one location-only matcher gave every such Map finding to another label.
- `reported_range_covers_label_start_outside` - A finding's line range covers the label's first line, and the finding starts more than 10 lines before it.
- `read_in_unassigned_file` - A worker read within 10 lines of the label in a file that no selector matched.
- `read_only_by_unassigned_worker` - The file has signals, and only workers without a signal (or a feedback start file) in it read within 10 lines of the label.
- `read_assigned_worker_unfinished` - The assigned workers that read within 10 lines of the label did not complete.
- `read_assigned_worker_at_turn_limit` - Every complete assigned worker that read within 10 lines of the label ended at its turn limit (the wrap-up turn ran).
- `read_assigned_worker_complete` - A complete assigned worker read within 10 lines of the label inside its turn limit.
- `read_in_assigned_file` - A worker read within 10 lines of the label in a file with a selector match (saved outputs: the worker is not known).
- `unread_out_of_scope` - No recorded read near the label; the plan's scope excludes the file.
- `unread_no_selector_match` - No recorded read near the label; the file is in scope and no selector matched it.
- `unread_shard_unfinished` - No recorded read near the label; the file has signals and no shard of it completed.
- `unread_assigned_lines_not_read` - No recorded read near the label; a shard of the file completed.

## Example traces for each final mode

The first 3 labels of each mode in the order of repository and label, one for each repository where that is possible.

### Development AMR

- `not_reported_read_in_assigned_file` (363)
  - `fineract-java-0001` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/infrastructure/core/config/SecurityConfig.java:265` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-016` (run 1) at `app/views/sessions/views.py:52` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-004` (run 1) at `app.js:88` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
- `no_plan` (205)
  - `fineract-java-0001` (run 3) at `fineract-provider/src/main/java/org/apache/fineract/infrastructure/core/config/SecurityConfig.java:265` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-3/record.json`
  - `juice-shop-001` (run 3) at `data/static/users.yml:1` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-juice-shop-3/record.json`
  - `fineract-java-0002` (run 3) at `fineract-core/src/main/java/org/apache/fineract/organisation/monetary/api/CurrenciesApiResource.java:63` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-3/record.json`
- `same_flaw_cwe_not_accepted` (112)
  - `fineract-java-0041` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/infrastructure/bulkimport/api/BulkImportApiResource.java:62` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-013` (run 1) at `app/views/users/work_info/views.py:12` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-003` (run 1) at `app.js:49` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
- `not_reported_unread_no_selector_match` (108)
  - `fineract-java-0014` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/portfolio/account/service/AccountTransfersWritePlatformServiceImpl.java:131` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-036` (run 1) at `template/users/performance/index.html:57` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-058` (run 1) at `public/home.html:36` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
- `same_flaw_other_anchor` (103)
  - `fineract-java-0009` (run 1) at `fineract-core/src/main/java/org/apache/fineract/useradministration/domain/AppUser.java:624` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-046` (run 1) at `template/layouts/shared/not_logged_in.html:47` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-002` (run 1) at `.env:10` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
- `not_reported_incidental_read` (81)
  - `fineract-java-0019` (run 1) at `fineract-accounting/src/main/java/org/apache/fineract/accounting/closure/service/GLClosureWritePlatformServiceJpaRepositoryImpl.java:121` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-034` (run 1) at `template/admin/modal.html:7` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-052` (run 2) at `docker-compose.yml:8` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-2/record.json`
- `same_flaw_outside_line_tolerance` (38)
  - `fineract-java-0097` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/spm/api/ScorecardApiResource.java:87` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-008` (run 1) at `app/views/sessions/views.py:43` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-014` (run 1) at `controllers/notebook.js:151` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
- `reduce_dropped_strict_match` (33)
  - `fineract-java-0037` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/template/service/TemplateMergeServiceImpl.java:85` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `djangoat-020` (run 1) at `app/views/admin/views.py:39` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-djangoat-1/record.json`
  - `dvws-node-013` (run 1) at `controllers/notebook.js:141` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
- `not_reported_unread_other` (12)
  - `fineract-java-0018` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/portfolio/loanaccount/service/LoanWritePlatformServiceJpaRepositoryImpl.java:1489` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `dvws-node-001` (run 1) at `.env:4` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
  - `realvuln-openmrs-core-java-0019` (run 3) at `api/src/main/java/org/openmrs/api/impl/OrderServiceImpl.java:192` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-openmrs-core-3/record.json`
- `same_flaw_credited_to_other_label` (9)
  - `fineract-java-0101` (run 1) at `fineract-provider/src/main/java/org/apache/fineract/infrastructure/sms/api/SmsApiResource.java:89` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/fineract-1/record.json`
  - `dvws-node-066` (run 1) at `routes/users.js:26` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-dvws-node-1/record.json`
  - `realvuln-shopizer-java-0004` (run 1) at `sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/store/MerchantStoreApi.java:104` - `experiments/realvuln/results/2026-11-23-frozen-baseline/records/mapreduce/realvuln-shopizer-1/record.json`

### Held-out AMR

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

### Held-out AMR+

- `not_reported_assigned_read` (107)
  - `realvuln-broadleafcommerce-java-0009` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/cart/BroadleafCartController.java:274` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-broadleafcommerce-1/attempt-0/report.json (f-0159)`; digest `heldout/digests/amr-fb/realvuln-broadleafcommerce-1.txt`
  - `dvna-009` (run 1) at `core/passport.js:35` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-dvna-1/attempt-0/report.json (f-0040)`; digest `heldout/digests/amr-fb/realvuln-dvna-1.txt`
  - `realvuln-halo-java-0008` (run 1) at `application/src/main/java/run/halo/app/core/user/service/impl/EmailPasswordRecoveryServiceImpl.java:78` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-halo-1/attempt-1/report.json (f-0053)`; digest `heldout/digests/amr-fb/realvuln-halo-1.txt`
- `same_flaw_cwe_not_accepted` (103)
  - `realvuln-broadleafcommerce-java-0034` (run 1) at `core/broadleaf-profile-web/src/main/java/org/broadleafcommerce/profile/web/core/security/RestApiCustomerStateFilter.java:73` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-broadleafcommerce-1/attempt-0/report.json (f-0171)`; digest `heldout/digests/amr-fb/realvuln-broadleafcommerce-1.txt`
  - `dvna-008` (run 1) at `core/authHandler.js:78` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-dvna-1/attempt-0/report.json (f-0035)`; digest `heldout/digests/amr-fb/realvuln-dvna-1.txt`
  - `realvuln-halo-java-0001` (run 1) at `application/src/main/java/run/halo/app/theme/finders/impl/CommentPublicQueryServiceImpl.java:56` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-halo-1/attempt-1/report.json (f-0101)`; digest `heldout/digests/amr-fb/realvuln-halo-1.txt`
- `not_reported_incidental_read` (35)
  - `realvuln-broadleafcommerce-java-0003` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/checkout/BroadleafPaymentInfoController.java:91` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-broadleafcommerce-1/attempt-0/shard-0194.json`; digest `heldout/digests/amr-fb/realvuln-broadleafcommerce-1.txt`
  - `realvuln-halo-java-0012` (run 1) at `application/src/main/resources/application-dev.yaml:49` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-halo-1/attempt-1/report.json (f-0072)`; digest `heldout/digests/amr-fb/realvuln-halo-1.txt`
  - `realvuln-jeecgboot-java-0066` (run 1) at `jeecg-boot/jeecg-server-cloud/jeecg-visual/jeecg-cloud-xxljob/src/main/resources/application.properties:79` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/shard-1113.json`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
- `not_reported_unread_no_selector_match` (35)
  - `realvuln-broadleafcommerce-java-0004` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/checkout/BroadleafPaymentInfoController.java:197` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-broadleafcommerce-1/attempt-0/files.json`; digest `heldout/digests/amr-fb/realvuln-broadleafcommerce-1.txt`
  - `realvuln-jeecgboot-java-0053` (run 1) at `jeecg-boot/jeecg-server-cloud/jeecg-cloud-nacos/docs/DEFAULT_GROUP/jeecg.yaml:6` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/files.json`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0044` (run 1) at `A极其重要/01-docs/dockerfile/mysql8/start.sh:10` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-lamp-cloud-1/attempt-0/files.json`; digest `heldout/digests/amr-fb/realvuln-lamp-cloud-1.txt`
- `same_flaw_outside_line_tolerance` (31)
  - `realvuln-broadleafcommerce-java-0002` (run 1) at `core/broadleaf-framework-web/src/main/java/org/broadleafcommerce/core/web/controller/account/BroadleafManageCustomerPaymentsController.java:124` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-broadleafcommerce-1/attempt-0/report.json (f-0144)`; digest `heldout/digests/amr-fb/realvuln-broadleafcommerce-1.txt`
  - `realvuln-jeecgboot-java-0002` (run 1) at `jeecg-boot/jeecg-boot-module/jeecg-boot-module-airag/src/main/java/org/jeecg/modules/airag/llm/controller/AiragKnowledgeController.java:365` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/report.json (f-0157)`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0033` (run 1) at `lamp-system/lamp-system-controller/src/main/java/top/tangyh/lamp/system/controller/tenant/DefUserController.java:205` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-lamp-cloud-1/attempt-0/report.json (f-0306)`; digest `heldout/digests/amr-fb/realvuln-lamp-cloud-1.txt`
- `same_flaw_other_anchor` (26)
  - `realvuln-jeecgboot-java-0025` (run 1) at `jeecg-boot/jeecg-boot-module/jeecg-boot-module-airag/src/main/java/org/jeecg/modules/airag/llm/service/impl/AiragKnowledgeDocServiceImpl.java:94` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/report.json (f-0157)`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0011` (run 1) at `lamp-base/lamp-base-biz/src/main/java/top/tangyh/lamp/file/service/impl/FileServiceImpl.java:86` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-lamp-cloud-1/attempt-0/report.json (f-0082)`; digest `heldout/digests/amr-fb/realvuln-lamp-cloud-1.txt`
  - `realvuln-mall-java-0016` (run 1) at `mall-admin/src/main/resources/application.yml:46` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-mall-1/attempt-0/report.json (f-0016)`; digest `heldout/digests/amr-fb/realvuln-mall-1.txt`
- `reduce_dropped_strict_match` (21)
  - `realvuln-jeecgboot-java-0045` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-biz/src/main/java/org/jeecg/modules/openapi/controller/OpenApiController.java:201` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/map-findings.json (f-0235)`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0019` (run 1) at `lamp-oauth/lamp-oauth-controller/src/main/java/top/tangyh/lamp/oauth/controller/GeneralController.java:36` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-lamp-cloud-1/attempt-0/report.json (f-0199)`; digest `heldout/digests/amr-fb/realvuln-lamp-cloud-1.txt`
  - `realvuln-mall-java-0052` (run 1) at `mall-security/src/main/java/com/macro/mall/security/config/SecurityConfig.java:56` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-mall-1/attempt-0/map-findings.json (f-0383)`; digest `heldout/digests/amr-fb/realvuln-mall-1.txt`
- `not_reported_assigned_read_cut_short` (20)
  - `realvuln-halo-java-0003` (run 1) at `application/src/main/java/run/halo/app/security/device/DeviceServiceImpl.java:102` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-halo-1/attempt-1/shard-0076.json`; digest `heldout/digests/amr-fb/realvuln-halo-1.txt`
  - `realvuln-jeecgboot-java-0012` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-biz/src/main/java/org/jeecg/modules/system/controller/SysDictController.java:844` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/report.json (f-0302)`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
  - `realvuln-lamp-cloud-java-0041` (run 1) at `lamp-base/lamp-base-controller/src/main/java/top/tangyh/lamp/file/controller/FileAnyoneController.java:63` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-lamp-cloud-1/attempt-0/report.json (f-0081)`; digest `heldout/digests/amr-fb/realvuln-lamp-cloud-1.txt`
- `not_reported_unread_other` (4)
  - `realvuln-jeecgboot-java-0063` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-start/src/main/resources/application-postgresql.yml:40` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/files.json`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
  - `realvuln-securityshepherd-java-0001` (run 1) at `src/main/resources/database/coreSchema.sql:830` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-securityshepherd-1/attempt-1/files.json`; digest `heldout/digests/amr-fb/realvuln-securityshepherd-1.txt`
  - `realvuln-jeecgboot-java-0064` (run 1) at `jeecg-boot/jeecg-module-system/jeecg-system-start/src/main/resources/application-docker.yml:40` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-jeecgboot-1/attempt-0/files.json`; digest `heldout/digests/amr-fb/realvuln-jeecgboot-1.txt`
- `reduce_dropped_only_report_of_flaw` (4)
  - `realvuln-lamp-cloud-java-0026` (run 1) at `lamp-support/lamp-monitor/src/main/java/top/tangyh/lamp/MonitorServerApplication.java:18` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-lamp-cloud-1/attempt-0/map-findings.json (f-0267)`; digest `heldout/digests/amr-fb/realvuln-lamp-cloud-1.txt`
  - `realvuln-mall-java-0015` (run 1) at `mall-portal/src/main/java/com/macro/mall/portal/service/impl/UmsMemberServiceImpl.java:120` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-mall-1/attempt-0/map-findings.json (f-0372)`; digest `heldout/digests/amr-fb/realvuln-mall-1.txt`
  - `realvuln-mall-java-0046` (run 1) at `mall-portal/src/main/java/com/macro/mall/portal/service/impl/UmsMemberServiceImpl.java:121` - `RUNS/heldout/amr-fb/runs/mapreduce-fb/realvuln-mall-1/attempt-0/map-findings.json (f-0372)`; digest `heldout/digests/amr-fb/realvuln-mall-1.txt`

