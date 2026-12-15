"""Ablations of the feedback round on the 16 held-out repositories, from the saved run rows.

Reads `reduce_runs.jsonl`, `merge_without_model.json` and `ledger_runs.jsonl` of --rows and writes `table.md` to --out.
Repeated runs are averaged in each repository first, and a paired bootstrap over repositories gives the interval.

    python3 evals/realvuln/analysis/feedback_ablations.py --rows results/feedback-ablations --out OUT
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from common import bootstrap, won_tied_lost

REPOSITORIES = 16


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def mean(values):
    values = list(values)
    return sum(values) / len(values)


def per_repository(rows, key):
    """Mean of `key` over the runs of each repository. Every repository needs the same number of valid runs."""
    groups = defaultdict(list)
    for row in rows:
        if not row["valid"]:
            raise SystemExit(f"invalid run: {row['repo']} repetition {row['repetition']}")
        groups[row["repo"]].append(row[key])
    if len(groups) != REPOSITORIES or len({len(values) for values in groups.values()}) != 1:
        raise SystemExit(f"expected the same number of runs on each of {REPOSITORIES} repositories for {key}")
    return {repo: mean(values) for repo, values in groups.items()}


def difference(without, with_):
    """The table cells of a difference of two per-repository recalls, in points."""
    diffs = [100 * (with_[repo] - without[repo]) for repo in sorted(without)]
    low, high = bootstrap(diffs)
    return f"{mean(diffs):+.2f} [{low:.2f}, {high:.2f}]", "/".join(map(str, won_tied_lost(diffs)))


def run_row(name, without, with_, prefix):
    recall = [per_repository(rows, f"{prefix}_anchored_recall") for rows in (without, with_)]
    direct = [per_repository(rows, f"{prefix}_scorer_recall") for rows in (without, with_)]
    unmatched = [mean(per_repository(rows, f"{prefix}_anchored_fp").values()) for rows in (without, with_)]
    return table_row(name, len(without) // REPOSITORIES, recall, direct, unmatched[1] - unmatched[0])


def table_row(name, runs, recall, direct, unmatched):
    change, split = difference(*recall)
    cells = [name, str(runs), *(f"{100 * mean(r.values()):.2f}" for r in recall), change, split,
             difference(*direct)[0], f"{unmatched:+.1f}"]
    return "| " + " | ".join(cells) + " |"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rows", type=Path, required=True, help="directory with the saved run rows")
    parser.add_argument("--out", type=Path, required=True, help="directory for table.md")
    args = parser.parse_args()
    reduce_runs = load(args.rows / "reduce_runs.jsonl")
    ledger_runs = load(args.rows / "ledger_runs.jsonl")
    merge = json.loads((args.rows / "merge_without_model.json").read_text())

    def repeats(**want):
        rows = [row for row in reduce_runs if all(row[key] == value for key, value in want.items())]
        return [[row for row in rows if row["condition"] == condition] for condition in ("first", "second")]

    lines = [
        "| Comparison | Runs per condition | Recall without | Recall with | Difference (95% interval) | Won/tied/lost "
        "| Difference, direct scoring | Unmatched per report |",
        "| --- | ---: | ---: | ---: | --- | --- | --- | ---: |",
        run_row("Follow-up candidates, model Reduce", *repeats(arm="C"), "scores"),
        run_row("- first batch", *repeats(arm="C", batch=1), "scores"),
        run_row("- second batch", *repeats(arm="C", batch=2), "scores"),
        run_row("Follow-up candidates, Reduce prompt that only merges duplicates", *repeats(arm="P"), "scores"),
        table_row("Follow-up candidates, merge without a model", 1,
                  *([merge[c][rule]["recall"] for c in ("first", "second")] for rule in ("anchored", "scorer")),
                  (merge["second"]["anchored"]["unmatched_findings"] - merge["first"]["anchored"]["unmatched_findings"])
                  / REPOSITORIES),
    ]
    arms = [[row for row in ledger_runs if row["arm"] == arm] for arm in ("no_ledger", "ledger")]
    lines.append(run_row("Ledger, complete round", *arms, "final"))
    unread = [mean(per_repository(rows, "investigations_start_files_never_read_by_the_first_pass").values())
              for rows in arms]
    lines += ["", f"Start files per round that the first pass never read: {unread[1]:.1f} with the ledger, "
                  f"{unread[0]:.1f} without it."]
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "table.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
