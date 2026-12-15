#!/usr/bin/env python3
"""Run Reduce again on the saved candidates of finished runs, with no planner and no Map or follow-up worker.

A repeat resumes the final attempt of a finished replicate of --parent (a MapReduce or a feedback work directory) from
a seed: a copy of that attempt without its reducer records. The scan gets a feedback budget of zero. With that budget
the binary reuses every saved Map and follow-up record, starts no planner and no worker, keeps a failed first-pass
shard failed, and runs only the reducers, over the candidates that the saved attempt reduced. The task, the plan and
the scan settings are the saved ones.

A saved first-pass shard can hold an answer that was judged incomplete (a finding outside the snapshot, or a candidate
left open) and still gave candidates to the saved Reduce. Its record has no checkpoint, and a resumed scan with a
feedback budget drops a shard without one. The seed gives such a record the checkpoint that its own fields state and
marks it complete, so that the binary judges the saved answer again: the verdict and the candidates are the saved ones,
and no worker runs. The check candidates_equal_saved proves the result for every attempt.

Subcommands:
  copy   copy saved work directories into --out with the saved location replaced in every run file; files under a
         `snapshots` directory are copied unchanged, and a link into the saved location is made again in the copy
  run    --repetitions repeats of Reduce for every finished replicate of --parent, into --work

`run` reads no label: it writes the report, the cost and the checks of each repeat, and the analysis scripts score
them. Each repeat has the attempt allowance of the other arms (--retries + 1): an attempt whose reducer left a group
without a decision is followed by one that resumes it and reuses the decided groups, when the binary allows that.

The checks of a repeat are in its record:
  candidates_equal_saved  map-findings.json of every attempt has the bytes of the saved one
  tokens_outside_reduce   tokens of records other than reducer records that this repeat paid for; must be 0
  untraced_findings       reported findings that are not a saved candidate with only the severity changed; must be 0
"""

import argparse
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import realvuln as rv  # noqa: E402
import refine_arm  # noqa: E402

REDUCER_RECORDS = "reduce-[0-9]*.json"
# The reducer may change only this field of a finding it accepts.
REDUCER_FIELDS = ("severity",)


def copy_saved(source, target, saved, moved, in_snapshot=False):
    """Copy the tree `source` to `target`. Returns (files, files with the saved location replaced)."""
    target.mkdir(parents=True)
    files = replaced = 0
    for entry in sorted(source.iterdir()):
        to = target / entry.name
        snapshot = in_snapshot or entry.name == "snapshots"
        if entry.is_symlink():
            link = os.readlink(entry)
            to.symlink_to(link.replace(saved, moved), target_is_directory=entry.is_dir())
        elif entry.is_dir():
            counts = copy_saved(entry, to, saved, moved, snapshot)
            files, replaced = files + counts[0], replaced + counts[1]
        else:
            files += 1
            data = entry.read_bytes()
            try:
                text = None if snapshot else data.decode()
            except UnicodeDecodeError:
                text = None
            if text is not None and saved in text:
                to.write_text(text.replace(saved, moved))
                replaced += 1
            else:
                to.write_bytes(data)
    return files, replaced


def copy_command(args):
    saved, out = str(args.saved_prefix), args.out.resolve()
    if out.exists():
        raise SystemExit(f"{out} exists; a copy needs a new directory")
    report = {"saved_prefix": saved, "moved_to": str(out), "sources": []}
    for source in args.sources:
        source = source.resolve()
        if Path(saved) not in source.parents:
            raise SystemExit(f"{source} is not under {saved}")
        files, replaced = copy_saved(source, out / source.relative_to(saved), saved, str(out))
        report["sources"].append({"source": str(source), "files": files, "files_with_the_location_replaced": replaced})
    rv.save(out / "copy.json", report)
    print(json.dumps(report, indent=2))


def answered_incomplete(record):
    """Whether a first-pass shard record holds a whole answer that was judged incomplete."""
    return (record.get("status") == "incomplete" and record.get("error") is None
            and record.get("checkpoint") is None and bool(record.get("response")))


