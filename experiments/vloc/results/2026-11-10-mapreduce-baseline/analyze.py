"""Summarize case outcomes with size weights and repository-cluster intervals."""
import argparse
from collections import Counter, defaultdict
import json
from math import sqrt
from pathlib import Path
import random
import re
from statistics import mean, median


def quantile(values, p):
    values = sorted(values)
    offset = (len(values) - 1) * p
    lo = int(offset)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (offset - lo)


def wilson(hits, n):
    if not n:
        return None
    p = hits / n
    z = 1.95996398454
    d = 1 + z * z / n
    center = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0, center - half), min(1, center + half)]


def estimate(rows, get, populations, binary=False):
    groups = defaultdict(list)
    for row in rows:
        value = get(row)
        if value is not None:
            groups[row["stratum"]].append((row["repo"], value))
    if not groups:
        return None
    weight = sum(populations[k] for k in groups)
    point = sum(populations[k] * mean(x[1] for x in group) for k, group in groups.items()) / weight
    pairs = [x for group in groups.values() for x in group]
    repos = sorted({x[0] for x in pairs})
    rng = random.Random(20261112)
    draws = []
    for _ in range(5000):
        multipliers = {repo: rng.expovariate(1) for repo in repos}
        val = 0
        for k, group in groups.items():
            weighted = [(multipliers[repo], value) for repo, value in group]
            val += populations[k] * sum(w * v for w, v in weighted) / sum(w for w, _ in weighted)
        draws.append(val / weight)
    result = {
        "mean": point, "unweighted_mean": mean(x[1] for x in pairs),
        "interval_95": [quantile(draws, .025), quantile(draws, .975)],
        "n": len(pairs), "repositories": len(repos), "strata": sorted(groups),
    }
    if binary:
        result["count"] = sum(x[1] for x in pairs)
        result["wilson_95_unweighted"] = wilson(result["count"], len(pairs))
    return result


def get_score(row, key, missing=0):
    return (row.get("score") or {}).get(key, missing)


def partial_f1(row):
    n = row.get("files_predicted", 0) + row.get("gold", 0)
    return round(2 * row.get("gold_predicted", 0) / n, 4) if n and row.get("files_predicted") else 0


def complete(row):
    return row.get("status") == "complete"


def true_negative(row):
    return bool(get_score(row, "true_negative", False))


