#!/usr/bin/env python3
"""Run agent-code scans on one-needle CVE cases, and score them.

    run    scan each case with one arm; one record per arm, case and replicate
    preview  for an arm with `stage2_from`, render its Stage-2 prompts on the source's finished first pass with
           `--escalate-preview`, against a dead endpoint, into `previews/` of the work directory, and print what
           Stage 2 would run per case. No model call, no bill, no record
    score  check every record against the case's gold files and lines, find the stage where a missed needle was
           lost, ask the root-cause judge, and write summary.json and table.txt

The scanner gets the exported snapshot and RealVuln's frozen task, word for word. Nothing about the case reaches it:
no CWE, no advisory, no file name. The commands, settings, model and endpoint are those of
[`evals/realvuln/realvuln.py`](../realvuln/realvuln.py), which this file imports.

An arm is an entry of [`arms.json`](arms.json):
    kind         "mapreduce" or "single"
    extra        extra `agent security-scan` flags
    agent        another agent binary than --agent (a path, or a name under --bin)
    plan_only    stop once the plan and its shard list are written (`--plan-only`): no Map, no Reduce. What a
                 planner selects and how its plan ranks files can then be read without paying for a scan
    plan_from    reuse the plan of this arm's replicate of the same case, so the two differ only in what follows
    plan_rep     with plan_from: always that replicate's plan, whatever this arm's replicate number
    expand_from  resume this arm's finished replicate and add Map shards for the files no selector matched
                 (`--expand-coverage`); the first-pass shards are kept as they were and Reduce runs again
    stage2_from  resume the final attempt of this arm's finished replicate of the same case with this arm's
                 settings: the Map records are reused, so only Stage 2 (escalation) and Reduce run. The two arms
                 need the same Map settings. A retry resumes this arm's own last attempt
    stage2_rep   with stage2_from: always that replicate, whatever this arm's replicate number
    reduce_from  run only Reduce again (`--replay-reduce`), with this arm's reducer flags, on the Map findings of
                 this arm's finished replicate of the same case; every attempt replays that source again
    reduce_rep   with reduce_from: always that replicate, whatever this arm's replicate number
    map_context  a file whose text goes into every Map prompt (`--map-context-file`); `{work}` and `{case}` in the
                 path are filled in, and other relative paths are taken from this directory
    files        with plan_from: replace that plan's selectors by whole-file selectors, one shard per file.
                 "signals:N" takes the N files the plan's selectors matched most often, and "signals:A-B" the
                 files ranked A to B: a re-read routed by the plan alone, so it runs on top of a first pass that
                 was stopped. A plan holds 32 selectors, so one arm takes at most 32 files; a second arm takes
                 the next ranks. "flagged:ARM:N" (or "flagged:ARM:A-B") takes the files in which that arm's
                 Map stage wrote a finding in the same replicate, most findings first: a second stage that
                 escalates what a cheap pass flagged. Several arms are joined with "+". "quiet:N" takes the N
                 files the first pass was assigned, read and flagged
                 nothing in, most selector matches first: a re-read routed by the ledger, which needs a finished
                 first pass. "gold" takes the needles' own files; it
                 uses the answer, so it is a probe of recognition and never a method. "gold-signals" keeps the
                 plan's own selectors and restricts them to the needles' files: the shards the plan queued for
                 the needle, without the rest of the scan. It measures the Map stage on needles at a few percent
                 of a scan's cost; it says nothing about findings elsewhere or about Reduce.
    harness      run workers on a harness preset (`--harness`), in a clean environment, e.g. "cc" for Claude Code
    model        another model than --model; a Claude model's tokens are priced at list (LIST_PRICES)
    effort       with harness "cc": the effort level. Without one, `claude -p` answers without thinking.
    settings     replace scan settings, e.g. {"--batch-size": "1"}
    output_tokens  another output-token cap per request than --output-tokens (in-process workers)
    task         replace the frozen task text
"""

import argparse
import json
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
for sibling in ("realvuln", "ledger", "judge"):
    sys.path.insert(0, str(HERE.parent / sibling))
import ledger as L  # noqa: E402
import realvuln as RV  # noqa: E402

LINE_TOLERANCE = 10  # RealVuln's matcher tolerance, reused for the mechanical line check
REPO_ROOT = HERE.parents[1]
SETTINGS = dict(zip(RV.AMR_SETTINGS[::2], RV.AMR_SETTINGS[1::2]))
# Dollars per million tokens (input, cached input, output, cache write) at list, recovered from the claude CLI's
# own cost report by claude_prices.py on 2026-11-29. Scans through the `cc` harness run on a subscription, so
# nothing is billed; pricing their tokens at list puts them on the same dollar axis as the others.
LIST_PRICES = {"claude-haiku-5-5": (0.10, 0.01, 0.50, 0.20), "claude-sonnet-5-5": (2.0, 0.10, 10.0, 4.0),
               "claude-fable-5-2": (8.0, 0.20, 40.0, 16.0)}
U64_MAX = 18446744073709551615


def load(path, default=None):
    return RV.load(path, default)


def cases_of(args):
    manifest = load(args.cases)
    wanted = [c for c in manifest["cases"] if c["split"] in args.splits]
    wanted.sort(key=lambda c: (args.splits.index(c["split"]), c["order"]))
    if args.only:
        wanted = [c for c in wanted if c["id"] in args.only]
    return wanted[:args.limit] if args.limit else wanted


def scan_args(args, arm):
    agent = arm.get("agent") or args.agent
    agent = Path(agent) if "/" in str(agent) else Path(args.bin) / str(agent)
    return SimpleNamespace(agent=agent.resolve(), api_base_url=args.api_base_url, model=arm.get("model") or args.model,
                           output_tokens=arm.get("output_tokens") or args.output_tokens,
                           map_concurrency=arm.get("concurrency") or args.map_concurrency,
                           retries=args.retries, api_key_env=args.api_key_env, single_turns=args.single_turns,
                           harness_python=args.harness_python)


