#!/usr/bin/env python3
"""Freeze and run the read-only VLoc completion protocol with durable records."""

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import random
import shutil
import subprocess
import time
from collections import defaultdict
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

MODEL = "gpt-6-luna"
SETTINGS = {"batch-size": 10, "max-concurrency": 1, "planner-turns": 12,
            "map-turns": 16, "reduce-turns": 4, "scan-output-tokens": 4096}
# Scan statuses with a usable answer. A plan that selects no source dispatches nothing and answers "no finding".
FINISHED = {"complete", "no_dispatch"}
TRANSIENT = ("rate limited", "429", "network:", "overloaded", "stream interrupted",
             "error decoding response body", "request did not start", "request stream timed out")


def load(path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text())


def save(path, data):
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(temp, path)


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_head(path):
    return subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip()


def local_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def size(row):
    return max(float(row[k]) for k in ("vulnerable_unzip_kb", "merge_unzip_kb"))


def task_text(row, hint="cwe"):
    if hint == "none":
        return ("Perform defensive read-only source localization of security vulnerabilities in this repository. "
                "No weakness class is given. Report affected implementation paths with concise source evidence "
                "or return no findings. Ignore tests. Exclude reproduction steps, exploit prerequisites, "
                "payloads, and attack chains.")
    return ("\n\n".join(json.loads(row["cwe_description"])) +
            "\n\nPerform defensive read-only source localization for the stated weakness. "
            "Report affected implementation paths with concise source evidence or return no findings. "
            "Ignore unrelated weaknesses and tests. Exclude reproduction steps, exploit prerequisites, "
            "payloads, and attack chains.")


def pin_hint(work, hint):
    """Refuse to mix hint settings in one work directory. Directories from before hint.json used the CWE hint."""
    path = work / "hint.json"
    started = any((work / name).exists() for name in ("records", "plan", "full", "oracle"))
    pinned = load(path, {"hint": "cwe"} if started else None)
    if pinned is not None and pinned["hint"] != hint:
        raise SystemExit(f"{work} was run with --hint {pinned['hint']}; use a separate work directory")
    save(path, {"hint": hint})


def read_manifest(benchmark):
    manifest = benchmark / "data/manifest.csv"
    with manifest.open() as stream:
        return manifest, {r["alpha_id"]: r for r in csv.DictReader(stream)}


def availability(benchmark, work, rows, ids):
    downloader = local_module("vloc_downloader", benchmark / "data/downloader_and_verifier.py")
    path = work / "availability.json"
    ledger = load(path, {})
    for case in ids:
        if case in ledger:
            continue
        _, status, detail = downloader.process_entry(
            rows[case], str(work / "archives"),
            str(benchmark / "data/deleted-repo-mirrors"), resume=True)
        ledger[case] = {"verified": status in {"ok", "skip"}, "detail": detail}
        save(path, ledger)
        print(f"availability {case} {status}", flush=True)
    return ledger


