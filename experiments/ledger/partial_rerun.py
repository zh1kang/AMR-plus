"""Matched-budget re-run, simulated: does a ledger pass beat a partial re-run at equal spend? (PLAN.md step 1b.)

Development-set analysis only, from committed results and the RealVuln checkout. No model calls.

For every ordered pair (A, B) of planned frozen-baseline replicates of one repository, B stands in for a second run of
A. A partial re-run reads a subset of the files B's Map workers were assigned, in an order set by an arm, while their
cost fits a budget given as a multiple of A's run cost. Its findings are B's final findings in those files. A's report
plus those findings is scored with RealVuln's matcher; the gain is in recall points over A.

- A file's cost is B's Map cost for it: each B shard's cost split over its files by line count.
- Arms: `random` (all files B assigned), `remap_assigned` (only files A also assigned: a re-Map of A's coverage),
  `keywords` (the pilot's rule: code first, security words in the path, then size) and `unassigned_first` (files A
  left unassigned first, then `keywords`). Rules see only the ledgers, never the labels.
- Budgets: 0.25x of A's cost, and the pilot cell's measured cost ratio for A (equal measured spend).

The pilot's gain comes from the same replicates as A. The script also prints the pair counts behind PLAN.md
problems 1 and 7.

    python3 evals/ledger/partial_rerun.py --realvuln REALVULN [--out OUT] [--shuffles 200]
"""

import argparse
import gzip
import itertools
import json
import random
import statistics as st
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "realvuln"))
import simulate_realvuln as S  # noqa: E402

RESULTS = HERE.parent / "realvuln" / "results"
BASELINE = RESULTS / "2026-11-23-frozen-baseline"
SIMULATION = RESULTS / "2026-11-26-ledger-simulation"
PILOT1 = RESULTS / "2026-11-26-ledger-pilot"
LARGE = ("fineract", "realvuln-juice-shop", "realvuln-openmrs-core", "realvuln-shopizer")
ARMS = ("random", "remap_assigned", "keywords", "unassigned_first")
PILOT_RULES = ("keywords", "smallest_first")


def load(path):
    return json.loads(Path(path).read_text())


def rows(items, rv):
    """Findings as RealVuln's normalize() leaves them, without the snapshot checks; the committed records already
    passed those."""
    out, seen = [], set()
    for item in items:
        match = rv.CWE_PATTERN.match(str(item.get("cwe") or "").strip())
        try:
            start = int(item.get("start_line"))
            end = int(item.get("end_line") if item.get("end_line") is not None else start)
        except (TypeError, ValueError):
            continue
        if not match or not item.get("file"):
            continue
        cwe = f"CWE-{match.group(1)}"
        if (item["file"], start, cwe) in seen:
            continue
        seen.add((item["file"], start, cwe))
        out.append({"file": item["file"], "start_line": start, "end_line": max(start, end), "cwe": cwe,
                    "title": str(item.get("title") or "")[:300]})
    out.sort(key=lambda r: (r["file"], r["start_line"], r["cwe"], r["end_line"], r["title"]))
    return out


class Matcher:
    def __init__(self, realvuln):
        import realvuln as rv
        self.rv = rv
        self.scorer = rv.Scorer(rv.Benchmark(realvuln))
        self.tmp = Path(tempfile.mkdtemp())

    def matched(self, repo, findings):
        path = self.tmp / "results.json"
        path.write_text(json.dumps(self.rv.semgrep(rows(findings, self.rv), "mapreduce")))
        return set(self.scorer.score(repo, path, "mapreduce")["matched_labels"])


def file_costs(ledger):
    cost = defaultdict(float)
    for shard in ledger["shards"]:
        if not shard["dispatched"] or not shard.get("cost_usd"):
            continue
        sizes = {p: max(ledger["files"].get(p, {}).get("lines", 1), 1) for p in shard["files"]}
        total = sum(sizes.values())
        for p, n in sizes.items():
            cost[p] += shard["cost_usd"] * n / total
    return dict(cost)