def command(sargs, snapshot, art, arm):
    """The scan command of one attempt, before its plan or task arguments."""
    settings = [part for pair in {**SETTINGS, **arm.get("settings", {})}.items() for part in pair]
    if not arm.get("harness"):
        return [*RV.agent_command(sargs, snapshot, art), *settings, *arm.get("extra", [])]
    cmd = [sargs.agent, "--api-base-url", "http://127.0.0.1:9/v1", "--model", sargs.model, "security-scan", snapshot,
           "--completion", "--format", "json", "--max-concurrency", str(sargs.map_concurrency), "--artifacts", art,
           *settings, *arm.get("extra", []), "--harness", arm["harness"], "--harnesses-dir", REPO_ROOT / "harnesses",
           "--harness-python", sargs.harness_python, "--worker-arg=--transcripts",
           # Not `attempt-N-transcripts`: realvuln.attempt_dirs would take that for an attempt directory.
           f"--worker-arg={Path(art).parent / ('transcripts-' + Path(art).name.rpartition('-')[2])}"]
    if arm.get("effort"):
        cmd += ["--worker-arg=--effort", f"--worker-arg={arm['effort']}"]
    return cmd


def run_attempt(sargs, cmd, log_path, arm):
    """Run one attempt. A harness arm gets a clean environment and a dead endpoint, so that only the harness's own
    sign-in can pay for it and nothing of this session's environment reaches the worker CLI."""
    log_path = Path(log_path)
    if arm.get("harness"):
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG") if k in os.environ}
        env["AGENT_CODE_API_KEY"] = "unused"
        cwd = REPO_ROOT
    else:
        env, cwd = {**os.environ, "AGENT_CODE_API_KEY": os.environ[sargs.api_key_env]}, None
    if GUARD is not None:
        return GUARD.launch(log_path.parent, cmd, log_path, env, cwd)
    with open(log_path, "wb") as log:
        return subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, env=env,
                              cwd=cwd).returncode


def usage_of(out, model, attempts):
    """Cost and tokens of a replicate. A model without a billed price is priced at list from its worker records."""
    if model in RV.PRICES:
        return RV.amr_cost(RV.attempt_dirs(out), model, attempts)
    price, seen = LIST_PRICES[model], set()
    totals = dict.fromkeys(("input", "cached_input", "output", "cache_creation"), 0)
    for art in RV.attempt_dirs(out):
        for pattern in RV.RECORD_PATTERNS:
            for path in sorted(art.glob(pattern)):
                data = load(path, {})
                usage = data.get("usage") or {}
                key = data.get("execution_id") or (path.name, json.dumps(usage, sort_keys=True))
                if data.get("reused_from") or key in seen:
                    continue
                seen.add(key)
                for field in totals:
                    totals[field] += usage.get(field) or 0
    dollars = sum(totals[f] * p for f, p in zip(("input", "cached_input", "output", "cache_creation"), price)) / 1e6
    return {"cost_usd": round(dollars, 6), **{f"{k}_tokens": v for k, v in totals.items()},
            "accounting": "list_price", "attempts": [p.name for p in RV.attempt_dirs(out)]}


def dollars(usage, model):
    """What one worker record's tokens cost: billed for a billed model, list price for a Claude model."""
    usage = usage or {}
    if model in RV.PRICES:  # dollars per token
        return sum((usage.get(f) or 0) * p for f, p in zip(("input", "cached_input", "output"), RV.PRICES[model]))
    return sum((usage.get(f) or 0) * p for f, p in zip(("input", "cached_input", "output", "cache_creation"),
                                                       LIST_PRICES[model])) / 1e6


def file_plan(base_plan, files, out, first_rank=1):
    """A copy of a plan whose selectors assign exactly `files`, each whole, as the recognition probe does.

    Selector `file-K` holds the file ranked K, so a shard's ID says where its file stood in the ranking.
    """
    plan = load(base_plan)
    plan["max_file_bytes"] = U64_MAX
    plan["decomposition"] = {
        "selectors": [{"id": f"file-{first_rank + index}", "purpose": "File assigned for investigation.",
                       "languages": [], "path_prefix": path, "matcher": {"kind": "lexical", "pattern": r"\A"}}
                      for index, path in enumerate(files)],
        "limitations": "Assigns whole files chosen from the first pass."}
    RV.save(out / "plan-files.json", plan)
    RV.save(out / "plan-files-note.json", {"first_rank": first_rank, "files": list(files)})
    return out / "plan-files.json"


def broken_selectors(batches):
    """Selectors with two zero-width matches on one line of a file: they matched the empty string everywhere."""
    seen, broken = set(), set()
    for batch in batches:
        for signal in batch["signals"]:
            span = signal.get("byte_range")
            if span and span[0] == span[1]:
                place = (signal["selector_id"], signal["file"], signal.get("line"))
                broken.update({signal["selector_id"]} if place in seen else ())
                seen.add(place)
    return broken


def signal_counts(base_attempt):
    """Selector matches per file in a plan's shards: one per file, selector and line.

    A selector that matched the empty string everywhere is left out, as plan validation now rejects it; it would
    rank files by their length.
    """
    batches = load(Path(base_attempt) / "shards.json", [])
    broken, seen, counts = broken_selectors(batches), set(), {}
    for batch in batches:
        for signal in batch["signals"]:
            key = (signal["file"], signal["selector_id"], signal.get("line"))
            if signal["selector_id"] not in broken and key not in seen:
                seen.add(key)
                counts[signal["file"]] = counts.get(signal["file"], 0) + 1
    return counts


def assignable(path):
    """Whether a plan's path prefix can name this file: plan validation refuses components that start with a dot."""
    return len(path) <= 512 and not any(part.startswith(".") for part in Path(path).parts)


def signal_files(base_attempt, first, last):
    """The files ranked `first` to `last` by selector matches in a first pass's plan: most matches first, then path.

    The ranking needs the plan and its shard list only, both written before the Map stage starts.
    """
    counts = signal_counts(base_attempt)
    order = sorted((path for path in counts if assignable(path)), key=lambda path: (-counts[path], path))
    return order[first - 1:last]


def flagged_files(run_dirs, snapshot, first, last):
    """The files ranked `first` to `last` among those in which the Map stage of these scans wrote a finding: most
    findings first, then path. Only files that are in the snapshot and that a plan's path prefix can name."""
    import mapstage as MS  # mapstage imports this module; by the time an arm runs both are loaded

    counts = {}
    for run_dir in run_dirs:
        for shard in (MS.shard_table(run_dir, snapshot) or {}).values():
            for finding in shard["findings"]:
                counts[finding["file"]] = counts.get(finding["file"], 0) + 1
    usable = [path for path in counts if assignable(path) and (Path(snapshot) / path).is_file()]
    return sorted(usable, key=lambda path: (-counts[path], path))[first - 1:last]


