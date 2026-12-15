#!/usr/bin/env python3
"""Run the arm mapreduce-fb: feedback-guided refinement on finished MapReduce replicates of --parent.

Each replicate resumes from the parent's final attempt with its saved plan, so every Map shard is reused and not paid
again. The scan then builds a ledger of what Map read and reported, asks a refinement planner for up to six targeted
investigations, runs one worker per investigation, and runs the baseline Reduce (normal mode) over Map and
refinement findings. The planner and workers together have a hard cap of CAP_FRACTION times the parent replicate's
Sail-priced cost, priced with realvuln.PRICES.

With --no-ledger the round gets no first-pass information (--refine-no-ledger): the planner has no ledger, and a
worker has no first-pass finding of its start files. The cap, the investigation limit, the worker settings and
Reduce are those of the standard round. Such a variant needs its own --arm-name.

Subcommands:
  run      process every finished parent replicate that has no mapreduce-fb record yet
  follow   repeat `run` until every replicate the parent campaign planned has a mapreduce-fb record
  preview  build the ledger and planner prompt of one finished replicate into --out, without any model call
  score    rescore every record of --work and write summary.json and curve.json

The parent work directory is only read. The model, endpoint, output cap, concurrency and scan settings come from the
parent's settings.json. The binary, the parent's binary, this runner, realvuln.py, the harness revision, the parent
settings, the refinement flags, the cap rule and the attempt allowance are pinned in refine-settings.json, and one lock
covers the arm, so a restart or a second controller with other ones is refused. Records have the schema of
mapreduce-pp: scores `final` and `map` (Map plus refinement findings, before Reduce), and a cost that is the parent's
plus this arm's increment.
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import realvuln as rv  # noqa: E402

# --arm-name replaces it, so that variants of the arm have their own records in one analysis.
DEFAULT_ARM = "mapreduce-fb"
CAP_FRACTION = 0.20
MAX_QUESTIONS = 6
# --scale-questions: one investigation per SHARDS_PER_QUESTION first-pass shards, between MAX_QUESTIONS and the
# binary's limit. The fixed limit leaves most of the cap unused on a large repository.
SHARDS_PER_QUESTION = 10
SCALED_QUESTIONS_LIMIT = 20
CAP_RULE = (f"--refine-budget-usd = {CAP_FRACTION} x the parent replicate's usage.cost_usd (Sail prices), "
            "rounded to 6 decimals")
# Worker records of this arm: the refinement planner's and workers' as well, so the increment counts them and
# reconciles with budget.json.
RECORD_PATTERNS = (*rv.RECORD_PATTERNS, "refine-plan-attempt-*.json", "refine-[0-9]*.json")
# Incomplete causes another attempt cannot change: a first-pass shard the parent left unresolved stays so.
INHERITED_CAUSES = {"unresolved_shards"}


def prices_per_million(model):
    return [round(price * 1e6, 9) for price in rv.PRICES[model]]


def planner_settings(args):
    """The refinement planner's own settings, or None when it runs like the workers (the default)."""
    if not (args.planner_model or args.planner_reasoning_effort or args.planner_outside_cap):
        return None
    return {"model": args.planner_model or args.model, "reasoning_effort": args.planner_reasoning_effort,
            "outside_cap": args.planner_outside_cap,
            "prices_per_million": [round(price * 1e6, 9)
                                   for price in rv.OVERSEER_PRICES[args.planner_model or args.model]]}


def pinned_settings(args, parent):
    planner = planner_settings(args)
    return {**({"arm": args.arm_name} if args.arm_name != DEFAULT_ARM else {}), **({"planner": planner} if planner else {}),
            "agent_sha256": args.agent_sha256, "parent_agent_sha256": parent["agent_sha256"],
            "runner_sha256": rv.sha256_file(__file__), "realvuln_sha256": rv.sha256_file(rv.__file__),
            "harness_commit": args.harness_commit, "harness_dirty": args.harness_dirty,
            "parent_work": str(args.parent), "parent_settings_sha256": rv.sha256_file(args.parent / "settings.json"),
            "scan_settings": args.scan_settings,
            "refine_flags": ["--refine-max-questions", question_rule(args), *no_ledger_flags(args)],
            "cap_rule": CAP_RULE, "cap_fraction": CAP_FRACTION, "prices_per_million": prices_per_million(args.model),
            "retries": args.retries}