def take(order, cost, cap):
    chosen, spent = set(), 0.0
    for p in order:
        if spent + cost[p] <= cap:
            chosen.add(p)
            spent += cost[p]
    return chosen, spent


def pair_counts(stages, planned):
    """PLAN.md problems 1 and 7, over ordered pairs of planned replicates."""
    labels = defaultdict(set)
    for repo, _, lab in stages:
        labels[repo].add(lab)
    out = {}
    for name, repos in (("large", LARGE), ("all", sorted(planned))):
        pairs = assigned = unassigned = read = read_found = 0
        for repo in repos:
            for x, y in itertools.permutations(sorted(planned.get(repo, [])), 2):
                pairs += 1
                for lab in labels[repo]:
                    first, second = stages[(repo, x, lab)], stages[(repo, y, lab)]
                    if first["stage"] != "found" and second["stage"] == "found":
                        assigned += first["selected"]
                        unassigned += not first["selected"]
                    if first["stage"] == "read_not_flagged" and first["selected"]:
                        read += 1
                        read_found += second["stage"] == "found"
        out[name] = {"pairs": pairs, "gained_by_second": assigned + unassigned, "in_first_assigned": assigned,
                     "in_first_unassigned": unassigned, "read_not_flagged_in_assigned": read,
                     "found_by_other": read_found, "found_by_other_share": round(read_found / max(read, 1), 3)}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout at the baseline commit")
    parser.add_argument("--shuffles", type=int, default=200)
    parser.add_argument("--out", type=Path, help="directory for partial-rerun.json and table.txt")
    args = parser.parse_args()

    matcher = Matcher(args.realvuln)
    ledgers = json.loads(gzip.decompress((SIMULATION / "ledgers.json.gz").read_bytes()))
    stages = {(r["repo"], r["rep"], r["label"]): r for r in load(BASELINE / "miss" / "miss-breakdown.json")}
    records = {}
    for path in sorted((BASELINE / "records" / "mapreduce").glob("*/record.json")):
        rec = load(path)
        if rec["status"] != "plan_failed" and f"{rec['repo']}-{rec['repetition']}" in ledgers:
            records[(rec["repo"], rec["repetition"])] = rec
    planned = defaultdict(list)
    for repo, rep in records:
        planned[repo].append(rep)
    pilot = defaultdict(dict)  # (repo, rep) -> rule -> row
    for row in load(PILOT1 / "rows.json"):
        pilot[(row["repo"], row["rep"])][row["rule"]] = row

    pairs = []
    for (repo, a), rec_a in sorted(records.items()):
        led_a = ledgers[f"{repo}-{a}"]
        labels = rec_a["scores"]["final"]["tp"] + rec_a["scores"]["final"]["fn"]
        base = set(rec_a["scores"]["final"]["matched_labels"])
        assert matcher.matched(repo, rec_a["findings"]) == base
        budgets = {"0.25x": 0.25}
        for rule, row in pilot.get((repo, a), {}).items():
            budgets[f"pilot_{rule}"] = row["cost_usd"] / row["baseline_cost_usd"]
        keyed = S.rules(led_a)["keywords"]
        for b in sorted(planned[repo]):
            if b == a:
                continue
            led_b = ledgers[f"{repo}-{b}"]
            cost = file_costs(led_b)
            files_b = sorted(cost)
            by_file = defaultdict(list)
            for item in records[(repo, b)]["findings"]:
                by_file[item["file"]].append(item)
            # Labels each B file adds on its own; a set adds their union (checked exactly for the ranked arms).
            adds = {p: matcher.matched(repo, rec_a["findings"] + by_file[p]) - base for p in by_file if p in cost}

            def lines(p):
                return led_a["files"].get(p, led_b["files"][p])["lines"]

            def key(p):
                return (S.tier(p), -S.keyword_score(p), lines(p)) if p not in led_a["files"] else keyed(p)

            orders = {"keywords": sorted(files_b, key=key),
                      "unassigned_first": sorted(files_b, key=lambda p: (bool(led_a["files"].get(p, {}).get(
                          "assigned")), *key(p)))}
            remap_pool = [p for p in files_b if led_a["files"].get(p, {}).get("assigned")]
            cell = {"repo": repo, "a": a, "b": b, "labels": labels, "a_cost_usd": rec_a["usage"]["cost_usd"],
                    "b_map_cost_usd": round(sum(cost.values()), 4), "b_files": len(files_b),
                    "full_b_gain": len(matcher.matched(repo, rec_a["findings"] + records[(repo, b)]["findings"])
                                       - base), "budgets": {}}
            rng = random.Random(f"{repo}-{a}-{b}")
            for tag, ratio in budgets.items():
                cap = ratio * rec_a["usage"]["cost_usd"]
                out = {"ratio": round(ratio, 4)}
                for arm, order in orders.items():
                    chosen, spent = take(order, cost, cap)
                    union = set().union(*(adds.get(p, set()) for p in chosen))
                    exact = matcher.matched(repo, rec_a["findings"] + [f for p in chosen for f in by_file.get(p, [])])
                    out[arm] = {"files": len(chosen), "spent_ratio": round(spent / rec_a["usage"]["cost_usd"], 4),
                                "gain": len(exact - base), "lost": len(base - exact), "union_gain": len(union)}
                for arm, pool in (("random", files_b), ("remap_assigned", remap_pool)):
                    gains, spends = [], []
                    for _ in range(args.shuffles):
                        order = pool[:]
                        rng.shuffle(order)
                        chosen, spent = take(order, cost, cap)
                        gains.append(len(set().union(*(adds.get(p, set()) for p in chosen))))
                        spends.append(spent / rec_a["usage"]["cost_usd"])
                    out[arm] = {"files": len(pool), "spent_ratio": round(st.mean(spends), 4),
                                "gain": round(st.mean(gains), 3)}
                cell["budgets"][tag] = out
            pairs.append(cell)

    report = {"pair_counts": pair_counts(stages, planned), "shuffles": args.shuffles, "pairs": pairs}
    text = render(report, pilot)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "partial-rerun.json").write_text(json.dumps(report, indent=1) + "\n")
        (args.out / "table.txt").write_text(text)
    print(text, end="")


