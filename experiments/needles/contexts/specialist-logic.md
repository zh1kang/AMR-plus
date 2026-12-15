FOCUS OF THIS PASS: checks that are present but wrong.

For each candidate, look for a security decision the code makes incorrectly:
- Cryptography: algorithm and mode, IV or nonce reuse, a tag, signature or certificate that is not verified, an algorithm the other side may choose, weak randomness, comparison that leaks timing, keys or secrets in code or logs.
- Authentication and sessions: how a token, cookie or code is validated, expiry and revocation, reset and recovery flows, what happens on a parse error.
- Parsing and protocols: two components reading the same bytes differently, canonical forms, encodings, case, length fields that disagree with the data, messages accepted that the specification forbids.
- Validation that can be bypassed: a prefix or substring test where a full match is needed, a deny-list, a check before a transformation, a check on the wrong field.
- State and order: steps that can be skipped, repeated or raced; a failure path that leaves access open.

Report what the code shows. Other passes cover other kinds of flaw; still report one if you see it.
