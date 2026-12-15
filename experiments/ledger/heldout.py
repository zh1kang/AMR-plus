"""The held-out test of CLAIM.md: cost estimate, result collection, and the frozen analysis of H1 to H3.

Written and committed before any held-out run, and checked on the development results, where `analyze` reproduces
the additivity analysis. No model calls.

- `estimate` prices the test from the held-out manifest and the development replicates' cost splits.
- `power` simulates how often H1's decision passes, for given true effects.
- `project` prices a running baseline stage from the shards its plans queued.
- `collect` copies a finished campaign's records into a results directory and builds its ledgers. Run it after the
  baseline (the pass reads the copied records) and again after the pass.
- `analyze` decides H1 and reports H2, H3 and the descriptive figures CLAIM.md lists.

A combination of runs finds a label if any of their final reports matches it. The pass's report replaces A's: the
pass reduces A's Map findings again with its own, so a label that Reduce drops counts against the pass.

- **H1.** For every ordered pair (A, B) of replicates with a report: |pass(A) + B| - |A + B|, in recall points. Mean
  over pairs, then repositories. The interval is Student's t over repositories. With two rules, H1 holds if either
  rule's interval at 1 - 0.05/2 lies above zero. A percentile bootstrap interval is printed beside it: with 8
  repositories it is too narrow (it excludes zero about twice as often as its level says), so it does not decide.
- **H2.** For every ordered triple (A, B, C): the pass on top of A and B, against a partial run C at the pass's
  measured spend (`additivity.third_run_cells`). Reported with its interval.
- **Equal spend on top of one run.** The pass over A against a partial run B at the pass's measured spend. Reported.
- **H3.** Coverage-lost labels a rule reaches at 0.1x against a random order, from `simulate_realvuln.py`'s output.

    python3 evals/ledger/heldout.py estimate
    python3 evals/ledger/heldout.py power
    python3 evals/ledger/heldout.py project --work WORK
    python3 evals/ledger/heldout.py collect --work WORK [--pilot PILOT] --out OUT
    python3 evals/ledger/heldout.py analyze --realvuln REALVULN --results OUT [--out OUT]
"""

import argparse
import gzip
import functools
import itertools
import json
import math
import random
import shutil
import statistics as st
from collections import defaultdict
from pathlib import Path

import additivity as A
import ledger as L
import partial_rerun as P

S = P.S
HOLDOUT = P.HERE.parent / "realvuln" / "holdout.json"
RULES = ("keywords", "smallest_first")
SEED = 20261129
RESAMPLES = 10_000
ALPHA = 0.05
REPORTED = ("complete", "incomplete")


def load_gz(path):
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def interval(values, level, seed=SEED, resamples=RESAMPLES):
    """Percentile bootstrap interval of the mean, resampling the values (one per repository)."""
    values = list(values)
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    means = sorted(st.fmean(rng.choices(values, k=len(values))) for _ in range(resamples))
    tail = (1 - level) / 2
    return means[int(tail * resamples)], means[min(resamples - 1, int((1 - tail) * resamples))]


@functools.lru_cache(maxsize=None)
def t_quantile(p, df):
    """Student's t quantile for p in [0.5, 0.995], by bisection on the Simpson-integrated density."""
    scale = math.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)) / math.sqrt(df * math.pi)

    def cdf(x, steps=4000):
        h = x / steps
        total = 1 + (1 + x * x / df) ** (-(df + 1) / 2)
        for i in range(1, steps):
            total += (4 if i % 2 else 2) * (1 + (i * h) ** 2 / df) ** (-(df + 1) / 2)
        return 0.5 + scale * total * h / 3

    low, high = 0.0, 128.0
    for _ in range(50):
        mid = (low + high) / 2
        low, high = (mid, high) if cdf(mid) < p else (low, mid)
    return (low + high) / 2


def t_interval(values, level):
    """Student's t interval of the mean of the values (one per repository)."""
    values = list(values)
    if len(values) < 2:
        return None
    half = t_quantile((1 + level) / 2, len(values) - 1) * st.stdev(values) / math.sqrt(len(values))
    return st.fmean(values) - half, st.fmean(values) + half