def points(cell, tag, arm):
    return 100 * cell["budgets"][tag][arm]["gain"] / cell["labels"]


def by_replicate(pairs, fn):
    """Mean over B for each A, as {(repo, a): value}."""
    groups = defaultdict(list)
    for cell in pairs:
        value = fn(cell)
        if value is not None:
            groups[(cell["repo"], cell["a"])].append(value)
    return {k: st.mean(v) for k, v in groups.items()}


def repo_mean(values, repos):
    per_repo = defaultdict(list)
    for (repo, _), v in values.items():
        per_repo[repo].append(v)
    return {repo: st.mean(per_repo[repo]) for repo in repos if per_repo[repo]}


def render(report, pilot):
    pairs = report["pairs"]
    lines = []
    pc = report["pair_counts"]
    lines += ["Pair counts over ordered pairs of planned frozen-baseline replicates (PLAN.md problems 1 and 7).", "",
              "| Set | Pairs | Labels the first missed, second found | In files the first assigned | Unassigned | "
              "Read-and-unflagged in assigned files | Found by the other | Share |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, c in pc.items():
        g = c["gained_by_second"]
        lines.append(f"| {name} | {c['pairs']} | {g} | {c['in_first_assigned']} ({c['in_first_assigned'] / g:.0%}) | "
                     f"{c['in_first_unassigned']} ({c['in_first_unassigned'] / g:.0%}) | "
                     f"{c['read_not_flagged_in_assigned']} | {c['found_by_other']} | {c['found_by_other_share']:.1%} |")

    large = [c for c in pairs if c["repo"] in LARGE and (c["repo"], c["a"]) in pilot]
    lines += ["", f"Partial re-run against pilot 1 on the 10 pilot replicates ({len(large)} ordered pairs). Recall points "
              "over A, mean over B, then over replicates, then over the 4 repositories. Spend is a multiple of A's run "
              "cost; the partial re-run's is Map only.", ""]
    for rule in PILOT_RULES:
        tag = f"pilot_{rule}"
        lines += [f"At pilot `{rule}`'s measured spend per replicate:", "",
                  "| Repository | Pilot gain | Spend | " + " | ".join(f"{arm}" for arm in ARMS) + " |",
                  "| --- | ---: | ---: | " + " | ".join("---:" for _ in ARMS) + " |"]
        pilot_gain = {k: 100 * (len(v[rule]["gained"]) - len(v[rule]["lost"])) / v[rule]["labels"]
                      for k, v in pilot.items() if rule in v}
        spend = {k: v[rule]["cost_usd"] / v[rule]["baseline_cost_usd"] for k, v in pilot.items() if rule in v}
        arm_gain = {arm: by_replicate(large, lambda c, arm=arm: points(c, tag, arm) if tag in c["budgets"] else None)
                    for arm in ARMS}
        means = {"pilot": repo_mean(pilot_gain, LARGE), "spend": repo_mean(spend, LARGE),
                 **{arm: repo_mean(arm_gain[arm], LARGE) for arm in ARMS}}
        for repo in LARGE:
            lines.append(f"| {repo} | {means['pilot'][repo]:+.1f} | {means['spend'][repo]:.2f}x | "
                         + " | ".join(f"{means[arm][repo]:+.1f}" for arm in ARMS) + " |")
        lines.append(f"| **Mean** | **{st.mean(means['pilot'].values()):+.1f}** | "
                     f"{st.mean(means['spend'].values()):.2f}x | "
                     + " | ".join(f"{st.mean(means[arm].values()):+.1f}" for arm in ARMS) + " |")
        diffs = {repo: means["pilot"][repo] - means["random"][repo] for repo in LARGE}
        lines += ["", f"Pilot `{rule}` minus `random` per repository: "
                  + ", ".join(f"{d:+.1f}" for d in diffs.values())
                  + f"; mean {st.mean(diffs.values()):+.1f}.", ""]

    lines += ["At 0.25x of A's cost, every planned replicate (all ordered pairs):", "",
              "| Repository | Pairs | Full second run | Spend (random) | " + " | ".join(ARMS) + " |",
              "| --- | ---: | ---: | ---: | " + " | ".join("---:" for _ in ARMS) + " |"]
    repos = sorted({c["repo"] for c in pairs})
    full = repo_mean(by_replicate(pairs, lambda c: 100 * c["full_b_gain"] / c["labels"]), repos)
    spent = repo_mean(by_replicate(pairs, lambda c: c["budgets"]["0.25x"]["random"]["spent_ratio"]), repos)
    arm_means = {arm: repo_mean(by_replicate(pairs, lambda c, arm=arm: points(c, "0.25x", arm)), repos)
                 for arm in ARMS}
    count = defaultdict(int)
    for c in pairs:
        count[c["repo"]] += 1
    for subset, names in (("large", [r for r in repos if r in LARGE]), ("small", [r for r in repos if r not in LARGE])):
        for repo in names:
            lines.append(f"| {repo} | {count[repo]} | {full[repo]:+.1f} | {spent[repo]:.2f}x | "
                         + " | ".join(f"{arm_means[arm][repo]:+.1f}" for arm in ARMS) + " |")
        lines.append(f"| **Mean, {subset}** | | {st.mean(full[r] for r in names):+.1f} | "
                     f"{st.mean(spent[r] for r in names):.2f}x | "
                     + " | ".join(f"{st.mean(arm_means[arm][r] for r in names):+.1f}" for arm in ARMS) + " |")

    ranked = [(c, tag, arm) for c in pairs for tag in c["budgets"] for arm in ("keywords", "unassigned_first")]
    off = sum(c["budgets"][tag][arm]["gain"] != c["budgets"][tag][arm]["union_gain"] for c, tag, arm in ranked)
    lost = sum(c["budgets"][tag][arm]["lost"] for c, tag, arm in ranked)
    lines += ["", f"Check: the per-file union used for the random arms differs from exact scoring in {off} of "
              f"{len(ranked)} ranked cells; exact scoring lost {lost} of A's labels across them. "
              f"{report['shuffles']} shuffles per random cell.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
