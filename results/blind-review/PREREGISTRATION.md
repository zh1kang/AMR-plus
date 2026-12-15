# Preregistration: blinded review of strict scoring on the held-out reports

Written: 2026-12-13T03:06Z (2026-12-12 22:06 EST), before any judge call on a case.
Code: commit `06fafe2997f12dbc069e5736ba69e0d2720172fa` of branch `exp/blind-review` ([`blind_review.py`](../../evals/realvuln/analysis/blind_review.py)).
Case list: `cases.json` with SHA-256 `9c3c19d0edb24dc68d8df8450e4f25e6f243bf3d4b48af17de2172239c726a57`.
Prompts: `prompts.jsonl.gz` with SHA-256 `3841b6f3ad27c1607d1d56ff407414eb66b42b34ddbdb43878f0fb1a72668b6b`.
Judge instruction: `blind_review_rubric.md` with SHA-256 `389b61d5257520a1bc2e362741776addec585d5c07cd8f100f02f44ca0f22b87`.

This file does not change after the first judgment.
A deviation gets a dated entry in the "Deviations" section at the end, and the report states it.

## Questions

1. Does strict benchmark matching agree with independent judgments of the same archived evidence?
2. Do the comparative conclusions of the paper depend on the scoring rule?

Strict matching stays the primary measure of the paper.
This study describes scoring disagreements and does not replace the score.
The result goes into the paper whether it favours our systems or not.

## What was known before this file was written

- The strict match status of every label for every system, under both strict rules, was computed to build the strata.
  The totals reproduce the paper: AMR 292 (anchored) and 295 (direct), AMR+ 304 and 309, Stage 2 304 and 308, DeLM pool at 1x 252 and 268, of 695 labels.
- The texts of the archived findings were scanned by pattern for words that name a system or a worker.
- The number of candidate findings for each case and the length of each prompt were measured.
- One request with a trivial prompt and no case content went to each of the two judge models, to test the key and the settings.
- No judge saw a case, and no verdict exists.

## Unit

One case is a pair of a label and the report of one system on the repository of that label.
The judge decides whether the report has a finding that identifies the same underlying vulnerability as the label.

The systems and their reports:

| System | Report |
| --- | --- |
| AMR | The scored findings of `heldout/amr/runs/mapreduce/<repository>-1` |
| AMR+ | The scored findings of `heldout/amr-fb/runs/mapreduce-fb/<repository>-1` |
| Stage 2 | The scored findings of `heldout/amr-pp/runs/mapreduce-pp/<repository>-1` |
| DeLM pool at 1x | The scored findings of runs 1 to n of `heldout/pooled/runs/delm`, where n is the number of runs of the pool at 1x in `results/heldout-equal-spend/budget_curve.json` (293 runs in total), with one finding for each file, start line and CWE, from the first run that has it |

"Scored findings" are the validated findings in the `results.json` of a run, which is the input of the benchmark's matcher.
Each one gets the `root_cause` and `evidence` text of the same finding in the saved `report.json` of the run.
The judge sees the findings before the anchored merge of the paper, for every system.
The anchored merge drops findings and their text, so a judgment on the merged report would hide what a system reported.

## Strict status

Two strict rules, both with RealVuln's matcher at commit `015244597a86d107f86f9574f9eda6d20928f156`:

- `anchored`: the primary rule of the paper, the matcher after the label-blind anchored merge.
- `direct`: the matcher on the findings as reported (rule `scorer` of `budget_curve.py`).

## Evidence shown to the judge

- **The label's annotation:** the description, the vulnerability class, the primary CWE and the other accepted CWEs, the file, the lines, the function when the annotation has one, and the other accepted locations.
  RealVuln publishes no description for 449 of the 695 labels (9 of the 16 repositories).
  For these the prompt says so, and the judge infers the flaw from the CWE, the class and the code.
- **The code around the label** from the pinned snapshot: the label's lines with 12 lines on each side, at most 100 lines, and each accepted location with 6 lines on each side, at most 30 lines.
- **The candidate findings** of the report, by the retrieval rule below.
- **Never shown:** the system's name, the repository's name, the label's id, the strict verdict, the stratum, the id of a finding in its report, the run of a pooled finding, the severity and the confidence.
- **References to a worker** in a finding's text (`shard-<n>`, `shard-<n>-f<n>`, `peer agent-<n>`, `board-agent-<n>`) are replaced with `[another finding]` or `[another reviewer]`.
  The build refuses a prompt that still names a system or a worker (`AMR`, `AMR+`, `DeLM`, `MapReduce`, `agentic`, `board-agent`, `shard-<n>`, `Stage 2`, `feedback round`).
  One finding text in the three AMR reports has such a reference; it is in 35 prompts.