def load_runs(records_dir, pilot_dir, repos, rules):
    """Baseline records with a report, the ones without, and the pass and replay cells that have a final report."""
    records, unreported = {}, []
    for path in sorted(Path(records_dir).glob("*/record.json")):
        rec = P.load(path)
        if repos and rec["repo"] not in repos:
            continue
        if rec["status"] in REPORTED:
            records[(rec["repo"], rec["repetition"])] = rec
        else:
            unreported.append((rec["repo"], rec["repetition"], rec["status"]))
    cells, replays, missing = {}, {}, []
    for path in sorted((Path(pilot_dir) / "records").glob("*.json")):
        row = P.load(path)
        key = (row["repo"], row["rep"])
        if key not in records:
            continue
        if "final" not in row:
            missing.append((*key, row["arm"], row["status"]))
        elif row["arm"] == "replay":
            replays[key] = row
        elif row["arm"] in rules:
            cells[(*key, row["arm"])] = row
    for (repo, rep), rule in itertools.product(sorted(records), rules):
        if (repo, rep, rule) not in cells and (repo, rep, rule) not in {m[:3] for m in missing}:
            missing.append((repo, rep, rule, "not_run"))
    return records, unreported, cells, replays, sorted(missing)


def one_run_cells(records, cells, ledgers, matcher, shuffles):
    """The pass over A, against a partial run B at the pass's measured spend (partial_rerun.py's comparison)."""
    out = []
    for (repo, a, rule), row in sorted(cells.items()):
        rec_a, led_a = records[(repo, a)], ledgers[f"{repo}-{a}"]
        base = set(rec_a["scores"]["final"]["matched_labels"])
        labels = row["final"]["tp"] + row["final"]["fn"]
        ratio = row["usage"]["cost_usd"] / row["baseline_cost_usd"]
        cap = ratio * rec_a["usage"]["cost_usd"]
        keyed = S.rules(led_a)["keywords"]
        for (other, b), rec_b in sorted(records.items()):
            if other != repo or b == a:
                continue
            led_b = ledgers[f"{repo}-{b}"]
            cost = P.file_costs(led_b)
            files_b = sorted(cost)
            by_file = defaultdict(list)
            for item in rec_b["findings"]:
                by_file[item["file"]].append(item)
            adds = {p: matcher.matched(repo, rec_a["findings"] + by_file[p]) - base for p in by_file if p in cost}

            def lines(p):
                return led_a["files"].get(p, led_b["files"][p])["lines"]

            def key(p):
                return (S.tier(p), -S.keyword_score(p), lines(p)) if p not in led_a["files"] else keyed(p)

            chosen, _ = P.take(sorted(files_b, key=key), cost, cap)
            ranked = matcher.matched(repo, rec_a["findings"] + [f for p in chosen for f in by_file.get(p, [])])
            cell = {"repo": repo, "a": a, "b": b, "rule": rule, "labels": labels, "ratio": round(ratio, 4),
                    "pass": len(set(row["final"]["matched_labels"])) - len(base), "keywords": len(ranked - base),
                    "full_second": len(matcher.matched(repo, rec_a["findings"] + rec_b["findings"]) - base)}
            rng = random.Random(f"{repo}-{a}-{b}-{rule}")
            for arm, pool in (("random", files_b),
                              ("remap_assigned", [p for p in files_b if led_a["files"].get(p, {}).get("assigned")])):
                gains = []
                for _ in range(shuffles):
                    order = pool[:]
                    rng.shuffle(order)
                    picked, _ = P.take(order, cost, cap)
                    gains.append(len(set().union(*(adds.get(p, set()) for p in picked))))
                cell[arm] = round(st.fmean(gains), 3)
            out.append(cell)
    return out


def end_to_end(records, unreported, cells, rule):
    """H1 over every recorded replicate, in recall points per repository: a replicate without a report finds nothing,
    and a pass that did not run adds nothing."""
    reps, labels = defaultdict(set), {}
    for repo, rep, *_ in [*records, *unreported]:
        reps[repo].add(rep)
    for (repo, _, _), row in cells.items():
        labels[repo] = row["final"]["tp"] + row["final"]["fn"]
    out = {}
    for repo, all_reps in sorted(reps.items()):
        gains = []
        for a, b in itertools.permutations(sorted(all_reps), 2):
            row = cells.get((repo, a, rule))
            if row is None:
                gains.append(0)
                continue
            second = records[(repo, b)]["scores"]["final"]["matched_labels"] if (repo, b) in records else []
            gains.append(A.on_top(set(row["baseline_matched"]), set(row["final"]["matched_labels"]), set(second)))
        if gains:
            out[repo] = 100 * st.fmean(gains) / labels[repo] if repo in labels else 0.0
    return out


