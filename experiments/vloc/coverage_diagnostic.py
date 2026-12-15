#!/usr/bin/env python3
"""Measure where plain Agentic MapReduce loses gold files on VLoc, and how much better coverage could recover.

Stages, run in order against one work directory:
  plan      run the planner only (--plan-only) and keep its plan, inventory, and work queue
  full      replay each saved plan through Map and Reduce (the plain baseline)
  oracle    replay each saved plan with selectors that assign exactly the gold files (a coverage ceiling)
  replay-reduce  run only Reduce again on each finished full replay's Map findings, with the given agent binary,
                 into full-reduce-replay (Map work is not repeated)
  report    write report.json: per gold file, whether it was selected, dispatched, read, flagged, and reported
  headroom  print queue positions, per-shard cost, and located/discriminating findings per stage
  curve     recall against spend for each completed replay, charging shards in dispatch order

The oracle uses benchmark labels to choose files. It bounds what coverage can recover; it is not a harness result.
"""

import argparse
import difflib
import fcntl
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluate import extract, interrupted_shards, load, local_module, pin_hint, read_manifest, save, task_text

HARNESS = Path(__file__).resolve().parents[2]
SETTINGS = ["--batch-size", "10", "--planner-turns", "12", "--map-turns", "16", "--reduce-turns", "4"]
PRICES = {"gpt-6-luna": (0.10e-6, 0.01e-6, 0.50e-6), "gpt-5.6-luna": (0.20e-6, 0.02e-6, 1.20e-6),
          "deepseek-ai/DeepSeek-V4.1-Flash-1017": (0.07e-6, 0.005e-6, 0.22e-6)}
FUNCTION_PATTERNS = [
    ({".go"}, r"(?m)^func "),
    ({".py"}, r"(?m)^[ \t]*(?:async[ \t]+)?def "),
    ({".js", ".jsx", ".ts", ".tsx"}, r"(?m)\bfunction\b|=>"),
    ({".rs"}, r"(?m)^[ \t]*(?:pub(?:\([^)]*\))?[ \t]+)?(?:async[ \t]+)?(?:unsafe[ \t]+)?fn "),
    ({".java", ".kt", ".scala", ".cs"}, r"(?m)^[ \t]+(?:public|protected|private)[^;=\n]*\("),
    ({".rb"}, r"(?m)^[ \t]*def "),
    ({".php"}, r"(?m)\bfunction\b"),
]
SLACK = 5
# Execution statuses after which another attempt cannot change the result, and every status the scan reports.
TERMINAL_STATUS = {"complete", "no_dispatch"}
KNOWN_STATUS = TERMINAL_STATUS | {"incomplete"}


class Context:
    def __init__(self, args):
        self.args = args
        self.work = args.work
        manifest, self.rows = read_manifest(args.benchmark)
        self.sample = load(args.sample)
        self.scorer = local_module("vloc_scorer",
                                   args.benchmark / "src/vulnerability_localization_benchmark/scoring.py")
        groups = self.sample["strata"]
        cases = [case for g in groups for case in (g["cases"] if args.all else g["cases"][:2])]
        self.cases = [case for case in cases if not args.only or case in args.only]
        self.inputs = args.inputs or self.work / "inputs"

    def snapshot(self, case, phase):
        path = self.inputs / hashlib.sha256(f"{self.sample['seed']}|{case}|{phase}".encode()).hexdigest()[:20]
        if not path.is_dir():
            if not self.args.archives:
                raise SystemExit(f"Missing snapshot {path}; pass --archives")
            path.parent.mkdir(parents=True, exist_ok=True)
            extract(self.args.archives / case / ("pre_push.zip" if phase == "a" else "post_push.zip"), path)
        return path

    def gold(self, case):
        return sorted(self.scorer.filter_ground_truth(json.loads(self.rows[case]["ground_truth_files"])))

    def jobs(self):
        return [(case, phase) for case in self.cases for phase in "ab"]


def run(cmd, log, env=None):
    started = time.monotonic()
    with open(log, "wb") as out:
        code = subprocess.run([str(part) for part in cmd], stdout=out, stderr=subprocess.STDOUT,
                              cwd=HARNESS, env=env).returncode
    return code, time.monotonic() - started