def file_range(spec):
    """"signals:30" -> (1, 30); "signals:11-30" -> (11, 30); "flagged:arm:32" -> (1, 32)."""
    text = spec.rsplit(":", 1)[1]
    first, _, last = text.rpartition("-")
    first, last = int(first or 1), int(last)
    if not 1 <= first <= last or last - first >= 32:
        raise ValueError(f"{spec}: ranks must be 1 or more, in order, and at most 32 files")
    return first, last


def signal_plan(base_attempt, files, out):
    """A copy of a plan that keeps, for `files` only, the selectors that matched them: the Map work the plan queued
    for those files, without the rest of the scan. None if no selector matched any of them.

    A Map worker does not depend on any other, so what these shards flag is what the whole scan's shards for the
    same files would flag. A selector is repeated once per file it matched, under its own ID for the first file.
    A selector with two zero-width matches on one line matched the empty string everywhere; it is left out, as plan
    validation now rejects it.
    """
    plan, wanted = load(Path(base_attempt) / "plan.json"), set(files)
    batches, matched = load(Path(base_attempt) / "shards.json", []), {}
    for batch in batches:
        for signal in batch["signals"]:
            if signal["file"] in wanted:
                key = (signal["selector_id"], signal["file"])
                matched[key] = matched.get(key, 0) + 1
    # Over the needles' files only, as before: a selector is judged by what it did on the files this plan keeps.
    broken = broken_selectors([{"signals": [sig for sig in batch["signals"] if sig["file"] in wanted]}
                               for batch in batches])
    selectors, dropped = [], sorted(broken)
    for spec in plan["decomposition"]["selectors"]:
        hits = [path for path in sorted(wanted) if (spec["id"], path) in matched and spec["id"] not in broken]
        for index, path in enumerate(hits):
            selectors.append({**spec, "id": spec["id"] if index == 0 else f"{spec['id']}.f{index + 1}",
                              "path_prefix": path})
    if not selectors:
        return None
    if len(selectors) > 32:  # a plan holds at most 32 selectors: keep the ones with the most matches
        by_hits = sorted(selectors, key=lambda sel: -matched[(sel["id"].split(".f")[0], sel["path_prefix"])])
        dropped += sorted(sel["id"] for sel in by_hits[32:])
        selectors = [sel for sel in selectors if sel in by_hits[:32]]
    plan["decomposition"] = {"selectors": selectors,
                             "limitations": plan["decomposition"].get("limitations", "")[:4096]}
    RV.save(out / "plan-signals.json", plan)
    RV.save(out / "plan-signals-note.json", {"files": sorted(wanted), "selectors": len(selectors),
                                             "left_out": dropped})
    return out / "plan-signals.json"


def quiet_files(base_attempt, snapshot, count):
    """Files the first pass was assigned, read and flagged nothing in: most selector matches first, then path."""
    built = L.build(base_attempt, snapshot)
    quiet = [(-(entry.get("signals") or 0), path) for path, entry in (built or {"files": {}})["files"].items()
             if entry.get("assigned") and entry.get("read") and not entry.get("flagged")]
    return [path for _, path in sorted(quiet)[:count]]


def complete_source(work, source_arm, case_id, rep):
    """The final attempt directory of `source_arm`'s replicate of a case, or None and why it cannot be reused."""
    source = Path(work) / "runs" / source_arm / f"{case_id}-{rep}"
    record = load(source / "record.json")
    if record is None:
        return None, f"{source_arm} has no finished scan for it"
    # A source that did not complete would be finished by this arm's workers, billed to this arm.
    if record.get("status") != "complete":
        return None, f"{source_arm} finished as {record.get('status')!r}, not complete"
    attempts = RV.attempt_dirs(source)
    final = attempts[-1] if attempts else None
    if final is None or not (final / "report.json").exists() or not (final / "plan.json").exists():
        return None, f"{source_arm} wrote no report and plan to resume"
    return final, None


def stage2_source(work, arm, case_id, rep):
    """The attempt directory a `stage2_from` arm resumes, or None and why it cannot start."""
    return complete_source(work, arm["stage2_from"], case_id, arm.get("stage2_rep") or rep)


def reduce_source(work, arm, case_id, rep):
    """The attempt directory whose Map findings a `reduce_from` arm reduces again, or None and why not."""
    source, reason = complete_source(work, arm["reduce_from"], case_id, arm.get("reduce_rep") or rep)
    if source is not None and not (source / "map-findings.json").exists():
        return None, f"{arm['reduce_from']} wrote no Map findings to reduce"
    return source, reason


def resume_args(planned, plan, task, expand=None, stage2=None, replay=None):
    """The plan and resume arguments of the next attempt. `planned` is this replicate's attempts with a plan."""
    if replay:
        return ["--plan", replay / "plan.json", "--replay-reduce", replay]
    if expand:
        return ["--plan", expand / "plan.json", "--resume-from", expand, "--expand-coverage"]
    if planned:
        return ["--plan", planned[-1] / "plan.json", "--resume-from", planned[-1]]
    if stage2:
        return ["--plan", stage2 / "plan.json", "--resume-from", stage2]
    if plan:
        return ["--plan", plan]
    return ["--task-file", task]


