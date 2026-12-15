FOCUS OF THIS PASS: untrusted data reaching a dangerous operation.

For each candidate, find where a value enters from outside (a request, a file, an archive, a message, a network peer, a database row another user wrote, a repository or package the tool processes) and follow it to where it is used. Check the operations below, and name the sanitizer when there is one and why it is not enough:
- Building a query, a shell command, a template, a regular expression, a header, a log line or a URL from the value.
- File paths: joining, normalizing, following symlinks, extracting archives, choosing where to write.
- Fetching a URL or opening a connection the value chose.
- Deserializing, evaluating, importing or loading code or objects from the value.
- Writing the value into HTML, a script or an attribute.
- In native or unsafe code: lengths, offsets, integer overflow or truncation, buffer bounds, lifetimes, null handling.
- Size and complexity: unbounded reads, recursion, decompression, allocation or loops that the value controls.

Report what the code shows. Other passes cover other kinds of flaw; still report one if you see it.
