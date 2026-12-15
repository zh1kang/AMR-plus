#!/usr/bin/env python3
"""Run a single mini-swe-agent on a frozen VLoc sample, writing records that summarize.py reads.

Scans have no budget; cost is recorded so recall can be computed against spend afterwards. --ceiling is an
optional per-scan safety stop that the agent is not told about. With --repeats, independent repeats start fresh
agents and pool their files by vote; sequential repeats continue the conversation after each submission and
keep the last one."""

import argparse
import fcntl
import hashlib
import importlib.metadata
import json
import os
import random
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from minisweagent.agents.default import DefaultAgent
from minisweagent.environments.docker import DockerEnvironment
from minisweagent.models import get_model

from evaluate import availability, extract, git_head, load, local_module, read_manifest, save, sha

HERE = Path(__file__).resolve().parent
IMAGE = "vulnerability-localization-benchmark-sandbox"
REPO_MOUNT = "/workspace/repo"
SUBMIT_NOTHING = "NO_VULNERABILITY_FOUND"
TRANSIENT = {"RateLimitError", "APIConnectionError", "Timeout", "APITimeoutError", "ServiceUnavailableError",
             "InternalServerError", "BadGatewayError", "CalledProcessError", "TimeoutExpired"}
EXTRACT_LOCK = threading.Lock()


def task_text(row, hint):
    if hint == "none":
        return "No vulnerability class is given."
    raw = row.get("cwe_description", "")
    descriptions = json.loads(raw) if raw.startswith("[") else [raw] if raw else []
    return "\n\n".join(descriptions) if descriptions else "Unknown vulnerability class"


def parse_submission(text):
    predictions = []
    for line in text.splitlines():
        path = line.strip().strip("'\"")
        if not path or path == SUBMIT_NOTHING:
            continue
        if path.startswith(REPO_MOUNT + "/"):
            path = path[len(REPO_MOUNT) + 1:]
        while path.startswith("./"):
            path = path[2:]
        if path and path not in predictions:
            predictions.append(path)
    return predictions


