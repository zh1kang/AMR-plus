"""Shared pieces of the worker adapters: the worker protocol, the commands a sandbox provides and read extraction.

The protocol is defined by the amr binary's external worker. An adapter reads one worker spec as JSON on stdin and
writes one worker result as JSON on stdout. Everything else goes to stderr.
"""

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

PROTOCOL = 1
REPO_MOUNT = "/workspace/repo"
TOOLS_MOUNT = "/workspace/amr"
# Observations longer than this are cut to their head and tail by the mini-swe-agent template.
OBSERVATION_LIMIT = 10_000

READ_FILE = """#!/bin/sh
# read_file PATH [START [END]]: print lines START..END of PATH, numbered like agent-code's FileRead.
if [ $# -lt 1 ] || [ $# -gt 3 ]; then echo "usage: read_file PATH [START [END]]" >&2; exit 2; fi
if [ ! -f "$1" ]; then echo "read_file: no such file: $1" >&2; exit 1; fi
awk -v s="${2:-1}" -v e="${3:-0}" 'NR >= s && (e == 0 || NR <= e) { printf "%d\\t%s\\n", NR, $0 }' "$1"
"""

SOURCE_INVENTORY = """#!/bin/sh
# SourceInventory: list the eligible source files, one repository-relative path per line.
cat "$(dirname "$0")/inventory.txt"
"""


def read_spec(stream=None):
    spec = json.load(stream or sys.stdin)
    if spec.get("protocol") != PROTOCOL:
        raise SystemExit(f"worker spec has protocol {spec.get('protocol')}, this adapter speaks {PROTOCOL}")
    return spec


def write_result(result, stream=None):
    stream = stream or sys.stdout
    json.dump({"protocol": PROTOCOL, **result}, stream)
    stream.write("\n")
    stream.flush()


def workspace_copy(repo_root, scratch):
    """A throwaway copy of the snapshot for a harness that can always run code: an APFS clone on macOS, else a full
    copy."""
    copy = Path(scratch) / "workspace"
    if sys.platform == "darwin" and subprocess.run(["cp", "-cR", str(repo_root), str(copy)],
                                                   capture_output=True).returncode == 0:
        return Path(os.path.realpath(copy))
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(repo_root, copy, symlinks=True)
    return Path(os.path.realpath(copy))


def repository_tools(spec):
    """Whether the role reads the repository. The in-process reducer has no tools, so neither may an adapter's."""
    return bool(spec.get("capabilities"))


def write_tools(directory, inventory):
    """Put read_file, and SourceInventory when the spec has an inventory, in directory."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    scripts = {"read_file": READ_FILE}
    if inventory is not None:
        scripts["SourceInventory"] = SOURCE_INVENTORY
        (directory / "inventory.txt").write_text("".join(f"{path}\n" for path in inventory))
    for name, body in scripts.items():
        path = directory / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return directory


SEPARATORS = {"&&", "||", ";", "&", "|", "(", ")", "\n", ";;"}


def simple_commands(command):
    """Split a shell command into simple commands. Each item is (words, output_is_piped)."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return []
    commands, words = [], []
    for token in tokens + [";"]:
        if token in SEPARATORS:
            if words:
                commands.append((words, token == "|"))
            words = []
        elif not words and "=" in token and not token.startswith("="):
            continue
        else:
            words.append(token)
    return commands


def repo_path(token, repo_root, cwd):
    """The repository-relative path a command argument names, or None if it is not a file in the snapshot."""
    # The CLI may report the resolved path (/private/var/... for /var/... on macOS).
    for prefix in (REPO_MOUNT, str(repo_root), os.path.realpath(repo_root)):
        if token == prefix or token.startswith(prefix + "/"):
            token = token[len(prefix):].lstrip("/")
            break
    else:
        if os.path.isabs(token):
            return None
        token = os.path.join(cwd, token)
    relative = os.path.normpath(token)
    if relative.startswith("..") or os.path.isabs(relative):
        return None
    try:
        # A shell word such as a long quoted answer is not a path; the OS can refuse it (ENAMETOOLONG).
        if not (Path(repo_root) / relative).is_file():
            return None
    except (OSError, ValueError):
        return None
    return relative


def line_count(repo_root, path):
    with open(Path(repo_root) / path, "rb") as stream:
        return sum(1 for _ in stream)


def line_option(words, default):
    """N from head or tail options: -n N, -nN, -N or --lines=N."""
    for index, word in enumerate(words):
        if word == "-n" and index + 1 < len(words) and words[index + 1].lstrip("+").isdigit():
            return int(words[index + 1].lstrip("+"))
        for prefix in ("--lines=", "-n", "-"):
            if word.startswith(prefix) and word[len(prefix):].lstrip("+").isdigit():
                return int(word[len(prefix):].lstrip("+"))
    return default


def sed_range(words):
    """(first, last) of `sed -n 'A,Bp'` or `sed -n 'Ap'`, else None."""
    if "-n" not in words:
        return None
    for word in words[1:]:
        script = word.rstrip("p")
        if word.endswith("p") and script.replace(",", "", 1).isdigit():
            first, _, last = script.partition(",")
            return int(first), int(last or first)
    return None


def reads_from(commands, repo_root, cwd=""):
    """Source reads in a list of (command, output) pairs, as worker-result read records.

    A plain `read_file PATH [START [END]]` is exact. Reads through cat, nl, head, tail, sed, awk or less are
    inferred from the command line, so they are marked exact: false, and their range is None when the command
    line does not determine it.
    """
    reads = []
    for command, output in commands:
        truncated = len(output or "") >= OBSERVATION_LIMIT
        for words, piped in simple_commands(command):
            name = os.path.basename(words[0])
            args = [word for word in words[1:] if not word.startswith("-")]
            if name == "read_file" and args:
                path = repo_path(args[0], repo_root, cwd)
                if path is None:
                    continue
                total = line_count(repo_root, path)
                numbers = [int(arg) for arg in args[1:3] if arg.isdigit()]
                first = numbers[0] if numbers else 1
                last = min(numbers[1] if len(numbers) > 1 else total, total)
                reads.append(read_record(repo_root, path, first, last, truncated, exact=not piped))
                continue
            if name not in {"cat", "nl", "head", "tail", "sed", "awk", "less", "more"}:
                continue
            files = [path for path in (repo_path(arg, repo_root, cwd) for arg in args) if path]
            for path in files:
                total = line_count(repo_root, path)
                if name in {"cat", "nl", "less", "more"}:
                    span = (1, total)
                elif name == "head":
                    span = (1, min(line_option(words, 10), total))
                elif name == "tail":
                    span = (max(total - line_option(words, 10) + 1, 1), total)
                elif name == "sed":
                    span = sed_range(words)
                else:
                    span = None
                if span and span[1] < span[0]:
                    continue
                first, last = span if span else (None, None)
                reads.append(read_record(repo_root, path, first, last, truncated, exact=False))
    return reads


def read_record(repo_root, path, first, last, truncated, exact):
    returned = 0
    if first is not None:
        with open(Path(repo_root) / path, "rb") as stream:
            returned = sum(len(line) for number, line in enumerate(stream, 1) if first <= number <= last)
    return {"path": path, "first_line": first, "last_line": last, "returned_bytes": returned,
            "truncated": truncated, "error": False, "exact": exact}