def run_amr(sargs, snapshot, out, arm, plan, context=None, expand=None, stage2=None, replay=None):
    """One MapReduce replicate, as realvuln.run_amr, with the arm's flags.

    `plan` replays a given plan. `expand` is a finished attempt directory to extend with `--expand-coverage`: every
    attempt then starts again from that directory, as in the second-pass pilot. `stage2` is a finished attempt
    directory whose Map records the first attempt reuses; later attempts resume this replicate's own.
    """
    task = out / "task.txt"
    task.write_text(arm.get("task") or RV.TASK)
    log = RV.AttemptLog(out / "history.json", sargs.retries + 1,
                        [int(p.name.split("-")[1]) for p in RV.attempt_dirs(out)],
                        lambda index: {"status": RV.scan_status(out / f"attempt-{index}")})
    terminal = RV.TERMINAL | ({"planned"} if arm.get("plan_only") else set())
    while log.remaining() and not any(entry.get("status") in terminal for entry in log.entries):
        # A plan-only attempt that failed left no plan worth keeping, so the next one plans again.
        planned = [] if arm.get("plan_only") else [path for path in RV.attempt_dirs(out)
                                                   if (path / "plan.json").exists()]
        entry = log.start(map_concurrency=sargs.map_concurrency)
        art = out / f"attempt-{entry['index']}"
        cmd = command(sargs, snapshot, art, arm) + (["--plan-only"] if arm.get("plan_only") else [])
        if context:
            cmd += ["--map-context-file", context]
        cmd += resume_args(planned, plan, task, expand, stage2, replay)
        code = run_attempt(sargs, cmd, out / f"attempt-{entry['index']}.log", arm)
        log.finish(entry, exit=code, status=RV.scan_status(art),
                   resumed_from=(str(replay) if replay else str(expand) if expand
                                 else planned[-1].name if planned else str(stage2) if stage2 else None))
        if GUARD is not None and out in GUARD.stopped:
            break
    attempts = RV.attempt_dirs(out)
    final = attempts[-1] if attempts else None
    report = load(final / "report.json", {}) if final else {}
    execution = report.get("execution", {})
    record = {"status": RV.scan_status(final) if final else "not_started", "attempts": log.entries,
              "artifacts": str(final) if final else None, "coverage": execution.get("coverage"),
              "reducer": execution.get("reducer"), "worker_failures": report.get("worker_failures"),
              "failure_outcome": (load(final / "failure.json", {}) if final else {}).get("outcome"),
              "provenance": RV.provenance(final) if final else None,
              "usage": usage_of(out, sargs.model, len(log.entries)), "seconds": log.seconds(),
              "findings": RV.amr_findings(report.get("findings", [])),
              "map_findings": RV.amr_findings(load(final / "map-findings.json", []) if final else [])}
    return record, final


def run_single(sargs, snapshot, out, arm):
    record = RV.run_single(sargs, snapshot, out)
    attempts = RV.attempt_dirs(out)
    return record, attempts[-1] if attempts else None


def full_findings(final):
    """The report's findings with every field the scanner wrote, for the judge."""
    report = load(final / "report.json", {}) if final else {}
    rows = []
    for item in report.get("findings", []):
        span = item.get("line_range") or [None, None]
        rows.append({"file": item.get("file"), "start_line": span[0], "end_line": span[1], "cwe": item.get("cwe"),
                     "title": item.get("title"), "severity": item.get("severity"),
                     "confidence": item.get("confidence"), "root_cause": item.get("root_cause"),
                     "evidence": item.get("evidence"), "preconditions": item.get("exploit_preconditions")})
    return rows


class Spend:
    """Billed dollars under a work directory, counted from the worker records on disk, finished scan or not.

    A cap that counts finished scans only cannot hold: every scan of a campaign starts before the first one
    finishes. This counts each model invocation once, as realvuln.amr_cost does, and remembers files it has read,
    which do not change once written. It is a floor: a worker still running has written nothing yet, so `reserve`
    adds what the workers in flight may still cost.
    """

    def __init__(self, work, arms, default_model):
        self.work, self.arms, self.default_model = Path(work), arms, default_model
        self.files = {}  # path -> (mtime_ns, key, dollars)

    def model(self, run_dir):
        return (self.arms.get(run_dir.parent.name) or {}).get("model") or self.default_model

    def of(self, run_dir):
        """Billed dollars of one replicate directory. A model without a billed price costs nothing here."""
        price = RV.PRICES.get(self.model(run_dir))
        if price is None:
            return 0.0
        seen, total = set(), 0.0
        for art in RV.attempt_dirs(run_dir):
            for pattern in RV.RECORD_PATTERNS:
                for path in art.glob(pattern):
                    try:
                        stamp = path.stat().st_mtime_ns
                    except OSError:
                        continue
                    cached = self.files.get(path)
                    if cached is None or cached[0] != stamp:
                        data = load(path, {}) or {}
                        usage = data.get("usage") or {}
                        key = None if data.get("reused_from") else (data.get("execution_id") or str(path))
                        dollars = sum((usage.get(f) or 0) * p  # RV.PRICES are dollars per token
                                      for f, p in zip(("input", "cached_input", "output"), price))
                        cached = self.files[path] = (stamp, key, dollars)
                    if cached[1] is not None and cached[1] not in seen:
                        seen.add(cached[1])
                        total += cached[2]
        return total

    def by_run(self):
        return {run: self.of(run) for run in self.work.glob("runs/*/*") if run.is_dir()}

    def total(self):
        return sum(self.by_run().values())


SHARD_DOLLARS = 0.03  # mean billed cost of a Map shard in the 2026-11-30 run, for the reserve and for pricing a plan


def over_budget(spend_by_run, running, shards_by_run, max_spend, max_scan_spend, max_shards, reserve_per_scan):
    """Which running replicates to stop, and why. Pure, so the rule can be tested.

    `running` is the replicate directories with a scan in flight. The campaign is over its cap when the dollars on
    disk plus a reserve for every scan in flight reach `max_spend`; then every running scan stops. A single scan
    stops when it passes `max_scan_spend` or its plan queues more than `max_shards` shards.
    """
    stop = {}
    total = sum(spend_by_run.values())
    if max_spend and total + reserve_per_scan * len(running) >= max_spend:
        return {run: f"campaign spend ${total:.2f} plus reserve reached the cap ${max_spend:.2f}" for run in running}
    for run in running:
        if max_scan_spend and spend_by_run.get(run, 0.0) >= max_scan_spend:
            stop[run] = f"scan spend ${spend_by_run[run]:.2f} reached the per-scan cap ${max_scan_spend:.2f}"
        elif max_shards and shards_by_run.get(run, 0) > max_shards:
            stop[run] = f"plan queued {shards_by_run[run]} shards, over the cap of {max_shards}"
    return stop


