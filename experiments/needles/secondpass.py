#!/usr/bin/env python3
"""A second pass aimed by the first pass's own record, against running the scan again for the same money.

    python3 evals/needles/secondpass.py --cases CASES --splits test_a --snapshots SNAPSHOTS \
        --first WORK:ARM:REP --deep WORK:ARM:REP --again WORK:ARM:REP \
        --first-rows ROWS --deep-rows ROWS --again-rows ROWS --out OUT

Three runs of the same plan, so the shards have the same IDs and signals in each:

    first   the first pass, as the baseline runs it
    deep    every shard run with room to finish and report
    again   the first pass run a second time

A Map shard does not depend on any other, so two things can be read off these runs without running anything more:

    the ledger's second pass   re-run only the shards the first pass ended without an accepted result, with the deep
                               settings. Their results are the deep run's results for those shards, and the pass
                               costs what those shards cost.
    running again              spend the same money on shards of the second replicate, in random order. The figure
                               is the mean over many orders. The whole second replicate is shown beside it.

A needle is found by a set of shards if one of them has a finding the judge matched, so the rows must come from
`mapstage.py --per-reader`. Only repositories whose three runs have all finished are counted.
"""

import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mapstage as MS  # noqa: E402
import run as R  # noqa: E402

RV = R.RV


def matched_rerun(first_found, again, flagged, budget, orders, rng):
    """Chance that the first pass plus a random part of a second replicate, bought for `budget`, finds the needle.

    again: {shard: cost}. A shard is taken while the money spent so far is under the budget, so the last one may
    run over, as a pass with a cap would."""
    if first_found:
        return 1.0
    if not flagged or budget <= 0:
        return 0.0
    shards, hits = sorted(again), 0
    for _ in range(orders):
        rng.shuffle(shards)
        spent = 0.0
        for shard in shards:
            if spent >= budget:
                break
            spent += again[shard]
            if shard in flagged:
                hits += 1
                break
    return hits / orders


def compare(needles, orders=200, seed=20261130):
    """needles: [{case, first: {shard: {accepted, cost}}, deep: {...}, again: {...},
    flags: {first, deep, again: set of shard IDs the judge matched}}] -> counts and costs."""
    rng = random.Random(seed)
    out = {"needles": len(needles), "first": 0, "first_plus_second_pass": 0, "first_plus_matched_rerun": 0.0,
           "first_plus_whole_rerun": 0, "second_pass_alone_adds": 0, "whole_rerun_adds": 0}
    costs = {}
    for needle in needles:
        first, deep, again, flags = needle["first"], needle["deep"], needle["again"], needle["flags"]
        lost = {shard for shard, entry in first.items() if not entry["accepted"]}
        found = bool(flags["first"])
        by_pass = bool(flags["deep"] & lost)
        by_again = bool(flags["again"])
        budget = sum(deep[shard]["cost"] for shard in lost if shard in deep)
        out["first"] += found
        out["first_plus_second_pass"] += found or by_pass
        out["second_pass_alone_adds"] += by_pass and not found
        out["first_plus_whole_rerun"] += found or by_again
        out["whole_rerun_adds"] += by_again and not found
        out["first_plus_matched_rerun"] += matched_rerun(
            found, {shard: entry["cost"] for shard, entry in again.items()}, flags["again"], budget, orders, rng)
        paid = needle.get("paid") or {}
        costs[needle["case"]] = {
            "first": paid.get("first", sum(entry["cost"] for entry in first.values())), "second_pass": budget,
            "whole_rerun": paid.get("again", sum(entry["cost"] for entry in again.values())),
            "shards": len(first), "shards_lost": len(lost)}
    out["first_plus_matched_rerun"] = round(out["first_plus_matched_rerun"], 2)
    repos = len(costs) or 1
    out["repositories"] = len(costs)
    out["shards"] = sum(c["shards"] for c in costs.values())
    out["shards_lost_in_first_pass"] = sum(c["shards_lost"] for c in costs.values())
    for key in ("first", "second_pass", "whole_rerun"):
        out[f"mean_cost_{key}_usd"] = round(sum(c[key] for c in costs.values()) / repos, 4)
    out["second_pass_minus_matched_rerun"] = round(
        out["first_plus_second_pass"] - out["first_plus_matched_rerun"], 2)
    return out