def base_command(ctx, case, phase, art):
    provider = (["--api-base-url", ctx.args.api_base_url] if ctx.args.api_base_url
                else ["--auth-mode", "codex_chatgpt"])
    return [ctx.args.agent, *provider, "--model", ctx.args.model, "security-scan",
            ctx.snapshot(case, phase), "--completion", "--format", "json", "--artifacts", art, *SETTINGS,
            "--scan-output-tokens", str(ctx.args.output_tokens)]


def agent_env(ctx):
    if not ctx.args.api_key_env:
        return None
    key = os.environ.get(ctx.args.api_key_env)
    if not key:
        raise SystemExit(f"{ctx.args.api_key_env} is not set")
    return {**os.environ, "AGENT_CODE_API_KEY": key}


def plan_stage(ctx):
    root = ctx.work / "plan"
    (ctx.work / "tasks").mkdir(parents=True, exist_ok=True)
    root.mkdir(exist_ok=True)
    for case in ctx.cases:
        (ctx.work / "tasks" / f"{case}.txt").write_text(task_text(ctx.rows[case], ctx.args.hint))

    def job(case, phase):
        art, done = root / f"{case}-{phase}", root / f"{case}-{phase}.done"
        if done.exists():
            return
        if art.exists():
            shutil.rmtree(art)
        cmd = base_command(ctx, case, phase, art) + ["--plan-only", "--max-concurrency", "1",
                                                     "--task-file", ctx.work / "tasks" / f"{case}.txt"]
        code, seconds = run(cmd, root / f"{case}-{phase}.log", agent_env(ctx))
        done.write_text(json.dumps({"exit": code, "seconds": seconds}))
        print(f"plan {case}-{phase} exit={code} {seconds:.0f}s", flush=True)

    with ThreadPoolExecutor(ctx.args.workers) as pool:
        list(pool.map(lambda pair: job(*pair), ctx.jobs()))


def oracle_selectors(ctx, case, phase):
    snapshot = ctx.snapshot(case, phase)
    selectors = []
    for index, path in enumerate(ctx.gold(case)):
        file = snapshot / path
        if not file.is_file():
            continue
        pattern = next((p for exts, p in FUNCTION_PATTERNS if file.suffix.lower() in exts), None)
        if pattern is None or not re.search(pattern, file.read_text(errors="replace")):
            pattern = r"\A"
        selectors.append({"id": f"assigned-{index + 1}", "purpose": "File assigned for investigation.",
                          "languages": [], "path_prefix": path, "matcher": {"kind": "lexical", "pattern": pattern}})
    return selectors


def replay_stage(ctx, kind):
    root = ctx.work / (kind + ctx.args.suffix)
    root.mkdir(parents=True, exist_ok=True)

    def job(case, phase):
        source = ctx.work / "plan" / f"{case}-{phase}" / "plan.json"
        if not source.exists() or (root / f"{case}-{phase}.done").exists():
            return
        plan = json.loads(source.read_text())
        if kind == "oracle":
            selectors = oracle_selectors(ctx, case, phase)
            if not selectors:
                print(f"{root.name} {case}-{phase} skipped: no gold file present", flush=True)
                return
            plan["decomposition"] = {"selectors": selectors,
                                     "limitations": "Diagnostic plan: assigns the benchmark's changed files."}
        plan_path = root / f"{case}-{phase}.plan.json"
        plan_path.write_text(json.dumps(plan, indent=2))
        run_attempts(root, f"{case}-{phase}", ctx.args.retries + 1, agent_env(ctx),
                     lambda attempt, previous: base_command(ctx, case, phase, attempt) + [
                         "--plan", plan_path, "--max-concurrency", ctx.args.map_concurrency,
                         *(["--resume-from", previous] if previous else [])])

    with ThreadPoolExecutor(ctx.args.workers) as pool:
        list(pool.map(lambda pair: job(*pair), ctx.jobs()))


