"""Recall of one MapReduce run as a function of how many of its Map shards are included.

Data: for each held-out baseline run, the `shards.json` and `map-findings.json` of its last attempt
(results/records/heldout-baseline-map.tar.gz has them, one folder for each run).
Recall after k shards is the share of the repository's labels that RealVuln's matcher credits to the Map findings of
those k shards, scored together as one report. Two orders: the run's queue order (shard-0000 first, shards sorted by
file path), and the mean over random orders. The 100% point is Map recall before Reduce.
No model calls. Output: data/shard_curve.json.

    python3 results/figures/shard_curve.py --realvuln REALVULN --runs RUNS
"""
import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "evals/realvuln"))
import realvuln as RV  # noqa: E402

POINTS = [i / 100 for i in range(0, 101, 2)]
SHUFFLES = 50


def rows(findings):
    """Map findings as report rows, in the form and order that realvuln.normalize gives a report.

    The order matters: RealVuln's matcher assigns findings to labels in report order.
    """
    out, seen = [], set()
    for item in findings:
        match = RV.CWE_PATTERN.match(str(item.get("cwe") or "").strip())
        start, end = (item.get("line_range") or [None, None])[:2]
        if not match or not item.get("file") or not isinstance(start, int):
            continue
        cwe = f"CWE-{match.group(1)}"
        if (item["file"], start, cwe) in seen:
            continue
        seen.add((item["file"], start, cwe))
        out.append({"file": item["file"], "start_line": start, "end_line": max(start, end if isinstance(end, int) else start),
                    "cwe": cwe, "title": str(item.get("title") or "")[:300]})
    out.sort(key=lambda r: (r["file"], r["start_line"], r["cwe"], r["end_line"], r["title"]))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout")
    parser.add_argument("--runs", type=Path, required=True, help="folder with one folder for each baseline run")
    args = parser.parse_args()
    scorer = RV.Scorer(RV.Benchmark(args.realvuln))
    report = Path(tempfile.mkdtemp()) / "results.json"

    def matched(repo, findings):
        report.write_text(json.dumps(RV.semgrep(rows(findings), "mapreduce")))
        return len(scorer.score(repo, report, "mapreduce")["matched_labels"])

    out = {}
    for run in sorted(p for p in args.runs.iterdir() if (p / "shards.json").exists()):
        repo = run.name.rsplit("-", 1)[0]
        shard_ids = [shard["id"] for shard in json.loads((run / "shards.json").read_text())]
        by_shard = {shard: [] for shard in shard_ids}
        for finding in json.loads((run / "map-findings.json").read_text()):
            by_shard[finding["shard_id"]].append(finding)
        truth = scorer.load_ground_truth(str(scorer.bench.ground_truth(repo)))
        labels = sum(1 for e in truth["findings"] if not scorer.is_non_scoring(e) and e["is_vulnerable"])

        def curve(order):
            points, included, i = [], [], 0
            for p in POINTS:
                k = round(p * len(order))
                while i < k:
                    included.extend(by_shard[order[i]])
                    i += 1
                points.append(matched(repo, included) / labels if included else 0.0)
            return points

        rng = random.Random(0)
        shuffled = []
        for _ in range(SHUFFLES):
            order = shard_ids[:]
            rng.shuffle(order)
            shuffled.append(curve(order))
        out[repo] = {
            "shards": len(shard_ids), "labels": labels,
            "queue": curve(shard_ids),
            "random": [sum(c[j] for c in shuffled) / SHUFFLES for j in range(len(POINTS))],
        }
        print(repo, len(shard_ids), round(out[repo]["queue"][-1], 3), flush=True)
    (HERE / "data").mkdir(exist_ok=True)
    (HERE / "data/shard_curve.json").write_text(json.dumps({"points": POINTS, "repos": out}, indent=1) + "\n")


if __name__ == "__main__":
    main()