class Guard:
    """Tracks the scan processes of this controller and stops the ones `over_budget` names."""

    def __init__(self, args, arms):
        self.args, self.spend = args, Spend(args.work, arms, args.model)
        self.lock, self.procs, self.stopped = threading.Lock(), {}, {}
        self.reserve = args.map_concurrency * SHARD_DOLLARS
        self.done = threading.Event()

    def launch(self, run_dir, cmd, log_path, env, cwd=None):
        """Run one attempt to its end, unless the replicate has been stopped. Returns the exit code."""
        with self.lock:
            if run_dir in self.stopped:
                return 75
            with open(log_path, "wb") as log:
                proc = subprocess.Popen([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, env=env, cwd=cwd,
                                        start_new_session=True)
            self.procs[run_dir] = proc
        try:
            return proc.wait()
        finally:
            with self.lock:
                self.procs.pop(run_dir, None)

    def shards(self, run_dir):
        planned = [art for art in RV.attempt_dirs(run_dir) if (art / "shards.json").exists()]
        return len(load(planned[-1] / "shards.json", [])) if planned else 0

    def check(self):
        with self.lock:
            running = list(self.procs)
        by_run = self.spend.by_run()
        verdict = over_budget(by_run, running, {run: self.shards(run) for run in running}, self.args.max_spend,
                              self.args.max_scan_spend, self.args.max_shards, self.reserve)
        for run_dir, reason in verdict.items():
            with self.lock:
                proc = self.procs.get(run_dir)
                self.stopped[run_dir] = reason
            if proc and proc.poll() is None:
                print(f"STOP {run_dir.parent.name} {run_dir.name}: {reason}", flush=True)
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        return verdict

    def watch(self, interval=15):
        while not self.done.wait(interval):
            self.check()

    def may_start(self):
        """Whether a new scan fits under the campaign cap, counting a reserve for it and for each scan in flight."""
        if not self.args.max_spend:
            return True
        with self.lock:
            running = len(self.procs)
        return self.spend.total() + self.reserve * (running + 1) < self.args.max_spend


GUARD = None


def spent(work):
    return sum((load(p, {}).get("usage") or {}).get("cost_usd") or 0 for p in work.glob("runs/*/*/record.json"))


def run_job(args, arms, name, case, rep, identity):
    arm = arms[name]
    out = args.work / "runs" / name / f"{case['id']}-{rep}"
    if (out / "record.json").exists():
        return
    if GUARD is not None and not GUARD.may_start():
        print(f"skip {name} {case['id']}-{rep}: spend cap ${args.max_spend} reached", flush=True)
        return
    snapshot = args.snapshots / args.which / case["id"]
    if not load(args.snapshots / args.which / f"{case['id']}.json"):
        print(f"skip {name} {case['id']}-{rep}: no snapshot", flush=True)
        return
    plan = expand = context = stage2 = replay = None
    if arm.get("reduce_from"):
        replay, reason = reduce_source(args.work, arm, case["id"], rep)
        if replay is None:
            print(f"skip {name} {case['id']}-{rep}: {reason}", flush=True)
            return
    if arm.get("stage2_from"):
        stage2, reason = stage2_source(args.work, arm, case["id"], rep)
        if stage2 is None:
            print(f"skip {name} {case['id']}-{rep}: {reason}", flush=True)
            return
    source_arm = arm.get("expand_from") or arm.get("plan_from")
    if source_arm:
        source = args.work / "runs" / source_arm / f"{case['id']}-{arm.get('plan_rep') or rep}"
        planned = [p for p in RV.attempt_dirs(source) if (p / "plan.json").exists()]
        # A plan is whole once it is written, so a scan that was stopped in its Map stage can still lend its plan.
        # Anything that reads the source's Map results needs the source to have finished.
        needs_finished = bool(arm.get("expand_from")) or str(arm.get("files", "")).startswith("quiet")
        if not planned or (needs_finished and not (source / "record.json").exists()):
            print(f"skip {name} {case['id']}-{rep}: {source_arm} has no "
                  f"{'finished scan' if planned else 'plan'} for it", flush=True)
            return
        if arm.get("expand_from"):
            expand = RV.attempt_dirs(source)[-1]
            if not (expand / "report.json").exists():
                print(f"skip {name} {case['id']}-{rep}: {source_arm} wrote no report to extend", flush=True)
                return
        else:
            plan = planned[-1] / "plan.json"
    if arm.get("files"):
        first_rank = 1
        if arm["files"].startswith("quiet"):
            chosen = quiet_files(RV.attempt_dirs(source)[-1], snapshot, int(arm["files"].split(":")[1]))
        elif arm["files"].startswith("signals"):
            first_rank, last_rank = file_range(arm["files"])
            chosen = signal_files(planned[-1], first_rank, last_rank)
        elif arm["files"].startswith("flagged"):
            first_rank, last_rank = file_range(arm["files"])
            stage1 = [args.work / "runs" / other / f"{case['id']}-{rep}"
                      for other in arm["files"].split(":")[1].split("+")]
            unfinished = [run.parent.name for run in stage1 if not (run / "record.json").exists()]
            if unfinished:
                print(f"skip {name} {case['id']}-{rep}: {', '.join(unfinished)} has not finished", flush=True)
                return
            chosen = flagged_files(stage1, snapshot, first_rank, last_rank)
        else:
            chosen = sorted({path for needle in case["needles"] for path in needle["gold_files"]})
        if not chosen:
            print(f"skip {name} {case['id']}-{rep}: no files to assign", flush=True)
            return
        out.mkdir(parents=True, exist_ok=True)
        plan = (signal_plan(planned[-1], chosen, out) if arm["files"] == "gold-signals"
                else file_plan(plan, chosen, out, first_rank))
        if plan is None:
            print(f"skip {name} {case['id']}-{rep}: the plan matched none of the needles' files", flush=True)
            return
    try:
        context = map_context_file(args, arm, case["id"])
    except FileNotFoundError as error:
        print(f"skip {name} {case['id']}-{rep}: {error}", flush=True)
        return
    out.mkdir(parents=True, exist_ok=True)
    sargs, started = scan_args(args, arm), time.time()
    with RV.replicate_lock(out):
        if arm["kind"] == "single":
            record, final = run_single(sargs, snapshot, out, arm)
        else:
            record, final = run_amr(sargs, snapshot, out, arm, plan, context, expand, stage2, replay)
            if stage2:
                record["stage2_from"] = str(stage2)
            if replay:
                record["reduce_from"] = str(replay)
        if context:
            record["map_context_sha256"] = RV.sha256_file(context)
        if GUARD is not None and out in GUARD.stopped:
            record.update(status="stopped", stopped=GUARD.stopped[out])
        record.update({"case": case["id"], "arm": name, "arm_spec": arm, "repetition": rep, "started": started,
                       "model": sargs.model, "agent_sha256": RV.sha256_file(sargs.agent),
                       "runner_sha256": RV.sha256_file(__file__), "findings_full": full_findings(final), **identity})
        RV.save(out / "record.json", record)
    print(f"{name} {case['id']}-{rep} {record['status']} findings={len(record['findings'])} "
          f"cost=${record['usage']['cost_usd']:.3f} {record['seconds']}s", flush=True)


DEAD_ENDPOINT = "http://127.0.0.1:9/v1"


def preview_table(case_id, source, preview):
    """Lines describing one case's `escalation-preview.json`: one row per Stage-2 shard, then totals and the files
    the cap left out."""
    lines = [f"== {case_id}  (first pass: {source})",
             f"{'file':>4s} {'shard':10s} {'tier':16s} {'lens':20s} {'inlined':8s} {'chars':>7s} {'~tokens':>7s}  path"]
    ranks = {}
    for row in preview["shards"]:
        first_of_file = row["path"] not in ranks
        rank = ranks.setdefault(row["path"], len(ranks) + 1)
        lines.append(f"{rank:4d} {row['shard_id']:10s} {row['tier']:16s} {row['lens']:20s} {row['inlined']:8s} "
                     f"{row['prompt_chars']:7d} {row['approx_tokens']:7d}  {row['path']}")
        if first_of_file and row.get("related_inlined"):
            lines.append("     related code: " + ", ".join(
                f"{r['path']}:{r['first_line']}-{r['last_line']} {r['name']}" for r in row["related_inlined"]))
    lines.append(f"Stage-2 shards: {preview['shard_count']} over {len(ranks)} files; first-request prompt tokens "
                 f"~{preview['approx_prompt_tokens']} (characters / 4; later turns resend and add to this)")
    left_out = preview.get("not_selected") or []
    if left_out:
        lines.append("Left out by the cap: " + ", ".join(f"{row['path']} ({row['tier']})" for row in left_out))
    return lines


def map_context_file(args, arm, case_id):
    """The arm's `map_context` file for a case, or None when it has none. Raises when it names a missing file."""
    if not arm.get("map_context"):
        return None
    text = arm["map_context"].format(work=args.work, case=case_id)
    context = Path(text) if Path(text).is_absolute() else HERE / text
    if not context.is_file():
        raise FileNotFoundError(f"no context file {context}")
    return context


def preview_case(args, name, arm, case):
    """Run `--escalate-preview` for one case into `previews/<arm>/<case>-<rep>` and return its table lines, or None
    with the reason printed. The scan talks to a dead endpoint with a dummy key, so it cannot bill."""
    rep = arm.get("stage2_rep") or 1
    source, reason = stage2_source(args.work, arm, case["id"], rep)
    if source is None:
        print(f"skip {name} {case['id']}: {reason}", flush=True)
        return None
    try:
        context = map_context_file(args, arm, case["id"])
    except FileNotFoundError as error:
        print(f"skip {name} {case['id']}: {error}", flush=True)
        return None
    out = args.work / "previews" / name / f"{case['id']}-{rep}"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    sargs = scan_args(args, arm)
    sargs.api_base_url = DEAD_ENDPOINT
    snapshot = args.snapshots / args.which / case["id"]
    art = out / "preview"
    cmd = command(sargs, snapshot, art, arm) + resume_args([], None, None, stage2=source) + ["--escalate-preview"]
    if context:
        cmd += ["--map-context-file", context]
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env["AGENT_CODE_API_KEY"] = "unused"
    with open(out / "preview.log", "wb") as log:
        code = subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, env=env).returncode
    preview = load(art / "escalation-preview.json")
    if code != 0 or preview is None:
        print(f"FAILED preview {name} {case['id']}: exit {code}, see {out / 'preview.log'}", flush=True)
        return None
    return preview_table(case["id"], source, preview)