def no_ledger_flags(args):
    return ["--refine-no-ledger"] if args.no_ledger else []


def check_arm_name(args):
    """A round without the ledger is another arm, so its records must not carry the name of the standard arm."""
    if args.no_ledger and args.arm_name == DEFAULT_ARM:
        raise SystemExit(f"--no-ledger needs an --arm-name other than {DEFAULT_ARM}")


def configure(args):
    """Load the parent's settings into `args` and return them; refuse a parent this arm cannot resume."""
    parent = rv.load(args.parent / "settings.json")
    if parent is None:
        raise SystemExit(f"No settings.json in {args.parent}")
    args.model, args.api_base_url = parent["model"], parent["api_base_url"]
    args.output_tokens, args.map_concurrency = parent["output_tokens"], parent["map_concurrency"]
    args.scan_settings = parent["amr_settings"]
    args.parent_planner_model = parent.get("planner_model")
    if args.planner_model and not args.planner_outside_cap:
        raise SystemExit("--planner-model needs --planner-outside-cap: the cap is priced with the worker model")
    rv.pin_harness_revision(args)
    args.agent_sha256 = rv.sha256_file(args.agent)
    if "--map-wrap-up" not in args.scan_settings:
        raise SystemExit("The parent did not run the fixed protocol (--map-wrap-up)")
    return parent


def question_rule(args):
    if not args.scale_questions:
        return str(MAX_QUESTIONS)
    return (f"ceil(parent first-pass shards / {SHARDS_PER_QUESTION}), from {MAX_QUESTIONS} to "
            f"{SCALED_QUESTIONS_LIMIT}")


def max_questions(args, original):
    if not args.scale_questions:
        return MAX_QUESTIONS
    return max(MAX_QUESTIONS, min(SCALED_QUESTIONS_LIMIT, math.ceil(original["shards"] / SHARDS_PER_QUESTION)))


def refine_command(args, snapshot, art, source, cap, questions):
    planner = planner_settings(args) or {}
    return [*rv.agent_command(args, snapshot, art), *args.scan_settings, "--plan", source / "plan.json",
            "--resume-from", source, "--refine-budget-usd", f"{cap:.6f}", "--refine-prices",
            ",".join(f"{price:g}" for price in prices_per_million(args.model)), "--refine-max-questions", str(questions),
            *(["--refine-planner-model", args.planner_model] if args.planner_model else []),
            *(["--refine-planner-reasoning-effort", args.planner_reasoning_effort]
              if args.planner_reasoning_effort else []),
            *(["--refine-planner-prices", ",".join(f"{price:g}" for price in planner["prices_per_million"])]
              if planner.get("outside_cap") else []), *no_ledger_flags(args)]


def planner_cost(args, attempts, increment):
    """A refinement planner outside the cap, priced on its own: its tokens (the planner records of `attempts`) and
    their cost at the planner model's prices, plus `workers`, the fields of `increment` without those tokens."""
    settings = planner_settings(args)
    if not (settings and settings["outside_cap"]):
        return None
    rest = rv.amr_cost(attempts, args.model, skip=("refine-plan-attempt-",), patterns=RECORD_PATTERNS)
    fields = ("input_tokens", "cached_input_tokens", "output_tokens")
    tokens = {field: increment[field] - rest[field] for field in fields}
    cost = sum(tokens[field] * price for field, price in zip(fields, rv.OVERSEER_PRICES[settings["model"]]))
    return {"model": settings["model"], "prices_per_million": settings["prices_per_million"], **tokens,
            "cost_usd": round(cost, 6), "workers": {**{field: rest[field] for field in fields},
                                                    "cost_usd": rest["cost_usd"]}}


