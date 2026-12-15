"""Additivity of the ledger pass, simulated: does the pass add recall on top of a second run? (CLAIM.md H1 and H2.)

Development-set analysis only, from committed results and the RealVuln checkout. No model calls.

A combination of runs finds a label if any of their final reports matches it: the union of matched labels.

- **On top of a second run.** For every pilot 1 cell on replicate A and every other planned frozen-baseline replicate
  B of the same repository: the pass's gain over A, B's gain over A, and the pass's gain on top of A and B.
- **On top of two runs, against a partial third run.** Where a repository has three planned replicates, for every
  ordered (B, C): the pass's gain on top of A and B, against a partial run C at the pilot cell's measured spend. The
  partial run is simulated as in `partial_rerun.py`: C's files in random order (`random`), only files A assigned
  (`remap_assigned`), or the pilot's `keywords` order, while their Map cost fits. A full third run is shown too.

Means are over B (or (B, C)) for each A, then over replicates, then over repositories.

    python3 evals/ledger/additivity.py --realvuln REALVULN [--out OUT] [--shuffles 200]
"""

import argparse
import gzip
import itertools
import json
import random
import statistics as st
from collections import defaultdict
from pathlib import Path

import partial_rerun as P

S = P.S


def on_top(first, passed, second):
    """Labels the pass adds on top of two runs: |pass + second| - |first + second|."""
    return len(passed | second) - len(first | second)


def per_repo(cells, key):
    """Points per repository: mean over the other runs for each A, then over replicates."""
    values = P.by_replicate(cells, lambda c: 100 * c[key] / c["labels"])
    return P.repo_mean(values, sorted({c["repo"] for c in cells}))


def second_run_cells(records, pilot):
    cells = []
    for (repo, a, rule), row in sorted(pilot.items()):
        first = set(row["baseline_matched"])
        assert first == set(records[(repo, a)]["scores"]["final"]["matched_labels"])
        passed = set(row["final"]["matched_labels"])
        labels = row["final"]["tp"] + row["final"]["fn"]
        for (other, b), rec in sorted(records.items()):
            if other != repo or b == a:
                continue
            second = set(rec["scores"]["final"]["matched_labels"])
            cells.append({"repo": repo, "a": a, "b": b, "rule": rule, "labels": labels,
                          "pass": len(passed) - len(first), "second": len(first | second) - len(first),
                          "on_top": on_top(first, passed, second),
                          "new": len(passed - first), "new_found_by_second": len((passed - first) & second)})
    return cells


def third_run_cells(records, pilot, ledgers, matcher, shuffles):
    planned = defaultdict(list)
    for repo, rep in records:
        if f"{repo}-{rep}" in ledgers:
            planned[repo].append(rep)
    cells = []
    for (repo, a, rule), row in sorted(pilot.items()):
        others = [r for r in sorted(planned[repo]) if r != a]
        if len(others) < 2:
            continue
        rec_a, led_a = records[(repo, a)], ledgers[f"{repo}-{a}"]
        passed = set(row["final"]["matched_labels"])
        labels = row["final"]["tp"] + row["final"]["fn"]
        ratio = row["usage"]["cost_usd"] / row["baseline_cost_usd"]
        cap = ratio * rec_a["usage"]["cost_usd"]
        keyed = S.rules(led_a)["keywords"]
        for b, c in itertools.permutations(others, 2):
            rec_b, rec_c, led_c = records[(repo, b)], records[(repo, c)], ledgers[f"{repo}-{c}"]
            two_findings = rec_a["findings"] + rec_b["findings"]
            two = matcher.matched(repo, two_findings)
            union = set(rec_a["scores"]["final"]["matched_labels"]) | set(rec_b["scores"]["final"]["matched_labels"])
            cost = P.file_costs(led_c)
            files_c = sorted(cost)
            by_file = defaultdict(list)
            for item in rec_c["findings"]:
                by_file[item["file"]].append(item)
            adds = {p: matcher.matched(repo, two_findings + by_file[p]) - two for p in by_file if p in cost}

            def lines(p):
                return led_a["files"].get(p, led_c["files"][p])["lines"]

            def key(p):
                return (S.tier(p), -S.keyword_score(p), lines(p)) if p not in led_a["files"] else keyed(p)

            chosen, _ = P.take(sorted(files_c, key=key), cost, cap)
            cell = {"repo": repo, "a": a, "b": b, "c": c, "rule": rule, "labels": labels, "ratio": round(ratio, 4),
                    "joint_equals_union": two == union, "pass": len(passed | two) - len(two),
                    "full_third": len(matcher.matched(repo, two_findings + rec_c["findings"]) - two),
                    "keywords": len(matcher.matched(repo, two_findings + [f for p in chosen for f in by_file.get(p, [])])
                                    - two)}
            rng = random.Random(f"{repo}-{a}-{b}-{c}-{rule}")
            for arm, pool in (("random", files_c),
                              ("remap_assigned", [p for p in files_c if led_a["files"].get(p, {}).get("assigned")])):
                gains = []
                for _ in range(shuffles):
                    order = pool[:]
                    rng.shuffle(order)
                    picked, _ = P.take(order, cost, cap)
                    gains.append(len(set().union(*(adds.get(p, set()) for p in picked))))
                cell[arm] = round(st.mean(gains), 3)
            cells.append(cell)
    return cells