def with_checkpoint(record):
    """The record of an answered shard as a complete record: the checkpoint is the worker run that the fields of the
    record state. The record has no legacy cost, and a reused run is not paid again, so the cost is zero."""
    usage = record["usage"]
    checkpoint = {"cache_read_tokens": usage["cached_input"], "cache_write_tokens": usage["cache_creation"],
                  "continuations": record["continuations"], "cost_usd": 0.0, "elapsed_ms": record["elapsed_ms"],
                  "execution_id": record["execution_id"], "input_tokens": usage["input"],
                  "output_tokens": usage["output"], "reads": record["reads"], "text": record["response"],
                  "tool_call_count": record["tool_call_count"], "tool_calls": record["tool_calls"],
                  "turns_used": record["turns_used"], "wrap_up_ran": record["wrap_up_ran"]}
    return {**record, "checkpoint": checkpoint, "status": "complete"}


def make_seed(source, seed):
    """A copy of the finished attempt `source` without its reducer records, so that a scan resumed from it has every
    saved Map and follow-up record and no reducer decision to reuse."""
    if (seed / "seed.json").exists():
        return rv.load(seed / "seed.json")
    if seed.exists():
        shutil.rmtree(seed)
    seed.mkdir(parents=True)
    removed = sorted(path.name for path in source.glob(REDUCER_RECORDS))
    marked = []
    for path in sorted(source.iterdir()):
        if path.name in removed:
            continue
        shutil.copyfile(path, seed / path.name)
        if path.match("shard-[0-9]*.json") and answered_incomplete(rv.load(path)):
            rv.save(seed / path.name, with_checkpoint(rv.load(path)))
            marked.append(path.stem)
    manifest = {"source": str(source), "reducer_records_removed": len(removed),
                "answered_incomplete_shards_given_a_checkpoint": marked,
                "map_findings_sha256": rv.sha256_file(source / "map-findings.json"),
                "candidates": len(rv.load(source / "map-findings.json"))}
    rv.save(seed / "seed.json", manifest)
    return manifest


def repeat_command(args, snapshot, art, source, questions):
    """The scan that resumes `source` with a feedback budget of zero."""
    return [*rv.agent_command(args, snapshot, art), *args.scan_settings, "--plan", source / "plan.json",
            "--resume-from", source, "--refine-budget-usd", "0", "--refine-prices",
            ",".join(f"{price:g}" for price in refine_arm.prices_per_million(args.model)),
            "--refine-max-questions", str(questions)]


def untraced(findings, candidates):
    """IDs of reported findings that are not a candidate with at most the reducer's fields changed."""
    by_id = {candidate["id"]: candidate for candidate in candidates}
    same = lambda a, b: all(a[key] == b.get(key) for key in a if key not in REDUCER_FIELDS) and set(a) == set(b)
    return sorted(finding.get("id") or "" for finding in findings
                  if finding.get("id") not in by_id or not same(by_id[finding["id"]], finding))


def checks(attempts, seed, model):
    last = attempts[-1] if attempts else None
    saved = (seed / "map-findings.json").read_bytes()
    outside = rv.amr_cost(attempts, model, skip=("reduce-",), patterns=refine_arm.RECORD_PATTERNS)
    report = rv.load(last / "report.json", {}) if last else {}
    candidates = rv.load(last / "map-findings.json", []) if last else []
    return {"candidates_equal_saved": bool(attempts) and all(
                (art / "map-findings.json").exists() and (art / "map-findings.json").read_bytes() == saved
                for art in attempts),
            "tokens_outside_reduce": sum(outside[f"{field}_tokens"] for field in (
                "input", "cached_input", "output", "planner_input", "planner_cached_input", "planner_output")),
            "untraced_findings": len(untraced(report.get("findings", []), candidates)),
            "candidates": len(candidates), "reported": len(report.get("findings", []))}


