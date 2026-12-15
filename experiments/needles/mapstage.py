#!/usr/bin/env python3
"""What the Map stage did with each needle, read from the shard records of every scan, finished or not.

    python3 evals/needles/mapstage.py --cases CASES --splits dev test_a --work WORK --snapshots SNAPSHOTS \
        --arm mapreduce --judge claude:sonnet --cache CACHE --out OUT

A Map worker does not depend on any other worker, so a finished shard of an interrupted scan is the shard a finished
scan would have produced. This reads those shards and answers three questions for every needle:

    planned   did a selector of the plan match the needle's file, so that a shard was queued for it?
    read      did a worker that finished read the needle's lines?
    verdict   does a Map finding describe the needle's root cause, by the judge?

The recognition rate is the share of read needles with a `match`. In a scan that was stopped, shards still queued
for a needle's file could have added a match, so for those scans the rate is a floor.

This is the Map stage only. Reduce can merge or drop a finding, so these rates are a ceiling on what the report of
the same scan would have held.

With `--which fixed` the scans read are scans of the patched snapshots. The judge is still shown the flaw as it was
(the vulnerable code and the patch) and each finding with the patched code it points at, so a `match` there is a
reader reporting a flaw that has been removed: a false alarm, or a fix that did not hold.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run as R  # noqa: E402

RV, L = R.RV, R.L
ACCEPTED = "accepted"


def parse_findings(text):
    """The findings a Map worker's reply holds, in the judge's format. A reply without a findings object gives []."""
    decoder, at = json.JSONDecoder(), (text or "").find("{")
    while at != -1:
        try:
            value, _ = decoder.raw_decode(text, at)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict) and isinstance(value.get("findings"), list):
            rows = []
            for item in value["findings"]:
                if not isinstance(item, dict) or not isinstance(item.get("file"), str):
                    continue
                span = item.get("line_range") if isinstance(item.get("line_range"), list) else []
                span = [n for n in span if isinstance(n, int)]
                rows.append({"file": item["file"], "start_line": span[0] if span else None,
                             "end_line": span[-1] if span else None, "cwe": item.get("cwe"),
                             "title": item.get("title"), "severity": item.get("severity"),
                             "confidence": item.get("confidence"), "root_cause": item.get("root_cause"),
                             "evidence": item.get("evidence"), "preconditions": item.get("exploit_preconditions")})
            return rows
        at = text.find("{", at + 1)
    return []


def shard_table(run_dir, snapshot, model=None):
    """Shard ID -> {files, outcome, reads, findings, cost_usd} over the attempts that share the replicate's plan.

    `model` prices a shard's tokens (list price for a Claude model); without one the baseline model's price is used.

    A resumed attempt copies the records of shards that finished and runs the rest again, so the record kept for a
    shard is an accepted one if any attempt has it, and otherwise the latest. None if no attempt got as far as a plan.
    """
    planned = [art for art in RV.attempt_dirs(Path(run_dir)) if (art / "shards.json").exists()]
    if not planned:
        return None
    snapshot, table = Path(snapshot).resolve(), {}
    for batch in R.load(planned[-1] / "shards.json", []):
        table[batch["id"]] = {"files": sorted({s["file"] for s in batch["signals"]}), "outcome": None,
                              "reads": {}, "findings": [], "cost_usd": 0.0, "tool_calls": 0, "output_tokens": 0,
                              "seconds": 0.0}
    for art in planned:
        for path in art.glob("shard-*.json"):
            entry, record = table.get(path.stem), R.load(path, {})
            if entry is None or entry["outcome"] == ACCEPTED:
                continue
            outcome = record.get("outcome") or record.get("status")
            usage = record.get("usage")
            entry.update(outcome=outcome, reads=L.shard_reads(record, snapshot),
                         cost_usd=R.dollars(usage, model) if model else L.cost(usage),
                         tool_calls=record.get("tool_call_count") or 0,
                         output_tokens=(usage or {}).get("output") or 0,
                         seconds=(record.get("elapsed_ms") or 0) / 1000,
                         findings=parse_findings(record.get("response")) if outcome == ACCEPTED else [])
    return table


def needle_row(needle, table, finished):
    """Where one needle stands in one scan's Map stage.

    `reached`: a shard was queued for the needle's file and every such shard finished (or the whole scan did), so
    what the Map stage made of the needle is known.
    """
    if table is None:
        return {"planned": False, "reached": False, "state": "no_plan", "gold_shards": 0, "gold_accepted": 0,
                "lines_read": False, "readers": 0, "reader_ids": [], "assigned_ids": []}
    gold = needle["gold_lines"]
    mine = [s for s in table.values() if set(s["files"]) & set(gold)]
    accepted = [s for s in mine if s["outcome"] == ACCEPTED]
    assigned = sorted(name for name, s in table.items() if s["outcome"] == ACCEPTED and set(s["files"]) & set(gold))
    reached = bool(mine) and (finished or len(accepted) == len(mine))
    readers = sorted(name for name, s in table.items() if s["outcome"] == ACCEPTED and any(
        R.overlaps(first, last, gold[path], R.LINE_TOLERANCE)
        for path, lines in s["reads"].items() if path in gold for first, last in L.merge(lines)))
    state = "not_planned" if not mine else "reached" if reached else "censored"
    return {"planned": bool(mine), "reached": reached, "state": state, "gold_shards": len(mine),
            "gold_accepted": len(accepted), "lines_read": bool(readers), "readers": len(readers),
            "reader_ids": readers, "assigned_ids": assigned}


def work_of(shards):
    """How much work the accepted shards of an arm did: two readers that did very different amounts of work are
    not compared on equal terms by their match counts alone."""
    done = [s for s in shards if s["outcome"] == ACCEPTED]
    if not done:
        return None
    median = lambda key: round(statistics.median(s[key] for s in done), 1)
    return {"shards": len(done), "median_tool_calls": median("tool_calls"),
            "median_output_tokens": median("output_tokens"), "median_seconds": median("seconds"),
            "mean_cost_usd": round(sum(s["cost_usd"] for s in done) / len(done), 4),
            "findings_per_shard": round(sum(len(s["findings"]) for s in done) / len(done), 2)}


def rate(rows, test, primary):
    """A share of needles, a repository counting once: Wilson interval over primary needles, bootstrap otherwise."""
    by_repo = {}
    for row in rows:
        by_repo.setdefault(row["case"], []).append(bool(test(row)))
    per_repo = [sum(v) / len(v) for v in by_repo.values()]
    if not per_repo:
        return None
    hits = sum(test(r) for r in rows)
    return {"mean": round(sum(per_repo) / len(per_repo), 4), "hits": hits, "needles": len(rows),
            "repositories": len(per_repo),
            "ci95": R.wilson(hits, len(rows)) if primary else R.bootstrap(per_repo)}


def summarize(rows, judged):
    out = {}
    for scope, subset in (("primary", [r for r in rows if r["primary"]]), ("all_needles", rows)):
        primary = scope == "primary"
        with_plan = [r for r in subset if r["state"] != "no_plan"]
        reached = [r for r in with_plan if r["reached"]]
        finished = [r for r in with_plan if r["finished"]]
        read = [r for r in with_plan if r["lines_read"]]
        block = {"needles": len(subset), "with_plan": len(with_plan),
                 "states": {s: sum(r["state"] == s for r in subset)
                            for s in ("no_plan", "not_planned", "censored", "reached")},
                 "planned": rate(with_plan, lambda r: r["planned"], primary),
                 "lines_read": rate(with_plan, lambda r: r["lines_read"], primary)}
        if judged:
            match = lambda r: r["verdict"] == "match"
            lenient = lambda r: r["verdict"] in ("match", "other_anchor")
            block.update({
                # Needles whose lines at least one finished worker read: what the workers made of them. In a scan
                # that was stopped, workers still queued could have added a match, so this is a floor for the scan.
                "map_match_when_read": rate(read, match, primary),
                "map_lenient_when_read": rate(read, lenient, primary),
                "verdicts_when_read": {v: sum(r["verdict"] == v for r in read)
                                       for v in ("match", "other_anchor", "different_defect", "no_match", "error")},
                # Needles for which every queued shard of their file finished.
                "map_match_of_reached": rate(reached, match, primary),
                # Needles the plan sent to no worker, in scans that finished: found only if a worker wandered there.
                "map_match_of_not_planned_finished": rate([r for r in finished if not r["planned"]], match, primary),
                # Finished scans only: the Map stage's recall with nothing censored.
                "map_match_of_finished": rate(finished, match, primary),
                "map_lenient_of_finished": rate(finished, lenient, primary),
                # A floor over every needle with a plan: a needle no finished worker matched counts as a miss.
                "map_match_floor": rate(with_plan, match, primary),
            })
        if judged and subset and "readers_flagging" in subset[0]:
            # One finished worker reading the needle's lines is one trial. Whether a miss is bad luck or a blind spot
            # shows in how the flags spread: a needle most readers flag, against one none of dozens does.
            found = [r for r in read if r["readers_flagging"]]
            unflagged = [r for r in read if not r["readers_flagging"]]
            trials = lambda group: {"needles": len(group), "reads": sum(r["readers"] for r in group),
                                    "flags": sum(r["readers_flagging"] for r in group)}
            # The same count over the shards the plan queued for the needle's file and that finished. This is the
            # unit two arms can be compared on: what one assigned shard makes of the needle.
            given = [r for r in with_plan if r["assigned_ids"]]
            block["per_assigned_shard"] = {
                "needles": len(given), "shards": sum(len(r["assigned_ids"]) for r in given),
                "flags": sum(r["assigned_flagging"] for r in given),
                "needles_an_assigned_shard_flagged": sum(bool(r["assigned_flagging"]) for r in given)}
            block["per_reader"] = {
                "all_read_needles": trials(read), "needles_some_reader_flagged": trials(found),
                "needles_no_reader_flagged": trials(unflagged),
                "no_reader_flagged_by_readers": {
                    label: sum(low <= r["readers"] <= high for r in unflagged)
                    for label, low, high in (("1-2", 1, 2), ("3-9", 3, 9), ("10-29", 10, 29), ("30+", 30, 10**9))},
                "share_of_readers_flagging_when_some_did": sorted(
                    round(r["readers_flagging"] / r["readers"], 3) for r in found)}
        out[scope] = block
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--splits", nargs="+", required=True)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--snapshots", type=Path, required=True)
    parser.add_argument("--which", choices=["vulnerable", "fixed"], default="vulnerable")
    parser.add_argument("--arm", nargs="+", required=True)
    parser.add_argument("--judge", help="claude:MODEL[:EFFORT] or openai:MODEL")
    parser.add_argument("--judge-workers", type=int, default=6)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--api-base-url", default="https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    parser.add_argument("--per-reader", action="store_true",
                        help="Also judge each finished worker that read a needle's lines on its own findings")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.work, args.snapshots = args.work.resolve(), args.snapshots.resolve()
    model = None
    if args.judge:
        import judge as J
        model = J.backend(args.judge, args)

    rows, jobs, scans, shards = [], [], [], {}
    arms = R.load(HERE / "arms.json", {})
    for name in args.arm:
        for case in R.cases_of(args):
            for run_dir in sorted((args.work / "runs" / name).glob(f"{case['id']}-*")):
                if not RV.attempt_dirs(run_dir):
                    continue
                rep = int(run_dir.name.rsplit("-", 1)[1])
                snapshot = args.snapshots / args.which / case["id"]
                # The needle is described from the vulnerable code, whichever snapshot was scanned.
                described = {} if args.which == "vulnerable" else {
                    "snapshot": str(args.snapshots / "vulnerable" / case["id"])}
                finished = (run_dir / "record.json").exists()
                table = shard_table(run_dir, snapshot, (arms.get(name) or {}).get("model"))
                findings = [f for s in (table or {}).values() for f in s["findings"]]
                shards.setdefault(name, []).extend((table or {}).values())
                # Where a scan finished, the orchestrator's own list says how well this file reads the replies.
                final = RV.attempt_dirs(run_dir)[-1]
                written = R.load(final / "map-findings.json") if finished else None
                record = R.load(run_dir / "record.json", {}) if finished else {}
                # A finished scan's own figure (list price for a model on a subscription); else its shards' cost.
                cost = (record.get("usage") or {}).get("cost_usd")
                if cost is None:
                    cost = sum(s["cost_usd"] for s in (table or {}).values())
                scans.append({"arm": name, "case": case["id"], "rep": rep, "split": case["split"],
                              "finished": finished, "shards": len(table or {}),
                              "accepted": sum(s["outcome"] == ACCEPTED for s in (table or {}).values()),
                              "not_run": sum(s["outcome"] is None for s in (table or {}).values()),
                              "map_findings": len(findings),
                              "map_findings_written": None if written is None else len(written),
                              "map_cost_usd": round(sum(s["cost_usd"] for s in (table or {}).values()), 4)})
                for needle in case["needles"]:
                    row = {"arm": name, "case": case["id"], "rep": rep, "needle": needle["id"],
                           "primary": needle["primary"], "split": case["split"], "language": case["language"],
                           "files": case["files"], "finished": finished, "cost_usd": round(cost, 6),
                           "seconds": record.get("seconds") or 0, **needle_row(needle, table, finished),
                           **R.mechanical(needle, findings)}
                    rows.append(row)
                    if model:
                        jobs.append((f"map|{name}|{case['id']}|{rep}|{needle['id']}",
                                     {**J.needle_target(needle), **described}, findings, snapshot))
                    if model and args.per_reader:
                        # A match is at the needle's own code, so a shard with no finding there cannot have one.
                        # Every such shard is judged, whatever it was assigned: a worker can report on a file it
                        # wandered into, and a harness worker's reads are not on its record.
                        row["reader_jobs"] = [shard for shard in sorted(table or {})
                                              if table[shard]["outcome"] == ACCEPTED and any(
                                                  f["file"] in needle["gold_lines"] for f in table[shard]["findings"])]
                        jobs += [(f"reader|{name}|{case['id']}|{rep}|{needle['id']}|{shard}",
                                  {**J.needle_target(needle), **described}, table[shard]["findings"], snapshot)
                                 for shard in row["reader_jobs"]]
    if model:
        verdicts = J.run_all(jobs, model, args.cache, args.judge_workers)
        for row in rows:
            verdict = verdicts[f"map|{row['arm']}|{row['case']}|{row['rep']}|{row['needle']}"]
            row.update(verdict=verdict["verdict"], verdict_finding=verdict.get("finding_ref"),
                       verdict_reason=verdict.get("reason"))
            if args.per_reader:
                prefix = f"reader|{row['arm']}|{row['case']}|{row['rep']}|{row['needle']}|"
                flagging = {shard for shard in row.pop("reader_jobs")
                            if verdicts[prefix + shard]["verdict"] == "match"}
                row["flagging_ids"] = sorted(flagging)
                row["readers_flagging"] = len(flagging & set(row["reader_ids"]))
                row["assigned_flagging"] = len(flagging & set(row["assigned_ids"]))
    summary = {"cases": str(args.cases), "splits": args.splits, "judge": model.name if model else None,
               "rubric": J.RUBRIC_VERSION if model else None, "arms": {}}
    for name in args.arm:
        mine = [r for r in rows if r["arm"] == name]
        mine_scans = [s for s in scans if s["arm"] == name]
        if not mine:
            continue
        entry = {"scans": len(mine_scans), "finished_scans": sum(s["finished"] for s in mine_scans),
                 "shards_queued": sum(s["shards"] for s in mine_scans),
                 "shards_accepted": sum(s["accepted"] for s in mine_scans),
                 "shards_not_run": sum(s["not_run"] for s in mine_scans),
                 "work_per_accepted_shard": work_of(shards.get(name, [])),
                 "all": summarize(mine, bool(model))}
        for split in args.splits:
            subset = [r for r in mine if r["split"] == split]
            if subset:
                entry[split] = summarize(subset, bool(model))
        summary["arms"][name] = entry
    args.out.mkdir(parents=True, exist_ok=True)
    RV.save(args.out / "mapstage-summary.json", summary)
    RV.save(args.out / "mapstage-rows.json", rows)
    RV.save(args.out / "mapstage-scans.json", scans)

    def cell(block, key):
        value = block.get(key)
        if not value:
            return "-"
        return f"{value['mean']:.1%} ({value['ci95'][0]:.0%}-{value['ci95'][1]:.0%}; {value['hits']}/{value['needles']})"

    for name, entry in summary["arms"].items():
        print(f"{name}: {entry['scans']} scans, {entry['finished_scans']} finished; shards queued "
              f"{entry['shards_queued']}, accepted {entry['shards_accepted']}, not run {entry['shards_not_run']}")
        print(f"  work per accepted shard {json.dumps(entry['work_per_accepted_shard'])}")
        for part in ("all", *args.splits):
            for scope in ("primary", "all_needles"):
                block = entry.get(part, {}).get(scope)
                if not block:
                    continue
                print(f"  {part:7s} {scope:12s} needles {block['needles']:3d} states {block['states']}")
                print(f"    planned {cell(block, 'planned')} | lines read by a finished worker "
                      f"{cell(block, 'lines_read')}")
                if model:
                    print(f"    Map match when read {cell(block, 'map_match_when_read')} | lenient "
                          f"{cell(block, 'map_lenient_when_read')} | {block['verdicts_when_read']}")
                    print(f"    finished scans {cell(block, 'map_match_of_finished')} | not planned, finished "
                          f"{cell(block, 'map_match_of_not_planned_finished')} | floor "
                          f"{cell(block, 'map_match_floor')}")
                    if "per_reader" in block:
                        print(f"    per assigned shard {json.dumps(block['per_assigned_shard'])}")
                        print(f"    per reader {json.dumps(block['per_reader'])}")

if __name__ == "__main__":
    main()
