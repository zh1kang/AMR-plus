#!/usr/bin/env python3
"""Worker adapter for agent CLIs: Claude Code, Qwen Code, Pi and Prime Agent.

`amr security-scan --harness PRESET` runs this with `--preset PRESET`. Each worker turn becomes one headless run
of the CLI, restricted to reading, in the snapshot directory (Prime Agent, which always can run code, in a sandboxed
copy of it). The CLI runs on the host with its own sign-in or the key variable given, and its own read-only controls
(each driver's docstring says what it enforces). The model is the spec's model, which comes from `amr --model`;
pass a model that the CLI serves.

Tested against the event formats of Claude Code 2.1.292 and 2.1.333, Qwen Code 0.28.4, Pi 0.73.1 and Prime Agent
0.10.7.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common import (line_count, read_record, read_spec, reads_from, repo_path, repository_tools,  # noqa: E402
                    workspace_copy, write_result)
from delm import client as board_client, prompts as board_prompts  # noqa: E402
from usage_meter import UsageMeter  # noqa: E402

BOARD_SERVER = HERE / "delm" / "mcp_server.py"

READ_ONLY = ("This is a read-only run. Do not modify, create or delete files and do not run commands that change "
             "anything. Reply with only the final answer in the format the task requires.")
NO_TOOLS = ("Answer from the input above alone: do not read files, search or run commands. Reply with only the final "
            "answer in the format the task requires.")


def inventory_note(path):
    return (f"\n\nSourceInventory is not available in this harness. The eligible source files are listed one per "
            f"line in {path}; read that file instead.")


def total_tokens(usage):
    return sum(usage.get(key, 0) for key in ("input_tokens", "output_tokens", "cache_read_tokens",
                                              "cache_write_tokens"))


def empty_usage():
    return {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "requests": 0,
            "requests_without_usage": 0}


def events(stdout):
    """JSON objects from NDJSON output; other lines (banners, warnings) are skipped."""
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                yield json.loads(line)
            except ValueError:
                continue


def result_text(content):
    """The text of a tool result: a string, or a list of text blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
    if isinstance(content, dict):
        return result_text(content.get("content") or content.get("output") or content.get("text") or "")
    return ""


SHOWN_RANGE = re.compile(r"(?:showing|show|read) lines (\d+)\s*(?:-|to|through)\s*(\d+)", re.IGNORECASE)
NUMBERED_LINE = re.compile(r"^\s*(\d+)(?:\t|\u2192|\s*\|)", re.MULTILINE)


def returned_range(text):
    """The line range a read tool says it returned: a "showing lines A-B" note, else its numbered lines."""
    shown = SHOWN_RANGE.search(text or "")
    if shown:
        return int(shown.group(1)), int(shown.group(2))
    numbers = [int(number) for number in NUMBERED_LINE.findall(text or "")]
    return (numbers[0], numbers[-1]) if numbers and numbers == list(range(numbers[0], numbers[-1] + 1)) else None


def returned_lines(text):
    """Lines in an unnumbered tool result."""
    return len((text or "").rstrip("\n").splitlines())


def tool_read(name, arguments, repo, output=None, path_keys=("file_path", "absolute_path", "path")):
    """A read record from a read tool call. The range comes from what the tool returned; without that it is the
    requested range (an optional 1-based offset and a line limit), marked inexact, since tools cap long reads."""
    path = next((arguments[key] for key in path_keys if isinstance(arguments.get(key), str)), None)
    path = path and repo_path(path, repo, "")
    if path is None:
        return None
    total = line_count(repo, path)
    first = int(arguments.get("offset") or 1)
    limit = arguments.get("limit")
    returned = returned_range(result_text(output)) if output is not None else None
    if returned:
        first, last = returned[0], min(returned[1], total)
        return read_record(repo, path, first, max(last, first), last < total and not limit, exact=True)
    last = min(first + int(limit) - 1, total) if limit else total
    # An unnumbered result with exactly the requested lines shows the read was not cut short.
    exact = output is not None and returned_lines(result_text(output)) == last - first + 1
    return read_record(repo, path, first, max(last, first), False, exact=exact)


def assistant_usage(messages):
    """Usage summed over assistant messages (one entry per message id), for a run that ended before its result."""
    usage = empty_usage()
    for reported in messages.values():
        usage["requests"] += 1
        if not reported:
            usage["requests_without_usage"] += 1
            continue
        usage["input_tokens"] += reported.get("input_tokens") or 0
        usage["output_tokens"] += reported.get("output_tokens") or 0
        usage["cache_read_tokens"] += reported.get("cache_read_input_tokens") or 0
        usage["cache_write_tokens"] += reported.get("cache_creation_input_tokens") or 0
    return usage