def run_repeat(args, original, seed, out, snapshot, rep):
    """One repeat. A later attempt resumes this repeat's latest attempt with a report and reuses its reducer
    decisions, or the seed again."""
    out.mkdir(parents=True, exist_ok=True)
    questions = (rv.load(seed / "config.json", {}).get("refine") or {}).get("max_questions", refine_arm.MAX_QUESTIONS)
    recover = lambda index: {"status": rv.scan_status(out / f"attempt-{index}"),
                             "causes": refine_arm.incomplete_causes(out / f"attempt-{index}")}
    log = rv.AttemptLog(out / "history.json", args.retries + 1,
                        [int(p.name.split("-")[1]) for p in rv.attempt_dirs(out)], recover)
    while log.remaining() and not any(refine_arm.settled(entry) for entry in log.entries):
        # With an unresolved first-pass shard the binary reduces every group again, so the seed serves as well, and
        # only the seed has the checkpoints of the answered shards.
        finished = [path for path in rv.attempt_dirs(out) if (path / "report.json").exists()
                    and "unresolved_shards" not in refine_arm.incomplete_causes(path)]
        source = finished[-1] if finished else seed
        entry = log.start(map_concurrency=args.map_concurrency, resumed_from=str(source))
        art = out / f"attempt-{entry['index']}"
        code = rv.run_attempt(args, repeat_command(args, snapshot, art, source, questions), out / f"{art.name}.log")
        log.finish(entry, exit=code, status=rv.scan_status(art), causes=refine_arm.incomplete_causes(art))
    attempts = rv.attempt_dirs(out)
    last = attempts[-1] if attempts else None
    usage = rv.amr_cost(attempts, args.model, len(log.entries), patterns=refine_arm.RECORD_PATTERNS)
    record = {**rv.agent_record(args, out, log, last, usage),
              **{key: original[key] for key in ("repo", "model", "snapshot_commit")}, "arm": args.arm_name,
              "repetition": rep, "reduce_repeat_of": original["artifacts"], "seed": str(seed),
              "started": log.entries[0]["started_at"] if log.entries else time.time(),
              "agent_sha256": args.agent_sha256, "runner_sha256": rv.sha256_file(__file__),
              "harness_commit": args.harness_commit, "harness_dirty": args.harness_dirty,
              "incomplete_causes": refine_arm.incomplete_causes(last) if last else None,
              "map_findings": rv.amr_findings(rv.load(last / "map-findings.json", []) if last else []),
              "reduce_rejections": rv.reduce_rejections(last) if last else None,
              "checks": checks(attempts, seed, args.model)}
    for name, findings in (("results.json", record["findings"]), ("map-results.json", record["map_findings"])):
        rows, _ = rv.normalize(findings, snapshot)
        rv.save(out / name, rv.semgrep(rows, args.arm_name))
    return record


def repeat_job(args, original, seed, out, snapshot, rep):
    record = run_repeat(args, original, seed, out, snapshot, rep)
    rv.save(out / "record.json", record)
    check = record["checks"]
    print(f"{args.arm_name} {record['repo']}-{rep} {record['status']} attempts={len(record['attempts'])} "
          f"candidates={check['candidates']} reported={check['reported']} cost=${record['usage']['cost_usd']:.4f} "
          f"candidates_equal_saved={check['candidates_equal_saved']} "
          f"tokens_outside_reduce={check['tokens_outside_reduce']} untraced={check['untraced_findings']}", flush=True)
    return record


def pinned_settings(args, parent):
    return {"arm": args.arm_name, "api_base_url": args.api_base_url, "agent_sha256": args.agent_sha256,
            "runner_sha256": rv.sha256_file(__file__), "realvuln_sha256": rv.sha256_file(rv.__file__),
            "refine_arm_sha256": rv.sha256_file(refine_arm.__file__),
            "harness_commit": args.harness_commit, "harness_dirty": args.harness_dirty,
            "parent_work": str(args.parent), "parent_settings_sha256": rv.sha256_file(args.parent / "settings.json"),
            "parent_agent_sha256": parent["agent_sha256"], "scan_settings": args.scan_settings,
            "feedback_flags": ["--refine-budget-usd", "0"], "retries": args.retries}


def snapshot_of(parent, repo):
    """The parent's export of `repo`, checked against the content hash recorded when it was exported."""
    meta = rv.load(parent / "snapshots" / f"{repo}.json")
    snapshot = (parent / "snapshots" / repo).resolve()
    if meta is None or rv.tree_sha256(snapshot) != meta["content_sha256"]:
        raise SystemExit(f"{repo}: the export in {parent} is missing or changed")
    return snapshot


