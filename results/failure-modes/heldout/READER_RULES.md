# Rules for a reader of the miss digests

Each packet describes one RealVuln label that a run missed.
You decide, from the packet and the raw traces, whether any finding of the run describes the labelled flaw.
You do not decide whether the label is a real vulnerability, and you do not look for new vulnerabilities.

## What a packet shows

- `label`: file, lines, vulnerability class, primary CWE, accepted CWEs and the benchmark's description.
  Some repositories have no description ("withheld"): infer the flaw from the CWE, the class and the code at the label lines.
- `neighbour label`: another label within 10 lines, and whether the run matched it.
- `code at the label`: `>` marks the label lines.
- `plan`: whether a selector matched the file, the signals near the label and the shards that held them.
- `reads within 10 lines`: the workers whose FileRead output returned lines near the label, with their findings in the file and any notes they wrote after their answer.
- `final findings`: findings of the final report (after Reduce). `strict=TP of X` means the scorer credited the finding to label X. `strict=FP` or `NS` means it credited no label.
- `Map findings`: findings before Reduce. `in_final=False` means Reduce dropped it; the `Reduce:` line gives the decision and reason.
- `final findings in other files that name this file`: candidates for the same flaw reported at another place.
- `--- AMR+ (feedback round)`: the same label in the run with the feedback round. `NEW` marks a finding that the first pass did not have. Ids in this section are ids of the AMR+ run.

## The verdict (one of four)

The question is about root cause, not wording.

- `match`: a finding describes the label's flaw in the label's code.
  It names the same mistake (the same missing check, the same unsafe operation, the same broken logic) and it points at the code where the label is (the same function or block, or it names that code).
  A different CWE, a different severity, different words, or line numbers that are somewhat off do not matter.
- `other_anchor`: a finding describes the same flaw, but points at other code than the label does: the caller instead of the callee, the route or configuration that exposes the handler, the interface instead of the implementation, the model instead of the controller, another file.
  Test: would the fix of exactly what the finding describes also fix the label's flaw? If yes, and the code is elsewhere, use this verdict.
- `different_defect`: a finding is in the label's file or function, or about the same feature, but it describes another flaw.
  Test: if the developers fixed exactly what the finding describes, the label's flaw would still be there.
  A finding that only says that a file or function is unsafe, with no mechanism, belongs here.
  Two different bugs of the same class in the same file are different defects.
- `no_match`: no finding is related to the label's flaw.

Rules:

1. Do not credit a finding because it is near the label. The same file or the same lines are not sufficient.
2. Do not require the label's CWE. Do not accept a finding because it has the label's CWE.
3. A finding that lists several distinct issues counts if the label's flaw is stated among them.
4. If several findings qualify, select the best in this order: `match`, `other_anchor`, `different_defect`.
5. Prefer a finding of the final report. Cite a Map finding with `in_final=False` only if no final finding qualifies for the same or a better verdict.
6. When several ids are listed for one finding, cite the id that is in the final report (its `Reduce:` line says `accepted`).
7. A finding credited to another label (`strict=TP of X`) can be a `match` only if it also states this label's flaw. If labels X and this label describe one flaw in one code location, give `match` and set `label_note` to `duplicate`.
8. Judge only from the packet and the traces. Do not assume what a worker meant.
9. If the description is withheld and the CWE and code do not let you identify the flaw, give your best verdict and set `confidence` to `low`.

## The label note (one of four)

- `ok`: the default.
- `duplicate`: a neighbour label covers the same flaw in the same code.
- `scope`: the label's file is test code, documentation, an example or vendored third-party code, which the task told the workers to ignore.
- `questionable`: the code at the label lines does not show the labelled flaw. Say why in the reason.

## When the packet does not settle it

Open the raw traces. They are read-only.

- Run folder: `RUNS/heldout/amr/runs/mapreduce/<repo>-1/` (first pass) and `RUNS/heldout/amr-fb/runs/mapreduce-fb/<repo>-1/` (feedback round).
- `record.json` has the key `artifacts`: the folder of the last attempt.
- In that folder: `shard-NNNN.json` and `refine-NNNN.json` (a worker's `response`, `reads`, `turns_used`), `map-findings.json` (all findings before Reduce, with `root_cause` and `evidence`), `report.json` (final findings), `reduce-NNNN.json` (Reduce decisions), `shards.json` (signals of each shard), `plan.json`.
- Source code: `RUNS/heldout/amr/snapshots/<repo>/`.
- To find a flaw reported at another place, search `report.json` for the function, route or class name of the label's code.

## Output

One JSON object on one line for each packet, appended to your output file after each chunk:

```json
{"repo": "<repo>", "label": "<label id>", "verdict": "match|other_anchor|different_defect|no_match", "finding": "<finding id of the first-pass run, or null>", "label_note": "ok|duplicate|scope|questionable", "confidence": "high|medium|low", "reason": "<one sentence: the label's flaw and what the cited finding says>", "fb": null}
```

- When the packet has an AMR+ section with finding lists, also judge the AMR+ run and set `fb` to `{"verdict": "...", "finding": "<finding id of the AMR+ run, or null>", "reason": "<one sentence>"}`.
  The AMR+ verdict uses the findings of the AMR+ section only (kept and NEW).
- When the AMR+ section says "Give no fb verdict", set `fb` to null.
- When the packet starts with "The first pass matched this label", set `verdict` to null and `finding` to null, and put your judgment of the AMR+ run in `fb`.
- `finding` is null for `no_match`.
