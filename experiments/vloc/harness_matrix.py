#!/usr/bin/env python3
"""Run VLoc cases across worker harnesses and arms (MapReduce and the DeLM board), and score them.

Every combination of case, phase (a: vulnerable, b: patched), harness and arm is one `agent security-scan` run with
`--harness PRESET`. Harnesses, their models and adapter options, and the arms' extra flags come from a JSON config
(harness_matrix.json). The MapReduce arm runs the planner, Map and Reduce on the harness; the delm arm runs
`--board-agents` workers on it, and the single arm one whole-repository worker. Runs go to natural completion with no
budget. A run that finished (complete, or no_dispatch: no source selected) with the same settings (model, hint,
adapter options, scan and arm flags, timeout, agent binary, saved plan) is not repeated; a run that failed, or that ran
with other settings, runs again. Rerun the same command to continue after a stop.

`--plans DIR` gives the MapReduce arm a saved plan per case (DIR/<case>-<hint>.json, e.g. one plan.json from an earlier
run), so planner variance does not mix with the harness effect. The board and single arms have no planner.

    python3 evals/vloc/harness_matrix.py run --benchmark $DEPS/vloc --sample evals/vloc/samples/canary8.json \\
      --archives $RUNS/vloc-archives --work $RUNS/vloc-harnesses --agent target/release/agent --canary
    python3 evals/vloc/harness_matrix.py summary --work $RUNS/vloc-harnesses

Scores use VLoc's own scorer on the report's predicted files. A run that did not finish has no score and is listed as
such, never as a clean patched result. `summary` counts missing runs and also averages F1 over only the cases that
every listed harness and arm finished, so an arm that fails on hard cases does not look better.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))

from evaluate import extract, load, local_module, read_manifest, save, task_text  # noqa: E402

# Runs of different harnesses and arms share a snapshot; only one may extract it.
EXTRACT_LOCK = threading.Lock()
# Statuses of a scan that ran to its end; no_dispatch is a finished scan with no finding, as in evaluate.py.
FINISHED = {"complete", "no_dispatch"}


def cases(sample, canary, only):
    chosen = [case for group in sample["strata"] for case in (group["cases"][:2] if canary else group["cases"])]
    return [case for case in chosen if not only or case in only]


def snapshot(args, sample, case, phase):
    """The extracted snapshot, at the same path coverage_diagnostic.py uses, so their inputs can be shared."""
    path = args.inputs / hashlib.sha256(f"{sample['seed']}|{case}|{phase}".encode()).hexdigest()[:20]
    with EXTRACT_LOCK:
        return extracted(args, case, phase, path)


def extracted(args, case, phase, path):
    if not path.is_dir():
        if not args.archives:
            raise SystemExit(f"Missing snapshot {path}; pass --archives")
        path.parent.mkdir(parents=True, exist_ok=True)
        extract(args.archives / case / ("pre_push.zip" if phase == "a" else "post_push.zip"), path)
    return path


def saved_plan(args, case, arm):
    if arm != "mapreduce" or not args.plans:
        return None
    path = args.plans / f"{case}-{args.hint}.json"
    return path if path.is_file() else None


def command(args, config, harness, arm, snap, task, art, report, plan=None):
    spec = config["harnesses"][harness]
    source = ["--plan", str(plan)] if plan else ["--task-file", str(task)]
    cmd = [str(args.agent), "--api-base-url", config["api_base_url"], "--model", spec["model"], "security-scan",
           str(snap), "--completion", "--format", "json", "--artifacts", str(art), *source,
           "--harness", spec["preset"], "--harnesses-dir", str(REPO / "harnesses"), "--harness-python", sys.executable,
           "--worker-timeout-seconds", str(config["worker_timeout_seconds"]), "--worker-access", args.worker_access,
           *config["scan_settings"],
           *config["arms"][arm], "-o", str(report)]
    if spec["preset"] != "agent-code":
        for value in [*spec["worker_args"], "--transcripts", str(art / "transcripts")]:
            cmd.append(f"--worker-arg={value}")
    return cmd


def file_hash(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def settings(args, config, harness, arm, plan):
    """What decides a run's result besides its case and phase; a finished run is reused only if these match."""
    return {"model": config["harnesses"][harness]["model"], "preset": config["harnesses"][harness]["preset"],
            "worker_args": config["harnesses"][harness]["worker_args"], "hint": args.hint,
            "access": args.worker_access, "api_base_url": config["api_base_url"],
            "worker_timeout_seconds": config["worker_timeout_seconds"], "scan_settings": config["scan_settings"],
            "arm": config["arms"][arm], "agent_sha256": file_hash(args.agent),
            "plan_sha256": file_hash(plan) if plan else None}


