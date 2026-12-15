#!/usr/bin/env python3
"""Worker adapter that runs one agent-code worker turn with mini-swe-agent.

Use it with `amr security-scan --completion --worker-command`:

    amr security-scan REPO --completion --task-file TASK --artifacts OUT \\
      --worker-command /path/to/venv/bin/python --worker-arg harnesses/mini_swe_agent/adapter.py \\
      --worker-arg --image --worker-arg vulnerability-localization-benchmark-sandbox

The agent loop runs on the host. Commands run in a read-only, network-free Docker container with the snapshot at
/workspace/repo and the read_file and SourceInventory commands on PATH. `--environment local` runs commands on the
host instead; it is not read-only and exists only for the adapter's tests.

Tested with mini-swe-agent 2.4.6 at commit 04d809c and litellm 1.109.1.
"""

import argparse
import json
import os
import signal
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from common import (REPO_MOUNT, TOOLS_MOUNT, read_spec, reads_from, repository_tools, simple_commands,  # noqa: E402
                    write_result, write_tools)
from delm import client as board_client, prompts as board_prompts  # noqa: E402

# Exceptions after which the turn may succeed if run again.
TRANSIENT = {"RateLimitError", "APIConnectionError", "Timeout", "APITimeoutError", "ServiceUnavailableError",
             "InternalServerError", "BadGatewayError"}
REFUSAL_FINISH = {"content_filter", "refusal"}
# Time kept after the spec's deadline to read the answer, stop the container and report usage.
DEADLINE_MARGIN = 20


class DeadlineReached(Exception):
    """Raised in the agent loop when the spec's deadline passes."""


def on_deadline(signum, frame):
    raise DeadlineReached()


class Recording:
    """An environment wrapper that keeps every (command, output) pair the agent ran.

    With a board, `context ...` commands run here on the host against the shared board, never in the container.
    """

    def __init__(self, inner, board=None):
        self.inner, self.board = inner, board
        # [command, output, ran in the environment]; reads come only from commands that ran there.
        self.commands = []

    def execute(self, action, *args, **kwargs):
        command = action.get("command", "")
        board = self.board_command(command)
        # The submission command raises Submitted from inside execute, so record before the call.
        self.commands.append([command, "", board is None])
        output = board or self.inner.execute(action, *args, **kwargs)
        self.commands[-1][1] = output.get("output", "")
        return output

    def ran(self):
        return [(command, output) for command, output, ran in self.commands if ran]

    def board_command(self, command):
        parts = simple_commands(command)
        if not self.board or not any(os.path.basename(words[0]) == "context" for words, _ in parts):
            return None
        if len(parts) != 1 or parts[0][1]:
            return {"output": "Run each board command on its own: `context ACTION ...`, not combined with other "
                              "commands or pipes.\n", "returncode": 2, "exception_info": ""}
        board = self.board
        text, code = board_client.run(parts[0][0][1:], board["path"], board["actor"], board["roster"],
                                      Path(board["path"]).parent / "records")
        return {"output": text, "returncode": code, "exception_info": ""}

    def __getattr__(self, name):
        return getattr(self.inner, name)


def environment(args, spec, config, tools):
    path = f"{TOOLS_MOUNT}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    if args.environment == "local":
        from minisweagent.environments.local import LocalEnvironment
        return LocalEnvironment(cwd=spec["repo_root"], env={"PATH": f"{tools}:{os.environ['PATH']}"},
                                **config["environment"])
    from minisweagent.environments.docker import DockerEnvironment
    mount = f"{spec['repo_root']}:{REPO_MOUNT}:ro"
    run_args = ["--rm", "--network=none", "--cpus=2", "--memory=4g", "--read-only", "--tmpfs", "/tmp",
                "--user", f"{os.getuid()}:{os.getgid()}", "-v", mount,
                "-v", f"{tools}:{TOOLS_MOUNT}:ro"]
    return DockerEnvironment(image=args.image, cwd=REPO_MOUNT, env={"PATH": path}, run_args=run_args,
                             **config["environment"])


def model(args, spec, config):
    if args.scripted:
        from minisweagent.models.test_models import DeterministicModel, make_output
        steps = json.loads(Path(args.scripted).read_text())
        if isinstance(steps, dict):
            steps = steps[spec["role"]]
        return DeterministicModel(outputs=[make_output("", [{"command": command} for command in step])
                                           for step in steps], cost_per_call=0.0)
    from minisweagent.models import get_model
    settings = {**config["model"], "model_kwargs": json.loads(args.model_kwargs)}
    if args.model_class:
        settings["model_class"] = args.model_class
    if args.model_registry:
        settings["litellm_model_registry"] = str(Path(args.model_registry).resolve())
    return get_model(args.model_prefix + spec["model"], settings)


