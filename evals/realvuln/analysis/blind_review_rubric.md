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
