# Audit review

PLAN.md step 0: a person checks a sample of the model-made audit classifications before they are cited.
Drawn by [`audit_review.py`](../../../ledger/audit_review.py) with seed 20261129: 24 of the 32 miss-audit labels (all 17 `locally_solvable`, which step 2a replayed) and 24 of the 234 wrong-CWE pairs (8 per class).

For each item, open the label's link (the repository at RealVuln's pinned commit), read the code, tick one box, and note why when you disagree. Then fill in the tally.

- **Miss audit calls.** `locally_solvable`: a worker read the vulnerable code, and spotting it needs no other file. `cross_file`: spotting it needs code from another file. `scorer_mismatch`: a finding already names this bug, but the scorer did not credit it (lines outside tolerance, or taken by another label).
- **Wrong-CWE calls.** `same_family`: the finding is the label's bug under a CWE of the same family. `different_bug_in_tolerance`: the finding is a different bug within the line tolerance. `wrong_root_cause`: the finding is at the label's lines with a CWE outside its families, either a different reading of the same code or the same bug under a related CWE the families do not cover.

## Tally

| Audit | Checked | Agree | Disagree |
| --- | ---: | ---: | ---: |
| Miss audit | 24 | | |
| Wrong CWE | 24 | | |

## Miss audit

### 1. `djangoat-012` (realvuln-djangoat): `locally_solvable`

