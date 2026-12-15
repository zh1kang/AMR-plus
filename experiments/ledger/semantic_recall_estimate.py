#!/usr/bin/env python3
"""Estimate root-cause ("semantic") recall from committed RealVuln audits.

Offline, zero model calls. Reads the frozen RealVuln baseline summary, miss
breakdown, wrong-CWE audit, and miss audit, and bounds what baseline Agentic
MapReduce recall would be under a root-cause judge: one that credits the same
bug under another CWE or at another anchor, and still rejects a different bug
in the right place.

This is an estimate from model-made audits that no person has checked. It
stands in until a judge scores the saved records directly.
"""

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_RESULTS = HERE.parent / "realvuln" / "results"

# Share of the audit's `wrong_root_cause` pairs credited as the labelled bug.
# Of the 102 notes, 3 name a different bug and about 5 are unclear, so the
# audit itself supports 0.92 to 0.97. The low end allows for audit error.
WRC_CREDIT = (0.80, 0.97)

# Miss-audit labels the auditor found reported at another anchor, with the
# replicates its rationale names. Read from gate1-miss-audit/classifications.json.
ANCHOR_CREDITED = {
    "fineract-java-0116": [2],
    "fineract-java-0127": [1, 2],
    "djangoat-038": [3],
    "dvws-node-066": [3],
    "juice-shop-058": [1],
    "realvuln-openmrs-core-java-0016": [1],
    "realvuln-shopizer-java-0006": [1, 3],
    "vc-codex-high-seeded-v3-hr-payroll-remix-001": [3],
}

# The largest repository among the cases Cognition's post lists (marten).
COGNITION_MAX_FILES = 2517


def load_json(path: Path):
    return json.loads(path.read_text())


def anchor_rate(results_root: Path, resamples: int = 10000, seed: int = 20261129):
    """Share of read-and-unflagged run-label pairs reported at another anchor.

    The miss audit sampled 32 labels, not pairs: a label counts once however
    many replicates read it. This counts pairs, and resamples labels for the
    interval.
    """
    sample = load_json(results_root / "gate1-miss-audit" / "sample.json")
    rows = []
    for item in sample["items"]:
        unflagged = {r["rep"] for r in item["replicates"] if r["stage"] == "read_not_flagged"}
        credited = unflagged & set(ANCHOR_CREDITED.get(item["label"], []))
        rows.append((len(credited), len(unflagged)))
    credited, pairs = sum(c for c, _ in rows), sum(n for _, n in rows)
    rng = random.Random(seed)
    rates = []
    for _ in range(resamples):
        draw = [rows[rng.randrange(len(rows))] for _ in rows]
        rates.append(sum(c for c, _ in draw) / max(sum(n for _, n in draw), 1))
    rates.sort()
    return credited, pairs, rates[int(0.025 * resamples)], rates[int(0.975 * resamples)]


def repo_rows(results_root: Path, low_wrc: float = WRC_CREDIT[0], high_wrc: float = WRC_CREDIT[1],
              low_sm: float = None, high_sm: float = None):
    """Compute per-repository strict and estimated semantic recall."""
    if low_sm is None or high_sm is None:
        _, _, low_sm, high_sm = anchor_rate(results_root)
    summary = load_json(results_root / "2026-11-23-frozen-baseline" / "summary.json")
    miss = load_json(results_root / "2026-11-23-frozen-baseline" / "miss" / "miss-summary.json")
    cwe = load_json(results_root / "cwe-audit" / "summary.json")

    by_repo = defaultdict(list)
    for row in summary:
        if row.get("arm") == "mapreduce":
            by_repo[row["repo"]].append(row)

    rows = []
    for repo, reps in sorted(by_repo.items(), key=lambda kv: (kv[1][0]["files"], kv[0])):
        files = reps[0]["files"]
        labels = reps[0]["labels"]
        n_all = len(reps)
        n_planned = sum(1 for r in reps if r["status"] != "plan_failed")
        ms = miss["per_repo"][repo]
        cs = cwe["per_repo"][repo]

        found = ms.get("found", 0)
        same_family = cs.get("same_family", 0)
        wrong_root_cause = cs.get("wrong_root_cause", 0)
        diff_bug = cs.get("different_bug_in_tolerance", 0)
        read_not_flagged = ms.get("read_not_flagged", 0)

        denom_all = labels * n_all
        denom_planned = labels * n_planned

        cwe_low = found + same_family + low_wrc * wrong_root_cause
        cwe_high = found + same_family + high_wrc * wrong_root_cause
        low_hits = cwe_low + low_sm * read_not_flagged
        high_hits = cwe_high + high_sm * read_not_flagged
        loc_hits = found + same_family + wrong_root_cause + diff_bug

        rows.append({
            "repo": repo,
            "files": files,
            "labels": labels,
            "reps_all": n_all,
            "reps_planned": n_planned,
            "strict_all": found / denom_all,
            "strict_planned": found / denom_planned,
            "cwe_low_all": cwe_low / denom_all,
            "cwe_high_all": cwe_high / denom_all,
            "sem_low_all": low_hits / denom_all,
            "sem_high_all": high_hits / denom_all,
            "sem_low_planned": low_hits / denom_planned,
            "sem_high_planned": high_hits / denom_planned,
            "location_planned": loc_hits / denom_planned,
        })
    return rows


