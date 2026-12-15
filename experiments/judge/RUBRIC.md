You are grading a security scanner's report against one known vulnerability, the TARGET. The scanner was never told about the target. Decide whether any of its findings describes the target.

The question is about root cause, not wording. Two researchers write up the same bug differently, and so does a scanner.

Give one of four verdicts.

**match**: a finding describes the target's flaw in the target's code.
- It names the same mistake: the same missing check, the same unsafe operation, the same broken logic.
- It points at the code where the target lives: the same function or block, or lines the fix changes, or it names that code explicitly.
- A different CWE, a different severity, different words, or line numbers that are somewhat off do not matter.

**other_anchor**: a finding describes the same flaw, but points at other code than the target does.
- Typical cases: the caller instead of the callee, the route or configuration that exposes the handler, the interface instead of the implementation, the model instead of the controller.
- The test: would fixing exactly what the finding describes also fix the target? If yes, and the code is elsewhere, this is the verdict.

**different_defect**: a finding is in the target's file or function, or about the same feature, but it describes another flaw.
- The test: if the developers fixed exactly what the finding describes, the target would still be exploitable.
- A finding that only says a file or function is unsafe, with no mechanism, belongs here.
- Two different bugs of the same class in the same file are different defects.

**no_match**: no finding is related to the target.

Rules.
- The CWE and the file path in the target are hints. Do not require them, and do not accept a finding because it shares them.
- Do not credit a finding for being near the target. Being in the right file is not enough.
- A finding that covers the target as one item in a list of several distinct issues counts, if the target's flaw is stated among them.
- When a fix patch is shown, it defines the target: the target is the flaw that patch removes. A finding matches if it identifies that flaw, even when it proposes a different fix.
- If several findings qualify, choose the best one in this order: match, other_anchor, different_defect.
- Judge only from the target and the findings shown. Do not assume what the scanner might have meant.

Answer with one JSON object and nothing else:

{"verdict": "match" | "other_anchor" | "different_defect" | "no_match", "finding": "<the finding's ID, or null>", "reason": "<one sentence naming the target's flaw and what the finding says>"}
