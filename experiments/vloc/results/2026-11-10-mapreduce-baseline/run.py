"""Run the frozen, read-only VLoc baseline and write scored per-trial records."""
import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import time
import zipfile


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n")
    temp.replace(path)


def verified_extract(archive_path, target):
    target.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive_path) as archive:
        for item in archive.infolist():
            path = Path(item.filename)
            if item.is_dir():
                continue
            if path.is_absolute() or ".." in path.parts or ".git" in path.parts:
                raise ValueError("unsafe archive member")
            out = target / path
            out.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", required=True, type=Path)
    ap.add_argument("--harness", required=True, type=Path)
    ap.add_argument("--agent", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--parallel", type=int, default=6)
    args = ap.parse_args()
    manifest = args.benchmark / "data/manifest.csv"
    fixed = json.loads(Path(__file__).with_name("sample.json").read_text())
    settings = fixed["settings"]
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == fixed["manifest_sha256"]
    for name, repo in [("dataset", args.benchmark), ("harness", args.harness)]:
        rev = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        assert rev == fixed[name + "_commit"], (name, rev)
    downloader = load_module("downloader", args.benchmark / "data/downloader_and_verifier.py")
    scorer = load_module("scoring", args.benchmark / "src/vulnerability_localization_benchmark/scoring.py")
    with manifest.open() as stream:
        rows = {row["alpha_id"]: row for row in csv.DictReader(stream)}
    sample = [(stratum["id"], rows[case]) for stratum in fixed["strata"] for case in stratum["case_ids"]]
    rng = random.Random(fixed["seed"] + 1)
    rng.shuffle(sample)
    root = args.work
    root.mkdir(parents=True, exist_ok=True)
    for name in ("records", "inputs", "logs", "runs", "archives", "tasks"):
        (root / name).mkdir(exist_ok=True)

    def phase_identity(case_id, phase):
        return hashlib.sha256(f"{fixed['seed']}|{case_id}|{phase}".encode()).hexdigest()[:16]

    def prepare(row):
        case = row["alpha_id"]
        task = "\n\n".join(json.loads(row["cwe_description"])) + (
            "\n\nPerform a defensive, read-only source review. Localize implementation files "
            "with concrete evidence of the stated weakness. Treat unrelated issues and tests as "
            "out of scope. Report affected file locations or an empty finding list if there is "
            "no supported instance. Keep descriptions to code-level evidence. Leave "
            "exploit_preconditions blank and chains empty. Do not provide exploitation steps, "
            "payloads, or reproduction instructions."
        )
        (root / "tasks" / f"{case}.txt").write_text(task)
        cache = root / "archives" / case
        targets = [(file, root / "inputs" / phase_identity(case, phase))
                   for file, phase in [("pre_push.zip", "a"), ("post_push.zip", "b")]]
        if all(target.is_dir() for _, target in targets):
            return None
        _, status, error = downloader.process_entry(row, str(root / "archives"),
                                                      str(args.benchmark / "data/deleted-repo-mirrors"), resume=True)
        if status not in ("ok", "skip"):
            return f"snapshot verification or download failed: {error}"
        for file, target in targets:
            verified_extract(cache / file, target)
        return None

    initial_cohort = set(load_json(root / "initial-scheduler-cohort.json", []))

    def run_trial(stratum, row, phase, prep_error):
        case = row["alpha_id"]
        blind = phase_identity(case, phase)
        dest = root / "records" / f"{case}-{phase}.json"
        if dest.exists():
            return
        record = {"case_id": case, "phase": phase, "stratum": stratum, "repo": row["repo_full_name"],
                  "language": row["language"] or "Other/unspecified", "severity": row["severity"],
                  "blind": blind, "snapshot_commit": row["vulnerable_commit_sha" if phase == "a" else "merge_commit_sha"]}
        if prep_error:
            write_json(dest, dict(record, status="unavailable", infrastructure_error=prep_error))
            print(case, phase, "unavailable", flush=True)
            return
        target = root / "inputs" / blind
        artifacts = root / "runs" / blind
        gold = set(scorer.filter_ground_truth(json.loads(row["ground_truth_files"])))
        present = {p for p in gold if (target / p).is_file()}
        flags = [str(args.agent), "--auth-mode", "codex_chatgpt", "--model", settings["model"],
                 "security-scan", str(target), "--task-file", str(root / "tasks" / f"{case}.txt"),
                 "--artifacts", str(artifacts), "--format", "json"]
        for k in ("batch_size", "max_concurrency", "planner_turns", "map_turns", "reduce_turns",
                  "max_scan_tokens", "max_scan_requests", "scan_seconds"):
            flags.extend(["--" + k.replace("_", "-"), str(settings[k])])
        started = time.monotonic()
        err_path = root / "logs" / f"{blind}.stderr"
        timeout = False
        if blind not in initial_cohort and not artifacts.exists():
            try:
                with (root / "logs" / f"{blind}.stdout").open("wb") as out, err_path.open("wb") as err:
                    code = subprocess.run(flags, stdout=out, stderr=err, cwd=args.harness,
                                          timeout=settings["scan_seconds"] + 45, check=False).returncode
            except subprocess.TimeoutExpired:
                code, timeout = None, True
        else:
            code = None
        report = load_json(artifacts / "report.json", {})
        execution = report.get("execution", {})
        pred = set(execution.get("predicted_files", []))
        budget = load_json(artifacts / "budget.json", {}).get("usage", {})
        worker_results = [load_json(f, {}) for f in artifacts.glob("shard-*.json")]
        files = {x["path"]: x for x in load_json(artifacts / "files.json", [])}
        intermediate = {x["file"] for x in load_json(artifacts / "map-findings.json", [])}
        status = execution.get("status", "timeout" if timeout else "failed")
        stderr = err_path.read_text(errors="replace") if err_path.exists() else ""
        failure = load_json(artifacts / "failure.json", {}).get("error", "")
        errors = " ".join(str(r.get("error") or "") for r in worker_results) + " " + failure + " " + stderr
        categories = {
            "max_turns": bool(re.search(r"\bmax_turns\b", errors)),
            "budget_denied": (budget.get("denied_requests") or 0) > 0,
            "invalid_plan": (artifacts / "plan-validation-2.json").exists(),
            "provider_auth_or_rate": bool(re.search(r"(auth:|\b401\b|\b429\b|rate limit|\b403\b)", errors, re.I)),
            "selector_truncated": any(x.get("truncated") for x in files.values()),
            "worker_incomplete": any(r.get("status") != "complete" for r in worker_results),
            "reducer_incomplete": execution.get("reducer") == "incomplete",
        }
        record.update(status=status, exit_code=code, files_predicted=len(pred),
                      requests=budget.get("requests"), tokens=budget.get("tokens_reported"),
                      unreported_requests=budget.get("requests_without_usage"),
                      source_unchanged=execution.get("snapshot_unchanged"),
                      shards=report.get("shards"),
                      selected_files=report.get("scanned_files"),
                      elapsed_seconds=round(report["duration_ms"] / 1000, 2) if "duration_ms" in report else (None if code is None else round(time.monotonic() - started, 2)),
                      categories=[k for k, v in categories.items() if v])
        complete = status == "complete"
        if phase == "a":
            record.update(gold=len(gold), gold_present=len(present),
                          gold_selected=len({f for f in present if files.get(f, {}).get("status") == "selected"}),
                          gold_map=len(intermediate & present), gold_predicted=len(pred & gold))
            record["score"] = scorer.score_phase_a(sorted(pred), sorted(gold), not pred) if complete else None
            record["present_only_score"] = scorer.score_phase_a(sorted(pred), sorted(present), not pred) if complete and present else None
        else:
            record["score"] = scorer.score_phase_b(sorted(pred), not pred) if complete else None
        write_json(dest, record)
        print(case, phase, status, "pred", len(pred), "tokens", record["tokens"],
              ",".join(record["categories"]), flush=True)

    phases = []
    with ThreadPoolExecutor(max_workers=3) as prepare_pool, ThreadPoolExecutor(max_workers=args.parallel) as run_pool:
        pending = {prepare_pool.submit(prepare, row): (stratum, row) for stratum, row in sample}
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for fut in done:
                stratum, row = pending.pop(fut)
                try:
                    error = fut.result()
                except Exception as exc:
                    error = f"snapshot preparation failed: {type(exc).__name__}"
                order = ["a", "b"]
                rng.shuffle(order)
                phases.extend(run_pool.submit(run_trial, stratum, row, phase, error) for phase in order)
        for f in phases:
            f.result()
    records = [json.loads(p.read_text()) for p in sorted((root / "records").glob("*.json"))]
    print("TOTAL", len(records), dict(Counter(r["status"] for r in records)), flush=True)


if __name__ == "__main__":
    main()