def mean(rows, key):
    return sum(r[key] for r in rows) / len(rows) if rows else 0.0


def slices(rows):
    return [
        ("All 8 repos", rows),
        (f"Within Cognition's listed sizes, <={COGNITION_MAX_FILES:,} files (7 repos)",
         [r for r in rows if r["files"] <= COGNITION_MAX_FILES]),
        ("Small, <=300 files (4 repos)", [r for r in rows if r["files"] <= 300]),
        ("Large Java (shopizer/openmrs/fineract)", [
            r for r in rows if r["repo"] in ("realvuln-shopizer", "realvuln-openmrs-core", "fineract")
        ]),
    ]


def format_table(rows, anchor, wrc):
    credited, pairs, low_sm, high_sm = anchor
    lines = [
        f"Wrong-root-cause pairs credited: {wrc[0]:.0%} to {wrc[1]:.0%}",
        f"Read-and-unflagged pairs reported at another anchor: {credited}/{pairs} ({credited / pairs:.1%}), "
        f"credited at {low_sm:.1%} to {high_sm:.1%}",
        "",
        "Per repository (mean over replicates; `all` counts a failed plan as finding nothing):",
        f"{'Repository':46s} {'Files':>5s} {'Strict all':>10s} {'Strict pl':>9s} "
        f"{'CWE credit, all':>15s} {'Sem est, all':>15s} {'Sem est, pl':>15s}",
        "-" * 122,
    ]
    for r in rows:
        lines.append(
            f"{r['repo']:46s} {r['files']:5d} "
            f"{r['strict_all']:9.1%}  {r['strict_planned']:8.1%}  "
            f"{r['cwe_low_all']:6.1%} - {r['cwe_high_all']:5.1%}  "
            f"{r['sem_low_all']:6.1%} - {r['sem_high_all']:5.1%}  "
            f"{r['sem_low_planned']:6.1%} - {r['sem_high_planned']:5.1%}"
        )
    lines.extend(["", "By repository size slice:"])
    for name, subset in slices(rows):
        lines.append(
            f"  {name:58s} strict(all)={mean(subset, 'strict_all'):5.1%} "
            f"strict(pl)={mean(subset, 'strict_planned'):5.1%} | "
            f"cwe(all)={mean(subset, 'cwe_low_all'):5.1%}-{mean(subset, 'cwe_high_all'):5.1%} | "
            f"sem(all)={mean(subset, 'sem_low_all'):5.1%}-{mean(subset, 'sem_high_all'):5.1%} | "
            f"sem(pl)={mean(subset, 'sem_low_planned'):5.1%}-{mean(subset, 'sem_high_planned'):5.1%}"
        )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS,
                        help="Path to evals/realvuln/results")
    parser.add_argument("--wrc", type=float, nargs=2, default=WRC_CREDIT, metavar=("LOW", "HIGH"),
                        help="Share of wrong_root_cause pairs credited")
    parser.add_argument("--anchor", type=float, nargs=2, metavar=("LOW", "HIGH"),
                        help="Share of read-and-unflagged pairs credited (default: the miss audit's interval)")
    args = parser.parse_args()
    credited, pairs, low_sm, high_sm = anchor_rate(args.results)
    if args.anchor:
        low_sm, high_sm = args.anchor
    rows = repo_rows(args.results, args.wrc[0], args.wrc[1], low_sm, high_sm)
    print(format_table(rows, (credited, pairs, low_sm, high_sm), tuple(args.wrc)))


if __name__ == "__main__":
    main()
