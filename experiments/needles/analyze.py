#!/usr/bin/env python3
"""Compare configurations built from scored scans of the same cases.

A configuration is a set of scans of one repository whose reports are pooled: a needle is found if any member's
report matches it, and the configuration costs what its members cost together. That is how the union of replicates,
a set of specialist passes, or a first pass plus a second pass is compared with plain MapReduce at equal spend.

    python3 evals/needles/analyze.py --rows OUT/rows.json --configs evals/needles/configs.json \\
        --compare "plain x3 (same plan)" "plain + specialists" --out OUT

Every figure is over the repositories where each member of the configuration has a scored scan. A comparison uses
the repositories both configurations cover, and is paired by repository.

`--universe ARM:REP` fixes the repositories and needles instead: every repository that scan covers counts, and a
member with no scan of a repository finds nothing there and costs nothing. A needle-shard arm has no scan where the
plan matched none of the needles' files; a whole scan would miss that needle too, so it has to count as a miss.
"""

import argparse
import json
import math
import random
from pathlib import Path

ACCEPT = {"match": {"match"}, "lenient": {"match", "other_anchor"}}


def load(path):
    return json.loads(Path(path).read_text())


def index(rows):
    """(arm, rep) -> case -> {"cost": dollars, "needles": {needle: row}}"""
    scans = {}
    for row in rows:
        scan = scans.setdefault((row["arm"], row["rep"]), {}).setdefault(row["case"], {"needles": {}})
        scan["cost"], scan["seconds"] = row["cost_usd"], row["seconds"]
        scan["needles"][row["needle"]] = row
    return scans


def members(config, key="members"):
    return [(name.rsplit(":", 1)[0], int(name.rsplit(":", 1)[1])) for name in config.get(key) or config["members"]]


def evaluate(scans, config, universe=None):
    """Per repository: found flags for each needle under both measures, and the configuration's cost.

    `universe` is the scan (case -> needles) that fixes which repositories and needles count.
    """
    found_in, paid_for = members(config), members(config, "cost")
    cases = None
    for member in set(found_in) | set(paid_for):
        have = set(scans.get(member, {}))
        cases = have if cases is None else cases & have
    covered = cases or set()
    if universe is not None:
        cases = set(universe)
    out = {}
    for case in sorted(cases or ()):
        needles = {}
        if universe is not None:
            needles = {needle: {"primary": row["primary"], "match": False, "lenient": False, "line_hit": False}
                       for needle, row in universe[case]["needles"].items()}
        for member in found_in:
            if case not in scans.get(member, {}):
                continue
            for needle, row in scans[member][case]["needles"].items():
                entry = needles.setdefault(needle, {"primary": row["primary"], "match": False, "lenient": False,
                                                    "line_hit": False})
                for measure, verdicts in ACCEPT.items():
                    entry[measure] = entry[measure] or row.get("verdict") in verdicts
                entry["line_hit"] = entry["line_hit"] or row["line_hit"]
        paid = [scans[m][case] for m in paid_for if case in scans.get(m, {})]
        out[case] = {"needles": needles, "cost": sum(scan["cost"] for scan in paid),
                     "seconds": sum(scan["seconds"] for scan in paid), "covered": case in covered}
    return out


def per_repo(result, measure, scope):
    """One number per repository: the primary needle's flag, or the mean over its needles."""
    values = {}
    for case, entry in result.items():
        flags = [n[measure] for n in entry["needles"].values() if scope == "all" or n["primary"]]
        if flags:
            values[case] = sum(flags) / len(flags)
    return values


def interval(values, resamples=10000, seed=20261129):
    if not values:
        return [0.0, 0.0]
    rng, n = random.Random(seed), len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return [round(means[int(0.025 * resamples)], 4), round(means[int(0.975 * resamples)], 4)]


def summarize(result):
    row = {"repositories": len(result), "covered": sum(e.get("covered", True) for e in result.values()),
           "cost_usd_mean": round(sum(e["cost"] for e in result.values()) / max(len(result), 1), 4),
           "minutes_mean": round(sum(e["seconds"] for e in result.values()) / max(len(result), 1) / 60, 1)}
    for scope in ("primary", "all"):
        for measure in ("match", "lenient", "line_hit"):
            values = list(per_repo(result, measure, scope).values())
            row[f"{scope}_{measure}"] = {"mean": round(sum(values) / max(len(values), 1), 4), "ci95": interval(values)}
    return row