def repo_points(cells, fn):
    """Recall points per repository: mean over the other runs for each A, then over A."""
    return P.repo_mean(P.by_replicate(cells, lambda c: 100 * fn(c) / c["labels"]), sorted({c["repo"] for c in cells}))


def estimate_row(values, level=1 - ALPHA):
    values = list(values)
    row = {"n": len(values), "mean": round(st.fmean(values), 3) if values else None,
           "sd": round(st.stdev(values), 3) if len(values) > 1 else None}
    for key, found in (("ci95", t_interval(values, level)),
                       ("ci_corrected", t_interval(values, 1 - ALPHA / len(RULES))),
                       ("bootstrap95", interval(values, level))):
        row[key] = [round(x, 3) for x in found] if found else None
    return row


def descriptive(records, cells, replays):
    """Per rule: recall, precision and cost of one run and of the run with the pass, and the Reduce-only control."""
    out = {}
    for rule in sorted({k[2] for k in cells}):
        rows = defaultdict(list)
        for (repo, a, r), row in cells.items():
            if r != rule:
                continue
            base, final = records[(repo, a)]["scores"]["final"], row["final"]
            replay = replays.get((repo, a))
            rows[repo].append({
                "recall": base["recall"], "pass_recall": final["recall"], "precision": base["precision"],
                "pass_precision": final["precision"], "tp": final["tp"] - base["tp"], "fp": final["fp"] - base["fp"],
                "ratio": row["usage"]["cost_usd"] / row["baseline_cost_usd"],
                "pool_files": (row.get("listed") or {}).get("pool_files", 0), "files_run": row.get("files_run"),
                "replay": None if replay is None else replay["final"]["recall"] - base["recall"]})
        per_repo = {}
        for repo, items in sorted(rows.items()):
            per_repo[repo] = {key: round(st.fmean(i[key] for i in items), 4)
                              for key in ("recall", "pass_recall", "precision", "pass_precision", "ratio", "pool_files")}
            ran = [i["files_run"] for i in items if i["files_run"] is not None]
            per_repo[repo]["files_run"] = round(st.fmean(ran), 1) if ran else None
            replayed = [i["replay"] for i in items if i["replay"] is not None]
            per_repo[repo]["replay_recall_change"] = round(st.fmean(replayed), 4) if replayed else None
        tp = sum(i["tp"] for items in rows.values() for i in items)
        fp = sum(i["fp"] for items in rows.values() for i in items)
        ratios = [i["ratio"] for items in rows.values() for i in items]
        out[rule] = {"per_repo": per_repo, "added_tp": tp, "added_fp": fp,
                     "added_fp_per_tp": round(fp / tp, 2) if tp > 0 else None,
                     "ratio_range": [round(min(ratios), 3), round(max(ratios), 3)]}
    return out


def ranking(simulation, repos, rules):
    """H3: coverage-lost labels reached at 0.1x of a run by each rule and by a random order, in recall points."""
    out = {}
    for rule in rules:
        diffs, per_repo = defaultdict(list), {}
        for run in simulation["runs"]:
            if repos and run["repo"] not in repos:
                continue
            cell = run["sim"]["unassigned"]["0.1"]
            diffs[run["repo"]].append((100 * cell[rule]["reachable"] / run["labels"],
                                       100 * cell["random"]["reachable"] / run["labels"]))
        for repo, pairs in sorted(diffs.items()):
            per_repo[repo] = {"rule": round(st.fmean(p[0] for p in pairs), 3),
                              "random": round(st.fmean(p[1] for p in pairs), 3)}
        out[rule] = {"per_repo": per_repo,
                     "difference": estimate_row(v["rule"] - v["random"] for v in per_repo.values())}
    return out


