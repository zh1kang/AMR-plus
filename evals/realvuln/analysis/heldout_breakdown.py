"""Breakdowns of the held-out comparison at 1x the baseline budget: which labels each arm matches, by repository, by
weakness class and across arms, and where the feedback round's gain comes from.

Offline, from finished RealVuln work directories and the RealVuln checkout. No model calls.

Every arm is scored as in the budget curve under the `anchored` rule: the baseline and the feedback arm with their
first replicate, every other arm as the pool of its runs whose summed cost fits one baseline replicate.

- `repositories`: labels, matched labels of the baseline and of the feedback arm, and the best pooled arm.
- `classes`: matched labels by the category, the severity and the primary CWE that RealVuln gives each label.
- `overlap`: labels matched by the baseline and by each pooled arm, and by how many arms.
- `pipeline` (with --runs): signals, shards, shards that ended at their turn limit, files that workers opened, files
  opened without a signal, and findings before and after Reduce, from the full run folders of the baseline.
- `feedback` (with --runs): the investigations and their start files, and each label that the feedback arm gains or
  loses under the `scorer` rule, split by whether the first-pass Map output already matched it.

    python3 evals/realvuln/analysis/heldout_breakdown.py --realvuln REALVULN --work AMR AMR_FB POOLED \
        [--runs AMR_RUNS AMR_FB_RUNS] --out OUT
"""

import argparse
import collections
import json
from pathlib import Path

import budget_curve as BC
from common import HARNESS_ARMS

REFERENCE_ARM = "cc-haiku-single"
MIN_CLASS_LABELS = 12


def matched(evaluator, rows, truth, merge):
    """Ids of the vulnerable labels that `rows` match, after the anchored merge if `merge`."""
    rows = BC.normalized_rows(rows)
    if merge:
        rows = evaluator.merged(rows, evaluator.related)
    return {r.ground_truth_id for r in evaluator.match(rows, truth) if r.classification == "TP"}


def chosen_runs(runs, kind, budget):
    """The runs that stand for an arm at 1x: the first replicate, or the pool that fits the budget."""
    if kind == "pooled":
        return BC.pool(BC.contiguous(runs), budget)[0]
    return [run for run in runs if run["repetition"] == 1]


def label_table(evaluator, records, baseline, fixed):
    """({label id: facts}, {arm: {repo: sorted matched ids}}, {repo: facts}) at 1x under the anchored rule."""
    base = BC.RV.mean_cost_by_repo(r for (repo, arm), runs in records.items() if arm == baseline for r in runs)
    labels, arms, repos = {}, {}, {}
    for (repo, arm), runs in sorted(records.items()):
        if repo not in base:
            continue
        truth, vulnerable = evaluator.truth(repo)
        if repo not in repos:
            repos[repo] = {"language": truth.get("language"), "authorship": truth.get("authorship"),
                           "labels": len(vulnerable)}
            for entry in vulnerable:
                labels[entry["id"]] = {"repo": repo, "cwe": entry["primary_cwe"],
                                       "category": entry.get("expected_category"),
                                       "severity": entry.get("severity")}
        kind = "baseline" if arm == baseline else "fixed" if arm in fixed else "pooled"
        rows = [row for run in chosen_runs(runs, kind, base[repo]) for row in run["_rows"]]
        arms.setdefault(arm, {})[repo] = sorted(matched(evaluator, rows, truth, merge=True))
    return labels, arms, repos


def by_group(labels, found, key, columns):
    """Rows of {group, labels, one count per column}, largest group first."""
    groups = collections.defaultdict(list)
    for label, facts in labels.items():
        groups[facts[key]].append(label)
    return [{"group": group, "labels": len(ids), **{name: sum(i in found[name] for i in ids) for name in columns}}
            for group, ids in sorted(groups.items(), key=lambda item: (-len(item[1]), str(item[0])))]


def overlap(labels, found, baseline, others):
    """Pairwise overlap with the baseline, and labels by the number of `others` plus the baseline that match them."""
    base = found[baseline]
    pairs = [{"arm": arm, "matched": len(found[arm]), "both": len(base & found[arm]),
              "baseline_only": len(base - found[arm]), "arm_only": len(found[arm] - base)} for arm in others]
    same_model = [arm for arm in others if arm != REFERENCE_ARM]
    union = set().union(*(found[arm] for arm in same_model)) if same_model else set()
    counts = collections.Counter(sum(label in found[arm] for arm in [baseline, *same_model]) for label in labels)
    return {"pairs": pairs, "same_model_arms": same_model, "baseline": len(base), "others_union": len(union),
            "baseline_only": len(base - union), "others_only": len(union - base), "union": len(base | union),
            "matched_by_n_arms": [counts[n] for n in range(len(same_model) + 2)]}


