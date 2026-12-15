"""Equal-spend comparison on the RealVuln held-out repositories, from the budget curve.

Reads the `budget_curve.json` of budget_curve.py and writes `equal_spend.json` and `table.md` to --out.
On each repository the budget B is the cost of one baseline run. A pooled arm's value at a multiple x is the score of
its runs, in repetition order, whose summed cost fits x times B, merged into one report (rule `anchored`).
Repositories are the statistical unit: a paired bootstrap over repositories gives the interval of the difference of
mean recall and mean F3 against the baseline at 1x, with repositories won, tied and lost.
A repository where an arm has no cell is reported, never silently dropped.

Mean spend is the mean over repositories of the share of the budget used; total cost is in dollars. "Short" counts the repositories where a pool used less than 90% of its budget.

    python3 evals/realvuln/analysis/equal_spend.py --curve CURVE/budget_curve.json --out OUT
"""

import argparse
import json
from pathlib import Path

from common import ARM_LABELS, bootstrap, ordered, won_tied_lost

RULE = "anchored"


def cell(cells, arm, repo, multiple):
    """The arm's cell on one repository at one multiple. The baseline and the fixed arms have one replicate here, so
    their single cell is the value; more than one would need a rule for the choice, and that is an error."""
    found = cells.get(arm, {}).get(repo, {}).get(multiple) or []
    if len(found) > 1:
        raise SystemExit(f"{arm} has {len(found)} cells on {repo} at {multiple}; this script expects one")
    return found[0] if found else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--curve", type=Path, required=True, help="budget_curve.json of budget_curve.py")
    parser.add_argument("--out", type=Path, required=True, help="directory for equal_spend.json and table.md")
    args = parser.parse_args()
    curve = json.loads(args.curve.read_text())
    cells, kinds = curve["cells"], curve["kinds"]
    repos = sorted(curve["baseline_cost_usd"])
    multiples = [str(float(m)) for m in curve["multiples"]]
    base = {repo: cell(cells, curve["baseline_arm"], repo, "1.0") for repo in repos}
    out = {"rule": RULE, "repositories": repos, "budget_usd": sum(curve["baseline_cost_usd"].values()), "arms": {}}
    for arm in ordered(cells):
        rows = {}
        for multiple in multiples:
            got = {repo: cell(cells, arm, repo, multiple) for repo in repos}
            present = {repo: c for repo, c in got.items() if c}
            if not present:
                continue
            n = len(present)
            score = lambda c: c["scores"][RULE]
            row = {"repositories": n, "missing": sorted(set(repos) - set(present)),
                   "mean_recall": sum(score(c)["recall"] for c in present.values()) / n,
                   "mean_f3": sum(score(c)["f3"] for c in present.values()) / n,
                   "mean_precision": sum(score(c)["precision"] for c in present.values()) / n,
                   "tp": sum(score(c)["tp"] for c in present.values()),
                   "fp": sum(score(c)["fp"] for c in present.values()),
                   "runs": sum(c.get("runs", 1) for c in present.values()),
                   "spent_usd": sum(c["spent_usd"] for c in present.values()),
                   "short": sum(bool(c.get("out_of_runs")) for c in present.values()),
                   "lower_bound_cost": sum(bool(c.get("cost_is_lower_bound")) for c in present.values())}
            row["mean_spend"] = sum(c["spend_fraction"] for c in present.values()) / n
            row["total_spend"] = row["spent_usd"] / sum(curve["baseline_cost_usd"][repo] for repo in present)
            if arm != curve["baseline_arm"] and multiple == "1.0" and n == len(repos):
                for key in ("recall", "f3"):
                    diffs = [score(present[repo])[key] - score(base[repo])[key] for repo in repos]
                    low, high = bootstrap(diffs)
                    row[f"{key}_difference"] = {"mean": sum(diffs) / n, "low": low, "high": high}
                row["won_tied_lost"] = won_tied_lost(
                    [score(present[repo])["recall"] - score(base[repo])["recall"] for repo in repos])
            rows[multiple] = row
        out["arms"][arm] = {"kind": kinds.get(arm), "label": ARM_LABELS.get(arm, arm), "at": rows}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "equal_spend.json").write_text(json.dumps(out, indent=1) + "\n")

    lines = ["| Arm | Budget | Runs | Mean recall | Mean F3 | Precision | Matched labels | False positives per report | "
             "Budget used | Total cost | Repositories short of runs |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, data in out["arms"].items():
        for multiple, row in data["at"].items():
            lines.append(f"| {data['label']} | {multiple}x | {row['runs']} | {row['mean_recall']:.3f} | "
                         f"{row['mean_f3']:.3f} | {row['mean_precision']:.2f} | {row['tp']} | "
                         f"{row['fp'] / row['repositories']:.1f} | {row['mean_spend']:.0%} | "
                         f"${row['spent_usd']:.2f} | {row['short']} |")
    lines += ["", "| Arm at 1x | Recall difference (95% interval) | F3 difference (95% interval) | "
              "Repositories won / tied / lost on recall |", "|---|---|---|---|"]
    for arm, data in out["arms"].items():
        row = data["at"].get("1.0", {})
        if "recall_difference" in row:
            r, f, w = row["recall_difference"], row["f3_difference"], row["won_tied_lost"]
            lines.append(f"| {data['label']} | {r['mean']:+.3f} ({r['low']:+.3f}, {r['high']:+.3f}) | "
                         f"{f['mean']:+.3f} ({f['low']:+.3f}, {f['high']:+.3f}) | {w[0]} / {w[1]} / {w[2]} |")
    (args.out / "table.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
