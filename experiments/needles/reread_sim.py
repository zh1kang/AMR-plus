#!/usr/bin/env python3
"""Simulate a routed re-read on top of a first MapReduce pass, from measured parts. Nothing is run.

    python3 evals/needles/reread_sim.py --cases CASES --splits dev --work WORK --snapshots SNAPSHOTS \
        --rows OUT/mapstage-rows.json --readers probe-haiku probe-sonnet probe-fable --out OUT

A re-read hands a stronger reader the top N files of a ranking, one file per shard. Whether it then finds a needle
the first pass missed is the product of two things that have each been measured:

    routing      is the needle's file among the top N? Read from the first pass's own shard records.
    recognition  does that reader flag the needle when handed its file as a one-file shard? The probe arms ran
                 exactly that shard for every needle, so this is the needle's own outcome, not an average.

A one-file shard does not depend on the other files in the re-read, so the two can be joined per needle. The
re-read's cost is N times the reader's measured cost per one-file shard.

Rankings, all computed from the first pass alone:
    signals        files by the number of selector matches, as the planned `quiet:N` arm ranks them
    quiet-signals  the same, over files a worker read and flagged nothing in
    readers        files by the number of finished workers that read them
    flagged-first  files with a Map finding first (most findings first), then by selector matches
    random         the expected value of a random order over the same files

A re-read that has been run is read the same way with `--live ARM [ARM ...]`: the arms are taken together as one
re-read (`signals:1-10` and `signals:11-30`, say), a needle counts at N when a shard for a file ranked N or better
flagged it, and the cost at N is what the shards for those files cost. The rows need `mapstage.py --per-reader`.

Limits: the first pass here was stopped early, so its read and flagged sets are smaller than a finished scan's. A
reader's cost per file is measured on the needles' files, which may not be typical. The figures are estimates from
the development cases and decide what to run, not what to claim.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mapstage as MS  # noqa: E402
import run as R  # noqa: E402

RV = R.RV
RULES = ("signals", "quiet-signals", "readers", "flagged-first")


def file_stats(run_dir, snapshot):
    """Per file of a first pass: selector matches, finished readers, Map findings. None without a plan."""
    table = MS.shard_table(run_dir, snapshot)
    if table is None:
        return None
    planned = [art for art in RV.attempt_dirs(Path(run_dir)) if (art / "shards.json").exists()]
    stats = {}
    entry = lambda path: stats.setdefault(path, {"signals": 0, "readers": 0, "findings": 0})
    for path, count in R.signal_counts(planned[-1]).items():
        entry(path)["signals"] = count
    for shard in table.values():
        if shard["outcome"] != MS.ACCEPTED:
            continue
        for path in shard["reads"]:
            entry(path)["readers"] += 1
        for finding in shard["findings"]:
            entry(finding["file"])["findings"] += 1
    return stats


def ranking(stats, rule):
    """Files in the order a re-read under `rule` would take them."""
    files = sorted(stats)
    if rule == "signals":  # the order `run.py` gives a "signals:N" arm
        matched = [p for p in files if stats[p]["signals"] and R.assignable(p)]
        return sorted(matched, key=lambda p: (-stats[p]["signals"], p))
    if rule == "quiet-signals":
        quiet = [p for p in files if stats[p]["readers"] and not stats[p]["findings"]]
        return sorted(quiet, key=lambda p: (-stats[p]["signals"], p))
    if rule == "readers":
        return sorted(files, key=lambda p: (-stats[p]["readers"], -stats[p]["signals"], p))
    if rule == "flagged-first":
        return sorted(files, key=lambda p: (-stats[p]["findings"], -stats[p]["signals"], p))
    raise ValueError(rule)


def rank_of(order, gold):
    """1-based position of the first of a needle's files in an order; None if none is in it."""
    places = [order.index(path) + 1 for path in gold if path in order]
    return min(places) if places else None