def artifacts(run_dir):
    record = BC.load(run_dir / "record.json")
    return record, run_dir / Path(record["artifacts"]).name


def pipeline(run_dir, snapshot):
    """Counts of one baseline run from its full folder. `snapshot` is the prefix of the absolute paths in the read
    traces."""
    record, art = artifacts(run_dir)
    shards = BC.load(art / "shards.json")
    signal_files = {signal["file"] for shard in shards for signal in shard["signals"]}
    opened, at_limit, outcomes = set(), 0, collections.Counter()
    for path in sorted(art.glob("shard-[0-9]*.json")):
        shard = BC.load(path)
        outcomes[shard["outcome"]] += 1
        at_limit += bool(shard.get("wrap_up_ran"))
        opened.update(read["path"].removeprefix(snapshot) for read in shard["reads"] if not read.get("error"))
    return {"selectors": len(BC.load(art / "plan.json")["decomposition"]["selectors"]),
            "signals": sum(len(shard["signals"]) for shard in shards), "signal_files": len(signal_files),
            "shards": len(shards), "shards_accepted": outcomes["accepted"],
            "shards_ended_at_turn_limit": at_limit,
            "files_opened": len(opened), "files_opened_without_signal": len(opened - signal_files),
            "map_findings": len(record["map_findings"]), "final_findings": len(record["findings"])}


def gain_sources(first_final, feedback_final, first_map, new_reports):
    """Each label that the feedback arm gains or loses, by where a matching finding exists. `first_map` holds the
    labels that the first-pass Map output matches, `new_reports` those that a follow-up worker's new finding
    matches."""
    out = collections.Counter()
    for label in feedback_final - first_final:
        if label in new_reports and label not in first_map:
            out["gained_from_follow_up_worker"] += 1
        elif label in first_map and label not in new_reports:
            out["gained_in_first_map_no_follow_up_report"] += 1
        else:
            out["gained_other"] += 1
    for label in first_final - feedback_final:
        out["lost_with_follow_up_report" if label in new_reports else "lost_no_follow_up_report"] += 1
    return dict(out)


def feedback(evaluator, first_dir, feedback_dir):
    """Investigations and gain sources of one feedback run against its first pass, under the `scorer` rule."""
    first, _ = artifacts(first_dir)
    second, art = artifacts(feedback_dir)
    truth, _ = evaluator.truth(first["repo"])
    ledger = BC.load(art / "ledger.json")["ledger"]
    unopened = set(ledger["unread_in_scope"])
    summary, plan = BC.load(art / "refine-summary.json"), BC.load(art / "refine-plan.json")
    investigations = [{"start_files": len(item["start_files"]),
                       "start_files_unopened": sum(f in unopened for f in item["start_files"]),
                       "status": answer["status"], "findings": answer["findings"]}
                      for item, answer in zip(plan["investigations"], summary["questions"])]
    key = lambda row: (row["file"], row["start_line"], row["cwe"])
    first_rows = BC.normalized_rows(first["map_findings"])
    known = {key(row) for row in first_rows}
    new_rows = [row for row in BC.normalized_rows(second["map_findings"]) if key(row) not in known]
    first_map = matched(evaluator, first["map_findings"], truth, merge=False)
    union_map = matched(evaluator, second["map_findings"], truth, merge=False)
    first_final = matched(evaluator, first["findings"], truth, merge=False)
    feedback_final = matched(evaluator, second["findings"], truth, merge=False)
    new_reports = matched(evaluator, new_rows, truth, merge=False) if new_rows else set()
    return {"source_files": ledger["in_scope_files"], "source_files_opened": ledger["read_in_scope"],
            "investigations": investigations, "new_candidate_findings": len(new_rows),
            "matched": {"first_map": len(first_map), "union_map": len(union_map), "first_final": len(first_final),
                        "feedback_final": len(feedback_final)},
            "sources": gain_sources(first_final, feedback_final, first_map, new_reports)}


