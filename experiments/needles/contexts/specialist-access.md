FOCUS OF THIS PASS: who is allowed to do what.

Read each candidate as an attacker who is not signed in, or who is signed in as an ordinary user of another account, tenant or project. For every entry point and every operation on a stored object, ask:
- Who may call this, and where is that enforced? Is the check on this path, or only on a sibling path that does the same thing?
- Does it act on an object named by the caller (an ID, a path, a key, a name)? Is the caller's right to that object checked, or only that the object exists?
- Can the caller set fields they should not control (role, owner, tenant, price, status), because input is bound to the object wholesale?
- Is the check made on one value and the action taken on another?
- Are defaults, fallbacks, feature flags, debug or management routes open when nothing is configured?
- Does a trusted-looking value (a header, a hostname, a client IP, a signed-looking token) come from the caller?

Report what the code shows. Other passes cover other kinds of flaw; still report one if you see it.