def run_attempts(root, name, allowance, env, command, settled=TERMINAL_STATUS.__contains__):
    """Run one scan until it reaches a terminal status or uses its allowance of attempts, then copy the final
    attempt to root/name and write root/name.done.

    Attempts are kept and saved before they start. A controller stopped mid-scan leaves an attempt marked
    "started"; the restart counts it against the allowance and resumes from the latest attempt with a work queue,
    so it reruns only unfinished shards and never grants extra attempts. An interrupted attempt that wrote its
    report keeps that report's status, so a scan that already finished is not run again. Attempts continue until
    `settled(status)` holds; by default a missing, unknown or incomplete status is retried.
    `command(attempt_dir, previous_attempt_or_None)` returns the scan command for one attempt.
    """
    history_path = root / f"{name}.history.json"
    attempt_dir = lambda index: root / f"{name}.attempt-{index}"
    report_status = lambda index: load(attempt_dir(index) / "report.json", {}).get("execution", {}).get("status")
    history = load(history_path, [])
    for entry in history:
        if entry["state"] == "started":
            entry.update(state="interrupted", status=report_status(entry["index"]))
    last = next((entry for entry in reversed(history) if entry.get("status")), {})
    code, status = last.get("exit"), last.get("status")
    while len(history) < allowance and not settled(status):
        index = len(history)
        previous = next((attempt_dir(i) for i in reversed(range(index))
                         if (attempt_dir(i) / "shards.json").exists()), None)
        history.append({"index": index, "state": "started", "resumed_from": previous and previous.name})
        save(history_path, history)
        code, seconds = run(command(attempt_dir(index), previous), root / f"{name}.attempt-{index}.log", env)
        status = report_status(index)
        history[-1].update(state="finished", exit=code, seconds=seconds, status=status,
                           interrupted_shards=interrupted_shards(attempt_dir(index)))
        save(history_path, history)
    final = next((attempt_dir(e["index"]) for e in reversed(history) if attempt_dir(e["index"]).exists()), None)
    if final is None:
        print(f"{root.name} {name} has no attempt left and no attempt directory", flush=True)
        return None
    art = root / name
    if art.exists():
        shutil.rmtree(art)  # a copy left by a controller stopped before it wrote the .done file
    shutil.copytree(final, art)
    status = load(art / "report.json", {}).get("execution", {}).get("status")
    done = {"exit": code, "status": status, "recognized": status in KNOWN_STATUS,
            "seconds": sum(h.get("seconds", 0) for h in history), "attempts": history}
    save(root / f"{name}.done", done)
    print(f"{root.name} {name} exit={code} status={status} attempts={len(history)}", flush=True)
    return done


def replay_reduce_stage(ctx):
    """Run Reduce again on the Map findings of every finished full replay. Map results are reused unchanged.

    The replay's settings and agent binary are pinned in full-reduce-replay/settings.json; a restart with different
    ones is refused, so one replay arm never mixes protocols. Only an attempt that produced no report is retried:
    a reducer fallback or an incomplete parent Map is a result, not an infrastructure failure. A case whose parent
    scan has no report is recorded as unavailable instead of being left out.
    """
    source, root = ctx.work / ("full" + ctx.args.suffix), ctx.work / ("full-reduce-replay" + ctx.args.suffix)
    root.mkdir(parents=True, exist_ok=True)
    pinned = {"agent_sha256": hashlib.sha256(Path(ctx.args.agent).read_bytes()).hexdigest(), "model": ctx.args.model,
              "api_base_url": ctx.args.api_base_url, "output_tokens": ctx.args.output_tokens,
              "map_concurrency": ctx.args.map_concurrency, "retries": ctx.args.retries, "source": str(source)}
    with open(root / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"{root} is in use by another controller") from None
        recorded = load(root / "settings.json")
        if recorded is not None and recorded != pinned:
            changed = sorted(k for k in pinned if recorded.get(k) != pinned[k])
            raise SystemExit(f"Replay settings differ from {root / 'settings.json'}: {changed}")
        save(root / "settings.json", pinned)
        with ThreadPoolExecutor(ctx.args.workers) as pool:
            list(pool.map(lambda pair: replay_reduce_job(ctx, source, root, *pair), ctx.jobs()))


def replay_reduce_job(ctx, source, root, case, phase):
    name, finished = f"{case}-{phase}", source / f"{case}-{phase}"
    if (root / f"{name}.done").exists():
        return
    absent = [file for file in ("config.json", "plan.json", "report.json", "map-findings.json")
              if not (finished / file).exists()]
    if absent:
        save(root / f"{name}.unavailable", {"reason": f"the parent full scan has no {', '.join(absent)}"})
        return
    (root / f"{name}.unavailable").unlink(missing_ok=True)
    run_attempts(root, name, ctx.args.retries + 1, agent_env(ctx),
                 lambda attempt, _previous: base_command(ctx, case, phase, attempt) + [
                     "--plan", finished / "plan.json", "--replay-reduce", finished,
                     "--max-concurrency", ctx.args.map_concurrency],
                 settled=lambda status: status is not None)