### Retrieval rule

For one label and one report, the candidates are, in this order:

- **Tier A:** every finding in the label's file or in the file of an accepted location, nearest to the label's lines first.
- **Tier B:** a finding in another file whose title, root cause or evidence names the label's file path, its file name, or its function as a whole word (function names of 4 characters or more).
  Path first, then file name, then function.
- **Tier C:** a finding in another file that is in the label's directory or shares identifiers with the label.
  The score is the number of identifiers (4 characters or more, without common words) that the finding's text and file name share with the label's published description, function, class and file name, plus 3 for the same directory.
  A finding needs a score of 3 or more.

Caps:

- At most 16 candidates are shown with root cause, evidence (700 characters each) and the code at the finding (4 lines on each side, at most 40 lines): 10 of tier A, 3 of tier B and 3 of tier C, and free places go to more of tier A, then tier B.
- At most 40 more candidates of tiers A and B are shown with location, CWE and title only.
- The prompt states the number of candidates of tiers A and B that are not shown.
- A case with no candidate gets `different_or_none` by rule, without a call.
  It counts in recall and in the comparisons, and it does not count in the agreement of the judges.

The order of the candidates in the prompt is random with the seed, and the ids `C1`, `C2`, ... follow that order.

## Verdicts

| Verdict | Meaning | Credit |
| --- | --- | --- |
| `same_root_cause` | A candidate describes the label's flaw in the label's code | Yes |
| `same_issue_other_location` | A candidate describes the same flaw at other code | Yes, under the lenient credit rule |
| `different_or_none` | No candidate describes the label's flaw | No |
| `indeterminate` | The saved evidence is not enough to decide | No |

Each verdict has the id of the finding it rests on and one sentence of reason.
A credit verdict without the id of a shown candidate is not accepted.

Two credit rules:

- **Lenient (the binary split of this study):** `same_root_cause` or `same_issue_other_location`.
- **Root cause only:** `same_root_cause`.

`indeterminate` gives no credit.
A reply that cannot be parsed is asked once more with the same request.
After that the case is an `error` for that judge: it is not a verdict, it gives no credit, and the tables count it.

## Sample

Seed: `20261212`.
The cases, their strata and their order are in `cases.json`.

A label is **changed** in a comparison when the strict status of the two systems differs under the anchored rule or under the direct rule.
A label is a **both-match control** when both systems match it under both rules, and a **both-miss control** when both miss it under both rules.

| Comparison | Changed labels (all included) | Both-match controls (sampled of population) | Both-miss controls (sampled of population) |
| --- | ---: | ---: | ---: |
| AMR+ against AMR | 22 | 46 of 288 | 48 of 382 |
| AMR+ against Stage 2 | 32 | 46 of 289 | 48 of 371 |
| AMR against the DeLM pool at 1x | 133 | 44 of 210 | 47 of 351 |

- Every sampled label is judged for both systems of its comparison.
- Controls: a seeded random sample of 3 labels of each control stratum from each repository, or all of them when a repository has fewer.
- **Required sample:** 841 cases (AMR 287, DeLM 224, AMR+ 204, Stage 2 126), of which 783 have a candidate and need a call.
- **Full pass (secondary, conditional on cost):** all 695 labels for AMR and for AMR+, 1,390 cases.
  With the required sample this gives 1,740 cases, of which 1,602 need a call.
- **Pilot:** the first 20 cases of the required sample that have a candidate, in the seeded order, for each judge.
  The pilot cases are part of the sample and are kept.
- The order of the cases is random with the seed.

## Judges

The endpoint (`https://api.sailresearch.com/v1`) listed 10 models on 2026-12-12: `moonshotai/Kimi-K3`, `moonshotai/Kimi-K3.1-Pro`, `zai-org/GLM-5.3`, `zai-org/GLM-5.3-Flash`, `deepseek-ai/DeepSeek-V4-Flash-0731`, `deepseek-ai/DeepSeek-V4.1-Flash-1017`, `google/gemma-4-31B-it`, `nvidia/Gemma-4-31B-IT-NVFP4`, `Qwen/Qwen3.6-35B-A3B` and `thinkingmachines/Inkling-2-Mini`.