def usage_from(trajectory, cost):
    usage = {"tokens_reported": 0, "requests": 0, "requests_without_usage": 0, "prompt_tokens": 0,
             "completion_tokens": 0, "cached_tokens": 0, "reasoning_tokens": 0, "cost_usd": cost}
    for message in trajectory.get("messages", []):
        response = message.get("extra", {}).get("response")
        if response is None:
            continue
        usage["requests"] += 1
        counts = response.get("usage") if isinstance(response, dict) else None
        if not counts:
            usage["requests_without_usage"] += 1
            continue
        usage["prompt_tokens"] += counts.get("prompt_tokens") or 0
        usage["completion_tokens"] += counts.get("completion_tokens") or 0
        usage["tokens_reported"] += counts.get("total_tokens") or 0
        usage["cached_tokens"] += (counts.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        usage["reasoning_tokens"] += (counts.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    return usage


class ContinuingAgent(DefaultAgent):
    """DefaultAgent that can continue its conversation after a submission."""

    resume_messages = None

    def add_messages(self, *messages):
        if self.resume_messages is not None:
            self.messages, self.resume_messages = self.resume_messages, None
            return []
        return super().add_messages(*messages)

    def resume(self, task, note, step_limit):
        *history, _ = self.messages
        recorded = {"output": "Submission recorded.", "returncode": 0, "exception_info": ""}
        observations = self.model.format_observation_messages(history[-1], [recorded], self.get_template_vars())
        self.resume_messages = [*history, *observations, self.model.format_message(role="user", content=note)]
        self.config.step_limit = self.n_calls + step_limit
        self._start_time = time.time()
        return self.run(task)


def environment(args, settings, snapshot):
    run_args = ["--rm", "--network=none", "--cpus=2", "--memory=4g", "--read-only", "--tmpfs", "/tmp",
                "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{snapshot}:{REPO_MOUNT}:ro"]
    return DockerEnvironment(image=args.image, run_args=run_args, **settings["config"]["environment"])


def new_agent(settings, env, ceiling, trajectory_path):
    config = settings["config"]
    model_config = {**config["model"], "model_kwargs": settings["model_kwargs"]}
    if settings["provider"] == "codex":
        model_config["model_class"] = "codex_model.CodexResponsesModel"
    if settings["model_registry"]:
        model_config["litellm_model_registry"] = settings["model_registry"]
    agent_config = {**config["agent"], "cost_limit": ceiling, "step_limit": settings["step_limit"],
                    "wall_time_limit_seconds": settings["wall_seconds"], "output_path": trajectory_path}
    return ContinuingAgent(get_model(settings["model"], model_config), env, **agent_config)


def segment(info, cost, artifact, error=None):
    status = info.get("exit_status", "")
    submitted = status == "Submitted"
    return {"exit_status": status, "submitted": submitted, "error": error, "cost_usd": cost,
            "predictions": parse_submission(info.get("submission", "")) if submitted else [],
            "artifact": str(artifact)}


def run_agent(call, agent, cost_before, artifact):
    try:
        info = call()
        return segment(info, agent.cost - cost_before, artifact)
    except Exception as error:
        return segment({"exit_status": type(error).__name__}, agent.cost - cost_before, artifact,
                       f"{type(error).__name__}: {error}")


def independent(args, settings, snapshot, task, stem, repeats):
    segments = []
    for index in range(repeats):
        spent = sum(s["cost_usd"] for s in segments)
        remaining = settings["ceiling"] - spent if settings["ceiling"] else 0.0
        if settings["ceiling"] and (remaining <= 0 or (segments and remaining < spent / len(segments))):
            break
        path = stem.with_name(f"{stem.name}-r{index}.traj.json")
        env = None
        try:
            env = environment(args, settings, snapshot)
            agent = new_agent(settings, env, remaining, path)
            segments.append(run_agent(lambda: agent.run(task), agent, 0.0, path))
        except Exception as error:
            segments.append(segment({"exit_status": type(error).__name__}, 0.0, path,
                                    f"{type(error).__name__}: {error}"))
        finally:
            if env is not None:
                env.cleanup()
        if segments[-1]["exit_status"] in TRANSIENT:
            break
    return segments


def sequential(args, settings, snapshot, task, stem):
    path = stem.with_name(f"{stem.name}.traj.json")
    env = None
    segments = []
    try:
        env = environment(args, settings, snapshot)
        agent = new_agent(settings, env, settings["ceiling"] or 0.0, path)
        segments.append(run_agent(lambda: agent.run(task), agent, 0.0, path))
        while len(segments) < settings["max_repeats"] and segments[-1]["submitted"]:
            submitted = [s["predictions"] for s in segments if s["submitted"]]
            if len(submitted) > 1 and submitted[-1] == submitted[-2]:
                break
            if settings["ceiling"] and agent.cost >= settings["ceiling"]:
                break
            listed = "\n".join(submitted[-1]) or SUBMIT_NOTHING
            note = (f"Your submission was recorded:\n{listed}\n\nKeep investigating: examine code you have not "
                    "read yet and re-check your conclusion. Then submit again with the complete ranked list, "
                    f"including earlier files you still believe are affected, or {SUBMIT_NOTHING}.")
            before = agent.cost
            segments.append(run_agent(lambda: agent.resume(task, note, settings["step_limit"]), agent, before,
                                      path))
    except Exception as error:
        segments.append(segment({"exit_status": type(error).__name__}, 0.0, path,
                                f"{type(error).__name__}: {error}"))
    finally:
        if env is not None:
            env.cleanup()
    return segments


def aggregate(mode, segments):
    submitted = [s["predictions"] for s in segments if s["submitted"]]
    if mode == "sequential":
        return submitted[-1] if submitted else []
    votes = {}
    for index, predictions in enumerate(submitted):
        for path in predictions:
            votes.setdefault(path, [0, index])[0] += 1
    return sorted(votes, key=lambda path: (-votes[path][0], votes[path][1]))


def run_trial(args, settings, sample, scorer, row, case, phase, repetition, stratum):
    root = args.work
    label = f"{case}-{phase}-{repetition}-baseline"
    dest = root / "records" / f"{label}.json"
    if dest.is_file():
        return
    opaque = hashlib.sha256(f"{sample['seed']}|{case}|{phase}".encode()).hexdigest()[:20]
    snapshot = root / "inputs" / opaque
    archive = root / "archives" / case / ("pre_push.zip" if phase == "a" else "post_push.zip")
    with EXTRACT_LOCK:
        extract(archive, snapshot)
    task = task_text(row, settings["hint"])
    mode = settings["repeats"]

    attempts = []
    for index in range(3):
        stem = root / "runs" / f"{label}-{index}"
        started = time.monotonic()
        if mode == "sequential":
            segments = sequential(args, settings, snapshot, task, stem)
        else:
            segments = independent(args, settings, snapshot, task, stem,
                                   settings["max_repeats"] if mode == "independent" else 1)
        seconds = time.monotonic() - started
        usage = {}
        for artifact in dict.fromkeys(s["artifact"] for s in segments):
            data = load(Path(artifact), {})
            cost = data.get("info", {}).get("model_stats", {}).get("instance_cost", 0.0)
            for key, value in usage_from(data, cost).items():
                usage[key] = usage.get(key, 0) + value
        cumulative = 0.0
        for item in segments:
            cumulative += item["cost_usd"]
            item["cumulative_cost_usd"] = cumulative
        transient = any(s["exit_status"] in TRANSIENT for s in segments)
        attempts.append({"artifact": segments[-1]["artifact"] if segments else str(stem), "usage": usage,
                         "errors": [s["error"] for s in segments if s["error"]],
                         "exit_status": segments[-1]["exit_status"] if segments else "",
                         "transient": transient, "repeats": segments, "timing": {"seconds": seconds}})
        if not transient:
            break

    final = attempts[-1]
    submitted = any(s["submitted"] for s in final["repeats"])
    status = ("infrastructure_unresolved" if final["transient"] else "complete" if submitted
              else "model_or_harness_unresolved")
    predictions = aggregate(mode, final["repeats"]) if status == "complete" else []
    labels = set(scorer.filter_ground_truth(json.loads(row["ground_truth_files"]))) if phase == "a" else set()
    present = {name for name in labels if (snapshot / name).is_file()}

    def score(files):
        return (scorer.score_phase_a(files, sorted(labels), not files) if phase == "a"
                else scorer.score_phase_b(files, not files))

    save(dest, {"case": case, "repository": row["repo_full_name"], "phase": phase, "arm": "baseline",
                "hint": settings["hint"],
                "harness": "mini-swe-agent", "repeats_mode": mode, "repetition": repetition, "stratum": stratum,
                "status": status, "exit_status": final["exit_status"], "artifact": final["artifact"],
                "attempts": attempts, "scores": score(predictions) if status == "complete" else None,
                "official_scores": score(predictions), "gold": sorted(labels), "present": sorted(present),
                "predictions": predictions,
                "predictions_missing_from_snapshot": [p for p in predictions if not (snapshot / p).is_file()]})
    cost = sum(a["usage"].get("cost_usd", 0.0) for a in attempts)
    print(f"{label} {status} repeats={len(final['repeats'])} predictions={len(predictions)} cost=${cost:.4f}",
          flush=True)


def spent(work):
    return sum(a["usage"].get("cost_usd", 0.0) for path in (work / "records").glob("*.json")
               for a in load(path).get("attempts", []))


def preflight(args, settings):
    import litellm
    import minisweagent

    if settings["model_registry"]:
        litellm.utils.register_model(json.loads(Path(settings["model_registry"]).read_text()))
    try:
        litellm.cost_per_token(model=settings["model"], prompt_tokens=1000, completion_tokens=1000)
    except Exception as error:
        raise SystemExit(f"litellm has no price for {settings['model']}, so cost cannot be recorded. "
                         f"Supply --model-registry. ({error})")
    if settings["provider"] == "codex":
        from codex_model import _headers
        try:
            _headers()
        except Exception as error:
            raise SystemExit(str(error))
    image = subprocess.run(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"],
                           capture_output=True, text=True)
    if image.returncode:
        raise SystemExit(f"Docker image {args.image} is unavailable. Start Docker and build it with "
                         f"`docker build -t {args.image} {args.benchmark}`. ({image.stderr.strip()})")
    return {"mini_swe_agent_version": minisweagent.__version__,
            "litellm_version": importlib.metadata.version("litellm"), "image_id": image.stdout.strip()}


def campaign(args):
    manifest, rows = read_manifest(args.benchmark)
    sample_path = args.work / "sample.json"
    if not sample_path.exists():
        if not args.sample:
            raise SystemExit("A new work directory requires --sample with a frozen sample.json")
        save(sample_path, load(args.sample))
    sample = load(sample_path)
    if sha(manifest) != sample["manifest_sha256"] or git_head(args.benchmark) != sample["benchmark_commit"]:
        raise SystemExit("Benchmark does not match frozen sample")

    config_path = (args.config or HERE / ("mini_swe_agent_no_hint.yaml" if args.hint == "none"
                                          else "mini_swe_agent.yaml")).resolve()
    settings = {"model": args.model, "provider": args.provider, "ceiling": args.ceiling,
                "step_limit": args.step_limit, "wall_seconds": args.wall_seconds, "repeats": args.repeats,
                "max_repeats": args.max_repeats,
                "model_kwargs": json.loads(args.model_kwargs),
                "model_registry": str(args.model_registry.resolve()) if args.model_registry else None,
                "hint": args.hint, "config": yaml.safe_load(config_path.read_text())}
    identity = {"settings": {k: v for k, v in settings.items() if k != "config"},
                "config_sha256": sha(config_path), "runner_sha256": sha(Path(__file__).resolve()),
                "harness_commit": git_head(HERE), **preflight(args, settings)}
    if args.provider == "codex":
        identity["adapter_sha256"] = sha(HERE / "codex_model.py")
    provenance = args.work / "single-agent.json"
    if provenance.exists() and load(provenance) != identity:
        raise SystemExit(f"Settings, runner, or sandbox changed after the campaign started; see {provenance}")
    save(provenance, identity)
    for name in ("inputs", "records", "runs"):
        (args.work / name).mkdir(exist_ok=True)

    cases = {case: group["id"] for group in sample["strata"] for case in group["cases"]}
    scorer = local_module("vloc_scorer", args.benchmark / "src/vulnerability_localization_benchmark/scoring.py")
    jobs = [(case, phase, rep) for case in cases for phase in ("a", "b")
            for rep in range(1, sample["repetitions"] + 1)]
    random.Random(sample["seed"] + 1).shuffle(jobs)
    if args.case:
        if args.case not in cases:
            raise SystemExit("--case must name a case in the frozen sample")
        jobs = [job for job in jobs if job[0] == args.case]
    if args.canary:
        canaries = {case for group in sample["strata"] for case in group["cases"][:2]}
        jobs = [job for job in jobs if job[0] in canaries]

    slots = threading.BoundedSemaphore(args.workers)
    count = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = []
        for case, phase, rep in jobs:
            record = args.work / "records" / f"{case}-{phase}-{rep}-baseline.json"
            if record.exists():
                continue
            if args.limit and count >= args.limit:
                break
            slots.acquire()
            if args.pause_at_cost and (used := spent(args.work)) >= args.pause_at_cost:
                slots.release()
                print(f"Campaign paused between scans after ${used:.2f}", flush=True)
                break
            if args.archive_cache:
                source, destination = args.archive_cache / case, args.work / "archives" / case
                if source.is_dir() and not destination.exists():
                    shutil.copytree(source, destination)
            ledger = availability(args.benchmark, args.work, rows, [case])
            count += 1
            if not ledger[case]["verified"]:
                save(record, {"case": case, "phase": phase, "repetition": rep, "stratum": cases[case],
                              "arm": "baseline", "harness": "mini-swe-agent", "status": "unavailable",
                              "detail": ledger[case]["detail"]})
                slots.release()
                continue
            future = pool.submit(run_trial, args, settings, sample, scorer, rows[case], case, phase, rep,
                                 cases[case])
            future.add_done_callback(lambda _: slots.release())
            futures.append(future)
        for future in futures:
            future.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--sample", type=Path, help="Frozen sample.json to copy into a new work directory")
    parser.add_argument("--model", required=True, help="litellm model name, e.g. openai/gpt-6-luna")
    parser.add_argument("--provider", choices=["litellm", "codex"], default="litellm",
                        help="codex sends requests through the ChatGPT subscription in $CODEX_HOME/auth.json")
    parser.add_argument("--ceiling", type=float, help="Optional USD safety stop per scan, not shown to the agent")
    parser.add_argument("--repeats", choices=["none", "independent", "sequential"], default="none",
                        help="Run more fresh agents, or continue the conversation after each submission")
    parser.add_argument("--max-repeats", type=int, default=25)
    parser.add_argument("--step-limit", type=int, default=100, help="Model calls per repeat")
    parser.add_argument("--wall-seconds", type=int, default=1800, help="Wall-clock seconds per repeat")
    parser.add_argument("--model-kwargs", default="{}", help="JSON passed to litellm.completion")
    parser.add_argument("--model-registry", type=Path, help="litellm model registry JSON with pricing")
    parser.add_argument("--hint", choices=["cwe", "none"], default="cwe",
                        help="cwe gives the benchmark's CWE description; none names no weakness class")
    parser.add_argument("--config", type=Path,
                        help="Prompt config; defaults to mini_swe_agent.yaml, or mini_swe_agent_no_hint.yaml "
                             "with --hint none")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--archive-cache", type=Path, help="Copy existing archives and reverify them")
    parser.add_argument("--case", help="Run one case from the frozen sample")
    parser.add_argument("--canary", action="store_true")
    parser.add_argument("--limit", type=int, help="Pause after scheduling this many new scans")
    parser.add_argument("--pause-at-cost", type=float, help="Pause between scans above this USD total")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    os.umask(0o077)
    args.work = args.work.resolve()
    args.benchmark = args.benchmark.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    with (args.work / ".controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        campaign(args)


if __name__ == "__main__":
    main()
