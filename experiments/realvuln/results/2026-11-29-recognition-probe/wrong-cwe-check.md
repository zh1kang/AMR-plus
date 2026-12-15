# Wrong-CWE check of the probe's persistent misses

Date: 2026-11-29, written when the probe had two readers (DeepSeek, and Sonnet 5.5 without an effort level). Of the 8 labels those two missed in all 6 runs, they located 4 inside RealVuln's 10-line tolerance with a CWE the scorer rejects. This checks, from the source at the pinned commit, whether each is the labelled bug.

This is a model-assisted read by Claude, not the person-checked audit PLAN.md step 0 asks for. A person should confirm it before it is cited. None of the 4 labels is in the [wrong-CWE audit](../cwe-audit/summary.json). None of the label CWEs (CWE-489, CWE-639, CWE-840, CWE-215) is in a RealVuln CWE family shared with the readers' CWEs, so CWE-family recall does not credit them either.

| Label | Label | Readers' finding | Verdict |
| --- | --- | --- | --- |
| `dvws-node-004` | `app.js:88`, CWE-489 (active debug code): `debug: true` on the Apollo server | lines 85–90, CWE-200 or CWE-209: introspection, playground and debug output enabled (DeepSeek 2 of 3, Sonnet 2 of 3) | **Same bug.** The finding names the debug flag on the same lines; CWE-200/209 describe its effect. |
| `realvuln-shopizer-java-0045` | `application.properties:48`, CWE-215 (sensitive information in debugging code): `management.endpoints.web.exposure.include=*` | lines 47–51, CWE-200: all Actuator endpoints exposed with full health details (DeepSeek 3 of 3, Sonnet 3 of 3) | **Same bug.** CWE-215 sits under CWE-200 in the CWE hierarchy. |
| `realvuln-openmrs-core-java-0024` | `DiagnosisValidator.java:56–73`, CWE-840 (business logic error) | DeepSeek run 1: lines 68–73, CWE-20, rank check `rank < 0` accepts 0 despite the "not positive integer" rule. Run 3: lines 47–73, CWE-863, no patient–encounter consistency check. | **Probably the same bug.** Both are logic flaws inside the label's range; the label's evidence is private, so which one it means is unknown. |
| `fineract-java-0102` | `ClientReadPlatformServiceImpl.java:265–271`, CWE-639: `retrieveAllForLookupByOfficeId` returns any office's clients with no access check | lines 256–262, CWE-89: SQL concatenation in `retrieveAllForLookup` (DeepSeek 2 of 3) | **Different bug.** A neighbouring method, within the line tolerance by coincidence. The label is a real miss. |

## What this changes

- **About 3 of the 8 persistent misses are scorer strictness, not recognition.** Counting them, the readers recover 11 to 12 of the 17 at least once, and the persistent misses fall to about 5.
- **Strict recall understates these readers on configuration and debug labels.** Label CWEs such as CWE-489, CWE-215 and CWE-840 have no family in RealVuln, so a reader that describes the effect (CWE-200, CWE-20) gets no credit at any level.
- Both of those readers locate these the same way, so the scorer does not favour either.
- Fable 5.2 at high effort, run later, hit `fineract-java-0102` in 1 of 3 runs and two more of the 8 strictly. Five labels are missed by all four readers; this check covers three of them (`dvws-node-004`, `realvuln-shopizer-java-0045`, `realvuln-openmrs-core-java-0024`).
