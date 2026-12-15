"""MAP token-efficiency A/B on RealVuln development repositories. (PLAN.md step 2b.)

Development set only. Each repository gets one fresh plan from the same binary. Both arms replay that plan under the
frozen RealVuln protocol (frozen MapReduce settings, up to 3 attempts, each resuming unfinished shards), so they
differ only in the MAP options:

  default  no MAP efficiency options, as in the frozen baseline
  lean     --map-exclude-tests --map-inline-code --map-wrap-up

Subcommands:
  plan   one plan-only run per repository (planner model calls only)
  run    every arm on every repository, REPEATS replicates each
  score  score final and Map findings with RealVuln's matcher, price tokens, and write the tables

    python3 evals/ledger/map_efficiency_ab.py plan --work WORK --realvuln REALVULN --agent AGENT --repos ...
    python3 evals/ledger/map_efficiency_ab.py run --work WORK --realvuln REALVULN --agent AGENT --repos ...
    python3 evals/ledger/map_efficiency_ab.py score --work WORK --realvuln REALVULN --repos ... --out OUT
"""

import argparse
import json
import os
import statistics as st
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "realvuln"))
import realvuln as rv  # noqa: E402

ARMS = {"default": [], "lean": ["--map-exclude-tests", "--map-inline-code", "--map-wrap-up"]}
MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
SAIL = "https://api.sailresearch.com/v1"
ATTEMPTS = 3


def command(args, repo, art):
    return [str(args.agent), "--api-base-url", SAIL, "--model", MODEL, "security-scan",
            str(args.work / "snapshots" / repo), "--completion", "--format", "json", "--scan-output-tokens", "16384",
            "--max-concurrency", str(args.map_concurrency), "--artifacts", str(art), *rv.AMR_SETTINGS]


def env(args):
    key = os.environ.get(args.api_key_env)
    if not key:
        raise SystemExit(f"{args.api_key_env} is not set")
    return {**os.environ, "AGENT_CODE_API_KEY": key}


def plan(args):
    bench = rv.Benchmark(args.realvuln)
    task = args.work / "task.txt"
    task.write_text(rv.TASK)
    (args.work / "plans").mkdir(parents=True, exist_ok=True)
    for repo in args.repos:
        rv.prepare(bench, args.work, repo)
        for attempt in range(ATTEMPTS):
            art = args.work / "plans" / f"{repo}-{attempt}"
            if (art / "plan.json").exists():
                break
            cmd = command(args, repo, art) + ["--plan-only", "--task-file", str(task)]
            with open(f"{art}.log", "wb") as log:
                subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env(args))
            if (art / "plan.json").exists():
                break
        found = sorted((args.work / "plans").glob(f"{repo}-[0-9]/plan.json"))
        print(f"{repo}: {'plan ' + found[0].parent.name if found else 'no plan'}", flush=True)


def plan_path(args, repo):
    found = sorted((args.work / "plans").glob(f"{repo}-[0-9]/plan.json"))
    if not found:
        raise SystemExit(f"{repo} has no plan; run the plan step first")
    return found[0]


