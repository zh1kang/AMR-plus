"""Live pilot of the ledger-driven second pass on finished RealVuln MapReduce replicates.

For each chosen baseline replicate, `select` ranks the files no selector matched with a targeting rule from
simulate_realvuln.py and keeps the ones that fit the budget (a fraction of the replicate's own cost). `run` then resumes
the replicate with `--expand-coverage --expand-coverage-files LIST`, which keeps every first-pass shard as it was, runs
Map on the listed files only and reduces all findings in a fresh Reducer. A `replay` cell reduces the baseline's own
Map findings again with nothing added, to measure how much a fresh Reduce alone changes the score.

Settings match the frozen baseline (realvuln.py): model, endpoint, output cap, map concurrency and AMR settings.

    python3 evals/ledger/pilot_realvuln.py --work WORK --realvuln REALVULN --results BASELINE_RESULTS \\
      --out OUT --agent target/release/agent --repos ... --rules keywords smallest_first --budget 0.25
"""

import argparse
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "realvuln"))
import ledger as L  # noqa: E402
import realvuln as rv  # noqa: E402
import simulate_realvuln as S  # noqa: E402

LOCK = threading.Lock()


def select(art, snapshot, rule, budget_usd, exclude_tests=False):
    """The files a rule picks within the budget (all of them when the budget is None), their estimated cost, and the
    pool they came from."""
    ledger = L.build(art, snapshot)
    files = ledger["files"]
    pool = [p for p, f in files.items() if f["status"] == "no_match" and not (exclude_tests and S.is_test(p))]
    lines_read = sum(s["lines_read"] for s in ledger["shards"] if s["dispatched"])
    per_line = L.summary(ledger)["map_cost_usd"] / max(lines_read, 1)
    order = sorted(pool, key=S.rules(ledger)[rule])
    chosen, spent = S.spend(order, files, per_line, budget_usd)
    return chosen, spent, len(pool)


def score(scorer, repo, snapshot, findings, path):
    rows, invalid = rv.normalize(rv.amr_findings(findings), snapshot)
    rv.save(path, rv.semgrep(rows, "mapreduce"))
    return {**scorer.score(repo, path, "mapreduce"), "invalid": len(invalid)}


