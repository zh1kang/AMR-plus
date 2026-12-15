#!/usr/bin/env python3
"""Compare Agentic MapReduce with single-agent baselines on RealVuln repositories.

Subcommands:
  prepare  verify the ground-truth hash and export each repository at its pinned commit, without Git history
  run      run every arm on every repository and repetition, then score each finished run
  score    rescore every finished run and write summary.json and curve.json
  table    print the per-repository comparison from summary.json
  replay-reduce  run only Reduce again, with the given agent binary, on the saved Map findings of every MapReduce
                 replicate; results form the arm mapreduce-reduce-replay
  escalate       run Stage 2 (--escalate-top 16) and a dedup-only Reduce on every finished MapReduce replicate of
                 --parent, reusing its plan and Map records; results form the arm mapreduce-pp in --work
  size-pools     write the per-arm, per-repository repetition counts of pooled arms (see pool_sizes)

Arms:
  mapreduce          agent-code security-scan in completion mode (planner, shards, Map, Reduce)
  agent-code-single  the same engine, tools and model as one worker over the whole repository
  mini-swe-agent     mini-swe-agent in a read-only, network-free container
  qwen-single, pi-single, prime-single
                     one whole-repository worker run by Qwen Code, Pi or Prime Agent through harnesses/cli_agents.py,
                     on the same model and endpoint
  cc-haiku-single    reference row: one Claude Code worker on --cc-model with its own API key, priced by Claude Code
  delm               two mini-swe-agent workers on a shared DeLM board, on their own API key (--delm-key-env)
Only the first three run by default.

Every arm gets the same task, model, endpoint and source export, and must report findings as file, line range and one
CWE. Findings are scored with RealVuln's own parser, matcher and scorecard. Runs go to natural completion: no dollar
ceiling, and the cost of every attempt is recorded.

The agent-code arms share one engine, tool set and model, but they differ in more than decomposition. The single
agent lists files with SourceInventory instead of receiving selected candidates, has no candidate dispositions, and is
attempted again only after an infrastructure failure, while MapReduce resumes every unresolved shard. Report these
differences with any claim about the effect of decomposition.

Each replicate has a fixed allowance of attempts (--retries + 1). An attempt is saved before it starts, so a restarted
controller counts an interrupted attempt and never grants extra attempts.
"""

import argparse
import copy
import contextlib
import dataclasses
import fcntl
import hashlib
import importlib.metadata
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESSES = HERE.parent.parent / "harnesses"
ARMS = ("mapreduce", "agent-code-single", "mini-swe-agent")
# Single-agent arms whose worker is an outside CLI, by the cli_agents.py preset that runs it.
CLI_SINGLE = {"qwen-single": "qwen", "pi-single": "pi", "prime-single": "prime", "cc-haiku-single": "cc"}
# Presets the agent binary knows by name; the others run through --worker-command.
BUILT_IN_PRESETS = {"qwen", "cc", "mini-swe-agent"}
CLAUDE_ARM = "cc-haiku-single"
BOARD_ARM = "delm"
EXTERNAL_ARMS = (*CLI_SINGLE, BOARD_ARM)
ALL_ARMS = (*ARMS, *EXTERNAL_ARMS)
REPLAY_ARM = "mapreduce-reduce-replay"
ESCALATE_ARM = "mapreduce-pp"
# Stage 2 on the 16 top-ranked files (one lens, the scan's default effort) and a Reduce that only merges duplicates.
ESCALATE_SETTINGS = ["--escalate-top", "16", "--reduce-dedup-only"]
# Pooled arms get enough runs for their expected spend to reach this multiple of one baseline replicate's cost.
POOL_MULTIPLE = 3
MAX_POOLED_RUNS = 20
PROVIDER_KEY_VARIABLES = ("AGENT_CODE_API_KEY", "SAIL_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")
TASK = ("Perform a defensive security review of this repository. Find every distinct security vulnerability in the "
        "application source code. For each one, report the repository-relative file path, the narrowest line range "
        "that contains the vulnerable code, one CWE identifier such as CWE-89, and brief source evidence. Ignore "
        "tests, documentation, and vendored third-party code. Exclude exploit steps, payloads, and attack chains.")
AMR_SETTINGS = ["--batch-size", "10", "--planner-turns", "12", "--map-turns", "16", "--reduce-turns", "4"]
# The frozen protocol with its report-loss bugs fixed: the same 48 MAP tool turns, then one no-tools report turn
# instead of continuation prompts, and the same for the single agent after its continuations. Use with
# --output-tokens 65536.
FIXED_AMR_SETTINGS = ["--batch-size", "10", "--planner-turns", "12", "--map-turns", "48", "--map-wrap-up",
                      "--reduce-turns", "4"]
PRICES = {"deepseek-ai/DeepSeek-V4.1-Flash-1017": (0.07e-6, 0.005e-6, 0.22e-6)}
# Models that run only as a planner (--planner-model), at the prices Sail bills by default (tier `asap`).
OVERSEER_PRICES = {**PRICES, "moonshotai/Kimi-K3.1-Pro": (1.5e-6, 0.2e-6, 10e-6)}
# The Claude arm's scan never calls this endpoint itself (its worker is Claude Code); it is set so that a call could
# only reach the provider its key belongs to.
CLAUDE_API_BASE = "https://api.anthropic.com/v1"
IMAGE = "vulnerability-localization-benchmark-sandbox"
REPO_MOUNT = "/workspace/repo"
FINDINGS_FILE = "/tmp/findings.json"
CWE_PATTERN = re.compile(r"(?i)^(?:CWE-)?([1-9][0-9]*)$")
ANY_CWE = "CWE-0"
TRANSIENT = {"RateLimitError", "APIConnectionError", "Timeout", "APITimeoutError", "ServiceUnavailableError",
             "InternalServerError", "BadGatewayError", "CalledProcessError", "TimeoutExpired"}
# Scan outcomes after which another attempt cannot change the result.
TERMINAL = {"complete", "no_dispatch"}
# Worker outcomes of a single-agent attempt that come from the infrastructure, not the model.
INFRASTRUCTURE = {"provider_error", "failed", "cancelled"}


