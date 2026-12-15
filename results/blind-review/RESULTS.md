# Blinded review of strict scoring on the held-out reports

Date: 2026-12-12.
No scan was run: two judge models read the archived held-out reports of AMR, AMR+, Stage 2 and the DeLM pool at 1x.

Question: does strict benchmark matching agree with independent judgments of the same archived evidence, and do the comparative conclusions of the paper depend on the scoring rule?

Strict matching stays the primary measure of the paper.
This entry describes where the strict rule and a judged rule disagree; it does not replace the score.
The design was fixed in [`PREREGISTRATION.md`](PREREGISTRATION.md) before the first judgment (commit `afef336`).
**No person has checked a judgment yet**: the human check is prepared and pending (see [Human check](#human-check-pending)).

## Answer

- **A strict match is almost always a judged match.**
  Each judge calls 98.9% of the strict matches (anchored rule, 735 of 743 reviewed cases) the same root cause.
- **A strict miss is often a judged match.**
  On all 695 labels, the judges call 39% to 45% of the strict misses of AMR and AMR+ the same root cause, and 3% to 4% more the same issue at another location.
- **Judged recall is 21 to 24 points above strict recall.**
  Judged recall (same root cause) is 66.9% for AMR and 69.2% for AMR+ under Kimi-K3.1-Pro, and 68.4% and 70.8% under GLM-5.3, against 45.3% and 47.0% under the strict anchored rule.
- **Most of that gap is the CWE check on labels without a published description** (exploratory, not preregistered).
  About 70% of the credited strict misses rest on a finding at the label's lines with a CWE that the label does not accept.
  On the 246 labels with a published description the judges credit 216 to 220 for AMR against 173 strict matches; on the 449 labels without one they credit 229 to 254 against 119.
- **All three comparative conclusions hold under the judged rule on the reviewed labels.**
  AMR+ against AMR holds on all 695 labels, AMR against the DeLM pool holds on 224 reviewed labels, and no difference between AMR+ and Stage 2 holds on 126 reviewed labels.
- **About half of the strict gains of AMR+ over AMR are gains under the judgment.**
  Of the 16 labels that AMR+ gained under the anchored rule, 9 hold and 7 were already found by AMR under the judgment, and all 4 strict losses were found by both systems.
- **The two judges agree** on 95.3% of 1,601 cases on the four verdicts (Cohen's kappa 0.89) and on 95.9% on credit (kappa 0.89).
  The indeterminate rate is 0.0% for Kimi-K3.1-Pro and 0.1% for GLM-5.3.

## Method

The complete design is in [`PREREGISTRATION.md`](PREREGISTRATION.md).

- **Unit.** One case is a pair of a label and the report of one system on that label's repository.
  The judge decides whether the report has a finding that identifies the same underlying vulnerability as the label.
- **Reports.** The scored findings of the saved AMR, AMR+ and Stage 2 runs, and of the 293 runs of the DeLM pool at 1x, each with the root cause and evidence text of its saved report.
  The judge sees the findings before the anchored merge.
- **Strict status.** RealVuln's matcher under the anchored rule (the primary rule of the paper) and under direct scoring.
  The totals reproduce the paper: AMR 292 and 295 matched labels, AMR+ 304 and 309, Stage 2 304 and 308, the DeLM pool 252 and 268, of 695.
- **Evidence shown.** The label's annotation, the code around the label from the pinned snapshot, and the candidate findings of the report: findings in the label's file, findings that name its file or function, and findings in its directory or with shared identifiers.
  At most 16 candidates have their text and code, and at most 40 more have their location and title.
- **Blinding.** No system name, repository name, label id, strict verdict or stratum is in a prompt.
  The order of the cases and of the candidates is random with seed `20261212`.
  One reference to a worker in a finding's text was replaced, and the build refuses a prompt that names a system.
- **Verdicts.** `same_root_cause`, `same_issue_other_location`, `different_or_none` and `indeterminate`, each with the id of the finding it rests on and one sentence of reason.
  Credit is `same_root_cause` or `same_issue_other_location` (lenient rule), or `same_root_cause` only (root-cause rule).
- **A case without a candidate** is `different_or_none` by rule, without a call: 138 of the 1,740 cases.
- **Analysis.** [`blind_review.py`](../../evals/realvuln/analysis/blind_review.py) writes every table from the saved responses, without a model call.

### Judges

| Judge | Family | Requests | Billed spend |
| --- | --- | ---: | ---: |
| `moonshotai/Kimi-K3.1-Pro` | Moonshot AI | 1,602 | $10.83 |
| `zai-org/GLM-5.3` | Z.ai | 1,615 | $6.31 |
| Total | | 3,217 | $17.15 |

- Both through the Sail endpoint at its billed `asap` tier, with `temperature` 0, `reasoning_effort` `low` and `max_tokens` 8000, one request for each case and no tools.
- Neither is the worker model (`deepseek-ai/DeepSeek-V4.1-Flash-1017`) or of its family.
- Kimi-K3.1-Pro was the planner model of two ablation arms of the paper; no report under review used it.
- Both judges got the same prompts, and neither saw the other's verdict.
- The spend is computed from the token counts of every saved response at the `asap` prices; the ceiling was $100.
  Two more requests with a trivial prompt tested the key and the settings, for less than $0.01.

### Sample

| Stratum | Labels | Cases (label and system) |
| --- | ---: | ---: |
| AMR+ against AMR: changed under either strict rule | 22 | 44 |
| AMR+ against AMR: controls matched by both, sampled of 288 | 46 | 92 |
| AMR+ against AMR: controls missed by both, sampled of 382 | 48 | 96 |
| AMR+ against Stage 2: changed | 32 | 64 |
| AMR+ against Stage 2: controls matched by both, sampled of 289 | 46 | 92 |
| AMR+ against Stage 2: controls missed by both, sampled of 371 | 48 | 96 |
| AMR against the DeLM pool at 1x: changed | 133 | 266 |
| AMR against the DeLM pool: controls matched by both, sampled of 210 | 44 | 88 |
| AMR against the DeLM pool: controls missed by both, sampled of 351 | 47 | 94 |
| Full pass: every label, for AMR and for AMR+ | 695 | 1,390 |

- A case can be in more than one stratum, and each case is judged once.
- **Required sample:** 841 cases (AMR 287, DeLM 224, AMR+ 204, Stage 2 126).
- **With the full pass:** 1,740 cases, of which 1,602 have a candidate and were judged by both models.
- Controls are a seeded random sample of 3 labels of each control stratum from each repository.

### Pilot

The first 20 cases of the required sample in the seeded order went to each judge first.

- **Stop rule:** neither judge gave `indeterminate` or an unusable reply on any of the 20 cases, so the study continued.
- **Cost:** one case cost $0.0078 for Kimi-K3.1-Pro and $0.0045 for GLM-5.3.
  The projected cost of all 1,602 cases with the margin of the preregistration was $22.63, below the limit of $90, so the full pass ran.
- This decision used the cost only.

## Agreement of the two judges

Cases that both judges judged with a parsed verdict.

| Cases | n | Same verdict of four | Kappa, four verdicts | Same credit decision | Kappa, credit | Indeterminate, Kimi | Indeterminate, GLM | Errors, Kimi + GLM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All judged cases | 1,601 | 95.3% | 0.89 | 95.9% | 0.89 | 0 (0.0%) | 1 (0.1%) | 0 + 1 |
| Pilot | 20 | 100.0% | 1.00 | 100.0% | 1.00 | 0 | 0 | 0 + 0 |
| Required sample | 782 | 97.1% | 0.92 | 97.3% | 0.93 | 0 | 0 | 0 + 1 |
| Label description published | 643 | 98.9% | 0.96 | 98.9% | 0.96 | 0 | 0 | 0 + 0 |
| Label description withheld | 958 | 92.8% | 0.85 | 93.8% | 0.86 | 0 | 1 | 0 + 1 |
| AMR+ against AMR: changed | 43 | 100.0% | 1.00 | 100.0% | 1.00 | 0 | 0 | 0 + 0 |
| AMR+ against AMR: matched by both | 92 | 98.9% | 0.00 | 98.9% | 0.00 | 0 | 0 | 0 + 0 |
| AMR+ against AMR: missed by both | 84 | 91.7% | 0.84 | 91.7% | 0.83 | 0 | 0 | 0 + 0 |
| AMR+ against Stage 2: changed | 63 | 98.4% | 0.96 | 98.4% | 0.96 | 0 | 0 | 0 + 0 |
| AMR+ against Stage 2: matched by both | 92 | 100.0% | 1.00 | 100.0% | 1.00 | 0 | 0 | 0 + 0 |
| AMR+ against Stage 2: missed by both | 88 | 94.3% | 0.89 | 95.5% | 0.91 | 0 | 0 | 0 + 0 |
| AMR against DeLM: changed | 244 | 98.8% | 0.97 | 98.8% | 0.97 | 0 | 0 | 0 + 1 |
| AMR against DeLM: matched by both | 88 | 98.9% | 0.00 | 98.9% | 0.00 | 0 | 0 | 0 + 0 |
| AMR against DeLM: missed by both | 78 | 91.0% | 0.83 | 92.3% | 0.84 | 0 | 0 | 0 + 0 |
| Full pass, AMR | 636 | 94.2% | 0.86 | 94.8% | 0.87 | 0 | 1 | 0 + 0 |
| Full pass, AMR+ | 644 | 94.9% | 0.87 | 95.7% | 0.88 | 0 | 0 | 0 + 0 |

- **Kappa is 0.00 in two control strata with 98.9% agreement.**
  In these strata one judge gives the same verdict to every case, so kappa has no spread to measure.
- **Agreement is lower where it matters most:** on labels without a published description (92.8%) and on labels that both systems miss (91% to 94%).
- **Kappa on credit without the one case with an `indeterminate` verdict** is 0.90 on all cases.
- **One error.** One reply of GLM-5.3 had no closing brace in each of its 4 requests, so it is an `error` by the preregistered rule and gives no credit.
  The reply reads `same_root_cause`, as the verdict of Kimi-K3.1-Pro for that case (a label that the DeLM pool matches strictly).
  Two more GLM-5.3 replies had the same fault and were parsed when the case was asked again.

## Strict matching against each judge

The judge saw the findings before the anchored merge.
The 138 cases without a candidate are strict misses and count as `different_or_none`.

| Cases | Judge | n | `same_root_cause` | `same_issue_other_location` | `different_or_none` | `indeterminate` or error |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| All reviewed, strict match (anchored) | Kimi | 743 | 735 (98.9%) | 0 | 8 (1.1%) | 0 |
| All reviewed, strict match (anchored) | GLM | 743 | 735 (98.9%) | 0 | 7 (0.9%) | 1 |
| Full pass AMR, strict match (anchored) | Kimi | 292 | 289 (99.0%) | 0 | 3 (1.0%) | 0 |
| Full pass AMR, strict match (anchored) | GLM | 292 | 289 (99.0%) | 0 | 3 (1.0%) | 0 |
| Full pass AMR, strict miss (anchored) | Kimi | 403 | 157 (39.0%) | 17 (4.2%) | 229 (56.8%) | 0 |
| Full pass AMR, strict miss (anchored) | GLM | 403 | 170 (42.2%) | 11 (2.7%) | 221 (54.8%) | 1 |
| Full pass AMR+, strict match (anchored) | Kimi | 304 | 301 (99.0%) | 0 | 3 (1.0%) | 0 |
| Full pass AMR+, strict match (anchored) | GLM | 304 | 302 (99.3%) | 0 | 2 (0.7%) | 0 |
| Full pass AMR+, strict miss (anchored) | Kimi | 391 | 161 (41.2%) | 17 (4.3%) | 213 (54.5%) | 0 |
| Full pass AMR+, strict miss (anchored) | GLM | 391 | 174 (44.5%) | 13 (3.3%) | 204 (52.2%) | 0 |

[`tables.md`](tables.md) has the same table under direct scoring; the shares differ by less than 2 points.

- **The strict rule gives almost no credit that a judge refuses:** 2 or 3 of about 300 strict matches of each system.
- **The strict rule refuses much that a judge credits:** 43% to 48% of the strict misses of AMR and AMR+ get credit from a judge.

### The finding behind a credited strict miss (exploratory, not preregistered)

For each label of the full pass that the direct strict rule misses and a judge calls `same_root_cause`, the table says where the finding that the judge names stands under the matcher's own checks.

| System, judge | Credited strict misses | In tolerance, accepted CWE | In tolerance, other CWE | Same file, outside tolerance | Other file |
| --- | ---: | ---: | ---: | ---: | ---: |
| AMR, Kimi | 154 | 4 | 107 | 33 | 10 |
| AMR, GLM | 167 | 4 | 113 | 39 | 11 |
| AMR+, Kimi | 156 | 3 | 109 | 35 | 9 |
| AMR+, GLM | 169 | 3 | 123 | 36 | 7 |

- **About 70% rest on a finding at the label's lines with a CWE outside the label's accepted list** (107 of 154 to 123 of 169).
- About 22% rest on a finding in the label's file with a start line more than 10 lines from the label's range.
- 3 or 4 rest on a finding that passes both checks; the matcher gave that finding to another label, because one finding credits one label.

### Labels with and without a published description (exploratory, not preregistered)

RealVuln publishes no description for 449 of the 695 labels (9 of the 16 repositories).
For these the judge infers the flaw from the CWE, the class and the code at the label.

| System, labels | Labels | Strict, anchored | Kimi, root cause | Kimi, lenient | GLM, root cause | GLM, lenient |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AMR, description published | 246 | 173 | 217 | 220 | 216 | 216 |
| AMR, description withheld | 449 | 119 | 229 | 243 | 243 | 254 |
| AMR+, description published | 246 | 181 | 227 | 229 | 227 | 227 |
| AMR+, description withheld | 449 | 123 | 235 | 250 | 249 | 262 |

- **With a description, a judge credits about 1.25 times the strict matches; without one, about 2 times.**
- The judged recall on the labels without a description is the softest number of this entry: the judges agree less there, and the judge has less to compare a finding with.

## Sensitivity of each comparison

A gain is a label that the first system matches under a strict rule and the second does not; a loss is the opposite.
The counts below use the lenient credit rule; [`tables.md`](tables.md) has the root-cause rule and the direct strict rule, and no conclusion differs.

### AMR+ against AMR

Under the judged rule, on the reviewed labels, the conclusion that AMR+ finds more than AMR **holds**.
The reviewed labels are all 695 labels.

- Of the 16 labels that AMR+ gained under the anchored rule, 9 hold under Kimi-K3.1-Pro (AMR+ credited, AMR not), 7 were already found by AMR under the judgment, 0 are credited to neither system, and 0 are reversed.
  The counts under GLM-5.3 are the same: 9, 7, 0 and 0.
- Of the 4 labels that AMR+ lost under the anchored rule, 0 hold under each judge: both systems are credited on all 4.
- Under direct scoring, of 18 gains, 9 hold and 9 were already found by AMR under each judge, and the 4 losses are credited to both systems.

| Judge | Only AMR+ credited | Only AMR credited | Both | Neither | Judged difference | Strict difference (anchored) | Sign test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kimi-K3.1-Pro | 21 | 5 | 458 | 211 | +16 | +12 | 0.002 |
| GLM-5.3 | 27 | 8 | 462 | 198 | +19 | +12 | 0.002 |

- The judged difference is not smaller than the strict difference, because the judges also credit one system only on labels whose strict status is the same for both systems: AMR+ only on 12 labels for Kimi-K3.1-Pro and 18 for GLM-5.3, and AMR only on 5 and 8.
- Under the root-cause rule the conclusion also holds (+16 and +17).

### AMR+ against Stage 2

Under the judged rule, on the reviewed labels, the conclusion that AMR+ and Stage 2 do not differ in matched labels **holds**.
The reviewed labels are 126: 32 changed, 46 of 289 matched by both and 48 of 371 missed by both.

- Of the 15 labels that AMR+ gained over Stage 2 under the anchored rule, 6 hold under Kimi-K3.1-Pro, 9 were already found by Stage 2 under the judgment, 0 are credited to neither system, and 0 are reversed.
  Under GLM-5.3, 7 hold and 8 were already found by Stage 2.
- Of the 15 labels that AMR+ lost to Stage 2, 9 hold under each judge (Stage 2 credited, AMR+ not), 5 were already found by AMR+ under the judgment, and 1 is credited to neither system.

| Judge | Only AMR+ credited | Only Stage 2 credited | Both | Neither | Judged difference | Strict difference (anchored) | Sign test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kimi-K3.1-Pro | 7 | 10 | 86 | 23 | -3 | 0 | 0.63 |
| GLM-5.3 | 8 | 10 | 84 | 24 | -2 | 0 | 0.82 |

- The split is not uneven for either judge, so the conclusion holds.
- The direction of the small judged difference is toward Stage 2.
- Under the root-cause rule the conclusion also holds (-3 and -3).

### AMR against the DeLM pool at 1x

Under the judged rule, on the reviewed labels, the conclusion that AMR finds more than the DeLM pool **holds**.
The reviewed labels are 224: 133 changed, 44 of 210 matched by both and 47 of 351 missed by both.

- Of the 82 labels that AMR gained over the DeLM pool under the anchored rule, 53 hold under Kimi-K3.1-Pro (AMR credited, DeLM not), 26 were already found by the DeLM pool under the judgment, 3 are credited to neither system, and 0 are reversed.
  Under GLM-5.3, 56 hold, 24 were already found by the DeLM pool, 2 are credited to neither, and 0 are reversed.
- Of the 42 labels that AMR lost to the DeLM pool, 18 hold under Kimi-K3.1-Pro (DeLM credited, AMR not) and 24 were already found by AMR under the judgment.
  Under GLM-5.3, 17 hold, 24 were already found by AMR, and 1 is credited to neither system (the case with the unparsed reply).

| Judge | Only AMR credited | Only DeLM credited | Both | Neither | Judged difference | Strict difference (anchored) | Sign test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kimi-K3.1-Pro | 63 | 20 | 114 | 27 | +43 | +40 | < 0.001 |
| GLM-5.3 | 65 | 19 | 111 | 29 | +46 | +40 | < 0.001 |

- On the 47 sampled labels that both systems miss under the strict rule, the judges credit AMR only on 10 and 9 labels and the DeLM pool only on 2 and 1.
- If the unparsed GLM-5.3 reply counted as credit, the judged difference of GLM-5.3 would be +45.
- Under the root-cause rule the conclusion also holds (+41 and +45).
- The judge saw the DeLM pool before the anchored merge, which is the form most favourable to the pool (268 strict matches against 252 after the merge).

## Judged recall of AMR and AMR+

All 695 labels of the 16 repositories, each repository weighted equally.
The interval is a 95% paired bootstrap over repositories with 10,000 resamples and seed `20261203`, as in the paper.

| Measure | AMR | AMR+ | Credited labels, AMR | Credited labels, AMR+ | Difference in points (95% interval) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Strict, anchored (the paper's primary rule) | 45.34% | 47.01% | 292 | 304 | +1.66 (+0.59 to +2.85) |
| Strict, direct | 45.75% | 47.79% | 295 | 309 | +2.05 (+0.90 to +3.24) |
| **Kimi-K3.1-Pro, same root cause** | **66.87%** | **69.15%** | 446 | 462 | +2.28 (+1.07 to +3.67) |
| **GLM-5.3, same root cause** | **68.37%** | **70.82%** | 459 | 476 | +2.46 (+0.85 to +4.28) |
| Kimi-K3.1-Pro, lenient | 68.79% | 71.64% | 463 | 479 | +2.85 (+0.97 to +5.26) |
| GLM-5.3, lenient | 69.74% | 72.67% | 470 | 489 | +2.93 (+1.19 to +5.02) |
| Both judges, same root cause | 66.19% | 68.62% | 441 | 458 | +2.43 (+0.81 to +4.27) |
| Both judges, lenient | 67.32% | 70.30% | 450 | 470 | +2.98 (+1.28 to +5.03) |
| Kimi-K3.1-Pro, same root cause, one label for each finding | 61.72% | 64.54% | 411 | 430 | +2.82 (+1.57 to +4.16) |
| GLM-5.3, same root cause, one label for each finding | 62.81% | 65.72% | 420 | 439 | +2.91 (+1.36 to +4.67) |

- Judged recall (same root cause) is 66.87% for AMR and 69.15% for AMR+ under Kimi-K3.1-Pro, against 45.34% and 47.01% under the strict anchored rule; the paired difference is +2.28 points (95% interval +1.07 to +3.67).
- Judged recall (same root cause) is 68.37% for AMR and 70.82% for AMR+ under GLM-5.3; the paired difference is +2.46 points (95% interval +0.85 to +4.28).
- **Every interval of the difference is above zero**, under each strict rule, each judge and each credit rule.
- **One finding can credit more than one label under a judge.**
  When one finding credits one label only, as the benchmark's matcher does, judged recall is 5 to 6 points lower and still 16 to 19 points above strict recall.
- The development-cohort study gave 37.8% strict and 48.6% judged recall with another judge, another protocol and other repositories, so the two gaps are not one measurement.

## Human check (pending)

The plan asks coauthors to review every disagreement of the two judges and a random sample of their agreements.
**This step is not done.**
The agreement numbers above are agreement between two models, not human validation.

- [`adjudication_sheet.csv`](adjudication_sheet.csv): 130 rows in a seeded random order, each with the evidence that the judges saw and empty columns for the reviewer.
  It has no verdict of a judge, no system name and no strict status.
- The rows are the 77 cases where the judges differ (the error case is one of them) and a seeded sample of 53 agreements: 20 `same_root_cause`, 20 `different_or_none` and all 13 `same_issue_other_location`.
- [`adjudication_key.csv`](adjudication_key.csv) and `adjudication_judges.json`: the case, the reason for selection and each judge's verdict, to open after the review.
- [`ADJUDICATION.md`](ADJUDICATION.md): the instruction for the reviewer.

## Limits

- **The judges are models.**
  No person has checked a judgment, and two models can share an error.
- **The judged rule is not the benchmark's rule.**
  It does not check the CWE or the line distance, and one finding can credit more than one label.
- **449 of the 695 labels have no published description.**
  Most of the gap between strict and judged recall is on these labels, where the judge infers the flaw.
- **A selected sample cannot estimate overall precision.**
  This study judges labels against findings and says nothing about the findings that match no label.
- **An unmatched finding can still be a valid vulnerability without a label.**
- **Controls are a sample.**
  The counts for AMR+ against Stage 2 and for AMR against the DeLM pool are counts on the reviewed labels, not on all 695 labels.
- **The retrieval rule bounds the judgment.**
  A finding outside the candidates cannot give credit, and 138 cases have no candidate.
  At most 16 candidates have their text; 91 cases have candidates that the prompt does not show.
- **The judge has no tools** and sees only the code in the prompt.
- **One call for each case and judge**, with a low reasoning effort; the stability of a verdict over repeated calls was not measured.
- **One run for each system and repository**, as in the paper.
- **Blinding is by text.**
  A DeLM case can show several near-duplicate findings of its runs, which a reader could take as a sign of a pool.

## Deviations from the preregistration

- **Retry path.** After the preregistration commit, the code that asks an `error` case again was changed to keep the earlier attempts and their cost in the saved record, as the preregistration requires.
  The change was made before that path was used, and it changes no prompt, setting, sample or analysis.
- **Two exploratory tables** were added after the results were seen: the finding behind a credited strict miss, and the split by published description.
  Both are marked as not preregistered.
  The first needs the location and the accepted CWEs of each label, which the new `labels` stage writes to `labels.json`.
- No other deviation: the prompt, the judges, the settings, the sample, the seed and the preregistered analysis are as written.

## Files

- [`PREREGISTRATION.md`](PREREGISTRATION.md): the design, fixed before the first judgment, with the deviations.
- [`cases.json`](cases.json): every case with its strata, its strict status, its candidates and its place in the seeded order, and the label lists of each comparison.
- `findings.json.gz`: the scored findings of the four reports with their text, extracted from the archived runs.
- `prompts.jsonl.gz`: the user message of each judged case.
- `judgments/*.jsonl.gz`: for each judge and case, the request, every raw response and the parsed verdict.
- `labels.json`: the location and the accepted CWEs of each label, for the exploratory table.
- [`tables.md`](tables.md), `summary.json`: every table and number of this entry.
- `adjudication_sheet.csv`, `adjudication_key.csv`, `adjudication_judges.json`, [`ADJUDICATION.md`](ADJUDICATION.md): the pending human check.
- `endpoint-models.json`: the models and prices that the endpoint listed on 2026-12-12.

## Regenerate

The tables come from the committed files, without a model call and without RealVuln.
Python 3.12 or later gives the committed files byte for byte; Python 3.11 gives the same `tables.md` and other last digits in `summary.json`.

```bash
python3 evals/realvuln/analysis/blind_review.py tables --study results/blind-review
```

The case list and the prompts come from `findings.json.gz`, RealVuln at the pinned commit with its requirements, and the exported snapshots (step 1 of [Run](../../README.md#run)); the output is the committed `cases.json` and `prompts.jsonl.gz` byte for byte:

```bash
python3 evals/realvuln/analysis/blind_review.py cases --findings results/blind-review/findings.json.gz \
  --realvuln $RV --snapshots $RUNS/amr/snapshots --out $X/study
python3 evals/realvuln/analysis/blind_review.py labels --study results/blind-review --realvuln $RV
```

`extract` wrote `findings.json.gz` from the full run folders, which are not in the repository.
`judge` calls a judge model and needs the key of the endpoint in `SAIL_API_KEY`; `pack` writes `judgments/` from the saved calls.