def run(args):
    environment = env(args)
    plans = {repo: plan_path(args, repo) for repo in args.repos}

    def job(item):
        rep, repo, arm = item
        out = args.work / "runs" / arm / f"{repo}-{rep}"
        out.mkdir(parents=True, exist_ok=True)
        if (out / "record.json").exists():
            return f"{arm} {repo}-{rep}: done"
        started = time.monotonic()
        attempts = []
        for index in range(ATTEMPTS):
            art = out / f"attempt-{index}"
            cmd = command(args, repo, art) + ["--plan", str(plans[repo]), *ARMS[arm]]
            if attempts:
                cmd += ["--resume-from", str(out / f"attempt-{index - 1}")]
            begun = time.monotonic()
            with open(out / f"attempt-{index}.log", "wb") as log:
                code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=environment).returncode
            status = rv.scan_status(art)
            attempts.append({"index": index, "exit": code, "status": status,
                             "seconds": round(time.monotonic() - begun)})
            if status in rv.TERMINAL:
                break
        final = out / f"attempt-{attempts[-1]['index']}"
        report = rv.load(final / "report.json", {})
        record = {"repo": repo, "arm": arm, "rep": rep, "status": attempts[-1]["status"], "attempts": attempts,
                  "seconds": round(time.monotonic() - started), "plan": str(plans[repo].parent.name),
                  "usage": rv.amr_cost(rv.attempt_dirs(out), MODEL, len(attempts)),
                  "coverage": (report.get("execution") or {}).get("coverage"),
                  "shards": len(rv.load(final / "shards.json", [])),
                  "shards_complete": sum(rv.load(p, {}).get("status") == "complete" for p in final.glob("shard-*.json")),
                  "excluded_files": len(rv.load(final / "map-excluded.json", [])),
                  "findings": rv.amr_findings(report.get("findings", [])),
                  "map_findings": rv.amr_findings(rv.load(final / "map-findings.json", []))}
        rv.save(out / "record.json", record)
        return f"{arm} {repo}-{rep}: {record['status']}, {len(attempts)} attempt(s), ${record['usage']['cost_usd']:.3f}"

    jobs = [(rep, repo, arm) for rep in range(1, args.repeats + 1) for repo in args.repos for arm in ARMS]
    with ThreadPoolExecutor(args.scans) as pool:
        for line in pool.map(job, jobs):
            print(line, flush=True)


def tokens_in_shards(art_dirs):
    """Map tokens and requests over every fresh shard record of a replicate, counting each invocation once."""
    seen, totals = set(), dict.fromkeys(("input", "cached_input", "output", "shards", "tool_calls"), 0)
    for art in art_dirs:
        for path in sorted(art.glob("shard-*.json")):
            data = rv.load(path, {})
            if data.get("reused_from") or data.get("execution_id") in seen:
                continue
            seen.add(data.get("execution_id"))
            usage = data.get("usage") or {}
            for key in ("input", "cached_input", "output"):
                totals[key] += usage.get(key) or 0
            totals["shards"] += 1
            totals["tool_calls"] += len(data.get("tool_calls") or [])
    return totals


def score(args):
    bench = rv.Benchmark(args.realvuln)
    scorer = rv.Scorer(bench)
    p_in, p_cache, p_out = rv.PRICES[MODEL]
    cells = []
    for arm in ARMS:
        for record_path in sorted((args.work / "runs" / arm).glob("*/record.json")):
            record = rv.load(record_path)
            if record["repo"] not in args.repos:
                continue
            out = record_path.parent
            snapshot = args.work / "snapshots" / record["repo"]
            scored = {}
            for name, items in (("final", record["findings"]), ("map", record["map_findings"])):
                rows, _ = rv.normalize(items, snapshot)
                rv.save(out / f"{name}-results.json", rv.semgrep(rows, "mapreduce"))
                scored[name] = scorer.score(record["repo"], out / f"{name}-results.json", "mapreduce")
            shard_tokens = tokens_in_shards(rv.attempt_dirs(out))
            map_cost = (shard_tokens["input"] * p_in + shard_tokens["cached_input"] * p_cache
                        + shard_tokens["output"] * p_out)
            cells.append({"repo": record["repo"], "arm": arm, "rep": record["rep"], "status": record["status"],
                          "attempts": len(record["attempts"]), "seconds": record["seconds"],
                          "cost_usd": record["usage"]["cost_usd"], "accounting": record["usage"]["accounting"],
                          "map_cost_usd": round(map_cost, 6), "map_tokens": shard_tokens,
                          "shards": record["shards"], "shards_complete": record["shards_complete"],
                          "excluded_files": record["excluded_files"],
                          "files_read": (record.get("coverage") or {}).get("files_read"),
                          "recall": scored["final"]["recall"], "precision": scored["final"]["precision"],
                          "tp": scored["final"]["tp"], "fp": scored["final"]["fp"],
                          "map_recall": scored["map"]["recall"], "map_precision": scored["map"]["precision"],
                          "location_recall": scored["final"]["location_recall"],
                          "matched": scored["final"]["matched_labels"]})
    text = render(cells, args.repos)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ab-cells.json").write_text(json.dumps(cells, indent=1) + "\n")
    (args.out / "table.txt").write_text(text)
    print(text, end="")


