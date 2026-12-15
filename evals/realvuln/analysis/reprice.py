"""Reprice RealVuln run records at the prices that Sail billed, and write a mirror of the work directories.

The runs recorded DeepSeek V4.1 Flash at Sail's `balanced` tier ($0.07, $0.005 and $0.22 per million input, cached
and output tokens). Sail served every request at its default tier, `asap` ($0.09, $0.006 and $0.30), so the recorded
costs are too low and, because the arms have different token mixes, not by the same factor.

For each record this script recomputes the cost from the record's own token counts. It first checks that the same
formula at the recorded prices gives the recorded cost, and stops if it does not. A record priced by another source
(Claude Code reports its own dollars) is copied unchanged. The mirror has the rewritten record.json and a link to each
other file of the run folder, so budget_curve.py reads it like a work directory. The per-arm totals are printed as a
Markdown table.

    python3 evals/realvuln/analysis/reprice.py --out MIRROR WORK [WORK ...]
"""

import argparse
import json
import os
from pathlib import Path

from common import BILLED_PRICES, PRICE_TOLERANCE, RECORDED_PRICES, price


def tokens(usage):
    """(input, cached, output) tokens of a usage block, in either of the two record layouts."""
    if "prompt_tokens" in usage:
        cached = usage.get("cached_tokens", 0)
        return usage["prompt_tokens"] - cached, cached, usage.get("completion_tokens", 0)
    return (usage.get("input_tokens", 0) + usage.get("planner_input_tokens", 0),
            usage.get("cached_input_tokens", 0) + usage.get("planner_cached_input_tokens", 0),
            usage.get("output_tokens", 0) + usage.get("planner_output_tokens", 0))


def repriced(usage, where):
    """The usage block with `cost_usd` at the billed prices, and `cost_usd_recorded` kept beside it."""
    if usage.get("cost_source") or usage.get("cost_usd") is None:
        return usage
    parts = [usage[key] for key in ("parent", "increment") if isinstance(usage.get(key), dict)]
    if parts:
        new_parts = {key: repriced(usage[key], f"{where}:{key}") for key in ("parent", "increment")
                     if isinstance(usage.get(key), dict)}
        recorded = sum(part["cost_usd"] for part in parts)
        if abs(recorded - usage["cost_usd"]) > PRICE_TOLERANCE:
            raise SystemExit(f"{where}: parts sum to {recorded}, recorded {usage['cost_usd']}")
        return {**usage, **new_parts, "cost_usd_recorded": usage["cost_usd"],
                "cost_usd": round(sum(part["cost_usd"] for part in new_parts.values()), 6)}
    check = price(tokens(usage), RECORDED_PRICES)
    if abs(check - usage["cost_usd"]) > PRICE_TOLERANCE:
        raise SystemExit(f"{where}: tokens give {check:.6f} at the recorded prices, record has {usage['cost_usd']}")
    return {**usage, "cost_usd_recorded": usage["cost_usd"], "cost_usd": round(price(tokens(usage), BILLED_PRICES), 6)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, nargs="+", help="realvuln.py or refine_arm.py work directories, only read")
    parser.add_argument("--out", type=Path, required=True, help="new directory for the repriced mirror")
    args = parser.parse_args()
    out, works = args.out, args.work
    totals = {}
    for work in works:
        for record_path in sorted(work.glob("runs/*/*/record.json")):
            record = json.loads(record_path.read_text())
            run = record_path.parent
            target = out / work.name / "runs" / run.parent.name / run.name
            target.mkdir(parents=True, exist_ok=True)
            before = record["usage"].get("cost_usd") or 0.0
            record["usage"] = repriced(record["usage"], str(record_path))
            (target / "record.json").write_text(json.dumps(record) + "\n")
            for other in run.iterdir():
                link = target / other.name
                if other.name != "record.json" and other.is_file() and not link.exists():
                    os.symlink(other.resolve(), link)
            row = totals.setdefault(record["arm"], [0, 0.0, 0.0])
            row[0] += 1
            row[1] += before
            row[2] += record["usage"].get("cost_usd") or 0.0
    print("| Arm | Runs | Recorded cost | Billed cost | Ratio |\n|---|---|---|---|---|")
    for arm, (runs, before, after) in sorted(totals.items()):
        print(f"| {arm} | {runs} | ${before:.2f} | ${after:.2f} | {after / before if before else 1:.3f} |")


if __name__ == "__main__":
    main()