def cmd_preview(args):
    arms = load(args.arms)
    for name in args.arm:
        arm = arms.get(name)
        if not arm or not arm.get("stage2_from"):
            raise SystemExit(f"{name} is not an arm of {args.arms} with stage2_from")
        lines = []
        for case in cases_of(args):
            table = preview_case(args, name, arm, case)
            if table:
                print("\n".join(table) + "\n", flush=True)
                lines += table + [""]
        if lines:
            (args.work / "previews" / name / "table.txt").write_text("\n".join(lines))


def cmd_run(args):
    arms = load(args.arms)
    for name in args.arm:
        if name not in arms:
            raise SystemExit(f"{name} is not in {args.arms}")
    git = lambda *a: subprocess.run(["git", "-C", str(HERE), *a], capture_output=True, text=True).stdout.strip()
    identity = {"harness_commit": git("rev-parse", "HEAD"), "harness_dirty": bool(git("status", "--porcelain"))}
    jobs = [(name, case, rep) for rep in range(1, args.repetitions + 1) for case in cases_of(args)
            for name in args.arm]
    random.Random(args.seed).shuffle(jobs)
    jobs.sort(key=lambda job: job[2])  # every case's first replicate before any second one
    global GUARD
    GUARD = Guard(args, arms)
    RV.run_attempt = lambda sargs, cmd, log_path: run_attempt(sargs, cmd, log_path, {})  # the single agent's attempts
    print(f"{len(jobs)} jobs, {args.workers} at a time; ${GUARD.spend.total():.2f} billed in {args.work} so far, "
          f"cap ${args.max_spend:.2f}, per scan ${args.max_scan_spend:.2f}, {args.max_shards} shards", flush=True)
    watcher = threading.Thread(target=GUARD.watch, daemon=True)
    watcher.start()
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(lambda job: guarded(args, arms, job, identity), jobs))
    finally:
        GUARD.done.set()
    print(f"done; ${GUARD.spend.total():.2f} billed in {args.work}", flush=True)


def guarded(args, arms, job, identity):
    try:
        run_job(args, arms, *job, identity)
    except Exception as exc:  # one failed scan must not stop the campaign
        print(f"FAILED {job[0]} {job[1]['id']}-{job[2]}: {type(exc).__name__}: {str(exc)[:300]}", flush=True)


# --- scoring -------------------------------------------------------------------------------------------------------

def overlaps(start, end, ranges, pad):
    return any(start <= last + pad and end >= first - pad for first, last in ranges)