def load(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    """Write JSON atomically, through a temporary file unique to this writer."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.", delete=False) as temp:
        temp.write(json.dumps(data, indent=2) + "\n")
    Path(temp.name).replace(path)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class AttemptLog:
    """The attempts of one replicate, saved before each attempt starts.

    An entry left in state "started" by a stopped controller becomes "interrupted" on the next load, and an attempt
    directory on disk without an entry is recorded the same way. Both count against the allowance, so restarting the
    controller never grants a replicate extra attempts. `recover(index)` reads what an interrupted attempt left on
    disk, so an attempt that finished before the controller stopped keeps its result.
    """

    def __init__(self, path, allowance, on_disk=(), recover=lambda index: {}):
        self.path, self.allowance = Path(path), allowance
        self.entries = load(self.path, [])
        known = {entry["index"] for entry in self.entries}
        self.entries += [{"index": index, "state": "started"} for index in on_disk if index not in known]
        for entry in self.entries:
            if entry["state"] == "started":
                entry.update(state="interrupted", **recover(entry["index"]))
        self.entries.sort(key=lambda entry: entry["index"])
        save(self.path, self.entries)

    def remaining(self):
        return max(self.allowance - len(self.entries), 0)

    def next_index(self):
        return self.entries[-1]["index"] + 1 if self.entries else 0

    def start(self, **fields):
        entry = {"index": self.next_index(), "state": "started", "started_at": round(time.time()), **fields}
        self.entries.append(entry)
        save(self.path, self.entries)
        return entry

    def finish(self, entry, **fields):
        entry.update(state="finished", seconds=round(time.time() - entry["started_at"]), **fields)
        save(self.path, self.entries)

    def seconds(self):
        """Wall time of finished attempts. Interrupted attempts have no reliable end time."""
        return sum(entry.get("seconds", 0) for entry in self.entries if entry["state"] == "finished")


class Benchmark:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.manifest = load(self.root / "benchmark-manifest.json")
        if self.manifest is None:
            raise SystemExit(f"No benchmark-manifest.json in {self.root}")

    def verify(self):
        digest = hashlib.sha256()
        # RealVuln's compute_gt_hash.py: sorted relative path strings, each followed by a newline and the file bytes.
        for name in sorted(p.relative_to(self.root).as_posix() for p in self.root.glob("ground-truth/*/ground-truth.json")):
            digest.update(name.encode())
            digest.update(b"\n")
            digest.update((self.root / name).read_bytes())
        actual = "sha256:" + digest.hexdigest()
        if actual != self.manifest["ground_truth_content_hash"]:
            raise SystemExit(f"Ground truth hash {actual} does not match the manifest")
        return actual

    def repo(self, name):
        entry = self.manifest["repos"].get(name)
        if entry is None:
            raise SystemExit(f"{name} is not in the RealVuln manifest")
        return entry

    def ground_truth(self, name):
        return self.root / "ground-truth" / name / "ground-truth.json"


def tree_sha256(root):
    """Content hash of a directory: sorted relative paths, each followed by a NUL and the file bytes."""
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(root).rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def prepare(bench, work, name):
    """Export the pinned commit to snapshots/<name>, without Git metadata.

    An existing export is reused only if it was made from the commit the manifest pins and its content is unchanged.
    """
    entry = bench.repo(name)
    snapshot, meta = work / "snapshots" / name, work / "snapshots" / f"{name}.json"
    if meta.exists():
        recorded = load(meta)
        if recorded.get("commit_sha") != entry["commit_sha"]:
            raise SystemExit(f"{name}: the export is from {recorded.get('commit_sha')}, the manifest pins "
                             f"{entry['commit_sha']}. Use a new work directory.")
        if recorded.get("content_sha256") != tree_sha256(snapshot):
            raise SystemExit(f"{name}: the exported source changed after export. Use a new work directory.")
        return snapshot
    git = work / "git" / name
    for path in (git, snapshot):
        if path.exists():
            shutil.rmtree(path)
    git.mkdir(parents=True)
    run_git = lambda *args: subprocess.run(["git", "-C", str(git), *args], check=True, capture_output=True)
    run_git("init", "-q")
    run_git("fetch", "-q", "--depth", "1", entry["repo_url"], entry["commit_sha"])
    fetched = run_git("rev-parse", "FETCH_HEAD").stdout.decode().strip()
    if fetched != entry["commit_sha"]:
        raise SystemExit(f"{name}: fetched {fetched}, manifest pins {entry['commit_sha']}")
    archive = git / "snapshot.tar"
    run_git("archive", "--format=tar", "-o", str(archive), fetched)
    snapshot.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        tar.extractall(snapshot, filter="data")
    shutil.rmtree(git)
    files = sorted(p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file())
    leaks = [p for p in files if re.search(r"(?i)ground[-_]?truth|realvuln|scan-results", p)]
    hints = answer_hints(snapshot, files)
    save(meta, {"repo": name, "repo_url": entry["repo_url"], "commit_sha": fetched, "language": entry["language"],
                "authorship": entry["authorship"], "files": len(files),
                "bytes": sum((snapshot / p).stat().st_size for p in files), "answer_bearing_paths": leaks,
                "answer_hint_lines": hints, "content_sha256": tree_sha256(snapshot)})
    print(f"prepared {name}: {len(files)} files, {len(leaks)} answer-bearing paths, "
          f"{sum(hints.values())} hint lines in {len(hints)} files", flush=True)
    return snapshot


def answer_hints(snapshot, files):
    """Lines per file that name a CWE or call code vulnerable or intentional, for review before any run."""
    hints = {}
    for name in files:
        try:
            text = (snapshot / name).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        count = len(re.findall(r"(?im)^.*(?:\bCWE-\d+|\bvulnerab|\bintentional|\binsecure\b|\bseeded\b).*$", text))
        if count:
            hints[name] = count
    return dict(sorted(hints.items(), key=lambda item: -item[1]))


def normalize(items, snapshot):
    """Validate submitted findings. Returns (rows, invalid); rows are sorted and deduplicated."""
    rows, invalid, seen = [], [], set()
    if not isinstance(items, list):
        return [], [{"item": items, "reason": "submission is not a JSON array"}]
    lines = {}
    for item in items:
        if not isinstance(item, dict):
            invalid.append({"item": item, "reason": "not an object"})
            continue
        path = str(item.get("file") or "").strip().replace("\\", "/")
        if path.startswith(REPO_MOUNT + "/"):
            path = path[len(REPO_MOUNT) + 1:]
        while path.startswith("./"):
            path = path[2:]
        target = snapshot / path
        if not path or path.startswith("/") or ".." in Path(path).parts or not target.is_file():
            invalid.append({"item": item, "reason": "file is not in the snapshot"})
            continue
        if path not in lines:
            lines[path] = len(target.read_bytes().splitlines()) or 1
        try:
            start = int(item.get("start_line"))
            end = int(item.get("end_line") if item.get("end_line") is not None else start)
        except (TypeError, ValueError):
            invalid.append({"item": item, "reason": "start_line is not an integer"})
            continue
        if not 1 <= start <= lines[path]:
            invalid.append({"item": item, "reason": "start_line is outside the file"})
            continue
        match = CWE_PATTERN.match(str(item.get("cwe") or "").strip())
        if not match:
            invalid.append({"item": item, "reason": "cwe is not a single CWE identifier"})
            continue
        cwe = f"CWE-{match.group(1)}"
        key = (path, start, cwe)
        if key in seen:
            continue
        seen.add(key)
        rows.append({"file": path, "start_line": start, "end_line": max(start, min(end, lines[path])), "cwe": cwe,
                     "title": str(item.get("title") or "")[:300]})
    rows.sort(key=lambda r: (r["file"], r["start_line"], r["cwe"], r["end_line"], r["title"]))
    return rows, invalid


def semgrep(rows, arm):
    """RealVuln's Semgrep-format input: one row per finding at the first line of its range."""
    return {"results": [{"check_id": f"{arm}.{index:04d}", "path": row["file"], "start": {"line": row["start_line"]},
                         "end": {"line": row["end_line"]},
                         "extra": {"message": row["title"], "severity": "", "metadata": {"cwe": [row["cwe"]]}}}
                        for index, row in enumerate(rows)]}


class Scorer:
    """RealVuln's parser, matcher and scorecard, imported from the benchmark checkout."""

    def __init__(self, bench):
        sys.path.insert(0, str(bench.root))
        from parsers import get_parser
        from scorer.matcher import is_non_scoring, load_ground_truth, match_findings
        from scorer.metrics import compute_scorecard

        self.bench, self.get_parser, self.is_non_scoring = bench, get_parser, is_non_scoring
        self.load_ground_truth, self.match, self.scorecard = load_ground_truth, match_findings, compute_scorecard
        self.families = load(bench.root / "config" / "cwe-families.json")

    def score(self, repo, results_path, scanner):
        findings = self.get_parser(scanner).parse(str(results_path))
        truth = self.load_ground_truth(str(self.bench.ground_truth(repo)))
        card = self.scorecard(repo, scanner, "", self.match(findings, truth), self.families)
        located = self.match([dataclasses.replace(f, cwe=ANY_CWE) for f in findings], self.any_cwe(truth))
        located_tp = sum(r.classification == "TP" for r in located)
        located_fn = sum(r.classification == "FN" for r in located)
        return {"tp": card.tp, "fp": card.fp, "fn": card.fn, "tn": card.tn, "ns": card.ns,
                "precision": round(card.precision, 4), "recall": round(card.recall, 4), "f3": round(card.f3, 4),
                "f3_score": card.f3_score, "findings_scored": len(findings),
                "location_recall": round(located_tp / max(located_tp + located_fn, 1), 4),
                "matched_labels": sorted(r.ground_truth_id for r in card.details if r.classification == "TP")}

    @staticmethod
    def any_cwe(truth):
        """Ground truth whose entries accept any CWE, for location-only recall."""
        relaxed = copy.deepcopy(truth)
        for entry in relaxed["findings"]:
            entry["acceptable_cwes"] = [*entry["acceptable_cwes"], ANY_CWE]
        return relaxed


RECORD_PATTERNS = ("plan-attempt-*.json", "shard-*.json", "reduce-*.json", "single-agent.json",
                   "board-agent-*.json")


def record_tokens(usage):
    return sum(usage.get(key) or 0 for key in ("input", "cached_input", "output", "cache_creation"))


def amr_cost(art_dirs, model, expected=None, skip=(), priced=True, planner_model=None):
    """Dollars and tokens for one agent-code replicate, from the worker records of every attempt directory.

    Each record carries the ID of the model invocation that paid for it, and a record copied forward by a resumed
    attempt names its source, so every invocation is counted exactly once. Records from before invocation IDs fall
    back to a content key. Each attempt is checked against the provider budget it wrote. Accounting is "complete"
    only when the records match every reported token and the provider saw no request without usage. Otherwise it is
    a "lower_bound": an attempt without budget.json was interrupted, so requests in flight were not counted, and
    requests without usage have unknown cost. `expected` is the number of attempts the replicate started.
    Records whose file name starts with a prefix in `skip` are left out; the provider budget then covers records
    that were not counted, so those attempts are marked "not_reconciled". With `priced` false (a model outside
    PRICES, priced from another source) only the tokens are counted and `cost_usd` is None.
    """
    p_in, p_cache, p_out = PRICES[model] if priced else (0.0, 0.0, 0.0)
    # The first-pass planner's tokens have the planner model's prices when it is another model.
    planner_prices = OVERSEER_PRICES[planner_model] if priced and planner_model else (p_in, p_cache, p_out)
    seen, attempts = set(), []
    totals = dict.fromkeys(("input", "cached_input", "output", "planner_input", "planner_cached_input",
                            "planner_output"), 0)
    for art in art_dirs:
        attributed = 0
        for pattern in RECORD_PATTERNS:
            for path in sorted(art.glob(pattern)):
                data = load(path, {})
                if data.get("reused_from") or path.name.startswith(tuple(skip)):
                    continue
                usage = data.get("usage") or {}
                key = data.get("execution_id") or (path.name, json.dumps(
                    [usage, data.get("elapsed_ms"), data.get("status")], sort_keys=True))
                if key in seen:
                    continue
                seen.add(key)
                attributed += record_tokens(usage)
                prefix = "planner_" if path.name.startswith("plan-attempt") else ""
                for field in ("input", "cached_input", "output"):
                    totals[prefix + field] += usage.get(field) or 0
        budget = (load(art / "budget.json") or {}).get("usage")
        entry = {"attempt": art.name, "attributed_tokens": attributed}
        if skip:
            entry["accounting"] = "not_reconciled"
        elif budget is None:
            entry.update(accounting="lower_bound", reason="interrupted: no provider budget")
        else:
            entry.update(reported_tokens=budget["tokens_reported"], unverified_tokens=budget["tokens_unverified"],
                         requests_without_usage=budget["requests_without_usage"], requests=budget["requests"],
                         transient_retries=budget["transient_retries"])
            if attributed != budget["tokens_reported"]:
                entry.update(accounting="lower_bound", reason="records do not match reported tokens")
            elif budget["requests_without_usage"] or budget["tokens_unverified"]:
                entry.update(accounting="lower_bound", reason="requests without usage")
            else:
                entry["accounting"] = "complete"
        attempts.append(entry)
    dollars = sum(totals[prefix + "input"] * rate_in + totals[prefix + "cached_input"] * rate_cache +
                  totals[prefix + "output"] * rate_out
                  for prefix, (rate_in, rate_cache, rate_out) in (("", (p_in, p_cache, p_out)),
                                                                  ("planner_", planner_prices)))
    missing = (expected or 0) - len(attempts)
    complete = bool(attempts) and missing <= 0 and all(entry["accounting"] == "complete" for entry in attempts)
    return {"cost_usd": round(dollars, 6) if priced else None,
            **{f"{key}_tokens": value for key, value in totals.items()},
            "accounting": "complete" if complete else "lower_bound" if attempts else "none",
            "attempts_without_artifacts": max(missing, 0), "attempts": attempts,
            **({"planner_model": planner_model,
                "planner_prices_per_million": [round(price * 1e6, 9) for price in planner_prices]}
               if planner_model else {})}


def attempt_dirs(out):
    return sorted((path for path in out.glob("attempt-[0-9]*") if path.is_dir()),
                  key=lambda path: int(path.name.split("-")[1]))


def provenance(art):
    """What a finished attempt ran on, from its own artifacts."""
    config, plan = load(art / "config.json", {}), load(art / "plan.json", {})
    return {"agent_version": config.get("agent_version"), "checkpoint_schema": config.get("checkpoint_schema"),
            "prompt_version": plan.get("prompt_version"), "snapshot_sha256": plan.get("snapshot_sha256"),
            "max_concurrency": config.get("max_concurrency")}


def amr_settings(args):
    return FIXED_AMR_SETTINGS if args.protocol == "fixed" else AMR_SETTINGS


def agent_command(args, snapshot, art):
    return [args.agent, "--api-base-url", args.api_base_url, "--model", args.model, "security-scan", snapshot,
            "--completion", "--format", "json", "--scan-output-tokens", str(args.output_tokens),
            "--max-concurrency", str(args.map_concurrency), "--artifacts", art]


def run_attempt(args, cmd, log_path, env=None):
    env = env or {**os.environ, "AGENT_CODE_API_KEY": os.environ[args.api_key_env]}
    with open(log_path, "wb") as log:
        return subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, env=env).returncode