def totals(rows):
    out = collections.Counter()
    for row in rows:
        out.update({k: v for k, v in row.items() if isinstance(v, int)})
    return dict(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout the runs were scored with")
    parser.add_argument("--work", type=Path, nargs="+", required=True,
                        help="repriced work directories with the baseline, the feedback arm and the pooled arms")
    parser.add_argument("--runs", type=Path, nargs=2, metavar=("BASELINE", "FEEDBACK"),
                        help="full run folders of the baseline and of the feedback arm, for `pipeline` and `feedback`")
    parser.add_argument("--baseline", default="mapreduce", help="arm whose replicate cost is the budget")
    parser.add_argument("--feedback", default="mapreduce-fb", help="arm scored with its first replicate")
    parser.add_argument("--out", type=Path, required=True, help="directory for heldout_breakdown.json")
    args = parser.parse_args()

    evaluator = BC.Evaluator(args.realvuln)
    labels, arms, repos = label_table(evaluator, BC.load_records(args.work), args.baseline, {args.feedback})
    found = {arm: {label for ids in cells.values() for label in ids} for arm, cells in arms.items()}
    pooled = [arm for arm in (*HARNESS_ARMS, *sorted(set(arms) - set(HARNESS_ARMS)))
              if arm in arms and arm not in (args.baseline, args.feedback)]
    same_model = [arm for arm in pooled if arm != REFERENCE_ARM]
    found["any_pooled"] = set().union(*(found[arm] for arm in same_model)) if same_model else set()
    found["any"] = found[args.baseline] | found["any_pooled"]
    columns = [arm for arm in (args.baseline, args.feedback, "delm") if arm in arms] + ["any_pooled", "any"]

    report = {"baseline_arm": args.baseline, "feedback_arm": args.feedback, "labels": len(labels),
              "matched": {arm: len(ids) for arm, ids in sorted(found.items())}, "repositories": {}}
    for repo, facts in sorted(repos.items()):
        share = lambda arm: len(arms[arm].get(repo, ())) / facts["labels"]
        best = max(same_model, key=share) if same_model else None
        report["repositories"][repo] = {
            **facts, **{arm: len(arms[arm].get(repo, ())) for arm in (args.baseline, args.feedback) if arm in arms},
            "best_pooled_arm": best, "best_pooled": len(arms[best].get(repo, ())) if best else None}
    report["classes"] = {key: by_group(labels, found, key, columns) for key in ("category", "severity")}
    report["classes"]["cwe"] = [row for row in by_group(labels, found, "cwe", columns)
                                if row["labels"] >= MIN_CLASS_LABELS]
    report["overlap"] = overlap(labels, found, args.baseline, pooled)
    if args.feedback in found:
        report["overlap"]["feedback_gained"] = len(found[args.feedback] - found[args.baseline])
        report["overlap"]["feedback_lost"] = len(found[args.baseline] - found[args.feedback])

    if args.runs:
        first_root, feedback_root = args.runs
        report["pipeline"], report["feedback"] = {}, {}
        for run_dir in sorted((first_root / "runs" / args.baseline).glob("*-1")):
            repo = BC.load(run_dir / "record.json")["repo"]
            snapshot = str((first_root / "snapshots" / repo).resolve()) + "/"
            report["pipeline"][repo] = pipeline(run_dir, snapshot)
            second = feedback_root / "runs" / args.feedback / run_dir.name
            if (second / "record.json").exists():
                report["feedback"][repo] = feedback(evaluator, run_dir, second)
        report["pipeline_total"] = totals(report["pipeline"].values())
        asked = [item for run in report["feedback"].values() for item in run["investigations"]]
        sources = collections.Counter()
        matched_total = collections.Counter()
        for run in report["feedback"].values():
            sources.update(run["sources"])
            matched_total.update(run["matched"])
        report["feedback_total"] = {
            "investigations": len(asked), "answered": sum(item["status"] == "complete" for item in asked),
            "answered_without_findings": sum(item["status"] == "complete" and not item["findings"]
                                             for item in asked),
            "findings": sum(item["findings"] for item in asked),
            "start_files": sum(item["start_files"] for item in asked),
            "start_files_unopened": sum(item["start_files_unopened"] for item in asked),
            "investigations_all_unopened": sum(item["start_files_unopened"] == item["start_files"]
                                               for item in asked),
            "investigations_all_opened": sum(item["start_files_unopened"] == 0 for item in asked),
            "new_candidate_findings": sum(run["new_candidate_findings"] for run in report["feedback"].values()),
            "source_files": sum(run["source_files"] for run in report["feedback"].values()),
            "source_files_opened": sum(run["source_files_opened"] for run in report["feedback"].values()),
            "matched": dict(matched_total), "sources": dict(sources)}

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "heldout_breakdown.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({key: report[key] for key in ("labels", "matched", "overlap")
                      if key in report}, indent=1))
    for key in ("pipeline_total", "feedback_total"):
        if key in report:
            print(key, json.dumps(report[key], indent=1))


if __name__ == "__main__":
    main()
