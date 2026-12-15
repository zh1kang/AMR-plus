"""Offline checks of the worker adapters: read extraction, the sandbox commands and a mini-swe-agent turn driven by
mini-swe-agent's scripted test model. No network, no Docker and no model.

Run: python3 -m unittest harnesses/test_harnesses.py (from the repository root). The mini-swe-agent tests run only
when minisweagent is importable, for example from a venv with evals/requirements.txt installed.
"""

import argparse
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common import reads_from, simple_commands, workspace_copy, write_tools  # noqa: E402
from delm import client as board_client, prompts as board_prompts  # noqa: E402
import cli_agents  # noqa: E402
from usage_meter import UsageMeter  # noqa: E402

ADAPTER = HERE / "mini_swe_agent" / "adapter.py"
CLI_ADAPTER = HERE / "cli_agents.py"
# CLI output the tests parse. `/REPO` stands for the test repository, `/SCRATCH` for the adapter's scratch directory
# and `/HOME` for the home directory.
# - `*_recorded.jsonl` is real output. `cc_auth_expired_recorded` is the result event of Claude Code 2.1.292 with an
#   expired sign-in. `qwen_board_connection_error_recorded` is Qwen Code 0.28.4 run by the adapter with a board and an
#   unreachable endpoint: it shows the narrowed tool set and the connected board server.
# - `pi_single`, `prime_single`, `qwen_sail` and `cc_haiku` (`_recorded`) are single-agent runs on `fixtures/toy`
#   through `agent security-scan`: Pi 0.73.1, Prime Agent 0.10.7 and Qwen Code 0.28.4 on DeepSeek V4.1 Flash through
#   Sail, and Claude Code 2.1.333 with Claude Haiku 5.5. Streaming update events are removed; `/REPO` is Prime's
#   worker copy.
# - `cc_subagents`, `qwen_subagents` and `prime_subagents` (`_recorded`, with Prime's metering-proxy records in
#   `prime_subagents_recorded.requests.jsonl`) are runs on a two-file repository with a prompt that asked for one
#   subagent per file. `qwen_usage_log_recorded` holds the token fields of Qwen Code's per-request usage log from
#   such a run.
# - `*_synthetic.jsonl` is written from each CLI's documented stream-json format, not recorded.
# Session IDs, timestamps and durations are removed from every recording.
FIXTURES = HERE / "fixtures"
HAS_MINI = importlib.util.find_spec("minisweagent") is not None


class Repo:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "a.py").write_text("".join(f"line {i}\n" for i in range(1, 31)))
        (self.root / "b.py").write_text("one\ntwo\nthree\n")


class ReadExtractionTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.temp.cleanup)

    def reads(self, command, output=""):
        return [(r["path"], r["first_line"], r["last_line"], r["exact"])
                for r in reads_from([(command, output)], self.repo.root)]

    def test_read_file_is_exact_and_clamped_to_the_file(self):
        self.assertEqual(self.reads("read_file src/a.py 5 12"), [("src/a.py", 5, 12, True)])
        self.assertEqual(self.reads("read_file src/a.py 25 99"), [("src/a.py", 25, 30, True)])
        self.assertEqual(self.reads("read_file /workspace/repo/b.py"), [("b.py", 1, 3, True)])

    def test_piped_read_file_is_not_exact(self):
        self.assertEqual(self.reads("read_file src/a.py | grep line"), [("src/a.py", 1, 30, False)])

    def test_shell_reads_are_inferred(self):
        self.assertEqual(self.reads("cat b.py && head -n 5 src/a.py"),
                         [("b.py", 1, 3, False), ("src/a.py", 1, 5, False)])
        self.assertEqual(self.reads("tail -3 src/a.py"), [("src/a.py", 28, 30, False)])
        self.assertEqual(self.reads("sed -n '10,20p' src/a.py"), [("src/a.py", 10, 20, False)])
        self.assertEqual(self.reads("awk '{print}' b.py"), [("b.py", None, None, False)])

    def test_searches_missing_files_and_outside_paths_are_not_reads(self):
        self.assertEqual(self.reads("grep -rn line src"), [])
        self.assertEqual(self.reads("cat missing.py /etc/passwd ../x.py"), [])
        self.assertEqual(self.reads("cat 'unbalanced"), [])

    def test_a_long_shell_word_is_not_a_path(self):
        # Recorded failure: a quoted answer longer than the OS name limit made the path check raise ENAMETOOLONG.
        self.assertEqual(self.reads("echo '" + "x" * 5000 + "' > /tmp/answer.json && cat b.py"),
                         [("b.py", 1, 3, False)])

    def test_long_output_is_marked_truncated(self):
        [read] = reads_from([("read_file src/a.py", "x" * 20_000)], self.repo.root)
        self.assertTrue(read["truncated"])

    def test_simple_commands_split_on_operators(self):
        self.assertEqual(simple_commands("A=1 cat x | wc -l; head y"),
                         [(["cat", "x"], True), (["wc", "-l"], False), (["head", "y"], False)])


class ToolsTest(unittest.TestCase):
    def test_read_file_and_inventory_commands(self):
        repo = Repo()
        self.addCleanup(repo.temp.cleanup)
        tools = write_tools(Path(repo.temp.name) / "bin", ["src/a.py", "b.py"])
        read = subprocess.run([tools / "read_file", "src/a.py", "2", "3"], cwd=repo.root, capture_output=True,
                              text=True, check=True)
        self.assertEqual(read.stdout, "2\tline 2\n3\tline 3\n")
        inventory = subprocess.run([tools / "SourceInventory"], capture_output=True, text=True, check=True)
        self.assertEqual(inventory.stdout, "src/a.py\nb.py\n")
        missing = subprocess.run([tools / "read_file", "nope.py"], cwd=repo.root, capture_output=True, text=True)
        self.assertNotEqual(missing.returncode, 0)
        without = write_tools(Path(repo.temp.name) / "bin2", None)
        self.assertFalse((without / "SourceInventory").exists())


