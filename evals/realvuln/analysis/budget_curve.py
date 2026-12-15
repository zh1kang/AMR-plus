"""Budget curve: recall against spend for any number of arms, at multiples of one baseline replicate's cost.

Offline, from finished RealVuln work directories (realvuln.py) and the RealVuln checkout. No model calls.

On each repository, B is the cost of one baseline replicate (realvuln.mean_cost_by_repo: the mean over the baseline
arm's replicates). Budgets are --multiples of B (default 0.25, 0.5, 1, 2, 3).

- Baseline arm (default `mapreduce`): at each whole multiple k, every set of k of its replicates as one combined
  report, at the set's summed cost. Fractional multiples have no baseline point.
- Pooled arms (every other arm found): at each budget, the arm's runs in repetition order while their summed cost
  fits; pooling stops before the first run that would pass the budget, and at the first missing repetition.
- Fixed arms (--fixed, default `mapreduce-fb` and `mapreduce-pp`): like the baseline, every set of k of their
  replicates, plotted at their own summed cost as a multiple of B.

A run counts with its cost and the findings it reported, so a failed plan or a missing report is an empty report.
Records without metrics (an escalation whose parent evidence is gone) are left out. Each combined report is scored
with RealVuln's parser and matcher after one label-blind merge, the same for every arm:

- `anchored` (primary): same file and related CWE, start within 10 lines of the cluster's first finding.
- `scorer` (sensitivity): RealVuln as is, on findings deduplicated by (file, start line, CWE).
- `repeats_family` (sensitivity): recall from the unmerged findings; a finding that matches a vulnerable label another
  finding already matched is a repeat, not a false positive, and the remaining false positives are clustered as in
  `anchored`. It uses the labels to tell a repeat from a false positive, so it bounds what a merge step could reach.

Two CWEs are related if they are equal or share a family in RealVuln's `config/cwe-families.json`. Each cell reports
recall, precision, F3, false positives per report and spend (dollars, and as a fraction of the budget or of B).
Cells are averaged per repository, then over the repositories where the arm has a cell.

    python3 evals/realvuln/analysis/budget_curve.py --realvuln REALVULN --work WORK [WORK ...] --out OUT
"""

import argparse
import itertools
import json
import statistics as st
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import realvuln as RV  # noqa: E402
from common import card, cluster  # noqa: E402

RULES = ("anchored", "scorer", "repeats_family")
KEYS = ("recall", "precision", "f3", "tp", "fp")
MULTIPLES = (0.25, 0.5, 1.0, 2.0, 3.0)
FIXED = ("mapreduce-fb", "mapreduce-pp")


def load(path):
    return json.loads(Path(path).read_text())


def normalized_rows(items):
    """Findings as realvuln.normalize() leaves them, without the snapshot checks; scored records already passed
    those."""
    out, seen = [], set()
    for item in items:
        match = RV.CWE_PATTERN.match(str(item.get("cwe") or "").strip())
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


def pool(runs, budget):
    """The runs, in order, whose summed cost fits the budget. Costs are recorded to a millionth of a dollar, so a sum
    that equals the budget up to float rounding fits."""
    cost, taken = 0.0, []
    for run in runs:
        if cost + run["usage"]["cost_usd"] > budget + 1e-9:
            break
        cost += run["usage"]["cost_usd"]
        taken.append(run)
    return taken, cost


def contiguous(runs):
    """Runs 1, 2, ... in repetition order up to the first missing repetition, so a later run never stands in for a
    missing one."""
    by_rep = {run["repetition"]: run for run in runs}
    out = []
    while len(out) + 1 in by_rep:
        out.append(by_rep[len(out) + 1])
    return out


def arm_cells(runs, kind, base, multiples, evaluate):
    """Cells of one arm on one repository, {multiple: [cell]}. `base` is B, `evaluate` scores a list of runs as one
    combined report under every rule."""
    cells = {}
    lower_bound = lambda chosen: any(run["usage"].get("accounting") != "complete" for run in chosen)
    if kind == "pooled":
        runs = contiguous(runs)
        total = sum(run["usage"]["cost_usd"] for run in runs)
        for multiple in multiples:
            budget = multiple * base
            taken, spent = pool(runs, budget)
            cells[multiple] = [{"budget_usd": round(budget, 6), "runs": len(taken), "spent_usd": round(spent, 6),
                                "spend_fraction": spent / budget if budget else 0.0,
                                "out_of_runs": len(taken) == len(runs) and total < 0.9 * budget,
                                "cost_is_lower_bound": lower_bound(taken), "scores": evaluate(taken)}]
        return cells
    whole = sorted({int(m) for m in multiples if m == int(m) and m >= 1})
    top = max(whole) if kind == "baseline" else max(multiples)
    for k in range(1, len(runs) + 1):
        if (kind == "baseline" and k not in whole) or k > top:
            continue
        for combo in itertools.combinations(sorted(runs, key=lambda run: run["repetition"]), k):
            spent = sum(run["usage"]["cost_usd"] for run in combo)
            cells.setdefault(float(k), []).append({
                "replicates": [run["repetition"] for run in combo], "spent_usd": round(spent, 6),
                "spend_fraction": spent / base if base else 0.0, "cost_is_lower_bound": lower_bound(combo),
                "scores": evaluate(combo)})
    return cells