class Driver:
    """One CLI. `command` builds the argv; `parse` turns its output into a worker result.

    `board` is the spec's board in a board scan. Drivers with `supports_board` give the worker the board's MCP server
    (`delm/mcp_server.py`), configured through `board_env`.
    """

    binary = ""
    reads = "exact"
    supports_board = False
    # The prompt goes to the CLI on stdin, not as one (size-limited) argument.
    prompt_on_stdin = False

    def __init__(self, args, board=None):
        self.args = args
        self.board = board

    def board_env(self):
        if not self.board:
            return {}
        return {"AMR_BOARD_PATH": str(self.board["path"]), "AMR_BOARD_ACTOR": self.board["actor"],
                "AMR_BOARD_ROSTER": ",".join(self.board["roster"])}

    def board_server(self):
        """The stdio command for the board's MCP server."""
        return sys.executable, [str(BOARD_SERVER)]

    def command(self, spec, prompt, scratch, step_limit):
        raise NotImplementedError

    def parse(self, stdout, returncode, repo):
        raise NotImplementedError

    def workdir(self, spec, scratch):
        return spec["repo_root"]

    def version(self):
        """The CLI's own version line, for harness.json."""
        try:
            done = subprocess.run([self.args.binary or self.binary, "--version"], capture_output=True, text=True,
                                  timeout=30, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = (done.stdout or done.stderr).strip().splitlines()
        return lines[-1].strip() if done.returncode == 0 and lines else None

    def env(self):
        return {**os.environ, **self.board_env()} if self.board else None

    # Run on a throwaway copy of the snapshot even with read access (a harness that can always execute code).
    needs_copy = False

    def sandboxed(self, argv, spec, scratch):
        """The argv to run, wrapped in an OS sandbox if the driver has one."""
        return argv

    def stop_at(self, step_limit):
        """A callback that sees each output line and returns true to stop the CLI at its turn limit, or None."""
        return None

    def cleanup(self):
        """Stop anything the CLI may have left running."""

    def identity(self):
        """Extra harness.json fields that are the same for every turn of a scan."""
        return {}

    def request_log(self):
        """Per-request usage records to keep beside the transcript, or None."""
        return None


class ClaudeCode(Driver):
    """Claude Code. --safe-mode, --setting-sources "" and --strict-mcp-config drop the user's and the repository's
    CLAUDE.md, hooks, plugins, settings and MCP servers; --no-session-persistence keeps the session out of
    ~/.claude, and with ANTHROPIC_API_KEY set the run uses a scratch CLAUDE_CONFIG_DIR, so its subagent records stay
    out too.
    --tools leaves only the role's tools (Read, Grep, Glob and its subagent tool Task); dontAsk denies anything not
    allowed, and only reads under the snapshot and the scratch directory are allowed (Claude Code's Read rules also
    govern Grep and Glob, and subagents' calls). Token counts come from modelUsage, which covers subagent calls. The
    prompt is read from stdin."""

    binary = "claude"
    prompt_on_stdin = True

    def command(self, spec, prompt, scratch, step_limit):
        if not repository_tools(spec):
            tools, allowed = [], []
        else:
            # Task is Claude Code's own subagent tool. --tools is the session's whole tool pool, so its subagents
            # get no other tools, and the same permission rules govern their calls.
            tools = ["Read", "Grep", "Glob", "Task"]
            allowed = [f"Read(/{root}/**)" for root in (spec["repo_root"], scratch)] + ["Task"]
        argv = [self.args.binary or self.binary, "-p", "--output-format", "stream-json", "--verbose",
                "--safe-mode", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
                "--permission-mode", "dontAsk", "--max-turns", str(step_limit), "--add-dir", str(scratch),
                "--tools", *(tools or [""])]
        if allowed:
            argv += ["--allowedTools", *allowed]
        if spec["model"]:
            argv += ["--model", spec["model"]]
        if getattr(self.args, "effort", None):
            argv += ["--effort", self.args.effort]
        if getattr(self.args, "max_budget_usd", None):
            argv += ["--max-budget-usd", str(self.args.max_budget_usd)]
        # With an API key no stored sign-in is needed, so the run gets its own config dir: Claude Code writes
        # subagent records under it even with --no-session-persistence.
        self.config_dir = Path(scratch) / "claude-config" if os.environ.get("ANTHROPIC_API_KEY") else None
        if self.config_dir:
            self.config_dir.mkdir(exist_ok=True)
        return argv

    def env(self):
        config = getattr(self, "config_dir", None)
        return {**os.environ, "CLAUDE_CONFIG_DIR": str(config)} if config else None

    def parse(self, stdout, returncode, repo):
        usage, text, outcome, error, tools, reads, pending = empty_usage(), "", "failed", None, [], [], {}
        result, messages = None, {}
        for event in events(stdout):
            kind = event.get("type")
            # A `system` event such as `permission_denied` carries its message as text, not as an object.
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            content = message.get("content") or []
            if kind == "assistant":
                messages[message.get("id") or len(messages)] = message.get("usage")
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        tools.append(block.get("name", ""))
                        if block.get("name") == "Read":
                            pending[block.get("id")] = block.get("input") or {}
            elif kind == "user":
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get(
                            "tool_use_id") in pending and not block.get("is_error"):
                        read = tool_read("Read", pending.pop(block["tool_use_id"]), repo, block.get("content"))
                        if read:
                            reads.append(read)
            elif kind == "result":
                result = event
        if result is None:
            return {"outcome": "failed", "error": f"claude exited with {returncode} and no result event",
                    "usage": assistant_usage(messages), "tool_calls": tools, "reads": reads}
        reported = result.get("usage") or {}
        usage.update(input_tokens=reported.get("input_tokens") or 0, output_tokens=reported.get("output_tokens") or 0,
                     cache_read_tokens=reported.get("cache_read_input_tokens") or 0,
                     cache_write_tokens=reported.get("cache_creation_input_tokens") or 0,
                     requests=result.get("num_turns") or 0)
        models = [entry for entry in (result.get("modelUsage") or {}).values()
                  if isinstance(entry, dict) and "inputTokens" in entry]
        if models:
            # modelUsage is what the run is billed for, every model and helper call included; `usage` can leave
            # some of it out (recorded: 6 input tokens in `usage` against 1,836 in modelUsage).
            usage.update(input_tokens=sum(m.get("inputTokens") or 0 for m in models),
                         output_tokens=sum(m.get("outputTokens") or 0 for m in models),
                         cache_read_tokens=sum(m.get("cacheReadInputTokens") or 0 for m in models),
                         cache_write_tokens=sum(m.get("cacheCreationInputTokens") or 0 for m in models))
        usage["requests_without_usage"] = int(usage["requests"] > 0 and total_tokens(usage) == 0)
        text = result.get("result") or ""
        terminal = result.get("terminal_reason") or ""
        if result.get("stop_reason") == "refusal":
            outcome = "refusal"
        elif result.get("subtype") == "error_max_turns" or terminal == "max_turns":
            outcome = "max_turns"
        elif result.get("subtype") == "error_max_budget_usd":
            outcome, error = "max_turns", "claude stopped at its --max-budget-usd cap"
        elif result.get("is_error"):
            outcome, error = ("error" if terminal == "api_error" else "failed"), text or terminal or "claude failed"
            text = ""
        else:
            outcome = "done"
        return {"text": text, "outcome": outcome, "error": error, "usage": usage, "tool_calls": tools,
                "reads": reads, "model": next(iter(result.get("modelUsage") or {}), None)}


class StreamJsonCli(Driver):
    """CLIs whose stream-json output follows Claude Code's shape: Qwen Code."""

    read_tools = {"read_file", "ReadFile", "Read", "read_many_files"}

    def parse(self, stdout, returncode, repo):
        usage, text, error, tools, reads, pending, result = empty_usage(), "", None, [], [], {}, None
        messages = {}
        for event in events(stdout):
            kind = event.get("type")
            # A `system` event such as `permission_denied` carries its message as text, not as an object.
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            content = message.get("content") or []
            if kind == "assistant":
                messages[message.get("id") or len(messages)] = message.get("usage")
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        tools.append(block.get("name", ""))
                        if block.get("name") in self.read_tools:
                            pending[block.get("id")] = (block.get("name"), block.get("input") or {})
            elif kind == "user":
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get(
                            "tool_use_id") in pending and not block.get("is_error"):
                        name, arguments = pending.pop(block["tool_use_id"])
                        read = tool_read(name, arguments, repo, block.get("content"))
                        if read:
                            reads.append(read)
            elif kind == "result":
                result = event
        if result is not None:
            reported = result.get("usage") or {}
            cached = reported.get("cache_read_input_tokens") or reported.get("cached_input_tokens") or 0
            # Qwen Code reports OpenAI-style prompt tokens, which include the cache reads.
            usage.update(input_tokens=max((reported.get("input_tokens") or 0) - cached, 0),
                         output_tokens=reported.get("output_tokens") or 0,
                         cache_read_tokens=cached, cache_write_tokens=reported.get("cache_creation_input_tokens") or 0,
                         requests=result.get("num_turns") or 0)
            usage["requests_without_usage"] = int(usage["requests"] > 0 and total_tokens(usage) == 0)
            text = result.get("result") or ""
        else:
            usage = assistant_usage(messages)
            usage["input_tokens"] = max(usage["input_tokens"] - usage["cache_read_tokens"], 0)
        if returncode == 55:
            return {"outcome": "max_turns", "usage": usage, "tool_calls": tools, "reads": reads, "text": text}
        if result is None or result.get("is_error") or returncode != 0:
            error = ((result or {}).get("result") or ((result or {}).get("error") or {}).get("message")
                     or f"{self.binary} exited with {returncode}")
            return {"outcome": "failed", "error": error, "usage": usage, "tool_calls": tools, "reads": reads}
        return {"text": text, "outcome": "done", "usage": usage, "tool_calls": tools, "reads": reads}


class Qwen(StreamJsonCli):
    """Qwen Code. Every built-in tool except read_file, grep_search, glob and its subagent tool `agent` is excluded
    (shell, edits, web, worktrees, schedules, memory, agent messaging), matching the other presets' read-and-search
    tool set. Exclusions apply to the whole tool registry, so subagents get the same tools. With --base-url, usage
    comes from Qwen's per-request log in the scratch HOME, which counts subagent requests. Qwen's `claude-code` and
    `codex` subagents would delegate to those CLIs with their own sign-in; stub commands of those names in a scratch
    directory at the front of PATH make them fail. Plan mode is not used because
    it does not say whether MCP tools (the board) stay available. The snapshot is marked trusted
    in a per-run trust file (QWEN_CODE_TRUSTED_FOLDERS_PATH), since Qwen connects MCP servers only in trusted folders.
    With --base-url the run uses that OpenAI-compatible endpoint; the key is copied from --api-key-env into the CLI's
    environment, never onto its command line, and HOME is a scratch directory, so the user's ~/.qwen settings,
    memory and chat history are neither read nor written. User and repository customizations are dropped with
    --safe-mode, which also drops MCP servers; a board run uses --bare instead (only explicit flags count, so the
    board's --mcp-config loads), and needs --base-url. Qwen Code 0.28.4's --bare mode has a fixed core tool set
    without grep_search and glob, so a board worker reads with read_file only. read_file stays inside the workspace
    (the snapshot and the scratch directory). The prompt is read from stdin, with a short positional prompt after it.
    """

    binary = "qwen"
    supports_board = True
    prompt_on_stdin = True
    read_tools_kept = ("read_file", "grep_search", "glob")

    def workdir(self, spec, scratch):
        return spec["repo_root"] if repository_tools(spec) else str(Path(scratch) / "empty")
    # Qwen Code 0.28.4's built-in tools other than read_file, grep_search and glob, from its stream-json init event.
    excluded = ("run_shell_command", "edit", "write_file", "notebook_edit", "read_mcp_resource", "zoom_image",
                "cron_list", "cron_create", "cron_delete", "autofix_pr", "web_fetch", "web_search", "list_agents",
                "task_stop", "skill", "search_memory", "manage_memory", "enter_worktree", "exit_worktree",
                "record_artifact", "get_goal", "update_goal", "tool_call", "tool_search", "report_findings",
                "loop_wakeup", "send_message", "todo_write", "save_memory", "exit_plan_mode")
    # Commands Qwen's built-in claude-code and codex subagents run.
    external_delegates = ("claude-agent-acp", "codex")

    def command(self, spec, prompt, scratch, step_limit):
        if self.board and not self.args.base_url:
            raise ValueError("a qwen board needs --base-url: without it the run uses --safe-mode, which drops MCP "
                             "servers")
        tools = repository_tools(spec)
        trust = Path(scratch) / "trustedFolders.json"
        trust.write_text(json.dumps({self.workdir(spec, scratch): "TRUST_FOLDER"}))
        self.extra_env = {"QWEN_CODE_TRUSTED_FOLDERS_PATH": str(trust)}
        # Array flags take every following word, so each is repeated per value and a single-value flag comes last
        # before the prompt.
        if self.args.base_url:
            home = Path(scratch) / "qwen-home"
            home.mkdir(exist_ok=True)
            self.extra_env["HOME"] = str(home)
            self.usage_log = home / ".qwen" / "usage"
        stubs = Path(scratch) / "no-delegates"
        stubs.mkdir(exist_ok=True)
        for name in self.external_delegates:
            stub = stubs / name
            stub.write_text(f"#!/bin/sh\necho '{name} is disabled in this run' >&2\nexit 1\n")
            stub.chmod(0o755)
        self.extra_env["PATH"] = f"{stubs}{os.pathsep}{os.environ.get('PATH', '')}"
        argv = [self.args.binary or self.binary, "--bare" if self.board else "--safe-mode"]
        if tools:
            argv += ["--include-directories", str(scratch)]
        for tool in self.excluded + (() if tools else self.read_tools_kept + ("agent",)):
            argv += ["--exclude-tools", tool]
        if tools:
            # Headless runs deny a tool that needs approval; `agent` does, so it is allowed explicitly.
            argv += ["--allowed-tools", "agent"]
        if self.board:
            command, args = self.board_server()
            server = {"command": command, "args": args, "env": self.board_env(), "trust": True,
                      "includeTools": ["context"]}
            argv += ["--allowed-mcp-server-names", "board", "--mcp-config", json.dumps({"mcpServers": {"board": server}})]
        if self.args.base_url:
            argv += ["--auth-type", "openai"]
            base_url = self.args.base_url
            if self.confined(spec):
                # The sandbox has no network: the endpoint is a loopback proxy, and temporary files stay in scratch.
                self.meter = UsageMeter(base_url).__enter__()
                base_url = self.meter.base_url
                (Path(scratch) / "tmp").mkdir(exist_ok=True)
                self.extra_env["TMPDIR"] = str(Path(scratch) / "tmp")
            self.extra_env.update(OPENAI_BASE_URL=base_url,
                                  OPENAI_API_KEY=os.environ.get(self.args.api_key_env, ""))
            if spec["model"]:
                self.extra_env["OPENAI_MODEL"] = spec["model"]
        if spec["model"]:
            argv += ["--model", spec["model"]]
        return argv + ["--approval-mode", "default", "--max-session-turns", str(step_limit),
                       "--output-format", "stream-json", "Follow the instructions above."]

    def env(self):
        return {**os.environ, **self.board_env(), **getattr(self, "extra_env", {})}

    def confined(self, spec):
        """A run with its own endpoint runs under sandbox-exec: Qwen Code's read tools accept any path, so without it
        they reach the home directory and the temporary areas. A board run needs its MCP server's files."""
        return sys.platform == "darwin" and bool(self.args.base_url) and not self.board

    def sandboxed(self, argv, spec, scratch):
        if not self.confined(spec):
            return argv
        resolved = Path(os.path.realpath(self.args.binary or shutil.which(self.binary) or self.binary))
        install = next((parent.parent for parent in resolved.parents if parent.name == "node_modules"),
                       resolved.parent)
        node = shutil.which("node")
        readable = roots(self.workdir(spec, scratch), scratch, install,
                         *([Path(os.path.realpath(node)).parent.parent] if node else []))
        profile = Path(scratch) / "sandbox.sb"
        profile.write_text(sandbox_profile(readable, roots(scratch)))
        return ["sandbox-exec", "-f", str(profile), *argv]

    def cleanup(self):
        meter = getattr(self, "meter", None)
        if meter:
            meter.close()

    def parse(self, stdout, returncode, repo):
        result = super().parse(stdout, returncode, repo)
        logged = request_log(getattr(self, "usage_log", None))
        if logged:
            result["usage"] = logged
        return result


def request_log(directory):
    """Usage from Qwen Code's per-request log (usage/token-usage-*.jsonl under its HOME), one line per model request
    of the main agent and its subagents. In the run's own scratch HOME it holds only this run. It matches the result
    event's totals and also counts requests made before a run is stopped. None if there is no log."""
    if directory is None or not Path(directory).is_dir():
        return None
    usage = empty_usage()
    for path in sorted(Path(directory).glob("token-usage-*.jsonl")):
        for line in path.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            cached = entry.get("cachedTokens") or 0
            usage["requests"] += 1
            usage["input_tokens"] += max((entry.get("inputTokens") or 0) - cached, 0)
            usage["cache_read_tokens"] += cached
            usage["output_tokens"] += entry.get("outputTokens") or 0
    return usage if usage["requests"] else None


# Areas a sandboxed CLI must not read: every home directory and the shared temporary areas, where other benchmark
# checkouts, other runs' records and result files can sit.
HIDDEN_AREAS = ("/Users", "/private/tmp", "/tmp", "/private/var/folders", "/var/folders", "/private/var/tmp",
                "/Volumes")


def sandbox_profile(read_roots, write_roots, closed=(), reopened=()):
    """A macOS sandbox-exec profile for a model-driven CLI. Reads under HIDDEN_AREAS are denied except under
    `read_roots`; `closed` paths inside those roots are denied again, except under `reopened`. Writes are allowed only
    under `write_roots` and /dev. The network is denied except the loopback interface and local sockets, so the model
    requests must go through a local proxy (usage_meter.py). Later rules take precedence."""
    quote = lambda path: '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'
    paths = lambda group: " ".join(f"(subpath {quote(root)})" for root in group)
    rules = ["(version 1)", "(allow default)",
             f"(deny file-read* {paths(HIDDEN_AREAS)})",
             f"(allow file-read* {paths(read_roots)})"]
    if closed:
        rules.append(f"(deny file-read* {paths(closed)})")
    if reopened:
        rules.append(f"(allow file-read* {paths(reopened)})")
    rules += ["(allow file-read-metadata)",
              "(deny file-write*)",
              f"(allow file-write* {paths(write_roots)} (subpath \"/dev\"))",
              "(deny network*)",
              '(allow network-outbound (remote ip "localhost:*"))',
              '(allow network-inbound (local ip "localhost:*"))',
              '(allow network-bind (local ip "localhost:*"))',
              "(allow network-outbound (remote unix-socket))",
              "(allow network-inbound (local unix-socket))",
              "(allow network-bind (local unix-socket))", ""]
    return "\n".join(rules)


def roots(*paths):
    """Each path and its resolved form, without duplicates."""
    found = []
    for path in paths:
        for form in (str(path), os.path.realpath(path)):
            if form not in found:
                found.append(form)
    return found


PI_PROVIDER = "amr"
SHOWN_LINES = re.compile(r"\n\n\[Showing lines (\d+)-(\d+) of (\d+)[^\]]*\]$")
MORE_LINES = re.compile(r"\n\n\[\d+ more lines in file\. Use offset=\d+ to continue\.\]$")


def pi_read(arguments, output, repo):
    """A read record from Pi's `read` tool. Its result is the file's lines from `offset` (1-based) for `limit` lines,
    with a closing note when it stopped early, so the range is exact when the text matches the file there."""
    path = arguments.get("path") if isinstance(arguments.get("path"), str) else None
    path = path and repo_path(path.lstrip("@"), repo, "")
    if path is None:
        return None
    text = result_text(output)
    first = max(int(arguments.get("offset") or 1), 1)
    shown = SHOWN_LINES.search(text)
    if shown:
        return read_record(repo, path, int(shown.group(1)), int(shown.group(2)), True, exact=True)
    lines = (Path(repo) / path).read_text(errors="replace").split("\n")
    limit = arguments.get("limit")
    end = min(first - 1 + int(limit), len(lines)) if limit else len(lines)
    last = max(min(end, line_count(repo, path)), first)
    exact = MORE_LINES.sub("", text) == "\n".join(lines[first - 1:end])
    return read_record(repo, path, first, last, False, exact=exact)


PYTHON_OPEN = re.compile(r"""(?:open|Path)\(\s*[rbuf]?(['"])([^'"\n]+)\1""")


def python_reads(code, repo):
    """Files a Python cell opens by a literal path (open(...) or Path(...)), as whole-file reads marked inexact: the
    cell's code, not a read tool, decides what it actually read."""
    reads = []
    for match in PYTHON_OPEN.finditer(code or ""):
        path = repo_path(match.group(2), repo, "")
        if path and all(read["path"] != path for read in reads):
            reads.append(read_record(repo, path, 1, line_count(repo, path), False, exact=False))
    return reads


class PiFamily(Driver):
    """CLIs built on Pi's agent core (Pi, Prime Agent): `--mode json -p` prints Pi's session events as JSON lines, the
    model comes from a per-run models.json with one OpenAI-compatible provider whose key is named by an environment
    variable (never written), and every user or repository customization is switched off by flag. The prompt is read
    from stdin."""

    prompt_on_stdin = True
    tool_names = ()

    def __init__(self, args, board=None):
        super().__init__(args, board)
        self.limit_marker, self.meter = None, None

    def proxied(self):
        """The model endpoint as the sandboxed CLI reaches it: a loopback proxy, since the sandbox has no network."""
        self.meter = UsageMeter(self.args.base_url).__enter__()
        return self.meter.base_url

    def cleanup(self):
        if self.meter:
            self.meter.close()

    def model_config(self, model, base_url=None):
        if not getattr(self.args, "base_url", None):
            raise ValueError(f"the {self.name} preset needs --base-url (an OpenAI-compatible endpoint)")
        if not os.environ.get(self.args.api_key_env):
            raise ValueError(f"{self.args.api_key_env} is not set; the {self.name} preset reads its key there")
        # Chat Completions as agent-code sends it to the same endpoint: system role, max_tokens, no store field.
        compat = {"supportsDeveloperRole": False, "supportsStore": False, "maxTokensField": "max_tokens"}
        entry = {"id": model, "reasoning": True, "input": ["text"], "contextWindow": self.args.context_window,
                 "maxTokens": self.args.max_output_tokens}
        return {"providers": {PI_PROVIDER: {"baseUrl": base_url or self.args.base_url, "api": "openai-completions",
                                            "apiKey": self.args.api_key_env, "compat": compat, "models": [entry]}}}

    def write_agent_dir(self, directory, model, base_url=None):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "models.json").write_text(json.dumps(self.model_config(model, base_url), indent=1))
        (directory / "settings.json").write_text("{}\n")
        return directory

    def require_binary(self):
        if not self.args.binary:
            raise ValueError(f"the {self.name} preset needs --binary: the user's own `{self.binary}` on PATH "
                             "may be another version with its own configuration")

    def model_flags(self, spec):
        self.require_binary()
        return ["--provider", PI_PROVIDER, "--model", spec["model"], "--thinking", self.args.thinking]

    def version(self):
        try:
            done = subprocess.run([self.args.binary, "--version"], capture_output=True, text=True, timeout=60,
                                  stdin=subprocess.DEVNULL, env=self.env())
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = (done.stdout or done.stderr).strip().splitlines()
        return lines[-1].strip() if done.returncode == 0 and lines else None

    def tool_read(self, name, arguments, output, repo):
        return None

    def parse(self, stdout, returncode, repo):
        usage, tools, reads, pending = empty_usage(), [], [], {}
        last, model, ended = None, None, False
        for event in events(stdout):
            kind = event.get("type")
            if kind == "message_end" and (event.get("message") or {}).get("role") == "assistant":
                last = event["message"]
                model = last.get("model") or model
                usage["requests"] += 1
                reported = last.get("usage")
                if not reported:
                    usage["requests_without_usage"] += 1
                else:
                    # Pi's input already excludes cache reads and writes.
                    usage["input_tokens"] += reported.get("input") or 0
                    usage["output_tokens"] += reported.get("output") or 0
                    usage["cache_read_tokens"] += reported.get("cacheRead") or 0
                    usage["cache_write_tokens"] += reported.get("cacheWrite") or 0
                for block in last.get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "toolCall":
                        tools.append(block.get("name", ""))
            elif kind == "tool_execution_start":
                pending[event.get("toolCallId")] = (event.get("toolName"), event.get("args") or {})
            elif kind == "tool_execution_end":
                name, arguments = pending.pop(event.get("toolCallId"), (event.get("toolName"), {}))
                if not event.get("isError"):
                    for read in self.tool_read(name, arguments, event.get("result"), repo) or []:
                        reads.append(read)
            elif kind == "agent_end":
                ended = True
        result = {"usage": usage, "tool_calls": tools, "reads": reads, "model": model}
        text = "\n".join(block.get("text", "") for block in (last or {}).get("content") or []
                         if isinstance(block, dict) and block.get("type") == "text").strip()
        if self.limit_marker and Path(self.limit_marker).exists():
            return {**result, "outcome": "max_turns", "error": f"{self.name} kept calling tools after its turn "
                                                                 "limit", "text": text}
        if last is None:
            return {**result, "outcome": "failed",
                    "error": f"{self.name} exited with {returncode} and no model response"}
        stop = last.get("stopReason")
        if stop == "stop" and ended and returncode == 0:
            return {**result, "outcome": "done", "text": text}
        if stop == "length":
            return {**result, "outcome": "max_tokens", "error": "the model reached its output limit", "text": text}
        if stop == "error":
            return {**result, "outcome": "error", "error": last.get("errorMessage") or "model request failed"}
        if stop == "aborted":
            return {**result, "outcome": "cancelled", "error": last.get("errorMessage") or "aborted"}
        return {**result, "outcome": "failed",
                "error": f"{self.name} exited with {returncode} after a {stop} response"}