def simulate(needles, sizes):
    """needles: [{case, base, reader, ranks: {rule: rank or None}, candidates}] -> found counts per rule and N.

    `base` and `reader` say whether the first pass and the re-reader matched the needle. A repository counts once:
    rates average within a repository first.
    """
    out = {}
    by_case = {}
    for needle in needles:
        by_case.setdefault(needle["case"], []).append(needle)
    mean = lambda test: sum(sum(map(test, group)) / len(group) for group in by_case.values()) / len(by_case)
    out["first_pass"] = {"rate": round(mean(lambda n: n["base"]), 4), "found": sum(n["base"] for n in needles)}
    out["ceiling"] = {"rate": round(mean(lambda n: n["base"] or n["reader"]), 4),
                      "found": sum(n["base"] or n["reader"] for n in needles)}
    for rule in (*RULES, "random"):
        out[rule] = {}
        for size in sizes:
            if rule == "random":
                # Expected value over random orders of the files the `signals` ranking covers.
                chance = lambda n: 1.0 if n["base"] else (
                    min(size, n["candidates"]) / n["candidates"] if n["reader"] and n["ranks"]["signals"] else 0.0)
                rate = sum(sum(map(chance, group)) / len(group) for group in by_case.values()) / len(by_case)
                out[rule][size] = {"rate": round(rate, 4), "found": round(sum(map(chance, needles)), 1)}
                continue
            hit = lambda n: n["base"] or bool(n["reader"] and n["ranks"][rule] and n["ranks"][rule] <= size)
            out[rule][size] = {"rate": round(mean(hit), 4), "found": sum(map(hit, needles))}
    # The re-read without the first pass's Map stage: the plan routes, the reader reads, and nothing else is run.
    out["signals_alone"] = {}
    for size in sizes:
        hit = lambda n: bool(n["reader"] and n["ranks"]["signals"] and n["ranks"]["signals"] <= size)
        out["signals_alone"][size] = {"rate": round(mean(hit), 4), "found": sum(map(hit, needles))}
    return out


def tally(needles, test):
    """How many needles pass, and the rate with a repository counting once."""
    by_case = {}
    for needle in needles:
        by_case.setdefault(needle["case"], []).append(needle)
    rate = sum(sum(map(test, group)) / len(group) for group in by_case.values()) / len(by_case) if by_case else 0.0
    return {"rate": round(rate, 4), "found": sum(map(test, needles))}


def live_files(run_dirs, snapshot, arms):
    """Over the re-read runs of one repository, taken together: rank -> {file, cost_usd, findings, finished},
    (arm, shard ID) -> rank, and (arm, file, first line, title of a finding) -> rank of the shard that wrote it."""
    ranked, shard_rank, finding_rank = {}, {}, {}
    for run_dir, arm in zip(run_dirs, arms):
        note = R.load(Path(run_dir) / "plan-files-note.json")
        table = MS.shard_table(run_dir, snapshot, arm.get("model"))
        if not note or table is None:
            continue
        rank = {path: note["first_rank"] + index for index, path in enumerate(note["files"])}
        for name, shard in table.items():
            for path in shard["files"]:
                ranked[rank[path]] = {"file": path, "cost_usd": shard["cost_usd"],
                                      "findings": len(shard["findings"]), "finished": shard["outcome"] == MS.ACCEPTED}
                shard_rank[(Path(run_dir).parent.name, name)] = rank[path]
                for finding in shard["findings"]:
                    key = (Path(run_dir).parent.name, finding["file"], finding["start_line"], finding["title"])
                    finding_rank[key] = min(rank[path], finding_rank.get(key, rank[path]))
    return ranked, shard_rank, finding_rank


def live(needles, sizes):
    """A re-read that ran. needles: [{case, base, found_rank}], `found_rank` the best rank of a file whose shard
    flagged the needle, or None."""
    reread = lambda size: lambda n: bool(n["found_rank"] and n["found_rank"] <= size)
    return {"first_pass": tally(needles, lambda n: n["base"]),
            "reread_alone": {size: tally(needles, reread(size)) for size in sizes},
            "with_first_pass": {size: tally(needles, lambda n, hit=reread(size): n["base"] or hit(n))
                                for size in sizes}}


