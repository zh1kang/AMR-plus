"""How much better ranking could do: reachable recall points of each rule over the second pass's pool, by budget.

Development-set analysis only, like analyze_found.py. The pool is the unassigned, non-test files of the 22 planned
frozen-baseline replicates; a label is reachable when the first pass lost it to coverage and the pass reads its file.
Points are percentages of each repository's labels, mean over replicates, then over repositories. Everything comes
from committed results. RealVuln's ground truth adds each label's acceptable locations; without it, only the label's
main file counts.

    python3 evals/ledger/rank_ceiling.py [--realvuln REALVULN]
"""

import argparse
import gzip
import json
import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analyze_found as A  # noqa: E402
import simulate_realvuln as S  # noqa: E402

RULES = ["random", "smallest_first", "keywords", "folder_size"]
BUDGETS = [0.1, 0.25]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, help="RealVuln checkout, for acceptable label locations")
    parser.add_argument("--shuffles", type=int, default=100)
    args = parser.parse_args()

    ledgers = json.loads(gzip.decompress((A.SIMULATION / "ledgers.json.gz").read_bytes()))
    runs = {(r["repo"], r["rep"]): r for r in A.load(A.SIMULATION / "simulation.json")["runs"]}
    stages = {(r["repo"], r["rep"], r["label"]): r for r in A.load(A.BASELINE / "miss" / "miss-breakdown.json")}
    label_files = {(r["repo"], r["label"]): {r["file"]} for r in stages.values()}
    if args.realvuln:
        for repo in {repo for repo, _ in runs}:
            for f in A.load(args.realvuln / "ground-truth" / repo / "ground-truth.json")["findings"]:
                if (repo, f["id"]) in label_files:
                    label_files[(repo, f["id"])] |= {a.get("file") for a in f.get("acceptable_locations", [])}

    points = defaultdict(lambda: defaultdict(list))  # (rule, budget) -> repo -> points per replicate
    for key, ledger in sorted(ledgers.items()):
        repo, rep = key.rsplit("-", 1)
        run = runs[(repo, int(rep))]
        files = ledger["files"]
        pool = [p for p, f in files.items() if f["status"] == "no_match" and not S.is_test(p)]
        lost = A.lost_labels(stages, repo, int(rep))

        def reach(chosen):
            chosen = set(chosen)
            return 100 * sum(bool(label_files[(repo, lab)] & chosen) for lab in lost) / run["labels"]

        points[("pool", None)][repo].append(reach(pool))
        keys = S.rules(ledger)
        rng = random.Random(key)
        for budget in BUDGETS:
            cap = budget * run["cost_usd"]
            for rule in RULES[1:]:
                points[(rule, budget)][repo].append(
                    reach(S.spend(sorted(pool, key=keys[rule]), files, run["per_line_usd"], cap)[0]))
            shuffles = []
            for _ in range(args.shuffles):
                order = pool[:]
                rng.shuffle(order)
                shuffles.append(reach(S.spend(order, files, run["per_line_usd"], cap)[0]))
            points[("random", budget)][repo].append(st.mean(shuffles))

    def mean(cell):
        return st.mean(st.mean(v) for v in cell.values())

    locations = "main and acceptable label locations" if args.realvuln else "main label file only"
    print(f"Reachable recall points over the unassigned, non-test pool ({len(ledgers)} replicates, {locations}).")
    print(f"Whole pool: {mean(points[('pool', None)]):.1f}\n")
    print("| Rule | " + " | ".join(f"Budget {b}x" for b in BUDGETS) + " |")
    print("| --- | " + " | ".join("---:" for _ in BUDGETS) + " |")
    for rule in RULES:
        print(f"| {rule} | " + " | ".join(f"{mean(points[(rule, b)]):.1f}" for b in BUDGETS) + " |")


if __name__ == "__main__":
    main()