def incomplete_causes(art):
    return sorted((rv.load(art / "report.json", {}).get("execution") or {}).get("incomplete_causes") or [])


def settled(entry):
    """Whether another attempt cannot change the replicate: a terminal report, or an incomplete one whose only
    causes are inherited from the parent's Map."""
    status = entry.get("status")
    if status in rv.TERMINAL:
        return True
    causes = entry.get("causes")
    return status == "incomplete" and bool(causes) and set(causes) <= INHERITED_CAUSES


def refine_summary(art):
    data = rv.load(art / "refine-summary.json") if art else None
    if data is None:
        return None
    return {key: data.get(key) for key in ("disposition", "planner", "asked", "dispatched", "reused", "skipped",
                                            "failed", "findings", "cap_usd", "prior_usd", "cost_usd", "spent_usd",
                                            "cap_hit", "over_cap", "questions")}


def first_pass_shards_run(attempts, last):
    """First-pass Map shards this arm ran itself instead of reusing the parent's record."""
    shards = [shard["id"] for shard in rv.load(last / "shards.json", [])] if last else []
    ran = lambda data: data.get("execution_id") is not None and not data.get("reused_from")
    return sum(ran(rv.load(art / f"{shard}.json", {})) for art in attempts for shard in shards)


def run_refinement(args, original, original_dir, out, snapshot):
    """One mapreduce-fb replicate. An attempt is repeated only while the scan is unsettled (see `settled`); a later
    attempt resumes from this arm's latest attempt with a report, reusing every Map, refinement and Reduce record,
    else from the parent's final attempt. Each record states its disposition: refined, parent_without_map (the
    parent's planner failed, so its result and cost stand), missing_evidence (a parent artifact is gone; no metrics)
    or infrastructure_failed (no report)."""
    out.mkdir(parents=True, exist_ok=True)
    final = Path(original["artifacts"]) if original.get("artifacts") else None
    cap = round(CAP_FRACTION * original["usage"]["cost_usd"], 6)
    base = {**{k: original[k] for k in ("repo", "repetition", "model", "snapshot_commit")}, "arm": args.arm_name,
            "refinement_of": str(original_dir), "started": time.time(), "agent_sha256": args.agent_sha256,
            "runner_sha256": rv.sha256_file(__file__), "harness_commit": args.harness_commit,
            "harness_dirty": args.harness_dirty, "cap_usd": cap}
    if final is not None and (final / "failure.json").exists() and not (final / "plan.json").exists():
        return {**original, **base, "refinement_disposition": "parent_without_map", "attempts": [],
                "first_pass_shards_run": 0,
                "usage": {**original["usage"], "parent": original["usage"],
                          "increment": {"cost_usd": 0.0, "accounting": "complete"}}}
    if snapshot is None or final is None or not all((final / name).exists() for name in ("config.json", "plan.json")):
        return {**base, "refinement_disposition": "missing_evidence", "status": "refinement_unavailable",
                "attempts": [], "findings": [], "map_findings": [], "seconds": original["seconds"],
                "usage": {"cost_usd": 0.0, "accounting": "none"}}
    recover = lambda index: {"status": rv.scan_status(out / f"attempt-{index}"),
                             "causes": incomplete_causes(out / f"attempt-{index}")}
    log = rv.AttemptLog(out / "history.json", args.retries + 1,
                        [int(p.name.split("-")[1]) for p in rv.attempt_dirs(out)], recover)
    while log.remaining() and not any(settled(entry) for entry in log.entries):
        finished = [path for path in rv.attempt_dirs(out) if (path / "report.json").exists()]
        source = finished[-1] if finished else final
        entry = log.start(map_concurrency=args.map_concurrency, resumed_from=str(source))
        art = out / f"attempt-{entry['index']}"
        code = rv.run_attempt(args, refine_command(args, snapshot, art, source, cap, max_questions(args, original)), out / f"{art.name}.log")
        log.finish(entry, exit=code, status=rv.scan_status(art), causes=incomplete_causes(art))
    attempts = rv.attempt_dirs(out)
    last = attempts[-1] if attempts else None
    increment = rv.amr_cost(attempts, args.model, len(log.entries), patterns=RECORD_PATTERNS)
    # The cap covers the refinement planner and workers; the Reduce run again over the larger input is outside it.
    outside = rv.amr_cost(attempts, args.model, skip=("refine-",), patterns=RECORD_PATTERNS)["cost_usd"] or 0.0
    planner = planner_cost(args, attempts, increment)
    if planner:
        increment = {**increment, **planner.pop("workers")}
    usage = rv.escalation_cost(args, original, original_dir, increment)
    if planner:
        usage.update(planner=planner, cost_usd=round(usage["cost_usd"] + planner["cost_usd"], 6))
    record = {**rv.agent_record(args, out, log, last, usage), **base}
    config = rv.load(last / "config.json", {}) if last else {}
    first_pass = [shard["id"] for shard in rv.load(last / "shards.json", [])] if last else []
    increment_usd = increment["cost_usd"] or 0.0
    record.update(
        refinement_disposition="refined" if last and rv.has_status(last) else "infrastructure_failed",
        seconds=original["seconds"] + log.seconds(), refinement_seconds=log.seconds(), shards=len(first_pass),
        shards_complete=sum(rv.load(last / f"{shard}.json", {}).get("status") == "complete" for shard in first_pass),
        first_pass_shards_run=first_pass_shards_run(attempts, last),
        incomplete_causes=incomplete_causes(last) if last else None,
        reduce_mode="dedup_only" if config.get("reduce_dedup_only") else "normal",
        increment_pct=round(100 * increment_usd / original["usage"]["cost_usd"], 2)
        if original["usage"]["cost_usd"] else None,
        increment_split={"refinement_usd": round(increment_usd - outside, 6), "reduce_and_other_usd": round(outside, 6)},
        within_cap=increment_usd - outside <= cap + 1e-9,
        map_findings=rv.amr_findings(rv.load(last / "map-findings.json", []) if last else []),
        map_findings_source="map-findings.json of the last attempt: Map and refinement findings, deduplicated, "
                            "before Reduce",
        refinement=refine_summary(last), reduce_rejections=rv.reduce_rejections(last) if last else None)
    return record