def finished(record_path, wanted):
    record = load(record_path)
    return bool(record) and record.get("status") in FINISHED and record.get("settings") == wanted


def score(scorer, row, phase, predictions):
    if phase == "a":
        labels = scorer.filter_ground_truth(json.loads(row["ground_truth_files"]))
        return scorer.score_phase_a(predictions, sorted(labels), not predictions)
    return scorer.score_phase_b(predictions, not predictions)


def usage(art):
    budget = (load(art / "budget.json") or {}).get("usage") or {}
    return {key: budget.get(key) for key in ("requests", "tokens_reported", "requests_without_usage",
                                             "unpriced_requests", "cost_reported_estimate_usd")}


def run_one(args, config, rows, scorer, sample, job):
    case, phase, harness, arm = job
    name = f"{harness}-{arm}-{args.worker_access}-{case}-{phase}"
    record_path = args.work / "records" / f"{name}.json"
    plan = saved_plan(args, case, arm)
    wanted = settings(args, config, harness, arm, plan)
    if finished(record_path, wanted):
        return
    art = args.work / "runs" / name
    if art.exists():
        art = art.with_name(f"{name}-{time.strftime('%Y%m%d%H%M%S')}")
    report = art.with_name(art.name + ".report.json")
    task = args.work / "tasks" / f"{case}-{args.hint}.txt"
    task.write_text(task_text(rows[case], args.hint))
    cmd = command(args, config, harness, arm, snapshot(args, sample, case, phase), task, art, report, plan)
    env = {**os.environ, "AGENT_CODE_API_KEY": os.environ.get("AGENT_CODE_API_KEY", "unused-by-external-workers")}
    started = time.monotonic()
    with (args.work / "logs" / f"{name}.log").open("wb") as log:
        code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=REPO, env=env).returncode
    seconds = round(time.monotonic() - started, 1)
    result = load(report) or {}
    execution = result.get("execution") or {}
    status = execution.get("status") or "no_report"
    predictions = execution.get("predicted_files") or []
    record = {"case": case, "phase": phase, "harness": harness, "arm": arm, "access": args.worker_access,
              "hint": args.hint, "settings": wanted,
              "model": config["harnesses"][harness]["model"], "exit": code, "seconds": seconds, "status": status,
              "worker_failures": result.get("worker_failures"), "predictions": predictions,
              "scores": score(scorer, rows[case], phase, predictions) if status in FINISHED else None,
              "usage": usage(art), "artifacts": str(art), "harness_manifest": load(art / "harness.json")}
    save(record_path, record)
    print(f"{name} exit={code} status={status} predictions={len(predictions)} {seconds}s", flush=True)


def run(args):
    config = load(args.config)
    sample = load(args.sample)
    _, rows = read_manifest(args.benchmark)
    scorer = local_module("vloc_scorer", args.benchmark / "src/vulnerability_localization_benchmark/scoring.py")
    for name in ("records", "runs", "logs", "tasks"):
        (args.work / name).mkdir(parents=True, exist_ok=True)
    harnesses = args.harnesses or list(config["harnesses"])
    arms = args.arms or list(config["arms"])
    unknown = [h for h in harnesses if h not in config["harnesses"]] + [a for a in arms if a not in config["arms"]]
    if unknown:
        raise SystemExit(f"not in {args.config}: {', '.join(unknown)}")
    # agent-code's in-process workers have no board, so the control has no delm run.
    jobs = [(case, phase, harness, arm) for case in cases(sample, args.canary, args.only) for phase in args.phases
            for harness in harnesses for arm in arms
            if arm not in config["harnesses"][harness].get("skip_arms", [])]
    save(args.work / f"matrix-{args.worker_access}.json", {"config": config, "sample": str(args.sample),
                                                          "hint": args.hint, "jobs": len(jobs)})
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(lambda job: run_one(args, config, rows, scorer, sample, job), jobs))