def summarize(cells):
    """{arm: {multiple: summary}}: per repository the mean over its cells, then the mean over repositories."""
    out = {}
    for arm, by_repo in cells.items():
        multiples = sorted({m for repo_cells in by_repo.values() for m in repo_cells})
        for multiple in multiples:
            per_repo = {repo: repo_cells[multiple] for repo, repo_cells in by_repo.items() if multiple in repo_cells}
            means = {repo: {rule: {key: st.mean(c["scores"][rule][key] for c in rows) for key in KEYS}
                            for rule in RULES} for repo, rows in per_repo.items()}
            out.setdefault(arm, {})[str(multiple)] = {
                "repositories": len(per_repo),
                **{rule: {key: st.mean(means[repo][rule][key] for repo in per_repo) for key in KEYS} for rule in RULES},
                "spend_fraction": st.mean(st.mean(c["spend_fraction"] for c in rows) for rows in per_repo.values()),
                "spent_usd": st.mean(st.mean(c["spent_usd"] for c in rows) for rows in per_repo.values()),
                "out_of_runs": sum(any(c.get("out_of_runs") for c in rows) for rows in per_repo.values()),
                "cost_is_lower_bound": sum(any(c["cost_is_lower_bound"] for c in rows) for rows in per_repo.values())}
    return out


def semgrep_rows(path):
    """Findings of a Semgrep-format file (realvuln.semgrep) as rows."""
    return [{"file": r["path"], "start_line": r["start"]["line"], "end_line": r["end"]["line"],
             "cwe": r["extra"]["metadata"]["cwe"][0], "title": r["extra"]["message"]}
            for r in load(path)["results"]]


def results_rows(record_dir):
    """The validated findings a record was scored on (its results.json, written by realvuln.py score)."""
    path = Path(record_dir) / "results.json"
    if not path.exists():
        raise SystemExit(f"{record_dir} has no results.json; run realvuln.py score on its work directory")
    return semgrep_rows(path)


def load_records(works):
    """{(repo, arm): [record]} over the work directories, each record with its scored rows under `_rows`."""
    records, seen = {}, {}
    for work in works:
        for path in sorted(Path(work).glob("runs/*/*/record.json")):
            record = load(path)
            if not RV.is_measured(record):
                continue
            key = (record["repo"], record["arm"], record["repetition"])
            if key in seen:
                raise SystemExit(f"{key} is in both {seen[key]} and {path}")
            seen[key] = path
            record["_rows"] = results_rows(path.parent)
            records.setdefault((record["repo"], record["arm"]), []).append(record)
    return records


class Evaluator:
    def __init__(self, realvuln):
        self.scorer = RV.Scorer(RV.Benchmark(realvuln))
        from scorer.matcher import _finding_matches_gt
        self.hits = _finding_matches_gt
        self.families = [set(f["cwes"]) for f in self.scorer.families["families"].values()]
        self.path = Path(tempfile.mkdtemp()) / "results.json"

    def related(self, a, b):
        return a == b or any(a in family and b in family for family in self.families)

    def match(self, rows, truth):
        self.path.write_text(json.dumps(RV.semgrep(rows, "pooled")))
        return self.scorer.match(self.scorer.get_parser("pooled").parse(str(self.path)), truth)

    def truth(self, repo):
        """The repository's ground truth and its scoring vulnerable labels."""
        truth = self.scorer.load_ground_truth(str(self.scorer.bench.ground_truth(repo)))
        return truth, [e for e in truth["findings"] if not self.scorer.is_non_scoring(e) and e["is_vulnerable"]]

    def scored(self, rows, truth, vulnerable):
        results = self.match(rows, truth)
        return card(sum(r.classification == "TP" for r in results), sum(r.classification == "FP" for r in results),
                    len(vulnerable))

    def merged(self, rows, same):
        """`rows` after the anchored merge, with `same` deciding which CWEs may merge."""
        by_key = {(r["file"], r["start_line"], r["cwe"]): r for r in rows}
        return [by_key[a] for a in cluster(by_key, same)]

    def evaluate(self, repo, runs):
        rows = normalized_rows([row for run in runs for row in run["_rows"]])
        truth, vulnerable = self.truth(repo)
        out = {"scorer": self.scored(rows, truth, vulnerable),
               "anchored": self.scored(self.merged(rows, self.related), truth, vulnerable)}
        results = self.match(rows, truth)
        tp = sum(r.classification == "TP" for r in results)
        traps = sum(r.classification == "FP" and r.ground_truth_id is not None for r in results)
        loose = [r.scanner_finding for r in results if r.classification == "FP" and r.ground_truth_id is None]
        false = [(f.file, f.line or 0, f.cwe) for f in loose if not any(self.hits(f, e) for e in vulnerable)]
        out["repeats_family"] = card(tp, traps + len(cluster(false, self.related)), len(vulnerable))
        return out