class Pi(PiFamily):
    """Pi (`pi --mode json -p`). Tools are only read, grep, find and ls (none for a reducer); extensions, skills,
    prompt templates, themes, context files (AGENTS.md, CLAUDE.md) and sessions are off, and `--offline` stops
    startup network calls and package installs. PI_CODING_AGENT_DIR and HOME point into the run's scratch directory,
    so neither the user's ~/.pi nor a repository's .pi settings packages load. Pi has no turn limit: the
    pi_turn_limit.js extension refuses tools after the step limit and asks for the answer, and stops a worker that
    keeps calling tools. On macOS it runs under sandbox-exec: no reads in the home directory except the snapshot,
    the scratch directory and Pi's install, and no writes outside the scratch directory."""

    name = binary = "pi"
    reads = "exact"
    tools_kept = "read,grep,find,ls"
    extension = HERE / "pi_turn_limit.js"

    def __init__(self, args, board=None):
        super().__init__(args, board)
        self.run_env = {}

    def workdir(self, spec, scratch):
        return spec["repo_root"] if repository_tools(spec) else str(Path(scratch) / "empty")

    def command(self, spec, prompt, scratch, step_limit):
        scratch = Path(scratch)
        self.model_config(spec["model"])
        agent = self.write_agent_dir(scratch / "pi-agent", spec["model"],
                                     self.proxied() if sys.platform == "darwin" else None)
        (scratch / "home").mkdir(exist_ok=True)
        (scratch / "tmp").mkdir(exist_ok=True)
        self.limit_marker = str(scratch / "turn-limit-reached")
        self.run_env = {"PI_CODING_AGENT_DIR": str(agent), "HOME": str(scratch / "home"),
                        "TMPDIR": str(scratch / "tmp"),
                        "PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1", "PI_TELEMETRY": "0",
                        "AMR_PI_STEP_LIMIT": str(step_limit), "AMR_PI_LIMIT_MARKER": self.limit_marker}
        argv = [self.args.binary, "--mode", "json", "-p", "--no-session", "--offline", *self.model_flags(spec),
                "--no-extensions", "--no-skills", "--no-prompt-templates", "--no-themes", "--no-context-files",
                "-e", str(self.extension)]
        return argv + (["--tools", self.tools_kept] if repository_tools(spec) else ["--no-tools"])

    def env(self):
        return {**os.environ, **self.run_env}

    def install_root(self):
        """Pi's package tree: the node_modules directory that holds the resolved CLI script."""
        resolved = Path(os.path.realpath(self.args.binary))
        for parent in resolved.parents:
            if parent.name == "node_modules":
                return parent.parent
        return resolved.parent

    def sandboxed(self, argv, spec, scratch):
        if sys.platform != "darwin":
            return argv
        node = shutil.which("node")
        readable = roots(*([spec["repo_root"]] if repository_tools(spec) else []), scratch, self.install_root(), HERE,
                         *([Path(os.path.realpath(node)).parent.parent] if node else []))
        profile = Path(scratch) / "sandbox.sb"
        profile.write_text(sandbox_profile(readable, roots(scratch)))
        return ["sandbox-exec", "-f", str(profile), *argv]

    def tool_read(self, name, arguments, output, repo):
        read = pi_read(arguments, output, repo) if name == "read" else None
        return [read] if read else []

    def identity(self):
        return {"tools": self.tools_kept.split(","), "thinking": self.args.thinking,
                "turn_limit_extension_sha256": hashlib.sha256(self.extension.read_bytes()).hexdigest(),
                "sandbox": "sandbox-exec" if sys.platform == "darwin" else None}