def scan_status(art):
    """Terminal status of one attempt: the report's execution status, or why there is none."""
    report = load(art / "report.json")
    if report is not None:
        return report.get("execution", {}).get("status") or "no_status"
    failure = load(art / "failure.json")
    if failure is not None:
        return "plan_failed" if not (art / "plan.json").exists() else "failed"
    return "no_report"


def agent_record(args, out, log, final, usage=None):
    """The record fields every agent-code arm shares. `usage` defaults to the Sail price of every attempt's records;
    `harness` is the worker identity the scan wrote (adapter command and hashes, CLI version)."""
    report = load(final / "report.json", {}) if final else {}
    execution = report.get("execution", {})
    failure = load(final / "failure.json", {}) if final else {}
    return {"status": scan_status(final) if final else "not_started", "attempts": log.entries,
            "artifacts": str(final) if final else None, "coverage": execution.get("coverage"),
            "reducer": execution.get("reducer"), "worker_failures": report.get("worker_failures"),
            "failure_outcome": failure.get("outcome"), "provenance": provenance(final) if final else None,
            "harness": load(final / "harness.json") if final else None,
            "usage": usage or amr_cost(attempt_dirs(out), args.model, len(log.entries),
                                       planner_model=getattr(args, "planner_model", None)),
            "seconds": log.seconds(),
            "findings": amr_findings(report.get("findings", []))}


def run_amr(args, snapshot, out):
    """One MapReduce replicate: plan, then resume unfinished shards while the attempt allowance lasts."""
    task = out / "task.txt"
    task.write_text(TASK)
    log = AttemptLog(out / "history.json", args.retries + 1, [int(p.name.split("-")[1]) for p in attempt_dirs(out)],
                     lambda index: {"status": scan_status(out / f"attempt-{index}")})
    while log.remaining() and not any(entry.get("status") in TERMINAL for entry in log.entries):
        planned = [path for path in attempt_dirs(out) if (path / "plan.json").exists()]
        entry = log.start(map_concurrency=args.map_concurrency)
        art = out / f"attempt-{entry['index']}"
        cmd = [*agent_command(args, snapshot, art), *amr_settings(args)]
        if planned:
            cmd += ["--plan", planned[-1] / "plan.json", "--resume-from", planned[-1]]
        else:
            # The planner model is for the attempt that plans; the scan refuses it beside a saved plan.
            cmd += ["--task-file", task, *(["--planner-model", args.planner_model]
                                            if getattr(args, "planner_model", None) else [])]
        code = run_attempt(args, cmd, out / f"attempt-{entry['index']}.log")
        log.finish(entry, exit=code, status=scan_status(art), resumed_from=planned[-1].name if planned else None)
    attempts = attempt_dirs(out)
    final = attempts[-1] if attempts else None
    record = agent_record(args, out, log, final)
    shards = load(final / "shards.json", []) if final else []
    record.update(shards=len(shards), shards_complete=sum(load(p, {}).get("status") == "complete"
                                                          for p in final.glob("shard-*.json")) if final else 0,
                  map_findings=amr_findings(load(final / "map-findings.json", []) if final else []))
    return record


def run_single(args, snapshot, out):
    """One agent-code single-agent replicate. Only infrastructure failures are attempted again: a model that stops
    at its turn limit or answers badly keeps that result, as in the other arms."""
    task = out / "task.txt"
    task.write_text(TASK)
    outcome_of = lambda index: load(out / f"attempt-{index}" / "single-agent.json", {}).get("outcome")
    log = AttemptLog(out / "history.json", args.retries + 1, [int(p.name.split("-")[1]) for p in attempt_dirs(out)],
                     lambda index: {"status": scan_status(out / f"attempt-{index}"), "outcome": outcome_of(index)})
    settled = lambda entry: entry.get("outcome") is not None and entry["outcome"] not in INFRASTRUCTURE
    while log.remaining() and not any(settled(entry) for entry in log.entries):
        entry = log.start(map_concurrency=args.map_concurrency)
        art = out / f"attempt-{entry['index']}"
        cmd = [*agent_command(args, snapshot, art), "--single-agent", "--task-file", task,
               "--map-turns", str(args.single_turns), *(["--map-wrap-up"] if args.protocol == "fixed" else [])]
        code = run_attempt(args, cmd, out / f"attempt-{entry['index']}.log")
        log.finish(entry, exit=code, status=scan_status(art), outcome=outcome_of(entry["index"]))
    attempts = attempt_dirs(out)
    final = attempts[-1] if attempts else None
    record = agent_record(args, out, log, final)
    record["outcome"] = load(final / "single-agent.json", {}).get("outcome") if final else None
    return record


def arm_key_env(args, arm):
    """The variable holding the API key that pays for an arm's model calls."""
    return {CLAUDE_ARM: args.claude_key_env, BOARD_ARM: args.delm_key_env}.get(arm, args.api_key_env)


def arm_env(args, arm):
    """The environment of an outside-harness scan: the arm's own key under the names its harness reads, and no other
    provider key, so an arm cannot bill another arm's account."""
    key = os.environ[arm_key_env(args, arm)]
    dropped = {*PROVIDER_KEY_VARIABLES, args.api_key_env, args.claude_key_env, args.delm_key_env}
    names = ("ANTHROPIC_API_KEY",) if arm == CLAUDE_ARM else ("SAIL_API_KEY", "OPENAI_API_KEY")
    return {**{k: v for k, v in os.environ.items() if k not in dropped}, "AGENT_CODE_API_KEY": key,
            **dict.fromkeys(names, key)}


def external_flags(args, arm, transcripts):
    """Worker flags of an outside-harness arm. Every worker turn saves its CLI's raw output under `transcripts`."""
    worker_args = ["--transcripts", str(transcripts)]
    if arm == BOARD_ARM:
        preset, flags = "mini-swe-agent", ["--board-agents", "2"]
        worker_args += ["--model-kwargs", json.dumps({"api_base": args.api_base_url, "max_tokens": args.output_tokens}),
                        "--model-registry", str(args.model_registry), "--image", args.image]
    else:
        preset, flags = CLI_SINGLE[arm], ["--single-agent"]
        worker_args += ["--effort", "high"] if arm == CLAUDE_ARM else ["--base-url", args.api_base_url]
    worker_args += args.arm_worker_args.get(arm, [])
    if preset in BUILT_IN_PRESETS:
        flags += ["--harness", preset, "--harnesses-dir", str(HARNESSES), "--harness-python", sys.executable]
    else:
        flags += ["--worker-command", sys.executable, f"--worker-arg={HARNESSES / 'cli_agents.py'}",
                  "--worker-arg=--preset", f"--worker-arg={preset}"]
    return flags + [f"--worker-arg={value}" for value in worker_args]


def worker_outcome(art, arm):
    """Whether an attempt ended on the model or the infrastructure: the single agent's outcome, or for a board the
    first outcome of an agent that did not fail on the infrastructure, since the board reports every agent that
    answered. None when the attempt left no worker record."""
    if arm != BOARD_ARM:
        return load(art / "single-agent.json", {}).get("outcome")
    outcomes = [load(path, {}).get("outcome") for path in sorted(art.glob("board-agent-*.json"))]
    return next((o for o in outcomes if o and o not in INFRASTRUCTURE), next((o for o in outcomes if o), None))


def jsonl(path):
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