class BoardTest(unittest.TestCase):
    ROSTER = ["agent-1", "agent-2"]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "board" / "context.sqlite"

    def run_board(self, actor, *argv):
        text, code = board_client.run(list(argv), self.path, actor, self.ROSTER, self.path.parent / "records")
        return text, code

    def answer(self, actor, *argv):
        text, code = self.run_board(actor, *argv)
        self.assertEqual(code, 0, text)
        return json.loads(text[text.index("{"):])

    def test_claims_notes_and_completion_follow_delm(self):
        reserved = self.answer("agent-1", "reserve", "--subject", "Parser input", "--detail", "src/parse.py entry")
        self.assertTrue(reserved["won"])
        item = reserved["item"]
        view = self.answer("agent-2", "read")
        self.assertEqual([(i["subject"], i["state"], i["owner"]) for i in view["queue"]],
                         [("Parser input", "claimed", "agent-1")])
        lost = self.answer("agent-2", "claim", "--item", item)
        self.assertFalse(lost["won"])
        self.assertEqual(lost["owner"], "agent-1")
        published = self.answer("agent-2", "publish", "--items",
                                json.dumps([{"subject": "Auth paths", "detail": "src/auth"}]))
        self.assertTrue(published["items"][0]["created"])
        done = self.answer("agent-1", "done", "--item", item, "--summary", "src/parse.py:12 unsafe eval")
        self.assertIn("publication_id", done)
        self.answer("agent-2", "note", "--type", "FACT", "--text", "auth checks tokens", "--scope", "src/auth",
                    "--basis", "src/auth/check.py:4")
        final = self.answer("agent-1", "read", "--all")
        self.assertEqual(sorted((i["subject"], i["state"]) for i in final["queue"]),
                         [("Auth paths", "open"), ("Parser input", "done")])
        self.assertEqual(final["notes"][0]["actor"], "agent-2")

    def test_file_actions_and_bad_commands_are_refused(self):
        for argv in (["apply", "--id", "x"], ["expand", "--id", "x"], ["done", "--attach", "a.py"]):
            text, code = self.run_board("agent-1", *argv)
            self.assertEqual(code, 2, text)
        text, code = self.run_board("agent-1", "read", "--wait", "40")
        self.assertEqual(code, 1)
        self.assertIn("retries_remaining", text)
        text, code = self.run_board("agent-3", "read")
        self.assertEqual(code, 1)

    def test_a_waiting_read_wakes_on_a_peer_publication(self):
        self.answer("agent-2", "read")
        timer = threading.Timer(0.5, self.answer, ("agent-1", "note", "--type", "FAIL", "--text", "no sink",
                                                   "--scope", "src/db", "--basis", "src/db/query.py"))
        timer.start()
        started = time.monotonic()
        text, code = self.run_board("agent-2", "read", "--wait", "10")
        timer.join()
        self.assertEqual(code, 0, text)
        self.assertLess(time.monotonic() - started, 8)
        self.assertTrue(text.startswith("Update from agent-1"), text)

    def test_sessions_and_prompts(self):
        board_client.session(self.path, "agent-1", self.ROSTER, "running")
        board_client.session(self.path, "agent-1", self.ROSTER, "ended")
        view = self.answer("agent-2", "read")
        self.assertEqual(view["sessions"], [{"actor": "agent-1", "state": "ended"},
                                            {"actor": "agent-2", "state": "starting"}])
        two = board_prompts.worker_prompt("TASK", "agent-2", self.ROSTER, "/workspace/repo")
        self.assertTrue(two.startswith("TASK\n"))
        self.assertIn("You are agent-2, one of two agents", two)
        self.assertIn("Explore the entry points", two)
        four = board_prompts.worker_prompt("TASK", "agent-4", [f"agent-{i}" for i in range(1, 5)], "/w")
        self.assertIn("one of four agents", four)
        self.assertIn("concrete hypothesis", four)
        for prompt in (two, four):
            self.assertIn("context ACTION", prompt)
            self.assertNotIn("apply --id", prompt)
            self.assertNotIn("--attach", prompt)
        with self.assertRaises(ValueError):
            board_prompts.worker_prompt("TASK", "agent-1", ["agent-1", "agent-2", "agent-3"], "/w")


