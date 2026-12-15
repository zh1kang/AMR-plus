"""Write `runs.jsonl`, one line for each kept run, and `first_run.md`, the comparison with one run per arm, to --out.

Reads repriced work directories (see reprice.py). `runs.jsonl` has the arm, repository, repetition, status, the reason
a run did not complete, the recorded and the billed cost, and the scores. The first-run table takes repetition 1 of
each arm on each repository, with a paired bootstrap over repositories against the baseline. Work directories named
by --exclude-from-first-run (for example a second baseline replicate in its own work directory) go only to
`runs.jsonl`.

    python3 evals/realvuln/analysis/run_list.py --out OUT [--exclude-from-first-run NAME] WORK [WORK ...]
"""

import argparse
import json
from pathlib import Path

from common import ARM_LABELS, bootstrap, ordered, won_tied_lost


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, nargs="+", help="repriced work directories")
    parser.add_argument("--out", type=Path, required=True, help="directory for runs.jsonl and first_run.md")
    parser.add_argument("--exclude-from-first-run", action="append", default=[], metavar="NAME",
                        help="name of a work directory whose runs stay out of the first-run table; repeat per name")
    args = parser.parse_args()
    rows = []
    for work in args.work:
        for path in sorted(Path(work).glob("runs/*/*/record.json")):
            record = json.loads(path.read_text())
            if not record.get("scores"):
                continue
            score = record["scores"].get("final", record["scores"])
            usage = record["usage"]
            outcomes = [a.get("outcome") for a in record.get("attempts", []) if a.get("outcome")]
            rows.append({"work": Path(work).name, "arm": record["arm"], "repo": record["repo"],
                         "repetition": record["repetition"], "status": record["status"],
                         "reason": record.get("exit_status") or record.get("outcome") or (outcomes[-1] if outcomes else None),
                         "seconds": record.get("seconds"), "cost_usd_recorded": usage.get("cost_usd_recorded", usage.get("cost_usd")),
                         "cost_usd": usage.get("cost_usd"), "accounting": usage.get("accounting"),
                         "tp": score["tp"], "fp": score["fp"], "fn": score["fn"], "recall": score["recall"],
                         "f3": score["f3"], "precision": score["precision"]})
    args.out.mkdir(parents=True, exist_ok=True)
    with open(args.out / "runs.jsonl", "w") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")

    first = {}
    for row in rows:
        if row["repetition"] == 1 and row["work"] not in args.exclude_from_first_run:
            first.setdefault(row["arm"], {})[row["repo"]] = row
    repos = sorted(first["mapreduce"])
    base = first["mapreduce"]
    base_cost = sum(base[repo]["cost_usd"] for repo in repos)
    lines = ["| Arm | Mean recall | Mean F3 | Precision | False positives per report | Total cost | Cost against baseline | "
             "Recall difference (95% interval) | Repositories won / tied / lost |", "|---|---|---|---|---|---|---|---|---|"]
    for arm in ordered(first):
        got = first[arm]
        missing = sorted(set(repos) - set(got))
        if missing:
            raise SystemExit(f"{arm} has no first run on {missing}")
        n = len(repos)
        tp = sum(got[r]["tp"] for r in repos)
        fp = sum(got[r]["fp"] for r in repos)
        cost = sum(got[r]["cost_usd"] for r in repos)
        diffs = [got[r]["recall"] - base[r]["recall"] for r in repos]
        cell = "-"
        wtl = "-"
        if arm != "mapreduce":
            low, high = bootstrap(diffs)
            cell = f"{sum(diffs) / n:+.3f} ({low:+.3f}, {high:+.3f})"
            wtl = " / ".join(str(count) for count in won_tied_lost(diffs))
        lines.append(f"| {ARM_LABELS.get(arm, arm)} | {sum(got[r]['recall'] for r in repos) / n:.3f} | "
                     f"{sum(got[r]['f3'] for r in repos) / n:.3f} | {tp / (tp + fp) if tp + fp else 0:.2f} | "
                     f"{fp / n:.1f} | ${cost:.2f} | {cost / base_cost:.2f}x | {cell} | {wtl} |")
    (args.out / "first_run.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"runs.jsonl: {len(rows)} runs")


if __name__ == "__main__":
    main()