def score_run(scorer, args, repo, arm, rep, record):
    """realvuln.score_run, plus the `map` score for this arm."""
    scored = rv.score_run(scorer, args, repo, arm, rep, record)
    if arm == args.arm_name and "map" not in scored:
        out = args.work / "runs" / arm / f"{repo}-{rep}"
        rows, _ = rv.normalize(record["map_findings"], args.work / "snapshots" / repo)
        rv.save(out / "map-results.json", rv.semgrep(rows, arm))
        scored["map"] = scorer.score(repo, out / "map-results.json", arm)
    return scored


def summarize(args, bench, scorer=None):
    """realvuln.summarize with this arm's scoring, so a rescore keeps the `map` score."""
    rv.summarize(args, bench, scorer, score=score_run)


def refine_job(args, scorer, original, original_dir, out, snapshot):
    record = run_refinement(args, original, original_dir, out, snapshot)
    measured = rv.is_measured(record) and record.get("refinement_disposition") != "missing_evidence"
    record["scores"] = (score_run(scorer, args, record["repo"], args.arm_name, record["repetition"], record)
                        if measured else None)
    rv.save(out / "record.json", record)
    if record.get("first_pass_shards_run"):
        print(f"WARNING {args.arm_name} {record['repo']}-{record['repetition']} ran {record['first_pass_shards_run']} "
              "first-pass Map shards", flush=True)
    scores = record["scores"] or {}
    summary = record.get("refinement") or {}
    print(f"{args.arm_name} {record['repo']}-{record['repetition']} {record['refinement_disposition']} {record['status']} "
          f"recall={scores.get('final', {}).get('recall', 'n/a')} map_recall={scores.get('map', {}).get('recall', 'n/a')} "
          f"cost=${record['usage']['cost_usd']:.3f} "
          f"increment=${(record['usage'].get('increment') or {}).get('cost_usd') or 0.0:.4f} cap=${record['cap_usd']:.4f} "
          f"questions={summary.get('asked')} first_pass_run={record.get('first_pass_shards_run')}", flush=True)
    return record