def member(text):
    work, arm, rep = text.rsplit(":", 2)
    return Path(work).expanduser().resolve(), arm, int(rep)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--splits", nargs="+", required=True)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--snapshots", type=Path, required=True)
    for name in ("first", "deep", "again"):
        parser.add_argument(f"--{name}", required=True, metavar="WORK:ARM:REP")
        parser.add_argument(f"--{name}-rows", type=Path, required=True, help="mapstage rows, judged per shard")
    parser.add_argument("--orders", type=int, default=200)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    arms = R.load(HERE / "arms.json", {})
    runs = {name: member(getattr(args, name)) for name in ("first", "deep", "again")}
    flags = {}
    for name, (_, arm, rep) in runs.items():
        for row in R.load(getattr(args, f"{name}_rows")):
            if row["arm"] == arm and row["rep"] == rep:
                flags[(name, row["case"], row["needle"])] = set(row.get("flagging_ids") or [])
    needles, skipped = {"primary": [], "all_needles": []}, []
    for case in R.cases_of(args):
        tables, paid = {}, {}
        for name, (work, arm, rep) in runs.items():
            run_dir = work / "runs" / arm / f"{case['id']}-{rep}"
            record = R.load(run_dir / "record.json") or {}
            table = MS.shard_table(run_dir, args.snapshots / "vulnerable" / case["id"],
                                   (arms.get(arm) or {}).get("model"))
            if table is None or record.get("status") in (None, "stopped", "not_run"):
                break
            tables[name] = {shard: {"accepted": entry["outcome"] == MS.ACCEPTED, "cost": entry["cost_usd"]}
                            for shard, entry in table.items()}
            # What the scan was billed, retries included; a shard's own figure is its last record only.
            paid[name] = (record.get("usage") or {}).get("cost_usd") or 0.0
        if len(tables) < 3:
            continue
        if not set(tables["first"]) == set(tables["deep"]) == set(tables["again"]):
            skipped.append(case["id"])  # not the same plan: the join would not be exact
            continue
        for needle in case["needles"]:
            if not all((name, case["id"], needle["id"]) in flags for name in runs):
                continue
            entry = {"case": case["id"], **tables, "paid": paid,
                     "flags": {name: flags[(name, case["id"], needle["id"])] for name in runs}}
            needles["all_needles"].append(entry)
            if needle["primary"]:
                needles["primary"].append(entry)
    result = {"runs": {name: f"{arm}:{rep}" for name, (_, arm, rep) in runs.items()}, "orders": args.orders,
              "skipped_for_a_different_plan": len(skipped),
              **{scope: compare(items, args.orders) for scope, items in needles.items()}}
    for scope in ("primary", "all_needles"):
        block = result[scope]
        print(f"{scope}: {block['needles']} needles in {block['repositories']} repositories; the first pass lost "
              f"{block['shards_lost_in_first_pass']} of {block['shards']} shards")
        print(f"  first pass alone                         {block['first']}   (${block['mean_cost_first_usd']:.2f} "
              f"a repository)")
        print(f"  + the ledger's second pass               {block['first_plus_second_pass']}   "
              f"(+${block['mean_cost_second_pass_usd']:.2f})")
        print(f"  + running again for the same money       {block['first_plus_matched_rerun']}   "
              f"(+${block['mean_cost_second_pass_usd']:.2f})")
        print(f"  + the whole second run                   {block['first_plus_whole_rerun']}   "
              f"(+${block['mean_cost_whole_rerun_usd']:.2f})")
        print(f"  second pass minus matched re-run: {block['second_pass_minus_matched_rerun']:+.2f}")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "secondpass.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