def render(cells, repos):
    def mean(rows, key):
        values = [r[key] for r in rows if r[key] is not None]
        return st.mean(values) if values else float("nan")

    out = ["Per repository and arm, mean over replicates. Cost is all priced tokens (planner excluded: one shared "
           "plan); Map cost is fresh Map shards only.", "",
           "| Repository | Arm | Runs | Complete | Attempts | Cost | Map cost | Output tok/shard | Cached tok/shard | "
           "Tool calls/shard | Minutes | Strict recall | Precision | Map recall | Location recall |",
           "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for repo in repos:
        for arm in ARMS:
            rows = [c for c in cells if c["repo"] == repo and c["arm"] == arm]
            if not rows:
                continue
            per_shard = lambda key: st.mean(c["map_tokens"][key] / max(c["map_tokens"]["shards"], 1) for c in rows)
            out.append(f"| {repo} | {arm} | {len(rows)} | {sum(c['status'] == 'complete' for c in rows)} | "
                       f"{mean(rows, 'attempts'):.1f} | ${mean(rows, 'cost_usd'):.3f} | ${mean(rows, 'map_cost_usd'):.3f} | "
                       f"{per_shard('output'):,.0f} | {per_shard('cached_input'):,.0f} | {per_shard('tool_calls'):.1f} | "
                       f"{mean(rows, 'seconds') / 60:.0f} | {mean(rows, 'recall'):.3f} | {mean(rows, 'precision'):.3f} | "
                       f"{mean(rows, 'map_recall'):.3f} | {mean(rows, 'location_recall'):.3f} |")
    out += ["", "Lean minus default, per repository (means over replicates), and the spread between a repository's "
                "two default replicates:", "",
            "| Repository | Cost change | Strict recall change | Precision change | Default replicate spread (recall) |",
            "| --- | ---: | ---: | ---: | ---: |"]
    changes = []
    for repo in repos:
        d = [c for c in cells if c["repo"] == repo and c["arm"] == "default"]
        lean = [c for c in cells if c["repo"] == repo and c["arm"] == "lean"]
        if not d or not lean:
            continue
        cost = mean(lean, "cost_usd") / mean(d, "cost_usd") - 1
        recall = mean(lean, "recall") - mean(d, "recall")
        precision = mean(lean, "precision") - mean(d, "precision")
        spread = max(c["recall"] for c in d) - min(c["recall"] for c in d)
        changes.append((cost, recall))
        out.append(f"| {repo} | {cost:+.0%} | {recall:+.3f} | {precision:+.3f} | {spread:.3f} |")
    if changes:
        total = {arm: sum(c["cost_usd"] for c in cells if c["arm"] == arm) for arm in ARMS}
        out += ["", f"Total spend: default ${total['default']:.2f}, lean ${total['lean']:.2f} "
                    f"({total['lean'] / total['default'] - 1:+.0%}). Mean recall change over repositories: "
                    f"{st.mean(r for _, r in changes):+.3f}.", ""]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["plan", "run", "score"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--realvuln", type=Path, required=True)
    parser.add_argument("--repos", nargs="+", required=True)
    parser.add_argument("--agent", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--scans", type=int, default=4, help="scans at once")
    parser.add_argument("--map-concurrency", type=int, default=48)
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    args = parser.parse_args()
    args.work = args.work.expanduser().resolve()
    if args.agent:
        args.agent = args.agent.resolve()
    {"plan": plan, "run": run, "score": score}[args.command](args)


if __name__ == "__main__":
    main()