| Judge | Family | Billed price (`asap`), dollars for each million input, cached input and output tokens |
| --- | --- | --- |
| `moonshotai/Kimi-K3.1-Pro` | Moonshot AI | 1.50, 0.20, 10.00 |
| `zai-org/GLM-5.3` | Z.ai | 0.98, 0.18, 3.08 |

- The two judges are from two model families, and neither is the worker model (`deepseek-ai/DeepSeek-V4.1-Flash-1017`) or of its family.
- Each is the highest-priced model of its family on the endpoint (Kimi-K3 has the same price as Kimi-K3.1-Pro).
- Kimi-K3.1-Pro was the planner model of two ablation arms of the paper.
  No report under review in this study used it.
- Settings, the same for both: `temperature` 0, `reasoning_effort` `low`, `max_tokens` 8000, the default service tier (`asap`), one request for each case, no tools.
- The system message is the judge instruction below, and the user message is the prompt of the case.
- Both judges get the same prompts.
  Neither sees the other's verdict.
- Every request and every raw response is saved.

### Judge instruction (the system message, complete)

```text
You are grading a security scanner's report against one known vulnerability, the TARGET. The scanner was never told about the target. You see the target and the CANDIDATE FINDINGS: the findings of one report that could refer to the target. Decide whether any candidate identifies the same underlying vulnerability as the target.

The question is about root cause, not wording. Two researchers write up the same bug differently, and so does a scanner.

Give one of four verdicts.

**same_root_cause**: a candidate describes the target's flaw in the target's code.
- It names the same mistake: the same missing check, the same unsafe operation, the same broken logic.
- It points at the code where the target lives: the same function or block, or it names that code explicitly.
- A different CWE, a different severity, different words, or line numbers that are somewhat off do not matter.

**same_issue_other_location**: a candidate describes the same flaw, but points at other code than the target does.
- Typical cases: the caller instead of the callee, the route or configuration that exposes the handler, the interface instead of the implementation, the model instead of the controller.
- The test: would fixing exactly what the candidate describes also fix the target? If yes, and the code is elsewhere, this is the verdict.

**different_or_none**: no candidate describes the target's flaw.
- This covers a candidate in the target's file or function, or about the same feature, that describes another flaw. The test: if the developers fixed exactly what the candidate describes, the target would still be exploitable.
- A candidate that only says a file or function is unsafe, with no mechanism, belongs here.
- Two different bugs of the same class in the same file are different issues.
- It also covers the case where no candidate is related to the target.

**indeterminate**: the evidence shown is not enough to decide.
- Use it when you cannot tell what the target's flaw is from its annotation and code, or when the one candidate that could be the target is too vague or too cut off to tell.
- Do not use it for ordinary doubt. If the evidence supports one of the other verdicts more than the others, give that verdict.

Rules.
- The CWE, the vulnerability class and the file path in the target are hints. Do not require them, and do not accept a candidate because it shares them.
- Do not credit a candidate for being near the target. Being in the right file is not enough.
- A candidate that covers the target as one item in a list of several distinct issues counts, if the target's flaw is stated among them.
- Some targets have no published description. Then infer the flaw from the CWE, the class and the code at the location, and use `indeterminate` only if that code does not show it.
- Some candidates are shown with location and title only. You may rest a verdict on one of them only if its title and location are enough.
- If several candidates qualify, choose the best one in this order: same_root_cause, same_issue_other_location.
- Judge only from the target and the candidates shown. Do not assume what the scanner might have meant.

Answer with one JSON object and nothing else:

{"verdict": "same_root_cause" | "same_issue_other_location" | "different_or_none" | "indeterminate", "finding": "<the ID of the candidate the verdict rests on, or null>", "reason": "<one sentence naming the target's flaw and what the candidate says>"}

For same_root_cause and same_issue_other_location, "finding" must be the ID of a candidate. For different_or_none, give the ID of the closest candidate, or null if none is related. For indeterminate, give the ID of the candidate you could not decide on, or null.
```

### Form of the user message