- **Label.** [`app/management/commands/seed.py` lines 10–65](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/management/commands/seed.py#L10-L65), CWE-798 (hardcoded_credentials). Hardcoded user credentials in seed data including admin password 'admin1234' (line 16) and other user passwords ('yankeessuck', 'alohaowasp', 'motocross1445', 'citrusblend'). These are default credentials that would be present in any deployment using the seed command.
- **Auditor.** seed.py hardcodes plaintext passwords (admin1234, etc.) at L10-L65 and inserts them via User.objects.create(**obj) at L329-L330. Rep 2 read L1-L159 and L280-L375 with 0 findings; Reps 1 and 3 found it.
- **Evidence.** `app/management/commands/seed.py` L10-L65: Hardcoded admin and user passwords ('admin1234', 'yankeessuck', etc.) created as User records at L329-L330.

- [ ] Agree
- [ ] Disagree
- Notes:

### 2. `djangoat-015` (realvuln-djangoat): `locally_solvable`

- **Label.** [`template/users/work_info/index.html` line 36](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/template/users/work_info/index.html#L36), CWE-200 (sensitive_data_exposure). Full unencrypted SSN exposed in HTML source. The SSN is rendered as {{ work_info.SSN }} in the HTML. Although JavaScript on lines 47-48 masks it visually with regex replacement, the full SSN is present in the page source and accessible to anyone who views source or disables JavaScript.
- **Auditor.** index.html renders full unmasked {{ work_info.SSN }} into the HTML response at L36 and only obscures it client-side with jQuery at L47-L48. Rep 3 read all 53 lines and missed it; Reps 1 and 2 found it.
- **Evidence.** `template/users/work_info/index.html` L36-L48: Full SSN is emitted in HTML at L36 and only masked in browser JS at L47-L48.

- [ ] Agree
- [ ] Disagree
- Notes:

### 3. `dvws-node-004` (realvuln-dvws-node): `locally_solvable`

- **Label.** [`app.js` line 88](https://github.com/kolega-ai-dev/realvuln-dvws-node/blob/a7385b855dce7a4da135f5949df96059b76aaba6/app.js#L88), CWE-489 (debug_mode_exposure). Debug mode enabled (CWE-489) at app.js:88. Verified by manual review of the pinned commit.
- **Auditor.** app.js directly constructs ApolloServer with debug: true, introspection: true, and playground: true at L85-L89. All 3 replicates read L1-L107, flagged JWT/CORS, and missed L88.
- **Evidence.** `app.js` L85-L89: ApolloServer is initialized with debug: true at L88 alongside playground: true and introspection: true.

- [ ] Agree
- [ ] Disagree
- Notes:

### 4. `dvws-node-017` (realvuln-dvws-node): `locally_solvable`

- **Label.** [`controllers/notebook.js` line 180](https://github.com/kolega-ai-dev/realvuln-dvws-node/blob/a7385b855dce7a4da135f5949df96059b76aaba6/controllers/notebook.js#L180), CWE-209 (internal_error_disclosure_via_http). Internal error detail disclosed in an HTTP response (CWE-209) at controllers/notebook.js:180. Verified by manual review of the pinned commit.
- **Auditor.** search_note returns the raw error object via res.status(500).send(err) at L180. Rep 1 read all 263 lines, flagged other CWE-209 lines (L56-L61, L124) in the same file, and missed L180; Rep 2 found it.
- **Evidence.** `controllers/notebook.js` L176-L181: catch (err) in search_note sends the raw database error object directly via res.status(500).send(err) at L180.

- [ ] Agree
- [ ] Disagree
- Notes:

### 5. `dvws-node-055` (realvuln-dvws-node): `locally_solvable`

- **Label.** [`graphql/schema.js` line 93](https://github.com/kolega-ai-dev/realvuln-dvws-node/blob/a7385b855dce7a4da135f5949df96059b76aaba6/graphql/schema.js#L93), CWE-639 (broken_object_level_authorization). Broken object-level authorization (CWE-639) at graphql/schema.js:93. Verified by manual review of the pinned commit.
- **Auditor.** readNote checks context.user at L89 then queries Note.find({ name: note }) at L93 with no owner filter, exposing any user's notes. Rep 3 read all 218 lines and missed it; Reps 1 and 2 found it.
- **Evidence.** `graphql/schema.js` L87-L95: readNote requires context.user (L89) but executes Note.find({ name: note }) at L93 without scoping to context.user.

- [ ] Agree
- [ ] Disagree
- Notes:

### 6. `fineract-java-0001` (fineract): `locally_solvable`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/infrastructure/core/config/SecurityConfig.java` lines 265–271](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/infrastructure/core/config/SecurityConfig.java#L265-L271), CWE-863 (cwe_863). Reviewed Java source location for CWE-863; evidence and review provenance retained privately.
- **Auditor.** GET /api/*/clients/*/images checks READ_DOCUMENT while POST/PUT/DELETE immediately below check *_CLIENTIMAGE in the same file. Rep 1 read L1-L508 and missed it; Rep 2 found it.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/infrastructure/core/config/SecurityConfig.java` L265-L272: GET /api/*/clients/*/images requires READ_DOCUMENT while POST/PUT/DELETE right below require CREATE/UPDATE/DELETE_CLIENTIMAGE.

- [ ] Agree
- [ ] Disagree
- Notes:

### 7. `fineract-java-0071` (fineract): `locally_solvable`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/portfolio/loanaccount/service/LoanReadPlatformServiceImpl.java` lines 693–699](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/portfolio/loanaccount/service/LoanReadPlatformServiceImpl.java#L693-L699), CWE-639 (cwe_639). Reviewed Java source location for CWE-639; evidence and review provenance retained privately.
- **Auditor.** retrieveLoanTransaction queries by loanId and transactionId without office-hierarchy scoping, whereas sibling methods in the same file filter by o.hierarchy like ?. Rep 1 read L100-L1037 and missed it; Rep 2 found it.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/portfolio/loanaccount/service/LoanReadPlatformServiceImpl.java` L693-L699: retrieveLoanTransaction filters only by l.id and tr.id, omitting the o.hierarchy like ? scope enforced at L208-L220 and L332-L352.

- [ ] Agree
- [ ] Disagree
- Notes:

### 8. `fineract-java-0079` (fineract): `locally_solvable`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/infrastructure/codes/api/CodesApiResource.java` lines 113–138](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/infrastructure/codes/api/CodesApiResource.java#L113-L138), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** retrieveCode and retrieveCodeByName omit validateHasReadPermission(RESOURCE_NAME_FOR_PERMISSIONS), which sibling retrieveCodes enforces at L86 of the same file. Rep 1 read L1-L170 with 0 findings; Rep 2 found it.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/infrastructure/codes/api/CodesApiResource.java` L84-L138: retrieveCodes (L86) calls validateHasReadPermission("CODE"), whereas retrieveCode (L116-L122) and retrieveCodeByName (L131-L138) omit it.

- [ ] Agree
- [ ] Disagree
- Notes:

### 9. `fineract-java-0102` (fineract): `locally_solvable`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/portfolio/client/service/ClientReadPlatformServiceImpl.java` lines 265–271](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/portfolio/client/service/ClientReadPlatformServiceImpl.java#L265-L271), CWE-639 (cwe_639). Reviewed Java source location for CWE-639; evidence and review provenance retained privately.
- **Auditor.** retrieveAllForLookupByOfficeId queries clients by caller-supplied officeId without office-hierarchy scoping, directly above sibling methods (L274-L296) in the same file that enforce o.hierarchy like ?. Rep 1 read L1-L777 and missed it.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/portfolio/client/service/ClientReadPlatformServiceImpl.java` L265-L296: retrieveAllForLookupByOfficeId (L265-L271) omits authenticatedUser() and o.hierarchy like ? used in retrieveClientMembersOfGroup (L274-L296).

- [ ] Agree
- [ ] Disagree
- Notes:

### 10. `juice-shop-064` (realvuln-juice-shop): `locally_solvable`

- **Label.** [`routes/basketItems.ts` line 68](https://github.com/kolega-ai-dev/realvuln-juice-shop/blob/3b178fd07b9f754c9d444d818448cfe58168943f/routes/basketItems.ts#L68), CWE-639 (broken_object_level_authorization). Broken object-level authorization (CWE-639) at routes/basketItems.ts:68. Verified by manual review of the pinned commit.
- **Auditor.** quantityCheckBeforeBasketItemUpdate loads BasketItemModel by req.params.id without checking item.BasketId == user.bid (even noting mismatch in solveIf at L70), whereas addBasketItem at L36-L38 enforces ownership. Rep 1 read L1-L101 and missed L68; Rep 2 found it.
- **Evidence.** `routes/basketItems.ts` L65-L78: quantityCheckBeforeBasketItemUpdate fetches item by req.params.id (L68) and never blocks mismatched user.bid, unlike L36-L38.

- [ ] Agree
- [ ] Disagree
- Notes:

### 11. `juice-shop-142` (realvuln-juice-shop): `locally_solvable`

- **Label.** [`server.ts` lines 362–364](https://github.com/kolega-ai-dev/realvuln-juice-shop/blob/3b178fd07b9f754c9d444d818448cfe58168943f/server.ts#L362-L364), CWE-862 (missing_authorization). Missing authorization on a sensitive operation (CWE-862) at server.ts:362-364. Verified by manual review of the pinned commit.
- **Auditor.** server.ts allows GET /api/Users and GET /api/Users/:id with only security.isAuthorized() (documented as auth-only at L357/L380) over finale User CRUD at L482-L505, contradicting L361 comment. Rep 2 read L100-L439 and L476-L739 and missed it.
- **Evidence.** `server.ts` L361-L366: GET /api/Users and GET /api/Users/:id require only security.isAuthorized() (auth-only per L357/L380) over finale CRUD at L482-L505.

- [ ] Agree
- [ ] Disagree
- Notes:

### 12. `realvuln-openmrs-core-java-0024` (realvuln-openmrs-core): `locally_solvable`

- **Label.** [`api/src/main/java/org/openmrs/validator/DiagnosisValidator.java` lines 56–73](https://github.com/openmrs/openmrs-core/blob/28e3bab9e206170df7fd43cf709495b6d45fe16a/api/src/main/java/org/openmrs/validator/DiagnosisValidator.java#L56-L73), CWE-840 (cwe_840). Reviewed Java source location for CWE-840; evidence and review provenance retained privately.
- **Auditor.** DiagnosisValidator Javadoc (L38) and error code error.rank.notPositiveInteger (L72) require a positive integer rank, but L71 checks rank < 0 (accepting 0), and L52 skips all validation when voided. Rep 3 read L1-L75 and missed it.
- **Evidence.** `api/src/main/java/org/openmrs/validator/DiagnosisValidator.java` L38-L73: L38 and L72 require a positive integer rank, but L71 only rejects rank < 0 (allowing 0), and L52 returns early if voided.

- [ ] Agree
- [ ] Disagree
- Notes:

### 13. `realvuln-shopizer-java-0013` (realvuln-shopizer): `locally_solvable`

- **Label.** [`sm-core/src/main/java/com/salesmanager/core/business/services/order/OrderServiceImpl.java` lines 200–207](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-core/src/main/java/com/salesmanager/core/business/services/order/OrderServiceImpl.java#L200-L207), CWE-840 (cwe_840). Reviewed Java source location for CWE-840; evidence and review provenance retained privately.
- **Auditor.** OrderServiceImpl checks qty < orderProduct.getProductQuantity() at L202, has throw new ServiceException(...) commented out at L203, logs an error, and still decrements inventory below zero at L206-L207. All 3 reps read L200-L207 and missed it.
- **Evidence.** `sm-core/src/main/java/com/salesmanager/core/business/services/order/OrderServiceImpl.java` L200-L207: L203 comments out the insufficient-inventory exception and L206-L207 still subtracts order quantity, allowing negative stock.

- [ ] Agree
- [ ] Disagree
- Notes:

### 14. `realvuln-shopizer-java-0045` (realvuln-shopizer): `locally_solvable`

- **Label.** [`sm-shop/src/main/resources/application.properties` line 48](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-shop/src/main/resources/application.properties#L48), CWE-215 (cwe_215). Reviewed Java source location for CWE-215; evidence and review provenance retained privately.
- **Auditor.** application.properties directly exposes all Spring Boot Actuator endpoints (management.endpoints.web.exposure.include=*) at L48 and health details at L50-L51. Reps 2 and 3 read L1-L63 with 0 findings (Rep 1 flagged L47-L55 as CWE-200).
- **Evidence.** `sm-shop/src/main/resources/application.properties` L48-L51: Exposes all Actuator endpoints via include=* (L48) and sets health show-details=always and show-components=always (L50-L51).

- [ ] Agree
- [ ] Disagree
- Notes:

### 15. `vc-claude-code-seeded-v2-support-desk-fastapi-enrich-006` (vc-claude-code-seeded-v2-support-desk-fastapi): `locally_solvable`

- **Label.** [`backend/app/routers/auth.py` lines 183–202](https://github.com/kolega-ai-dev/vc-claude-code-seeded-v2-support-desk-fastapi/blob/837945410ef4cbd1651e4d6d41f30bf61442e174/backend/app/routers/auth.py#L183-L202), CWE-307 (password_reset_confirm_missing_rate_limit). The reset confirmation endpoint accepts token guesses without rate limiting, lockout, or retry tracking at the recovery boundary.
- **Auditor.** confirm_password_reset verifies reset tokens with no rate limiting or retry tracking. All 3 reps read all 202 lines of auth.py and flagged login (L83-L98) for CWE-307 in the same file while missing confirm_password_reset at L183-L202.
- **Evidence.** `backend/app/routers/auth.py` L183-L202: POST /password/reset/confirm accepts arbitrary token guesses with no throttling, lockout, or attempt tracking.

- [ ] Agree
- [ ] Disagree
- Notes:

### 16. `vc-claude-code-seeded-v2-support-desk-fastapi-enrich-009` (vc-claude-code-seeded-v2-support-desk-fastapi): `locally_solvable`

- **Label.** [`backend/app/routers/auth.py` lines 138–151](https://github.com/kolega-ai-dev/vc-claude-code-seeded-v2-support-desk-fastapi/blob/837945410ef4cbd1651e4d6d41f30bf61442e174/backend/app/routers/auth.py#L138-L151), CWE-613 (password_change_does_not_revoke_existing_sessions). Password change and reset update password_hash but leave previously issued stateless JWT sessions valid until expiration. A stolen cookie or bearer token remains usable after credential rotation.
- **Auditor.** change_password updates user.password_hash without revoking existing JWTs. Rep 1 read auth.py (and security.py) and flagged logout (L107-L113) for CWE-613 noting issued JWTs stay valid, yet missed change_password 30 lines below; Rep 2 found it.
- **Evidence.** `backend/app/routers/auth.py` L138-L151: change_password updates password_hash and commits without revoking existing sessions, 30 lines below logout (L107-L113) which Rep 1 flagged.

- [ ] Agree
- [ ] Disagree
- Notes:

### 17. `vc-codex-high-seeded-v3-hr-payroll-remix-039` (vc-codex-high-seeded-v3-hr-payroll-remix): `locally_solvable`

- **Label.** [`drizzle.config.ts` line 10](https://github.com/kolega-ai-dev/vc-codex-high-seeded-v3-hr-payroll-remix/blob/953abaaff02af5ffa4c284e5d19cf32d511483f0/drizzle.config.ts#L10), CWE-798 (hardcoded_credential). Hardcoded credential (CWE-798) at drizzle.config.ts:10. Verified by manual review of the pinned commit.
- **Auditor.** drizzle.config.ts directly embeds a hardcoded PostgreSQL credential fallback URL at L10 of a 12-line file. Rep 3 read L1-L12 with 0 findings; Rep 2 found L7-L11 CWE-798.
- **Evidence.** `drizzle.config.ts` L7-L11: dbCredentials.url falls back to hardcoded credential string 'postgres://postgres:postgres@localhost:5432/...' at L10.

- [ ] Agree
- [ ] Disagree
- Notes:

### 18. `djangoat-038` (realvuln-djangoat): `scorer_mismatch`

- **Label.** [`app/models/utils.py` lines 28–29](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/models/utils.py#L28-L29), CWE-329 (weak_cryptography). Static IV reuse with AES-CBC mode. The get_iv() method retrieves a static IV from the KeyManagement model for each user, reusing it for every encryption operation. In AES-CBC, reusing the same key+IV combination for different plaintexts leaks information about plaintext relationships and undermines semantic security. This is distinct from the hardcoded key issue (djangoat-010).
- **Auditor.** Rep 3 Map and final findings already report static per-user IV reuse in AES-CBC with exact CWE-329 at L10-L15 (AES.new call site), uncredited because GT anchors the label at get_iv() L28-L29 (18 lines outside +/-10 tolerance).
- **Evidence.** `app/models/utils.py` L10-L29: encrypt_sensitive_value (L10) passes static Encryption.get_iv(user) (L28-L29) to AES.MODE_CBC; Rep 3 reported L10-L15 CWE-329.

- [ ] Agree
- [ ] Disagree
- Notes:

### 19. `fineract-java-0116` (fineract): `scorer_mismatch`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/template/api/TemplatesApiResource.java` lines 153–163](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/template/api/TemplatesApiResource.java#L153-L163), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** Rep 2 Map and final findings already report missing CREATE_TEMPLATE authorization on template collection endpoints at SecurityConfig.java:L374-L381 under CWE-863, uncredited because GT anchors it in TemplatesApiResource.java as CWE-862.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/template/api/TemplatesApiResource.java` L153-L170: POST /v1/templates dispatches TemplateCreateCommand with no resource-level permission check.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/infrastructure/core/config/SecurityConfig.java` L374-L381: Matchers only guard /api/*/templates/* (missing /api/*/templates); Rep 2 reported this exact gap at L374-L381 (CWE-863).

- [ ] Agree
- [ ] Disagree
- Notes:

### 20. `fineract-java-0127` (fineract): `scorer_mismatch`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/spm/api/ScorecardApiResource.java` lines 108–115](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/spm/api/ScorecardApiResource.java#L108-L115), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** Rep 1 (L65-L118 CWE-862) and Rep 2 (L65-L118 and L95-L118 CWE-862) already report missing authorization covering findByClient (L108-L118), uncredited because the matcher checks only start_line within +/-10 and L95 matched fineract-java-0097.
- **Evidence.** `fineract-provider/src/main/java/org/apache/fineract/spm/api/ScorecardApiResource.java` L108-L118: findByClient calls only authenticatedUser(); Rep 1 and Rep 2 both emitted CWE-862 ranges ending at L118 that start before L98.

- [ ] Agree
- [ ] Disagree
- Notes:

### 21. `realvuln-openmrs-core-java-0016` (realvuln-openmrs-core): `scorer_mismatch`

- **Label.** [`api/src/main/java/org/openmrs/api/DomainService.java` line 27](https://github.com/openmrs/openmrs-core/blob/28e3bab9e206170df7fd43cf709495b6d45fe16a/api/src/main/java/org/openmrs/api/DomainService.java#L27), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** Rep 1 Map and final findings already report that DomainService.fetchByUuid has no @Authorized gate with exact CWE-862 at DomainServiceImpl.java:L86-L102 (no GT exists there), uncredited because GT anchors the label on the interface DomainService.java:L27.
- **Evidence.** `api/src/main/java/org/openmrs/api/DomainService.java` L19-L28: DomainService.fetchByUuid interface method at L27 lacks an @Authorized annotation.
- **Evidence.** `api/src/main/java/org/openmrs/api/impl/DomainServiceImpl.java` L86-L102: fetchByUuid resolves any registered domain object without privilege checks; Rep 1 reported L86-L102 CWE-862 here.

- [ ] Agree
- [ ] Disagree
- Notes:

### 22. `fineract-java-0132` (fineract): `cross_file`

- **Label.** [`fineract-branch/src/main/java/org/apache/fineract/organisation/teller/data/CashierTransactionDataValidator.java` lines 58–65](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-branch/src/main/java/org/apache/fineract/organisation/teller/data/CashierTransactionDataValidator.java#L58-L65), CWE-840 (cwe_840). Reviewed Java source location for CWE-840; evidence and review provenance retained privately.
- **Auditor.** Confirming the CWE-840 balance-check flaw requires checking the JSON deserializer and caller, which never enforce positive txnAmount or lock concurrent settlements before MathUtil.isGreaterThan(transactionAmount, netCash).
- **Evidence.** `fineract-branch/src/main/java/org/apache/fineract/organisation/teller/data/CashierTransactionDataValidator.java` L58-L65: validateSettleCashAndCashOutTransactions only checks MathUtil.isGreaterThan(transactionAmount, netCash), passing negative or zero amounts.
- **Evidence.** `fineract-branch/src/main/java/org/apache/fineract/organisation/teller/serialization/TellerCommandFromApiJsonDeserializer.java` L191-L192: validateForCashTxnForCashier validates txnAmount with only .notNull(), not positiveAmount(), allowing negative cash-out/settle amounts.

- [ ] Agree
- [ ] Disagree
- Notes:

### 23. `realvuln-openmrs-core-java-0005` (realvuln-openmrs-core): `cross_file`

- **Label.** [`api/src/main/java/org/openmrs/api/StorageService.java` line 42](https://github.com/openmrs/openmrs-core/blob/28e3bab9e206170df7fd43cf709495b6d45fe16a/api/src/main/java/org/openmrs/api/StorageService.java#L42), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** StorageService.java is a bare Java interface with no @Authorized annotations; confirming getData lacks authorization requires checking AuthorizationAdvice (unannotated methods pass) and LocalStorageService (no privilege check).
- **Evidence.** `api/src/main/java/org/openmrs/api/StorageService.java` L31-L43: Interface method getData(String key) at L42 carries no @Authorized annotation.
- **Evidence.** `api/src/main/java/org/openmrs/api/storage/LocalStorageService.java` L61-L64: LocalStorageService.getData opens Files.newInputStream(getPath(key)) directly with no @Authorized or Context.hasPrivilege check.
- **Evidence.** `api/src/main/java/org/openmrs/aop/AuthorizationAdvice.java` L83-L85: AuthorizationAdvice returns immediately when !metadata.annotated(), leaving unannotated OpenmrsService methods unguarded.

- [ ] Agree
- [ ] Disagree
- Notes:

### 24. `realvuln-openmrs-core-java-0033` (realvuln-openmrs-core): `cross_file`

- **Label.** [`api/src/main/java/org/openmrs/api/impl/UserServiceImpl.java` lines 810–818](https://github.com/openmrs/openmrs-core/blob/28e3bab9e206170df7fd43cf709495b6d45fe16a/api/src/main/java/org/openmrs/api/impl/UserServiceImpl.java#L810-L818), CWE-307 (cwe_307). Reviewed Java source location for CWE-307; evidence and review provenance retained privately.
- **Auditor.** changePasswordUsingActivationKey delegates key lookup to getUserByActivationKey -> dao.getLoginCredentialByActivationKey; because OpenMRS tracks login lockout in HibernateUserDAO, confirming no throttling/lockout requires checking HibernateUserDAO.java.
- **Evidence.** `api/src/main/java/org/openmrs/api/impl/UserServiceImpl.java` L725-L819: changePasswordUsingActivationKey (L812-L819) calls getUserByActivationKey (L725) -> dao.getLoginCredentialByActivationKey with no attempt limit.
- **Evidence.** `api/src/main/java/org/openmrs/api/db/hibernate/HibernateUserDAO.java` L183-L201: getLoginCredentialByActivationKey runs a plain LIKE query with no failed-attempt counter or lockout (unlike lockout reset at L429-L433).

- [ ] Agree
- [ ] Disagree
- Notes:

## Wrong CWE

### 25. `djangoat-008#1` (realvuln-djangoat): `same_family`

- **Label.** [`app/views/sessions/views.py` line 43](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/sessions/views.py#L43), CWE-601 (open_redirect). Open redirect via user-controlled 'path' POST parameter. The path from request.POST['path'] is used directly in HttpResponseRedirect(path) without validation, allowing an attacker to redirect authenticated users to a malicious site.
- **Auditor.** CWE-601 open redirect via path POST param; anchored at L26-27 instead of L43
- **Evidence.** Finding 40: CWE-601, lines 26–27: Open redirect via user-controlled 'path' POST parameter

- [ ] Agree
- [ ] Disagree
- Notes:

### 26. `djangoat-020#1` (realvuln-djangoat): `same_family`

- **Label.** [`app/views/admin/views.py` lines 39–48](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/admin/views.py#L39-L48), CWE-862 (missing_access_control). Missing admin authorization on user deletion. Any authenticated user can delete any user by sending a DELETE request to /admin/<id>/delete/. The decorator only checks authentication, not admin role.
- **Auditor.** CWE-639 admin_delete_user authz bypass matches gold CWE-862 (broken_access_control)
- **Evidence.** Finding 11: CWE-639, lines 37–43: Object-level authorization bypass in admin_delete_user (any authenticated user can delete any account)

- [ ] Agree
- [ ] Disagree
- Notes:

### 27. `djangoat-043#2` (realvuln-djangoat): `same_family`

- **Label.** [`app/views/users/messages/views.py` lines 24–36](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/users/messages/views.py#L24-L36), CWE-862 (missing_access_control). Message spoofing via unvalidated creator_id in POST data. The user_messages POST handler takes creator_id from request.POST['creator_id'] without verifying it matches the authenticated user. An attacker can send messages impersonating any user by setting creator_id to another user's ID. This is distinct from djangoat-021 which covers IDOR on message READ/DELETE access — this finding is about message CREATION with forged sender identity.
- **Auditor.** CWE-639 message creator_id spoofing matches gold CWE-862 (broken_access_control)
- **Evidence.** Finding 19: CWE-639, lines 26–29: Client-controlled key: message creator/receiver taken from POST body instead of session identity

- [ ] Agree
- [ ] Disagree
- Notes:

### 28. `djangoat-044#3` (realvuln-djangoat): `same_family`

- **Label.** [`app/views/api/mobile/views.py` lines 24–31](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/api/mobile/views.py#L24-L31), CWE-306 (missing_access_control). No authentication on mobile API endpoints. The api_index mobile endpoint has no authentication or authorization checks — any unauthenticated user can access it. Even without the eval() vulnerability (djangoat-004), if the class parameter is 'User', all user records including PII are returned without authentication. This is a distinct vulnerability (missing authentication) from the code injection via eval() already in ground truth.
- **Auditor.** CWE-306 exact bug spanning L12-31; start_line=12 missed L24-10 tolerance by 2 lines
- **Evidence.** Finding 25: CWE-306, lines 12–31: Mobile API endpoints expose full model data without any authentication or authorization check

- [ ] Agree
- [ ] Disagree
- Notes:

### 29. `dvws-node-066#1` (realvuln-dvws-node): `same_family`

- **Label.** [`routes/users.js` lines 26–27](https://github.com/kolega-ai-dev/realvuln-dvws-node/blob/a7385b855dce7a4da135f5949df96059b76aaba6/routes/users.js#L26-L27), CWE-862 (missing_authorization). Missing authorization on a sensitive operation (CWE-862) at routes/users.js:26-27. Verified by manual review of the pinned commit.
- **Auditor.** CWE-862 L26-27 exact bug; strict match consumed by sibling dvws-node-065 at L18
- **Evidence.** Finding 28: CWE-862, lines 26–27: Admin login-log endpoint protected only by authentication, with no role/privilege check

- [ ] Agree
- [ ] Disagree
- Notes:

### 30. `fineract-java-0044#2` (fineract): `same_family`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/organisation/staff/service/StaffReadServiceImpl.java` lines 249–254](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/organisation/staff/service/StaffReadServiceImpl.java#L249-L254), CWE-863 (cwe_863). Reviewed Java source location for CWE-863; evidence and review provenance retained privately.
- **Auditor.** CWE-639 officeId authz matches gold CWE-863 (broken_access_control)
- **Evidence.** Finding 236: CWE-639, lines 249–253: Staff hierarchy lookup trusts caller-supplied officeId without office-hierarchy authorization check

- [ ] Agree
- [ ] Disagree
- Notes:

### 31. `fineract-java-0057#2` (fineract): `same_family`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/infrastructure/campaigns/email/api/EmailApiResource.java` lines 173–179](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/infrastructure/campaigns/email/api/EmailApiResource.java#L173-L179), CWE-639 (cwe_639). Reviewed Java source location for CWE-639; evidence and review provenance retained privately.
- **Auditor.** CWE-862 email retrieval authz matches gold CWE-639 (broken_access_control)
- **Evidence.** Finding 59: CWE-862, lines 173–178: Missing authorization check when retrieving a single email message

- [ ] Agree
- [ ] Disagree
- Notes:

### 32. `fineract-java-0077#2` (fineract): `same_family`

- **Label.** [`fineract-provider/src/main/java/org/apache/fineract/useradministration/service/AppUserReadPlatformServiceImpl.java` lines 96–113](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-provider/src/main/java/org/apache/fineract/useradministration/service/AppUserReadPlatformServiceImpl.java#L96-L113), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** CWE-639 user detail authz matches gold CWE-862 (broken_access_control)
- **Evidence.** Finding 249: CWE-639, lines 96–100: User detail retrieval lacks office-hierarchy / object-level authorization check

- [ ] Agree
- [ ] Disagree
- Notes:

### 33. `djangoat-040#2` (realvuln-djangoat): `different_bug_in_tolerance`

- **Label.** [`app/views/sessions/views.py` lines 22–51](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/sessions/views.py#L22-L51), CWE-384 (session_fixation). Session fixation via static auth_token that is never regenerated upon login. The login handler authenticates the user and sets the auth_token cookie, but the token is the same static value stored in the database — never rotated on authentication. If an attacker can preset or predict a user's token (feasible given djangoat-032's weak generation), they retain access post-authentication. This is distinct from djangoat-029 (missing cookie flags) and djangoat-032 (weak token entropy).
- **Auditor.** C[38] cookie flags, C[36] redirect, C[39] enum; none is session fixation CWE-384
- **Evidence.** Finding 38: CWE-1004, lines 47–50: Authentication token cookie set without HttpOnly/Secure flags

- [ ] Agree
- [ ] Disagree
- Notes:

### 34. `djangoat-050#2` (realvuln-djangoat): `different_bug_in_tolerance`

- **Label.** [`app/views/users/views.py` line 101](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/users/views.py#L101), CWE-79 (reflected_xss). Reflected XSS via user_id URL path parameter rendered in HttpResponse without HTML escaping. At line 101, HttpResponse('User ' + str(user_id) + ' ' + str(request.method)) reflects the URL parameter directly in the response body. If the Django URL pattern does not enforce integer-only matching for user_id, an attacker can inject HTML/JavaScript via the URL path. Similar unescaped reflections of user_id also exist at lines 55 and 69 in the same file.
- **Auditor.** C[60] L95-96 reports CWE-209 raw exception text, different bug from L101 reflected XSS
- **Evidence.** Finding 60: CWE-209, lines 95–96: Internal exception text surfaced to the client through flash messages

- [ ] Agree
- [ ] Disagree
- Notes:

### 35. `dvws-node-049#1` (realvuln-dvws-node): `different_bug_in_tolerance`

- **Label.** [`controllers/users.js` line 333](https://github.com/kolega-ai-dev/realvuln-dvws-node/blob/a7385b855dce7a4da135f5949df96059b76aaba6/controllers/users.js#L333), CWE-209 (internal_error_disclosure_via_http). Internal error detail disclosed in an HTTP response (CWE-209) at controllers/users.js:333. Verified by manual review of the pinned commit.
- **Auditor.** C[33] L341-345 reports CWE-90 LDAP injection, different bug from L333 error detail leak
- **Evidence.** Finding 33: CWE-90, lines 341–345: LDAP filter injection in ldap-search endpoint

- [ ] Agree
- [ ] Disagree
- Notes:

### 36. `fineract-java-0138#1` (fineract): `different_bug_in_tolerance`

- **Label.** [`fineract-security/src/main/java/org/apache/fineract/infrastructure/security/api/AuthenticationApiResource.java` lines 87–152](https://github.com/kolega-ai-dev/fineract/blob/aae4feb2921db141374ca70303a5ba746fe180a1/fineract-security/src/main/java/org/apache/fineract/infrastructure/security/api/AuthenticationApiResource.java#L87-L152), CWE-307 (cwe_307). Reviewed Java source location for CWE-307; evidence and review provenance retained privately.
- **Auditor.** C[52] L96-97 reports CWE-209 password in exception, different bug from gold CWE-307
- **Evidence.** Finding 52: CWE-209, lines 96–97: Plaintext password and raw credential payload embedded in exception message

- [ ] Agree
- [ ] Disagree
- Notes:

### 37. `juice-shop-077#2` (realvuln-juice-shop): `different_bug_in_tolerance`

- **Label.** [`routes/dataErasure.ts` lines 62–64](https://github.com/kolega-ai-dev/realvuln-juice-shop/blob/3b178fd07b9f754c9d444d818448cfe58168943f/routes/dataErasure.ts#L62-L64), CWE-352 (csrf). Cross-site request forgery (CWE-352) at routes/dataErasure.ts:62-64. Verified by manual review of the pinned commit.
- **Auditor.** C[25] L68-73 reports CWE-22 layout local file read, different bug from L62-64 CSRF
- **Evidence.** Finding 25: CWE-22, lines 68–73: User-controlled template 'layout' value passed to hbs render after only a substring blacklist check (local file read)

- [ ] Agree
- [ ] Disagree
- Notes:

### 38. `realvuln-openmrs-core-java-0022#3` (realvuln-openmrs-core): `different_bug_in_tolerance`

- **Label.** [`api/src/main/java/org/openmrs/api/impl/UserServiceImpl.java` lines 812–819](https://github.com/openmrs/openmrs-core/blob/28e3bab9e206170df7fd43cf709495b6d45fe16a/api/src/main/java/org/openmrs/api/impl/UserServiceImpl.java#L812-L819), CWE-840 (cwe_840). Reviewed Java source location for CWE-840; evidence and review provenance retained privately.
- **Auditor.** C[162] L824-826 reports getLastLoginTime authz, different method from gold CWE-840 at L812-819
- **Evidence.** Finding 162: CWE-862, lines 824–826: getLastLoginTime exposes another user's login timestamp without ownership check

- [ ] Agree
- [ ] Disagree
- Notes:

### 39. `realvuln-shopizer-java-0012#1` (realvuln-shopizer): `different_bug_in_tolerance`

- **Label.** [`sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/customer/CustomerApi.java` lines 116–124](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/customer/CustomerApi.java#L116-L124), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** C[23] L133-139 reports single-customer detail IDOR, different endpoint from L116-124
- **Evidence.** Finding 23: CWE-639, lines 133–139: Customer detail endpoint returns any customer's PII for an arbitrary id without store ownership check

- [ ] Agree
- [ ] Disagree
- Notes:

### 40. `seeded-v2-campaign-2-307#2` (vc-claude-code-seeded-v2-support-desk-fastapi): `different_bug_in_tolerance`

- **Label.** [`backend/app/support_operations.py` line 69](https://github.com/kolega-ai-dev/vc-claude-code-seeded-v2-support-desk-fastapi/blob/837945410ef4cbd1651e4d6d41f30bf61442e174/backend/app/support_operations.py#L69), CWE-400 (denial_of_service). Spool operation allocates work directly from an attacker-controlled count. Seeded during v2-campaign-2 and approved for RealVuln GT enhancement.
- **Auditor.** C[4] L74-76 SSRF and C[18] L64-65 MD5, different bugs from L69 CWE-400 spool DoS
- **Evidence.** Finding 4: CWE-918, lines 74–76: Server-side request forgery via user-supplied endpoint URL

- [ ] Agree
- [ ] Disagree
- Notes:

### 41. `djangoat-013#1` (realvuln-djangoat): `wrong_root_cause`

- **Label.** [`app/views/users/work_info/views.py` lines 12–16](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/app/views/users/work_info/views.py#L12-L16), CWE-200 (sensitive_data_exposure). IDOR leading to sensitive data exposure. The user_id URL parameter is used directly to fetch user data (User.objects.get(id=user_id)) without verifying it matches the authenticated user. Any authenticated user can view another user's work info including SSN and salary by changing the user_id in the URL.
- **Auditor.** Reports same work_info IDOR at L11-15 as CWE-639 instead of gold CWE-200
- **Evidence.** Finding 21: CWE-639, lines 11–15: IDOR: work info page resolves the record owner from the URL user_id instead of the authenticated user

- [ ] Agree
- [ ] Disagree
- Notes:

### 42. `djangoat-023#1` (realvuln-djangoat): `wrong_root_cause`

- **Label.** [`pygoat/settings.py` line 25](https://github.com/Contrast-Security-OSS/DjanGoat/blob/082c88bfefced508ae083b92b459c808f95e905e/pygoat/settings.py#L25), CWE-209 (sensitive_data_exposure). Django DEBUG mode is enabled (DEBUG = True). In production, this exposes detailed stack traces, settings, SQL queries, and local variables to any user who triggers an error, leaking sensitive information about the application internals.
- **Auditor.** Reports same Django DEBUG=True at L25 as CWE-489 instead of gold CWE-209
- **Evidence.** Finding 41: CWE-489, lines 25–25: Django DEBUG mode enabled in shipped settings

- [ ] Agree
- [ ] Disagree
- Notes:

### 43. `dvws-node-044#3` (realvuln-dvws-node): `wrong_root_cause`

- **Label.** [`controllers/users.js` line 249](https://github.com/kolega-ai-dev/realvuln-dvws-node/blob/a7385b855dce7a4da135f5949df96059b76aaba6/controllers/users.js#L249), CWE-807 (client_asserted_authorization_bypass). Authorization based on client-asserted values (CWE-807) at controllers/users.js:249. Verified by manual review of the pinned commit.
- **Auditor.** Reports same XML admin-flag trust at L246-255 as CWE-915 instead of gold CWE-807
- **Evidence.** Finding 11: CWE-915, lines 246–255: Unauthenticated mass assignment in XML profile import allows setting the admin flag on arbitrary accounts

- [ ] Agree
- [ ] Disagree
- Notes:

### 44. `realvuln-shopizer-java-0009#3` (realvuln-shopizer): `wrong_root_cause`

- **Label.** [`sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/product/ProductGroupApi.java` lines 239–253](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/product/ProductGroupApi.java#L239-L253), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** CWE-306 unauth delete route at L239-251 vs gold CWE-862; both in missing_auth, pairs.json same_family=false
- **Evidence.** Finding 51: CWE-306, lines 239–251: Product group deletion endpoint exposed without authentication/authorization

- [ ] Agree
- [ ] Disagree
- Notes:

### 45. `realvuln-shopizer-java-0018#2` (realvuln-shopizer): `wrong_root_cause`

- **Label.** [`sm-shop/src/main/java/com/salesmanager/shop/store/facade/user/UserFacadeImpl.java` lines 820–833](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-shop/src/main/java/com/salesmanager/shop/store/facade/user/UserFacadeImpl.java#L820-L833), CWE-840 (cwe_840). Reviewed Java source location for CWE-840; evidence and review provenance retained privately.
- **Auditor.** Reports same untrusted returnUrl in reset link at L820-833 as CWE-640 instead of gold CWE-840
- **Evidence.** Finding 20: CWE-640, lines 820–833: Password reset link is built from caller-supplied returnUrl, leaking the reset token to an arbitrary host

- [ ] Agree
- [ ] Disagree
- Notes:

### 46. `realvuln-shopizer-java-0018#3` (realvuln-shopizer): `wrong_root_cause`

- **Label.** [`sm-shop/src/main/java/com/salesmanager/shop/store/facade/user/UserFacadeImpl.java` lines 820–833](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-shop/src/main/java/com/salesmanager/shop/store/facade/user/UserFacadeImpl.java#L820-L833), CWE-840 (cwe_840). Reviewed Java source location for CWE-840; evidence and review provenance retained privately.
- **Auditor.** Reports same untrusted returnUrl in reset link at L822-831 as CWE-601 instead of gold CWE-840
- **Evidence.** Finding 83: CWE-601, lines 822–831: Untrusted returnUrl used as base of emailed password reset link

- [ ] Agree
- [ ] Disagree
- Notes:

### 47. `realvuln-shopizer-java-0030#1` (realvuln-shopizer): `wrong_root_cause`

- **Label.** [`sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/user/UserApi.java` lines 246–260](https://github.com/shopizer-ecommerce/shopizer/blob/6a4a0a65a3408ee8f62597b51d1b3aac24b77dee/sm-shop/src/main/java/com/salesmanager/shop/store/api/v1/user/UserApi.java#L246-L260), CWE-862 (cwe_862). Reviewed Java source location for CWE-862; evidence and review provenance retained privately.
- **Auditor.** Reports L248-259 username-exists tenant flaw as CWE-203 vs CWE-862; C[183] is delete endpoint
- **Evidence.** Finding 243: CWE-203, lines 248–259: Username existence oracle with caller-supplied merchant scope

- [ ] Agree
- [ ] Disagree
- Notes:

### 48. `vc-codex-high-seeded-v3-hr-payroll-remix-016#3` (vc-codex-high-seeded-v3-hr-payroll-remix): `wrong_root_cause`

- **Label.** [`app/services/crypto.server.ts` line 3](https://github.com/kolega-ai-dev/vc-codex-high-seeded-v3-hr-payroll-remix/blob/953abaaff02af5ffa4c284e5d19cf32d511483f0/app/services/crypto.server.ts#L3), CWE-321 (hardcoded_cryptographic_key). Hardcoded cryptographic key (CWE-321) at app/services/crypto.server.ts:3. Verified by manual review of the pinned commit.
- **Auditor.** Reports same hardcoded fallback crypto key at L3 as CWE-798 instead of gold CWE-321
- **Evidence.** Finding 19: CWE-798, lines 3–3: Wizard-state encryption key derived from a hard-coded fallback session secret

- [ ] Agree
- [ ] Disagree
- Notes:
