"""Score the held-out planner and feedback ablations, and replay the deterministic Reduce offline.

Reads finished RealVuln run directories (`record.json` present) of the arms in ablations.json and the equal-spend
`budget_curve.json` of the harness pools, and writes `summary.json` to --out.
A run is finished when its controller wrote `record.json`, after at most 3 attempts.
Finished runs are scored as they are, also when their status is `incomplete` or `plan_failed`,
the same rule as the baseline and the harness pools.
A repository goes into a cohort only when every arm of that cohort has a finished run on it.

Pricing:
  - DeepSeek V4.1 Flash tokens were recorded at Sail's `balanced` tier and billed at Sail's `asap` tier (common.py).
    Each usage block is checked against its recorded cost before repricing.
  - Kimi-K3.1-Pro planner tokens are priced at their recorded Sail prices.

Scoring rules:
  - `llm_anchored`: the LLM Reduce output (`results.json`), merged with the budget curve's label-blind `anchored`
    rule (the rule of the comparison against the equal-spend harnesses).
  - `llm_scorer`: the LLM Reduce output scored directly by RealVuln's `scorer` rule.
  - `det_scorer`: offline replay of the deterministic Reduce (common.dedup_anchored: same file, same CWE, start line
    within 10 lines) on the Map findings, scored directly by RealVuln's `scorer` rule.
  - `det_anchored`: the deterministic Reduce output passed through the budget curve's `anchored` merge.

    python3 evals/realvuln/analysis/score_ablations.py --realvuln REALVULN --heldout HELDOUT --ablation ABLATION \
        --curve CURVE/budget_curve.json --out OUT
"""

import argparse
import json
from pathlib import Path

import budget_curve as BC
from common import (ARM_LABELS, BILLED_PRICES, HARNESS_ARMS, KIMI_PRICES_PER_MILLION, PRICE_TOLERANCE,
                    RECORDED_PRICES, bootstrap, dedup_anchored, price, won_tied_lost)

HERE = Path(__file__).resolve().parent


def planner_prices(model, prices_per_million):
    """(recorded, billed) dollars per token of a planner: Kimi at its recorded prices, DeepSeek repriced."""
    if "kimi" in (model or "").lower():
        prices = tuple(x * 1e-6 for x in (prices_per_million or KIMI_PRICES_PER_MILLION))
        return prices, prices
    return RECORDED_PRICES, BILLED_PRICES


def bill_usage(usage, where):
    """(billed, planner billed, planner recorded) of one first-pass or increment usage block."""
    if not isinstance(usage, dict) or usage.get("cost_usd") is None:
        return 0.0, 0.0, 0.0
    workers = (usage.get("input_tokens", 0), usage.get("cached_input_tokens", 0), usage.get("output_tokens", 0))
    planner = (usage.get("planner_input_tokens", 0), usage.get("planner_cached_input_tokens", 0),
               usage.get("planner_output_tokens", 0))
    recorded_prices, billed_prices = planner_prices(usage.get("planner_model"),
                                                    usage.get("planner_prices_per_million"))
    planner_recorded, planner_billed = price(planner, recorded_prices), price(planner, billed_prices)
    total = price(workers, RECORDED_PRICES) + planner_recorded
    if abs(total - float(usage["cost_usd"])) > PRICE_TOLERANCE:
        raise SystemExit(f"{where}: token check {total:.6f} != recorded {float(usage['cost_usd']):.6f}")
    return price(workers, BILLED_PRICES) + planner_billed, planner_billed, planner_recorded


def bill_record(record, where):
    """(billed, recorded, planner billed, planner recorded, cost is a lower bound) of one record."""
    usage = record["usage"]
    lower_bound = usage.get("accounting") != "complete"
    recorded = float(usage.get("cost_usd") or 0.0)
    if "parent" not in usage and "increment" not in usage:
        billed, planner_billed, planner_recorded = bill_usage(usage, where)
        return billed, recorded, planner_billed, planner_recorded, lower_bound
    billed = planner_billed = planner_recorded = 0.0
    for key in ("parent", "increment"):
        if isinstance(usage.get(key), dict):
            billed += bill_usage(usage[key], f"{where}:{key}")[0]
    if isinstance(usage.get("planner"), dict):
        planner = usage["planner"]
        tokens = (planner.get("input_tokens", 0), planner.get("cached_input_tokens", 0),
                  planner.get("output_tokens", 0))
        recorded_prices, billed_prices = planner_prices(planner.get("model"), planner.get("prices_per_million"))
        planner_recorded, planner_billed = price(tokens, recorded_prices), price(tokens, billed_prices)
        if abs(planner_recorded - float(planner.get("cost_usd") or 0.0)) > PRICE_TOLERANCE:
            raise SystemExit(f"{where}:planner token check {planner_recorded:.6f} != recorded "
                             f"{planner.get('cost_usd')}")
        billed += planner_billed
    return billed, recorded, planner_billed, planner_recorded, lower_bound


def score_work(evaluator, work_dirs):
    """Billed cost and scores of every finished record (`record.json` present) in `work_dirs`, by repository."""
    out = {}
    for work in work_dirs:
        for path in sorted(Path(work).glob("runs/*/*/record.json")):
            record = json.loads(path.read_text())
            repo = record["repo"]
            billed, recorded, planner_billed, planner_recorded, lower_bound = bill_record(record, str(path))
            map_results = path.parent / "map-results.json"
            map_rows = BC.semgrep_rows(map_results) if map_results.exists() else []
            llm = evaluator.evaluate(repo, [{"_rows": BC.results_rows(path.parent)}])
            deterministic = evaluator.evaluate(repo, [{"_rows": dedup_anchored(map_rows)}])
            out[repo] = {
                "status": record["status"],
                "billed_usd": round(billed, 6),
                "recorded_usd": round(recorded, 6),
                "planner_billed_usd": round(planner_billed, 6),
                "planner_recorded_usd": round(planner_recorded, 6),
                "lower_bound": lower_bound,
                "shards": record.get("shards"),
                "shards_complete": record.get("shards_complete"),
                "llm_anchored": llm["anchored"],
                "llm_scorer": llm["scorer"],
                "det_scorer": deterministic["scorer"],
                "det_anchored": deterministic["anchored"],
            }
    return out


def paired_diff(a_vals, b_vals):
    diffs = [a - b for a, b in zip(a_vals, b_vals)]
    low, high = bootstrap(diffs)
    return {"mean": round(sum(diffs) / len(diffs), 6), "low": round(low, 6), "high": round(high, 6),
            "won_tied_lost": won_tied_lost(diffs)}


def summarize_amr(arm_data, repos, mode):
    n = len(repos)
    return {
        "repositories": n,
        "mean_recall": round(sum(arm_data[r][mode]["recall"] for r in repos) / n, 6),
        "mean_f3": round(sum(arm_data[r][mode]["f3"] for r in repos) / n, 6),
        "mean_precision": round(sum(arm_data[r][mode]["precision"] for r in repos) / n, 6),
        "tp": sum(arm_data[r][mode]["tp"] for r in repos),
        "fp_per_report": round(sum(arm_data[r][mode]["fp"] for r in repos) / n, 3),
        "billed_usd": round(sum(arm_data[r]["billed_usd"] for r in repos), 4),
        "recorded_usd": round(sum(arm_data[r]["recorded_usd"] for r in repos), 4),
        "planner_billed_usd": round(sum(arm_data[r]["planner_billed_usd"] for r in repos), 4),
        "lower_bound_repos": sum(bool(arm_data[r]["lower_bound"]) for r in repos),
        "plan_failed_repos": sum(arm_data[r]["status"] == "plan_failed" for r in repos),
    }


def summarize_harness(eq_curve, harm, repos, rule):
    cells = eq_curve["cells"][harm]
    n = len(repos)
    return {
        "repositories": n,
        "runs": sum(cells[r]["1.0"][0]["runs"] for r in repos),
        "mean_recall": round(sum(cells[r]["1.0"][0]["scores"][rule]["recall"] for r in repos) / n, 6),
        "mean_f3": round(sum(cells[r]["1.0"][0]["scores"][rule]["f3"] for r in repos) / n, 6),
        "mean_precision": round(sum(cells[r]["1.0"][0]["scores"][rule]["precision"] for r in repos) / n, 6),
        "tp": sum(cells[r]["1.0"][0]["scores"][rule]["tp"] for r in repos),
        "fp_per_report": round(sum(cells[r]["1.0"][0]["scores"][rule]["fp"] for r in repos) / n, 3),
        "billed_usd": round(sum(cells[r]["1.0"][0]["spent_usd"] for r in repos), 4),
    }


