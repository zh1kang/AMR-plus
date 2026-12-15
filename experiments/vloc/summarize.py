#!/usr/bin/env python3
"""Summarize VLoc quality, missingness, and compute at the repository level."""

import argparse
import json
import random
from collections import Counter
from pathlib import Path
from statistics import mean

from evaluate import FINISHED, load


def interval(draws):
    values = sorted(value for value in draws if value is not None)
    if not values:
        return None
    return [values[int(p * (len(values) - 1))] for p in (0.025, 0.975)]


def weighted(groups, populations):
    values = [(mean(v for v in group if v is not None), populations[i])
              for i, group in enumerate(groups) if any(v is not None for v in group)]
    return (sum(value * weight for value, weight in values) / sum(weight for _, weight in values)
            if values else None)


def quality(record, phase):
    score = record.get("scores") if record else None
    if score:
        return float(score["file_f1"] if phase == "a" else score["true_negative"])
    return None


def planner(record):
    if not record or not record.get("eligible"):
        return None
    eligible = set(record["eligible"])
    return len(eligible.intersection(record["assigned"])) / len(eligible)


def cell(records, case, phase, repetitions, metric, missing=None):
    values = []
    for rep in range(1, repetitions + 1):
        value = metric(records.get((case, phase, rep, "baseline")))
        if value is not None:
            values.append(value)
        elif missing is not None:
            values.append(missing)
    return mean(values) if values else None


def estimates(groups, populations, seed):
    estimate = weighted(groups, populations)
    rng = random.Random(seed)
    draws = (weighted([rng.choices(g, k=len(g)) for g in groups], populations) for _ in range(5000))
    return {"mean": estimate, "interval_95": interval(draws)}


def paired_delta(records, case, phase, arm):
    base = quality(records.get((case, phase, 1, "baseline")), phase)
    other = quality(records.get((case, phase, 1, arm)), phase)
    return other - base if base is not None and other is not None else None


def paired_outcome(records, case, rep):
    a = records.get((case, "a", rep, "baseline"))
    b = records.get((case, "b", rep, "baseline"))
    positive, negative = quality(a, "a"), quality(b, "b")
    if positive is None or negative is None:
        return None
    return float(positive > 0 and negative == 1)


def plan_repeat_overlap(records, case, reps):
    assignments = [set(r["assigned"]) for rep in range(1, reps + 1)
                   if (r := records.get((case, "a", rep, "baseline"))) and r.get("inventory")]
    if len(assignments) < 2:
        return None
    overlaps = [len(a & b) / len(a | b) if a or b else 1.0
                for i, a in enumerate(assignments) for b in assignments[i + 1:]]
    return mean(overlaps)


def summarize(work):
    sample = load(work / "sample.json")
    rows = [load(path) for path in (work / "records").glob("*.json")]
    records = {(r["case"], r["phase"], r["repetition"], r["arm"]): r for r in rows}
    groups = [g["cases"] for g in sample["strata"]]
    populations = [g["population"] for g in sample["strata"]]
    reps = sample["repetitions"]
    seed = sample["seed"]
    summary = {"expected_baseline": sum(map(len, groups)) * 2 * reps,
               "recorded_by_arm": dict(Counter(r["arm"] for r in rows)), "phases": {}}
    for phase in ("a", "b"):
        scheduled = [records.get((case, phase, rep, "baseline")) for group in groups
                     for case in group for rep in range(1, reps + 1)]
        counts = Counter(r["status"] if r else "pending" for r in scheduled)
        phase_out = {"statuses": dict(counts)}
        infra = [sum(
            (r := records.get((case, phase, rep, "baseline"))) is not None
            and r["status"] in {"infrastructure_unresolved", "unavailable"}
            for case in group for rep in range(1, reps + 1)
        ) / (len(group) * reps) for group in groups if group]
        phase_out["infrastructure_unresolved_by_stratum"] = infra
        phase_out["infrastructure_gate_exceeded"] = any(fraction > 0.02 for fraction in infra)
        for label, missing in [("complete_case_quality", None), ("operational_quality", 0),
                               ("best_case_quality", 1)]:
            values = [[cell(records, c, phase, reps, lambda r: quality(r, phase), missing)
                       for c in group] for group in groups]
            phase_out[label] = estimates(values, populations, seed)
        if phase == "a":
            values = [[cell(records, c, phase, reps, planner) for c in group] for group in groups]
            phase_out["eligible_gold_assignment_recall"] = estimates(values, populations, seed)
            phase_out["within_case_assignment_jaccard"] = estimates(
                [[plan_repeat_overlap(records, c, reps) for c in group] for group in groups],
                populations, seed)
            for metric in ("precision", "recall"):
                def value(record):
                    return record["scores"][metric] if quality(record, "a") is not None else None
                phase_out[f"complete_case_{metric}"] = estimates(
                    [[cell(records, c, phase, reps, value) for c in group] for group in groups],
                    populations, seed)
            phase_out["assignment_observations"] = sum(planner(r) is not None for r in scheduled)
            phase_out["gold_stage_counts"] = {
                name: sum(len(set(r.get("gold", [])) & set(r.get(name, [])))
                          for r in scheduled if r)
                for name in ("gold", "present", "eligible", "assigned", "read", "mapped", "predictions")
            }
        for arm in ("expansion", "replay"):
            values = [[paired_delta(records, case, phase, arm) for case in group if case in sample[arm]]
                      for group in groups]
            if any(values):
                phase_out[arm] = estimates(values, populations, seed)
                phase_out[arm]["complete_pairs"] = sum(v is not None for group in values for v in group)
        summary["phases"][phase] = phase_out
    paired = []
    for group in groups:
        estimates_for_group = []
        for case in group:
            outcomes = [paired_outcome(records, case, rep) for rep in range(1, reps + 1)]
            estimates_for_group.append(mean(v or 0 for v in outcomes))
        paired.append(estimates_for_group)
    summary["operational_localized_and_clear"] = estimates(paired, populations, seed)
    usage = [a["usage"] for r in rows for a in r.get("attempts", [])]
    summary["usage"] = {key: sum(u.get(key, 0) for u in usage) for key in (
        "tokens_reported", "requests", "requests_without_usage", "transient_retries",
        "queue_ms", "backoff_ms", "provider_ms", "cost_usd")}
    projection = []
    for i, group in enumerate(groups):
        local = [r for r in rows if r["arm"] == "baseline" and r["case"] in group
                 and r.get("status") in FINISHED]
        if local:
            projection.append({"stratum": sample["strata"][i]["id"], "completed": len(local),
                               "mean_reported_tokens": mean(sum(a["usage"].get("tokens_reported", 0)
                                   for a in r["attempts"]) for r in local),
                               "mean_wall_seconds": mean(sum(a["timing"].get("seconds", 0)
                                   for a in r["attempts"]) for r in local)})
    summary["completed_resource_by_stratum"] = projection
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.work), indent=2))