```text
TARGET
description: <the published description, or the note that none is published>
vulnerability class (a hint): <class>
CWE (a hint): <primary CWE>; other accepted CWEs: <list>
location (a hint): <file> lines <first>-<last>; function <name>
other accepted locations: <file> lines <first>-<last>; ...
target code, <file>:
<numbered lines>
code at the accepted location, <file>:
<numbered lines>

CANDIDATE FINDINGS (<n> retrieved from the report; <m> shown with text and code)
[C1] <file>:<first>-<last> | <CWE> | <title>
    root cause: <text>
    evidence: <text>
    code:
    <numbered lines>
...

Other retrieved findings (location and title only):
[C17] <file>:<first>-<last> | <CWE> | <title>
...
(<k> more retrieved findings are not shown)
```

### What changed from the earlier judge tool

The earlier tool is `experiments/judge/judge.py` with `experiments/judge/RUBRIC.md`.
Its rules on root cause, on hints, on nearness, on lists of issues and on the order of preference are kept word for word where they apply.

- **Verdict scale.** `match` is `same_root_cause`, and `other_anchor` is `same_issue_other_location`.
  `different_defect` and `no_match` are one verdict, `different_or_none`.
  `indeterminate` is new.
- **No fix patch.** The rule on fix patches is removed, because RealVuln labels have none.
- **Candidates in place of the whole report.** The earlier tool showed every finding of the report, ranked by likelihood, 14 with code and 200 as one line.
  This study shows the candidates of the retrieval rule in a random order, so that the position of a finding tells nothing.
- **More text for each finding.** The held-out reports keep the root cause and the evidence of each finding; the development records had the title only.
- **Two rules are new:** the rule for a target without a published description, and the rule for a candidate shown with its title only.
- **Blinding.** Worker references are replaced, and a prompt that names a system is refused.
- **A case without a candidate** is decided by rule; the earlier tool did this for an empty report only.
- **Judges.** Two models through the endpoint with a low reasoning effort and an output limit of 8,000 tokens; the earlier study used Claude Sonnet 5.5 through its CLI and an output limit of 4,000 tokens for the endpoint.

## Spend, pilot and stop rules

- **Ceiling:** $100 at the billed (`asap`) prices, computed from the token counts of every saved response, with every attempt counted.
  The runner stops new calls when the saved spend of the run folder reaches $95.
- **Pilot:** 20 cases for each judge.
- **Stop rule:** if either judge gives `indeterminate` or an unusable reply on more than 6 of the 20 pilot cases (more than 30%), the study stops, and the report gives the rate.
- **Decision on the full pass, from cost only:** let c be the sum over the two judges of the mean billed cost of one pilot case.
  If c x 1,602 x 1.15 is at most $90, the full pass runs.
  If not, and c x 783 x 1.15 is at most $90, only the required sample runs.
  If not, the study stops and reports the cost.
- The pilot's verdicts are counted for the stop rule only.
  The prompt, the settings and the sample do not change after the pilot.
- After the last call, each `error` case is asked once more (`--retry-errors`), and every attempt stays in the saved calls.

## Outcomes and analysis

All tables come from the saved responses with `blind_review.py tables`, without a model call.

1. **Agreement of the two judges**, on the cases that both judged with a parsed verdict: raw agreement on the four verdicts, Cohen's kappa on the four verdicts, raw agreement and Cohen's kappa on the binary credit split (lenient rule), and the same kappa without the cases where a judge said `indeterminate`.
   The indeterminate rate of each judge and the number of errors.
   Overall, for the pilot, for each stratum, for the full pass of each system, and for labels with and without a published description.
2. **Strict matching against each judge**, for each strict rule: the verdicts of the strict matches (how often a strict match is judged `same_root_cause`), and the verdicts of the strict misses (how often a strict miss is judged `same_root_cause` or `same_issue_other_location`).
   On all reviewed cases, and on the full pass of each system if it runs.
3. **Sensitivity of each comparison**, for each judge, each strict rule and each credit rule.
   A gain is a label that the first system matches and the second does not; a loss is the opposite.
   Each gain and each loss gets one class:
   - **holds:** the judge credits only the system that the strict rule credits;
   - **both credited:** the judge credits both systems, so the other system had already found it under the judgment;
   - **neither credited:** the judge credits neither system;
   - **reversed:** the judge credits only the other system.
   The table also gives, over all reviewed labels of the comparison, the number of labels that the judge credits for the first system only, for the second only, for both and for neither, the judged difference (first only minus second only), the strict difference on the same labels, and a two-sided exact sign test.
   For AMR+ against AMR, the reviewed labels are all 695 labels if the full pass runs.
