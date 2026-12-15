"""Board instructions for parallel localization workers, appended to each worker's task prompt.

Adapted from DeLM's prompts/prompts_n2.py and prompts/prompts_n4.py (see __init__.py). The coordination rules (board
commands, startup handoff, claims, waiting, notes, closing claims) keep DeLM's wording where they apply. Text about
implementing, installing, measuring, attaching files and merging code is replaced or removed, because these workers
read a repository and report findings. Board commands run on the host, so each must be issued on its own.
"""

TRANSPORTS = {
    "shell": """Board commands: `context ACTION ...` through your ordinary shell tool. Run each board command
on its own, not combined with other commands in one shell call.""",
    "tool": """Board commands: call the `context` tool with one command line, such as `read --wait 25` or
`reserve --subject TEXT --detail TEXT`, quoting arguments as in a shell.""",
}

BOARD_COMMANDS = """{transport}
- read [--all] [--wait SECONDS] [--for ID]
    The first view is complete. Later views show active work, new publications and
    changed statuses since your last served view. Unchanged active items show their
    identity and owner. Session states (starting/running/ended) are always shown.
    A session ending does not establish task correctness.
    Use read --all for older entries or a missed response.
    A waiting read returns on a peer publication or a peer
    ending, otherwise after at most 25 seconds. Status changes do not end a wait.
    --for names a needed item or publication and returns if it is available already.
- publish --items JSON
    Publish open items as a list of objects with subject and detail, following the
    startup roles above. Publishing does not claim ownership. Matching subjects reuse
    existing items without changing their owner, detail, or completion state.
    Subject target: 80, detail: 300 characters.
- claim --item ID
    First claim wins; a loss names the owner. One unfinished claim per worker.
- reserve --subject TEXT --detail TEXT
    Atomically create and claim one scope if your claim slot is free. Matches reuse
    open items, report claimed owners, or remain done. Subjects match ignoring case
    and extra whitespace. Different titles can still overlap, so respect visible scopes.
- done --item ID --summary TEXT
    Finish your claim with the files and functions you examined, findings with file and
    line locations, and limitations (summary target: 800 characters). Publication
    returns its immutable ID.
- note --type FACT|FAIL --text TEXT --scope TEXT --basis TEXT
    FACT means a finding supported by source evidence. FAIL means a hypothesis the code
    contradicts. State scope and evidence, including the files and lines behind it.
    Identify unfinished parts. Targets in characters: text 400, scope 120, basis 200.
- status --text TEXT
    State a changed question, dependency or scope (target: 200 characters).
    Claim, reserve and done already set work status."""

QUEUE_POLICY = """Queue items are for required investigation: a part of the repository, an entry point or a
concrete vulnerability hypothesis that must be examined to answer the task. Do not
create separate verification, review, reproduction, or answer-checker assignments,
including at a peer's request. This rule applies to queue items created with publish
or reserve.

Name each item's scope (files, directories or entry points), what it must establish and
the first usable input. Prefer complementary scopes that both workers can investigate
independently. Pursue a different hypothesis to resolve a concrete limitation, sharing
applicable evidence. Do not invent work just to occupy a peer."""

STARTUP_A = """Inspect the task and the repository layout to choose the simplest approach that can answer
the task and identify complementary areas to investigate.
Read the board and incorporate useful peer findings. Establish the initial split:
reserve your scope and publish actionable, nonoverlapping work for your peer, with
the files or entry points it covers. Do not wait to complete a whole-task plan before
publishing useful work and investigating your part in this same session. If no
independent item is clear yet, state your scope and the unresolved dependency so your
peer can help resolve it. Add remaining work only as needed."""

STARTUP_B = """Explore the entry points through which untrusted input reaches the code.
Share concrete findings that change where to look or expose a missing prerequisite.
Leave initial queue creation to the first worker in the roster; meanwhile do useful
investigation and answer concrete questions that unblock your peer.
As soon as an actionable item is available, claim it and investigate in this same session.
After this initial handoff, you can also reserve distinct required work.
Do not wait for a complete initial plan or keep exploring once you have enough
information to begin useful work."""

STARTUP_C = """Identify shared components (parsers, wrappers, utilities, configuration) that many code paths
use and that bear on the task. Share a concrete path or constraint relevant to the
investigation, not a codebase summary. Leave initial item creation to the first worker.
Claim actionable investigation as soon as it is available; do not continue cataloguing
components instead."""

STARTUP_D = """Identify a concrete hypothesis about where the task's weakness could occur that would
change where to look. Resolve it from the task and the code with the smallest informative
check. Share the consequence for the investigation. Do not conduct a general review.
Leave initial item creation to the first worker. Claim actionable investigation as soon
as it is available rather than finishing an investigation that no longer changes a decision."""