def run_cell(args, scorer, base, arm):
    repo, rep = base["repo"], base["repetition"]
    name = f"{repo}-{rep}-{arm}"
    out = args.out / "runs" / name
    record_path = args.out / "records" / f"{name}.json"
    if rv.load(record_path, {}).get("status") in ("complete", "incomplete"):
        return
    out.mkdir(parents=True, exist_ok=True)
    snapshot = args.work / "snapshots" / repo
    first = args.work / base["artifacts"]
    cmd_extra = ["--plan", first / "plan.json"]
    listed = None
    if arm == "replay":
        cmd_extra += ["--replay-reduce", first]
    else:
        budget = args.budget * base["usage"]["cost_usd"]
        chosen, estimate, pool = select(first, snapshot, arm, None if args.runtime_budget else budget,
                                        args.exclude_tests)
        listed = {"rule": arm, "budget_usd": round(budget, 4), "estimate_usd": round(estimate, 4),
                  "pool_files": pool, "files": len(chosen), "exclude_tests": args.exclude_tests,
                  "runtime_budget": args.runtime_budget}
        if args.expand_coverage_max_lines is not None:
            listed["expand_coverage_max_lines"] = args.expand_coverage_max_lines
        if args.expand_coverage_plan_context:
            listed["expand_coverage_plan_context"] = True
        (out / "files.txt").write_text("".join(f"{p}\n" for p in chosen))
        cmd_extra += ["--resume-from", first, "--expand-coverage", "--expand-coverage-files", out / "files.txt"]
        if args.expand_coverage_max_lines is not None:
            cmd_extra += ["--expand-coverage-max-lines", str(args.expand_coverage_max_lines)]
        if args.expand_coverage_plan_context:
            cmd_extra += ["--expand-coverage-plan-context"]
        if args.runtime_budget:
            prices = ",".join(f"{price * 1e6:g}" for price in rv.PRICES[args.model])
            cmd_extra += ["--expand-coverage-budget", f"{budget:.6f}", "--expand-coverage-prices", prices]
    attempts = []
    for index in range(args.attempts):
        art = out / f"attempt-{index}"
        if art.exists():
            attempts.append(art)
            if rv.scan_status(art) in ("complete", "incomplete"):
                break
            continue
        cmd = [*rv.agent_command(args, snapshot, art), *rv.AMR_SETTINGS, *cmd_extra]
        code = rv.run_attempt(args, cmd, out / f"attempt-{index}.log")
        attempts.append(art)
        with LOCK:
            print(f"{name} attempt {index} exit={code} status={rv.scan_status(art)}", flush=True)
        if rv.scan_status(art) in ("complete", "incomplete"):
            break
    final = attempts[-1]
    status = rv.scan_status(final)
    report = rv.load(final / "report.json", {})
    record = {"repo": repo, "rep": rep, "arm": arm, "status": status, "attempts": len(attempts),
              "artifacts": str(final), "listed": listed,
              "usage": rv.amr_cost(attempts, args.model, len(attempts)),
              "baseline_cost_usd": base["usage"]["cost_usd"],
              "baseline_matched": base["scores"]["final"]["matched_labels"],
              "coverage": report.get("execution", {}).get("coverage")}
    if status in ("complete", "incomplete"):
        record["final"] = score(scorer, repo, snapshot, report.get("findings", []), out / "results.json")
        record["map"] = score(scorer, repo, snapshot, rv.load(final / "map-findings.json", []),
                              out / "map-results.json")
        if listed:
            first_count = len(rv.load(first / "shards.json", []))
            new = [f for f in rv.load(final / "map-findings.json", [])
                   if int(str(f.get("shard_id") or "shard--1").rsplit("-", 1)[-1]) >= first_count]
            record["second_pass_map"] = score(scorer, repo, snapshot, new, out / "second-pass-map.json")
            shards = [rv.load(p, {}) for p in final.glob("shard-*.json")]
            added = rv.load(final / "shards.json", [])[first_count:]
            ran = [batch for batch in added if rv.load(final / f"{batch['id']}.json", {}).get("status") != "skipped"]
            files_run = sorted({signal["file"] for batch in ran for signal in batch["signals"]})
            (out / "files-run.txt").write_text("".join(f"{p}\n" for p in files_run))
            record["second_pass_shards"] = {
                "queued": len(added), "run": len(ran), "skipped": len(added) - len(ran),
                "complete": sum(s.get("status") == "complete" and not s.get("reused_from") for s in shards)}
            record["files_run"] = len(files_run)
    rv.save(record_path, record)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--realvuln", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True, help="frozen-baseline results directory")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--repos", nargs="+", required=True)
    parser.add_argument("--rules", nargs="+", default=["keywords", "smallest_first"])
    parser.add_argument("--budget", type=float, default=0.25, help="fraction of the replicate's own cost")
    parser.add_argument("--replay", action="store_true", help="also reduce each baseline's Map findings again")
    parser.add_argument("--exclude-tests", action="store_true", help="leave test files out of the ranked pool")
    parser.add_argument("--runtime-budget", action="store_true",
                        help="list the whole ranked pool and let the agent stop at the budget, instead of cutting the "
                             "list at the estimated cost")
    parser.add_argument("--expand-coverage-max-lines", type=int, default=None,
                        help="opt-in cap on source lines per second-pass shard")
    parser.add_argument("--expand-coverage-plan-context", action="store_true",
                        help="opt-in plan selector purposes and limitations in second-pass shard prompts")
    parser.add_argument("--cells", type=int, default=4, help="scans at once")
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--model", default="deepseek-ai/DeepSeek-V4.1-Flash-1017")
    parser.add_argument("--api-base-url", default="https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    parser.add_argument("--output-tokens", type=int, default=16384)
    parser.add_argument("--map-concurrency", type=int, default=48)
    args = parser.parse_args()
    for name in ("records", "runs"):
        (args.out / name).mkdir(parents=True, exist_ok=True)
    args.agent = args.agent.resolve()
    scorer = rv.Scorer(rv.Benchmark(args.realvuln))
    bases = [rv.load(p) for p in sorted((args.results / "records" / "mapreduce").glob("*/record.json"))]
    bases = [b for b in bases if b["repo"] in args.repos]
    # The pass resumes a replicate's report; one without a report (failed plan, provider failure) has none to resume.
    for b in bases:
        if b["status"] not in ("complete", "incomplete"):
            print(f"skipping {b['repo']}-{b['repetition']}: baseline status {b['status']}", flush=True)
    bases = [b for b in bases if b["status"] in ("complete", "incomplete")]
    arms = [*args.rules, *(["replay"] if args.replay else [])]
    cells = [(base, arm) for base in bases for arm in arms]
    pilot_meta = {"repos": args.repos, "rules": args.rules, "budget": args.budget,
                  "replay": args.replay, "exclude_tests": args.exclude_tests,
                  "runtime_budget": args.runtime_budget, "cells": len(cells), "agent": str(args.agent),
                  "agent_sha256": L_hash(args.agent), "model": args.model, "output_tokens": args.output_tokens}
    if args.expand_coverage_max_lines is not None:
        pilot_meta["expand_coverage_max_lines"] = args.expand_coverage_max_lines
    if args.expand_coverage_plan_context:
        pilot_meta["expand_coverage_plan_context"] = True
    reused = reused_out_conflict(rv.load(args.out / "pilot.json", {}), pilot_meta)
    if reused:
        key, value = reused
        sys.exit(f"{args.out} holds a pilot with a different {key} ({value!r}); its finished cells would be reused "
                 f"as this arm's results. Use a separate --out for each arm.")
    rv.save(args.out / "pilot.json", pilot_meta)
    with ThreadPoolExecutor(args.cells) as pool:
        list(pool.map(lambda cell: run_cell(args, scorer, *cell), cells))


# What decides a cell's result. A cell is named by repository, replicate and rule only, and a finished one is
# not run again, so a reused --out must agree on all of these. Repositories may differ: a retry can name a subset.
CELL_SETTINGS = ("budget", "exclude_tests", "runtime_budget", "agent_sha256", "model", "output_tokens",
                 "expand_coverage_max_lines", "expand_coverage_plan_context")


def reused_out_conflict(previous, meta):
    """The first setting `meta` changes from a previous pilot in the same --out, as (key, old value), or None."""
    if not previous:
        return None
    if previous.get("rules") is not None and set(meta["rules"]) - set(previous["rules"]):
        return "rules", previous["rules"]
    for key in CELL_SETTINGS:
        if previous.get(key) != meta.get(key):
            return key, previous.get(key)
    return None


def L_hash(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


if __name__ == "__main__":
    main()