def pending_jobs(args, bench):
    jobs = []
    for path in sorted((args.parent / "runs" / "mapreduce").glob("*/record.json")):
        original = rv.load(path)
        out = args.work / "runs" / args.arm_name / f"{original['repo']}-{original['repetition']}"
        if (args.repos and original["repo"] not in args.repos) or (out / "record.json").exists():
            continue
        jobs.append((original, path.parent, out, rv.parent_snapshot(args, bench, original["repo"])))
    return jobs


def run_pending(args, bench, scorer):
    """Process every finished parent replicate without a record. Returns the number of failed jobs."""
    jobs = pending_jobs(args, bench)
    with ThreadPoolExecutor(args.amr_workers) as pool:
        futures = [pool.submit(refine_job, args, scorer, *job) for job in jobs]
    failures = 0
    for future in futures:
        try:
            future.result()
        except Exception as exc:
            failures += 1
            print(f"job failed: {type(exc).__name__}: {exc}", flush=True)
    return failures


def parent_done(args):
    """Whether every MapReduce replicate the parent campaign planned (within --repos) has a record."""
    missing = [job for job in rv.missing_jobs(args.parent)
               if job[1] == "mapreduce" and (not args.repos or job[0] in args.repos)]
    return not missing


def prepare_work(args, parent, bench):
    """Pin the settings and give --work a copy of the parent's settings.json. Call with the arm's lock held."""
    pinned = pinned_settings(args, parent)
    recorded = rv.load(args.work / "refine-settings.json")
    if recorded is not None and recorded != pinned:
        raise SystemExit(f"Refinement settings changed: {sorted(k for k in pinned if recorded.get(k) != pinned[k])}")
    if args.work != args.parent:
        own = rv.load(args.work / "settings.json")
        if own is not None and own != parent:
            raise SystemExit(f"{args.work} holds another campaign's settings.json")
        rv.save(args.work / "settings.json", parent)
    rv.save(args.work / "refine-settings.json", pinned)


def campaign(args, bench, follow):
    parent = configure(args)
    if args.work.resolve() in (args.parent.resolve(), *args.parent.resolve().parents) and args.work != args.parent:
        raise SystemExit("--work must not contain the parent work directory")
    if args.work == args.parent:
        raise SystemExit("--work must differ from --parent: the parent is only read")
    scorer = rv.Scorer(bench)
    failures = 0
    with rv.replicate_lock(args.work / "runs" / args.arm_name):
        prepare_work(args, parent, bench)
        deadline = time.time() + args.follow_hours * 3600
        while True:
            done_before = parent_done(args)
            failures += run_pending(args, bench, scorer)
            if not follow or (done_before and not pending_jobs(args, bench)):
                break
            if time.time() > deadline:
                print(f"follow stopped at the {args.follow_hours} h deadline", flush=True)
                break
            time.sleep(args.poll_seconds)
    summarize(args, bench, scorer)
    if failures:
        raise SystemExit(f"{failures} refinement jobs failed")