def sign_test(better, worse):
    """Two-sided exact sign test on the repositories where the two differ."""
    n = better + worse
    if not n:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(better, worse) + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def compare(first, second):
    """Paired difference (second minus first) over the repositories both cover."""
    out = {}
    for scope in ("primary", "all"):
        for measure in ("match", "lenient"):
            a, b = per_repo(first, measure, scope), per_repo(second, measure, scope)
            shared = sorted(set(a) & set(b))
            diffs = [b[c] - a[c] for c in shared]
            out[f"{scope}_{measure}"] = {
                "repositories": len(shared), "first": round(sum(a[c] for c in shared) / max(len(shared), 1), 4),
                "second": round(sum(b[c] for c in shared) / max(len(shared), 1), 4),
                "difference": round(sum(diffs) / max(len(diffs), 1), 4), "ci95": interval(diffs),
                "second_better": sum(d > 0 for d in diffs), "first_better": sum(d < 0 for d in diffs),
                "sign_test_p": sign_test(sum(d > 0 for d in diffs), sum(d < 0 for d in diffs))}
    shared = sorted(set(first) & set(second))
    out["cost_usd_mean"] = {"first": round(sum(first[c]["cost"] for c in shared) / max(len(shared), 1), 4),
                            "second": round(sum(second[c]["cost"] for c in shared) / max(len(shared), 1), 4)}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rows", type=Path, required=True, help="rows.json written by run.py score")
    parser.add_argument("--configs", type=Path, default=Path(__file__).resolve().parent / "configs.json")
    parser.add_argument("--compare", nargs=2, action="append", default=[], metavar=("FIRST", "SECOND"))
    parser.add_argument("--universe", metavar="ARM:REP",
                        help="count every repository and needle this scan covers; a member without a scan misses")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    scans, configs = index(load(args.rows)), load(args.configs)
    universe = None
    if args.universe:
        arm, rep = args.universe.rsplit(":", 1)
        universe = scans[(arm, int(rep))]
    results = {name: evaluate(scans, config, universe) for name, config in configs.items()}
    table = {name: summarize(result) for name, result in results.items() if result}
    cell = lambda row, key: f"{row[key]['mean']:5.1%} ({row[key]['ci95'][0]:.0%}-{row[key]['ci95'][1]:.0%})"
    lines = [f"{'configuration':34s} {'repos':>5s} {'run':>4s} {'primary: match':>18s} {'lenient':>18s} "
             f"{'all needles: match':>18s} {'$/repo':>7s} {'min':>6s}"]
    for name, row in table.items():
        lines.append(f"{name:34s} {row['repositories']:5d} {row['covered']:4d} {cell(row, 'primary_match'):>18s} "
                     f"{cell(row, 'primary_lenient'):>18s} {cell(row, 'all_match'):>18s} "
                     f"{row['cost_usd_mean']:7.3f} {row['minutes_mean']:6.1f}")
    comparisons = {}
    for first, second in args.compare:
        if not results.get(first) or not results.get(second):
            lines.append(f"\n{second} against {first}: not both scored")
            continue
        paired = compare(results[first], results[second])
        comparisons[f"{second} minus {first}"] = paired
        lines.append(f"\n{second} minus {first}, paired by repository "
                     f"(${paired['cost_usd_mean']['second']:.3f} against ${paired['cost_usd_mean']['first']:.3f}):")
        for key in ("primary_match", "all_match", "primary_lenient", "all_lenient"):
            p = paired[key]
            lines.append(f"  {key:16s} {p['first']:6.1%} -> {p['second']:6.1%}  difference {p['difference']:+6.1%} "
                         f"({p['ci95'][0]:+.1%} to {p['ci95'][1]:+.1%}); better in {p['second_better']}, "
                         f"worse in {p['first_better']} of {p['repositories']}; sign test p = {p['sign_test_p']}")
    print("\n".join(lines))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "configurations.txt").write_text("\n".join(lines) + "\n")
        (args.out / "configurations.json").write_text(
            json.dumps({"configurations": table, "comparisons": comparisons}, indent=2) + "\n")


if __name__ == "__main__":
    main()