class Prime(PiFamily):
    """Prime Agent (`prime-agent -p --mode json`), upstream. Its only model tool is a persistent Python REPL that also
    runs shell commands, and it has no read-only mode, so every worker runs on its own APFS clone of the snapshot
    (paths in the answer are mapped back) and, on macOS, inside sandbox-exec: no writes outside the clone, the
    scratch directory and the isolated Prime home, no reads in the home directory outside those and the install,
    network allowed for the model. Sessions, skills and context files are off; the agent dir (models.json, settings,
    harness memory) and the daemon socket are per run, HOME and the kernel venv are the isolated install's, and
    telemetry is off. Prime has no turn limit flag outside autonomous mode, so the adapter stops it after the step
    limit's worth of the main agent's tool turns. Reads are inferred from literal paths in Python cells.

    The REPL can start sub-agents (`rlm.spawn`); they are allowed, run in the same sandbox and use the same model.
    Their usage is in neither Prime's JSON output nor its session file, so the model requests go through a local
    metering proxy (usage_meter.py) and the usage reported is the proxy's count of every request, sub-agents
    included."""

    name, binary = "prime", "prime-agent"
    reads = "inferred"
    needs_copy = True

    def __init__(self, args, board=None):
        super().__init__(args, board)
        self.run_env, self.run_dir = {}, None

    def workdir(self, spec, scratch):
        return spec["repo_root"] if repository_tools(spec) else str(Path(scratch) / "empty")

    def home(self):
        if not getattr(self.args, "prime_home", None):
            raise ValueError("the prime preset needs --prime-home (the isolated HOME of the Prime install)")
        return Path(os.path.realpath(self.args.prime_home))

    def command(self, spec, prompt, scratch, step_limit):
        if sys.platform != "darwin":
            raise ValueError("the prime preset runs only on macOS, where sandbox-exec confines its code execution")
        home, scratch = self.home(), Path(scratch)
        self.run_dir = home / "runs" / scratch.name
        self.model_config(spec["model"])
        agent = self.write_agent_dir(self.run_dir / "agent", spec["model"], self.proxied())
        (scratch / "tmp").mkdir(exist_ok=True)
        self.run_env = {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local/share"),
                        "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
                        "PRIME_AGENT_CODING_AGENT_DIR": str(agent),
                        "PRIME_AGENT_KERNEL_VENV": str(home / "kernel-venv"),
                        "PRIME_AGENT_UV_BIN_DIR": str(home / ".local/bin"),
                        "PRIME_AGENT_DAEMON_SOCKET": str(scratch / "daemon.sock"), "PRIME_AGENT_TELEMETRY": "0",
                        "TMPDIR": str(scratch / "tmp"), "PATH": f"{home / '.local/bin'}:{os.environ.get('PATH', '')}"}
        argv = [self.args.binary, "-p", "--mode", "json", "--no-session", "--no-skills", "--no-context-files",
                "--no-prompt-templates", "--no-themes", "--offline", *self.model_flags(spec)]
        if repository_tools(spec):
            return argv + ["--cwd", spec["repo_root"]]
        # A reducer gets no repository: it runs in an empty directory and is told not to use tools.
        return argv + ["--cwd", str(scratch / "empty")]

    def env(self):
        return {**os.environ, **self.run_env}

    def sandboxed(self, argv, spec, scratch):
        install = Path(os.path.realpath(self.args.binary)).parent
        home = self.home()
        profile = Path(scratch) / "sandbox.sb"
        # The repository root is the worker's clone; a reducer's spec still names the snapshot, which stays closed.
        clone = [spec["repo_root"]] if repository_tools(spec) else []
        # Other runs' agent directories sit under the same home and stay closed.
        profile.write_text(sandbox_profile(roots(*clone, scratch, home, install, HERE), roots(*clone, scratch, home),
                                           closed=roots(home / "runs"), reopened=roots(self.run_dir)))
        return ["sandbox-exec", "-f", str(profile), *argv]

    def stop_at(self, step_limit):
        turns = [0]

        def stop(line):
            if '"turn_end"' not in line:
                return False
            try:
                event = json.loads(line)
            except ValueError:
                return False
            content = (event.get("message") or {}).get("content") or []
            if event.get("type") == "turn_end" and any(isinstance(b, dict) and b.get("type") == "toolCall"
                                                       for b in content):
                turns[0] += 1
            return turns[0] >= step_limit

        return stop

    def cleanup(self):
        """Stop the run's daemon and any worker or kernel process still tied to its agent dir."""
        if not self.run_env:
            return
        try:
            subprocess.run([self.args.binary, "shutdown", "--force", "--json"], env=self.env(), timeout=60,
                           capture_output=True, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass
        for token in (str(self.run_dir), self.run_env["PRIME_AGENT_DAEMON_SOCKET"]):
            subprocess.run(["pkill", "-KILL", "-f", token], capture_output=True)
        super().cleanup()

    def parse(self, stdout, returncode, repo):
        result = super().parse(stdout, returncode, repo)
        if self.meter and self.meter.requests:
            result["usage"] = self.meter.totals()[0]
        return result

    def request_log(self):
        """The metered requests, one JSON object per line, for the transcript directory."""
        if not self.meter:
            return None
        return "".join(json.dumps(record) + "\n" for record in self.meter.requests)

    def tool_read(self, name, arguments, output, repo):
        if name == "python_repl":
            return python_reads(arguments.get("code"), repo)
        if name in {"bash", "shell"}:
            return reads_from([(arguments.get("command") or "", result_text(output))], repo)
        return []

    def identity(self):
        return {"executes_code": True, "copy": "apfs-clone", "thinking": self.args.thinking,
                "sandbox": "sandbox-exec", "subagents": "rlm.spawn", "usage_source": "metering proxy"}


DRIVERS = {"cc": ClaudeCode, "qwen": Qwen, "pi": Pi, "prime": Prime}


def stop_group(process):
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def run_cli(argv, cwd, timeout, env=None, prompt=None, stop=None):
    """Run the CLI in its own process group, with the prompt on stdin if given, and stop the whole group at the
    deadline. `stop`, if given, sees each output line as it arrives; when it returns true the group is stopped too.
    Returns (stdout, returncode, timed_out, stopped)."""
    process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL if prompt is None else subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=sys.stderr, text=True, start_new_session=True, env=env)
    if stop is None:
        try:
            stdout, _ = process.communicate(prompt, timeout=timeout)
            return stdout, process.returncode, False, False
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                stdout, _ = process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                stdout, _ = process.communicate()
            return stdout, process.returncode, True, False
    lines, stopped = [], threading.Event()

    def read():
        for line in process.stdout:
            lines.append(line)
            if not stopped.is_set() and stop(line):
                stopped.set()
                stop_group(process)

    def write():
        try:
            process.stdin.write(prompt)
            process.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    if prompt is not None:
        threading.Thread(target=write, daemon=True).start()
    reader.join(timeout)
    timed_out = reader.is_alive() and not stopped.is_set()
    if reader.is_alive():
        stop_group(process)
        reader.join(10)
    process.wait()
    return "".join(lines), process.returncode, timed_out, stopped.is_set()


