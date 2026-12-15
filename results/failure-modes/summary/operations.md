# Operations

## Operational failures

| Measure | amr / mapreduce | amr-fb / mapreduce-fb | amr2 / mapreduce | amr2-fb / mapreduce-fb | development-repositories amr / mapreduce | development-repositories amr-fb / mapreduce-fb |
|---|---:|---:|---:|---:|---:|---:|
| Runs | 16 | 16 | 8 | 8 | 3 | 3 |
| Runs with status complete | 15 | 15 | 8 | 8 | 2 | 3 |
| Runs without a plan in the last attempt | 0 | 0 | 0 | 0 | 0 | 0 |
| Attempts | 27 | 19 | 16 | 8 | 5 | 3 |
| Attempts with status plan_failed | 3 | 0 | 2 | 0 | 0 | 0 |
| Attempts interrupted | 0 | 0 | 5 | 0 | 0 | 0 |
| Planner calls | 27 | 0 | 16 | 0 | 3 | 0 |
| Plans rejected by validation | 11 | 0 | 8 | 0 | 0 | 0 |
| First-pass shards | 4117 | 4117 | 816 | 816 | 124 | 124 |
| First-pass shards not complete or not accepted | 4 | 4 | 0 | 0 | 0 | 0 |
| First-pass shards that ended at the turn limit | 298 | 297 | 0 | 0 | 0 | 0 |
| Shards with unresolved signals | 3 | 4 | 0 | 0 | 0 | 0 |
| Unresolved signals | 13 | 40 | 0 | 0 | 0 | 0 |
| Findings rejected as invalid | 1 | 0 | 0 | 0 | 0 | 0 |
| FileRead calls with an error | 126 | 126 | 8 | 8 | 2 | 2 |
| Reduce groups that failed | 1 | 0 | 0 | 0 | 1 | 0 |
| Findings passed through without a Reduce decision | 3 | 0 | 0 | 0 | 1 | 0 |
| Requests of this stage | 73653 | 4099 | 2341 | 1096 | 1161 | 129 |
| Requests without usage data | 1136 | 189 | 25 | 14 | 20 | 1 |
| Runs with requests without usage data | 14 | 15 | 4 | 6 | 3 | 1 |
| Runs whose record says accounting lower_bound | 14 | 15 | 6 | 7 | 3 | 3 |
| Transient retries | 964 | 185 | 25 | 12 | 17 | 1 |
| Feedback rounds | - | 16 | - | 8 | - | 3 |
| Feedback plans accepted | - | 16 | - | 8 | - | 3 |
| Feedback planner attempts | - | 13 | - | 8 | - | 3 |
| Empty feedback plans | - | 0 | - | 0 | - | 0 |
| Investigations asked | - | 94 | - | 48 | - | 18 |
| Investigations skipped for budget | - | 1 | - | 0 | - | 13 |
| Investigations not accepted | - | 0 | - | 1 | - | 0 |
| Investigations that ended at the turn limit | - | 29 | - | 8 | - | 5 |
| Rounds that stopped at the spending cap (cap_hit) | - | 3 | - | 2 | - | 3 |
| Rounds that spent more than the cap (over_cap) | - | 3 | - | 2 | - | 2 |
| Records with within_cap false | - | 3 | - | 2 | - | 2 |

### Details

