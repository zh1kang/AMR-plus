#!/usr/bin/env python3
"""Tables that put several outputs of miss_modes.py side by side: final modes for each cohort and arm with example
traces, the gains and losses of a feedback round, and the operational failures of each work directory.

    report_modes.py --group NAME=ROWS_JSONL[:WORK] ... [--transitions FILE ...] [--operations FILE ...]
                    [--saved-records DIR] [--work-root DIR ...] --out DIR
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import miss_modes as mm  # noqa: E402

# Modes that only differ by what the traces can tell are shown on one line of the comparison.
MERGED = {"not_reported_assigned_read": "not_reported_read_in_assigned_file",
          "not_reported_assigned_read_cut_short": "not_reported_read_in_assigned_file"}
GROUPS = [
    ("No plan", ["no_plan"]),
    ("Flaw not reported, lines not reached", ["not_reported_unread_no_selector_match", "not_reported_unread_other"]),
    ("Flaw not reported, lines read", ["not_reported_incidental_read", "not_reported_read_in_assigned_file"]),
    ("Flaw reported, not scored", ["same_flaw_cwe_not_accepted", "same_flaw_outside_line_tolerance",
                                   "same_flaw_other_anchor", "same_flaw_credited_to_other_label"]),
    ("Flaw reported at Map, dropped by Reduce", ["reduce_dropped_strict_match",
                                                  "reduce_dropped_only_report_of_flaw"]),
    ("Not judged", ["unjudged"]),
]


def share(count, total):
    return f"{100 * count / total:.1f}%" if total else "-"


def load_groups(specs):
    groups = []
    for spec in specs:
        name, _, rest = spec.partition("=")
        path, _, work = rest.partition(":")
        rows = [r for r in mm.read_jsonl(path) if not work or r["work"] == work]
        groups.append({"name": name, "path": path, "rows": rows,
                       "missed": [r for r in rows if r["outcome"] == "missed"]})
    return groups


def mode_of(row):
    return MERGED.get(row.get("final_mode"), row.get("final_mode") or "unjudged")


def comparison(groups):
    out = ["## Final modes, all cohorts and arms", "",
           "Each cell: misses, share of the misses of that column, repositories.", "",
           "| Group | Final mode | " + " | ".join(g["name"] for g in groups) + " |",
           "|---|---|" + "---:|" * len(groups),
           "| | Run-label pairs | " + " | ".join(str(len(g["rows"])) for g in groups) + " |",
           "| | Matched | " + " | ".join(str(len(g["rows"]) - len(g["missed"])) for g in groups) + " |",
           "| | Missed | " + " | ".join(str(len(g["missed"])) for g in groups) + " |"]
    for title, modes in GROUPS:
        sums = []
        for mode in modes:
            cells = []
            for g in groups:
                hit = [r for r in g["missed"] if mode_of(r) == mode]
                cells.append(f"{len(hit)} ({share(len(hit), len(g['missed']))}, {len({r['repo'] for r in hit})})")
            if any(not c.startswith("0 ") for c in cells):
                out.append(f"| {title} | {mode} | " + " | ".join(cells) + " |")
        for g in groups:
            hit = [r for r in g["missed"] if mode_of(r) in modes]
            sums.append(f"**{len(hit)} ({share(len(hit), len(g['missed']))})**")
        if any(not s.startswith("**0 ") for s in sums):
            out.append(f"| {title} | **all** | " + " | ".join(sums) + " |")
    out += ["", "The line not_reported_read_in_assigned_file holds two modes that only full traces can split:", ""]
    out += ["| Final mode | " + " | ".join(g["name"] for g in groups) + " |", "|---|" + "---:|" * len(groups)]
    for mode in ("not_reported_assigned_read", "not_reported_assigned_read_cut_short"):
        cells = []
        for g in groups:
            hit = [r for r in g["missed"] if r.get("final_mode") == mode]
            saved = any(r["source"] == "saved" for r in g["missed"])
            cells.append("not in the saved outputs" if saved else
                         f"{len(hit)} ({share(len(hit), len(g['missed']))}, {len({r['repo'] for r in hit})})")
        out.append(f"| {mode} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def rules():
    out = ["## Rules of the final modes", "", "The checks run in this order, and the first that holds gives the mode.", ""]
    order = ["no_plan", "reduce_dropped_strict_match", "unjudged", "reduce_dropped_only_report_of_flaw",
             "same_flaw_other_anchor", "same_flaw_outside_line_tolerance", "same_flaw_credited_to_other_label",
             "same_flaw_cwe_not_accepted", "not_reported_unread_no_selector_match", "not_reported_unread_other",
             "not_reported_incidental_read", "not_reported_read_in_assigned_file", "not_reported_assigned_read",
             "not_reported_assigned_read_cut_short"]
    for number, mode in enumerate(order, 1):
        out.append(f"{number}. `{mode}` - {mm.FINAL_RULES[mode]}")
    out += ["", "## Rules of the script-decided modes", ""]
    for mode, rule in mm.MODE_RULES.items():
        out.append(f"- `{mode}` - {rule}")
    return "\n".join(out) + "\n"


def trace_path(row, roots, saved_records):
    """The file that holds the evidence of a row: a finding list, a worker record, or the saved record."""
    if row["source"] == "saved":
        return f"{saved_records}/{row['repo']}-{row['rep']}/record.json" if saved_records else "saved record"
    for root in roots:
        run_dir = Path(root) / row["work"] / "runs" / row["arm"] / f"{row['repo']}-{row['rep']}"
        record = mm.load(run_dir / "record.json")
        if record is None:
            continue
        art = mm.resolve_artifacts(Path(root) / row["work"], run_dir, record)
        if art is None:
            return str(run_dir / "record.json")
        reading = row.get("reading") or {}
        if reading.get("finding"):
            stage = "report.json" if (reading.get("judged") or {}).get("in_final") else "map-findings.json"
            return f"{art}/{stage} ({reading['finding']})"
        views = row["evidence"]["map_compatible"] or row["evidence"]["final_compatible"]
        if views and views[0].get("ids"):
            return f"{art}/map-findings.json ({views[0]['ids'][0]})"
        readers = [r for r in row["evidence"]["readers"] if r["assigned_to_file"]] or row["evidence"]["readers"]
        if readers:
            return f"{art}/{readers[0]['worker']}.json"
        return f"{art}/files.json"
    return "run directory not found"


def examples(groups, roots, saved_records, count):
    out = ["## Example traces for each final mode", "",
           f"The first {count} labels of each mode in the order of repository and label, one for each repository "
           "where that is possible.", ""]
    for g in groups:
        out += [f"### {g['name']}", ""]
        by_mode = collections.defaultdict(list)
        for row in sorted(g["missed"], key=lambda r: (r["repo"], r["rep"], r["label"])):
            by_mode[row.get("final_mode") or "unjudged"].append(row)
        for mode in sorted(by_mode, key=lambda m: (-len(by_mode[m]), m)):
            picked, seen = [], set()
            for row in by_mode[mode]:
                if row["repo"] not in seen:
                    picked.append(row)
                    seen.add(row["repo"])
            picked = (picked + [r for r in by_mode[mode] if r not in picked])[:count]
            out.append(f"- `{mode}` ({len(by_mode[mode])})")
            for row in picked:
                digest = ("" if row["source"] == "saved" else
                          f"; digest `{Path(g['path']).parent}/digests/{row['work']}/{row['repo']}-{row['rep']}.txt`")
                out.append(f"  - `{row['label']}` (run {row['rep']}) at `{row['file']}:{row['start']}` - "
                           f"`{trace_path(row, roots, saved_records)}`{digest}")
        out.append("")
    return "\n".join(out) + "\n"


def transition_tables(paths):
    out = []
    for path in paths:
        changes = mm.read_jsonl(path)
        for (parent, work), items in sorted(group(changes).items()):
            gained = [c for c in items if c["final"] == "gained"]
            lost = [c for c in items if c["final"] == "lost"]
            map_gained = [c for c in items if c["map"] == "gained"]
            map_lost = [c for c in items if c["map"] == "lost"]
            out += [f"## Feedback round: {parent} to {work}", "",
                    f"Final report: {len(gained)} labels gained, {len(lost)} lost.",
                    f"Map output before Reduce: {len(map_gained)} labels gained, {len(map_lost)} lost.",
                    f"Of the {len(gained)} final gains, {sum(c['first_pass_matched_at_map'] for c in gained)} were "
                    "strict matches in the Map output of the first pass.", "",
                    "| Gains in the final report by | Value | Labels |", "|---|---|---:|"]
            for key, title in (("origin", "origin of the matching finding"),
                               ("first_pass_reduce_of_that_finding", "first-pass Reduce decision on that finding"),
                               ("first_pass_observed", "first-pass category, observed read"),
                               ("first_pass_assignment", "first-pass category, assignment"),
                               ("first_pass_final_mode", "first-pass final mode")):
                for value, number in sorted(collections.Counter(str(c.get(key)) for c in gained).items()):
                    out.append(f"| {title} | {value} | {number} |")
            out += ["", "| Label | Final | Map | First-pass category | First-pass final mode | Origin or loss |",
                    "|---|---|---|---|---|---|"]
            for c in sorted(items, key=lambda c: (c["final"], c["repo"], c["label"])):
                note = c.get("origin") or (f"second Reduce: {c.get('feedback_reduce_of_first_match')}, now "
                                           f"{c['feedback_observed']}" if c["final"] == "lost" else
                                           f"still {c['feedback_observed']}")
                out.append(f"| {c['label']} | {c['final']} | {c['map']} | {c['first_pass_observed']} | "
                           f"{c.get('first_pass_final_mode') or '-'} | {note} |")
            out.append("")
    return "\n".join(out) + "\n"


def group(changes):
    out = collections.defaultdict(list)
    for change in changes:
        out[(change["parent_work"], change["work"])].append(change)
    return out


def operation_tables(paths):
    runs = []
    for spec in paths:
        prefix, _, path = spec.rpartition("=")
        for run in json.loads(Path(path).read_text()):
            runs.append(dict(run, work=f"{prefix} {run['work']}".strip()))
    by = collections.defaultdict(list)
    for run in runs:
        by[(run["work"], run["arm"])].append(run)
    keys = sorted(by)
    out = ["## Operational failures", "", "| Measure | " + " | ".join(f"{w} / {a}" for w, a in keys) + " |",
           "|---|" + "---:|" * len(keys)]

    def line(title, value):
        out.append(f"| {title} | " + " | ".join(str(value(by[key])) for key in keys) + " |")

    line("Runs", len)
    line("Runs with status complete", lambda rs: sum(r["status"] == "complete" for r in rs))
    line("Runs without a plan in the last attempt", lambda rs: sum(r["failure_outcome"] is not None for r in rs))
    line("Attempts", lambda rs: sum(r["attempts"] for r in rs))
    line("Attempts with status plan_failed", lambda rs: sum(r["plan_failed_attempts"] for r in rs))
    line("Attempts interrupted", lambda rs: sum(r["interrupted_attempts"] for r in rs))
    line("Planner calls", lambda rs: sum(r["planner_calls"] for r in rs))
    line("Plans rejected by validation", lambda rs: sum(r["rejected_plans"] for r in rs))
    line("First-pass shards", lambda rs: sum(r["shards"] for r in rs))
    line("First-pass shards not complete or not accepted", lambda rs: sum(len(r["shards_not_accepted"]) for r in rs))
    line("First-pass shards that ended at the turn limit", lambda rs: sum(r["shards_at_turn_limit"] for r in rs))
    line("Shards with unresolved signals", lambda rs: sum(r["shards_with_unresolved_signals"] for r in rs))
    line("Unresolved signals", lambda rs: sum(r["unresolved_signals"] for r in rs))
    line("Findings rejected as invalid", lambda rs: sum(r["invalid_findings"] for r in rs))
    line("FileRead calls with an error", lambda rs: sum(r["read_errors"] for r in rs))
    line("Reduce groups that failed", lambda rs: sum(len(r["reduce_groups_failed"]) for r in rs))
    line("Findings passed through without a Reduce decision",
         lambda rs: sum(r["reducer_fallback_findings"] or 0 for r in rs))
    line("Requests of this stage", lambda rs: sum(r["requests"] for r in rs))
    line("Requests without usage data", lambda rs: sum(r["requests_without_usage"] for r in rs))
    line("Runs with requests without usage data", lambda rs: sum(r["requests_without_usage"] > 0 for r in rs))
    line("Runs whose record says accounting lower_bound", lambda rs: sum(r["accounting"] == "lower_bound" for r in rs))
    line("Transient retries", lambda rs: sum(r["transient_retries"] for r in rs))

    def feedback(title, value):
        out.append(f"| {title} | " + " | ".join(
            str(value([r["feedback"] for r in by[key] if r.get("feedback")])) if any(
                r.get("feedback") for r in by[key]) else "-" for key in keys) + " |")

    feedback("Feedback rounds", len)
    feedback("Feedback plans accepted", lambda fs: sum((f["planner"] or {}).get("status") == "accepted" for f in fs))
    feedback("Feedback planner attempts", lambda fs: sum((f["planner"] or {}).get("attempts") or 0 for f in fs))
    feedback("Empty feedback plans", lambda fs: sum(f["empty_plan"] for f in fs))
    feedback("Investigations asked", lambda fs: sum(f["asked"] or 0 for f in fs))
    feedback("Investigations skipped for budget", lambda fs: sum(len(f["budget_skipped"]) for f in fs))
    feedback("Investigations not accepted", lambda fs: sum(len(f["not_accepted"]) for f in fs))
    feedback("Investigations that ended at the turn limit", lambda fs: sum(f["at_turn_limit"] for f in fs))
    feedback("Rounds that stopped at the spending cap (cap_hit)", lambda fs: sum(bool(f["cap_hit"]) for f in fs))
    feedback("Rounds that spent more than the cap (over_cap)", lambda fs: sum(bool(f["over_cap"]) for f in fs))
    feedback("Records with within_cap false", lambda fs: sum(f["within_cap"] is False for f in fs))
    out += ["", "### Details", ""]
    for key in keys:
        for run in by[key]:
            name = f"{key[0]} / {run['repo']}-{run['rep']}"
            if run["status"] != "complete":
                out.append(f"- {name}: run status {run['status']}, failure outcome {run['failure_outcome']}.")
            for cause in run["plan_failures"]:
                out.append(f"- {name}: {cause['attempt']} {cause['kind']}: {cause['error']}")
            for shard in run["shards_not_accepted"]:
                out.append(f"- {name}: {shard['id']} {shard['status']}/{shard['outcome']}"
                           f"{' (first pass: ' + shard['parent_outcome'] + ')' if shard.get('parent_outcome') else ''}"
                           f": {shard['error']}")
            for failed in run["reduce_groups_failed"]:
                out.append(f"- {name}: {failed['group']} {failed['status']}/{failed['outcome']}")
            fb = run.get("feedback")
            if fb:
                for skipped in fb["budget_skipped"]:
                    out.append(f"- {name}: {skipped} skipped for budget.")
                for bad in fb["not_accepted"]:
                    out.append(f"- {name}: {bad['id']} {bad['status']}/{bad['outcome']}")
                if fb["over_cap"] or fb["within_cap"] is False:
                    out.append(f"- {name}: feedback spending {fb['cost_usd']:.4f} USD against a cap of "
                               f"{fb['cap_usd']:.4f} USD ({share(fb['cost_usd'], fb['cap_usd'])} of the cap); "
                               f"over_cap={fb['over_cap']}, within_cap={fb['within_cap']}, "
                               f"increment {fb['increment_pct']}% of the first pass.")
    return "\n".join(out) + "\n"


def saved_operations(records):
    out = ["## Operational facts in the saved development records", "",
           "| Run | Status | Failure outcome | Attempts |", "|---|---|---|---:|"]
    total = collections.Counter()
    for path in sorted(Path(records).glob("*/record.json")):
        record = mm.load(path)
        total[record.get("status")] += 1
        if record.get("status") != "complete" or record.get("failure_outcome"):
            out.append(f"| {record['repo']}-{record['repetition']} | {record.get('status')} | "
                       f"{record.get('failure_outcome')} | {len(record.get('attempts') or [])} |")
    out += ["", "Runs by status: " + ", ".join(f"{k} {v}" for k, v in sorted(total.items(), key=str)) + "."]
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--group", action="append", required=True, help="NAME=rows.jsonl[:work]")
    parser.add_argument("--transitions", nargs="*", default=[])
    parser.add_argument("--operations", nargs="*", default=[], help="[PREFIX=]operations.json; the prefix is "
                        "put before the work directory name, to keep apart two directories of the same name")
    parser.add_argument("--saved-records", help="directory with <repo>-<rep>/record.json of the saved cohort")
    parser.add_argument("--work-root", nargs="*", default=[], help="directories that hold the work directories")
    parser.add_argument("--examples", type=int, default=3)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    groups = load_groups(args.group)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "modes.md").write_text("# Final failure modes\n\n" + comparison(groups) + "\n" + rules() + "\n" +
                                  examples(groups, args.work_root, args.saved_records, args.examples))
    if args.transitions:
        (out / "feedback.md").write_text("# Feedback round\n\n" + transition_tables(args.transitions))
    text = "# Operations\n\n"
    if args.operations:
        text += operation_tables(args.operations) + "\n"
    if args.saved_records:
        text += saved_operations(args.saved_records)
    (out / "operations.md").write_text(text)
    print(comparison(groups))


if __name__ == "__main__":
    main()