def work_dirs(manifest, roots):
    """{arm: [work directory]} of every arm in the manifest, under the --heldout and --ablation roots."""
    return {name: [roots[arm["root"]] / work for work in arm["work"]] for name, arm in manifest["arms"].items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout the runs were scored with")
    parser.add_argument("--heldout", type=Path, required=True,
                        help="directory with the baseline, feedback and Stage 2 work directories (not repriced)")
    parser.add_argument("--ablation", type=Path, required=True, help="directory with the ablation work directories")
    parser.add_argument("--curve", type=Path, required=True, help="equal-spend budget_curve.json of the harnesses")
    parser.add_argument("--manifest", type=Path, default=HERE / "ablations.json", help="arms and work directories")
    parser.add_argument("--out", type=Path, required=True, help="directory for summary.json")
    args = parser.parse_args()

    evaluator = BC.Evaluator(args.realvuln)
    eq_curve = json.loads(args.curve.read_text())
    manifest = json.loads(args.manifest.read_text())
    specs = work_dirs(manifest, {"heldout": args.heldout, "ablation": args.ablation})
    data = {name: score_work(evaluator, dirs) for name, dirs in specs.items()}

    repos16 = sorted(data["amr"].keys())
    row2_t1_arms = ["t1", "t1-c-r1", "t1-c-r2", "t1-d-r1", "t1-d-r2"]
    repos8 = sorted(set.intersection(*(set(data[a]) for a in ["t2", "t2-c-r1", "t2-c-r2", "t2-d-r1", "t2-d-r2"])))
    repos_t1 = sorted(set.intersection(*(set(data[a]) for a in row2_t1_arms)))
    repos_t1_complete = [r for r in repos_t1 if data["t1"][r]["status"] == "complete"]
    row1_and_t1 = ["amr", "amr-fb", "d1-ds-low", "d1-a-r1", "d1-a-r2", "d1-b-r1", "d1-b-r2"] + row2_t1_arms

    cohorts_cfg = [
        (
            "row1_all16",
            "Row 1: all 16 held-out repositories (100% finished)",
            repos16,
            ["amr", "amr-fb", "d1-ds-low", "d1-a-r1", "d1-a-r2", "d1-kimi-high", "d1-b-r1", "d1-b-r2", "d1-kimi-low", "amr-pp"],
            "amr",
        ),
        (
            "row2_small8",
            "Row 2 small/medium cohort: 8 repositories (100% finished)",
            repos8,
            [
                "amr", "amr-fb", "d1-ds-low", "d1-a-r1", "d1-a-r2", "d1-b-r1", "d1-b-r2",
                "amr2", "amr2-fb", "d2-a-r1", "d2-a-r2", "d2-b-r1", "d2-b-r2",
                "t2", "t2-c-r1", "t2-c-r2", "t2-d-r1", "t2-d-r2",
            ],
            "amr",
        ),
        (
            "row2_t1_finished",
            f"Row 2 Kimi first pass: all {len(repos_t1)} repositories where every arm finished",
            repos_t1,
            row1_and_t1,
            "amr",
        ),
        (
            "row2_t1_complete",
            f"Row 2 Kimi first pass, sensitivity: {len(repos_t1_complete)} repositories where the Kimi first pass completed",
            repos_t1_complete,
            row1_and_t1,
            "amr",
        ),
    ]

    summary = {
        "pricing": {
            "deepseek_recorded_per_million": [round(x * 1e6, 9) for x in RECORDED_PRICES],
            "deepseek_billed_asap_per_million": [round(x * 1e6, 9) for x in BILLED_PRICES],
            "kimi_per_million": KIMI_PRICES_PER_MILLION,
        },
        "excluded_unfinished": {
            "row2_t1_repos_without_finished_runs": sorted(set(repos16) - set(repos_t1)),
        },
        "cohorts": {},
    }

    for cid, title, repos, arms, base_arm in cohorts_cfg:
        entry = {
            "title": title,
            "repositories": repos,
            "excluded_from_16": sorted(set(repos16) - set(repos)),
            "amr": {},
            "harnesses_1x": {},
            "vs_baseline_llm_anchored": {},
            "vs_parent_llm_anchored": {},
            "det_vs_llm_scorer": {},
        }
        base_rec = [data[base_arm][r]["llm_anchored"]["recall"] for r in repos]
        base_f3 = [data[base_arm][r]["llm_anchored"]["f3"] for r in repos]

        for arm in arms:
            entry["amr"][arm] = {
                mode: summarize_amr(data[arm], repos, mode)
                for mode in ("llm_anchored", "llm_scorer", "det_scorer", "det_anchored")
            }
            if arm != base_arm:
                entry["vs_baseline_llm_anchored"][arm] = {
                    "recall": paired_diff([data[arm][r]["llm_anchored"]["recall"] for r in repos], base_rec),
                    "f3": paired_diff([data[arm][r]["llm_anchored"]["f3"] for r in repos], base_f3),
                }
            # Paired deterministic-vs-LLM check under direct single-run scorer
            entry["det_vs_llm_scorer"][arm] = {
                "recall": paired_diff(
                    [data[arm][r]["det_scorer"]["recall"] for r in repos],
                    [data[arm][r]["llm_scorer"]["recall"] for r in repos],
                ),
                "f3": paired_diff(
                    [data[arm][r]["det_scorer"]["f3"] for r in repos],
                    [data[arm][r]["llm_scorer"]["f3"] for r in repos],
                ),
            }
            # Paired feedback-vs-parent check for Row 2 and rep-2 arms
            parent = None
            if arm.startswith("t1-") and "t1" in arms:
                parent = "t1"
            elif arm.startswith("t2-") and "t2" in arms:
                parent = "t2"
            elif (arm.startswith("d2-") or arm == "amr2-fb") and "amr2" in arms:
                parent = "amr2"
            if parent:
                entry["vs_parent_llm_anchored"][f"{arm}_vs_{parent}"] = {
                    "recall": paired_diff(
                        [data[arm][r]["llm_anchored"]["recall"] for r in repos],
                        [data[parent][r]["llm_anchored"]["recall"] for r in repos],
                    ),
                    "f3": paired_diff(
                        [data[arm][r]["llm_anchored"]["f3"] for r in repos],
                        [data[parent][r]["llm_anchored"]["f3"] for r in repos],
                    ),
                }

        for h in HARNESS_ARMS:
            entry["harnesses_1x"][h] = {
                "label": ARM_LABELS[h],
                "anchored": summarize_harness(eq_curve, h, repos, "anchored"),
                "scorer": summarize_harness(eq_curve, h, repos, "scorer"),
                "vs_baseline_anchored": {
                    "recall": paired_diff(
                        [eq_curve["cells"][h][r]["1.0"][0]["scores"]["anchored"]["recall"] for r in repos],
                        base_rec,
                    ),
                    "f3": paired_diff(
                        [eq_curve["cells"][h][r]["1.0"][0]["scores"]["anchored"]["f3"] for r in repos],
                        base_f3,
                    ),
                },
            }

        summary["cohorts"][cid] = entry

    summary["jeecgboot_pass1"] = {
        arm: {
            "shards": data[arm]["realvuln-jeecgboot"]["shards"],
            "shards_complete": data[arm]["realvuln-jeecgboot"]["shards_complete"],
            "billed_usd": data[arm]["realvuln-jeecgboot"]["billed_usd"],
            "planner_billed_usd": data[arm]["realvuln-jeecgboot"]["planner_billed_usd"],
            "llm_anchored": data[arm]["realvuln-jeecgboot"]["llm_anchored"],
            "det_scorer": data[arm]["realvuln-jeecgboot"]["det_scorer"],
        }
        for arm in ("amr", "amr-fb", "d1-ds-low", "t1")
    }

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Wrote {args.out / 'summary.json'}")
    for cid, c in summary["cohorts"].items():
        print(f"  {cid}: n={len(c['repositories'])}, amr_arms={len(c['amr'])}, excluded={c['excluded_from_16']}")


if __name__ == "__main__":
    main()