4. **Full pass, if it runs:** recall of AMR and of AMR+ on the 16 repositories, each repository weighted equally, under each strict rule, under each judge and each credit rule, and for the labels that both judges credit.
   The paired difference (AMR+ minus AMR) has a 95% paired bootstrap interval over repositories, 10,000 resamples, seed `20261203` (the `bootstrap` function of `common.py`, as in the paper).
   A second line for each judge lets one finding credit one label only, as the benchmark's matcher does, with `same_root_cause` verdicts first.
   The judged recall that the paper sets beside the strict recall is the root-cause recall of each judge; the lenient recall and the both-judges recall are given with it.

## Wording fixed in advance

For each comparison the report says that the conclusion of the paper **holds**, **weakens** or **reverses** under the judged rule on the reviewed labels, and gives the agreement numbers beside it.
The word comes from the lenient credit rule, and the report also gives the word under the root-cause rule.

- **AMR+ against AMR** (the paper: AMR+ matches more labels, +12 under the anchored rule) and **AMR against the DeLM pool** (the paper: AMR matches more labels, +40 under the anchored rule):
  - **holds:** each judge credits the first system on more labels than the second, and the judged difference of each judge is at least half the strict difference under the anchored rule on the same labels;
  - **reverses:** each judge credits the second system on more labels than the first;
  - **weakens:** every other result.
- **AMR+ against Stage 2** (the paper: no difference in matched labels, 304 and 304 under the anchored rule):
  - **holds:** for no judge is the split of labels credited to one system only uneven (two-sided exact sign test, 0.05);
  - **reverses:** for each judge the split is uneven, in the same direction; the report names the system that is ahead;
  - **weakens:** every other result.

Fixed sentences for the report:

- "Under the judged rule, on the reviewed labels, the conclusion that <first> finds more than <second> holds / weakens / reverses."
- "Of the <n> labels that <first> gained under the <rule> rule, <a> hold under <judge> (<first> credited, <second> not), <b> were already found by <second> under the judgment, <c> are credited to neither system, and <d> are reversed."
- If the full pass runs: "Judged recall (same root cause) is <x>% for AMR and <y>% for AMR+ under <judge>, against <strict>% and <strict>% under the strict anchored rule; the paired difference is <d> points (95% interval <l> to <h>)."

## Limits to state in the report

- A selected sample cannot estimate overall precision.
- An unmatched finding can still be a valid vulnerability without a label.
- The judges are models, and agreement between two models is not human validation.
- The judged rule is not the benchmark's rule.
- The controls are a sample, so the counts of a comparison on its reviewed labels are not counts on all 695 labels (but for AMR+ against AMR when the full pass runs).
- The judge sees at most 16 candidates with their text, and a finding outside the retrieval rule cannot give credit.
- 449 of the 695 labels have no published description.
- The judge has no tools and sees only the code in the prompt.
- One run for each system and repository.

## Human check (pending, not done by this study)

The plan asks coauthors to review every disagreement of the two judges and a random sample of their agreements.
This study prepares that step and does not do it.

- `adjudication_sheet.csv`: one row for each case to review, in a seeded random order, with a review id, empty columns for the reviewer's verdict, finding id, reason and name, and the evidence exactly as the judges saw it.
  It has no verdict of a judge, no system and no strict status.
- Rows: every case where the two judges gave different verdicts (an error counts as different), and a seeded random sample of 20 agreements for each agreed verdict, or all when there are fewer.
- `adjudication_key.csv`: the case, the reason for selection and the two judges' verdicts for each review id, to open after the review.
- `ADJUDICATION.md`: the instruction for the reviewer.

The report says that this step is pending and does not present model agreement as human validation.

## Deviations

None at the time of writing.

### 2026-12-13T04:00Z (2026-12-12 23:00 EST), after the judge calls

- **Retry path.** After the commit of this file, the code that asks an `error` case again was changed to keep the earlier attempts and their cost in the saved record, as the "Spend, pilot and stop rules" section requires.
  The change was made before that path was used.
  It changes no prompt, setting, sample or analysis.
- **Two exploratory tables** were added after the results were seen: the finding behind a credited strict miss, and the full pass split by published description.
  The report marks both as not preregistered.
  A new stage, `labels`, writes the location and the accepted CWEs of each label to `labels.json` for the first table.
- **No other deviation.**
  The pilot passed the stop rule (no `indeterminate` verdict and no unusable reply in 20 cases for each judge), and the cost rule selected the full pass (projected $22.63).
  One GLM-5.3 case stayed an `error` after it was asked again, by the rule of the "Verdicts" section.