def classify_diagnostics(row, work):
    blind = row.get("blind")
    if not blind or row.get("status") == "unavailable":
        return
    run = work / "runs" / blind
    log = work / "logs" / (blind + ".stderr")
    outcomes = []
    for path in list(run.glob("shard-*.json")) + list(run.glob("plan-attempt-*.json")) + [
        run / "failure.json", run / "reduce.json"
    ]:
        if path.is_file():
            obj = json.loads(path.read_text())
            outcomes.append((path.name, str(obj.get("error") or "")))
    if log.is_file():
        outcomes.append(("stderr", log.read_text(errors="replace")))
    text = " ".join(message for _, message in outcomes).lower()
    reasons = {
        "token_reservation_denied": "shared token reservation budget" in text,
        "request_limit": "scan request limit reached" in text,
        "deadline": "scan deadline reached" in text,
        "http_429": bool(re.search(r"\b429\b|too many requests", text)),
        "planner_max_turns": any(name.startswith("plan-attempt-") and "max_turns" in msg for name, msg in outcomes),
        "mapper_max_turns": any(name.startswith("shard-") and "max_turns" in msg for name, msg in outcomes),
        "reducer_max_turns": any(name == "reduce.json" and "max_turns" in msg for name, msg in outcomes),
    }
    row["diagnostics"] = [key for key, value in reasons.items() if value]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    sample = json.loads(Path(__file__).with_name("sample.json").read_text())
    population = {t["id"]: t["population"] for t in sample["strata"]}
    expected = {(case, phase) for stratum in sample["strata"] for case in stratum["case_ids"] for phase in ("a", "b")}
    trials = [json.loads(p.read_text()) for p in sorted(args.records.glob("*.json"))]
    cohort_path = args.records.parent / "initial-scheduler-cohort.json"
    initial = set(json.loads(cohort_path.read_text())) if cohort_path.exists() else set()
    for trial in trials:
        classify_diagnostics(trial, args.records.parent)
        trial["scheduler_cohort"] = "initial" if trial["blind"] in initial else "resumed"
    got = {(r["case_id"], r["phase"]) for r in trials}
    assert len(got) == len(trials) and got <= expected
    if not args.allow_partial:
        assert got == expected, f"missing {len(expected - got)} records"
    attempted = [r for r in trials if r["status"] != "unavailable"]
    a = [r for r in attempted if r["phase"] == "a"]
    b = [r for r in attempted if r["phase"] == "b"]
    paired = {r["case_id"]: r for r in b}
    by_stratum = []
    for s in sample["strata"]:
        k = s["id"]
        aa = [r for r in a if r["stratum"] == k]
        bb = [r for r in b if r["stratum"] == k]
        by_stratum.append(dict(id=k, size_kib=s["size_kib"], a_attempted=len(aa), b_attempted=len(bb),
                               a_complete=sum(complete(r) for r in aa), b_complete=sum(complete(r) for r in bb),
                               mean_f1=mean(get_score(r, "file_f1") for r in aa) if aa else None,
                               patched_clear=sum(true_negative(r) for r in bb)))
    gold = {key: sum(r.get(key, 0) for r in a)
            for key in ["gold", "gold_present", "gold_selected", "gold_map", "gold_predicted"]}
    gold["complete_run_present"] = sum(r.get("gold_present", 0) for r in a if complete(r))
    gold["complete_run_selected"] = sum(r.get("gold_selected", 0) for r in a if complete(r))
    gold["complete_run_map"] = sum(r.get("gold_map", 0) for r in a if complete(r))
    gold["cases_with_absent_gold"] = sum(r.get("gold", 0) > r.get("gold_present", 0) for r in a)
    gold["cases_with_zero_present_gold"] = sum(r.get("gold_present", 0) == 0 for r in a)
    cohorts = {}
    for cohort in ("initial", "resumed"):
        group = [r for r in attempted if r["scheduler_cohort"] == cohort]
        cohorts[cohort] = {
            "attempted": len(group), "complete": sum(complete(r) for r in group),
            "http_429": sum("http_429" in r.get("diagnostics", []) for r in group),
            "token_reservation_denied": sum("token_reservation_denied" in r.get("diagnostics", []) for r in group),
        }
    usage = [r["tokens"] for r in attempted if r.get("tokens") is not None]
    denied_usage = [r["tokens"] for r in attempted if r.get("tokens") is not None
                    and "token_reservation_denied" in r.get("diagnostics", [])]
    data = {
        "expected_trials": len(expected),
        "recorded_trials": len(trials),
        "attempted_trials": len(attempted),
        "unavailable_trials": sum(r["status"] == "unavailable" for r in trials),
        "repositories": len({r["repo"] for r in attempted}),
        "scheduler_cohorts": cohorts,
        "statuses": {p: dict(Counter(r["status"] for r in trials if r["phase"] == p)) for p in ("a", "b")},
        "failure_categories": {p: dict(Counter(c for r in attempted if r["phase"] == p and not complete(r)
                                                 for c in r.get("categories", []))) for p in ("a", "b")},
        "diagnostics": {p: dict(Counter(c for r in attempted if r["phase"] == p
                                        for c in r.get("diagnostics", []))) for p in ("a", "b")},
        "metrics": {
            "vulnerable_f1": estimate(a, lambda r: get_score(r, "file_f1"), population),
            "vulnerable_f1_scoring_partial_predictions": estimate(a, partial_f1, population),
            "vulnerable_precision": estimate(a, lambda r: get_score(r, "precision"), population),
            "vulnerable_recall": estimate(a, lambda r: get_score(r, "recall"), population),
            "vulnerable_complete_only_f1": estimate(a, lambda r: get_score(r, "file_f1", None), population),
            "vulnerable_present_gold_f1": estimate(a, lambda r: get_score({"score": r.get("present_only_score")}, "file_f1")
                                                    if r.get("gold_present") else None, population),
            "vulnerable_any_gold": estimate(a, lambda r: bool(get_score(r, "recall")), population, True),
            "vulnerable_completion": estimate(a, complete, population, True),
            "patched_completion": estimate(b, complete, population, True),
            "patched_clear": estimate(b, true_negative, population, True),
            "patched_clear_complete_only": estimate(b, lambda r: true_negative(r) if complete(r) else None, population, True),
            "patched_complete_with_predictions": estimate(b, lambda r: complete(r) and not true_negative(r), population, True),
            "paired_localized_and_clear": estimate(a, lambda r: bool(get_score(r, "recall")) and true_negative(paired[r["case_id"]])
                                                     if r["case_id"] in paired else None, population, True),
        },
        "gold": gold,
        "strata": by_stratum,
        "usage": {"requests": sum(r.get("requests") or 0 for r in attempted), "tokens": sum(usage),
                  "median_tokens": median(usage) if usage else None,
                  "median_reported_tokens_for_reservation_denied_trials": median(denied_usage) if denied_usage else None,
                  "trials_with_usage": len(usage), "missing_usage_requests": sum(r.get("unreported_requests") or 0 for r in attempted)},
    }
    args.output.mkdir(exist_ok=True, parents=True)
    (args.output / "summary.json").write_text(json.dumps(data, indent=2) + "\n")
    (args.output / "trials.json").write_text(json.dumps(trials, indent=2) + "\n")
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