def map_artifacts(art):
    """Directory that holds a scan's Map records: the scan itself, or for a Reduce replay the scan it replayed."""
    parent = load(art / "config.json", {}).get("replay_reduce_of")
    if parent is None:
        return art
    if not Path(parent).is_dir():
        raise SystemExit(f"{art} replays {parent}, which no longer exists")
    return Path(parent)


def ledger(ctx, art, case, phase, gold, present):
    snapshot = ctx.snapshot(case, phase)
    report = load(art / "report.json", {})
    source = map_artifacts(art)
    files = {f["path"]: f for f in load(source / "files.json", [])}
    shards = load(source / "shards.json", [])
    records = {p.stem: load(p, {}) for p in source.glob("shard-*.json")}
    dispatched = {s["file"] for b in shards if b["id"] in records for s in b["signals"]}
    lines_read = {}
    for record in records.values():
        for item in record.get("reads") or ():
            if item.get("error") or item.get("first_line") is None:
                continue
            path = Path(item["path"])
            try:
                rel = (path if path.is_absolute() else snapshot / path).resolve()
                rel = rel.relative_to(snapshot.resolve()).as_posix()
            except ValueError:
                continue
            lines_read.setdefault(rel, set()).update(range(item["first_line"], (item.get("last_line") or
                                                                               item["first_line"]) + 1))
    flagged = {m["file"] for m in load(art / "map-findings.json", [])}
    predicted = report.get("execution", {}).get("predicted_files", [])
    per_file = []
    for path in present:
        total = len((snapshot / path).read_text(errors="replace").splitlines()) or 1
        per_file.append({
            "path": path, "selected": files.get(path, {}).get("status") == "selected",
            "dispatched": path in dispatched, "read_share": round(len(lines_read.get(path, ())) / total, 3),
            "flagged": path in flagged, "reported": path in predicted,
            "same_dir_as_flagged": path not in flagged and any(Path(f).parent == Path(path).parent
                                                               for f in flagged)})
    return {"case": case, "repo": ctx.rows[case]["repo_full_name"], "phase": phase,
            "status": report.get("execution", {}).get("status"), "shards": len(shards),
            "shards_run": len(records), "shards_complete": sum(r.get("status") == "complete"
                                                                for r in records.values()),
            "flagged_files": sorted(flagged), "predicted": predicted,
            "predicted_gold": [p for p in predicted if p in gold], "gold_files": per_file}