def preview(args, bench):
    """Run --refine-preview on one finished parent replicate into --out: ledger.json, refine-planner-prompt.txt and
    refine-preview.json, without any model call."""
    configure(args)
    path = args.parent / "runs" / "mapreduce" / f"{args.repo}-{args.repetition}" / "record.json"
    original = rv.load(path)
    if original is None:
        raise SystemExit(f"No record at {path}")
    final = Path(original["artifacts"])
    snapshot = rv.prepare(bench, args.parent, args.repo)
    cap = round(CAP_FRACTION * original["usage"]["cost_usd"], 6)
    cmd = [*refine_command(args, snapshot, args.out, final, cap, max_questions(args, original)), "--refine-preview"]
    with open(args.out.parent / f"{args.out.name}.log", "wb") as log:
        code = subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT,
                              env={**os.environ, "AMR_API_KEY": os.environ.get(args.api_key_env, "")}).returncode
    ledger = rv.load(args.out / "ledger.json", {})
    print(json.dumps({"exit": code, "status": rv.scan_status(args.out), "cap_usd": cap,
                      "ledger_chars": ledger.get("text_chars"), "ledger_approx_tokens": ledger.get("approx_tokens"),
                      "planner_prompt": str(args.out / "refine-planner-prompt.txt"),
                      "budget": rv.load(args.out / "budget.json", {}).get("usage", {}).get("requests")}, indent=2))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["run", "follow", "preview", "score"])
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln benchmark checkout")
    parser.add_argument("--parent", type=Path, help="Finished MapReduce work directory, only read")
    parser.add_argument("--work", type=Path, required=True, help="Work directory of this arm")
    parser.add_argument("--agent", type=Path, default=rv.AMR_BINARY,
                        help="Release build of the amr binary (default: target/release/amr in this repository)")
    parser.add_argument("--repos", nargs="+", default=[])
    parser.add_argument("--retries", type=int, default=2, help="Resumes after an unsettled attempt")
    parser.add_argument("--amr-workers", type=int, default=4, help="Concurrent replicates")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY", help="Environment variable holding the API key")
    parser.add_argument("--allow-dirty", action="store_true", help="Run from a checkout with uncommitted changes")
    parser.add_argument("--arm-name", default=DEFAULT_ARM, help="Arm name of the records, for a variant of the arm")
    parser.add_argument("--planner-model", choices=sorted(rv.OVERSEER_PRICES),
                        help="Model of the refinement planner (opt-in; the worker model otherwise)")
    parser.add_argument("--planner-reasoning-effort",
                        choices=["none", "minimal", "low", "medium", "high", "xhigh", "max"],
                        help="Reasoning effort of the refinement planner (opt-in; the endpoint's default otherwise)")
    parser.add_argument("--planner-outside-cap", action="store_true",
                        help="Price the refinement planner on its own and cap the workers alone")
    parser.add_argument("--no-ledger", action="store_true",
                        help="Give the round no first-pass information: no ledger for the planner, no first-pass "
                             "findings for the workers")
    parser.add_argument("--scale-questions", action="store_true",
                        help="Scale the investigation limit with the parent's first-pass shard count")
    parser.add_argument("--poll-seconds", type=int, default=300, help="follow: wait between passes")
    parser.add_argument("--follow-hours", type=float, default=48.0, help="follow: stop after this many hours")
    parser.add_argument("--repo", help="preview: repository")
    parser.add_argument("--repetition", type=int, default=1, help="preview: replicate")
    parser.add_argument("--out", type=Path, help="preview: new artifact directory")
    args = parser.parse_args()
    args.work = args.work.resolve()
    check_arm_name(args)
    bench = rv.Benchmark(args.realvuln)
    if args.command == "score":
        rv.check_benchmark(args.work, bench)
        summarize(args, bench)
        return
    if not args.agent.is_file() or not args.parent:
        raise SystemExit(f"{args.command} needs the amr binary at --agent ({args.agent}) and --parent")
    args.agent, args.parent = args.agent.resolve(), args.parent.resolve()
    rv.check_benchmark(args.parent, bench)
    if args.command == "preview":
        if not args.repo or not args.out:
            raise SystemExit("preview needs --repo and --out")
        args.out = args.out.resolve()
        raise SystemExit(preview(args, bench))
    if not os.environ.get(args.api_key_env):
        raise SystemExit(f"{args.command} needs {args.api_key_env}")
    campaign(args, bench, follow=args.command == "follow")


if __name__ == "__main__":
    main()