def campaign(args):
    parent = rv.load(args.parent / "settings.json")
    if parent is None:
        raise SystemExit(f"No settings.json in {args.parent}")
    arms = sorted(path.name for path in (args.parent / "runs").iterdir() if path.is_dir())
    if len(arms) != 1:
        raise SystemExit(f"{args.parent} must hold the runs of one arm, found {arms}")
    args.model, args.api_base_url = parent["model"], args.api_base_url or parent["api_base_url"]
    args.output_tokens, args.map_concurrency = parent["output_tokens"], parent["map_concurrency"]
    args.scan_settings = parent["amr_settings"]
    args.arm_name = args.arm_name or f"reduce-{arms[0]}"
    rv.pin_harness_revision(args)
    args.agent_sha256 = rv.sha256_file(args.agent)
    failures = 0
    with rv.replicate_lock(args.work / "runs" / args.arm_name):
        pinned = pinned_settings(args, parent)
        recorded = rv.load(args.work / "reduce-settings.json")
        if recorded is not None and recorded != pinned:
            raise SystemExit(f"Settings changed: {sorted(k for k in pinned if recorded.get(k) != pinned[k])}")
        rv.save(args.work / "reduce-settings.json", pinned)
        jobs = []
        for path in sorted((args.parent / "runs" / arms[0]).glob("*/record.json")):
            original = rv.load(path)
            if args.repos and original["repo"] not in args.repos:
                continue
            source = Path(original["artifacts"])
            if args.parent not in source.parents:
                raise SystemExit(f"{path}: the final attempt {source} is outside {args.parent}")
            seed = args.work / "seeds" / original["repo"]
            make_seed(source, seed)
            snapshot = snapshot_of(args.parent, original["repo"])
            for rep in range(1, args.repetitions + 1):
                out = args.work / "runs" / args.arm_name / f"{original['repo']}-{rep}"
                if not (out / "record.json").exists():
                    jobs.append((rep, original["repo"], original, seed, out, snapshot))
        # Repetition 1 of every repository first, then repetition 2, and so on.
        jobs.sort(key=lambda job: job[:2])
        with ThreadPoolExecutor(args.amr_workers) as pool:
            futures = [pool.submit(repeat_job, args, original, seed, out, snapshot, rep)
                       for rep, _, original, seed, out, snapshot in jobs]
        for future in futures:
            try:
                future.result()
            except Exception as exc:
                failures += 1
                print(f"job failed: {type(exc).__name__}: {exc}", flush=True)
    if failures:
        raise SystemExit(f"{failures} repeat jobs failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["copy", "run"])
    parser.add_argument("sources", nargs="*", type=Path, help="copy: saved work directories")
    parser.add_argument("--saved-prefix", type=Path, help="copy: the location that the saved run files name")
    parser.add_argument("--out", type=Path, help="copy: new directory that stands for --saved-prefix")
    parser.add_argument("--parent", type=Path, help="run: finished work directory (a copy), only read")
    parser.add_argument("--work", type=Path, help="run: work directory of the repeats")
    parser.add_argument("--agent", type=Path, default=rv.AMR_BINARY,
                        help="Release build of the amr binary (default: target/release/amr in this repository)")
    parser.add_argument("--repos", nargs="+", default=[])
    parser.add_argument("--repetitions", type=int, default=5, help="Repeats of Reduce for each replicate")
    parser.add_argument("--retries", type=int, default=2, help="Resumes after an unsettled attempt")
    parser.add_argument("--amr-workers", type=int, default=4, help="Concurrent repeats")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY", help="Environment variable holding the API key")
    parser.add_argument("--api-base-url", help="Endpoint (default: the parent's); a dry run names dry_endpoint.py")
    parser.add_argument("--allow-dirty", action="store_true", help="Run from a checkout with uncommitted changes")
    parser.add_argument("--arm-name", help="Arm name of the records (default: reduce-<arm of the parent>)")
    args = parser.parse_args()
    if args.command == "copy":
        if not args.sources or not args.saved_prefix or not args.out:
            raise SystemExit("copy needs the saved work directories, --saved-prefix and --out")
        copy_command(args)
        return
    if not args.parent or not args.work or not args.agent.is_file():
        raise SystemExit(f"run needs --parent, --work and the amr binary at --agent ({args.agent})")
    if not os.environ.get(args.api_key_env):
        raise SystemExit(f"run needs {args.api_key_env}")
    args.agent, args.parent, args.work = args.agent.resolve(), args.parent.resolve(), args.work.resolve()
    if args.work == args.parent or args.parent in args.work.parents:
        raise SystemExit("--work must be outside --parent: the parent is only read")
    campaign(args)


if __name__ == "__main__":
    main()