def run(args, spec):
    board = spec.get("board")
    driver = DRIVERS[args.preset](args, board)
    if board and not driver.supports_board:
        return {"outcome": "failed", "error": f"the {args.preset} preset has no board yet; use qwen or "
                                               "mini-swe-agent for --board-agents"}
    step_limit = spec["max_turns"] * (spec["continuations"] + 1)
    original = spec["repo_root"]
    with tempfile.TemporaryDirectory(prefix="amr-cli-") as scratch:
        # Resolved, so paths the CLI reports (/private/var/... on macOS) match the ones given to it.
        scratch = os.path.realpath(scratch)
        (Path(scratch) / "empty").mkdir()
        if driver.needs_copy and repository_tools(spec):
            spec = {**spec, "repo_root": str(workspace_copy(original, scratch))}
        prompt = spec["prompt"].replace(original, spec["repo_root"])
        if spec.get("inventory") is not None:
            listing = Path(scratch) / "inventory.txt"
            listing.write_text("".join(f"{path}\n" for path in spec["inventory"]))
            prompt += inventory_note(listing)
        if board:
            prompt = board_prompts.worker_prompt(prompt, board["actor"], board["roster"], spec["repo_root"], "tool")
        if not repository_tools(spec):
            prompt += "\n\n" + NO_TOOLS
        else:
            prompt += "\n\n" + READ_ONLY
        cwd = driver.workdir(spec, scratch)
        argv = driver.command(spec, prompt, scratch, step_limit)
        version = driver.version()
        timeout = max(spec.get("timeout_seconds") or 0, 1)
        if board:
            board_client.session(board["path"], board["actor"], board["roster"], "running")
        try:
            stdout, returncode, timed_out, stopped = run_cli(
                driver.sandboxed(argv, spec, scratch), cwd, timeout, driver.env(),
                prompt if driver.prompt_on_stdin else None, driver.stop_at(step_limit))
        finally:
            driver.cleanup()
            if board:
                board_client.session(board["path"], board["actor"], board["roster"], "ended")
        if args.transcripts:
            Path(args.transcripts).mkdir(parents=True, exist_ok=True)
            transcript = Path(args.transcripts) / f"{args.preset}-{spec['role']}-{os.getpid()}.jsonl"
            transcript.write_text(stdout)
            requests = driver.request_log()
            if requests is not None:
                transcript.with_suffix(".requests.jsonl").write_text(requests)
        else:
            transcript = None
        result = driver.parse(stdout, returncode, spec["repo_root"])
        if result.get("text"):
            for root in (spec["repo_root"], os.path.realpath(spec["repo_root"])):
                result["text"] = result["text"].replace(root, original)
        if timed_out:
            result.update(outcome="max_turns", error=f"{args.preset} stopped at the {timeout}s deadline")
        elif stopped:
            result.update(outcome="max_turns", error=f"{args.preset} stopped at its {step_limit}-turn limit")
    commands = result.pop("tool_calls", []) or []
    result.setdefault("usage", empty_usage())
    if result["usage"].get("requests", 0) == 0:
        # The CLI ran but reported no usage (it stopped early or failed): its cost is unknown, not zero.
        result["usage"].update(requests=1, requests_without_usage=1)
    result.setdefault("reads", [])
    result["tool_calls"] = commands[:128]
    result["tool_call_count"] = len(commands)
    result["harness"] = {"name": args.preset, "binary": argv[0], "version": version,
                         "model": result.pop("model", None) or spec["model"],
                         "step_limit": step_limit, "reads": driver.reads,
                         "transcript": str(transcript) if transcript else None, "board": "delm" if board else None,
                         **driver.identity()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", choices=sorted(DRIVERS), required=True)
    parser.add_argument("--binary", help="path of the CLI, if it is not on PATH under its usual name")
    parser.add_argument("--transcripts", help="directory for the CLI's raw output")
    parser.add_argument("--base-url", help="qwen, pi, prime: an OpenAI-compatible endpoint, "
                                           "e.g. https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY", help="qwen, pi, prime: variable holding the "
                                                                      "--base-url key")
    parser.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"),
                        help="cc: reasoning effort. Without it `claude -p` answers without thinking.")
    parser.add_argument("--max-budget-usd", type=float, help="cc: Claude Code's own spending cap for one worker run")
    parser.add_argument("--thinking", default="high", help="pi, prime: thinking level (sent as reasoning_effort)")
    parser.add_argument("--context-window", type=int, default=1_048_576, help="pi, prime: the model's context window")
    parser.add_argument("--max-output-tokens", type=int, default=65_536, help="pi, prime: output cap per request")
    parser.add_argument("--prime-home", help="prime: the isolated HOME of the Prime Agent install (kernel venv, uv); "
                                             "each run's agent dir goes under its runs/")
    args = parser.parse_args()
    spec = read_spec()
    result_stream, sys.stdout = sys.stdout, sys.stderr
    try:
        result = run(args, spec)
    except Exception as exc:
        # The worker may have spent tokens before the error: report an unknown cost, not zero.
        result = {"outcome": "failed", "error": f"{type(exc).__name__}: {exc}",
                  "usage": {"requests": 1, "requests_without_usage": 1}}
    write_result(result, result_stream)


if __name__ == "__main__":
    main()