def claude_usage(args, out, entries):
    """Tokens from the worker records, and dollars as Claude Code reported them: the sum of `total_cost_usd` over the
    result events of every attempt's transcripts. Accounting is complete only when the token records reconcile with
    the scan's budget and every started attempt left a priced result event."""
    usage = amr_cost(attempt_dirs(out), args.cc_model, len(entries), priced=False)
    dollars, unpriced = 0.0, []
    for entry in entries:
        costs = [event["total_cost_usd"]
                 for path in sorted((out / f"transcripts-{entry['index']}").glob("*.jsonl"))
                 for event in jsonl(path)
                 if event.get("type") == "result" and isinstance(event.get("total_cost_usd"), (int, float))]
        dollars += sum(costs)
        if not costs:
            unpriced.append(entry["index"])
    usage.update(cost_usd=round(dollars, 6), cost_source="claude_code_total_cost_usd", attempts_without_cost=unpriced)
    if unpriced and usage["accounting"] == "complete":
        usage["accounting"] = "lower_bound"
    return usage


def run_external(args, snapshot, out, arm):
    """One run of an outside-harness arm: the agent binary as one whole-repository worker (or a two-agent board) run
    by the arm's harness, with the task, turn limit and attempt rule of agent-code-single. Only an attempt that ended
    on the infrastructure is repeated. Sail arms are priced from the reported tokens with PRICES; the Claude arm from
    Claude Code's own reported cost."""
    task = out / "task.txt"
    task.write_text(TASK)
    scan = copy.copy(args)
    if arm == CLAUDE_ARM:
        scan.model, scan.api_base_url = args.cc_model, CLAUDE_API_BASE
    outcome_of = lambda index: worker_outcome(out / f"attempt-{index}", arm)
    log = AttemptLog(out / "history.json", args.retries + 1, [int(p.name.split("-")[1]) for p in attempt_dirs(out)],
                     lambda index: {"status": scan_status(out / f"attempt-{index}"), "outcome": outcome_of(index)})
    settled = lambda entry: entry.get("outcome") is not None and entry["outcome"] not in INFRASTRUCTURE
    env = arm_env(args, arm)
    while log.remaining() and not any(settled(entry) for entry in log.entries):
        entry = log.start(map_concurrency=args.map_concurrency)
        art = out / f"attempt-{entry['index']}"
        cmd = [*agent_command(scan, snapshot, art), *external_flags(args, arm, out / f"transcripts-{entry['index']}"),
               "--task-file", task, "--map-turns", str(args.single_turns)]
        code = run_attempt(args, cmd, out / f"{art.name}.log", env)
        log.finish(entry, exit=code, status=scan_status(art), outcome=outcome_of(entry["index"]))
    attempts = attempt_dirs(out)
    final = attempts[-1] if attempts else None
    record = agent_record(scan, out, log, final, claude_usage(args, out, log.entries) if arm == CLAUDE_ARM else None)
    record["outcome"] = worker_outcome(final, arm) if final else None
    if arm == BOARD_ARM and final:
        record["board_outcomes"] = [load(path, {}).get("outcome") for path in sorted(final.glob("board-agent-*.json"))]
    return record


def replay_reduce(args, bench, scorer):
    """Run Reduce again on every MapReduce replicate's final Map findings, as the arm mapreduce-reduce-replay.

    Map work is not repeated. The model, endpoint, output cap, concurrency and scan settings come from the parent
    campaign's settings.json. The replay binary, runner, harness revision and attempt allowance are pinned in
    replay-settings.json, and one lock covers the whole replay, so a restart or a second controller with different
    ones is refused and one replay arm never mixes protocols. Only an attempt without a report is retried. Each
    record states its disposition: replayed, parent_without_map (the parent's planner failed, so its result stands),
    missing_evidence (a parent artifact is gone; the row is unavailable and has no metrics) or infrastructure_failed.
    """
    parent = load(args.work / "settings.json")
    args.model, args.api_base_url = parent["model"], parent["api_base_url"]
    args.output_tokens, args.map_concurrency = parent["output_tokens"], parent["map_concurrency"]
    args.scan_settings = parent["amr_settings"]
    git = lambda *cmd: subprocess.run(["git", "-C", str(HERE), *cmd], capture_output=True, text=True).stdout.strip()
    pinned = {"agent_sha256": sha256_file(args.agent), "runner_sha256": sha256_file(__file__),
              "harness_commit": git("rev-parse", "HEAD"), "harness_dirty": bool(git("status", "--porcelain")),
              "parent_settings_sha256": sha256_file(args.work / "settings.json"), "retries": args.retries}
    if pinned["harness_dirty"] and not args.allow_dirty:
        raise SystemExit("The harness checkout has uncommitted changes. Commit them, or pass --allow-dirty for a pilot.")
    args.agent_sha256 = pinned["agent_sha256"]
    with replicate_lock(args.work / "runs" / REPLAY_ARM):
        recorded = load(args.work / "replay-settings.json")
        if recorded is not None and recorded != pinned:
            raise SystemExit(f"Replay settings changed: {sorted(k for k in pinned if recorded.get(k) != pinned[k])}")
        save(args.work / "replay-settings.json", pinned)
        for path in sorted((args.work / "runs" / "mapreduce").glob("*/record.json")):
            original = load(path)
            out = args.work / "runs" / REPLAY_ARM / f"{original['repo']}-{original['repetition']}"
            if (out / "record.json").exists():
                continue
            record = run_replay(args, bench, original, path.parent, out)
            measured = is_measured(record)
            record["scores"] = (score_run(scorer, args, record["repo"], REPLAY_ARM, record["repetition"], record)
                                if measured else None)
            save(out / "record.json", record)
            recall = f"{record['scores']['final']['recall']:.3f}" if measured else "unavailable"
            print(f"{REPLAY_ARM} {record['repo']}-{record['repetition']} {record['replay_disposition']} "
                  f"{record['status']} recall={recall} cost=${record['usage']['cost_usd']:.3f}", flush=True)


REPLAY_INPUTS = ("config.json", "plan.json", "report.json", "map-findings.json")


def has_status(art):
    """Whether an attempt left a report with an execution status."""
    return bool(load(art / "report.json", {}).get("execution", {}).get("status"))


def run_replay(args, bench, original, original_dir, out):
    snapshot = prepare(bench, args.work, original["repo"])
    final = Path(original["artifacts"]) if original.get("artifacts") else None
    base = {**{k: original[k] for k in ("repo", "repetition", "model", "snapshot_commit", "map_findings")},
            "arm": REPLAY_ARM, "replay_of": str(original_dir), "agent_sha256": args.agent_sha256,
            "runner_sha256": sha256_file(__file__), "replay_seconds": 0}
    if final is not None and (final / "failure.json").exists() and not (final / "plan.json").exists():
        return {**original, **base, "replay_disposition": "parent_without_map", "attempts": []}
    if final is None or not all((final / name).exists() for name in REPLAY_INPUTS):
        return {**base, "replay_disposition": "missing_evidence", "status": "replay_unavailable", "attempts": [],
                "findings": [], "seconds": original["seconds"], "usage": {"cost_usd": 0.0, "accounting": "none"}}
    log = AttemptLog(out / "history.json", args.retries + 1, [int(p.name.split("-")[1]) for p in attempt_dirs(out)],
                     lambda index: {"status": scan_status(out / f"attempt-{index}")})
    while log.remaining() and not any(has_status(out / f"attempt-{e['index']}") for e in log.entries):
        entry = log.start()
        art = out / f"attempt-{entry['index']}"
        cmd = [*agent_command(args, snapshot, art), *args.scan_settings, "--plan", final / "plan.json",
               "--replay-reduce", final]
        code = run_attempt(args, cmd, out / f"attempt-{entry['index']}.log")
        log.finish(entry, exit=code, status=scan_status(art))
    attempts = attempt_dirs(out)
    replay_dir = attempts[-1] if attempts else None
    report = load(replay_dir / "report.json", {}) if replay_dir and has_status(replay_dir) else {}
    execution = report.get("execution", {})
    return {**base, "replay_disposition": "replayed" if report else "infrastructure_failed",
            "status": scan_status(replay_dir) if replay_dir else "not_started",
            "attempts": log.entries, "artifacts": str(replay_dir) if replay_dir else None,
            "coverage": execution.get("coverage"), "reducer": execution.get("reducer"),
            "incomplete_causes": execution.get("incomplete_causes"),
            "worker_failures": report.get("worker_failures"),
            "usage": replay_cost(args, original, original_dir, attempts, len(log.entries)),
            # The parent's time includes its own Reduce; the run has no measured boundary between Map and Reduce.
            "seconds": original["seconds"], "replay_seconds": log.seconds(),
            "findings": amr_findings(report.get("findings", []))}


def replay_cost(args, original, original_dir, replay_attempts, started):
    """The parent replicate's cost without its Reduce records, plus the replay's Reduce calls. The parent's records
    are first checked against its saved total, so a lost record cannot make the replay look cheaper."""
    parent_dirs = attempt_dirs(original_dir)
    full = amr_cost(parent_dirs, args.model, len(original.get("attempts") or []))
    verified = (full["accounting"] == original["usage"]["accounting"] == "complete"
                and abs(full["cost_usd"] - original["usage"]["cost_usd"]) < 1e-6)
    map_cost = amr_cost(parent_dirs, args.model, skip=("reduce-",))
    reduce_cost = amr_cost(replay_attempts, args.model, started)
    return {"cost_usd": round(map_cost["cost_usd"] + reduce_cost["cost_usd"], 6),
            "accounting": "complete" if verified and reduce_cost["accounting"] == "complete" else "lower_bound",
            "parent_verified": verified, "map_and_planner": map_cost, "reduce": reduce_cost}