def report_stage(ctx):
    """Write report.json. Every stage, case and phase gets either a result row or an `unavailable` row with its
    reason; a scan counts as finished only when its report carries a known execution status."""
    stages = sorted(p.name for p in ctx.work.iterdir() if p.is_dir() and p.name.startswith(("full", "oracle")))
    out = {"plan": [], "unavailable": [], **{stage: [] for stage in stages}}
    for case in ctx.cases:
        gold = ctx.gold(case)
        for phase in "ab":
            art = ctx.work / "plan" / f"{case}-{phase}"
            planned = (ctx.work / "plan" / f"{case}-{phase}.done").exists() and all(
                (art / name).exists() for name in ("plan.json", "files.json", "shards.json"))
            if not planned:
                out["unavailable"] += [{"stage": stage, "case": case, "phase": phase, "reason": "no finished plan"}
                                       for stage in ["plan", *stages]]
                continue
            files = {f["path"]: f for f in load(art / "files.json", [])}
            shards = load(art / "shards.json", [])
            signals = [s for b in shards for s in b["signals"]]
            present = [p for p in gold if (ctx.snapshot(case, phase) / p).is_file()]
            selected = [p for p in present if files.get(p, {}).get("status") == "selected"]
            first = {}
            for index, batch in enumerate(shards):
                for signal in batch["signals"]:
                    first.setdefault(signal["file"], index)
            plan = load(art / "plan.json", {})
            out["plan"].append({
                "case": case, "repo": ctx.rows[case]["repo_full_name"], "phase": phase,
                "selectors": len(plan.get("decomposition", {}).get("selectors", [])),
                "eligible_files": sum(f["status"] in {"selected", "no_match"} for f in files.values()),
                "selected_files": sum(f["status"] == "selected" for f in files.values()),
                "gold": len(gold), "gold_present": len(present), "gold_selected": len(selected),
                "missed_gold": [p for p in present if p not in selected],
                "gold_queue_positions": sorted(first[p] for p in selected if p in first),
                "shards": len(shards), "signals": len(signals),
                "test_signal_share": round(sum(ctx.scorer.is_test_file(str(s["file"])) for s in signals) /
                                           len(signals), 3) if signals else None})
            for stage in stages:
                result = ctx.work / stage / f"{case}-{phase}"
                status = load(result / "report.json", {}).get("execution", {}).get("status")
                if (ctx.work / stage / f"{case}-{phase}.done").exists() and status in KNOWN_STATUS:
                    out[stage].append(ledger(ctx, result, case, phase, gold, present))
                    continue
                reason = load(ctx.work / stage / f"{case}-{phase}.unavailable", {}).get("reason") or (
                    "finished without a recognized status" if (ctx.work / stage / f"{case}-{phase}.done").exists()
                    else "not finished")
                out["unavailable"].append({"stage": stage, "case": case, "phase": phase, "reason": reason})
    (ctx.work / "report.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"Wrote {ctx.work / 'report.json'}")


def changed_regions(ctx, case, path, phase):
    old, new = ctx.snapshot(case, "a") / path, ctx.snapshot(case, "b") / path
    if not old.is_file() or not new.is_file():
        return []
    ops = difflib.SequenceMatcher(None, old.read_text(errors="replace").splitlines(),
                                  new.read_text(errors="replace").splitlines(), autojunk=False).get_opcodes()
    return [(i1 + 1, max(i2, i1 + 1)) if phase == "a" else (j1 + 1, max(j2, j1 + 1))
            for tag, i1, i2, j1, j2 in ops if tag != "equal"]


def near(finding, regions):
    span = finding.get("line_range")
    return bool(span) and any(span[0] - SLACK <= high and low <= span[1] + SLACK for low, high in regions)


def headroom_stage(ctx):
    report = load(ctx.work / "report.json")
    print("Planner-only queues (vulnerable snapshots)")
    for row in report["plan"]:
        if row["phase"] == "a":
            print(f"  {row['repo']:26s} queue={row['shards']:5d} gold selected {row['gold_selected']}/"
                  f"{row['gold_present']} positions={row['gold_queue_positions'][:6]} "
                  f"test share={row['test_signal_share']}")
    for stage in sorted(k for k in report if k not in ("plan", "unavailable")):
        model = next((name for name in PRICES if name in stage), ctx.args.model)
        costs = [cost for art in (ctx.work / stage).glob("*-[ab]")
                 for cost in shard_costs(map_artifacts(art), model).values()]
        median = statistics.median(costs) if costs else 0.0
        print(f"\n{stage} ({model}): {len(report[stage])} scans, {len(costs)} shards, ${median:.4f} median per shard")
        finished = {(row["case"], row["phase"]) for row in report[stage]}
        pairs = sum((case, "a") in finished and (case, "b") in finished for case in ctx.cases)
        print(f"  finished vulnerable/patched pairs: {pairs}/{len(ctx.cases)}")
        by_case = {}
        for row in report[stage]:
            findings = load(ctx.work / stage / f"{row['case']}-{row['phase']}" / "map-findings.json", [])
            gold = {g["path"] for g in row["gold_files"]}
            located = {f["file"] for f in findings if f["file"] in gold
                       and near(f, changed_regions(ctx, row["case"], f["file"], row["phase"]))}
            by_case.setdefault(row["case"], {})[row["phase"]] = (row, findings, gold, located)
        located_cases = discriminating = 0
        for case, phases in sorted(by_case.items(), key=lambda item: next(iter(item[1].values()))[0]["repo"]):
            a, b = phases.get("a"), phases.get("b")
            hit = bool(a and a[3])
            clean = bool(b) and not b[3] and b[0]["status"] == "complete"
            located_cases += hit
            discriminating += hit and clean
            flagged_a = len({f["file"] for f in a[1]} & a[2]) if a else 0
            flagged_b = len({f["file"] for f in b[1]} & b[2]) if b else 0
            repo = (a or b)[0]["repo"]
            print(f"  {repo:26s} vulnerable: {flagged_a} gold flagged, located={hit} | patched: {flagged_b} gold "
                  f"flagged, fixed region flagged={bool(b and b[3])}, status={b[0]['status'] if b else '-'}")
        print(f"  located on vulnerable code: {located_cases}/{len(by_case)} cases; "
              f"located and quiet at the fix on complete patched runs: {discriminating}")


def shard_costs(art, model):
    # The harness records `input` net of cache reads (crates/lib/src/llm/openai.rs), so the two are billed apart.
    p_in, p_cache, p_out = PRICES[model]
    costs = {}
    for path in art.glob("shard-*.json"):
        usage = load(path, {}).get("usage") or {}
        costs[path.stem] = ((usage.get("input") or 0) * p_in + (usage.get("cached_input") or 0) * p_cache +
                            (usage.get("output") or 0) * p_out)
    return costs


def curve_stage(ctx):
    report = load(ctx.work / "report.json")
    levels = [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, float("inf")]
    for stage in sorted(k for k in report if k not in ("plan", "unavailable")):
        model = next((name for name in PRICES if name in stage), ctx.args.model)
        located = {level: 0 for level in levels}
        patched = {level: 0 for level in levels}
        totals = []
        unrecorded = 0
        cases = {"a": 0, "b": 0}
        for row in report[stage]:
            art = ctx.work / stage / f"{row['case']}-{row['phase']}"
            costs = shard_costs(map_artifacts(art), model)
            spent, reached = 0.0, {}
            for batch in load(map_artifacts(art) / "shards.json", []):
                unrecorded += batch["id"] not in costs
                spent += costs.get(batch["id"], 0.0)
                reached[batch["id"]] = spent
            totals.append(spent)
            gold = {g["path"] for g in row["gold_files"]}
            cases[row["phase"]] += 1
            hits = [reached.get(f.get("shard_id"), float("inf")) for f in
                    load(art / "map-findings.json", []) if f["file"] in gold
                    and (row["phase"] == "b" or near(f, changed_regions(ctx, row["case"], f["file"], "a")))]
            first = min(hits, default=None)
            for level in levels:
                if first is not None and first <= level:
                    (located if row["phase"] == "a" else patched)[level] += 1
        print(f"{stage} ({model}): {cases['a']} vulnerable and {cases['b']} patched scans, "
              f"full-queue spend median ${statistics.median(totals or [0]):.2f}, max ${max(totals, default=0):.2f}")
        print("  Scope: Map shards of the final attempt, charged in queue order. Planner, Reduce and earlier "
              "attempts are excluded, so this is a Map-stage estimate, not the campaign bill. "
              f"{unrecorded} queued shard(s) had no record and are charged $0.")
        for level in levels:
            label = "complete" if level == float("inf") else f"${level:g}"
            print(f"  {label:>9s}: vulnerable cases located {located[level]}/{cases['a']}, "
                  f"patched cases with gold flagged {patched[level]}/{cases['b']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=["plan", "full", "oracle", "replay-reduce", "report", "headroom", "curve"])
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True, help="Frozen sample.json")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--archives", type=Path, help="Directory of <case>/pre_push.zip and post_push.zip")
    parser.add_argument("--inputs", type=Path, help="Existing directory of extracted snapshots")
    parser.add_argument("--agent", type=Path, default=HARNESS / "target/debug/agent")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--api-base-url", help="OpenAI-compatible endpoint instead of the ChatGPT subscription")
    parser.add_argument("--api-key-env", help="Environment variable holding the key for --api-base-url")
    parser.add_argument("--output-tokens", type=int, default=16384,
                        help="Per-reply output cap. The ChatGPT subscription ignores it; reasoning models on "
                             "API endpoints spend it on hidden reasoning, so 4096 leaves answers empty")
    parser.add_argument("--suffix", default="", help="Replay directory suffix, e.g. --suffix=-gpt-5.6-luna")
    parser.add_argument("--all", action="store_true", help="Use every sampled case, not two per stratum")
    parser.add_argument("--only", nargs="*", help="Restrict to these case IDs")
    parser.add_argument("--hint", choices=["cwe", "none"], default="cwe",
                        help="cwe gives the benchmark's CWE description; none names no weakness class")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--map-concurrency", type=int, default=2)
    parser.add_argument("--retries", type=int, default=2, help="Resume an incomplete replay up to this many times")
    args = parser.parse_args()
    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    pin_hint(args.work, args.hint)
    ctx = Context(args)
    if args.stage == "plan":
        plan_stage(ctx)
    elif args.stage in {"full", "oracle"}:
        replay_stage(ctx, args.stage)
    elif args.stage == "replay-reduce":
        replay_reduce_stage(ctx)
    elif args.stage == "report":
        report_stage(ctx)
    elif args.stage == "curve":
        curve_stage(ctx)
    else:
        headroom_stage(ctx)


if __name__ == "__main__":
    main()
