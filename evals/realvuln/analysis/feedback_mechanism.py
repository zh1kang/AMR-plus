#!/usr/bin/env python3
"""Analysis of two experiments on where the gain of the feedback round comes from.

  reduce-repeats  Reduce run again on the saved candidates of two finished arms (reduce_repeats.py): the spread of
                  the score over the repeats, the gain of the second arm with the repeats averaged, the place of the
                  two saved single runs among the repeats, and the labels that every repeat, some repeats or no
                  repeat matched.
  ledger          The feedback round with and without first-pass information (refine_arm.py run, with and without
                  --no-ledger), each repetition in its own work directory: the difference of the two arms, the
                  budget that each arm used, and what the investigations aimed at.

Each command writes its report (JSON and Markdown), one line for each run (`*_runs.jsonl`) and one line for each
attempt of each run folder, finished or not (`*_attempts.jsonl`).

Offline: it reads finished work directories and the RealVuln checkout, and makes no model call. Repositories are the
unit. The value of a repository is the mean over its repetitions, and an interval is the paired bootstrap of
common.bootstrap over repositories. `anchored` is the primary rule and `scorer` is RealVuln as is (budget_curve.py).
Costs are given at the recorded prices and at the prices that Sail billed (common.py).

    python3 evals/realvuln/analysis/feedback_mechanism.py reduce-repeats --realvuln REALVULN \\
        --first WORK --second WORK --saved-first WORK --saved-second WORK --out OUT
    python3 evals/realvuln/analysis/feedback_mechanism.py ledger --realvuln REALVULN \\
        --ledger WORK [WORK ...] --no-ledger WORK [WORK ...] --first-pass WORK [--saved-feedback WORK] --out OUT
"""

import argparse
import json
import statistics as st
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import realvuln as RV  # noqa: E402
import budget_curve as B  # noqa: E402
import common as C  # noqa: E402

RULES = ("anchored", "scorer")
METRICS = ("recall", "precision", "f3", "tp", "fp")
# Two-sided 95% and one-sided 80% quantiles of Student's t, by degrees of freedom.
T_QUANTILES = {9: (2.2622, 0.8834), 10: (2.2281, 0.8791), 11: (2.2010, 0.8755), 12: (2.1788, 0.8726),
               13: (2.1604, 0.8702), 14: (2.1448, 0.8681), 15: (2.1314, 0.8662)}
# The spread of the repeats is small against a gain up to this share of it, and exceeds the gain above 1.
SMALL_SPREAD = 0.5
# An incomplete cause that a run takes over from the saved first pass; every other cause is the run's own.
INHERITED_CAUSES = {"unresolved_shards"}
RECORD_KINDS = {"planner": "refine-plan-attempt-*.json", "workers": "refine-[0-9]*.json",
                "reduce": "reduce-[0-9]*.json"}


class LabelScorer:
    """Scores the findings of one report and names the labels they match."""

    def __init__(self, realvuln):
        self.evaluator = B.Evaluator(realvuln)

    def related(self, a, b):
        return self.evaluator.related(a, b)

    def __call__(self, repo, rows):
        """({rule: card and matched label IDs}, the scoring vulnerable label IDs)."""
        evaluator = self.evaluator
        rows = B.normalized_rows(rows)
        truth, vulnerable = evaluator.truth(repo)
        out = {}
        for rule, chosen in (("anchored", evaluator.merged(rows, evaluator.related)), ("scorer", rows)):
            results = evaluator.match(chosen, truth)
            matched = sorted(r.ground_truth_id for r in results if r.classification == "TP")
            if len(set(matched)) != len(matched):
                raise SystemExit(f"{repo}: a label is matched two times under {rule}")
            out[rule] = {**C.card(len(matched), sum(r.classification == "FP" for r in results), len(vulnerable)),
                         "matched": matched}
        return out, sorted(entry["id"] for entry in vulnerable)


def mean(values):
    return sum(values) / len(values)


def spread(values):
    """Mean, sample standard deviation, lowest and highest of `values`."""
    return {"n": len(values), "mean": mean(values), "sd": st.stdev(values) if len(values) > 1 else 0.0,
            "min": min(values), "max": max(values)}


def paired(first, second):
    """`second` minus `first` over the repositories both have: {repository: value} each. None when they share no
    repository."""
    repos = sorted(set(first) & set(second))
    if not repos:
        return None
    diffs = [second[repo] - first[repo] for repo in repos]
    low, high = C.bootstrap(diffs)
    return {"repositories": len(repos), "first": mean([first[repo] for repo in repos]),
            "second": mean([second[repo] for repo in repos]), "difference": mean(diffs), "interval": [low, high],
            "won_tied_lost": C.won_tied_lost(diffs), "sd_of_differences": st.stdev(diffs) if len(diffs) > 1 else 0.0,
            "per_repository": dict(zip(repos, diffs))}