- amr / realvuln-broadleafcommerce-1: attempt-0 plan_rejected: could not parse worker output: planner did not return a JSON object
- amr / realvuln-dvna-1: attempt-0 plan_rejected: invalid input: unknown named AST node in rule-18
- amr / realvuln-dvna-1: attempt-0 plan_rejected: could not parse worker output: unknown field `purpose_note`, expected one of `id`, `purpose`, `languages`, `path_prefix`, `matcher`
- amr / realvuln-dvna-1: attempt-0 attempt_failed: could not parse worker output: unknown field `purpose_note`, expected one of `id`, `purpose`, `languages`, `path_prefix`, `matcher`
- amr / realvuln-jeecgboot-1: run status incomplete, failure outcome None.
- amr / realvuln-jeecgboot-1: attempt-0 plan_rejected: could not parse worker output: unknown field `type`, expected one of `id`, `purpose`, `languages`, `path_prefix`, `matcher`
- amr / realvuln-jeecgboot-1: shard-0374 incomplete/invalid_location: 
- amr / realvuln-jeecgboot-1: shard-0687 incomplete/unresolved_candidates: 
- amr / realvuln-jeecgboot-1: shard-1074 incomplete/provider_error: worker error: invalid response: request retry policy exhausted: network: 400 Bad Request: {"error":{"message":"input (1061154 tokens) + max_output_tokens (65536
- amr / realvuln-jeecgboot-1: shard-1090 incomplete/unresolved_candidates: 
- amr / realvuln-jeecgboot-1: reduce-0177 incomplete/invalid_output
- amr / realvuln-lamp-cloud-1: attempt-0 plan_rejected: invalid input: invalid path prefix for rule-11
- amr / realvuln-lamp-cloud-1: attempt-0 plan_rejected: invalid input: selector rule-3: invalid input: invalid selector regex: regex parse error:
    \\.(last|apply|inSql|having)\\s*\\(|[Ss]qlSegment|SqlInjectionUtils|orderByAsc|orderByDesc
               
- amr / realvuln-lamp-cloud-1: attempt-0 attempt_failed: invalid input: selector rule-3: invalid input: invalid selector regex: regex parse error:
    \\.(last|apply|inSql|having)\\s*\\(|[Ss]qlSegment|SqlInjectionUtils|orderByAsc|orderByDesc
               
- amr / realvuln-ofbiz-framework-1: attempt-0 plan_rejected: invalid input: invalid path prefix for rule-4
- amr / realvuln-vulnerable-node-1: attempt-0 plan_rejected: invalid input: unknown named AST node in rule-4
- amr / realvuln-vulnerable-node-1: attempt-0 plan_rejected: invalid input: unknown named AST node in rule-4
- amr / realvuln-vulnerable-node-1: attempt-0 attempt_failed: invalid input: unknown named AST node in rule-4
- amr / vc-claude-code-seeded-v2-marketplace-commerce-fastapi-1: attempt-0 plan_rejected: could not parse worker output: planner did not return a JSON object
- amr / vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-1: attempt-0 plan_rejected: invalid input: unsupported AST language in rule-27
- amr-fb / realvuln-dvna-1: refine-0005 skipped for budget.
- amr-fb / realvuln-dvna-1: feedback spending 0.0098 USD against a cap of 0.0086 USD (113.9% of the cap); over_cap=True, within_cap=False, increment 39.13% of the first pass.
- amr-fb / realvuln-jeecgboot-1: run status incomplete, failure outcome None.
- amr-fb / realvuln-jeecgboot-1: shard-0374 incomplete/failed (first pass: invalid_location): invalid input: first-pass shard did not complete; a refinement does not run it again
- amr-fb / realvuln-jeecgboot-1: shard-0687 incomplete/failed (first pass: unresolved_candidates): invalid input: first-pass shard did not complete; a refinement does not run it again
- amr-fb / realvuln-jeecgboot-1: shard-1074 incomplete/failed (first pass: provider_error): invalid input: first-pass shard did not complete; a refinement does not run it again
- amr-fb / realvuln-jeecgboot-1: shard-1090 incomplete/failed (first pass: unresolved_candidates): invalid input: first-pass shard did not complete; a refinement does not run it again
- amr-fb / realvuln-pygoat-1: feedback spending 0.0318 USD against a cap of 0.0234 USD (136.0% of the cap); over_cap=True, within_cap=False, increment 48.26% of the first pass.
- amr-fb / realvuln-vulnerable-node-1: feedback spending 0.0300 USD against a cap of 0.0217 USD (138.4% of the cap); over_cap=True, within_cap=False, increment 36.58% of the first pass.
- amr2 / realvuln-dvna-1: attempt-0 plan_rejected: invalid input: unknown named AST node in rule-15
- amr2 / realvuln-dvna-1: attempt-0 plan_rejected: could not parse worker output: planner did not return a JSON object
- amr2 / realvuln-dvna-1: attempt-0 attempt_failed: could not parse worker output: planner did not return a JSON object
- amr2 / realvuln-dvna-1: attempt-1 plan_rejected: invalid input: selector rule-7: invalid input: invalid selector regex: regex parse error:
    <%-(?!=)|<% *include\(|include\(
       ^^^
error: look-around, including look-ahead and look-behind, is n
- amr2 / realvuln-dvna-1: attempt-1 plan_rejected: invalid input: invalid path prefix for rule-15
- amr2 / realvuln-dvna-1: attempt-1 attempt_failed: invalid input: invalid path prefix for rule-15
- amr2 / realvuln-pygoat-1: attempt-0 plan_rejected: invalid input: unknown named AST node in rule-ast-python-imports
- amr2 / realvuln-webgoat-1: attempt-0 plan_rejected: invalid input: unsupported AST language in rule-26
- amr2 / vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue-1: attempt-0 plan_rejected: could not parse worker output: planner did not return a JSON object
- amr2 / vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue-1: attempt-0 plan_rejected: could not parse worker output: planner did not return a JSON object
- amr2-fb / realvuln-pygoat-1: feedback spending 0.0322 USD against a cap of 0.0211 USD (152.9% of the cap); over_cap=True, within_cap=False, increment 53.36% of the first pass.
- amr2-fb / realvuln-vulnerable-node-1: feedback spending 0.0218 USD against a cap of 0.0193 USD (112.5% of the cap); over_cap=True, within_cap=False, increment 31.59% of the first pass.
- amr2-fb / realvuln-webgoat-1: refine-0001 settled/invalid_output
- development-repositories amr / realvuln-djangoat-1: run status incomplete, failure outcome None.
- development-repositories amr / realvuln-djangoat-1: reduce-0001 incomplete/provider_error
- development-repositories amr-fb / realvuln-djangoat-1: refine-0000 skipped for budget.
- development-repositories amr-fb / realvuln-djangoat-1: refine-0001 skipped for budget.
- development-repositories amr-fb / realvuln-djangoat-1: refine-0002 skipped for budget.
- development-repositories amr-fb / realvuln-djangoat-1: refine-0003 skipped for budget.
- development-repositories amr-fb / realvuln-djangoat-1: refine-0004 skipped for budget.
- development-repositories amr-fb / realvuln-djangoat-1: refine-0005 skipped for budget.
- development-repositories amr-fb / realvuln-djangoat-1: feedback spending 0.0384 USD against a cap of 0.0341 USD (112.8% of the cap); over_cap=True, within_cap=False, increment 22.6% of the first pass.
- development-repositories amr-fb / realvuln-dvws-node-1: refine-0005 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: refine-0000 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: refine-0001 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: refine-0002 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: refine-0003 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: refine-0004 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: refine-0005 skipped for budget.
- development-repositories amr-fb / vc-claude-code-seeded-v2-support-desk-fastapi-1: feedback spending 0.0206 USD against a cap of 0.0203 USD (101.7% of the cap); over_cap=True, within_cap=False, increment 20.33% of the first pass.

## Operational facts in the saved development records

| Run | Status | Failure outcome | Attempts |
|---|---|---|---:|
| fineract-1 | incomplete | None | 3 |
| fineract-2 | incomplete | None | 3 |
| fineract-3 | plan_failed | turn_limit | 3 |
| realvuln-juice-shop-3 | plan_failed | turn_limit | 3 |
| realvuln-openmrs-core-1 | incomplete | None | 3 |
| realvuln-openmrs-core-2 | incomplete | None | 3 |
| realvuln-openmrs-core-3 | incomplete | None | 3 |
| realvuln-shopizer-1 | incomplete | None | 3 |
| realvuln-shopizer-3 | incomplete | None | 3 |
| vc-codex-high-seeded-v3-hr-payroll-remix-1 | incomplete | None | 3 |

Runs by status: complete 14, incomplete 8, plan_failed 2.