def escalate(args, bench, scorer):
    """Run the arm mapreduce-pp: Stage 2 and a dedup-only Reduce on every finished MapReduce replicate of --parent.

    The parent work directory is only read. Each replicate resumes from the parent's final attempt with its saved
    plan, so every completed Map shard is reused and not paid again; Stage 2 runs on the ESCALATE_SETTINGS files and
    Reduce runs again in dedup-only mode. The model, endpoint, output cap, concurrency and scan settings come from the
    parent's settings.json, and the binary must be the parent's. The binary, runner, harness revision, parent settings
    and attempt allowance are pinned in escalate-settings.json, and one lock covers the arm, so a restart or a second
    controller with other ones is refused. When --work is another directory it gets a copy of the parent's
    settings.json and links to the parent's exports, so `score` and `table` work there.
    """
    parent = load(args.parent / "settings.json")
    if parent is None:
        raise SystemExit(f"No settings.json in {args.parent}")
    args.model, args.api_base_url = parent["model"], parent["api_base_url"]
    args.output_tokens, args.map_concurrency = parent["output_tokens"], parent["map_concurrency"]
    args.scan_settings = parent["amr_settings"]
    git = lambda *cmd: subprocess.run(["git", "-C", str(HERE), *cmd], capture_output=True, text=True).stdout.strip()
    args.harness_commit, args.harness_dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    args.agent_sha256 = sha256_file(args.agent)
    pinned = {"agent_sha256": args.agent_sha256, "runner_sha256": sha256_file(__file__),
              "harness_commit": args.harness_commit, "harness_dirty": args.harness_dirty,
              "parent_work": str(args.parent), "parent_settings_sha256": sha256_file(args.parent / "settings.json"),
              "scan_settings": args.scan_settings, "escalate_settings": ESCALATE_SETTINGS, "retries": args.retries}
    if args.harness_dirty and not args.allow_dirty:
        raise SystemExit("The harness checkout has uncommitted changes. Commit them, or pass --allow-dirty for a pilot.")
    if args.agent_sha256 != parent["agent_sha256"]:
        raise SystemExit("--agent is not the binary the parent replicates ran on; their Map records are reused")
    with replicate_lock(args.work / "runs" / ESCALATE_ARM):
        recorded = load(args.work / "escalate-settings.json")
        if recorded is not None and recorded != pinned:
            changed = sorted(k for k in pinned if recorded.get(k) != pinned[k])
            raise SystemExit(f"Escalation settings changed: {changed}")
        if args.work != args.parent:
            own = load(args.work / "settings.json")
            if own is not None and own != parent:
                raise SystemExit(f"{args.work} holds another campaign's settings.json")
            save(args.work / "settings.json", parent)
        save(args.work / "escalate-settings.json", pinned)
        jobs = []
        for path in sorted((args.parent / "runs" / "mapreduce").glob("*/record.json")):
            original = load(path)
            out = args.work / "runs" / ESCALATE_ARM / f"{original['repo']}-{original['repetition']}"
            if (args.repos and original["repo"] not in args.repos) or (out / "record.json").exists():
                continue
            jobs.append((original, path.parent, out, parent_snapshot(args, bench, original["repo"])))
        with ThreadPoolExecutor(args.amr_workers) as pool:
            futures = [pool.submit(escalate_job, args, scorer, *job) for job in jobs]
        failures = 0
        for future in futures:
            try:
                future.result()
            except Exception as exc:
                failures += 1
                print(f"job failed: {type(exc).__name__}: {exc}", flush=True)
    if failures:
        raise SystemExit(f"{failures} escalation jobs failed")


def parent_snapshot(args, bench, repo):
    """The parent's export of `repo`, checked against its recorded content hash without writing to the parent, or
    None if the parent has no export. A scan resumed from the parent must name the same directory."""
    if not (args.parent / "snapshots" / f"{repo}.json").exists():
        return None
    snapshot = prepare(bench, args.parent, repo)
    if args.work != args.parent:
        link, meta = args.work / "snapshots" / repo, args.work / "snapshots" / f"{repo}.json"
        if not link.is_symlink():
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(snapshot, target_is_directory=True)
        elif link.resolve() != snapshot.resolve():
            raise SystemExit(f"{link} points to {link.resolve()}, not the parent's export")
        if not meta.exists():
            shutil.copyfile(args.parent / "snapshots" / f"{repo}.json", meta)
    return snapshot


def escalate_job(args, scorer, original, original_dir, out, snapshot):
    record = run_escalation(args, original, original_dir, out, snapshot)
    measured = is_measured(record)
    record["scores"] = (score_run(scorer, args, record["repo"], ESCALATE_ARM, record["repetition"], record)
                        if measured else None)
    save(out / "record.json", record)
    recall = f"{record['scores']['final']['recall']:.3f}" if measured else "unavailable"
    print(f"{ESCALATE_ARM} {record['repo']}-{record['repetition']} {record['escalation_disposition']} "
          f"{record['status']} recall={recall} cost=${record['usage']['cost_usd']:.3f} "
          f"increment=${(record['usage'].get('increment') or {}).get('cost_usd', 0.0):.4f}", flush=True)


def run_escalation(args, original, original_dir, out, snapshot):
    """One mapreduce-pp replicate. An attempt is repeated only while the scan is unfinished, as in run_amr: a failed
    Stage-2 shard leaves it incomplete (EscalationFailed). A later attempt resumes from this arm's latest attempt that
    ran to a report, reusing every completed Map, Stage-2 and Reduce record, else from the parent's final attempt.
    Each record states its disposition: escalated, parent_without_map (the parent's planner failed, so its result and
    cost stand), missing_evidence (a parent artifact is gone; no metrics) or infrastructure_failed (no report)."""
    out.mkdir(parents=True, exist_ok=True)
    final = Path(original["artifacts"]) if original.get("artifacts") else None
    base = {**{k: original[k] for k in ("repo", "repetition", "model", "snapshot_commit")}, "arm": ESCALATE_ARM,
            "escalation_of": str(original_dir), "started": time.time(), "agent_sha256": args.agent_sha256,
            "runner_sha256": sha256_file(__file__), "harness_commit": args.harness_commit,
            "harness_dirty": args.harness_dirty}
    if final is not None and (final / "failure.json").exists() and not (final / "plan.json").exists():
        return {**original, **base, "escalation_disposition": "parent_without_map", "attempts": [],
                "usage": {**original["usage"], "parent": original["usage"],
                          "increment": {"cost_usd": 0.0, "accounting": "complete"}}}
    if snapshot is None or final is None or not all((final / name).exists() for name in ("config.json", "plan.json")):
        return {**base, "escalation_disposition": "missing_evidence", "status": "escalation_unavailable",
                "attempts": [], "findings": [], "map_findings": [], "seconds": original["seconds"],
                "usage": {"cost_usd": 0.0, "accounting": "none"}}
    log = AttemptLog(out / "history.json", args.retries + 1, [int(p.name.split("-")[1]) for p in attempt_dirs(out)],
                     lambda index: {"status": scan_status(out / f"attempt-{index}")})
    while log.remaining() and not any(entry.get("status") in TERMINAL for entry in log.entries):
        finished = [path for path in attempt_dirs(out) if (path / "report.json").exists()]
        source = finished[-1] if finished else final
        entry = log.start(map_concurrency=args.map_concurrency, resumed_from=str(source))
        art = out / f"attempt-{entry['index']}"
        cmd = [*agent_command(args, snapshot, art), *args.scan_settings, "--plan", source / "plan.json",
               "--resume-from", source, *ESCALATE_SETTINGS]
        code = run_attempt(args, cmd, out / f"{art.name}.log")
        log.finish(entry, exit=code, status=scan_status(art))
    attempts = attempt_dirs(out)
    last = attempts[-1] if attempts else None
    increment = amr_cost(attempts, args.model, len(log.entries))
    record = {**agent_record(args, out, log, last, escalation_cost(args, original, original_dir, increment)), **base}
    first_pass = [shard["id"] for shard in load(last / "shards.json", [])] if last else []
    ran = lambda data: data.get("execution_id") is not None and not data.get("reused_from")
    record.update(
        escalation_disposition="escalated" if last and has_status(last) else "infrastructure_failed",
        seconds=original["seconds"] + log.seconds(), escalation_seconds=log.seconds(), shards=len(first_pass),
        shards_complete=sum(load(last / f"{shard}.json", {}).get("status") == "complete" for shard in first_pass),
        # First-pass shards this arm ran itself (the parent left them unresolved): new Map spend in the increment.
        first_pass_shards_run=sum(ran(load(art / f"{shard}.json", {})) for art in attempts for shard in first_pass),
        map_findings=amr_findings(load(last / "map-findings.json", []) if last else []),
        map_findings_source="map-findings.json of the last attempt: first-pass Map and Stage-2 findings, "
                            "deduplicated, before Reduce",
        escalation=escalation_summary(last), reduce_rejections=reduce_rejections(last) if last else None)
    return record


def escalation_cost(args, original, original_dir, increment):
    """The parent replicate's cost plus this arm's own attempts. Reused records are paid by the parent and carry no
    cost here. The parent's records are first checked against its saved total, so a lost record cannot make the
    arm look cheaper."""
    parent = amr_cost(attempt_dirs(original_dir), args.model, len(original.get("attempts") or []),
                      planner_model=getattr(args, "parent_planner_model", None))
    verified = (parent["accounting"] == original["usage"]["accounting"]
                and abs(parent["cost_usd"] - original["usage"]["cost_usd"]) < 1e-6)
    complete = verified and parent["accounting"] == increment["accounting"] == "complete"
    return {"cost_usd": round(parent["cost_usd"] + increment["cost_usd"], 6),
            "accounting": "complete" if complete else "lower_bound", "parent_verified": verified,
            "parent": parent, "increment": increment}


def escalation_summary(art):
    """What Stage 2 did in one attempt, from its escalation.json, or None if the attempt did not reach it."""
    data = load(art / "escalation.json") if art else None
    if data is None:
        return None
    return {"selected_files": len(data["selected_files"]), "dispatched_shards": data["dispatched_shards"],
            "reused_shards": data["reused_shards"], "failed_shards": data["failed_shards"],
            "failures": data["failures"],
            "stage2_findings": sum(row["stage2_findings_count"] for row in data["selected_files"])}


