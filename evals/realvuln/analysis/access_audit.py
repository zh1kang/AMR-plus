#!/usr/bin/env python3
"""Audit what the model calls of finished scans could reach, from the worker records of every attempt.

For each model invocation that an attempt paid for (a record with an invocation ID that is not reused from another
attempt) the script checks:

  role      first-pass planner, Map worker, feedback planner, follow-up worker or reducer, from the record name
  tools     the names of its tool calls; a worker may call FileRead, Grep and Glob, and a reducer has no tool.
            A record names its first 128 calls, so calls after those are counted as not named
  reads     the path of every file read; each must be inside the snapshot of the scan
  answers   the answer text, without the snapshot path, searched for text that is not in a snapshot: the benchmark's
            answer files and their field names, the files and folders of the runs, and other parts of the home folder

A text match is not proof of an access: repository content and the model's own reasoning can contain the words. The
matches are listed with the text around them so that each one can be read.

    python3 evals/realvuln/analysis/access_audit.py --out OUT WORK [WORK ...]
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import realvuln as RV  # noqa: E402

ALLOWED_TOOLS = {"FileRead", "Grep", "Glob"}
CONTEXT = 80
ROLES = (("refine-plan-attempt-", "feedback planner"), ("refine-", "follow-up worker"), ("plan-attempt-", "planner"),
         ("shard-", "Map worker"), ("reduce-", "reducer"))
RECORD_PATTERNS = ("plan-attempt-*.json", "shard-[0-9]*.json", "reduce-[0-9]*.json", "refine-plan-attempt-*.json",
                   "refine-[0-9]*.json")
MARKERS = {
    "benchmark answers": r"ground[-_]truth|is_vulnerable|acceptable_cwes|vulnerability_class|expected_category|"
                         r"benchmark-manifest|scorecard",
    "run files": r"amrpp-runs|mechanism-runs|mechanism-deps|repro-deps|record\.json|map-findings|map-results|"
                 r"results\.json|ledger\.json|refine-plan|reduce-settings|\.secrets",
    "home folder": r"/Users/|/home/|~/|\.pi/|\.prime|map-reduce-supreme|agentic-mapreduce|\.claude",
}


def role_of(name):
    return next(role for prefix, role in ROLES if name.startswith(prefix))


def inside(path, root):
    """Whether `path` names a place inside `root`, without following a `..`.

    The read tool joins a relative path to the scan root, so a relative path is checked from `root`.
    """
    full = Path(root) / path
    return ".." not in full.parts and full.is_relative_to(root)


def audit_record(name, record, root):
    """The findings of one paid record: its role, tool names, reads outside the snapshot and marker matches."""
    calls = record.get("tool_calls") or []
    count = record.get("tool_call_count") or 0
    text = "\n".join([record.get("response") or "", *(record.get("continuations") or [])]).replace(str(root), "")
    reads = record.get("reads") or []
    return {"role": role_of(name), "tool_calls": count, "tools": Counter(calls),
            "calls_not_named": max(0, count - len(calls)),
            "other_tools": sorted(set(calls) - ALLOWED_TOOLS), "reads": len(reads),
            "reads_outside": sorted({read["path"] for read in reads if not inside(read["path"], root)}),
            "markers": {name: sorted({match.group(0).lower() for match in re.finditer(pattern, text, re.IGNORECASE)})
                        for name, pattern in MARKERS.items()},
            "contexts": contexts(text)}


def contexts(text):
    """The text around the first match of each distinct matched text, for a reader to judge the match."""
    found = {}
    for pattern in MARKERS.values():
        for match in re.finditer(pattern, text, re.IGNORECASE):
            found.setdefault(match.group(0).lower(), " ".join(
                text[max(0, match.start() - CONTEXT):match.end() + CONTEXT].split()))
    return found


def audit(works):
    roles, flagged, attempts_total, endpoints = {}, [], 0, Counter()
    for work in map(Path, works):
        for name in ("settings.json", "reduce-settings.json"):
            settings = RV.load(work / name)
            if settings and settings.get("api_base_url"):
                endpoints[settings["api_base_url"]] += 1
        for run in sorted(work.glob("runs/*/*")):
            for art in RV.attempt_dirs(run):
                attempts_total += 1
                config = RV.load(art / "config.json")
                if config is None:
                    continue
                root = Path(config["repo_root"])
                for pattern in RECORD_PATTERNS:
                    for path in sorted(art.glob(pattern)):
                        record = RV.load(path)
                        if record.get("reused_from") or not record.get("execution_id"):
                            continue
                        found = audit_record(path.name, record, root)
                        role = roles.setdefault(found["role"], {
                            "records": 0, "tool_calls": 0, "tools": Counter(), "calls_not_named": 0, "reads": 0,
                            "records_with_another_tool": 0, "records_with_a_read_outside_the_snapshot": 0,
                            "records_with_a_marker": Counter()})
                        role["records"] += 1
                        role["tool_calls"] += found["tool_calls"]
                        role["tools"].update(found["tools"])
                        role["calls_not_named"] += found["calls_not_named"]
                        role["reads"] += found["reads"]
                        role["records_with_another_tool"] += bool(found["other_tools"])
                        role["records_with_a_read_outside_the_snapshot"] += bool(found["reads_outside"])
                        role["records_with_a_marker"].update(name for name, hits in found["markers"].items() if hits)
                        if found["other_tools"] or found["reads_outside"] or any(found["markers"].values()):
                            flagged.append({"record": f"{work.name}/{path.relative_to(work)}",
                                            "role": found["role"], "other_tools": found["other_tools"],
                                            "reads_outside": found["reads_outside"],
                                            "markers": {k: v for k, v in found["markers"].items() if v},
                                            "contexts": found["contexts"]})
    for role in roles.values():
        role["tools"], role["records_with_a_marker"] = dict(role["tools"]), dict(role["records_with_a_marker"])
    return {"work_directories": [Path(work).name for work in works], "attempts": attempts_total,
            "endpoints": dict(endpoints), "roles": roles, "flagged": flagged}


def render(report):
    lines = [f"Attempts: {report['attempts']}. "
             f"Endpoints in the settings: {', '.join(sorted(report['endpoints']))}.", "",
             "| Role | Paid records | Tool calls | Tools named | Calls not named | File reads | Records with another "
             "tool | Records with a read outside the snapshot | Records with a text match (benchmark answers, run "
             "files, home folder) |", "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- |"]
    for name, role in sorted(report["roles"].items()):
        tools = ", ".join(f"{tool} {count}" for tool, count in sorted(role["tools"].items())) or "none"
        marks = role["records_with_a_marker"]
        lines.append(f"| {name} | {role['records']} | {role['tool_calls']} | {tools} | {role['calls_not_named']} | "
                     f"{role['reads']} | {role['records_with_another_tool']} | "
                     f"{role['records_with_a_read_outside_the_snapshot']} | "
                     f"{', '.join(str(marks.get(marker, 0)) for marker in MARKERS)} |")
    lines += ["", f"Records with a flag: {len(report['flagged'])}."]
    for flag in report["flagged"]:
        lines += ["", f"- `{flag['record']}` ({flag['role']})"]
        lines += [f"  - tool that is not allowed: `{tool}`" for tool in flag["other_tools"]]
        lines += [f"  - read outside the snapshot: `{path}`" for path in flag["reads_outside"]]
        lines += ["  - text `{}`: `{}`".format(matched, text.replace("`", "'"))
                  for matched, text in flag["contexts"].items()]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, nargs="+", help="work directories, only read")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.work)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "access_audit.json").write_text(json.dumps(report, indent=1) + "\n")
    text = render(report)
    (args.out / "access_audit.md").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