def h1_report(records, unreported, cells, rules):
    """The second-run cells and H1: per rule, the per-repository gains, their means and intervals, and the decision."""
    second = A.second_run_cells(records, cells)
    out = {}
    for rule in rules:
        mine = [c for c in second if c["rule"] == rule]
        cols = {key: repo_points(mine, lambda c, key=key: c[key]) for key in ("pass", "second", "on_top")}
        out[rule] = {"per_repo": {repo: {k: round(cols[k][repo], 3) for k in cols} for repo in cols["pass"]},
                     "pairs": len(mine), "pairs_adding_nothing": sum(c["on_top"] <= 0 for c in mine),
                     "on_top": estimate_row(cols["on_top"].values()),
                     "pass_over_a": estimate_row(cols["pass"].values()),
                     "second_run_over_a": estimate_row(cols["second"].values()),
                     "end_to_end": estimate_row(end_to_end(records, unreported, cells, rule).values())}
    passing = [rule for rule in rules if (out[rule]["on_top"]["ci_corrected"] or [0])[0] > 0]
    out["decision"] = {"holds": bool(passing), "rules_passing": passing, "level": 1 - ALPHA / len(RULES),
                       "repositories": len({repo for repo, _ in records})}
    return second, out


def analyze(records, unreported, cells, replays, missing, ledgers, matcher, simulation, repos, rules, shuffles):
    second, h1 = h1_report(records, unreported, cells, rules)
    third = A.third_run_cells(records, cells, ledgers, matcher, shuffles)
    first = one_run_cells(records, cells, ledgers, matcher, shuffles)
    report = {"rules": list(rules), "seed": SEED, "resamples": RESAMPLES, "shuffles": shuffles,
              "replicates_with_report": sorted(f"{repo}-{rep}" for repo, rep in records),
              "replicates_without_report": [list(u) for u in unreported], "pass_cells_missing": [list(m) for m in missing],
              "h1": h1, "h2": {}, "one_run": {}, "descriptive": descriptive(records, cells, replays),
              "cells": {"second_run": second, "third_run": third, "one_run": first}}
    for rule in rules:
        for name, source, arms in (("h2", third, ("pass", "random", "remap_assigned", "keywords", "full_third")),
                                   ("one_run", first, ("pass", "random", "remap_assigned", "keywords", "full_second"))):
            mine = [c for c in source if c["rule"] == rule]
            if not mine:
                continue
            cols = {arm: repo_points(mine, lambda c, arm=arm: c[arm]) for arm in arms}
            spend = P.repo_mean(P.by_replicate(mine, lambda c: c["ratio"]), sorted(cols["pass"]))
            report[name][rule] = {
                "per_repo": {repo: {"spend": round(spend[repo], 3), **{a: round(cols[a][repo], 3) for a in arms}}
                             for repo in cols["pass"]},
                "cells": len(mine),
                **{f"pass_minus_{arm}": estimate_row(cols["pass"][r] - cols[arm][r] for r in cols["pass"])
                   for arm in ("random", "remap_assigned")}}
    if simulation:
        report["h3"] = ranking(simulation, repos, rules)
    return report


def fmt(row):
    if not row or row["mean"] is None:
        return "–"
    ci = row["ci95"]
    return f"{row['mean']:+.2f}" + (f" [{ci[0]:+.2f}, {ci[1]:+.2f}]" if ci else "")