def detectable(result):
    """The smallest true difference that the paired design finds in 80% of experiments with a two-sided test at the
    5% level, from the spread of the per-repository differences. None outside the tabulated numbers of
    repositories."""
    n = result["repositories"] if result else 0
    if n - 1 not in T_QUANTILES:
        return None
    t_alpha, t_power = T_QUANTILES[n - 1]
    standard_error = result["sd_of_differences"] / n ** 0.5
    return {"standard_error": standard_error, "difference_at_80_percent_power": (t_alpha + t_power) * standard_error,
            "half_width_of_95_percent_t_interval": t_alpha * standard_error}


def billed(usage):
    """(recorded, billed) dollars of a flat usage block of token counts."""
    tokens = (usage.get("input_tokens", 0) + usage.get("planner_input_tokens", 0),
              usage.get("cached_input_tokens", 0) + usage.get("planner_cached_input_tokens", 0),
              usage.get("output_tokens", 0) + usage.get("planner_output_tokens", 0))
    return C.price(tokens, C.RECORDED_PRICES), C.price(tokens, C.BILLED_PRICES)


def run_rows(work):
    """{(repo, repetition): (record, record directory)} of the one arm of `work`."""
    out = {}
    for path in sorted(Path(work).glob("runs/*/*/record.json")):
        record = B.load(path)
        key = (record["repo"], record["repetition"])
        if key in out:
            raise SystemExit(f"{work} has two records of {key}")
        out[key] = (record, path.parent)
    return out


def scored_report(score, repo, directory, name="results.json"):
    """The scores of a results file, or None when the run left none."""
    path = Path(directory) / name
    if not path.exists():
        return None
    scores, labels = score(repo, B.semgrep_rows(path))
    return {**scores, "labels": labels}


def by_repo(rows, value):
    """{repository: mean over its rows of value(row)}."""
    grouped = {}
    for row in rows:
        grouped.setdefault(row["repo"], []).append(value(row))
    return {repo: mean(values) for repo, values in grouped.items()}


def attempt_rows(works):
    """One row for each attempt of each run folder of `works`, with or without a record."""
    rows = []
    for work in map(Path, works):
        for run in sorted(path for path in work.glob("runs/*/*") if path.is_dir()):
            for entry in B.load(run / "history.json") if (run / "history.json").exists() else []:
                rows.append({"work": work.name, "arm": run.parent.name, "run": run.name, "attempt": entry["index"],
                             "state": entry["state"], "status": entry.get("status"), "causes": entry.get("causes"),
                             "exit": entry.get("exit"), "seconds": entry.get("seconds"),
                             "run_has_a_record": (run / "record.json").exists()})
    return rows


def flat(row):
    """A run row for a table file: the scores without the label lists."""
    out = {}
    for key, value in row.items():
        if key in ("scores", "final", "candidates", "first_pass_candidates") and value:
            for rule in RULES:
                out.update({f"{key}_{rule}_{metric}": value[rule][metric] for metric in METRICS})
        elif key in ("new_labels", "new_labels_in_the_report"):
            out.update({f"{key}_{rule}": len(value[rule]) for rule in RULES})
        elif key in ("investigations", "budget", "checks") and value:
            for name, item in value.items():
                if isinstance(item, dict):
                    out.update({f"{key}_{name}_{inner}": number for inner, number in item.items()})
                else:
                    out[f"{key}_{name}"] = item
        else:
            out[key] = value
    return out


def own_failure(row):
    """Whether the report of a run is incomplete for a cause of its own."""
    return bool(set(row["incomplete_causes"] or []) - INHERITED_CAUSES)


# Reduce repeats

def repeat_row(score, condition, record, directory):
    scores = scored_report(score, record["repo"], directory)
    recorded, at_billed = billed(record["usage"])
    checks = record.get("checks") or {}
    valid = (scores is not None and checks.get("candidates_equal_saved") is True
             and checks.get("tokens_outside_reduce") == 0 and checks.get("untraced_findings") == 0)
    return {"condition": condition, "repo": record["repo"], "repetition": record["repetition"],
            "status": record["status"], "incomplete_causes": record.get("incomplete_causes"),
            "attempts": len(record["attempts"]), "checks": checks, "valid": valid,
            "accounting": record["usage"].get("accounting"), "cost_recorded_usd": round(recorded, 6),
            "cost_billed_usd": round(at_billed, 6), "scores": scores}


def label_classes(rows):
    """{repository: {label: repeats that matched it}} under the primary rule, over the valid rows of one condition."""
    out = {}
    for row in rows:
        counts = out.setdefault(row["repo"], {"_repeats": 0, **{label: 0 for label in row["scores"]["labels"]}})
        counts["_repeats"] += 1
        for label in row["scores"]["anchored"]["matched"]:
            counts[label] += 1
    return out


def label_class(matched, repeats):
    return "stable" if matched == repeats else "never" if matched == 0 else "unstable"