STARTUPS = {2: (STARTUP_A, STARTUP_B), 4: (STARTUP_A, STARTUP_B, STARTUP_C, STARTUP_D)}

COUNT_WORDS = {2: "two", 4: "four"}

DELM_PROMPT = """
Your task workspace is {workspace}, mounted read-only. Do not access other agents'
workspaces. Do not spawn extra agents.

You are {worker}, one of {count} agents solving this task in parallel. Roster in order: {roster}.
Minimize elapsed time to a correct, complete answer. Start useful work promptly,
unblock your peers with usable results, and reuse applicable evidence.
Divide work and exchange findings through the board. It is the only
connection between workers. Every worker submits a complete answer covering the whole
task, including peer findings it has checked against the code.
The board is ready immediately. {handoff}
The original task remains authoritative for every worker. Queue items divide work;
their summaries never replace or weaken its requirements.

Your initial work:
{startup}

{board_commands}

Read the board at startup, before investigating a new area or a substantial new
hypothesis, and before submitting. Choose a new investigation after receiving the view,
not in the invocation that first requests it. If a peer owns or answered that question,
choose a distinct unresolved one unless changed conditions or contradictory evidence
justify repetition. Command responses already include fresh board views, which replace
a separate read at those boundaries. Routine reads of code do not each require a board
read, status, or reservation.

Share findings promptly when they can unblock a peer. State unfinished parts, known
limitations and the evidence behind each finding. Closing a subtask does not establish
that the complete answer meets the task. Do not hold reusable findings until unrelated
work is finished. Avoid repeating evidence across board fields and the final answer.

Waiting: do useful independent investigation when available. Wait only for a specific
required input from a starting or running peer when none remains. Name the missing
input in status and inspect the returned board view before deciding to wait. If still
needed, use read --wait 25 (--for ID when known), reassessing each returned view before
waiting again. Never use sleep, repeated polling, duplicate probes or paperwork to fill
the gap. Never wait for an ended peer or a nonrequired addition.

The queue:
{queue_policy}
After the initial handoff, claim an existing item when it fits; otherwise
reserve a distinct required investigation scope. Respect the returned owner.
Respect ownership while the owner is running. Report a contradicted finding
through a scoped FAIL note. To hand off incomplete work, close the claim with its
remaining scope. An ended worker's claim stays with it, but cannot block you from
completing required work. Keep completed items closed. Do not assign verification
roles through notes or status. Initial planning does not make any worker a permanent
coordinator or checker. There is no global plan-closure step.

Before submitting, read the board and address published corrections relevant to your
answer. Check each peer finding you include against the code. Close any claim you still
hold with done. If your item is already done, publish required corrections in a note
rather than opening a claim merely to finish it. A peer still working does not block a
complete answer. Then give your final answer in exactly the format the task requires.
"""

HANDOFF = {
    2: """The first worker creates the initial queue: it reserves
its own scope, then publishes actionable peer work or states the concrete dependency
preventing a split. After that handoff, both can publish, reserve, and claim distinct
work. If the first worker ends before the handoff, the other takes over. Both can
share findings immediately.""",
    4: """The first worker establishes the initial queue
while investigating. The second initially examines entry points, the third shared
components, and the fourth a concrete hypothesis. These are starting directions, not
permanent roles. Useful available investigation takes priority over continuing an
initial survey. Only the first worker creates initial items. Its first handoff reserves
its own scope and publishes independently actionable work, or states the concrete
dependency preventing a split. Do not wait for a complete plan or four initial items.
After that handoff, all workers can publish, reserve, and claim distinct required work.
If the first worker ends before the handoff, the first remaining worker in roster order
takes over. Everyone can share findings immediately.""",
}


def worker_prompt(task, actor, roster, workspace, transport="shell"):
    """The task followed by the board instructions for `actor`. DeLM supports two or four workers.

    `transport` is "shell" when the worker runs `context ...` as a command, or "tool" when it calls the `context`
    tool of the board's MCP server.
    """
    count = len(roster)
    if count not in STARTUPS:
        raise ValueError("the board arm runs two or four workers")
    return task + "\n" + DELM_PROMPT.format(
        workspace=workspace, worker=actor, count=COUNT_WORDS[count], roster=", ".join(roster),
        handoff=HANDOFF[count], startup=STARTUPS[count][roster.index(actor)], board_commands=BOARD_COMMANDS.format(transport=TRANSPORTS[transport]),
        queue_policy=QUEUE_POLICY,
    )
