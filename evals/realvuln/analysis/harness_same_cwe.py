"""Harness pools at 1x the baseline budget under two merge rules: `anchored` (related CWE family, as in the budget
curve) and `same_cwe` (the CWE must be equal, as in the deterministic Reduce). Both merge findings in one file whose
start lines are within 10 lines. Writes one JSON line per (arm, repository) to --out/harness_same_cwe.jsonl.

    python3 evals/realvuln/analysis/harness_same_cwe.py --realvuln REALVULN --work BASELINE POOLED --out OUT
"""

import argparse
import json
from pathlib import Path

import budget_curve as BC


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout the runs were scored with")
    parser.add_argument("--work", type=Path, nargs="+", required=True,
                        help="repriced work directories with the baseline and the pooled arms")
    parser.add_argument("--baseline", default="mapreduce", help="arm whose replicate cost is the budget")
    parser.add_argument("--out", type=Path, required=True, help="directory for harness_same_cwe.jsonl")
    args = parser.parse_args()

    records = BC.load_records(args.work)
    base = BC.RV.mean_cost_by_repo(r for (repo, arm), runs in records.items() if arm == args.baseline for r in runs)
    evaluator = BC.Evaluator(args.realvuln)
    args.out.mkdir(parents=True, exist_ok=True)
    with open(args.out / "harness_same_cwe.jsonl", "w") as out:
        for (repo, arm), runs in sorted(records.items()):
            if arm == args.baseline or repo not in base:
                continue
            taken, spent = BC.pool(BC.contiguous(runs), base[repo])
            rows = BC.normalized_rows([row for run in taken for row in run["_rows"]])
            truth, vulnerable = evaluator.truth(repo)
            row = {"arm": arm, "repo": repo, "runs": len(taken), "spent": spent}
            for rule, same in (("anchored", evaluator.related), ("same_cwe", lambda a, b: a == b)):
                row[rule] = evaluator.scored(evaluator.merged(rows, same), truth, vulnerable)
            out.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