def cmd_live(args, rows):
    arms = R.load(HERE / "arms.json", {})
    specs = [arms[name] for name in args.live]
    base = {(r["case"], r["needle"]): r.get("verdict") == "match"
            for r in rows if r["arm"] == args.base and r["rep"] == 1}
    mine = {}
    for row in rows:
        if row["arm"] in args.live and row["rep"] == 1:
            mine.setdefault((row["case"], row["needle"]), []).append(row)
    needles, repos = [], {}
    for case in R.cases_of(args):
        snapshot = args.snapshots / "vulnerable" / case["id"]
        run_dirs = [args.work / "runs" / name / f"{case['id']}-1" for name in args.live]
        ranked, shard_rank, finding_rank = live_files(run_dirs, snapshot, specs)
        if not ranked:
            continue
        rank_of_file = {entry["file"]: rank for rank, entry in ranked.items()}
        repos[case["id"]] = ranked
        for needle in case["needles"]:
            key = (case["id"], needle["id"])
            if key not in base or key not in mine:
                continue
            flagged = [shard_rank[(row["arm"], shard)] for row in mine[key] for shard in row.get("flagging_ids", [])
                       if (row["arm"], shard) in shard_rank]
            # The arm's own verdict is over all its findings at once. Where it is a match, the finding it names
            # says which shard found the needle, also when that shard's verdict on its own came out otherwise.
            for row in mine[key]:
                named = row.get("verdict_finding") or {}
                at = (row["arm"], named.get("file"), named.get("start_line"), named.get("title"))
                if row.get("verdict") == "match" and at in finding_rank:
                    flagged.append(finding_rank[at])
            routed = [rank_of_file[path] for path in needle["gold_lines"] if path in rank_of_file]
            needles.append({"case": case["id"], "needle": needle["id"], "primary": needle["primary"],
                            "base": base[key], "file_rank": min(routed) if routed else None,
                            "found_rank": min(flagged) if flagged else None,
                            "verdicts": sorted({row.get("verdict") for row in mine[key]})})
    sizes = [size for size in args.sizes if size < 10**6]
    within = lambda ranked, size: [entry for rank, entry in ranked.items() if rank <= size]
    cost = {size: round(sum(sum(e["cost_usd"] for e in within(ranked, size)) for ranked in repos.values())
                        / len(repos), 4) if repos else None for size in sizes}
    files = {size: round(sum(len(within(ranked, size)) for ranked in repos.values()) / len(repos), 2)
             if repos else None for size in sizes}
    found = {size: round(sum(sum(e["findings"] for e in within(ranked, size)) for ranked in repos.values())
                         / len(repos), 2) if repos else None for size in sizes}
    unfinished = sum(not entry["finished"] for ranked in repos.values() for entry in ranked.values())
    summary = {"base": args.base, "live": args.live, "splits": args.splits, "repositories": len(repos),
               "needles": len(needles), "shards_not_finished": unfinished,
               "mean_files_per_repository": files, "mean_cost_per_repository_usd": cost,
               "mean_findings_per_repository": found,
               "all_needles": live(needles, sizes), "primary": live([n for n in needles if n["primary"]], sizes)}
    args.out.mkdir(parents=True, exist_ok=True)
    RV.save(args.out / "reread-live-summary.json", summary)
    RV.save(args.out / "reread-live-needles.json", needles)
    print(f"{' + '.join(args.live)} on {args.base}: {len(needles)} needles in {len(repos)} repositories; "
          f"{unfinished} shards did not finish")
    print(f"  {'files re-read':>22s} " + " ".join(f"{size:>9d}" for size in sizes))
    print(f"  {'files per repo':>22s} " + " ".join(f"{files[size]:9.1f}" for size in sizes))
    print(f"  {'$ per repo':>22s} " + " ".join(f"{cost[size]:9.2f}" for size in sizes))
    print(f"  {'findings per repo':>22s} " + " ".join(f"{found[size]:9.1f}" for size in sizes))
    for scope in ("primary", "all_needles"):
        block = summary[scope]
        print(f"  {scope}: first pass alone {block['first_pass']['found']} ({block['first_pass']['rate']:.0%})")
        for label in ("reread_alone", "with_first_pass"):
            print(f"  {label:>22s} " + " ".join(
                f"{block[label][size]['found']:>4} {block[label][size]['rate']:4.0%}" for size in sizes))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--splits", nargs="+", required=True)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--snapshots", type=Path, required=True)
    parser.add_argument("--rows", type=Path, required=True, help="mapstage-rows.json holding the base and reader arms")
    parser.add_argument("--base", default="mapreduce")
    parser.add_argument("--route", help="rank files by this arm's plan instead of the base arm's: a plan-only arm, "
                                        "to see how another planner would route the same reader")
    parser.add_argument("--readers", nargs="+", default=[])
    parser.add_argument("--live", nargs="+", default=[], help="re-read arms that ran, taken together as one re-read")
    parser.add_argument("--sizes", nargs="+", type=int, default=[5, 10, 20, 30, 50, 100, 10**6])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.work, args.snapshots = args.work.resolve(), args.snapshots.resolve()
    rows = R.load(args.rows)
    if args.live:
        cmd_live(args, rows)
    if not args.readers:
        return
    verdict = {(r["arm"], r["case"], r["needle"]): r.get("verdict") == "match" for r in rows if r["rep"] == 1}
    cost = {}
    for reader in args.readers:
        spent = shards = 0
        for record in (args.work / "runs" / reader).glob("*-1/record.json"):
            data = R.load(record, {})
            spent += (data.get("usage") or {}).get("cost_usd") or 0
            shards += (data.get("coverage") or {}).get("dispatched_shards") or 0
        cost[reader] = round(spent / shards, 4) if shards else None

    route = args.route or args.base
    summary = {"base": args.base, "route": route, "splits": args.splits, "sizes": args.sizes,
               "cost_per_file_usd": cost, "readers": {}}
    detail = []
    for reader in args.readers:
        needles = []
        for case in R.cases_of(args):
            stats = file_stats(args.work / "runs" / route / f"{case['id']}-1",
                               args.snapshots / "vulnerable" / case["id"])
            if stats is None:
                continue
            orders = {rule: ranking(stats, rule) for rule in RULES}
            for needle in case["needles"]:
                if (reader, case["id"], needle["id"]) not in verdict or (args.base, case["id"], needle["id"]) not in verdict:
                    continue
                row = {"case": case["id"], "needle": needle["id"], "primary": needle["primary"],
                       "base": verdict[(args.base, case["id"], needle["id"])],
                       "reader": verdict[(reader, case["id"], needle["id"])],
                       "ranks": {rule: rank_of(order, needle["gold_lines"]) for rule, order in orders.items()},
                       "candidates": len(orders["signals"]), "quiet": len(orders["quiet-signals"])}
                needles.append(row)
                detail.append({"reader_arm": reader, **row})
        if needles:
            summary["readers"][reader] = {"needles": len(needles), "repositories": len({n["case"] for n in needles}),
                                          "all_needles": simulate(needles, args.sizes),
                                          "primary": simulate([n for n in needles if n["primary"]], args.sizes)}
    args.out.mkdir(parents=True, exist_ok=True)
    RV.save(args.out / "reread-sim-summary.json", summary)
    RV.save(args.out / "reread-sim-needles.json", detail)
    label = lambda size: "all" if size >= 10**6 else str(size)
    for reader, entry in summary["readers"].items():
        block = entry["all_needles"]
        price = cost[reader]
        print(f"{reader}, routed by the plan of {route}: {entry['needles']} needles in {entry['repositories']} "
              f"repositories; ${price} per file at list" if price is not None else f"{reader}: no cost")
        print(f"  first pass alone {block['first_pass']['found']} ({block['first_pass']['rate']:.0%}); "
              f"with this reader on every needle's file {block['ceiling']['found']} ({block['ceiling']['rate']:.0%})")
        print(f"  {'files re-read':>14s} " + " ".join(f"{label(s):>9s}" for s in args.sizes))
        if price is not None:
            print(f"  {'$ per repo':>14s} " + " ".join(
                f"{'-':>9s}" if s >= 10**6 else f"{s * price:9.2f}" for s in args.sizes))
        for rule in (*RULES, "random", "signals_alone"):
            print(f"  {rule:>14s} " + " ".join(
                f"{block[rule][s]['found']:>4} {block[rule][s]['rate']:4.0%}" for s in args.sizes))
        block = entry["primary"]
        print(f"  primary needles: first pass alone {block['first_pass']['found']}")
        for rule in ("signals", "random", "signals_alone"):
            print(f"  {rule:>14s} " + " ".join(
                f"{block[rule][s]['found']:>4} {block[rule][s]['rate']:4.0%}" for s in args.sizes))


if __name__ == "__main__":
    main()