def mechanical(needle, findings):
    """File and line hits of a report against one needle's gold files and lines."""
    gold = needle["gold_lines"]
    in_file = [f for f in findings if f.get("file") in gold]
    on_lines = [f for f in in_file if f.get("start_line") is not None and
                overlaps(f["start_line"], f.get("end_line") or f["start_line"], gold[f["file"]], LINE_TOLERANCE)]
    return {"file_hit": bool(in_file), "line_hit": bool(on_lines), "findings_in_gold_files": len(in_file)}


STAGES = ["out_of_scope", "not_selected", "not_assigned", "lines_not_read", "read_not_flagged", "map_flagged"]


def needle_stage(needle, built):
    """How far a MapReduce scan got with a needle, by its gold file that got furthest. `built` is the ledger."""
    if built is None:
        return "no_plan"
    best = 0
    for path, ranges in needle["gold_lines"].items():
        entry = built["files"].get(path)
        if entry is None or entry["status"] not in L.IN_SCOPE:
            stage = "out_of_scope"
        elif entry["flagged"]:
            stage = "map_flagged"
        elif any(overlaps(a, b, ranges, LINE_TOLERANCE) for a, b in entry["read"]):
            stage = "read_not_flagged"
        elif entry["status"] != "selected" and not entry["assigned"]:
            stage = "not_selected"
        elif not entry["assigned"]:
            stage = "not_assigned"
        else:
            stage = "lines_not_read"
        best = max(best, STAGES.index(stage))
    return STAGES[best]


def wilson(k, n, z=1.96):
    if not n:
        return [0.0, 0.0]
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(centre - half, 4), round(centre + half, 4)]


