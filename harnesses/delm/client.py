"""Board commands, run by an agent through its ordinary shell tool.

Adapted from DeLM's board/context_client.py and the board dispatch in runtime/containers.py (see __init__.py for
the source revision and every change). The adapter runs `context ACTION ...` on the host, against the shared
board file, instead of sending it over HTTP from the worker's container. Localization workers are read-only, so
the file actions (apply, expand, --attach, --only, --id) are not offered.
"""

import argparse
import contextlib
import fcntl
import hashlib
import io
import json
from pathlib import Path

from .protected_board import ProtectedBoard
from .shared_context import BoardError

ACTIONS = ("read", "status", "claim", "reserve", "done", "note", "publish")
WAIT_CAP_SECONDS = 25           # the board's cap on one waiting read
VALIDATION_RETRIES = 20


class ClientError(ValueError):
    """A refused command; nothing was sent to the board."""


class UsageError(Exception):
    """argparse rejected the command line."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"context: {message}")


def board(path, roster):
    return ProtectedBoard(path, roster)


def dispatch(context, actor, p):
    """One board action, as DeLM's board server handles it. Returns (answer, accepted)."""
    try:
        action = p["action"]
        if action == "read":
            answer = context.read(actor, full=p.get("all", False), wait_seconds=p.get("wait") or 0,
                                  target=p.get("for") or None)
        elif action == "status":
            answer = context.status(actor, p["text"])
        elif action == "claim":
            answer = context.claim(actor, p["item"])
        elif action == "reserve":
            answer = context.reserve(actor, p["subject"], p["detail"])
        elif action == "done":
            answer = context.done(actor, p["item"], p["summary"], None, request_id=p.get("request_id"))
        elif action == "note":
            answer = context.note(actor, p["type"], p["text"], p["scope"], p["basis"], None,
                                  request_id=p.get("request_id"))
        elif action == "publish":
            answer = context.publish(actor, p["items"])
        else:
            raise BoardError("unknown action")
        return answer, True
    except (BoardError, KeyError, ValueError) as error:
        return {"error": str(error)}, False


def publication_request_id(payload):
    """A repeated identical publication reuses its ID, as in DeLM's client."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def wake_line(response):
    """One line the model reads first: what ended a waiting read, or that nothing did."""
    if not response.get("updates"):
        return f"No updates after {response.get('waited', 0):.0f} s."
    by = response.get("woke_by")
    if by == "already":
        return "The named entry is already on the board."
    events = response.get("woken") or []
    authors = sorted({e["actor"] for e in events})
    kinds = sorted({e["kind"] for e in events})
    return f"Update from {', '.join(authors) or 'the board'} after {response.get('waited', 0):.0f} s: {', '.join(kinds)}."


def parser():
    result = Parser(prog="context", add_help=False)
    result.add_argument("action", choices=ACTIONS)
    result.add_argument("--all", action="store_true", help="read the full board, including previously seen entries")
    result.add_argument("--wait", type=float, default=0.0, metavar="SECONDS",
                        help=f"read: wait at most {WAIT_CAP_SECONDS} seconds per call")
    result.add_argument("--for", dest="target", default="", metavar="ID",
                        help="read --wait: the item or entry whose update you need")
    result.add_argument("--text", default="")
    result.add_argument("--item", default="")
    result.add_argument("--subject", default="", help="reserve one item by its subject")
    result.add_argument("--detail", default="", help="scope and required outcome of the reserved item")
    result.add_argument("--summary", default="")
    result.add_argument("--type", default="")
    result.add_argument("--scope", default="")
    result.add_argument("--basis", default="")
    result.add_argument("--items", help="open items as a JSON list")
    return result


def execute(args, context, actor):
    if args.items is not None and args.action != "publish":
        raise ClientError("--items goes with publish; reserve uses --subject and --detail")
    if (args.subject or args.detail) and args.action != "reserve":
        raise ClientError("--subject and --detail go with reserve")
    if args.action == "reserve" and args.item:
        raise ClientError("reserve uses --subject and --detail; claim an existing ID with claim --item")
    if args.target and args.action != "read":
        raise ClientError("--for goes with read")
    if args.wait and args.action != "read":
        raise ClientError("--wait goes with read")
    if args.wait < 0 or args.wait > WAIT_CAP_SECONDS:
        raise ClientError(f"--wait takes 1 to {WAIT_CAP_SECONDS} seconds; chain waits for longer")
    if args.action == "read":
        payload = dict(action="read", all=args.all, wait=args.wait)
        if args.target:
            payload["for"] = args.target
        return dispatch(context, actor, payload)
    payload = {k: v for k, v in vars(args).items() if k not in ("wait", "target")}
    if args.items is not None:
        try:
            payload["items"] = json.loads(args.items)
        except ValueError as error:
            raise ClientError(f"--items must be valid JSON: {error}") from None
    if args.action in ("note", "done"):
        payload["request_id"] = publication_request_id(payload)
    return dispatch(context, actor, payload)


def run(argv, path, actor, roster, records):
    """Run one `context` command for `actor`. Returns (output, exit code), as the shell would show them."""
    try:
        args = parser().parse_args(argv)
    except UsageError as error:
        return f"{error}\nactions: {', '.join(ACTIONS)}\n", 2
    if actor not in roster:
        return json.dumps({"error": "unknown agent"}) + "\n", 1
    context = board(path, roster)
    records = Path(records)
    records.mkdir(parents=True, exist_ok=True)
    # Keep corrected payloads in the same retry budget, and serialize concurrent commands while updating it.
    key = json.dumps([args.action, args.item, ""])
    if args.action == "reserve":
        key = json.dumps([args.action, args.subject])
    with (records / f"{actor}-validation-retries.json").open("a+") as state:
        fcntl.flock(state, fcntl.LOCK_EX)
        state.seek(0)
        failures = json.loads(state.read() or "{}")
        count = failures.get(key, 0)
        if count > VALIDATION_RETRIES:
            response, accepted = dict(error="Validation retry limit reached for this command target.",
                                      retries_remaining=0), False
        else:
            validation_error = False
            try:
                response, accepted = execute(args, context, actor)
                validation_error = not accepted and "error" in response
            except ClientError as error:
                response, accepted = dict(error=str(error)), False
                validation_error = True
            if accepted:
                failures.pop(key, None)
            elif validation_error:
                failures[key] = count + 1
                response["retries_remaining"] = VALIDATION_RETRIES - count
            state.seek(0)
            state.truncate()
            state.write(json.dumps(failures))
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        if args.action == "read" and accepted and args.wait:
            print(wake_line(response))
        print(json.dumps(response, ensure_ascii=False, indent=2))
    return output.getvalue(), 0 if accepted else 1


def session(path, actor, roster, state):
    """Record a worker session as running or ended, as DeLM's runner does from its process watcher."""
    board(path, roster).session_state(actor, state)