class CliDriverTest(unittest.TestCase):
    """Each preset's parser on recorded or documented CLI output, and each command line's read-only flags."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        (self.repo / "b").mkdir(parents=True)
        (self.repo / "a.txt").write_text("alpha\nbeta\ngamma\n")
        (self.repo / "b" / "c.txt").write_text("x\ny\n")

    def output(self, name):
        return (FIXTURES / f"{name}.jsonl").read_text().replace("/REPO", str(self.repo))

    def parse(self, preset, name, returncode=0):
        return cli_agents.DRIVERS[preset](None).parse(self.output(name), returncode, str(self.repo))

    @staticmethod
    def spans(result):
        return [(r["path"], r["first_line"], r["last_line"], r["exact"]) for r in result["reads"]]

    def test_claude_code_reads_usage_and_auth_failure(self):
        result = self.parse("cc", "cc_read_synthetic")
        self.assertEqual(result["outcome"], "done")
        self.assertEqual(json.loads(result["text"]), {"findings": []})
        self.assertEqual(self.spans(result), [("a.txt", 2, 3, True)])
        self.assertEqual(result["tool_calls"], ["Read", "Grep"])
        self.assertEqual(result["usage"]["cache_read_tokens"], 3000)
        self.assertEqual(result["model"], "claude-sonnet-5-5")
        failed = self.parse("cc", "cc_auth_expired_recorded", returncode=1)
        self.assertEqual(failed["outcome"], "error")
        self.assertIn("OAuth session expired", failed["error"])
        self.assertNotIn("text", {k for k, v in failed.items() if v})

    def test_a_denied_tool_does_not_lose_the_worker_s_answer(self):
        # Recorded shape: a worker that tries a tool it was not given gets a `system` event whose message is text.
        denied = json.dumps({"type": "system", "subtype": "permission_denied", "tool_name": "Glob",
                             "message": "Permission to use Glob has been denied."})
        for preset in ("cc", "qwen"):
            stdout = denied + "\n" + self.output(f"{preset}_read_synthetic")
            result = cli_agents.DRIVERS[preset](None).parse(stdout, 0, str(self.repo))
            self.assertEqual(result["outcome"], "done", preset)
            self.assertTrue(result["reads"], preset)

    def test_qwen_documented_format(self):
        qwen = self.parse("qwen", "qwen_read_synthetic")
        self.assertEqual(qwen["outcome"], "done")
        self.assertEqual(self.spans(qwen), [("a.txt", 1, 3, True)])
        self.assertEqual(self.parse("qwen", "qwen_read_synthetic", returncode=55)["outcome"], "max_turns")

    def test_board_and_gateway_wiring(self):
        board = {"path": "/b/context.sqlite", "actor": "agent-2", "roster": ["agent-1", "agent-2"]}
        spec = {"repo_root": str(self.repo), "model": "m1", "capabilities": ["read", "search", "board"]}
        scratch = Path(self.temp.name) / "scratch"
        scratch.mkdir()
        gateway = argparse.Namespace(binary=None, base_url="https://api.sailresearch.com/v1",
                                     api_key_env="SAIL_TEST_KEY")
        board_env = {"AMR_BOARD_PATH": "/b/context.sqlite", "AMR_BOARD_ACTOR": "agent-2",
                     "AMR_BOARD_ROSTER": "agent-1,agent-2"}

        qwen = cli_agents.Qwen(gateway, board)
        argv = qwen.command(spec, "PROMPT", scratch, 5)
        server = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]["board"]
        self.assertEqual((server["env"], server["trust"], server["includeTools"]), (board_env, True, ["context"]))
        self.assertTrue(server["args"][0].endswith("mcp_server.py"))
        self.assertEqual(argv[argv.index("--auth-type") + 1], "openai")
        os.environ["SAIL_TEST_KEY"] = "secret-value"
        self.addCleanup(os.environ.pop, "SAIL_TEST_KEY", None)
        argv = qwen.command(spec, "PROMPT", scratch, 5)
        self.assertNotIn("secret-value", " ".join(argv), "the key must not be on the command line")
        env = qwen.env()
        self.assertEqual((env["OPENAI_API_KEY"], env["OPENAI_BASE_URL"], env["OPENAI_MODEL"]),
                         ("secret-value", "https://api.sailresearch.com/v1", "m1"))
        trust = json.loads(Path(env["QWEN_CODE_TRUSTED_FOLDERS_PATH"]).read_text())
        self.assertEqual(trust, {str(self.repo): "TRUST_FOLDER"})
        self.assertEqual(argv[-1], "Follow the instructions above.", "the prompt goes on stdin")
        self.assertEqual(argv[1], "--bare")

    def test_qwen_recorded_board_run(self):
        result = self.parse("qwen", "qwen_board_connection_error_recorded", returncode=1)
        self.assertEqual(result["outcome"], "failed")
        self.assertIn("Connection error", result["error"])
        init = json.loads(self.output("qwen_board_connection_error_recorded").splitlines()[0])
        self.assertEqual(init["tools"], ["read_file", "grep_search", "glob", "mcp__board__context"])
        self.assertEqual(init["mcp_servers"], [{"name": "board", "status": "connected"}])

    def test_workspace_copy_is_separate(self):
        scratch = Path(self.temp.name) / "copy-scratch"
        scratch.mkdir()
        copy = workspace_copy(self.repo, scratch)
        self.assertEqual((copy / "b" / "c.txt").read_text(), "x\ny\n")
        (copy / "a.txt").write_text("changed\n")
        self.assertEqual((self.repo / "a.txt").read_text(), "alpha\nbeta\ngamma\n")

    def test_commands_are_read_only(self):
        spec = {"repo_root": str(self.repo), "model": "m1", "capabilities": ["read", "search"]}
        args = argparse.Namespace(binary=None, base_url=None, api_key_env="SAIL_API_KEY")
        scratch = Path(self.temp.name) / "scratch"
        scratch.mkdir()
        command = lambda preset: cli_agents.DRIVERS[preset](args).command({**spec, "timeout_seconds": 90}, "P", scratch, 7)
        cc = command("cc")
        self.assertEqual(cc[cc.index("--tools") + 1:cc.index("--tools") + 4], ["Read", "Grep", "Glob"])
        self.assertEqual(cc[cc.index("--permission-mode") + 1], "dontAsk")
        self.assertIn("--max-turns", cc)
        qwen = command("qwen")
        self.assertEqual(qwen[qwen.index("--approval-mode") + 1], "default")
        self.assertEqual({qwen[i + 1] for i, word in enumerate(qwen) if word == "--exclude-tools"},
                         set(cli_agents.Qwen.excluded))
        self.assertNotIn("--yolo", qwen)
        self.assertEqual(qwen[-3:-1], ["--output-format", "stream-json"], "a single-value flag must precede the prompt")
        for preset in ("cc", "qwen"):
            self.assertIn("m1", command(preset), preset)

    def adapter(self, preset, script, spec=None, timeout=60, extra=()):
        fake = Path(self.temp.name) / "fake-cli"
        fake.write_text('#!/bin/sh\n[ "$1" = "--version" ] && { echo "fake 1.0"; exit 0; }\n' + script)
        fake.chmod(0o755)
        spec = {"protocol": 1, "role": "map", "prompt": "Investigate ONE shard.", "repo_root": str(self.repo),
                "model": "m1", "max_turns": 3, "continuations": 2, "read_only": True,
                "capabilities": ["read", "search"], "inventory": None, "timeout_seconds": timeout, **(spec or {})}
        done = subprocess.run([sys.executable, CLI_ADAPTER, "--preset", preset, "--binary", str(fake), *extra],
                              input=json.dumps(spec), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_adapter_runs_the_cli_with_the_prompt_and_inventory(self):
        argv_log = Path(self.temp.name) / "argv"
        output = self.output("cc_read_synthetic").replace("'", "'\\''")
        result = self.adapter("cc", f"printf '%s\\n' \"$@\" > {argv_log}\ncat >> {argv_log}\nprintf '%s' '{output}'\n",
                              {"role": "single", "inventory": ["a.txt", "b/c.txt"],
                               "capabilities": ["read", "search", "list_inventory"]})
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(result["harness"]["name"], "cc")
        self.assertEqual(result["harness"]["step_limit"], 9)
        self.assertEqual(result["harness"]["reads"], "exact")
        prompt = argv_log.read_text()
        self.assertIn("Investigate ONE shard.", prompt)
        self.assertIn("This is a read-only run.", prompt)
        self.assertIn("inventory.txt", prompt)

    def test_adapter_stops_the_cli_at_its_deadline(self):
        started = time.monotonic()
        result = self.adapter("cc", "sleep 30\n", timeout=1)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result["outcome"], "max_turns")
        self.assertIn("deadline", result["error"])

    def test_board_runs_record_sessions_and_use_the_tool_prompt(self):
        board = Path(self.temp.name) / "board" / "context.sqlite"
        spec = {"board": {"path": str(board), "actor": "agent-1", "roster": ["agent-1", "agent-2"]}}
        refused = self.adapter("cc", "exit 0\n", spec)
        self.assertEqual(refused["outcome"], "failed")
        self.assertIn("has no board yet", refused["error"])
        argv_log = Path(self.temp.name) / "argv"
        output = self.output("qwen_read_synthetic").replace("'", "'\\''")
        result = self.adapter("qwen", f"printf '%s\\n' \"$@\" > {argv_log}\ncat >> {argv_log}\nprintf '%s' '{output}'\n", spec,
                              extra=["--base-url", "http://127.0.0.1:9"])
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(result["harness"]["board"], "delm")
        prompt = argv_log.read_text()
        self.assertIn("call the `context` tool", prompt)
        self.assertIn("You are agent-1, one of two agents", prompt)
        view = json.loads(board_client.run(["read"], board, "agent-2", ["agent-1", "agent-2"], board.parent / "r")[0])
        self.assertEqual(view["sessions"], [{"actor": "agent-1", "state": "ended"},
                                            {"actor": "agent-2", "state": "starting"}])


    def test_reducer_gets_no_repository_tools(self):
        spec = {"repo_root": str(self.repo), "model": "m1", "capabilities": [], "timeout_seconds": 90}
        scratch = Path(self.temp.name) / "scratch-r"
        (scratch / "empty").mkdir(parents=True)
        args = argparse.Namespace(binary=None, base_url="https://gateway.test/v1", api_key_env="SAIL_API_KEY")
        drivers = {preset: cli_agents.DRIVERS[preset](args) for preset in ("cc", "qwen")}
        argv = {preset: driver.command(spec, "P", scratch, 7) for preset, driver in drivers.items()}
        cc = argv["cc"]
        self.assertEqual(cc[cc.index("--tools") + 1], "")
        self.assertNotIn("--allowedTools", cc)
        excluded = {argv["qwen"][i + 1] for i, word in enumerate(argv["qwen"]) if word == "--exclude-tools"}
        self.assertTrue({"read_file", "grep_search", "glob"} <= excluded)
        self.assertEqual(drivers["qwen"].workdir(spec, scratch), str(scratch / "empty"))

    def test_user_and_repository_customizations_are_dropped(self):
        spec = {"repo_root": str(self.repo), "model": "m1", "capabilities": ["read", "search"], "timeout_seconds": 9}
        scratch = Path(self.temp.name) / "scratch-i"
        scratch.mkdir()
        args = argparse.Namespace(binary=None, base_url=None, api_key_env="SAIL_API_KEY")
        cc = cli_agents.ClaudeCode(args).command(spec, "P", scratch, 7)
        self.assertIn("--safe-mode", cc)
        self.assertIn("--strict-mcp-config", cc)
        self.assertEqual(cc[cc.index("--setting-sources") + 1], "")
        allowed = cc[cc.index("--allowedTools") + 1:cc.index("--allowedTools") + 3]
        self.assertEqual(allowed, [f"Read(/{self.repo}/**)", f"Read(/{scratch}/**)"], "reads stay in the snapshot")
        self.assertNotIn("P", cc, "the prompt goes on stdin")
        self.assertNotIn("--effort", cc, "no effort unless asked")
        args.effort = "high"
        cc = cli_agents.ClaudeCode(args).command(spec, "P", scratch, 7)
        self.assertEqual(cc[cc.index("--effort") + 1], "high")
        self.assertIn("--safe-mode", cli_agents.Qwen(args).command(spec, "P", scratch, 7))

    def test_read_ranges_come_from_the_tool_result(self):
        (self.repo / "long.txt").write_text("".join(f"line {n}\n" for n in range(1, 5001)))
        shown = "".join(f"{n:>6}\u2192line {n}\n" for n in range(1, 2001))
        read = cli_agents.tool_read("Read", {"file_path": str(self.repo / "long.txt")}, str(self.repo), shown)
        self.assertEqual((read["first_line"], read["last_line"], read["truncated"], read["exact"]), (1, 2000, True, True))
        noted = cli_agents.tool_read("read_file", {"absolute_path": str(self.repo / "long.txt")}, str(self.repo),
                                     "[File content truncated: showing lines 1-2000 of 5000]\nline 1")
        self.assertEqual((noted["last_line"], noted["exact"]), (2000, True))
        unknown = cli_agents.tool_read("Read", {"file_path": str(self.repo / "long.txt")}, str(self.repo))
        self.assertEqual((unknown["last_line"], unknown["exact"]), (5000, False))

    def test_a_stopped_cli_still_reports_what_it_spent(self):
        event = json.dumps({"type": "assistant", "message": {"id": "m1", "content": [],
                                                             "usage": {"input_tokens": 700, "output_tokens": 20}}})
        result = self.adapter("cc", f"cat > /dev/null\nprintf '%s\\n' '{event}'\nsleep 30\n", timeout=2)
        self.assertEqual(result["outcome"], "max_turns")
        self.assertEqual((result["usage"]["input_tokens"], result["usage"]["requests"]), (700, 1))
        silent = self.adapter("cc", "sleep 30\n", timeout=1)
        self.assertEqual((silent["usage"]["requests"], silent["usage"]["requests_without_usage"]), (1, 1))

    def test_long_prompts_go_on_stdin(self):
        log = Path(self.temp.name) / "stdin"
        output = self.output("cc_read_synthetic").replace("'", "'\\''")
        result = self.adapter("cc", f"cat > {log}\nprintf '%s' '{output}'\n",
                              {"prompt": "Investigate ONE shard. " + "x" * 300_000})
        self.assertEqual(result["outcome"], "done", result)
        self.assertGreater(log.stat().st_size, 300_000)
        self.assertEqual(result["harness"]["version"], "fake 1.0")
        self.assertNotIn("transcript", {k for k, v in result["harness"].items() if v})

GATEWAY = "https://api.sailresearch.com/v1"
IS_MAC = sys.platform == "darwin" and shutil.which("sandbox-exec") is not None


def pi_args(preset, **extra):
    return argparse.Namespace(preset=preset, binary="/opt/pi/bin/pi", base_url=GATEWAY, api_key_env="AMR_TEST_KEY",
                              thinking="high", context_window=1_048_576,
                              max_output_tokens=65_536, prime_home=None, transcripts=None, **extra)


class PiFamilyTest(unittest.TestCase):
    """The pi and prime presets (recorded output, command lines, isolation, turn limits), and the other presets'
    recordings from the same toy repository."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        shutil.copytree(FIXTURES / "toy", self.repo)
        self.scratch = Path(os.path.realpath(self.temp.name)) / "scratch"
        (self.scratch / "empty").mkdir(parents=True)
        os.environ["AMR_TEST_KEY"] = "secret-value"
        self.addCleanup(os.environ.pop, "AMR_TEST_KEY", None)

    def output(self, name):
        return (FIXTURES / f"{name}.jsonl").read_text().replace("/REPO", str(self.repo))

    @staticmethod
    def spans(result):
        return [(r["path"], r["first_line"], r["last_line"], r["exact"]) for r in result["reads"]]

    def test_pi_recorded_run(self):
        result = cli_agents.Pi(pi_args("pi")).parse(self.output("pi_single_recorded"), 0, str(self.repo))
        self.assertEqual(result["outcome"], "done")
        self.assertIn('"cwe": "CWE-89"', result["text"])
        self.assertEqual(result["model"], "deepseek-ai/DeepSeek-V4.1-Flash-1017")
        self.assertEqual(result["tool_calls"], ["read"] * 4)
        # The fourth read is the inventory list in the scratch directory, not a repository file.
        self.assertEqual(self.spans(result), [("util.py", 1, 5, True), ("app.py", 1, 23, True),
                                              ("app.py", 1, 20, True)])
        self.assertEqual(result["usage"], {"input_tokens": 1518, "output_tokens": 890, "cache_read_tokens": 7424,
                                           "cache_write_tokens": 0, "requests": 4, "requests_without_usage": 0})

    def test_pi_read_ranges(self):
        (self.repo / "long.txt").write_text("".join(f"line {n}\n" for n in range(1, 3001)))
        path = str(self.repo / "long.txt")
        shown = "".join(f"line {n}\n" for n in range(1, 2001)) + "\n[Showing lines 1-2000 of 3001. Use offset=2001 to continue.]"
        read = cli_agents.pi_read({"path": path}, {"content": [{"type": "text", "text": shown}]}, str(self.repo))
        self.assertEqual((read["first_line"], read["last_line"], read["truncated"], read["exact"]), (1, 2000, True, True))
        limited = "line 10\nline 11\n\n[2989 more lines in file. Use offset=12 to continue.]"
        read = cli_agents.pi_read({"path": "long.txt", "offset": 10, "limit": 2}, limited, str(self.repo))
        self.assertEqual((read["first_line"], read["last_line"], read["exact"]), (10, 11, True))
        wrong = cli_agents.pi_read({"path": "long.txt", "offset": 10, "limit": 2}, "something else", str(self.repo))
        self.assertFalse(wrong["exact"])
        self.assertIsNone(cli_agents.pi_read({"path": "/etc/hosts"}, "x", str(self.repo)))

    def test_pi_outcomes(self):
        pi = cli_agents.Pi(pi_args("pi"))

        def stream(stop, **message):
            message = {"role": "assistant", "content": [{"type": "text", "text": "partial"}], "model": "m1",
                       "usage": {"input": 10, "output": 2, "cacheRead": 0, "cacheWrite": 0}, "stopReason": stop,
                       **message}
            return json.dumps({"type": "message_end", "message": message}) + "\n" + '{"type": "agent_end"}\n'

        self.assertEqual(pi.parse(stream("stop"), 0, str(self.repo))["outcome"], "done")
        failed = pi.parse(stream("error", errorMessage="401 Unauthorized"), 1, str(self.repo))
        self.assertEqual((failed["outcome"], failed["error"]), ("error", "401 Unauthorized"))
        self.assertEqual(pi.parse(stream("length"), 0, str(self.repo))["outcome"], "max_tokens")
        self.assertEqual(pi.parse(stream("aborted"), 1, str(self.repo))["outcome"], "cancelled")
        silent = pi.parse("", 1, str(self.repo))
        self.assertEqual((silent["outcome"], silent["usage"]["requests"]), ("failed", 0))
        pi.limit_marker = str(self.scratch / "turn-limit-reached")
        Path(pi.limit_marker).write_text("32")
        limited = pi.parse(stream("aborted"), 0, str(self.repo))
        self.assertEqual((limited["outcome"], limited["text"]), ("max_turns", "partial"))

    def test_pi_command_line_and_isolation(self):
        pi = cli_agents.Pi(pi_args("pi"))
        spec = {"repo_root": str(self.repo), "model": "m1", "capabilities": ["read", "search"]}
        argv = pi.command(spec, "PROMPT", self.scratch, 30)
        self.assertNotIn("secret-value", " ".join(argv), "the key must not be on the command line")
        self.assertNotIn("PROMPT", argv, "the prompt goes on stdin")
        self.assertTrue({"--no-session", "--offline", "--no-extensions", "--no-skills", "--no-prompt-templates",
                         "--no-themes", "--no-context-files"} <= set(argv))
        self.assertEqual(argv[argv.index("--mode") + 1], "json")
        self.assertEqual(argv[argv.index("--tools") + 1], "read,grep,find,ls")
        self.assertEqual(argv[argv.index("--thinking") + 1], "high")
        self.assertEqual((argv[argv.index("--provider") + 1], argv[argv.index("--model") + 1]), ("amr", "m1"))
        self.assertEqual(Path(argv[argv.index("-e") + 1]), HERE / "pi_turn_limit.js")
        env = pi.env()
        self.assertEqual(Path(env["PI_CODING_AGENT_DIR"]).parent, self.scratch)
        self.assertEqual(Path(env["HOME"]).parent, self.scratch)
        self.assertEqual((env["PI_OFFLINE"], env["PI_TELEMETRY"], env["AMR_PI_STEP_LIMIT"]), ("1", "0", "30"))
        models = json.loads((Path(env["PI_CODING_AGENT_DIR"]) / "models.json").read_text())
        provider = models["providers"]["amr"]
        # On macOS the sandbox has no network, so the endpoint is the loopback proxy in front of the gateway.
        self.addCleanup(pi.cleanup)
        endpoint = pi.meter.base_url if IS_MAC else GATEWAY
        self.assertEqual((provider["baseUrl"], provider["apiKey"], provider["api"]),
                         (endpoint, "AMR_TEST_KEY", "openai-completions"), "the key is named, never written")
        self.assertEqual(provider["models"], [{"id": "m1", "reasoning": True, "input": ["text"],
                                               "contextWindow": 1_048_576, "maxTokens": 65_536}])
        self.assertNotIn("secret-value", json.dumps(models))
        reducer = {**spec, "capabilities": []}
        self.assertIn("--no-tools", pi.command(reducer, "P", self.scratch, 7))
        self.assertEqual(pi.workdir(reducer, self.scratch), str(self.scratch / "empty"))
        os.environ.pop("AMR_TEST_KEY")
        with self.assertRaisesRegex(ValueError, "AMR_TEST_KEY is not set"):
            pi.command(spec, "P", self.scratch, 7)
        with self.assertRaisesRegex(ValueError, "--binary"):
            os.environ["AMR_TEST_KEY"] = "x"
            cli_agents.Pi(argparse.Namespace(**{**vars(pi_args("pi")), "binary": None})).command(spec, "P", self.scratch, 7)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_pi_turn_limit_extension(self):
        marker = self.scratch / "marker"
        script = f"""
const handlers = {{}};
const ext = await import({json.dumps((HERE / "pi_turn_limit.js").as_uri())});
ext.default({{ on: (name, fn) => {{ handlers[name] = fn; }} }});
let aborted = 0;
const ctx = {{ abort: () => {{ aborted += 1; }} }};
const turn = {{ message: {{ content: [{{ type: "toolCall", name: "read" }}] }} }};
const out = [];
for (let i = 0; i < 4; i++) {{
  out.push(await handlers.tool_call({{ toolName: "read" }}, ctx));
  await handlers.turn_end(turn, ctx);
}}
await handlers.turn_end({{ message: {{ content: [{{ type: "text", text: "answer" }}] }} }}, ctx);
console.log(JSON.stringify({{ out, aborted }}));
"""
        env = {**os.environ, "AMR_PI_STEP_LIMIT": "2", "AMR_PI_GRACE_TURNS": "2", "AMR_PI_LIMIT_MARKER": str(marker)}
        done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, env=env,
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual([bool(r and r.get("block")) for r in report["out"]], [False, False, True, True])
        self.assertIn("Turn limit of 2 reached", report["out"][2]["reason"])
        self.assertEqual(report["aborted"], 1)
        self.assertEqual(marker.read_text(), "4")

    def test_prime_recorded_run_and_inferred_reads(self):
        prime = cli_agents.Prime(pi_args("prime"))
        result = prime.parse(self.output("prime_single_recorded"), 0, str(self.repo))
        self.assertEqual(result["outcome"], "done")
        self.assertIn('"cwe": "CWE-89"', result["text"])
        self.assertEqual(result["tool_calls"], ["python_repl", "python_repl"])
        self.assertEqual(result["model"], "deepseek-ai/DeepSeek-V4.1-Flash-1017")
        self.assertEqual(result["usage"], {"input_tokens": 2483, "output_tokens": 817, "cache_read_tokens": 29440,
                                           "cache_write_tokens": 0, "requests": 3, "requests_without_usage": 0})
        # The recorded cells read files through variables, so nothing is inferred from them.
        self.assertEqual(result["reads"], [])
        code = f"src = open('{self.repo}/app.py').read()\nPath(\"util.py\").read_text()\nopen('missing.py')"
        self.assertEqual(self.spans({"reads": prime.tool_read("python_repl", {"code": code}, None, str(self.repo))}),
                         [("app.py", 1, 23, False), ("util.py", 1, 5, False)])

    @unittest.skipUnless(IS_MAC, "the prime preset runs only under macOS sandbox-exec")
    def test_prime_command_line_copy_and_sandbox(self):
        home = Path(self.temp.name) / "prime-home"
        home.mkdir()
        prime = cli_agents.Prime(argparse.Namespace(**{**vars(pi_args("prime")), "prime_home": str(home),
                                                        "binary": "/opt/prime/share/prime-agent"}))
        clone = self.scratch / "workspace"
        clone.mkdir()
        spec = {"repo_root": str(clone), "model": "m1", "capabilities": ["read", "search"]}
        argv = prime.command(spec, "PROMPT", self.scratch, 30)
        self.assertNotIn("secret-value", " ".join(argv))
        self.assertTrue({"-p", "--no-session", "--no-skills", "--no-context-files", "--offline"} <= set(argv))
        self.assertEqual(argv[argv.index("--cwd") + 1], str(clone))
        env = prime.env()
        agent = Path(env["PRIME_AGENT_CODING_AGENT_DIR"])
        self.assertEqual(agent, Path(os.path.realpath(home)) / "runs" / self.scratch.name / "agent")
        self.assertEqual(env["PRIME_AGENT_DAEMON_SOCKET"], str(self.scratch / "daemon.sock"))
        self.assertEqual((env["HOME"], env["PRIME_AGENT_TELEMETRY"]), (os.path.realpath(home), "0"))
        self.assertEqual(env["PRIME_AGENT_KERNEL_VENV"], str(Path(os.path.realpath(home)) / "kernel-venv"))
        self.assertEqual(json.loads((agent / "models.json").read_text())["providers"]["amr"]["apiKey"], "AMR_TEST_KEY")
        wrapped = prime.sandboxed(argv, spec, self.scratch)
        self.assertEqual(wrapped[:2], ["sandbox-exec", "-f"])
        profile = Path(wrapped[2]).read_text()
        writes = profile.split("(deny file-write*)")[1]
        self.assertIn(f'(subpath "{clone}")', writes)
        self.assertIn(f'(subpath "{os.path.realpath(home)}")', writes)
        self.assertNotIn(f'(subpath "{self.repo}")', profile)
        self.assertTrue(prime.identity()["executes_code"])
        self.assertTrue(cli_agents.Prime.needs_copy)
        reducer = {"repo_root": str(self.repo), "model": "m1", "capabilities": []}
        argv = prime.command(reducer, "P", self.scratch, 7)
        self.assertEqual(argv[argv.index("--cwd") + 1], str(self.scratch / "empty"))
        self.assertNotIn(str(self.repo), Path(prime.sandboxed(argv, reducer, self.scratch)[2]).read_text(),
                         "a reducer's sandbox opens neither the snapshot nor a copy")

    def test_prime_stops_at_its_turn_limit(self):
        stop = cli_agents.Prime(pi_args("prime")).stop_at(2)
        tool_turn = json.dumps({"type": "turn_end", "message": {"content": [{"type": "toolCall", "name": "python_repl"}]}})
        text_turn = json.dumps({"type": "turn_end", "message": {"content": [{"type": "text", "text": "x"}]}})
        self.assertEqual([stop(line) for line in (tool_turn, text_turn, '{"type": "turn_start"}', tool_turn)],
                         [False, False, False, True])

    def test_qwen_gateway_usage_excludes_cache_reads(self):
        output = (FIXTURES / "qwen_sail_recorded.jsonl").read_text().replace("/REPO", str(self.repo))
        result = cli_agents.Qwen(pi_args("qwen")).parse(output, 0, str(self.repo))
        self.assertEqual(result["outcome"], "done")
        # Recorded: input_tokens 10226 of which 6656 were cache reads.
        self.assertEqual((result["usage"]["input_tokens"], result["usage"]["cache_read_tokens"]), (3570, 6656))
        self.assertEqual(self.spans(result), [("app.py", 1, 23, True), ("util.py", 1, 5, True)])
        args = argparse.Namespace(binary=None, base_url=GATEWAY, api_key_env="AMR_TEST_KEY")
        qwen = cli_agents.Qwen(args)
        argv = qwen.command({"repo_root": str(self.repo), "model": "m1", "capabilities": ["read", "search"]}, "P",
                            self.scratch, 5)
        self.assertEqual(argv[1], "--safe-mode", "--bare leaves qwen without grep_search and glob")
        self.assertEqual(Path(qwen.env()["HOME"]).parent, self.scratch, "the user's ~/.qwen stays untouched")

    def test_claude_code_haiku_recorded_run(self):
        cc = cli_agents.ClaudeCode(argparse.Namespace(binary=None, effort="high", max_budget_usd=0.05))
        result = cc.parse(self.output("cc_haiku_recorded"), 0, str(self.repo))
        self.assertEqual((result["outcome"], result["model"]), ("done", "claude-haiku-5-5"))
        self.assertIn('"cwe": "CWE-89"', result["text"])
        # Tokens come from modelUsage: the recorded `usage` field reports 6 input tokens for the same run.
        self.assertEqual(result["usage"], {"input_tokens": 1836, "output_tokens": 627, "cache_read_tokens": 15539,
                                           "cache_write_tokens": 3661, "requests": 4, "requests_without_usage": 0})
        self.assertEqual(self.spans(result), [("app.py", 1, 23, True), ("util.py", 1, 5, True)])
        argv = cc.command({"repo_root": str(self.repo), "model": "claude-haiku-5-5", "capabilities": ["read"]}, "P",
                          self.scratch, 30)
        self.assertIn("--no-session-persistence", argv)
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.05")
        capped = json.dumps({"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "num_turns": 9,
                             "result": "", "usage": {"input_tokens": 10, "output_tokens": 5}})
        self.assertEqual(cc.parse(capped, 1, str(self.repo))["outcome"], "max_turns")

    @unittest.skipUnless(IS_MAC, "sandbox-exec is macOS only")
    def test_sandbox_profile_confines_reads_and_writes(self):
        hidden = Path(os.path.realpath(self.temp.name)) / "hidden"
        (hidden / "open").mkdir(parents=True)
        (hidden / "open" / "f").write_text("visible\n")
        (hidden / "labels.json").write_text("secret\n")
        writable_dir = self.scratch / "w"
        writable_dir.mkdir()
        profile = self.scratch / "p.sb"
        (hidden / "open" / "closed" / "own").mkdir(parents=True)
        (hidden / "open" / "closed" / "other").write_text("another run\n")
        (hidden / "open" / "closed" / "own" / "f").write_text("own run\n")
        profile.write_text(cli_agents.sandbox_profile(cli_agents.roots(hidden / "open"), cli_agents.roots(writable_dir),
                                                      closed=cli_agents.roots(hidden / "open" / "closed"),
                                                      reopened=cli_agents.roots(hidden / "open" / "closed" / "own")))
        run = lambda *argv: subprocess.run(["sandbox-exec", "-f", str(profile), *argv], capture_output=True, text=True)
        self.assertEqual(run("cat", str(hidden / "open" / "f")).stdout, "visible\n")
        self.assertNotEqual(run("cat", str(hidden / "labels.json")).returncode, 0)
        self.assertEqual(run("sh", "-c", f"echo x > {writable_dir}/ok").returncode, 0)
        self.assertNotEqual(run("sh", "-c", f"echo x > {hidden}/open/bad").returncode, 0)
        self.assertFalse((hidden / "open" / "bad").exists())
        self.assertNotEqual(run("cat", str(hidden / "open" / "closed" / "other")).returncode, 0)
        self.assertEqual(run("cat", str(hidden / "open" / "closed" / "own" / "f")).stdout, "own run\n")
        for area in ("/private/tmp", str(Path.home())):
            self.assertNotEqual(run("ls", area).returncode, 0, area)

    @unittest.skipUnless(IS_MAC, "sandbox-exec is macOS only")
    def test_sandbox_profile_allows_only_the_loopback_network(self):
        profile = self.scratch / "p.sb"
        profile.write_text(cli_agents.sandbox_profile(cli_agents.roots(self.scratch), cli_agents.roots(self.scratch)))
        server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        curl = lambda url: subprocess.run(["sandbox-exec", "-f", str(profile), "/usr/bin/curl", "-s", "-m", "5", "-o",
                                           "/dev/null", url], capture_output=True, timeout=60).returncode
        # 0 or 22: the loopback server answered. 7: the connection was refused before it left the machine.
        self.assertIn(curl(f"http://127.0.0.1:{server.server_address[1]}/"), (0, 22))
        self.assertEqual(curl("http://192.0.2.1/"), 7)

    def adapter(self, preset, script, extra, spec=None):
        fake = Path(self.temp.name) / "fake-cli"
        fake.write_text('#!/bin/sh\n[ "$1" = "--version" ] && { echo "fake 1.0"; exit 0; }\n'
                        '[ "$1" = "shutdown" ] && exit 0\n' + script)
        fake.chmod(0o755)
        spec = {"protocol": 1, "role": "single", "prompt": f"REPOSITORY ROOT: {self.repo}", "repo_root": str(self.repo),
                "model": "m1", "max_turns": 3, "continuations": 2, "read_only": True, "capabilities": ["read", "search"],
                "inventory": None, "timeout_seconds": 60, **(spec or {})}
        done = subprocess.run([sys.executable, CLI_ADAPTER, "--preset", preset, "--binary", str(fake),
                               "--base-url", GATEWAY, "--api-key-env", "AMR_TEST_KEY", *extra],
                              input=json.dumps(spec), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.stderr = done.stderr
        return json.loads(done.stdout)

    def test_pi_adapter_end_to_end(self):
        # The sandbox lets the CLI write only in its scratch directory, so the fake CLI logs to stderr.
        output = self.output("pi_single_recorded").replace("'", "'\\''")
        result = self.adapter("pi", "printf 'ARG %s\\n' \"$@\" >&2\ncat >&2\n"
                                    f"cat {self.repo}/app.py > /dev/null && echo REPO-READABLE >&2\n"
                                    f"echo x > {self.repo}/new.py || echo REPO-WRITE-DENIED >&2\n"
                                    f"printf '%s' '{output}'\n", [])
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(result["harness"]["name"], "pi")
        self.assertEqual(result["harness"]["version"], "fake 1.0")
        self.assertEqual(result["harness"]["step_limit"], 9)
        self.assertEqual(result["harness"]["tools"], ["read", "grep", "find", "ls"])
        self.assertEqual(len(result["reads"]), 3)
        self.assertIn("REPOSITORY ROOT", self.stderr)
        self.assertIn("This is a read-only run.", self.stderr)
        self.assertIn("ARG --no-extensions", self.stderr)
        self.assertNotIn("secret-value", self.stderr)
        if IS_MAC:
            self.assertIn("REPO-READABLE", self.stderr)
            self.assertIn("REPO-WRITE-DENIED", self.stderr)
            self.assertFalse((self.repo / "new.py").exists())

    @unittest.skipUnless(IS_MAC, "the prime preset runs only under macOS sandbox-exec")
    def test_prime_adapter_runs_on_a_clone_and_maps_paths_back(self):
        home = Path(self.temp.name) / "prime-home"
        home.mkdir()
        # The fake CLI edits its working copy and answers with that copy's absolute path.
        script = ("cat > /dev/null\necho changed > app.py\n"
                  "printf '{\"type\":\"message_end\",\"message\":{\"role\":\"assistant\",\"model\":\"m1\",\"stopReason\":"
                  "\"stop\",\"usage\":{\"input\":5,\"output\":1},\"content\":[{\"type\":\"text\",\"text\":\"%s/app.py\"}]}}\\n"
                  "{\"type\":\"agent_end\"}\\n' \"$PWD\"\n")
        result = self.adapter("prime", script, ["--prime-home", str(home)])
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(Path(result["text"]).resolve(), (self.repo / "app.py").resolve())
        self.assertEqual((self.repo / "app.py").read_text(), (FIXTURES / "toy" / "app.py").read_text())
        self.assertTrue(result["harness"]["executes_code"])
        self.assertEqual((result["usage"]["input_tokens"], result["usage"]["requests"]), (5, 1))


class SubagentTest(unittest.TestCase):
    """Harness-native subagents: cc (Task), qwen (agent) and prime (rlm.spawn) may delegate, read-only for cc and
    qwen, and every subagent request is counted."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        self.scratch = Path(os.path.realpath(self.temp.name)) / "scratch"
        (self.scratch / "empty").mkdir(parents=True)
        os.environ["AMR_TEST_KEY"] = "secret-value"
        self.addCleanup(os.environ.pop, "AMR_TEST_KEY", None)

    def output(self, name):
        return (FIXTURES / f"{name}.jsonl").read_text().replace("/REPO", str(self.repo))

    def test_claude_code_task_tool_is_read_only_and_counted(self):
        cc = cli_agents.ClaudeCode(argparse.Namespace(binary=None, effort="high", max_budget_usd=None))
        spec = {"repo_root": str(self.repo), "model": "claude-haiku-5-5", "capabilities": ["read", "search"]}
        argv = cc.command(spec, "P", self.scratch, 30)
        tools = argv[argv.index("--tools") + 1:argv.index("--allowedTools")]
        self.assertEqual(tools, ["Read", "Grep", "Glob", "Task"], "the session's whole tool pool, subagents included")
        self.assertIn("Task", argv[argv.index("--allowedTools") + 1:])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        reducer = cc.command({**spec, "capabilities": []}, "P", self.scratch, 7)
        self.assertEqual(reducer[reducer.index("--tools") + 1], "")
        saved = os.environ.pop("ANTHROPIC_API_KEY", None)
        self.addCleanup(lambda: saved is not None and os.environ.__setitem__("ANTHROPIC_API_KEY", saved))
        cc.command(spec, "P", self.scratch, 30)
        self.assertIsNone(cc.env(), "a signed-in run keeps the user's own config dir")
        os.environ["ANTHROPIC_API_KEY"] = "secret-value"
        self.addCleanup(os.environ.pop, "ANTHROPIC_API_KEY", None)
        argv = cc.command(spec, "P", self.scratch, 30)
        self.assertEqual(cc.env()["CLAUDE_CONFIG_DIR"], str(self.scratch / "claude-config"))
        self.assertNotIn("secret-value", " ".join(argv))
        # Recorded: two Task subagents (named Agent in the stream) each read one file; modelUsage counts them.
        result = cc.parse(self.output("cc_subagents_recorded"), 0, str(self.repo))
        self.assertEqual(result["outcome"], "done")
        self.assertEqual(result["tool_calls"].count("Agent"), 2)
        subagent_tools = [block["name"] for line in self.output("cc_subagents_recorded").splitlines()
                          for event in [json.loads(line)] if event.get("parent_tool_use_id")
                          and event.get("type") == "assistant"
                          for block in event["message"]["content"] if block.get("type") == "tool_use"]
        self.assertEqual(subagent_tools, ["Read", "Read"])
        self.assertEqual(result["usage"], {"input_tokens": 1900, "output_tokens": 4510, "cache_read_tokens": 51947,
                                           "cache_write_tokens": 17231, "requests": 6, "requests_without_usage": 0})

    def test_qwen_agent_tool_allowed_and_external_delegates_stubbed(self):
        args = argparse.Namespace(binary=None, base_url=GATEWAY, api_key_env="AMR_TEST_KEY")
        qwen = cli_agents.Qwen(args)
        spec = {"repo_root": str(self.repo), "model": "m1", "capabilities": ["read", "search"]}
        argv = qwen.command(spec, "P", self.scratch, 5)
        excluded = {argv[i + 1] for i, word in enumerate(argv) if word == "--exclude-tools"}
        self.assertNotIn("agent", excluded)
        self.assertTrue({"run_shell_command", "edit", "write_file", "web_fetch", "send_message"} <= excluded)
        self.assertEqual(argv[argv.index("--allowed-tools") + 1], "agent")
        self.assertEqual(argv[argv.index("--approval-mode") + 1], "default")
        path = qwen.env()["PATH"].split(os.pathsep)
        for name in ("codex", "claude-agent-acp"):
            stub = Path(path[0]) / name
            self.assertEqual(shutil.which(name, path=os.pathsep.join(path)), str(stub))
            self.assertNotEqual(subprocess.run([str(stub)], capture_output=True).returncode, 0)
        reducer = cli_agents.Qwen(args).command({**spec, "capabilities": []}, "P", self.scratch, 5)
        self.assertIn("agent", {reducer[i + 1] for i, word in enumerate(reducer) if word == "--exclude-tools"})
        self.assertNotIn("--allowed-tools", reducer)

    def test_qwen_usage_comes_from_its_request_log(self):
        log = self.scratch / "qwen-home" / ".qwen" / "usage"
        log.mkdir(parents=True)
        shutil.copy(FIXTURES / "qwen_usage_log_recorded.jsonl", log / "token-usage-2026-12.jsonl")
        # Recorded: 7 requests (3 by the main agent, 4 by two general-purpose subagents); the result event's
        # usage has the same totals but num_turns 3.
        self.assertEqual(cli_agents.request_log(log), {"input_tokens": 52375 - 46848, "output_tokens": 3479,
                                                       "cache_read_tokens": 46848, "cache_write_tokens": 0,
                                                       "requests": 7, "requests_without_usage": 0})
        qwen = cli_agents.Qwen(argparse.Namespace(binary=None))
        qwen.usage_log = log
        result = qwen.parse(self.output("qwen_subagents_recorded"), 0, str(self.repo))
        self.assertEqual((result["outcome"], result["usage"]["requests"]), ("done", 7))
        self.assertEqual(result["tool_calls"].count("agent"), 2)
        self.assertIsNone(cli_agents.request_log(self.scratch / "missing"))

    def test_prime_usage_counts_every_metered_request(self):
        prime = cli_agents.Prime(pi_args("prime"))
        stream_only = prime.parse(self.output("prime_subagents_recorded"), 0, str(self.repo))
        # The main agent's own messages: 5 requests. Its two rlm.spawn sub-agents made 8 more.
        self.assertEqual(stream_only["usage"]["requests"], 5)
        meter = UsageMeter(GATEWAY)
        meter.requests = [json.loads(line) for line in
                          (FIXTURES / "prime_subagents_recorded.requests.jsonl").read_text().splitlines()]
        prime.meter = meter
        result = prime.parse(self.output("prime_subagents_recorded"), 0, str(self.repo))
        self.assertEqual(result["outcome"], "done")
        self.assertEqual(result["usage"], {"input_tokens": 11803, "output_tokens": 3728, "cache_read_tokens": 129024,
                                           "cache_write_tokens": 0, "requests": 13, "requests_without_usage": 0})
        self.assertEqual(meter.totals()[2], ["deepseek-ai/DeepSeek-V4.1-Flash-1017"])
        self.assertGreater(meter.totals()[1], 0, "reasoning tokens")
        self.assertEqual(prime.identity()["subagents"], "rlm.spawn")

    @unittest.skipUnless(IS_MAC, "the prime preset runs only under macOS sandbox-exec")
    def test_prime_models_json_points_at_the_meter(self):
        home = Path(self.temp.name) / "prime-home"
        home.mkdir()
        prime = cli_agents.Prime(argparse.Namespace(**{**vars(pi_args("prime")), "prime_home": str(home),
                                                        "binary": "/opt/prime/share/prime-agent"}))
        clone = self.scratch / "workspace"
        clone.mkdir()
        prime.command({"repo_root": str(clone), "model": "m1", "capabilities": ["read"]}, "P", self.scratch, 5)
        try:
            agent = Path(prime.env()["PRIME_AGENT_CODING_AGENT_DIR"])
            provider = json.loads((agent / "models.json").read_text())["providers"]["amr"]
            self.assertEqual(provider["baseUrl"], prime.meter.base_url)
            self.assertTrue(provider["baseUrl"].startswith("http://127.0.0.1:") and provider["baseUrl"].endswith("/v1"))
            self.assertEqual(provider["apiKey"], "AMR_TEST_KEY")
        finally:
            prime.meter.close()


class UsageMeterTest(unittest.TestCase):
    """The metering proxy against a local fake gateway (loopback only)."""

    def setUp(self):
        seen = self.seen = []

        class Gateway(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers.get("Authorization"), body))
                usage = {"prompt_tokens": 100, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 60},
                         "completion_tokens_details": {"reasoning_tokens": 7}}
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for chunk in ({"model": "m1", "choices": [{"delta": {"content": "hi"}}]},
                                  {"model": "m1", "choices": [], "usage": usage}):
                        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                elif body.get("busy", 0) >= sum(1 for _, _, sent in seen if sent == body):
                    self.send_response(503)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error": "busy"}')
                elif body.get("fail"):
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error": "boom"}')
                else:
                    payload = json.dumps({"model": "m1", "choices": [], "usage": usage}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
        threading.Thread(target=self.gateway.serve_forever, daemon=True).start()
        self.addCleanup(self.gateway.server_close)
        self.addCleanup(self.gateway.shutdown)

    def post(self, url, body):
        request = urllib.request.Request(f"{url}/chat/completions", data=json.dumps(body).encode(), method="POST",
                                         headers={"Authorization": "Bearer k", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                return reply.status, reply.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_requests_pass_through_and_usage_is_recorded(self):
        with UsageMeter(f"http://127.0.0.1:{self.gateway.server_address[1]}/v1") as meter:
            status, text = self.post(meter.base_url, {"model": "m1", "stream": True})
            self.assertEqual(status, 200)
            self.assertIn('"content": "hi"', text)
            self.assertTrue(text.rstrip().endswith("data: [DONE]"))
            self.assertEqual(self.post(meter.base_url, {"model": "m1"})[0], 200)
            self.assertEqual(self.post(meter.base_url, {"model": "m1", "fail": True})[0], 500)
        self.assertEqual([(path, auth) for path, auth, _ in self.seen], [("/v1/chat/completions", "Bearer k")] * 3)
        usage, reasoning, models = meter.totals()
        self.assertEqual(usage, {"input_tokens": 80, "output_tokens": 40, "cache_read_tokens": 120,
                                 "cache_write_tokens": 0, "requests": 3, "requests_without_usage": 1})
        self.assertEqual((reasoning, models), (14, ["m1"]))
        self.assertNotIn("Bearer k", json.dumps(meter.requests), "the key is forwarded, never stored")

    def test_a_busy_reply_is_sent_again(self):
        url = f"http://127.0.0.1:{self.gateway.server_address[1]}/v1"
        with UsageMeter(url, retry_delays=(0, 0)) as meter:
            self.assertEqual(self.post(meter.base_url, {"model": "m1", "busy": 2})[0], 200)
            self.assertEqual(self.post(meter.base_url, {"model": "m2", "busy": 9})[0], 503, "the last reply passes")
        self.assertEqual([r.get("retried") for r in meter.requests], [[503, 503], [503, 503]])
        self.assertEqual([r["status"] for r in meter.requests], [200, 503])
        self.assertEqual(len(self.seen), 6)
        self.assertEqual(meter.totals()[0]["requests_without_usage"], 1)


@unittest.skipUnless(HAS_MINI, "minisweagent is not installed")
class MiniSweAgentTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.temp.cleanup)

    def turn(self, steps, **spec):
        script = Path(self.repo.temp.name) / "steps.json"
        script.write_text(json.dumps(steps))
        spec = {"protocol": 1, "role": "map", "prompt": "Investigate ONE shard.", "repo_root": str(self.repo.root),
                "model": "scripted", "max_turns": 4, "continuations": 0, "read_only": True,
                "capabilities": ["read", "search"], "inventory": None, **spec}
        done = subprocess.run([sys.executable, ADAPTER, "--environment", "local", "--scripted", script],
                              input=json.dumps(spec), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_submitted_turn_returns_answer_reads_and_harness(self):
        answer = '{"findings": [], "dispositions": [{"candidate": 1, "status": "investigated"}]}'
        result = self.turn([["SourceInventory"], ["read_file src/a.py 3 4"], ["cat b.py"],
                            [f"echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && echo '{answer}'"]],
                           role="single", inventory=["src/a.py", "b.py"],
                           capabilities=["read", "search", "list_inventory"])
        self.assertEqual(result["protocol"], 1)
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(json.loads(result["text"]), json.loads(answer))
        self.assertEqual([(r["path"], r["first_line"], r["last_line"], r["exact"]) for r in result["reads"]],
                         [("src/a.py", 3, 4, True), ("b.py", 1, 3, False)])
        self.assertEqual(result["tool_call_count"], 4)
        self.assertEqual(result["tool_calls"][:3], ["SourceInventory", "read_file", "cat"])
        self.assertEqual(result["usage"]["requests"], 4)
        self.assertEqual(result["usage"]["requests_without_usage"], 4)
        self.assertEqual(result["harness"]["name"], "mini-swe-agent")
        self.assertEqual(result["harness"]["step_limit"], 4)

    def test_step_limit_is_a_turn_limit_and_keeps_the_saved_answer(self):
        result = self.turn([["read_file b.py"], ["read_file b.py"], ["read_file b.py"]], max_turns=1,
                           continuations=1)
        self.assertEqual(result["outcome"], "max_turns", result)
        self.assertEqual(result["harness"]["step_limit"], 2)
        self.assertEqual(len(result["reads"]), 2)

    def test_two_workers_coordinate_through_the_board(self):
        board = Path(self.repo.temp.name) / "board" / "context.sqlite"
        roster = ["agent-1", "agent-2"]
        answer = '{"findings": []}'
        submit = [f"echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && echo '{answer}'"]
        scripts = {
            "agent-1": [["context reserve --subject 'b.py' --detail 'review b.py'"], ["sleep 1"],
                        ["context note --type FACT --text 'b.py has no sink' --scope b.py --basis 'b.py:1-3'"],
                        ["context read --all && cat b.py"], submit],
            "agent-2": [["context read"], ["context read --wait 10"], ["read_file b.py"], submit],
        }
        workers = []
        for actor, steps in scripts.items():
            script = Path(self.repo.temp.name) / f"{actor}.json"
            script.write_text(json.dumps(steps))
            spec = {"protocol": 1, "role": "single", "prompt": "Find vulnerabilities.",
                    "repo_root": str(self.repo.root), "model": "scripted", "max_turns": 8, "continuations": 0,
                    "read_only": True, "capabilities": ["read", "search", "list_inventory", "board"],
                    "inventory": ["src/a.py", "b.py"],
                    "board": {"path": str(board), "actor": actor, "roster": roster}}
            log = Path(self.repo.temp.name) / f"{actor}.stderr"
            with log.open("w") as stderr:
                process = subprocess.Popen([sys.executable, ADAPTER, "--environment", "local", "--scripted", script],
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, text=True)
            process.stdin.write(json.dumps(spec))
            process.stdin.close()
            workers.append((process, log))
        results = []
        for process, log in workers:
            with process.stdout:
                out = process.stdout.read()
            process.wait(timeout=120)
            self.assertEqual(process.returncode, 0, log.read_text())
            results.append(json.loads(out))
        for result in results:
            self.assertEqual(result["outcome"], "done", result)
            self.assertEqual(result["harness"]["board"], "delm")
        self.assertEqual([(r["path"], r["exact"]) for r in results[1]["reads"]], [("b.py", True)])
        self.assertEqual(results[0]["reads"], [], "the refused combined command must not run")

        db = sqlite3.connect(board)
        events = [(actor, kind, json.loads(payload)) for actor, kind, payload in
                  db.execute("SELECT actor, kind, payload FROM events ORDER BY sequence")]
        kinds = {(actor, kind) for actor, kind, _ in events}
        self.assertTrue({("agent-1", "item"), ("agent-1", "claim"), ("agent-1", "note"), ("agent-2", "wait")} <= kinds)
        sessions = [(p["actor"], p["state"]) for _, kind, p in events if kind == "session"]
        self.assertEqual(sorted(sessions), sorted([(a, s) for a in roster for s in ("running", "ended")]))
        wait = next(p for actor, kind, p in events if kind == "wait")
        self.assertEqual(wait["woke_by"], "update")

    def test_bad_spec_protocol_is_refused(self):
        done = subprocess.run([sys.executable, ADAPTER, "--environment", "local"], input=json.dumps({"protocol": 9}),
                              capture_output=True, text=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