def bootstrap(per_case, resamples=10000, seed=20261129):
    """95% interval of the mean of per-case values, resampling cases."""
    if not per_case:
        return [0.0, 0.0]
    rng, n = random.Random(seed), len(per_case)
    means = sorted(sum(per_case[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return [round(means[int(0.025 * resamples)], 4), round(means[int(0.975 * resamples)], 4)]


def cmd_score(args):
    import judge as J
    model = J.backend(args.judge, args) if args.judge else None
    arms = load(args.arms)
    cases = {c["id"]: c for c in cases_of(args)}
    rows, jobs = [], []
    for name in args.arm:
        for path in sorted((args.work / "runs" / name).glob("*/record.json")):
            record = load(path)
            case = cases.get(record["case"])
            if case is None:
                continue
            snapshot = args.snapshots / args.which / case["id"]
            attempts = RV.attempt_dirs(path.parent)
            final = attempts[-1] if attempts else None
            findings = record.get("findings_full") or record["findings"]
            built = L.build(final, snapshot) if final and arms[name]["kind"] == "mapreduce" else None
            ids = [n for needle in case["needles"] for n in (needle["id"], needle.get("cve")) if n]
            leaked = any(n in json.dumps(findings) for n in ids)
            for needle in case["needles"]:
                row = {"arm": name, "case": case["id"], "needle": needle["id"], "primary": needle["primary"],
                       "rep": record["repetition"], "split": case["split"], "language": case["language"],
                       "files": case["files"], "status": record["status"], "findings": len(findings),
                       "cost_usd": record["usage"]["cost_usd"], "accounting": record["usage"]["accounting"],
                       "seconds": record["seconds"], "advisory_id_in_report": leaked,
                       **mechanical(needle, findings)}
                if arms[name]["kind"] == "mapreduce":
                    row["stage"] = needle_stage(needle, built)
                rows.append(row)
                if model:
                    jobs.append((f"{name}|{case['id']}|{record['repetition']}|{needle['id']}",
                                 J.needle_target(needle), findings, snapshot))
    if model:
        verdicts = J.run_all(jobs, model, args.cache, args.judge_workers)
        for row in rows:
            verdict = verdicts[f"{row['arm']}|{row['case']}|{row['rep']}|{row['needle']}"]
            row.update(verdict=verdict["verdict"], verdict_finding=verdict.get("finding_ref"),
                       verdict_reason=verdict.get("reason"))
    summary = {"cases": str(args.cases), "splits": args.splits, "judge": model.name if model else None,
               "rubric": J.RUBRIC_VERSION, "arms": {}}
    for name in args.arm:
        mine = [r for r in rows if r["arm"] == name]
        if not mine:
            continue
        scans = {(r["case"], r["rep"]): r for r in mine}.values()
        entry = {"repositories": len({r["case"] for r in mine}), "scans": len(scans),
                 "needles": len({r["needle"] for r in mine}), "replicates": sorted({r["rep"] for r in mine}),
                 "no_report": sum(r["status"] in ("plan_failed", "no_report", "failed", "not_started") for r in scans),
                 "cost_usd_mean": round(sum(r["cost_usd"] for r in scans) / len(scans), 4),
                 "cost_usd_median": round(sorted(r["cost_usd"] for r in scans)[len(scans) // 2], 4),
                 "cost_usd_total": round(sum(r["cost_usd"] for r in scans), 2),
                 "minutes_mean": round(sum(r["seconds"] for r in scans) / len(scans) / 60, 1),
                 "findings_mean": round(sum(r["findings"] for r in scans) / len(scans), 1),
                 "cost_scope": cost_scope(arms[name])}
        tests = {"file_hit": lambda r: r["file_hit"], "line_hit": lambda r: r["line_hit"]}
        if model:
            tests["judged_match"] = lambda r: r["verdict"] == "match"
            tests["judged_lenient"] = lambda r: r["verdict"] in ("match", "other_anchor")
            entry["verdicts"] = {v: sum(r.get("verdict") == v for r in mine) for v in (*J.VERDICTS, "error")}
        # `primary`: one needle per repository, the measure Cognition reports. `all_needles`: every needle, averaged
        # within a repository first, so a repository with many advisories counts once.
        for scope, subset in (("primary", [r for r in mine if r["primary"]]), ("all_needles", mine)):
            block = {}
            for key, test in tests.items():
                by_needle, by_repo = {}, {}
                for r in subset:
                    by_needle.setdefault((r["case"], r["needle"]), []).append(bool(test(r)))
                for (case_id, _), hits in by_needle.items():
                    by_repo.setdefault(case_id, []).append(sum(hits) / len(hits))
                per_repo = [sum(v) / len(v) for v in by_repo.values()]
                single = scope == "primary" and all(len(h) == 1 for h in by_needle.values())
                block[key] = {"mean": round(sum(per_repo) / len(per_repo), 4),
                              "ci95": wilson(round(sum(per_repo)), len(per_repo)) if single else bootstrap(per_repo),
                              "any_replicate": round(sum(any(h) for h in by_needle.values()) / len(by_needle), 4)}
            entry[scope] = block
        if arms[name]["kind"] == "mapreduce":
            missed = [r for r in mine if not (r.get("verdict") in ("match", "other_anchor") if model
                                              else r["line_hit"])]
            entry["missed_by_stage"] = {s: sum(r["stage"] == s for r in missed) for s in ["no_plan", *STAGES]
                                        if any(r["stage"] == s for r in missed)}
        summary["arms"][name] = entry
    args.out.mkdir(parents=True, exist_ok=True)
    RV.save(args.out / "summary.json", summary)
    RV.save(args.out / "rows.json", rows)
    lines = score_table(summary)
    (args.out / "table.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    for name, e in summary["arms"].items():
        if "missed_by_stage" in e:
            print(f"{name}: missed needles by the stage they reached: {e['missed_by_stage']}")


COST_SCOPES = {"full": "", "stage2_and_reduce": "excludes the reused Map stage",
               "reduce": "excludes the reused Map and Stage-2 stages"}


def cost_scope(arm):
    """Which stages an arm's billed cost covers: an arm that reuses another arm's records pays only the rest."""
    if arm.get("reduce_from"):
        return "reduce"
    if arm.get("stage2_from"):
        return "stage2_and_reduce"
    return "full"


def score_table(summary):
    """The score table: recall with intervals, findings per scan, and $/scan marked `*` where the arm reused stages
    it did not pay for, with one footnote per such arm."""
    cell = lambda block, key: (f"{block[key]['mean']:5.1%} ({block[key]['ci95'][0]:.0%}-{block[key]['ci95'][1]:.0%})"
                               if key in block else "      -       ")
    lines = [f"{'arm':30s} {'repos':>5s} {'scans':>5s} {'needles':>7s}  {'primary: judged match':>22s} "
             f"{'lenient':>14s} {'line hit':>14s}  {'all needles: match':>18s}  {'findings/scan':>13s} "
             f"{'$/scan':>8s} {'min':>5s}"]
    notes = []
    for name, e in summary["arms"].items():
        scope = e.get("cost_scope", "full")
        mark = "*" if scope != "full" else " "
        lines.append(f"{name:30s} {e['repositories']:5d} {e['scans']:5d} {e['needles']:7d}  "
                     f"{cell(e['primary'], 'judged_match'):>22s} {cell(e['primary'], 'judged_lenient'):>14s} "
                     f"{cell(e['primary'], 'line_hit'):>14s}  {cell(e['all_needles'], 'judged_match'):>18s}  "
                     f"{e['findings_mean']:13.1f} {e['cost_usd_mean']:7.3f}{mark} {e['minutes_mean']:5.1f}")
        if scope != "full":
            notes.append(f"* {name}: $/scan {COST_SCOPES[scope]}")
    return lines + notes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["run", "preview", "score"])
    parser.add_argument("--cases", type=Path, required=True, help="Manifest written by build.py")
    parser.add_argument("--splits", nargs="+", required=True)
    parser.add_argument("--only", nargs="*", default=[], help="Case IDs to keep")
    parser.add_argument("--limit", type=int, default=0, help="Keep the first N cases of the splits, in manifest order")
    parser.add_argument("--work", type=Path, required=True, help="Durable work directory outside the repository")
    parser.add_argument("--snapshots", type=Path, required=True, help="Snapshot directory written by build.py prepare")
    parser.add_argument("--which", choices=["vulnerable", "fixed"], default="vulnerable",
                        help="Which snapshot to scan. On `fixed` a judged match means the scan still reports the "
                             "flaw after its fix; use a separate --work")
    parser.add_argument("--arms", type=Path, default=HERE / "arms.json")
    parser.add_argument("--arm", nargs="+", required=True)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--seed", type=int, default=20261129, help="Seed of the shuffled job order")
    parser.add_argument("--agent", help="Release build of the agent binary")
    parser.add_argument("--bin", type=Path, default=Path("."), help="Directory of named agent binaries")
    parser.add_argument("--model", default="deepseek-ai/DeepSeek-V4.1-Flash-1017", choices=sorted(RV.PRICES))
    parser.add_argument("--api-base-url", default="https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    parser.add_argument("--output-tokens", type=int, default=16384)
    parser.add_argument("--map-concurrency", type=int, default=16)
    parser.add_argument("--single-turns", type=int, default=84)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--workers", type=int, default=6, help="Concurrent scans")
    parser.add_argument("--max-spend", type=float, default=0,
                        help="Campaign cap in billed dollars, over everything on disk in the work directory plus a "
                             "reserve for scans in flight. Scans in flight are stopped when it is reached. "
                             "Required for a billed model")
    parser.add_argument("--max-scan-spend", type=float, default=0,
                        help="Stop a scan whose own billed spend reaches this many dollars")
    parser.add_argument("--max-shards", type=int, default=0,
                        help="Stop a scan whose plan queues more than this many shards")
    parser.add_argument("--harness-python", default=sys.executable, help="Python that runs harness adapters")
    parser.add_argument("--judge", help="Judge backend for score: claude:MODEL[:EFFORT] or openai:MODEL")
    parser.add_argument("--judge-workers", type=int, default=6)
    parser.add_argument("--cache", type=Path, help="Judge cache directory, outside the repository")
    parser.add_argument("--out", type=Path, help="Where score writes summary.json, rows.json and table.txt")
    args = parser.parse_args()
    args.work, args.snapshots = args.work.resolve(), args.snapshots.resolve()
    if args.command == "preview":
        if not args.agent:
            raise SystemExit("preview needs --agent")
        cmd_preview(args)
    elif args.command == "run":
        if not args.agent:
            raise SystemExit("run needs --agent")
        billed = [n for n in args.arm if (load(args.arms).get(n) or {}).get("model", args.model) in RV.PRICES]
        if billed and not (args.max_spend and args.max_scan_spend and args.max_shards):
            raise SystemExit(f"{', '.join(billed)} bill by the token: give --max-spend, --max-scan-spend and "
                             "--max-shards")
        cmd_run(args)
    else:
        if not args.out or (args.judge and not args.cache):
            raise SystemExit("score needs --out, and --cache with --judge")
        cmd_score(args)


if __name__ == "__main__":
    main()