def json_object(text):
    """The JSON object in a model answer: the whole text, or its outermost braces."""
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1]):
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def names_kept_duplicate(reason, rejected, accepted):
    """Whether a rejection reason starts "duplicate of <ID>" for an accepted finding other than the rejected one, the
    rule the dedup-only reducer applies (reconcile.rs); a rejection that fails it is kept."""
    reason = reason.strip()
    words = reason[12:].split()
    if reason[:12].lower() != "duplicate of" or not words:
        return False
    named = re.sub(r"^[^\w-]+|[^\w-]+$", "", words[0])
    return named != rejected and named in accepted


def reduce_rejections(art):
    """Rejections in the accepted reducer answers of one attempt, and how many name an accepted finding of the same
    answer as the kept duplicate. With --reduce-dedup-only every other rejected finding stays in the report."""
    rejected = named = 0
    for path in sorted(art.glob("reduce-*.json")):
        data = load(path, {})
        decision = json_object(data.get("response") or "") if data.get("status") == "complete" else None
        if not decision:
            continue
        accepted = set(decision.get("accepted") or [])
        for finding_id, reason in (decision.get("rejections") or {}).items():
            rejected += 1
            named += names_kept_duplicate(str(reason), finding_id, accepted)
    return {"rejected": rejected, "named_kept_duplicate": named, "kept_by_dedup_rule": rejected - named}


def parse_submission(text):
    """The findings array from a mini-swe-agent submission or saved file, and the parse error if any.

    The protocol asks for `[]` when there is no finding, so blank text is a parse failure, not a clean answer."""
    if not text or not text.strip():
        return [], "empty submission"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return [], str(exc)


def amr_findings(items):
    """MapReduce findings in the submission shape both arms share."""
    shaped = []
    for item in items:
        span = item.get("line_range") or [None, None]
        shaped.append({"file": item.get("file"), "start_line": span[0], "end_line": span[1], "cwe": item.get("cwe"),
                       "title": item.get("title")})
    return shaped