def render(second, third, shuffles):
    lines = ["On top of a second run: every pilot 1 cell on replicate A, against each other planned frozen-baseline "
             "replicate B. Recall points.", ""]
    for rule in P.PILOT_RULES:
        cells = [c for c in second if c["rule"] == rule]
        cols = {key: per_repo(cells, key) for key in ("pass", "second", "on_top")}
        repos = sorted(cols["pass"])
        lines += [f"`{rule}` ({len(cells)} ordered pairs):", "",
                  "| Repository | Pass over A | Second run over A | Pass on top of A and B |",
                  "| --- | ---: | ---: | ---: |"]
        for repo in repos:
            lines.append(f"| {repo} | " + " | ".join(f"{cols[k][repo]:+.1f}" for k in cols) + " |")
        means = {k: st.mean(v.values()) for k, v in cols.items()}
        lines.append("| **Mean** | " + " | ".join(f"**{means[k]:+.1f}**" for k in cols) + " |")
        new, found = sum(c["new"] for c in cells), sum(c["new_found_by_second"] for c in cells)
        spread = st.stdev(cols["on_top"].values())
        lines += ["", f"{means['on_top'] / means['pass']:.0%} of the pass's gain survives the second run. Of the "
                  f"{new} labels the pass newly matched, summed over pairs, B also found {found} ({found / new:.0%}). "
                  f"The pass adds nothing on top of B in {sum(c['on_top'] <= 0 for c in cells)} of {len(cells)} "
                  f"pairs. Per-repository standard deviation of the gain on top: {spread:.2f} points.", ""]

    arms = ("pass", "random", "remap_assigned", "keywords", "full_third")
    lines += ["On top of two runs: every pilot 1 cell on replicate A of a repository with three planned replicates, "
              "against each ordered (B, C). The partial third run spends the pilot cell's measured cost, Map only; "
              f"`random` and `remap_assigned` average {shuffles} shuffles. Recall points.", ""]
    for rule in P.PILOT_RULES:
        cells = [c for c in third if c["rule"] == rule]
        cols = {arm: per_repo(cells, arm) for arm in arms}
        lines += [f"At pilot `{rule}`'s spend ({len(cells)} cells):", "",
                  "| Repository | Spend | " + " | ".join(arms) + " |",
                  "| --- | ---: | " + " | ".join("---:" for _ in arms) + " |"]
        spend = P.repo_mean(P.by_replicate(cells, lambda c: c["ratio"]), sorted(cols["pass"]))
        for repo in sorted(cols["pass"]):
            lines.append(f"| {repo} | {spend[repo]:.2f}x | " + " | ".join(f"{cols[a][repo]:+.1f}" for a in arms) + " |")
        lines.append(f"| **Mean** | {st.mean(spend.values()):.2f}x | "
                     + " | ".join(f"**{st.mean(cols[a].values()):+.1f}**" for a in arms) + " |")
        diffs = [100 * (c["pass"] - c["random"]) / c["labels"] for c in cells]
        lines += ["", f"Pass minus `random`, per cell: mean {st.mean(diffs):+.1f}, range {min(diffs):+.1f} to "
                  f"{max(diffs):+.1f}.", ""]
    off = sum(not c["joint_equals_union"] for c in third)
    lines += [f"Check: scoring A's and B's findings together differs from the union of their matched labels in {off} "
              f"of {len(third)} cells.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout at the baseline commit")
    parser.add_argument("--shuffles", type=int, default=200)
    parser.add_argument("--out", type=Path, help="directory for additivity.json and table.txt")
    args = parser.parse_args()

    ledgers = json.loads(gzip.decompress((P.SIMULATION / "ledgers.json.gz").read_bytes()))
    records = {}
    for path in sorted((P.BASELINE / "records" / "mapreduce").glob("*/record.json")):
        rec = P.load(path)
        if rec["status"] != "plan_failed":
            records[(rec["repo"], rec["repetition"])] = rec
    pilot = {}
    for path in sorted((P.PILOT1 / "records").glob("*.json")):
        row = P.load(path)
        if row["arm"] in P.PILOT_RULES:
            pilot[(row["repo"], row["rep"], row["arm"])] = row

    second = second_run_cells(records, pilot)
    third = third_run_cells(records, pilot, ledgers, P.Matcher(args.realvuln), args.shuffles)
    report = {"shuffles": args.shuffles, "second_run": second, "third_run": third}
    text = render(second, third, args.shuffles)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "additivity.json").write_text(json.dumps(report, indent=1) + "\n")
        (args.out / "table.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