def curve(records, baseline, fixed, multiples, evaluate):
    """Every arm's cells and their summary. Repositories without a baseline replicate have no budget and are left
    out."""
    base = RV.mean_cost_by_repo(r for (repo, arm), runs in records.items() if arm == baseline for r in runs)
    cells = {}
    for (repo, arm), runs in sorted(records.items()):
        if repo not in base:
            continue
        kind = "baseline" if arm == baseline else "fixed" if arm in fixed else "pooled"
        cells.setdefault(arm, {})[repo] = {
            str(m): c for m, c in arm_cells(runs, kind, base[repo], multiples,
                                            lambda chosen, repo=repo: evaluate(repo, chosen)).items()}
    kinds = {arm: "baseline" if arm == baseline else "fixed" if arm in fixed else "pooled" for arm in cells}
    return {"baseline_arm": baseline, "multiples": list(multiples), "kinds": kinds,
            "baseline_cost_usd": {repo: round(cost, 6) for repo, cost in sorted(base.items())},
            "summary": summarize(cells), "cells": cells}


def render(report):
    lines = [f"Budget B: one {report['baseline_arm']} replicate's cost per repository "
             f"({len(report['baseline_cost_usd'])} repositories). Rule anchored; recall, F3, precision and false "
             "positives per report are means over repositories. Spend is the share of the budget used (pooled arms) or "
             "the cost as a multiple of B (baseline and fixed arms). n: repositories; short: repositories where a "
             "pooled arm ran out of runs below 90% of the budget; lb: repositories with a lower-bound cost.", ""]
    header = f"{'arm':22} {'kind':8} {'x':>5} {'n':>3} {'recall':>6} {'f3':>6} {'prec':>6} {'fp':>6} {'spend':>6} " \
             f"{'short':>5} {'lb':>3} | recall (scorer, repeats_family)"
    lines.append(header)
    for arm, by_multiple in sorted(report["summary"].items()):
        for multiple, s in sorted(by_multiple.items(), key=lambda item: float(item[0])):
            a = s["anchored"]
            lines.append(f"{arm:22} {report['kinds'][arm]:8} {float(multiple):5.2f} {s['repositories']:3d} "
                         f"{a['recall']:6.3f} {a['f3']:6.3f} {a['precision']:6.3f} {a['fp']:6.1f} "
                         f"{s['spend_fraction']:6.2f} {s['out_of_runs']:5d} {s['cost_is_lower_bound']:3d} | "
                         f"{s['scorer']['recall']:.3f} {s['repeats_family']['recall']:.3f}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout the runs were scored with")
    parser.add_argument("--work", type=Path, nargs="+", required=True, help="realvuln.py work directories")
    parser.add_argument("--baseline", default="mapreduce", help="arm whose replicate cost is B")
    parser.add_argument("--fixed", nargs="*", default=list(FIXED), help="arms plotted at their own cost")
    parser.add_argument("--arms", nargs="+", help="only these arms (the baseline is always kept)")
    parser.add_argument("--multiples", type=float, nargs="+", default=list(MULTIPLES))
    parser.add_argument("--out", type=Path, help="directory for budget_curve.json and table.txt")
    args = parser.parse_args()

    evaluator = Evaluator(args.realvuln)
    records = load_records(args.work)
    if args.arms:
        records = {key: runs for key, runs in records.items() if key[1] in {*args.arms, args.baseline}}
    report = curve(records, args.baseline, set(args.fixed), sorted(args.multiples), evaluator.evaluate)
    text = render(report)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "budget_curve.json").write_text(json.dumps(report, indent=1) + "\n")
        (args.out / "table.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