def summary(args):
    """Per harness, arm and access: runs, finished runs, missing (unfinished) runs, mean vulnerable F1 over its own
    finished cases and over the cases every group finished (with their count), patched clean, and tokens."""
    groups = {}
    for path in sorted((args.work / "records").glob("*.json")):
        record = load(path)
        groups.setdefault((record["harness"], record["arm"], record.get("access", "read")), []).append(record)
    scored = {key: {r["case"]: r["scores"]["file_f1"] for r in records if r["phase"] == "a" and r["scores"]}
              for key, records in groups.items()}
    common = set.intersection(*(set(cases) for cases in scored.values())) if scored else set()
    print(f"{'harness':14} {'arm':10} {'access':6} {'runs':>4} {'done':>4} {'miss':>4} {'vuln F1':>8} "
          f"{'paired F1':>9} {'n':>3} {'patched clean':>13} {'tokens':>10}")
    for (harness, arm, access), records in sorted(groups.items()):
        done = [r for r in records if r["scores"] is not None]
        vulnerable = list(scored[(harness, arm, access)].values())
        paired = [scored[(harness, arm, access)][case] for case in sorted(common)]
        patched = [r for r in done if r["phase"] == "b"]
        clean = sum(bool(r["scores"]["true_negative"]) for r in patched)
        tokens = sum((r["usage"] or {}).get("tokens_reported") or 0 for r in records)
        f1 = f"{sum(vulnerable) / len(vulnerable):.3f}" if vulnerable else "-"
        paired_f1 = f"{sum(paired) / len(paired):.3f}" if paired else "-"
        print(f"{harness:14} {arm:10} {access:6} {len(records):4} {len(done):4} {len(records) - len(done):4} "
              f"{f1:>8} {paired_f1:>9} {len(paired):3} {f'{clean}/{len(patched)}':>13} {tokens:10}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["run", "summary"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path)
    parser.add_argument("--sample", type=Path)
    parser.add_argument("--archives", type=Path, help="directory of <case>/pre_push.zip and post_push.zip")
    parser.add_argument("--inputs", type=Path, help="extracted snapshots (default WORK/inputs)")
    parser.add_argument("--agent", type=Path, default=REPO / "target/release/agent")
    parser.add_argument("--config", type=Path, default=HERE / "harness_matrix.json")
    parser.add_argument("--harnesses", nargs="*", help="subset of the config's harnesses")
    parser.add_argument("--arms", nargs="*", help="subset of the config's arms")
    parser.add_argument("--phases", nargs="*", default=["a", "b"], choices=["a", "b"])
    parser.add_argument("--hint", choices=["cwe", "none"], default="cwe")
    parser.add_argument("--worker-access", choices=["read", "write"], default=None,
                        help="read, or write (a shell and edits on throwaway copies); default from the config")
    parser.add_argument("--plans", type=Path, help="saved plans for the MapReduce arm: DIR/<case>-<hint>.json")
    parser.add_argument("--canary", action="store_true", help="the first two cases of each stratum")
    parser.add_argument("--only", nargs="*", help="these case IDs only")
    parser.add_argument("--workers", type=int, default=1, help="scans at once")
    args = parser.parse_args()
    args.work = args.work.resolve()
    if args.action == "summary":
        summary(args)
        return
    if not (args.benchmark and args.sample):
        parser.error("run needs --benchmark and --sample")
    args.benchmark, args.sample = args.benchmark.resolve(), args.sample.resolve()
    args.archives = args.archives.resolve() if args.archives else None
    args.inputs = (args.inputs or args.work / "inputs").resolve()
    args.agent = args.agent.resolve()
    args.plans = args.plans.resolve() if args.plans else None
    args.worker_access = args.worker_access or load(args.config).get("worker_access", "read")
    run(args)


if __name__ == "__main__":
    main()