def wording(spread_sd, gain, interval):
    """The statement class that the preregistration fixed, from the largest spread of the 16-repository mean over the
    repeats, the gain and its interval."""
    if gain <= 0 or spread_sd > gain:
        return "spread_exceeds_gain"
    if spread_sd <= SMALL_SPREAD * gain and interval[0] > 0:
        return "gain_repeatable"
    return "spread_approaches_gain"


def reduce_repeats(score, first, second, saved_first, saved_second):
    """The report of the Reduce repeats. `first` and `second` are the work directories of the repeats on the
    candidates of the two arms; `saved_first` and `saved_second` hold the saved single runs."""
    rows = [repeat_row(score, condition, record, directory)
            for condition, work in (("first", first), ("second", second))
            for record, directory in run_rows(work).values()]
    valid = [row for row in rows if row["valid"]]
    report = {"rows": rows, "excluded": [{key: row[key] for key in ("condition", "repo", "repetition", "status",
                                                                     "checks")} for row in rows if not row["valid"]]}
    repetitions = sorted({row["repetition"] for row in valid})
    conditions = {}
    for condition in ("first", "second"):
        own = [row for row in valid if row["condition"] == condition]
        summary = {"runs": len(own), "by_repetition": {}, "spread_of_the_mean": {}, "per_repository": {}}
        for rule in RULES:
            for metric in METRICS:
                means = {rep: mean([row["scores"][rule][metric] for row in own if row["repetition"] == rep])
                         for rep in repetitions if any(row["repetition"] == rep for row in own)}
                summary["by_repetition"].setdefault(rule, {})[metric] = means
                summary["spread_of_the_mean"].setdefault(rule, {})[metric] = spread(list(means.values()))
        for repo in sorted({row["repo"] for row in own}):
            recalls = [row["scores"]["anchored"]["recall"] for row in own if row["repo"] == repo]
            summary["per_repository"][repo] = {**spread(recalls), "range": max(recalls) - min(recalls)}
        summary["repositories_by_repetition"] = {rep: sum(row["repetition"] == rep for row in own)
                                                 for rep in repetitions}
        summary["cost_recorded_usd"] = round(sum(row["cost_recorded_usd"] for row in rows
                                                 if row["condition"] == condition), 6)
        summary["cost_billed_usd"] = round(sum(row["cost_billed_usd"] for row in rows
                                               if row["condition"] == condition), 6)
        conditions[condition] = summary
    report["conditions"] = conditions

    gains = {}
    for rule in RULES:
        for metric in METRICS:
            value = lambda row, rule=rule, metric=metric: row["scores"][rule][metric]
            gains.setdefault(rule, {})[metric] = paired(
                by_repo([row for row in valid if row["condition"] == "first"], value),
                by_repo([row for row in valid if row["condition"] == "second"], value))
    report["gain"] = gains
    recall = lambda row: row["scores"]["anchored"]["recall"]
    clean = [row for row in valid if not own_failure(row)]
    report["sensitivity_without_own_failures"] = {
        "repeats_left_out": len(valid) - len(clean),
        "recall": paired(by_repo([row for row in clean if row["condition"] == "first"], recall),
                         by_repo([row for row in clean if row["condition"] == "second"], recall))}

    means = {condition: conditions[condition]["by_repetition"]["anchored"]["recall"]
             for condition in ("first", "second")}
    single = [means["second"][b] - means["first"][a] for a in means["first"] for b in means["second"]]
    report["gain_between_single_repeats"] = {
        "same_repetition": {rep: means["second"][rep] - means["first"][rep]
                            for rep in means["first"] if rep in means["second"]},
        "every_pair": {**spread(single), "pairs_at_or_below_zero": sum(value <= 0 for value in single)}}

    saved = {}
    for condition, work in (("first", saved_first), ("second", saved_second)):
        scores = {repo: scored_report(score, repo, directory) for (repo, _), (_, directory) in run_rows(work).items()}
        recall = mean([scores[repo]["anchored"]["recall"] for repo in sorted(scores)])
        fresh = list(means[condition].values())
        saved[condition] = {"repositories": len(scores), "recall": recall,
                            "repeats_below": sum(value < recall for value in fresh),
                            "repeats_above": sum(value > recall for value in fresh),
                            "inside_the_range_of_the_repeats": min(fresh) <= recall <= max(fresh),
                            "per_repository": {repo: scores[repo]["anchored"]["recall"] for repo in sorted(scores)}}
    saved["gain"] = saved["second"]["recall"] - saved["first"]["recall"]
    saved["single_repeat_pairs_with_a_gain_at_or_above_the_saved_gain"] = sum(
        value >= saved["gain"] for value in single)
    report["saved_single_runs"] = saved

    classes = {condition: label_classes([row for row in valid if row["condition"] == condition])
               for condition in ("first", "second")}
    labels = {"per_repository": {}, "totals": {condition: Counter() for condition in classes}, "cross": Counter(),
              "unstable": {condition: {} for condition in classes}}
    for repo in sorted(set(classes["first"]) | set(classes["second"])):
        entry = {}
        for condition in classes:
            counts = dict(classes[condition].get(repo, {"_repeats": 0}))
            repeats = counts.pop("_repeats")
            named = {label: label_class(matched, repeats) for label, matched in counts.items()}
            entry[condition] = dict(Counter(named.values()))
            labels["totals"][condition].update(named.values())
            labels["unstable"][condition][repo] = {label: matched for label, matched in sorted(counts.items())
                                                   if named[label] == "unstable"}
            entry[f"_{condition}"] = named
        for label in sorted(set(entry["_first"]) & set(entry["_second"])):
            labels["cross"][f"{entry['_first'][label]} -> {entry['_second'][label]}"] += 1
        labels["per_repository"][repo] = {condition: entry[condition] for condition in classes}
    labels["totals"] = {condition: dict(counts) for condition, counts in labels["totals"].items()}
    labels["cross"] = dict(sorted(labels["cross"].items()))
    report["labels"] = labels

    recall_gain = gains["anchored"]["recall"]
    largest = max(conditions[condition]["spread_of_the_mean"]["anchored"]["recall"]["sd"] for condition in conditions)
    report["statement"] = {
        "largest_sd_of_the_mean_over_repeats": largest, "gain": recall_gain["difference"],
        "interval": recall_gain["interval"], "sd_as_a_share_of_the_gain":
            largest / recall_gain["difference"] if recall_gain["difference"] > 0 else None,
        "class": wording(largest, recall_gain["difference"], recall_gain["interval"]),
        "class_against_the_saved_gain": wording(largest, saved["gain"], recall_gain["interval"])}
    return report