def render(report):
    level = report["h1"]["decision"]["level"]
    lines = [f"Replicates with a report: {len(report['replicates_with_report'])}. Without: "
             f"{len(report['replicates_without_report'])}. Pass cells missing: {len(report['pass_cells_missing'])}. "
             f"Recall points; intervals are 95% Student's t over repositories.", ""]
    lines += ["H1, the pass on top of a second run:", "",
              "| Rule | Repositories | Pass over A | Second run over A | Pass on top of A and B | "
              f"{level:.1%} interval | Pairs adding nothing |", "| --- | ---: | ---: | ---: | ---: | --- | ---: |"]
    for rule in report["rules"]:
        h = report["h1"][rule]
        wide = h["on_top"]["ci_corrected"]
        lines.append(f"| `{rule}` | {h['on_top']['n']} | {fmt(h['pass_over_a'])} | {fmt(h['second_run_over_a'])} | "
                     f"{fmt(h['on_top'])} | " + (f"[{wide[0]:+.2f}, {wide[1]:+.2f}]" if wide else "–")
                     + f" | {h['pairs_adding_nothing']} of {h['pairs']} |")
    decision = report["h1"]["decision"]
    lines += ["", f"H1 {'holds' if decision['holds'] else 'does not hold'}: "
              + (f"the {level:.1%} interval lies above zero for " + ", ".join(f"`{r}`" for r in decision["rules_passing"])
                 if decision["holds"] else f"no rule's {level:.1%} interval lies above zero") + ".", ""]
    lines += ["Percentile bootstrap, 95%, for the pass on top of A and B "
              f"({report['resamples']:,} resamples, seed {report['seed']}; does not decide): "
              + "; ".join(f"`{rule}` " + (lambda b: f"[{b[0]:+.2f}, {b[1]:+.2f}]" if b else "–")(
                  report["h1"][rule]["on_top"]["bootstrap95"]) for rule in report["rules"]) + ".", ""]
    lines += ["Counting every recorded replicate (one without a report finds nothing, a pass that did not run adds "
              "nothing): " + "; ".join(f"`{rule}` {fmt(report['h1'][rule]['end_to_end'])}" for rule in report["rules"])
              + ".", ""]
    for name, title, full in (("h2", "H2, on top of two runs, against a partial third run at the pass's spend:",
                               "full_third"),
                              ("one_run", "On top of one run, against a partial second run at the pass's spend:",
                               "full_second")):
        if not report[name]:
            continue
        lines += [title, "", "| Rule | Repositories | Spend | Pass | Random partial run | Re-Map of A's files | "
                  "Full run | Pass minus random | Pass minus re-Map |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |"]
        for rule in report["rules"]:
            h = report[name].get(rule)
            if not h:
                continue
            mean = lambda key: st.fmean(v[key] for v in h["per_repo"].values())
            lines.append(f"| `{rule}` | {len(h['per_repo'])} | {mean('spend'):.2f}x | {mean('pass'):+.2f} | "
                         f"{mean('random'):+.2f} | {mean('remap_assigned'):+.2f} | {mean(full):+.2f} | "
                         f"{fmt(h['pass_minus_random'])} | {fmt(h['pass_minus_remap_assigned'])} |")
        lines.append("")
    if "h3" in report:
        lines += ["H3, coverage-lost labels reached at 0.1x of a run:", "",
                  "| Rule | Repositories | Rule | Random order | Difference |", "| --- | ---: | ---: | ---: | --- |"]
        for rule, h in report["h3"].items():
            lines.append(f"| `{rule}` | {len(h['per_repo'])} | "
                         f"{st.fmean(v['rule'] for v in h['per_repo'].values()):+.2f} | "
                         f"{st.fmean(v['random'] for v in h['per_repo'].values()):+.2f} | {fmt(h['difference'])} |")
        lines.append("")
    lines += ["One run against the run with the pass (means over replicates, then repositories):", "",
              "| Rule | Recall | With the pass | Precision | With the pass | Added false positives per added true "
              "positive | Cost of the pass | Lowest and highest cell | Reduce-only control, recall change |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for rule, d in report["descriptive"].items():
        mean = lambda key: st.fmean(v[key] for v in d["per_repo"].values())
        replay = [v["replay_recall_change"] for v in d["per_repo"].values() if v["replay_recall_change"] is not None]
        lines.append(f"| `{rule}` | {mean('recall'):.3f} | {mean('pass_recall'):.3f} | {mean('precision'):.3f} | "
                     f"{mean('pass_precision'):.3f} | {d['added_fp_per_tp'] if d['added_fp_per_tp'] is not None else '–'} "
                     f"| {mean('ratio'):.2f}x | {d['ratio_range'][0]:.2f}x to {d['ratio_range'][1]:.2f}x | "
                     + (f"{st.fmean(replay):+.4f}" if replay else "–") + " |")
    lines += ["", "Per repository: the unassigned pool the pass ranks (files, mean over replicates), then for each rule "
              "the files the pass read and H1's three gains (pass over A / second run over A / pass on top of A and "
              "B):", ""]
    repos = sorted({repo for rule in report["rules"] for repo in report["h1"][rule]["per_repo"]})
    lines += ["| Repository | Unassigned files | " + " | ".join(f"`{r}`: files read | `{r}`: gains"
                                                              for r in report["rules"]) + " |",
              "| --- | ---: | " + " | ".join("---: | ---" for _ in report["rules"]) + " |"]
    for repo in repos:
        cells, pool = [], "–"
        for rule in report["rules"]:
            v = report["h1"][rule]["per_repo"].get(repo)
            d = report["descriptive"].get(rule, {}).get("per_repo", {}).get(repo, {})
            pool = f"{d['pool_files']:,.0f}" if d else pool
            cells.append(f"{d['files_run']:,.0f}" if d.get("files_run") is not None else "–")
            cells.append(f"{v['pass']:+.1f} / {v['second']:+.1f} / {v['on_top']:+.1f}" if v else "–")
        lines.append(f"| {repo} | {pool} | " + " | ".join(cells) + " |")
    for title, key in (("Replicates without a report", "replicates_without_report"),
                       ("Pass cells missing", "pass_cells_missing")):
        if report[key]:
            lines += ["", f"{title}: " + "; ".join(" ".join(map(str, item)) for item in report[key]) + "."]
    return "\n".join(lines) + "\n"


def relative(path, root):
    """A path as recorded by a runner, made relative to the directory it ran in when it lies inside it."""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


def collect(args):
    """Copy records out of the work directories and build the ledgers the analysis reads. Paths inside the records
    are made relative to the work directory, so the copies name no local directory."""
    out = args.out
    (out / "records" / "mapreduce").mkdir(parents=True, exist_ok=True)
    for name in ("settings.json", "campaign.json", "summary.json", "curve.json", "missing.json"):
        if (args.work / name).exists():
            shutil.copy(args.work / name, out / name)
    ledgers = {}
    for path in sorted((args.work / "runs" / "mapreduce").glob("*/record.json")):
        rec = P.load(path)
        if rec.get("artifacts"):
            ledger = L.build(args.work / rec["artifacts"], args.work / "snapshots" / rec["repo"])
            if ledger is not None:
                ledgers[f"{rec['repo']}-{rec['repetition']}"] = ledger
            rec["artifacts"] = relative(args.work / rec["artifacts"], args.work)
        target = out / "records" / "mapreduce" / path.parent.name
        target.mkdir(exist_ok=True)
        (target / "record.json").write_text(json.dumps(rec, indent=1) + "\n")
    (out / "ledgers.json.gz").write_bytes(gzip.compress(json.dumps(ledgers, separators=(",", ":")).encode(), mtime=0))
    copied = 0
    if args.pilot:
        (out / "pilot" / "records").mkdir(parents=True, exist_ok=True)
        meta = P.load(args.pilot / "pilot.json")
        meta["agent"] = Path(meta["agent"]).name
        (out / "pilot" / "pilot.json").write_text(json.dumps(meta, indent=1) + "\n")
        for path in sorted((args.pilot / "records").glob("*.json")):
            row = P.load(path)
            if row.get("artifacts"):
                row["artifacts"] = relative(row["artifacts"], args.pilot)
            (out / "pilot" / "records" / path.name).write_text(json.dumps(row, indent=1) + "\n")
            copied += 1
    print(f"{len(ledgers)} baseline replicates with a ledger and {copied} pass cells in {out}")


def power(args):
    """Simulated error rates of H1's decision: how often it passes, for given true effects of the two rules.

    Per-repository gains are normal with the development spread; the two rules' gains correlate at `--rho`. The
    bootstrap column is the either-rule decision with percentile bootstrap intervals in place of Student's t.
    """
    rng = random.Random(SEED)
    n, sd, level = args.repositories, args.sd, 1 - ALPHA / len(RULES)
    crit, crit95 = t_quantile((1 + level) / 2, n - 1), t_quantile(1 - ALPHA / 2, n - 1)

    def draw(first, second):
        z = [rng.gauss(0, 1) for _ in range(n)]
        return ([first + sd * x for x in z],
                [second + sd * (args.rho * x + math.sqrt(1 - args.rho ** 2) * rng.gauss(0, 1)) for x in z])

    def low(values, quantile):
        return st.fmean(values) - quantile * st.stdev(values) / math.sqrt(n)

    def boot_low(values, resamples=1000):
        means = sorted(st.fmean(rng.choices(values, k=n)) for _ in range(resamples))
        return means[int((1 - level) / 2 * resamples)]

    print(f"{n} repositories, spread {sd} points, correlation {args.rho}. Share of simulated tests that pass.")
    print("| `keywords` | `smallest_first` | One rule alone, 95% t | Either rule, 97.5% t | Either rule, 97.5% bootstrap |")
    print("| ---: | ---: | ---: | ---: | ---: |")
    for first, second in ((0, 0), (0.85, 1.4), (1.3, 1.3), (1.7, 2.8), (1.7, 1.0), (1.0, 1.7)):
        alone = either = 0
        for _ in range(args.sims):
            a, b = draw(first, second)
            alone += low(a, crit95) > 0
            either += low(a, crit) > 0 or low(b, crit) > 0
        boot = 0
        for _ in range(args.sims // 10):
            a, b = draw(first, second)
            boot += boot_low(a) > 0 or boot_low(b) > 0
        print(f"| {first:+.2f} | {second:+.2f} | {alone / args.sims:.1%} | {either / args.sims:.1%} | "
              f"{boot / (args.sims // 10):.1%} |")


JAVA_DEV = ("fineract", "realvuln-openmrs-core", "realvuln-shopizer")


def estimate(args):
    """Dollars for the held-out test.

    The manifest prices Map at $0.007 per 1,000 source lines, times 1.35. This calibrates that formula on the
    development replicates (measured Map cost over the formula's figure, with source lines counted from the ledgers
    as non-test code files), adds planner and Reduce at the development Java share, and prices the pass and the
    Reduce-only control at pilot 1's measured cost ratios.
    """
    manifest = P.load(HOLDOUT)
    constants = manifest["constants"]
    ledgers = load_gz(P.SIMULATION / "ledgers.json.gz")
    ratios, shares = defaultdict(list), []
    for path in sorted((P.BASELINE / "records" / "mapreduce").glob("*/record.json")):
        rec = P.load(path)
        ledger = ledgers.get(f"{rec['repo']}-{rec['repetition']}")
        if ledger is None:
            continue
        source = sum(f["lines"] for p, f in ledger["files"].items()
                     if f["status"] in L.IN_SCOPE and S.tier(p) == 0 and not S.is_test(p))
        formula = source / 1000 * constants["usd_per_1000_lines"] * constants["cost_overhead"]
        map_cost = sum(s["cost_usd"] for s in ledger["shards"])
        java = rec["repo"] in JAVA_DEV
        ratios[java].append(map_cost / formula)
        if java:
            shares.append((rec["usage"]["cost_usd"] - map_cost) / map_cost)
    overhead = st.fmean(shares)
    pilot = [P.load(p) for p in sorted((P.PILOT1 / "records").glob("*.json"))]
    pass_ratio = st.fmean(r["usage"]["cost_usd"] / r["baseline_cost_usd"] for r in pilot if r["arm"] in RULES)
    replay_ratio = st.fmean(r["usage"]["cost_usd"] / r["baseline_cost_usd"] for r in pilot if r["arm"] == "replay")
    est = manifest["estimated_map_cost_usd"]
    other = (est["medium"] + est["small"]) * st.geometric_mean(ratios[False])
    extra = len(RULES) * pass_ratio + replay_ratio

    def total(java_ratio):
        baseline = args.replicates * (est["large"] * java_ratio + other) * (1 + overhead)
        return baseline, baseline * extra

    central = st.geometric_mean(ratios[True])
    baseline, passes = total(central)
    low, high = sum(total(min(ratios[True]))), sum(total(max(ratios[True])))
    print(f"Map, one replicate, by the manifest's formula: ${est['total_one_amr_replicate']:.2f} "
          f"(large stratum ${est['large']:.2f})")
    print(f"Measured Map over the formula on the development Java replicates: {central:.2f}x "
          f"({min(ratios[True]):.2f}x to {max(ratios[True]):.2f}x); other repositories "
          f"{st.geometric_mean(ratios[False]):.2f}x")
    print(f"Planner and Reduce on top of Map, development Java mean: +{overhead:.0%}")
    print(f"Baseline, {args.replicates} replicates: ${baseline:.0f}")
    print(f"Pass under {len(RULES)} rules at {pass_ratio:.2f}x each, and the Reduce-only control at "
          f"{replay_ratio:.2f}x: ${passes:.0f}")
    print(f"Total: ${baseline + passes:.0f}; ${low:.0f} to ${high:.0f} across the development range")
    print(f"After one replicate of every repository (about ${baseline / args.replicates:.0f}), the measured cost "
          f"replaces this estimate.")


def project(args):
    """Shards each replicate's first plan queued, and the cost they project to. A plan exists minutes after its scan
    starts, so this prices a baseline stage long before it finishes. The rate is the development Java replicates'
    Map cost per dispatched shard, with planner and Reduce added at their share there."""
    ledgers = load_gz(P.SIMULATION / "ledgers.json.gz")
    per_shard, shares = [], []
    for path in sorted((P.BASELINE / "records" / "mapreduce").glob("*/record.json")):
        rec = P.load(path)
        ledger = ledgers.get(f"{rec['repo']}-{rec['repetition']}")
        if ledger is None or rec["repo"] not in JAVA_DEV:
            continue
        costs = [s["cost_usd"] for s in ledger["shards"] if s["dispatched"]]
        per_shard.append(sum(costs) / len(costs))
        shares.append((rec["usage"]["cost_usd"] - sum(costs)) / sum(costs))
    overhead, total, planned, waiting = 1 + st.fmean(shares), 0, 0, 0
    for run in sorted(p for p in (args.work / "runs" / "mapreduce").glob("*") if p.is_dir()):
        plans = sorted(run.glob("attempt-[0-9]*/shards.json"))
        if not plans:
            waiting += 1
            print(f"{'no plan yet':>11s}  {run.name}")
            continue
        shards = len(P.load(plans[0]))
        total, planned = total + shards, planned + 1
        print(f"{shards:11,d}  {run.name}")
    low, mid, high = (total * rate * overhead for rate in (min(per_shard), st.median(per_shard), max(per_shard)))
    print(f"{total:,} shards in {planned} replicates, {waiting} without a plan yet: about ${mid:.0f} "
          f"(${low:.0f} to ${high:.0f}) at ${st.median(per_shard):.4f} of Map a shard "
          f"(${min(per_shard):.4f} to ${max(per_shard):.4f}), planner and Reduce +{overhead - 1:.0%}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    est = sub.add_parser("estimate")
    est.add_argument("--replicates", type=int, default=3)
    pro = sub.add_parser("project")
    pro.add_argument("--work", type=Path, required=True, help="the baseline campaign's work directory")
    pow_ = sub.add_parser("power")
    pow_.add_argument("--repositories", type=int, default=8)
    pow_.add_argument("--sd", type=float, default=1.3, help="per-repository spread of the gain, in recall points")
    pow_.add_argument("--rho", type=float, default=0.5, help="correlation of the two rules' gains across repositories")
    pow_.add_argument("--sims", type=int, default=40_000)
    col = sub.add_parser("collect")
    col.add_argument("--work", type=Path, required=True, help="the baseline campaign's work directory")
    col.add_argument("--pilot", type=Path, help="pilot_realvuln.py's --out")
    col.add_argument("--out", type=Path, required=True)
    ana = sub.add_parser("analyze")
    ana.add_argument("--realvuln", type=Path, required=True)
    ana.add_argument("--results", type=Path, help="a directory `collect` wrote; sets the four paths below")
    ana.add_argument("--records", type=Path, help="directory of baseline */record.json")
    ana.add_argument("--pilot", type=Path, help="directory holding the pass's records/")
    ana.add_argument("--ledgers", type=Path, help="ledgers.json.gz")
    ana.add_argument("--simulation", type=Path, help="simulate_realvuln.py's simulation.json, for H3")
    ana.add_argument("--repos", nargs="+", help="default: the manifest's large stratum")
    ana.add_argument("--rules", nargs="+", default=list(RULES))
    ana.add_argument("--shuffles", type=int, default=200)
    ana.add_argument("--out", type=Path, help="directory for analysis.json and analysis.txt")
    args = parser.parse_args()
    if args.command == "estimate":
        return estimate(args)
    if args.command == "collect":
        return collect(args)
    if args.command == "power":
        return power(args)
    if args.command == "project":
        return project(args)
    if args.results:
        args.records = args.records or args.results / "records" / "mapreduce"
        args.pilot = args.pilot or args.results / "pilot"
        args.ledgers = args.ledgers or args.results / "ledgers.json.gz"
        if not args.simulation and (args.results / "simulation.json").exists():
            args.simulation = args.results / "simulation.json"
    repos = args.repos or [r["repo"] for r in P.load(HOLDOUT)["large"]]
    records, unreported, cells, replays, missing = load_runs(args.records, args.pilot, repos, args.rules)
    report = analyze(records, unreported, cells, replays, missing, load_gz(args.ledgers), P.Matcher(args.realvuln),
                     P.load(args.simulation) if args.simulation else None, repos, args.rules, args.shuffles)
    text = render(report)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "analysis.json").write_text(json.dumps(report, indent=1) + "\n")
        (args.out / "analysis.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