def mini_usage(trajectory):
    usage = {"requests": 0, "requests_without_usage": 0, "prompt_tokens": 0, "completion_tokens": 0,
             "cached_tokens": 0, "reasoning_tokens": 0}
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
        usage["cached_tokens"] += (counts.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        usage["reasoning_tokens"] += (counts.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    return usage


def run_mini(args, snapshot, out):
    """One mini-swe-agent scan in a read-only, network-free container. Transient provider errors restart it."""
    import yaml
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.environments.docker import DockerEnvironment
    from minisweagent.models import get_model

    config = yaml.safe_load(args.mini_config.read_text())
    result_path = lambda index: out / f"attempt-{index}.result.json"
    log = AttemptLog(out / "history.json", args.retries + 1,
                     [int(p.name.split("-")[1].split(".")[0]) for p in out.glob("attempt-*.traj.json")],
                     lambda index: {"exit_status": load(result_path(index), {}).get("exit_status")})
    settled = lambda entry: entry.get("exit_status") is not None and entry["exit_status"] not in TRANSIENT
    while log.remaining() and not any(settled(entry) for entry in log.entries):
        entry = log.start()
        trajectory = out / f"attempt-{entry['index']}.traj.json"
        run_args = ["--rm", "--network=none", "--cpus=2", "--memory=4g", "--read-only", "--tmpfs", "/tmp",
                    "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{snapshot}:{REPO_MOUNT}:ro"]
        env = DockerEnvironment(image=args.image, run_args=run_args, **config["environment"])
        error, info, saved = None, {}, None
        try:
            # litellm reads the key from OPENAI_API_KEY (set in campaign), so it never enters the trajectory.
            model = get_model(f"openai/{args.model}", {**config["model"], "model_kwargs": {
                "api_base": args.api_base_url, "max_tokens": args.output_tokens},
                "litellm_model_registry": str(args.model_registry)})
            agent = DefaultAgent(model, env, **{**config["agent"], "output_path": trajectory})
            info = agent.run(TASK)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            info = {"exit_status": type(exc).__name__}
        finally:
            submitted = info.get("exit_status") == "Submitted"
            if not submitted:
                try:
                    output = env.execute({"command": f"cat {FINDINGS_FILE}"})
                    saved = output.get("output") if output.get("returncode") == 0 else None
                except Exception as exc:
                    error = (error or "") + f" (saved findings unreadable: {type(exc).__name__})"
            # Saved before cleanup, so a controller stopped from here on keeps this attempt's answer.
            save(result_path(entry["index"]), {
                "exit_status": info.get("exit_status", ""), "error": error, "trajectory": str(trajectory),
                "findings_source": "submission" if submitted else "saved_file" if saved else None,
                "submission": info.get("submission") if submitted else saved})
            env.cleanup()
        log.finish(entry, exit_status=info.get("exit_status", ""), error=error)
    results = [{**load(result_path(e["index"])), "index": e["index"], "seconds": e.get("seconds")}
               for e in log.entries if result_path(e["index"]).exists()]
    final = results[-1] if results else {"exit_status": "not_started", "submission": None, "findings_source": None}
    findings, parse_error = parse_submission(final["submission"])
    parsed = parse_error is None and isinstance(findings, list)
    return {"status": mini_status(final["exit_status"], final["findings_source"], parsed),
            "exit_status": final["exit_status"], "submitted": final["exit_status"] == "Submitted",
            "findings_source": final["findings_source"], "parsed": parsed, "attempts": results,
            "attempt_log": log.entries, "usage": mini_cost(out, args.model, log.entries), "seconds": log.seconds(),
            "parse_error": parse_error, "findings": findings if parsed else []}


def mini_status(exit_status, findings_source, parsed):
    """Terminal status of a mini-swe-agent replicate, keeping submission and parsing apart."""
    if exit_status in TRANSIENT:
        return "infrastructure_unresolved"
    if exit_status == "Submitted":
        return "complete" if parsed else "submitted_unparseable"
    if findings_source == "saved_file":
        return "stopped_with_saved_findings" if parsed else "stopped_with_unparseable_findings"
    return "stopped_without_findings"


def mini_cost(out, model, entries=()):
    """Tokens and dollars over every trajectory of a replicate, including interrupted attempts.

    Accounting is "complete" only when every started attempt left a trajectory and every request reported usage;
    otherwise the cost is a "lower_bound"."""
    p_in, p_cache, p_out = PRICES[model]
    usage = dict.fromkeys(("requests", "requests_without_usage", "prompt_tokens", "completion_tokens",
                           "cached_tokens", "reasoning_tokens"), 0)
    for path in sorted(out.glob("attempt-*.traj.json")):
        for key, value in mini_usage(load(path, {})).items():
            usage[key] += value
    usage["cost_usd"] = round(((usage["prompt_tokens"] - usage["cached_tokens"]) * p_in +
                               usage["cached_tokens"] * p_cache + usage["completion_tokens"] * p_out), 6)
    missing = [e["index"] for e in entries if not (out / f"attempt-{e['index']}.traj.json").exists()]
    usage["attempts_without_trajectory"] = missing
    usage["accounting"] = ("none" if not entries else "lower_bound" if missing or usage["requests_without_usage"]
                           else "complete")
    return usage


def is_measured(record):
    """Whether a record has metrics: a replay or escalation whose parent evidence is gone has none."""
    return "missing_evidence" not in (record.get("replay_disposition"), record.get("escalation_disposition"))


def score_run(scorer, args, repo, arm, rep, record):
    snapshot = args.work / "snapshots" / repo
    out = args.work / "runs" / arm / f"{repo}-{rep}"
    rows, invalid = normalize(record["findings"], snapshot)
    save(out / "results.json", semgrep(rows, arm))
    scored = {"final": scorer.score(repo, out / "results.json", arm), "invalid": len(invalid),
              "invalid_reasons": sorted({i["reason"] for i in invalid})}
    if arm in ("mapreduce", REPLAY_ARM, ESCALATE_ARM):
        map_rows, _ = normalize(record["map_findings"], snapshot)
        save(out / "map-results.json", semgrep(map_rows, arm))
        scored["map"] = scorer.score(repo, out / "map-results.json", arm)
    return scored


@contextlib.contextmanager
def replicate_lock(out):
    """Hold the replicate's directory for this controller, or fail if another controller holds it."""
    out.mkdir(parents=True, exist_ok=True)
    with open(out / ".lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"{out} is in use by another controller") from None
        yield


def run_job(args, bench, scorer, repo, arm, rep):
    out = args.work / "runs" / arm / f"{repo}-{rep}"
    with replicate_lock(out):
        run_replicate(args, bench, scorer, repo, arm, rep, out)


def run_replicate(args, bench, scorer, repo, arm, rep, out):
    record_path = out / "record.json"
    if record_path.exists():
        return
    snapshot = prepare(bench, args.work, repo)
    started = time.time()
    if arm in EXTERNAL_ARMS:
        record = run_external(args, snapshot, out, arm)
    else:
        record = {"mapreduce": run_amr, "agent-code-single": run_single, "mini-swe-agent": run_mini}[arm](
            args, snapshot, out)
    record.update({"repo": repo, "arm": arm, "repetition": rep, "started": started,
                   "model": args.cc_model if arm == CLAUDE_ARM else args.model,
                   "harness_commit": args.harness_commit, "harness_dirty": args.harness_dirty,
                   "runner_sha256": sha256_file(__file__), "agent_sha256": args.agent_sha256,
                   "snapshot_commit": load(args.work / "snapshots" / f"{repo}.json", {}).get("commit_sha")})
    record["scores"] = score_run(scorer, args, repo, arm, rep, record)
    save(record_path, record)
    final = record["scores"]["final"]
    print(f"{arm} {repo}-{rep} {record['status']} recall={final['recall']:.3f} tp={final['tp']} fp={final['fp']} "
          f"cost=${record['usage']['cost_usd']:.3f} {record['seconds']}s", flush=True)


def package_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def benchmark_identity(bench):
    """The benchmark revision that defines the labels and the scorer."""
    git = lambda *cmd: subprocess.run(["git", "-C", str(bench.root), *cmd], capture_output=True,
                                      text=True).stdout.strip()
    return {"ground_truth_hash": bench.verify(), "benchmark_version": bench.manifest["benchmark_version"],
            "benchmark_commit": git("rev-parse", "HEAD"), "benchmark_dirty": bool(git("status", "--porcelain")),
            "manifest_sha256": sha256_file(bench.root / "benchmark-manifest.json")}


def check_benchmark(work, bench):
    """Refuse to score against a benchmark revision other than the one the work directory was run with."""
    recorded = load(work / "settings.json")
    if recorded is None:
        raise SystemExit(f"No settings.json in {work}")
    current = benchmark_identity(bench)
    changed = sorted(k for k in current if recorded.get(k) != current[k])
    if changed:
        raise SystemExit(f"The benchmark checkout differs from the one this work directory used: {changed}")


def adapters_sha256():
    """Content hash of the worker adapters (harnesses/**/*.py and *.js without tests), which the external arms run."""
    digest = hashlib.sha256()
    for path in sorted(p for p in HARNESSES.rglob("*") if p.suffix in (".py", ".js") and p.is_file()
                       and not p.name.startswith("test_") and "__pycache__" not in p.parts):
        digest.update(path.relative_to(HARNESSES).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def identity(args):
    """Settings that must not change within one work directory."""
    return {"model": args.model, "api_base_url": args.api_base_url, "output_tokens": args.output_tokens,
            "task_sha256": hashlib.sha256(TASK.encode()).hexdigest(), "amr_settings": amr_settings(args),
            "map_concurrency": args.map_concurrency, "single_turns": args.single_turns,
            "retries": args.retries, **({"protocol": "fixed"} if args.protocol == "fixed" else {}),
            **({"planner_model": args.planner_model} if getattr(args, "planner_model", None) else {}),
            "agent_sha256": args.agent_sha256, "harness_commit": args.harness_commit,
            "harness_dirty": args.harness_dirty,
            "runner_sha256": sha256_file(__file__),
            "mini_config_sha256": sha256_file(args.mini_config),
            "registry_sha256": sha256_file(args.model_registry),
            "adapters_sha256": adapters_sha256(), "cc_model": args.cc_model, "arm_worker_args": args.arm_worker_args,
            "mini_swe_agent_version": package_version("mini-swe-agent"),
            "litellm_version": package_version("litellm"),
            "image_id": subprocess.run(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"],
                                       capture_output=True, text=True).stdout.strip()}


def campaign(args):
    duplicates = sorted({x for x in [*args.repos, *args.arms] if [*args.repos, *args.arms].count(x) > 1})
    if duplicates:
        raise SystemExit(f"Repeated --repos or --arms values: {duplicates}")
    bench = Benchmark(args.realvuln)
    git = lambda *cmd: subprocess.run(["git", "-C", str(HERE), *cmd], capture_output=True, text=True).stdout.strip()
    args.harness_commit, args.harness_dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    if args.harness_dirty and not args.allow_dirty:
        raise SystemExit("The harness checkout has uncommitted changes. Commit them, or pass --allow-dirty for a pilot.")
    args.agent_sha256 = sha256_file(args.agent)
    unset = sorted({arm_key_env(args, arm) for arm in args.arms} - {k for k, v in os.environ.items() if v})
    if unset:
        raise SystemExit(f"Not set: {unset}")
    settings = {**identity(args), **benchmark_identity(bench)}
    recorded = load(args.work / "settings.json")
    if recorded is not None and recorded != settings:
        changed = sorted(k for k in settings if recorded.get(k) != settings[k])
        raise SystemExit(f"Settings changed since this work directory started: {changed}")
    save(args.work / "settings.json", settings)
    for repo in args.repos:
        prepare(bench, args.work, repo)
    if "mini-swe-agent" in args.arms:
        os.environ["OPENAI_API_KEY"] = os.environ[args.api_key_env]
    scorer = Scorer(bench)
    jobs = planned_jobs(args)
    manifest = load(args.work / "campaign.json", [])
    manifest.append({"started_at": round(time.time()), "seed": args.seed, "amr_workers": args.amr_workers,
                     "mini_workers": args.mini_workers, "jobs": [list(job) for job in jobs]})
    save(args.work / "campaign.json", manifest)
    agent_pool = ThreadPoolExecutor(args.amr_workers)
    container_pool = ThreadPoolExecutor(args.mini_workers)
    pools = {**dict.fromkeys(ALL_ARMS, agent_pool), "mini-swe-agent": container_pool, BOARD_ARM: container_pool}
    futures = [pools[arm].submit(run_job, args, bench, scorer, repo, arm, rep) for repo, arm, rep in jobs]
    failures = 0
    for future in futures:
        try:
            future.result()
        except Exception as exc:
            failures += 1
            print(f"job failed: {type(exc).__name__}: {exc}", flush=True)
    for pool in set(pools.values()):
        pool.shutdown()
    summarize(args, bench, scorer)
    if failures:
        raise SystemExit(f"{failures} jobs failed")


def repetitions(args, repo, arm):
    """Replicates of one arm on one repository, fixed before the campaign starts: from --repetitions-file when it
    names the arm, else --mini-repetitions-file or --mini-repetitions for mini-swe-agent, else --repetitions."""
    counts = load(args.repetitions_file) if getattr(args, "repetitions_file", None) else {}
    if arm in counts:
        count = counts[arm].get(repo)
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise SystemExit(f"{args.repetitions_file} has no count for {arm} on {repo}")
        return count
    if arm != "mini-swe-agent":
        return args.repetitions
    if args.mini_repetitions_file:
        counts = load(args.mini_repetitions_file)
        if repo not in counts:
            raise SystemExit(f"{args.mini_repetitions_file} has no count for {repo}")
        return counts[repo]
    return args.mini_repetitions or args.repetitions


def planned_jobs(args):
    """Every (repo, arm, repetition) of the campaign, in an order shuffled with a recorded seed, so that queue
    position and the provider load it meets do not follow the repository or arm."""
    jobs = [(repo, arm, rep) for repo in args.repos for arm in args.arms
            for rep in range(1, repetitions(args, repo, arm) + 1)]
    random.Random(args.seed).shuffle(jobs)
    return jobs


def missing_jobs(work):
    """Jobs planned by any campaign invocation that have no record yet."""
    planned = {tuple(job) for invocation in load(work / "campaign.json", []) for job in invocation["jobs"]}
    return sorted(job for job in planned if not (work / "runs" / job[1] / f"{job[0]}-{job[2]}" / "record.json").exists())


def mean_cost_by_repo(records):
    """Cost of one baseline replicate per repository: the mean over the given replicates. A failed replicate counts
    with its cost."""
    costs = {}
    for record in records:
        costs.setdefault(record["repo"], []).append(record["usage"]["cost_usd"])
    return {repo: sum(values) / len(values) for repo, values in costs.items()}


def baseline_costs(work, arm="mapreduce"):
    return mean_cost_by_repo(load(path) for path in sorted((Path(work) / "runs" / arm).glob("*/record.json")))


def pool_sizes(baseline, mean_costs, repos=()):
    """Runs per pooled arm and repository, for --repetitions-file.

    The budget curve gives a pooled arm 0.25 to POOL_MULTIPLE times one baseline replicate's cost on a repository, and
    pools the arm's runs in repetition order while they fit. Each arm therefore gets enough runs for its expected
    spend, at its mean cost per run, to reach POOL_MULTIPLE times that cost: ceil(POOL_MULTIPLE * baseline / mean),
    at least 1 and at most MAX_POOLED_RUNS. Runs cheaper than their mean can leave the top budget short; raising a
    count later only adds repetitions after the existing ones."""
    missing = sorted(set(repos) - set(baseline))
    if missing:
        raise SystemExit(f"No baseline replicate for {missing}")
    bad = sorted(arm for arm, cost in mean_costs.items() if not cost > 0)
    if bad:
        raise SystemExit(f"Mean cost per run must be positive: {bad}")
    return {arm: {repo: min(MAX_POOLED_RUNS, max(1, math.ceil(round(POOL_MULTIPLE * baseline[repo] / cost, 9))))
                  for repo in sorted(repos or baseline)}
            for arm, cost in sorted(mean_costs.items())}


def summarize(args, bench, scorer=None):
    scorer = scorer or Scorer(bench)
    rows = []
    for path in sorted((args.work / "runs").glob("*/*/record.json")):
        record = load(path)
        measured = is_measured(record)
        if measured:
            record["scores"] = score_run(scorer, args, record["repo"], record["arm"], record["repetition"], record)
            save(path, record)
        final = record["scores"]["final"] if measured else {}
        labels = sum(1 for f in load(bench.ground_truth(record["repo"]))["findings"]
                     if f.get("is_vulnerable") and not scorer.is_non_scoring(f))
        meta = load(args.work / "snapshots" / f"{record['repo']}.json", {})
        rows.append({"repo": record["repo"], "arm": record["arm"], "repetition": record["repetition"],
                     "status": record["status"], "measured": measured, "language": meta.get("language"),
                     "authorship": meta.get("authorship"), "files": meta.get("files"), "labels": labels,
                     "cost_usd": record["usage"]["cost_usd"] if measured else None, "seconds": record["seconds"],
                     "findings_submitted": len(record["findings"]), **{
                         key: final.get(key) for key in
                         ("tp", "fp", "fn", "ns", "precision", "recall", "f3_score", "location_recall")},
                     "invalid_findings": record["scores"]["invalid"] if measured else None,
                     "map_recall": record["scores"].get("map", {}).get("recall") if measured else None,
                     "shards": record.get("shards"), "worker_failures": record.get("worker_failures"),
                     "coverage": record.get("coverage"), "accounting": record["usage"].get("accounting"),
                     "attempts_used": len(record.get("attempt_log") or record.get("attempts") or []),
                     "exit_status": record.get("exit_status"), "replay_disposition": record.get("replay_disposition"),
                     "escalation_disposition": record.get("escalation_disposition"),
                     "matched_labels": final.get("matched_labels")})
    save(args.work / "summary.json", rows)
    save(args.work / "curve.json", spend_curve(rows))
    missing = missing_jobs(args.work)
    save(args.work / "missing.json", missing)
    print(f"Wrote {len(rows)} runs to {args.work / 'summary.json'} and the spend curve to {args.work / 'curve.json'}; "
          f"{len(missing)} planned job(s) have no record (missing.json)")


def spend_curve(rows):
    """Union recall of replicates 1..k of each arm against their summed cost, per repository.

    Replicates are taken in repetition order, which is fixed before any result is known. The curve stops before the
    first missing or unmeasured repetition, so a failed replicate never lets a later one stand in for it. A point's
    cost is a lower bound once any included replicate has incomplete accounting.
    """
    by_key = {}
    for row in rows:
        by_key.setdefault((row["repo"], row["arm"]), {})[row["repetition"]] = row
    curve = {}
    for (repo, arm), reps in sorted(by_key.items()):
        points, labels, spent, complete = [], set(), 0.0, True
        k = 1
        while k in reps and reps[k].get("measured", True):
            row = reps[k]
            labels |= set(row["matched_labels"])
            spent += row["cost_usd"]
            complete &= row["accounting"] == "complete"
            points.append({"replicates": k, "cost_usd": round(spent, 6), "cost_is_lower_bound": not complete,
                           "union_recall": round(len(labels) / max(row["labels"], 1), 4), "labels": sorted(labels)})
            k += 1
        missing = k if k <= max(reps) else None
        curve.setdefault(repo, {})[arm] = {"points": points, "missing_repetition": missing}
    return curve


def table(args):
    """Mean recall, precision, cost and minutes per repository and arm over measured replicates, with the number of
    measured replicates out of all recorded ones."""
    rows = load(args.work / "summary.json", [])
    by_repo = {}
    for row in rows:
        by_repo.setdefault(row["repo"], {}).setdefault(row["arm"], []).append(row)
    mean = lambda values: sum(values) / len(values) if values else float("nan")
    shown = [arm for arm in (*ALL_ARMS, REPLAY_ARM, ESCALATE_ARM) if any(arm in arms for arms in by_repo.values())]
    print(f"{'repository':48s} {'labels':>6s} | " +
          " | ".join(f"{arm}: n    recall prec  cost   min" for arm in shown))
    for repo, arms in sorted(by_repo.items()):
        cells = []
        for arm in shown:
            runs = arms.get(arm, [])
            done = [r for r in runs if r.get("measured", True)]
            cells.append(f"{'':>{len(arm) - 3}s}{len(done)}/{len(runs)} {mean([r['recall'] for r in done]):6.3f} "
                         f"{mean([r['precision'] for r in done]):5.3f} {mean([r['cost_usd'] for r in done]):5.2f} "
                         f"{mean([r['seconds'] for r in done]) / 60:5.0f}" if runs else f"{'-':>{len(arm) + 26}s}")
        labels = next(iter(arms.values()))[0]["labels"]
        print(f"{repo:48s} {labels:6d} | " + " | ".join(cells))


def pair(text, kind):
    """KEY=VALUE from the command line, with the value converted by `kind`."""
    key, sep, value = text.partition("=")
    if not sep or not key:
        raise SystemExit(f"Expected KEY=VALUE, got {text!r}")
    try:
        return key, kind(value)
    except ValueError:
        raise SystemExit(f"Bad value in {text!r}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["prepare", "run", "score", "table", "replay-reduce", "escalate",
                                            "size-pools"])
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln benchmark checkout")
    parser.add_argument("--work", type=Path, required=True, help="Durable work directory outside the repository")
    parser.add_argument("--repos", nargs="+", default=[])
    parser.add_argument("--arms", nargs="+", choices=ALL_ARMS, default=list(ARMS))
    parser.add_argument("--repetitions", type=int, default=3, help="Replicates per agent-code arm")
    parser.add_argument("--mini-repetitions", type=int, help="Replicates of mini-swe-agent (default: --repetitions)")
    parser.add_argument("--mini-repetitions-file", type=Path,
                        help="JSON object of mini-swe-agent replicates per repository; overrides --mini-repetitions")
    parser.add_argument("--repetitions-file", type=Path,
                        help="JSON {arm: {repository: replicates}} (see size-pools); overrides the other counts for "
                             "the arms it names")
    parser.add_argument("--parent", type=Path,
                        help="escalate: finished MapReduce work directory to escalate, only read (default: --work)")
    parser.add_argument("--arm-cost", action="append", default=[], metavar="ARM=USD",
                        help="size-pools: mean cost of one run of a pooled arm; repeat per arm")
    parser.add_argument("--out", type=Path, help="size-pools: where to write the repetitions file")
    parser.add_argument("--seed", type=int, default=20261120, help="Seed of the shuffled job order")
    parser.add_argument("--single-turns", type=int, default=84,
                        help="Turn limit of the agent-code single agent; completion mode allows two continuations")
    parser.add_argument("--allow-dirty", action="store_true",
                        help="Run from a checkout with uncommitted changes (pilot runs only)")
    parser.add_argument("--agent", type=Path, help="Release build of the agent binary")
    parser.add_argument("--model", default="deepseek-ai/DeepSeek-V4.1-Flash-1017", choices=sorted(PRICES))
    parser.add_argument("--planner-model", choices=sorted(set(OVERSEER_PRICES) - set(PRICES)),
                        help="mapreduce: model of the first-pass planner (opt-in; --model otherwise)")
    parser.add_argument("--api-base-url", default="https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY", help="Environment variable holding the API key")
    parser.add_argument("--output-tokens", type=int, default=16384)
    parser.add_argument("--protocol", choices=("frozen", "fixed"), default="frozen",
                        help="frozen: the 2026-11-23 settings; fixed: FIXED_AMR_SETTINGS and a single-agent report turn")
    parser.add_argument("--map-concurrency", type=int, default=16, help="Model requests in flight per scan")
    parser.add_argument("--retries", type=int, default=2, help="Resumes or restarts after an unfinished attempt")
    parser.add_argument("--amr-workers", type=int, default=8, help="Concurrent MapReduce scans")
    parser.add_argument("--mini-workers", type=int, default=4, help="Concurrent mini-swe-agent containers")
    parser.add_argument("--mini-config", type=Path, default=HERE / "mini_swe_agent.yaml")
    parser.add_argument("--model-registry", type=Path, help="litellm model registry JSON with prices")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--cc-model", default="claude-haiku-5-5", help="Model of the cc-haiku-single arm")
    parser.add_argument("--claude-key-env", default="ANTHROPIC_API_KEY",
                        help="Environment variable holding the Claude API key of cc-haiku-single")
    parser.add_argument("--delm-key-env", default="DELM_SAIL_API_KEY",
                        help="Environment variable holding the Sail key of the delm arm")
    parser.add_argument("--arm-worker-arg", action="append", default=[], metavar="ARM=VALUE",
                        help="Adapter argument added to one outside-harness arm's workers, e.g. "
                             "pi-single=--binary pi-single=/path/to/pi; repeat in order")
    args = parser.parse_args()
    args.work = args.work.resolve()
    args.arm_worker_args = {}
    for arm, value in (pair(text, str) for text in args.arm_worker_arg):
        if arm not in EXTERNAL_ARMS:
            raise SystemExit(f"--arm-worker-arg names {arm}, which is not an outside-harness arm")
        args.arm_worker_args.setdefault(arm, []).append(value)
    bench = Benchmark(args.realvuln)
    if args.command == "prepare":
        bench.verify()
        for repo in args.repos:
            prepare(bench, args.work, repo)
    elif args.command == "run":
        if not args.agent or not args.model_registry:
            raise SystemExit("run needs --agent and --model-registry")
        args.agent, args.model_registry = args.agent.resolve(), args.model_registry.resolve()
        campaign(args)
    elif args.command == "replay-reduce":
        if not args.agent or not os.environ.get(args.api_key_env):
            raise SystemExit(f"replay-reduce needs --agent and {args.api_key_env}")
        args.agent = args.agent.resolve()
        check_benchmark(args.work, bench)
        replay_reduce(args, bench, Scorer(bench))
        summarize(args, bench)
    elif args.command == "escalate":
        if not args.agent or not os.environ.get(args.api_key_env):
            raise SystemExit(f"escalate needs --agent and {args.api_key_env}")
        args.agent, args.parent = args.agent.resolve(), (args.parent or args.work).resolve()
        check_benchmark(args.parent, bench)
        escalate(args, bench, Scorer(bench))
        summarize(args, bench)
    elif args.command == "size-pools":
        costs = dict(pair(value, float) for value in args.arm_cost)
        unknown = sorted(arm for arm in costs if arm not in ALL_ARMS or arm == "mapreduce")
        if unknown or not costs or not args.out:
            raise SystemExit(f"size-pools needs --out and --arm-cost for pooled arms (not {unknown})")
        sizes = pool_sizes(baseline_costs(args.work), costs, args.repos)
        save(args.out, sizes)
        print(json.dumps(sizes, indent=2))
    elif args.command == "score":
        check_benchmark(args.work, bench)
        summarize(args, bench)
    else:
        table(args)


if __name__ == "__main__":
    main()
