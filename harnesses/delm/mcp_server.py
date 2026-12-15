#!/usr/bin/env python3
"""The DeLM board as an MCP server, for worker harnesses that call tools rather than shell commands.

One tool, `context`, takes the same command line as the shell command (`read --wait 25`, `reserve --subject ...`)
and runs it with client.py against the shared board. The board comes from the environment: AMR_BOARD_PATH (the
board's SQLite file), AMR_BOARD_ACTOR and AMR_BOARD_ROSTER (comma-separated, in roster order). Without them the
server offers no tools, so a harness that loads it outside a board scan sees nothing.

Speaks MCP over stdio (newline-delimited JSON-RPC 2.0) with only the standard library.
"""

import json
import os
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from delm import client  # noqa: E402

PROTOCOL_VERSION = "2025-06-18"
TOOL = {
    "name": "context",
    "description": ("Run one board command, e.g. `read`, `read --wait 25 --for ID`, "
                    "`reserve --subject TEXT --detail TEXT`, `claim --item ID`, `done --item ID --summary TEXT`, "
                    "`note --type FACT --text TEXT --scope TEXT --basis TEXT`, `publish --items JSON` or "
                    "`status --text TEXT`. Quote arguments as in a shell."),
    "inputSchema": {"type": "object", "properties": {"command": {
        "type": "string", "description": "The board command line, without the leading `context`."}},
        "required": ["command"], "additionalProperties": False},
}


def board():
    path, actor, roster = (os.environ.get(key) for key in ("AMR_BOARD_PATH", "AMR_BOARD_ACTOR", "AMR_BOARD_ROSTER"))
    if not (path and actor and roster):
        return None
    return Path(path), actor, roster.split(",")


def call(arguments):
    setup = board()
    if setup is None:
        return "no board is configured for this session", True
    path, actor, roster = setup
    line = (arguments or {}).get("command", "")
    if line.startswith("context "):
        line = line[len("context "):]
    try:
        argv = shlex.split(line)
    except ValueError as error:
        return f"context: {error}", True
    text, code = client.run(argv, path, actor, roster, path.parent / "records")
    return text, code != 0


def handle(message):
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "delm-board", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [TOOL] if board() else []}
    elif method == "tools/call":
        params = message.get("params") or {}
        if params.get("name") != "context":
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "unknown tool"}}
        text, failed = call(params.get("arguments"))
        result = {"content": [{"type": "text", "text": text}], "isError": failed}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(message) if isinstance(message, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