def usage(messages, calls):
    """Token counts from the litellm responses in the trajectory; input excludes cache reads."""
    counts = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0,
              "requests": calls, "requests_without_usage": calls}
    finish = None
    for message in messages:
        response = message.get("extra", {}).get("response")
        if not isinstance(response, dict):
            continue
        choices = response.get("choices") or [{}]
        finish = choices[0].get("finish_reason") or finish
        reported = response.get("usage")
        if not reported:
            continue
        counts["requests_without_usage"] -= 1
        cached = (reported.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        counts["input_tokens"] += (reported.get("prompt_tokens") or 0) - cached
        counts["cache_read_tokens"] += cached
        counts["output_tokens"] += reported.get("completion_tokens") or 0
    counts["requests_without_usage"] = max(counts["requests_without_usage"], 0)
    return counts, finish


def outcome(exit_status, finish):
    if finish in REFUSAL_FINISH:
        return "refusal", None
    if exit_status == "Submitted":
        return "done", None
    if exit_status in {"LimitsExceeded", "TimeExceeded", "DeadlineReached"}:
        return "max_turns", None
    if exit_status in TRANSIENT:
        return "error", exit_status
    if exit_status in {"RepeatedFormatError", "FormatError"}:
        return "failed", "the model did not follow the tool-call format"
    return "failed", exit_status or "mini-swe-agent stopped without an exit status"


def run(args, spec):
    import yaml
    import minisweagent
    from minisweagent.agents.default import DefaultAgent

    config = yaml.safe_load((HERE / "config.yaml").read_text())
    step_limit = spec["max_turns"] * (spec["continuations"] + 1)
    original = spec["repo_root"]
    with tempfile.TemporaryDirectory(prefix="amr-worker-") as scratch:
        if not repository_tools(spec):
            # The in-process reducer has no tools: mount an empty directory instead of the repository.
            empty = Path(scratch) / "empty"
            empty.mkdir()
            spec = {**spec, "repo_root": str(empty)}
        tools = write_tools(Path(scratch) / "bin", spec.get("inventory"))
        local = args.environment == "local"
        answer = str(Path(scratch) / "answer.json") if local else "/tmp/answer.json"
        board = spec.get("board")
        env = Recording(environment(args, spec, config, tools), board)
        # The worker sees the repository at repo_dir: name it that way in the prompt, and map it back in the answer.
        repo_dir = spec["repo_root"] if local else REPO_MOUNT
        prompt = spec["prompt"].replace(original, repo_dir)
        if board:
            prompt = board_prompts.worker_prompt(prompt, board["actor"], board["roster"], repo_dir)
            board_client.session(board["path"], board["actor"], board["roster"], "running")
        transcript = None
        if args.transcripts:
            Path(args.transcripts).mkdir(parents=True, exist_ok=True)
            transcript = Path(args.transcripts) / f"{spec['role']}-{time.time_ns()}.traj.json"
        agent = DefaultAgent(model(args, spec, config), env, **{**config["agent"], "step_limit": step_limit,
                                                                 "output_path": transcript})
        error = None
        # Stop the loop before the scan kills this process, so usage is reported and the container is removed.
        deadline = spec.get("timeout_seconds")
        if deadline:
            signal.signal(signal.SIGALRM, on_deadline)
            signal.setitimer(signal.ITIMER_REAL, max(deadline - DEADLINE_MARGIN, 1))
        try:
            info = agent.run(prompt, repo_dir=repo_dir, answer_path=answer,
                             inventory=spec.get("inventory") is not None)
        except Exception as exc:
            info, error = {"exit_status": type(exc).__name__}, f"{type(exc).__name__}: {exc}"
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            if board:
                board_client.session(board["path"], board["actor"], board["roster"], "ended")
        text = info.get("submission") or ""
        if info.get("exit_status") != "Submitted":
            try:
                saved = env.inner.execute({"command": f"cat {answer}"})
                text = saved.get("output", "") if saved.get("returncode") == 0 else ""
            except Exception:
                text = ""
        getattr(env.inner, "cleanup", lambda: None)()
        text = text.replace(repo_dir, original)
        counts, finish = usage(agent.messages, agent.n_calls)
        if counts["requests"] == 0 and info.get("exit_status") != "Submitted":
            # Stopped before any call was recorded: the cost is unknown, not zero.
            counts.update(requests=1, requests_without_usage=1)
        status, reason = outcome(info.get("exit_status", ""), finish)
        if info.get("exit_status") == "DeadlineReached":
            reason = f"mini-swe-agent stopped at the {deadline}s deadline"
        commands = [command for command, _, _ in env.commands]
        return {"text": text, "outcome": status, "error": error or reason, "usage": counts,
                "tool_calls": [command.split()[0] if command.split() else "" for command in commands][:128],
                "tool_call_count": len(commands),
                "reads": reads_from(env.ran(), spec["repo_root"]),
                "harness": {"name": "mini-swe-agent", "version": minisweagent.__version__,
                            "model": getattr(agent.model.config, "model_name", None),
                            "environment": args.environment, "image": None if local else args.image,
                            "step_limit": step_limit, "transcript": str(transcript) if transcript else None,
                            "board": "delm" if board else None}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--environment", choices=["docker", "local"], default="docker")
    parser.add_argument("--image", default="vulnerability-localization-benchmark-sandbox")
    parser.add_argument("--model-prefix", default="openai/", help="litellm provider prefix for the spec's model")
    parser.add_argument("--model-class", help="mini-swe-agent model class, e.g. codex_model.CodexResponsesModel")
    parser.add_argument("--model-kwargs", default="{}", help="JSON passed to the model, e.g. api_base")
    parser.add_argument("--model-registry", help="litellm model registry JSON with prices")
    parser.add_argument("--transcripts", help="directory for mini-swe-agent trajectories")
    parser.add_argument("--scripted", help="JSON list of command lists, or an object of them by role, to replay "
                                           "instead of a model (tests only)")
    args = parser.parse_args()
    spec = read_spec()
    # mini-swe-agent and litellm print to stdout; only the worker result may go there.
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