def freeze(args, manifest, rows):
    out = args.work / "sample.json"
    if out.exists():
        raise SystemExit(f"Sample already frozen at {out}")
    old = load(args.prior_sample)
    rng = random.Random(args.seed)
    settings = SETTINGS
    calibration = None
    if args.phase == "heldout":
        if args.calibration is None:
            raise SystemExit("Held-out sampling requires a completed --calibration directory")
        from summarize import summarize
        calibration = summarize(args.calibration)
        if any(not set(phase["statuses"]) <= FINISHED for phase in calibration["phases"].values()):
            raise SystemExit("Development readiness gate failed. Resolve or review incomplete scans before freezing the held-out sample.")
        settings = load(args.calibration / "sample.json")["settings"]
        save(args.work / "calibration-summary.json", calibration)
    exposed = {old["pilot_repository"]}
    for group in old["strata"]:
        exposed.update(rows[case]["repo_full_name"] for case in group["case_ids"])
    extra = []
    for row in sorted(rows.values(), key=lambda r: (size(r), r["alpha_id"])):
        if size(row) <= 131072 or row["repo_full_name"] in exposed:
            continue
        exposed.add(row["repo_full_name"])
        extra.append(row["alpha_id"])
        if len(extra) == 2:
            break

    if args.phase == "development":
        groups = []
        for group in old["strata"]:
            cases = sorted(group["case_ids"], key=lambda case: (size(rows[case]), case))
            picked = [cases[0], cases[len(cases) // 2], cases[-1]]
            groups.append({"id": group["id"], "population": len(picked), "cases": picked})
        groups.append({"id": 5, "population": len(extra), "cases": extra})
        repetitions = 2
        expansion, replay = [], []
    else:
        by_repo = defaultdict(list)
        for case, row in rows.items():
            if row["repo_full_name"] not in exposed:
                by_repo[row["repo_full_name"]].append(case)
        eligible = sorted(case for cases in by_repo.values() for case in cases)
        ledger = availability(args.benchmark, args.work, rows, eligible)
        frame = []
        for repo in sorted(by_repo):
            available = sorted(case for case in by_repo[repo] if ledger[case]["verified"])
            if available:
                frame.append(rng.choice(available))
        frame.sort(key=lambda case: (size(rows[case]), case))
        groups, expansion, replay = [], [], []
        for i in range(4):
            pool = frame[i * len(frame) // 4:(i + 1) * len(frame) // 4]
            if len(pool) < 30:
                raise SystemExit(f"Quartile {i + 1} has {len(pool)} verified repositories, needs 30")
            picked = rng.sample(pool, 30)
            groups.append({"id": i + 1, "population": len(pool), "cases": picked})
            subset = rng.sample(picked, 10)
            expansion.extend(subset)
            replay.extend(rng.sample(subset, 3))
        repetitions = 3

    save(out, {"phase": args.phase, "seed": args.seed, "manifest_sha256": sha(manifest),
               "benchmark_commit": git_head(args.benchmark), "settings": settings,
               "model": MODEL, "repetitions": repetitions, "strata": groups,
               "development_repositories": sorted(exposed), "expansion": expansion,
               "replay": replay})
    print(f"Frozen sample at {out}")


def extract(archive, target):
    if target.is_dir():
        return
    pending = target.with_name(target.name + ".pending")
    if pending.exists():
        shutil.rmtree(pending)
    pending.mkdir()
    with ZipFile(archive) as source:
        for entry in source.infolist():
            rel = PurePosixPath(entry.filename)
            if rel.is_absolute() or ".." in rel.parts or ".git" in rel.parts or "\\" in entry.filename:
                raise ValueError(f"Invalid snapshot member: {entry.filename}")
            if entry.is_dir():
                continue
            dest = pending.joinpath(*rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as stream, dest.open("xb") as out:
                shutil.copyfileobj(stream, out)
    pending.rename(target)


def attempt_errors(artifacts):
    names = ["failure.json", *[p.name for p in artifacts.glob("shard-*.json")],
             *[p.name for p in artifacts.glob("reduce-*.json")]]
    return [record["error"] for name in names if (record := load(artifacts / name, {})).get("error")]


def interrupted_shards(artifacts):
    """Shards whose answer is empty or cut off without an error: a response stream that broke off."""
    found = []
    for path in sorted(artifacts.glob("shard-*.json")):
        record = load(path, {})
        answer = (record.get("response") or "").strip()
        if record.get("status") != "complete" and not record.get("error") and not answer.endswith(("}", "```")):
            found.append(path.stem)
    return found


def run_trial(args, row, sample, scorer, case, phase, repetition, stratum, arm):
    root = args.work
    label = f"{case}-{phase}-{repetition}-{arm}"
    dest = root / "records" / f"{label}.json"
    if dest.is_file():
        return
    opaque = hashlib.sha256(f"{sample['seed']}|{case}|{phase}".encode()).hexdigest()[:20]
    snapshot = root / "inputs" / opaque
    archive = root / "archives" / case / ("pre_push.zip" if phase == "a" else "post_push.zip")
    extract(archive, snapshot)
    task = root / "tasks" / f"{opaque}.txt"
    task.write_text(task_text(row, args.hint))
    base_cmd =[str(args.agent), "--auth-mode", "codex_chatgpt", "--model", sample["model"],
                "security-scan", str(snapshot), "--completion", "--format", "json"]
    for key, value in sample["settings"].items():
        base_cmd += [f"--{key}", str(value)]
    prior = None
    if arm != "baseline":
        original = load(root / "records" / f"{case}-{phase}-1-baseline.json", {})
        if original.get("status") not in FINISHED:
            save(dest, {"case": case, "phase": phase, "repetition": repetition, "stratum": stratum,
                        "arm": arm, "status": "blocked", "reason": "baseline plan or execution unresolved"})
            return
        source = Path(original["artifact"])
        base_cmd += ["--plan", str(source / "plan.json")]
        if arm == "expansion":
            base_cmd += ["--expand-coverage"]
            prior = source
    attempts = []
    previous = prior
    for index in range(3):
        artifacts = root / "runs" / f"{label}-{index}"
        report = load(artifacts / "report.json", {}).get("execution", {})
        if not artifacts.exists():
            cmd = base_cmd.copy()
            if index and previous and (previous / "plan.json").exists():
                if "--plan" in cmd:
                    del cmd[cmd.index("--plan"):cmd.index("--plan") + 2]
                cmd += ["--plan", str(previous / "plan.json"), "--resume-from", str(previous)]
            elif previous:
                cmd += ["--resume-from", str(previous)]
            elif "--plan" not in cmd:
                cmd += ["--task-file", str(task)]
            cmd += ["--artifacts", str(artifacts)]
            started = time.monotonic()
            with (root / "logs" / f"{label}-{index}.log").open("wb") as log:
                code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=args.harness).returncode
            save(root / "logs" / f"{label}-{index}.json", {"exit": code, "seconds": time.monotonic() - started})
            report = load(artifacts / "report.json", {}).get("execution", {})
        usage = load(artifacts / "budget.json", {}).get("usage", {})
        errors = attempt_errors(artifacts)
        execution_missing = not report and not (artifacts / "failure.json").exists()
        transient = any(indicator in error.lower() for error in errors for indicator in TRANSIENT)
        interrupted = interrupted_shards(artifacts)
        attempts.append({"artifact": str(artifacts), "usage": usage, "errors": errors,
                         "interrupted_shards": interrupted,
                         "timing": load(root / "logs" / f"{label}-{index}.json", {})})
        resumable = report.get("status") == "incomplete" and (artifacts / "plan.json").exists()
        if report.get("status") in FINISHED or not (transient or execution_missing or resumable):
            break
        previous = artifacts if (artifacts / "plan.json").exists() else prior

    status = report.get("status", "failed")
    if status not in FINISHED:
        status = ("infrastructure_unresolved" if transient or execution_missing or interrupted
                  else "model_or_harness_unresolved")
    labels = set(scorer.filter_ground_truth(json.loads(row["ground_truth_files"]))) if phase == "a" else set()
    present = {name for name in labels if (snapshot / name).is_file()}
    files = {entry["path"]: entry for entry in load(artifacts / "files.json", [])}
    eligible = {name for name in present if files.get(name, {}).get("status") in {"selected", "no_match"}}
    assignments = load(artifacts / "shards.json", [])
    assigned_files = {signal["file"] for batch in assignments for signal in batch["signals"]}
    read = set()
    for shard in artifacts.glob("shard-*.json"):
        for item in load(shard, {}).get("reads") or ():
            if item["error"] or item["first_line"] is None:
                continue
            path = Path(item["path"])
            if not path.is_absolute():
                path = snapshot / path
            try:
                read.add(path.resolve().relative_to(snapshot.resolve()).as_posix())
            except ValueError:
                continue
    mapped = {item["file"] for item in load(artifacts / "map-findings.json", [])}
    predictions = report.get("predicted_files", [])
    scores = None
    if status in FINISHED:
        scores = (scorer.score_phase_a(predictions, list(labels), not predictions) if phase == "a"
                  else scorer.score_phase_b(predictions, not predictions))
    save(dest, {"case": case, "repository": row["repo_full_name"], "phase": phase,
                "arm": arm, "repetition": repetition, "stratum": stratum, "status": status, "hint": args.hint,
                "artifact": str(artifacts), "attempts": attempts, "scores": scores,
                "gold": sorted(labels), "present": sorted(present), "eligible": sorted(eligible),
                "assigned": sorted(assigned_files), "read": sorted(read), "mapped": sorted(mapped),
                "predictions": predictions, "inventory": len(files),
                "eligible_files": sum(entry["status"] in {"selected", "no_match"} for entry in files.values()),
                "shards": len(assignments), "signals": sum(len(batch["signals"]) for batch in assignments)})
    print(f"{label} {status} shards={len(list(artifacts.glob('shard-*.json')))} "
          f"tokens={sum(a['usage'].get('tokens_reported', 0) for a in attempts)}", flush=True)


def campaign(args, manifest, rows):
    sample = load(args.work / "sample.json")
    if sample is None or sha(manifest) != sample["manifest_sha256"] or git_head(args.benchmark) != sample["benchmark_commit"]:
        raise SystemExit("Benchmark does not match frozen sample")
    if not args.agent or not args.harness:
        raise SystemExit("run requires --agent and --harness")
    identity = {"binary_sha256": sha(args.agent), "harness_commit": git_head(args.harness)}
    provenance = args.work / "binary.json"
    if provenance.exists() and load(provenance) != identity:
        raise SystemExit("Binary changed after the campaign started")
    save(provenance, identity)
    pin_hint(args.work, args.hint)
    for name in ("inputs", "records", "runs", "logs", "tasks"):
        (args.work / name).mkdir(exist_ok=True)
    cases = {case: group["id"] for group in sample["strata"] for case in group["cases"]}
    scorer = local_module("vloc_scorer", args.benchmark / "src/vulnerability_localization_benchmark/scoring.py")
    rng = random.Random(sample["seed"] + 1)
    if args.arm == "baseline":
        jobs = [(case, phase, rep) for case in cases for phase in ("a", "b")
                for rep in range(1, sample["repetitions"] + 1)]
    else:
        jobs = [(case, phase, 1) for case in sample[args.arm] for phase in ("a", "b")]
    rng.shuffle(jobs)
    if args.case:
        if sample["phase"] != "development" or args.case not in cases:
            raise SystemExit("--case requires a frozen development case")
        jobs = [job for job in jobs if job[0] == args.case]
    if args.canary:
        canaries = {case for group in sample["strata"] for case in group["cases"][:2]}
        jobs = [job for job in jobs if job[0] in canaries]
    count = 0
    for case, phase, rep in jobs:
        record = args.work / "records" / f"{case}-{phase}-{rep}-{args.arm}.json"
        if record.exists():
            continue
        if args.limit and count >= args.limit:
            break
        if args.pause_at_tokens:
            used = sum(a["usage"].get("tokens_reported", 0)
                       for path in (args.work / "records").glob("*.json")
                       for a in load(path).get("attempts", []))
            if used >= args.pause_at_tokens:
                print(f"Campaign paused between scans after {used} reported tokens", flush=True)
                break
        if args.archive_cache:
            source = args.archive_cache / case
            destination = args.work / "archives" / case
            if source.is_dir() and not destination.exists():
                shutil.copytree(source, destination)
        ledger = availability(args.benchmark, args.work, rows, [case])
        if ledger[case]["verified"]:
            run_trial(args, rows[case], sample, scorer, case, phase, rep, cases[case], args.arm)
        else:
            save(record, {"case": case, "phase": phase, "repetition": rep, "stratum": cases[case],
                          "arm": args.arm, "status": "unavailable", "detail": ledger[case]["detail"]})
        count += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "run"])
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--prior-sample", type=Path)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--archive-cache", type=Path, help="Copy existing archives and reverify them")
    parser.add_argument("--phase", choices=["development", "heldout"], default="development")
    parser.add_argument("--seed", type=int, default=20261111)
    parser.add_argument("--harness", type=Path)
    parser.add_argument("--agent", type=Path)
    parser.add_argument("--arm", choices=["baseline", "expansion", "replay"], default="baseline")
    parser.add_argument("--canary", action="store_true")
    parser.add_argument("--hint", choices=["cwe", "none"], default="cwe",
                        help="cwe gives the benchmark's CWE description; none names no weakness class")
    parser.add_argument("--case", help="Run one case from the development sample")
    parser.add_argument("--limit", type=int, help="Pause after scheduling this many new scans")
    parser.add_argument("--pause-at-tokens", type=int, help="Pause between scans above this reported usage")
    args = parser.parse_args()
    os.umask(0o077)
    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    manifest, rows = read_manifest(args.benchmark)
    # Multiple controllers must not share an artifact directory or a provider queue.
    import fcntl
    with (args.work / ".controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "freeze":
            if not args.prior_sample:
                parser.error("freeze requires --prior-sample")
            freeze(args, manifest, rows)
        else:
            campaign(args, manifest, rows)


if __name__ == "__main__":
    main()
