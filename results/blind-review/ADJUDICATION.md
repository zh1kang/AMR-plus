# Human check of the blinded review

Status: **pending**.
No person has filled in the sheet.
The agreement of the two judge models in [`RESULTS.md`](RESULTS.md) is not human validation.

## What to review

[`adjudication_sheet.csv`](adjudication_sheet.csv) has one row for each case to review:

- every case where the two judges gave different verdicts;
- a seeded random sample of the cases where they agreed, 20 for each agreed verdict.

The rows are in a seeded random order, so a row does not show which kind it is.
The sheet has no verdict of a judge, no system name and no strict match status.

## Before you start

- Do not open `adjudication_key.csv`, `cases.json`, `summary.json`, `tables.md` or the `judgments` folder until your sheet is complete.
- Read the judge instruction, [`blind_review_rubric.md`](../../evals/realvuln/analysis/blind_review_rubric.md).
  Use the same four verdicts and the same rules.
- Work on a copy of the sheet with your name in the file name, for example `adjudication_sheet.<name>.csv`.
  Two reviewers must not see each other's copy before both are complete.

## For each row

1. Read the `evidence` column.
   It is the text that both judges saw: the target (the label's annotation and the code at its location) and the candidate findings of one report.
2. Write one verdict in `reviewer_verdict`: `same_root_cause`, `same_issue_other_location`, `different_or_none` or `indeterminate`.
3. Write the id of the candidate that your verdict rests on in `reviewer_finding` (for example `C3`).
   Leave it empty when no candidate is related.
4. Write one sentence in `reviewer_reason`: the target's flaw and what the candidate says.
5. Write your name in `reviewer`.

Judge from the evidence in the row.
If you read more code of the snapshot to decide, say so in the reason.

## After the review

- Join your copy with `adjudication_key.csv` on `review_id`.
  The key has the case, the reason for selection (`disagreement` or `agreement sample`) and the verdict, finding and reason of each judge.
  `adjudication_judges.json` names the model behind `judge_1` and `judge_2`.
- Report, for each judge: the agreement with each reviewer on the four verdicts and on credit, for the disagreement rows and for the agreement sample.
- Report the agreement between the reviewers.
- Do not change a verdict after you open the key.