def percent(value):
    return f"{100 * value:.2f}"


def signed(value):
    return f"{100 * value:+.2f}"


def render_reduce_repeats(report):
    names = {"first": "1 (first-pass candidates)", "second": "2 (first-pass and follow-up candidates)"}
    lines = ["Recall, precision and F3 are in percent; the rule is anchored unless a column says another.", "",
             "| Condition | Repeat | Repositories | Recall | Recall (scorer) | Precision | F3 | Matched labels | "
             "Unmatched findings per report |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for condition, summary in report["conditions"].items():
        by = summary["by_repetition"]
        for rep in by["anchored"]["recall"]:
            lines.append(f"| {names[condition]} | {rep} | {summary['repositories_by_repetition'][rep]} | "
                         f"{percent(by['anchored']['recall'][rep])} | {percent(by['scorer']['recall'][rep])} | "
                         f"{percent(by['anchored']['precision'][rep])} | {percent(by['anchored']['f3'][rep])} | "
                         f"{by['anchored']['tp'][rep]:.2f} | {by['anchored']['fp'][rep]:.2f} |")
        s = summary["spread_of_the_mean"]["anchored"]["recall"]
        lines.append(f"| {names[condition]} | mean, SD, lowest to highest | | {percent(s['mean'])}, {percent(s['sd'])},"
                     f" {percent(s['min'])} to {percent(s['max'])} | | | | | |")
    lines += ["", "| Outcome | Condition 1 | Condition 2 | Gain | 95% interval | Won, tied, lost |",
              "| --- | ---: | ---: | ---: | --- | --- |"]
    for rule, metric, label in (("anchored", "recall", "Recall"), ("scorer", "recall", "Recall (scorer)"),
                                ("anchored", "precision", "Precision"), ("anchored", "f3", "F3"),
                                ("anchored", "tp", "Matched labels"),
                                ("anchored", "fp", "Unmatched findings per report")):
        gain = report["gain"][rule][metric]
        show = (lambda value: f"{value:.2f}") if metric in ("tp", "fp") else percent
        diff = (lambda value: f"{value:+.2f}") if metric in ("tp", "fp") else signed
        lines.append(f"| {label} | {show(gain['first'])} | {show(gain['second'])} | {diff(gain['difference'])} | "
                     f"{diff(gain['interval'][0])} to {diff(gain['interval'][1])} | "
                     f"{', '.join(map(str, gain['won_tied_lost']))} |")
    saved, pairs = report["saved_single_runs"], report["gain_between_single_repeats"]["every_pair"]
    lines += ["", "| Saved single run | Recall | Repeats below | Repeats above | Inside the range of the repeats |",
              "| --- | ---: | ---: | ---: | --- |"]
    for condition in ("first", "second"):
        entry = saved[condition]
        lines.append(f"| {names[condition]} | {percent(entry['recall'])} | {entry['repeats_below']} | "
                     f"{entry['repeats_above']} | {'yes' if entry['inside_the_range_of_the_repeats'] else 'no'} |")
    clean = report["sensitivity_without_own_failures"]
    if clean["recall"]:
        lines += ["", f"Without the {clean['repeats_left_out']} repeats that are incomplete for a cause of their own: "
                  f"gain {signed(clean['recall']['difference'])}, interval {signed(clean['recall']['interval'][0])} "
                  f"to {signed(clean['recall']['interval'][1])}."]
    lines += ["", f"Gain of the saved single runs: {signed(saved['gain'])}.",
              f"Gain between one repeat of each condition, over the {pairs['n']} pairs: mean {signed(pairs['mean'])}, "
              f"SD {percent(pairs['sd'])}, lowest {signed(pairs['min'])}, highest {signed(pairs['max'])}; "
              f"{pairs['pairs_at_or_below_zero']} pairs at or below zero; "
              f"{saved['single_repeat_pairs_with_a_gain_at_or_above_the_saved_gain']} pairs at or above the saved "
              "gain.",
              "", "| Condition | Labels matched in every repeat | In some repeats | In no repeat |",
              "| --- | ---: | ---: | ---: |"]
    for condition, totals in report["labels"]["totals"].items():
        lines.append(f"| {names[condition]} | {totals.get('stable', 0)} | {totals.get('unstable', 0)} | "
                     f"{totals.get('never', 0)} |")
    lines += ["", "| Class in condition 1 -> class in condition 2 | Labels |", "| --- | ---: |"]
    lines += [f"| {name} | {count} |" for name, count in report["labels"]["cross"].items()]
    lines += ["", "| Repository | Condition 1: mean, SD, range | Condition 2: mean, SD, range | Gain |",
              "| --- | --- | --- | ---: |"]
    gain = report["gain"]["anchored"]["recall"]["per_repository"]
    first, second = (report["conditions"][c]["per_repository"] for c in ("first", "second"))
    cell = lambda s: f"{percent(s['mean'])}, {percent(s['sd'])}, {percent(s['range'])} (n={s['n']})" if s else "-"
    for repo in sorted(set(first) | set(second)):
        lines.append(f"| {repo} | {cell(first.get(repo))} | {cell(second.get(repo))} | "
                     f"{signed(gain[repo]) if repo in gain else '-'} |")
    statement = report["statement"]
    lines += ["", "Largest SD of the mean over repositories, across the repeats: "
              f"{percent(statement['largest_sd_of_the_mean_over_repeats'])}. "
              f"Gain: {signed(statement['gain'])}. Class: {statement['class']} "
              f"(against the saved gain: {statement['class_against_the_saved_gain']}).",
              f"Excluded repeats: {len(report['excluded'])}."]
    return "\n".join(lines) + "\n"


# Ledger information

def executions(attempts, pattern):
    """The records of `pattern` that these attempts paid for, each model invocation one time."""
    seen, out = set(), []
    for art in attempts:
        for path in sorted(art.glob(pattern)):
            record = B.load(path)
            if record.get("reused_from") or not record.get("usage") or record.get("execution_id") in seen:
                continue
            seen.add(record["execution_id"])
            out.append(record)
    return out


def repository_file(path, root):
    """The repository-relative name of a read path, or None for a path outside `root`.

    The read tool joins a relative path to the scan root, so a relative path is taken from `root`."""
    full = Path(root) / path
    if ".." in full.parts or not full.is_relative_to(root):
        return None
    return full.relative_to(root).as_posix()


def role_usage(records, root):
    """Tokens, cost, turns, tool calls and distinct files read of the records of one role."""
    usage = Counter()
    for record in records:
        tokens = record["usage"]
        usage.update(input_tokens=tokens["input"] + tokens.get("cache_creation", 0),
                     cached_input_tokens=tokens["cached_input"], output_tokens=tokens["output"])
    recorded, at_billed = billed(usage)
    files = {read["path"] for record in records for read in record.get("reads") or [] if not read.get("error")}
    inside = {repository_file(path, root) for path in files} - {None}
    outside = {path for path in files if repository_file(path, root) is None}
    return {"requests_groups": len(records), "cost_recorded_usd": recorded, "cost_billed_usd": at_billed,
            "turns": sum(record.get("turns_used") or 0 for record in records),
            "tool_calls": sum(record.get("tool_call_count") or 0 for record in records),
            "files_read": len(inside), "files_read_outside_the_snapshot": len(outside)}


def candidate_rows(items, snapshot):
    rows, _ = RV.normalize(RV.amr_findings(items), snapshot)
    return rows


def near(row, others, related):
    return any(other["file"] == row["file"] and abs(other["start_line"] - row["start_line"]) <= C.LINE_TOLERANCE
               and related(other["cwe"], row["cwe"]) for other in others)


def first_pass_reads(art, root):
    """Repository-relative files that a first-pass shard worker read without an error."""
    files = set()
    for shard in B.load(art / "shards.json"):
        record = B.load(art / f"{shard['id']}.json")
        for read in record.get("reads") or []:
            if not read.get("error"):
                files.add(repository_file(read["path"], root))
    return files - {None}


def ledger_row(score, related, arm, repetition, work, record, directory):
    """One feedback run: its scores, its candidates by origin, its budget and what its investigations aimed at."""
    repo = record["repo"]
    attempts = RV.attempt_dirs(directory)
    last = attempts[-1] if attempts else None
    row = {"arm": arm, "repetition": repetition, "repo": repo, "status": record["status"],
           "disposition": record.get("refinement_disposition"), "attempts": len(record["attempts"]),
           "incomplete_causes": record.get("incomplete_causes"),
           "first_pass_shards_run": record.get("first_pass_shards_run"), "cap_usd": record.get("cap_usd"),
           "final": scored_report(score, repo, directory),
           "candidates": scored_report(score, repo, directory, "map-results.json")}
    row["valid"] = bool(row["final"] and row["candidates"] and last and (last / "refine-summary.json").exists()
                        and record.get("first_pass_shards_run") == 0)
    if not row["valid"]:
        return row
    config, summary, plan = (B.load(last / name) for name in ("config.json", "refine-summary.json", "refine-plan.json"))
    root, snapshot = Path(config["repo_root"]), Path(work) / "snapshots" / repo
    items = B.load(last / "map-findings.json")
    first_items = [item for item in items if item["shard_id"].startswith("shard-")]
    first_rows, follow_rows = (candidate_rows(part, snapshot) for part in (
        first_items, [item for item in items if item["shard_id"].startswith("refine-")]))
    first_scores, _ = score(repo, first_rows)
    row["first_pass_candidates"] = first_scores
    row["new_labels"] = {rule: sorted(set(row["candidates"][rule]["matched"]) - set(first_scores[rule]["matched"]))
                         for rule in RULES}
    row["new_labels_in_the_report"] = {
        rule: sorted(set(row["final"][rule]["matched"]) - set(first_scores[rule]["matched"])) for rule in RULES}
    read = first_pass_reads(last, root)
    with_findings = Counter(item["file"] for item in first_items)
    investigations = plan["investigations"]
    start_files = [file for investigation in investigations for file in investigation["start_files"]]
    row["investigations"] = {
        "asked": summary["asked"], "dispatched": summary["dispatched"], "reused": summary["reused"],
        "skipped": summary["skipped"], "failed": summary["failed"], "planner_status": summary["planner"]["status"],
        "planner_attempts": len(executions(attempts, RECORD_KINDS["planner"])), "cap_hit": summary["cap_hit"],
        "over_cap": summary["over_cap"], "start_files": len(start_files),
        "start_files_never_read_by_the_first_pass": sum(file not in read for file in start_files),
        "start_files_with_a_first_pass_finding": sum(file in with_findings for file in start_files),
        "with_a_first_pass_finding_in_a_start_file": sum(
            any(file in with_findings for file in investigation["start_files"]) for investigation in investigations),
        "first_pass_findings_in_start_files": sum(
            sum(with_findings[file] for file in set(investigation["start_files"]))
            for investigation in investigations),
        "follow_up_findings": summary["findings"], "follow_up_candidates": len(follow_rows),
        "follow_up_candidates_near_a_first_pass_candidate": sum(
            near(candidate, first_rows, related) for candidate in follow_rows)}
    row["budget"] = {kind: role_usage(executions(attempts, pattern), root) for kind, pattern in RECORD_KINDS.items()}
    row["budget"]["round"] = {key: row["budget"]["planner"][key] + row["budget"]["workers"][key]
                              for key in ("cost_recorded_usd", "cost_billed_usd", "turns", "tool_calls")}
    return row


LEDGER_OUTCOMES = {
    "recall": lambda row: row["final"]["anchored"]["recall"],
    "recall_scorer": lambda row: row["final"]["scorer"]["recall"],
    "f3": lambda row: row["final"]["anchored"]["f3"],
    "precision": lambda row: row["final"]["anchored"]["precision"],
    "matched_labels": lambda row: row["final"]["anchored"]["tp"],
    "unmatched_findings": lambda row: row["final"]["anchored"]["fp"],
    "candidate_recall": lambda row: row["candidates"]["anchored"]["recall"],
    "candidate_recall_scorer": lambda row: row["candidates"]["scorer"]["recall"],
    "new_labels_from_follow_up_candidates": lambda row: len(row["new_labels"]["anchored"]),
    "new_labels_from_follow_up_candidates_scorer": lambda row: len(row["new_labels"]["scorer"]),
    "new_labels_in_the_report": lambda row: len(row["new_labels_in_the_report"]["anchored"]),
}
BUDGET_OUTCOMES = {
    "planner_billed_usd": lambda row: row["budget"]["planner"]["cost_billed_usd"],
    "workers_billed_usd": lambda row: row["budget"]["workers"]["cost_billed_usd"],
    "round_billed_usd": lambda row: row["budget"]["round"]["cost_billed_usd"],
    "round_recorded_usd": lambda row: row["budget"]["round"]["cost_recorded_usd"],
    "reduce_billed_usd": lambda row: row["budget"]["reduce"]["cost_billed_usd"],
    "cap_usd": lambda row: row["cap_usd"],
    "investigations_asked": lambda row: row["investigations"]["asked"],
    "investigations_dispatched": lambda row: row["investigations"]["dispatched"],
    "investigations_skipped": lambda row: row["investigations"]["skipped"],
    "planner_turns": lambda row: row["budget"]["planner"]["turns"],
    "worker_turns": lambda row: row["budget"]["workers"]["turns"],
    "planner_tool_calls": lambda row: row["budget"]["planner"]["tool_calls"],
    "worker_tool_calls": lambda row: row["budget"]["workers"]["tool_calls"],
    "planner_files_read": lambda row: row["budget"]["planner"]["files_read"],
    "worker_files_read": lambda row: row["budget"]["workers"]["files_read"],
    "start_files": lambda row: row["investigations"]["start_files"],
    "start_files_never_read_by_the_first_pass":
        lambda row: row["investigations"]["start_files_never_read_by_the_first_pass"],
    "start_files_with_a_first_pass_finding": lambda row: row["investigations"]["start_files_with_a_first_pass_finding"],
    "investigations_with_a_first_pass_finding_in_a_start_file":
        lambda row: row["investigations"]["with_a_first_pass_finding_in_a_start_file"],
    "first_pass_findings_in_start_files": lambda row: row["investigations"]["first_pass_findings_in_start_files"],
    "follow_up_candidates": lambda row: row["investigations"]["follow_up_candidates"],
    "follow_up_candidates_near_a_first_pass_candidate":
        lambda row: row["investigations"]["follow_up_candidates_near_a_first_pass_candidate"],
}


def ledger_statement(interval):
    if interval[0] > 0:
        return "ledger_information_improves_the_round"
    if interval[1] < 0:
        return "ledger_information_lowers_the_round"
    return "no_effect_detected"


def ledger(score, related, ledger_works, no_ledger_works, first_pass, saved_feedback=None):
    """The report of the ledger experiment. Each work directory is one repetition of its arm, in order."""
    rows = [ledger_row(score, related, arm, repetition, work, record, directory)
            for arm, works in (("ledger", ledger_works), ("no_ledger", no_ledger_works))
            for repetition, work in enumerate(works, 1)
            for record, directory in run_rows(work).values()]
    valid = [row for row in rows if row["valid"]]
    arms = {arm: [row for row in valid if row["arm"] == arm] for arm in ("ledger", "no_ledger")}
    report = {"rows": rows, "excluded": [{key: row[key] for key in ("arm", "repetition", "repo", "status",
                                                                     "disposition", "first_pass_shards_run")}
                                         for row in rows if not row["valid"]],
              "runs": {arm: len(own) for arm, own in arms.items()}}
    # paired() gives its second argument minus its first: the ledger arm minus the arm without the ledger.
    compare = lambda value: paired(by_repo(arms["no_ledger"], value), by_repo(arms["ledger"], value))
    report["outcomes"] = {name: compare(value) for name, value in LEDGER_OUTCOMES.items()}
    report["budget"] = {name: compare(value) for name, value in BUDGET_OUTCOMES.items()}
    report["budget_totals"] = {arm: {name: sum(value(row) for row in own) for name, value in BUDGET_OUTCOMES.items()}
                               for arm, own in arms.items()}
    report["by_repetition"] = {
        arm: {repetition: {"repositories": len(chosen),
                           "recall": mean([LEDGER_OUTCOMES["recall"](row) for row in chosen]),
                           "candidate_recall": mean([LEDGER_OUTCOMES["candidate_recall"](row) for row in chosen])}
              for repetition in sorted({row["repetition"] for row in own})
              for chosen in [[row for row in own if row["repetition"] == repetition]]}
        for arm, own in arms.items()}
    primary = report["outcomes"]["recall"]
    report["detectable"] = detectable(primary)
    clean = {arm: [row for row in own if not own_failure(row)] for arm, own in arms.items()}
    report["sensitivity_without_own_failures"] = {
        "runs_left_out": {arm: len(arms[arm]) - len(clean[arm]) for arm in arms},
        "recall": paired(by_repo(clean["no_ledger"], LEDGER_OUTCOMES["recall"]),
                         by_repo(clean["ledger"], LEDGER_OUTCOMES["recall"]))}
    report["statement"] = ledger_statement(primary["interval"]) if primary else None

    parent = {repo: scored_report(score, repo, directory) for (repo, _), (_, directory) in run_rows(first_pass).items()}
    parent_recall = {repo: scores["anchored"]["recall"] for repo, scores in parent.items()}
    report["positive_control"] = {
        arm: paired(parent_recall, by_repo(own, LEDGER_OUTCOMES["recall"])) for arm, own in arms.items()}
    if saved_feedback:
        saved = {repo: scored_report(score, repo, directory)["anchored"]["recall"]
                 for (repo, _), (_, directory) in run_rows(saved_feedback).items()}
        report["positive_control"]["saved_feedback_run"] = paired(parent_recall, saved)
    return report


def render_ledger(report):
    lines = [f"Runs: {report['runs']['ledger']} with the ledger (L), {report['runs']['no_ledger']} without (N). "
             f"Excluded: {len(report['excluded'])}. Recall, precision and F3 are in percent, rule anchored unless "
             "named.", "", "| Outcome | L | N | L minus N | 95% interval | Won, tied, lost |",
             "| --- | ---: | ---: | ---: | --- | --- |"]
    counts = {"matched_labels", "unmatched_findings", "new_labels_from_follow_up_candidates",
              "new_labels_from_follow_up_candidates_scorer", "new_labels_in_the_report"}

    def table(results, is_count):
        for name, result in results.items():
            show = (lambda value: f"{value:.3f}") if is_count(name) else percent
            diff = (lambda value: f"{value:+.3f}") if is_count(name) else signed
            lines.append(f"| {name.replace('_', ' ')} | {show(result['second'])} | {show(result['first'])} | "
                         f"{diff(result['difference'])} | {diff(result['interval'][0])} to "
                         f"{diff(result['interval'][1])} | {', '.join(map(str, result['won_tied_lost']))} |")

    if report["outcomes"]["recall"] is None:
        return "\n".join([lines[0], "", "The two arms share no repository with a valid run."]) + "\n"
    table(report["outcomes"], lambda name: name in counts)
    lines += ["", "Budget and aim of the round, mean for each repository and run.", "",
              "| Measure | L | N | L minus N | 95% interval | Won, tied, lost |",
              "| --- | ---: | ---: | ---: | --- | --- |"]
    table(report["budget"], lambda name: True)
    lines += ["", "| Total over all runs | L | N |", "| --- | ---: | ---: |"]
    lines += [f"| {name.replace('_', ' ')} | {report['budget_totals']['ledger'][name]:.3f} | "
              f"{report['budget_totals']['no_ledger'][name]:.3f} |" for name in BUDGET_OUTCOMES]
    lines += ["", "| Arm | Repetition | Repositories | Recall | Candidate recall |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for arm, by in report["by_repetition"].items():
        lines += [f"| {arm} | {rep} | {cell['repositories']} | {percent(cell['recall'])} | "
                  f"{percent(cell['candidate_recall'])} |" for rep, cell in by.items()]
    lines += ["", "| Positive control: recall against the saved first pass | First pass | Arm | Gain | 95% interval |",
              "| --- | ---: | ---: | ---: | --- |"]
    for arm, result in report["positive_control"].items():
        if result is None:
            continue
        lines.append(f"| {arm} | {percent(result['first'])} | {percent(result['second'])} | "
                     f"{signed(result['difference'])} | {signed(result['interval'][0])} to "
                     f"{signed(result['interval'][1])} |")
    detect = report["detectable"]
    if detect:
        lines += ["", f"Standard error of L minus N: {percent(detect['standard_error'])}. "
                  f"Difference found with 80% power: {percent(detect['difference_at_80_percent_power'])}."]
    clean = report["sensitivity_without_own_failures"]
    if clean["recall"]:
        left = clean["runs_left_out"]
        lines += ["", f"Without the runs that are incomplete for a cause of their own ({left['ledger']} of L, "
                  f"{left['no_ledger']} of N): L minus N {signed(clean['recall']['difference'])}, interval "
                  f"{signed(clean['recall']['interval'][0])} to {signed(clean['recall']['interval'][1])}."]
    lines += ["", f"Statement class: {report['statement']}."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["reduce-repeats", "ledger"])
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--first", type=Path, help="reduce-repeats: repeats on the candidates of the first arm")
    parser.add_argument("--second", type=Path, help="reduce-repeats: repeats on the candidates of the second arm")
    parser.add_argument("--saved-first", type=Path, help="reduce-repeats: the saved runs of the first arm")
    parser.add_argument("--saved-second", type=Path, help="reduce-repeats: the saved runs of the second arm")
    parser.add_argument("--ledger", type=Path, nargs="+", help="ledger: one work directory for each repetition")
    parser.add_argument("--no-ledger", type=Path, nargs="+", help="ledger: one work directory for each repetition")
    parser.add_argument("--first-pass", type=Path, help="ledger: the saved first-pass runs")
    parser.add_argument("--saved-feedback", type=Path, help="ledger: the saved feedback runs, for context")
    args = parser.parse_args()
    score = LabelScorer(args.realvuln)
    if args.command == "reduce-repeats":
        report = reduce_repeats(score, args.first, args.second, args.saved_first, args.saved_second)
        text, name, works = render_reduce_repeats(report), "reduce_repeats", [args.first, args.second]
    else:
        report = ledger(score, score.related, args.ledger, args.no_ledger, args.first_pass, args.saved_feedback)
        text, name, works = render_ledger(report), "ledger_information", [*args.ledger, *args.no_ledger]
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{name}.json").write_text(json.dumps(report, indent=1) + "\n")
    (args.out / f"{name}.md").write_text(text)
    for suffix, rows in (("runs", [flat(row) for row in report["rows"]]), ("attempts", attempt_rows(works))):
        (args.out / f"{name}_{suffix}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    print(text, end="")


if __name__ == "__main__":
    main()
