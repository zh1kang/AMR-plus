#!/usr/bin/env python3
"""Where and why each RealVuln label is lost in an Agentic MapReduce run. Deterministic: no model call.

Subcommands:
  attribute  read work directories (runs/<arm>/<repo>-<rep>/ with record.json, results.json, map-results.json and
             the artifacts of the last attempt) and write rows.jsonl, tables.md, operations.json, transitions.jsonl
             and, with --digests, one digest per missed label
  saved      the same attribution from saved per-label outputs (records/<arm>/<repo>-<rep>/record.json and
             mapreduce-reads.json), for a campaign whose raw traces are gone

Scoring is the direct scoring of the runs: results.json (findings deduplicated by file, start line and CWE) goes
through RealVuln's own parser and matcher. The matcher is one-to-one and visits findings in file order.

Order of the checks for one label of one run (the first that holds gives the category):
  1 matched                 the strict matcher gave the label a final finding
  2 final_cwe_rejected      the location-only matcher (any CWE, one-to-one) gave it a final finding
  3 map_only                the location-only matcher gave it a Map finding (Map and feedback findings, before Reduce)
  4 no_plan                 the last attempt has no files.json
  then the two definitions split the rest:
  observed read             5 nearby_read_unreported  a recorded FileRead returned a line within TOLERANCE lines of
                                                      an accepted location
                            6 no_read                 no such read; the detail says why (out_of_scope, not_selected,
                                                      not_dispatched, shard_not_finished, lines_not_read)
  assignment                5 not_assigned            no accepted location is in a file with a selector match
                            6 assigned_unfinished     the file has signals, and no shard that holds one is complete
                            7 assigned_unreported     a shard that holds a signal of the file is complete

Checks 1 to 4 and the observed-read split are the logic of the earlier build's miss_breakdown.py. Changes:
  - a read path is made relative to the scan root by text, so the source export need not be on disk;
  - a feedback attempt keeps a failed first-pass shard without its reads, so the parent's record supplies them;
  - reads of feedback workers count as reads;
  - the assignment split, the per-worker read evidence, the Reduce decision of each Map finding and the modes are new.

A read is access to lines, not recognition: FileRead output is recorded; Grep output and the signal evidence in the
worker prompt are not.
"""
import argparse
import collections
import copy
import dataclasses
import hashlib
import json
import os
import posixpath
import re
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

TOLERANCE = 10
ANY_CWE = "CWE-0"
CWE_PATTERN = re.compile(r"(?i)^(?:CWE-)?([1-9][0-9]*)$")
OBSERVED = ["matched", "no_plan", "no_read", "nearby_read_unreported", "final_cwe_rejected", "map_only"]
ASSIGNMENT = ["matched", "no_plan", "not_assigned", "assigned_unfinished", "assigned_unreported",
              "final_cwe_rejected", "map_only"]
# The fine stages of the earlier build's miss_breakdown.py, least progress last.
LEGACY_ORDER = ["found", "wrong_cwe", "reduce_dropped", "read_not_flagged", "lines_not_read", "shard_not_finished",
                "not_dispatched", "not_selected", "out_of_scope", "no_plan"]
OBSERVED_OF_LEGACY = {"found": "matched", "wrong_cwe": "final_cwe_rejected", "reduce_dropped": "map_only",
                      "read_not_flagged": "nearby_read_unreported", "no_plan": "no_plan"}
LABELS = {
    "matched": "Matched",
    "no_plan": "No plan",
    "no_read": "Plan present, no recorded read near an accepted location",
    "nearby_read_unreported": "Nearby read without a location match at Map or in the final report",
    "final_cwe_rejected": "Final location match with a rejected CWE",
    "map_only": "Map location match absent from the final report",
    "not_assigned": "Plan present, no accepted location in an assigned file",
    "assigned_unfinished": "File assigned, no shard of it complete",
    "assigned_unreported": "File assigned and its shard complete, no location match at Map or in the final report",
}
VERDICTS = ("match", "other_anchor", "different_defect", "no_match")
LABEL_NOTES = ("ok", "duplicate", "scope", "questionable")
SCOPE_HINT = re.compile(r"(?i)(^|/)(tests?|__tests__|spec|specs|docs?|documentation|vendor|vendored|third[_-]?party|"
                        r"node_modules|examples?|fixtures?)(/|$)|(^|/)(test_[^/]*|[^/]*_test\.[a-z]+|"
                        r"[^/]*\.(spec|test)\.[a-z]+|(?-i:[^/]*Tests?\.java)|[^/]*\.md)$")
# The token patterns come first. The header pattern needs a scheme with a value or a long token after the name, so
# that prose such as "missing authorization: the endpoint ..." stays readable.
SECRET_PATTERNS = [re.compile(p) for p in (
    r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}", r"\bsk-[A-Za-z0-9_\-]{16,}",
    r"(?i)\b(?:SAIL|OPENAI|ANTHROPIC|DEEPSEEK|AMR|AGENT_CODE)_API_KEY\s*[:=]\s*\S+",
    r"(?i)authorization[\"']?[ \t]*[:=][ \t]*[\"']?(?:(?:bearer|basic|token|digest)[ \t]+[^\s\"']+|"
    r"[A-Za-z0-9+/=._\-]{20,})")]


def load(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, NotADirectoryError):
        return default


def norm_path(path):
    """A repository-relative path as the scorer sees it."""
    path = str(path or "").strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def relative_to_root(path, root):
    """`path` relative to the scan root, by text. None for a path outside the root."""
    path, root = posixpath.normpath(str(path).replace("\\", "/")), posixpath.normpath(str(root).replace("\\", "/"))
    if path == root:
        return ""
    if path.startswith(root + "/"):
        return path[len(root) + 1:]
    return None if path.startswith("/") else norm_path(path)


def merge_ranges(ranges):
    out = []
    for first, last in sorted(ranges):
        if out and first <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], last)
        else:
            out.append([first, last])
    return out


def clip(ranges, low, high):
    return [[max(a, low), min(b, high)] for a, b in ranges if a <= high and b >= low]


def covers(ranges, low, high):
    """Whether merged `ranges` hold every line of [low, high]."""
    return any(a <= low and b >= high for a, b in merge_ranges(ranges))


def locations(label):
    """The primary and the acceptable locations of a label: (file, start, end)."""
    loc = label.get("location") or {}
    out = [(norm_path(label["file"]), loc.get("start_line"), loc.get("end_line"))]
    for alt in label.get("acceptable_locations") or []:
        if alt.get("file"):
            out.append((norm_path(alt["file"]), alt.get("start_line"), alt.get("end_line")))
    return out


def window(start, end):
    """Lines the matcher accepts for a location; None when the location has no start line (any line matches)."""
    if start is None:
        return None
    return start - TOLERANCE, (end if end is not None else start) + TOLERANCE


def line_gap(line, start, end):
    """Lines between a finding's start line and a label's range; 0 inside the range. None without a line."""
    if line is None or start is None:
        return None
    end = end if end is not None else start
    return start - line if line < start else line - end if line > end else 0


def label_gap(label, file, line):
    """The smallest line gap between (file, line) and an accepted location of the label; None in another file."""
    best = None
    for loc_file, start, end in locations(label):
        if loc_file != file:
            continue
        gap = line_gap(line, start, end)
        gap = 0 if gap is None else gap
        best = gap if best is None or gap < best else best
    return best


def json_object(text):
    """The first JSON object in a model answer and the text after it."""
    text = text or ""
    decoder = json.JSONDecoder()
    index = text.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        if isinstance(value, dict):
            return value, text[end:].strip().strip("`").strip()
        index = text.find("{", index + 1)
    return None, text.strip()


def cwe_id(value):
    match = CWE_PATTERN.match(str(value or "").strip())
    return f"CWE-{match.group(1)}" if match else None


class Bench:
    """RealVuln's ground truth, parser and matcher, imported from a checkout that is only read."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        if not (self.root / "benchmark-manifest.json").exists():
            raise SystemExit(f"No benchmark-manifest.json in {self.root}")
        sys.path.insert(0, str(self.root))
        from parsers import get_parser
        from scorer.matcher import is_non_scoring, load_ground_truth, match_findings
        self.get_parser, self.is_non_scoring = get_parser, is_non_scoring
        self.load_ground_truth, self.match = load_ground_truth, match_findings
        self._truth = {}

    def truth(self, repo):
        if repo not in self._truth:
            self._truth[repo] = self.load_ground_truth(str(self.root / "ground-truth" / repo / "ground-truth.json"))
        return self._truth[repo]

    def labels(self, repo):
        """Scoring labels: vulnerable and not non-scoring, as the scorecard counts them."""
        return [f for f in self.truth(repo)["findings"] if f.get("is_vulnerable") and not self.is_non_scoring(f)]

    def parse(self, results_path, arm):
        return self.get_parser(arm).parse(str(results_path))

    def strict(self, repo, findings):
        """label id -> index of the finding the strict matcher gave it, and finding index -> (class, label id)."""
        return self._assign(self.match(findings, self.truth(repo)), findings)

    def located(self, repo, findings):
        """The earlier build's location-only match: every CWE accepted, still one-to-one."""
        relaxed = copy.deepcopy(self.truth(repo))
        for entry in relaxed["findings"]:
            entry["acceptable_cwes"] = [*entry["acceptable_cwes"], ANY_CWE]
        return self._assign(self.match([dataclasses.replace(f, cwe=ANY_CWE) for f in findings], relaxed), findings)

    @staticmethod
    def _assign(results, findings):
        by_rule = {f.rule_id: i for i, f in enumerate(findings)}
        labels, rows = {}, {}
        for r in results:
            if r.scanner_finding is None:
                continue
            index = by_rule[r.scanner_finding.rule_id]
            rows[index] = (r.classification, r.ground_truth_id)
            if r.classification == "TP":
                labels[r.ground_truth_id] = index
        return labels, rows


def normalize(items):
    """The runner's deduplication by file, start line and CWE, without its snapshot checks (file exists, line in
    the file). Used only for saved records, where the check against the recorded score catches a difference."""
    rows, seen = [], set()
    for item in items or []:
        path = norm_path(item.get("file"))
        cwe = cwe_id(item.get("cwe"))
        try:
            start = int(item.get("start_line"))
            end = int(item.get("end_line") if item.get("end_line") is not None else start)
        except (TypeError, ValueError):
            continue
        if not path or not cwe or start < 1 or (path, start, cwe) in seen:
            continue
        seen.add((path, start, cwe))
        rows.append({"file": path, "start_line": start, "end_line": max(start, end), "cwe": cwe,
                     "title": str(item.get("title") or "")[:300]})
    rows.sort(key=lambda r: (r["file"], r["start_line"], r["cwe"], r["end_line"], r["title"]))
    return rows


def semgrep(rows, arm):
    return {"results": [{"check_id": f"{arm}.{index:04d}", "path": row["file"], "start": {"line": row["start_line"]},
                         "end": {"line": row["end_line"]},
                         "extra": {"message": row["title"], "severity": "", "metadata": {"cwe": [row["cwe"]]}}}
                        for index, row in enumerate(rows)]}


def scored_findings(bench, arm, path=None, rows=None):
    """Findings as the scorer parses them, from a results file or from rows written to a temporary one."""
    if path is not None and Path(path).exists():
        return bench.parse(path, arm)
    if rows is None:
        return []
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp) / "results.json"
        target.write_text(json.dumps(semgrep(rows, arm)))
        return bench.parse(target, arm)


def detailed(findings):
    """Map (file, start line, CWE) of a scored finding to the findings of report.json or map-findings.json."""
    index = collections.defaultdict(list)
    for item in findings or []:
        span = item.get("line_range") or [None, None]
        index[(norm_path(item.get("file")), span[0], cwe_id(item.get("cwe")))].append(item)
    return index


def resolve_artifacts(work, run_dir, record):
    """The last attempt's directory: the recorded path, or the same attempt under this run directory."""
    recorded = record.get("artifacts")
    if not recorded:
        return None
    for candidate in (Path(recorded), Path(work) / recorded, Path(run_dir) / Path(recorded).name):
        if candidate.is_dir():
            return candidate
    return None


def worker_record(path, root, kind):
    data = load(path, {}) or {}
    reads = collections.defaultdict(list)
    truncated = errors = 0
    for item in (data.get("reads") or []) + ((data.get("checkpoint") or {}).get("reads") or []):
        if item.get("error"):
            errors += 1
            continue
        if item.get("first_line") is None:
            continue
        rel = relative_to_root(item["path"], root) if root else norm_path(item["path"])
        if rel is None:
            continue
        truncated += bool(item.get("truncated"))
        reads[rel].append([item["first_line"], item.get("last_line") or item["first_line"]])
    answer, notes = json_object(data.get("response"))
    return {"id": Path(path).stem, "kind": kind, "status": data.get("status"), "outcome": data.get("outcome"),
            "error": data.get("error"), "turns_used": data.get("turns_used"), "wrap_up_ran": data.get("wrap_up_ran"),
            "tool_call_count": data.get("tool_call_count"), "invalid_findings": data.get("invalid_findings"),
            "unresolved_candidates": data.get("unresolved_candidates") or [],
            "reads": {p: merge_ranges(r) for p, r in reads.items()}, "read_errors": errors,
            "reads_truncated": truncated, "answer": answer, "notes": notes}


def reduce_decisions(art):
    """What Reduce did to each Map finding: accepted, rejected with its reason, or no decision (the group's call
    failed, so its findings pass through)."""
    decisions, failed = {}, []
    for path in sorted(Path(art).glob("reduce-*.json")):
        data = load(path, {}) or {}
        answer, _ = json_object(data.get("response"))
        if data.get("status") != "complete" or not answer:
            failed.append({"group": path.stem, "status": data.get("status"), "outcome": data.get("outcome")})
            continue
        for finding_id in answer.get("accepted") or []:
            decisions[finding_id] = {"decision": "accepted", "group": path.stem}
        for finding_id, reason in (answer.get("rejections") or {}).items():
            reason = str(reason).strip()
            kept = None
            if reason[:12].lower() == "duplicate of" and reason[12:].split():
                kept = re.sub(r"^[^\w-]+|[^\w-]+$", "", reason[12:].split()[0])
            decisions[finding_id] = {"decision": "rejected_duplicate" if kept else "rejected_other", "reason": reason,
                                     "kept": kept, "group": path.stem}
    return decisions, failed


def empty_run(work, arm, record, source):
    return {"work": str(work), "arm": arm, "repo": record["repo"], "rep": record.get("repetition", 1),
            "run_dir": None, "source": source, "status": record.get("status"), "record": record, "art": None,
            "plan": False, "files": {}, "signals": {}, "workers": {}, "questions": {}, "map_detail": {},
            "final_detail": {}, "reduce": {}, "reduce_failed": [], "selectors": {}, "by_id": {}, "final_ids": set()}


def load_trace_run(bench, work, arm, run_dir):
    """Everything the attribution needs from one run directory."""
    work, run_dir = Path(work), Path(run_dir)
    record = load(run_dir / "record.json")
    if record is None:
        return None
    run = empty_run(work, arm, record, "traces")
    repo = run["repo"]
    run["run_dir"] = str(run_dir)
    run["final"] = scored_findings(bench, arm, run_dir / "results.json", normalize(record.get("findings")))
    run["map"] = scored_findings(bench, arm, run_dir / "map-results.json", normalize(record.get("map_findings")))
    art = resolve_artifacts(work, run_dir, record)
    if art is None:
        return run
    run["art"] = str(art)
    config = load(art / "config.json", {}) or {}
    root = config.get("repo_root") or str(work / "snapshots" / repo)
    run["root"] = root
    files = load(art / "files.json")
    if files is not None:
        run["plan"] = True
        run["files"] = {norm_path(f["path"]): f["status"] for f in files}
    plan = load(art / "plan.json", {}) or {}
    for selector in ((plan.get("decomposition") or {}).get("selectors") or []):
        run["selectors"][selector.get("id")] = selector.get("purpose")
    for batch in load(art / "shards.json", []) or []:
        for number, signal in enumerate(batch.get("signals") or [], 1):
            run["signals"].setdefault(norm_path(signal["file"]), []).append(
                {"shard": batch["id"], "candidate": number, "line": signal.get("line"),
                 "selector": signal.get("selector_id")})
    for path in sorted(art.glob("shard-*.json")):
        run["workers"][path.stem] = worker_record(path, root, "map")
    for path in sorted(art.glob("refine-[0-9]*.json")):
        run["workers"][path.stem] = worker_record(path, root, "feedback")
    summary = load(art / "refine-summary.json", {}) or {}
    for question in summary.get("questions") or []:
        run["questions"][question.get("shard_id")] = question
    parent = record.get("refinement_of")
    if parent:
        run["parent_dir"] = parent
        parent_record = load(Path(parent) / "record.json") or {}
        parent_art = resolve_artifacts(Path(parent).parents[2], parent, parent_record) if parent_record else None
        for worker_id, worker in run["workers"].items():
            if worker["kind"] == "map" and worker["status"] != "complete" and not worker["reads"] and parent_art:
                original = worker_record(parent_art / f"{worker_id}.json", root, "map")
                worker["reads"], worker["parent_status"] = original["reads"], original["status"]
                worker["parent_outcome"] = original["outcome"]
    map_findings = load(art / "map-findings.json", []) or []
    final_findings = (load(art / "report.json", {}) or {}).get("findings") or []
    run["map_detail"], run["final_detail"] = detailed(map_findings), detailed(final_findings)
    run["by_id"] = {f.get("id"): f for f in map_findings}
    run["final_ids"] = {f.get("id") for f in final_findings}
    run["reduce"], run["reduce_failed"] = reduce_decisions(art)
    return run


def load_saved_run(bench, record, reads_entry, arm="mapreduce", work="saved"):
    """A run from a saved record and its entry of mapreduce-reads.json: selected files and merged read ranges of all
    Map workers. Shard status, per-worker reads and Reduce decisions are not in the saved outputs."""
    reads_entry = reads_entry or {}
    selected = set(map(norm_path, reads_entry.get("selected_files") or []))
    run = empty_run(work, arm, record, "saved")
    run.update(plan=bool(selected), files={p: "selected" for p in selected}, signals={p: [] for p in selected},
               final=scored_findings(bench, arm, rows=normalize(record.get("findings"))),
               map=scored_findings(bench, arm, rows=normalize(record.get("map_findings"))))
    if reads_entry.get("reads"):
        run["workers"]["all-map-workers"] = {
            "id": "all-map-workers", "kind": "map", "status": None, "outcome": None, "error": None,
            "turns_used": None, "wrap_up_ran": None, "unresolved_candidates": [], "answer": None, "notes": "",
            "reads": {norm_path(p): [list(r) for r in ranges] for p, ranges in reads_entry["reads"].items()}}
    return run


def finding_view(run, label, finding, stage, gap, strict_rows, index):
    """One scored finding near a label, with what the artifacts say about it."""
    accepted = set(label["acceptable_cwes"])
    view = {"stage": stage, "file": finding.file, "start": finding.line, "cwe": finding.cwe, "gap": gap,
            "cwe_accepted": finding.cwe in accepted, "title": (finding.message or "")[:200]}
    if strict_rows is not None:
        classification, matched = strict_rows.get(index, (None, None))
        view["strict"] = classification
        view["strict_label"] = matched if classification == "TP" else None
    detail = run["final_detail" if stage == "final" else "map_detail"].get((finding.file, finding.line, finding.cwe))
    if detail:
        view["ids"] = [d.get("id") for d in detail]
        view["shards"] = sorted({d.get("shard_id") for d in detail if d.get("shard_id")})
        view["end"] = max((d.get("line_range") or [0, 0])[1] or 0 for d in detail) or None
        if stage == "map":
            view["in_final"] = any(d.get("id") in run["final_ids"] for d in detail)
            view["reduce"] = []
            for d in detail:
                decision = dict(run["reduce"].get(d.get("id")) or {"decision": "no_decision"}, id=d.get("id"))
                kept = run["by_id"].get(decision.get("kept"))
                if kept:
                    span = kept.get("line_range") or [None, None]
                    kept_file, kept_cwe = norm_path(kept.get("file")), cwe_id(kept.get("cwe"))
                    kept_gap = label_gap(label, kept_file, span[0])
                    decision["kept_finding"] = {
                        "file": kept_file, "start": span[0], "end": span[1], "cwe": kept_cwe, "gap": kept_gap,
                        "cwe_accepted": kept_cwe in accepted, "in_final": kept.get("id") in run["final_ids"],
                        "compatible": kept_gap is not None and kept_gap <= TOLERANCE}
                view["reduce"].append(decision)
    return view


def near_findings(run, label, findings, stage, strict_rows):
    """Scored findings in the label's files: (within TOLERANCE, others), nearest first."""
    views = []
    for index, finding in enumerate(findings):
        gap = label_gap(label, finding.file, finding.line)
        if gap is not None:
            views.append(finding_view(run, label, finding, stage, gap, strict_rows, index))
    views.sort(key=lambda v: (v["gap"], not v["cwe_accepted"], v["start"] or 0, v["cwe"]))
    return [v for v in views if v["gap"] <= TOLERANCE], [v for v in views if v["gap"] > TOLERANCE]


def read_evidence(run, label):
    """Which workers have a recorded read within TOLERANCE lines of an accepted location."""
    readers = []
    files = {file for file, _, _ in locations(label)}
    for worker_id, worker in run["workers"].items():
        hit, full = [], False
        for file, start, end in locations(label):
            ranges = worker["reads"].get(file)
            if not ranges:
                continue
            span = window(start, end)
            if span is None:
                hit += ranges[:4]
                full = True
                continue
            near = clip(ranges, *span)
            if near:
                hit += near
                full = full or covers(ranges, start, end if end is not None else start)
        if not hit:
            continue
        if run["source"] == "saved":
            assigned = None  # The saved outputs merge the reads of all workers.
        elif worker["kind"] == "map":
            assigned = any(s["shard"] == worker_id for file in files for s in run["signals"].get(file, []))
        else:
            assigned = bool(files & set(map(norm_path, (run["questions"].get(worker_id) or {}).get("start_files", []))))
        readers.append({"worker": worker_id, "kind": worker["kind"], "assigned_to_file": assigned, "ranges": hit[:6],
                        "covers_label_lines": full, "status": worker["status"], "outcome": worker["outcome"],
                        "turns_used": worker["turns_used"], "wrap_up_ran": worker["wrap_up_ran"]})
    return readers


def legacy_stage_at(run, file, start, end):
    """The earlier build's stage of one location, in its order of checks."""
    if not run["plan"]:
        return "no_plan"
    span = window(start, end)
    for worker in run["workers"].values():
        ranges = worker["reads"].get(file)
        if ranges and (span is None or clip(ranges, *span)):
            return "read"
    status = run["files"].get(file)
    if run["source"] == "saved":
        # The saved outputs list only the selected files; the saved stage file splits the others.
        return "lines_not_read" if status == "selected" else "not_selected"
    if status is None or status == "outside_scope":
        return "out_of_scope"
    if status != "selected":
        return "not_selected"
    ran = [run["workers"][i] for i in {s["shard"] for s in run["signals"].get(file, [])} if i in run["workers"]]
    if not ran:
        return "not_dispatched"
    if not any(w["status"] == "complete" for w in ran):
        return "shard_not_finished"
    return "lines_not_read"


def assignment_evidence(run, label):
    """The plan's view of the label: the best status of its files, the signals near it and their shards."""
    rank = {"selected": 0, "no_match": 1, "outside_scope": 3, None: 4}
    best = None
    for file, start, end in locations(label):
        status = run["files"].get(file)
        signals = run["signals"].get(file, [])
        distances = [0 if start is None or s["line"] is None else line_gap(s["line"], start, end) for s in signals]
        near = [s for s, d in zip(signals, distances) if d <= TOLERANCE]
        entry = {"file": file, "file_status": status, "signals_in_file": len(signals),
                 "signals_near": len(near), "nearest_signal_gap": min(distances) if distances else None,
                 "shards": sorted({s["shard"] for s in signals}), "shards_near": sorted({s["shard"] for s in near}),
                 "selectors_near": sorted({s["selector"] for s in near if s.get("selector")})}
        key = (rank.get(status, 2), -len(near))
        if best is None or key < best[0]:
            best = (key, entry)
    entry = best[1]
    entry["assigned"] = entry["file_status"] == "selected"
    workers = [run["workers"][s] for s in entry["shards"] if s in run["workers"]]
    shown = [w for w in workers if w["id"] in entry["shards_near"]] or workers[:6]
    entry["shard_states"] = [{"id": w["id"], "status": w["status"], "outcome": w["outcome"],
                              "turns_used": w["turns_used"], "wrap_up_ran": w["wrap_up_ran"],
                              "unresolved_candidates": w["unresolved_candidates"]} for w in shown[:8]]
    entry["shard_complete"] = any(w["status"] == "complete" for w in workers) if workers else None
    return entry


def neighbours(label, labels, strict_labels):
    """Other scoring labels whose accepted lines come within TOLERANCE of this label's, with their match state."""
    out = []
    for other in labels:
        if other["id"] == label["id"]:
            continue
        for file, start, end in locations(other):
            gap = label_gap(label, file, start)
            if gap is not None and gap <= TOLERANCE:
                out.append({"label": other["id"], "start": start, "end": end, "primary_cwe": other.get("primary_cwe"),
                            "matched": other["id"] in strict_labels,
                            "shares_cwe": bool(set(other["acceptable_cwes"]) & set(label["acceptable_cwes"]))})
                break
    return out


def fingerprint(final_near, final_far, map_near, map_far, mentions):
    """A hash of the finding evidence a reader sees for one label, so that a judgment can be reused for a run with
    the same evidence."""
    parts = [(v["stage"], v["file"], v["start"], v["cwe"], v.get("in_final"))
             for v in final_near + final_far + map_near + map_far]
    parts += [("mention", norm_path(f.get("file")), str(f.get("line_range")), f.get("cwe")) for f in mentions]
    return hashlib.sha256(json.dumps(sorted(map(str, parts))).encode()).hexdigest()[:16]


def other_anchor_candidates(run, label):
    """Final findings in other files whose text names the label's file."""
    files = {f for f, _, _ in locations(label)}
    names = {posixpath.basename(f) for f in files}
    stems = {n.rsplit(".", 1)[0] for n in names if len(n.rsplit(".", 1)[0]) >= 6}
    out = []
    for findings in run["final_detail"].values():
        for finding in findings:
            if norm_path(finding.get("file")) in files:
                continue
            text = " ".join(str(finding.get(k) or "") for k in ("title", "root_cause", "evidence"))
            if any(n in text for n in names) or any(re.search(rf"\b{re.escape(s)}\b", text) for s in stems):
                out.append(finding)
    return sorted(out, key=lambda f: (norm_path(f.get("file")), str(f.get("line_range")), str(f.get("id"))))


def attribute_run(bench, run, saved_stage=None):
    """One row for each scoring label of the run."""
    repo = run["repo"]
    labels = bench.labels(repo)
    strict_labels, strict_rows = bench.strict(repo, run["final"])
    map_strict, map_rows = bench.strict(repo, run["map"])
    located_final, _ = bench.located(repo, run["final"])
    located_map, _ = bench.located(repo, run["map"])
    recorded = (run["record"].get("scores") or {}).get("final", {}).get("matched_labels")
    rows = []
    for label in labels:
        lid = label["id"]
        loc = label.get("location") or {}
        final_near, final_far = near_findings(run, label, run["final"], "final", strict_rows)
        map_near, map_far = near_findings(run, label, run["map"], "map", map_rows)
        readers = read_evidence(run, label)
        plan = assignment_evidence(run, label) if run["plan"] else {"assigned": False, "file_status": None}
        if lid in strict_labels:
            legacy = "found"
        elif lid in located_final:
            legacy = "wrong_cwe"
        elif lid in located_map:
            legacy = "reduce_dropped"
        else:
            stages = [legacy_stage_at(run, *location) for location in locations(label)]
            legacy = "read_not_flagged" if "read" in stages else min(stages, key=LEGACY_ORDER.index)
            if run["source"] == "saved" and legacy not in ("read_not_flagged", "no_plan") and saved_stage:
                legacy = saved_stage.get((repo, run["rep"], lid), legacy)
        observed = OBSERVED_OF_LEGACY.get(legacy, "no_read")
        if observed in ("matched", "final_cwe_rejected", "map_only", "no_plan"):
            assignment = observed
        elif not plan["assigned"]:
            assignment = "not_assigned"
        elif plan.get("shard_complete") is False:
            assignment = "assigned_unfinished"
        else:
            assignment = "assigned_unreported"
        overlap = [v for v in final_far + map_far
                   if v.get("end") and any(v["file"] == f and s is not None and v["start"] < s <= v["end"]
                                           for f, s, _ in locations(label))]
        mentions = other_anchor_candidates(run, label)
        evidence = {
            "plan_present": run["plan"], "plan": plan,
            "read_near": bool(readers), "readers": readers[:8], "reader_count": len(readers),
            "read_label_lines": any(r["covers_label_lines"] for r in readers),
            "read_by_assigned_worker": (None if run["source"] == "saved" else
                                        any(r["assigned_to_file"] for r in readers)),
            "read_by_signal_holder_near": any(r["worker"] in plan.get("shards_near", []) for r in readers),
            "read_by_feedback_worker": any(r["kind"] == "feedback" for r in readers),
            "final_compatible": final_near[:6], "final_nearest_outside": final_far[:3],
            "map_compatible": map_near[:8], "map_nearest_outside": map_far[:3],
            "overlap_from_outside": overlap[:3], "other_file_mentions": len(mentions),
            "strict_at_map": lid in map_strict, "located_final": lid in located_final,
            "located_map": lid in located_map, "neighbours": neighbours(label, labels, strict_labels)[:6],
            "scope_hint": bool(SCOPE_HINT.search(norm_path(label["file"]))),
            "fingerprint": fingerprint(final_near, final_far, map_near, map_far, mentions),
        }
        rows.append({
            "work": run["work"], "arm": run["arm"], "repo": repo, "rep": run["rep"], "run_status": run["status"],
            "source": run["source"], "label": lid, "file": norm_path(label["file"]), "start": loc.get("start_line"),
            "end": loc.get("end_line"), "primary_cwe": label.get("primary_cwe"),
            "accepted_cwes": label["acceptable_cwes"], "vulnerability_class": label.get("vulnerability_class"),
            "outcome": "matched" if legacy == "found" else "missed", "legacy_stage": legacy,
            "observed": observed, "assignment": assignment,
            "score_check": None if recorded is None else (lid in recorded) == (lid in strict_labels),
            "evidence": evidence})
    for row in rows:
        row["mode"] = script_mode(row) if row["outcome"] == "missed" else "matched"
    return rows


# ---------------------------------------------------------------------------------------------------------------------
# Modes


def reduce_fate(views):
    """What Reduce did to the Map findings in `views`: the decision that keeps most, first."""
    kinds = {d["decision"] for v in views for d in v.get("reduce", [])}
    for kind in ("no_decision", "accepted", "rejected_duplicate", "rejected_other"):
        if kind in kinds:
            return kind
    return "unknown"


def read_mode(row):
    """How the label's lines were reached, for a miss without a location match of its own."""
    ev = row["evidence"]
    plan = ev["plan"]
    if not ev["read_near"]:
        if row["source"] == "saved":
            return {"not_selected": "unread_no_selector_match", "out_of_scope": "unread_out_of_scope",
                    "lines_not_read": "unread_assigned_lines_not_read"}.get(row["legacy_stage"],
                                                                           "unread_" + row["legacy_stage"])
        if plan.get("file_status") in (None, "outside_scope"):
            return "unread_out_of_scope"
        if plan.get("file_status") != "selected":
            return "unread_no_selector_match"
        if plan.get("shard_complete") is False:
            return "unread_shard_unfinished"
        return "unread_assigned_lines_not_read"
    if not plan.get("assigned"):
        return "read_in_unassigned_file"
    if row["source"] == "saved":
        return "read_in_assigned_file"
    if not ev["read_by_assigned_worker"]:
        return "read_only_by_unassigned_worker"
    complete = [r for r in ev["readers"] if r["assigned_to_file"] and r["status"] == "complete"]
    if not complete:
        return "read_assigned_worker_unfinished"
    if all(r["wrap_up_ran"] for r in complete):
        return "read_assigned_worker_at_turn_limit"
    return "read_assigned_worker_complete"


def script_mode(row):
    """The mode a script decides for a miss, inside its observed-read category. MODE_RULES states each rule."""
    ev = row["evidence"]
    category = row["observed"]
    if category == "no_plan":
        return "no_plan"
    final, at_map = ev["final_compatible"], ev["map_compatible"]
    if ev["strict_at_map"]:
        fate = reduce_fate([v for v in at_map if v.get("strict_label") == row["label"]])
        return {"rejected_duplicate": "reduce_dropped_strict_match_as_duplicate",
                "rejected_other": "reduce_dropped_strict_match_as_unsupported",
                "no_decision": "reduce_dropped_strict_match_no_decision",
                "accepted": "reduce_merged_neighbour_labels_finding"}.get(fate, "reduce_dropped_strict_match")
    if category == "final_cwe_rejected":
        if any(v["cwe_accepted"] for v in final):
            return "final_accepted_cwe_credited_to_other_label"
        if final and all(v.get("strict") == "TP" for v in final):
            return "final_near_is_other_labels_match"
        return "final_near_rejected_cwe"
    if final:
        return "final_near_credited_to_other_label"
    if category == "map_only":
        fate = reduce_fate(at_map)
        return {"rejected_duplicate": "map_rejected_cwe_dropped_as_duplicate",
                "rejected_other": "map_rejected_cwe_dropped_as_unsupported"}.get(fate, "map_rejected_cwe_dropped")
    if category == "nearby_read_unreported":
        if at_map:
            return "map_near_credited_to_other_label"
        if ev["overlap_from_outside"]:
            return "reported_range_covers_label_start_outside"
    return read_mode(row)


MODE_RULES = {
    "no_plan": "The last attempt of the run has no files.json: the planner gave no valid plan.",
    "reduce_dropped_strict_match_as_duplicate": "The strict matcher gives the label a finding of the Map output, and "
        "Reduce rejected that finding as a duplicate of a finding that does not match the label.",
    "reduce_dropped_strict_match_as_unsupported": "The strict matcher gives the label a finding of the Map output, "
        "and Reduce rejected that finding for a reason other than a duplicate.",
    "reduce_dropped_strict_match_no_decision": "The strict matcher gives the label a finding of the Map output that "
        "has no Reduce decision.",
    "reduce_merged_neighbour_labels_finding": "The strict matcher gives the label a finding of the Map output that "
        "Reduce accepted, and Reduce rejected the Map finding of a neighbour label as its duplicate; in the final "
        "report the one-to-one matcher gives the one finding left to the neighbour label.",
    "reduce_dropped_strict_match": "The strict matcher gives the label a finding of the Map output that is absent "
        "from the final report; the Reduce decision is not in the saved outputs.",
    "final_accepted_cwe_credited_to_other_label": "A final finding within 10 lines has an accepted CWE, and the "
        "one-to-one matcher gave every such finding to another label.",
    "final_near_is_other_labels_match": "Every final finding within 10 lines has a CWE the label rejects and is the "
        "strict match of another label.",
    "final_near_rejected_cwe": "A final finding within 10 lines has a CWE the label rejects and is the strict match "
        "of no label.",
    "map_rejected_cwe_dropped_as_duplicate": "Only Map findings are within 10 lines, each with a CWE the label "
        "rejects, and Reduce rejected them as duplicates.",
    "map_rejected_cwe_dropped_as_unsupported": "Only Map findings are within 10 lines, each with a CWE the label "
        "rejects, and Reduce rejected them for a reason other than a duplicate.",
    "map_rejected_cwe_dropped": "Only Map findings are within 10 lines, each with a CWE the label rejects; the "
        "Reduce decision is not in the saved outputs.",
    "final_near_credited_to_other_label": "A final finding is within 10 lines, and the one-to-one location-only "
        "matcher gave every such finding to another label.",
    "map_near_credited_to_other_label": "A Map finding is within 10 lines and none is in the final report there; "
        "the one-to-one location-only matcher gave every such Map finding to another label.",
    "reported_range_covers_label_start_outside": "A finding's line range covers the label's first line, and the "
        "finding starts more than 10 lines before it.",
    "read_in_unassigned_file": "A worker read within 10 lines of the label in a file that no selector matched.",
    "read_only_by_unassigned_worker": "The file has signals, and only workers without a signal (or a feedback start "
        "file) in it read within 10 lines of the label.",
    "read_assigned_worker_unfinished": "The assigned workers that read within 10 lines of the label did not complete.",
    "read_assigned_worker_at_turn_limit": "Every complete assigned worker that read within 10 lines of the label "
        "ended at its turn limit (the wrap-up turn ran).",
    "read_assigned_worker_complete": "A complete assigned worker read within 10 lines of the label inside its turn "
        "limit.",
    "read_in_assigned_file": "A worker read within 10 lines of the label in a file with a selector match (saved "
        "outputs: the worker is not known).",
    "unread_out_of_scope": "No recorded read near the label; the plan's scope excludes the file.",
    "unread_no_selector_match": "No recorded read near the label; the file is in scope and no selector matched it.",
    "unread_shard_unfinished": "No recorded read near the label; the file has signals and no shard of it completed.",
    "unread_assigned_lines_not_read": "No recorded read near the label; a shard of the file completed.",
}

FINAL_RULES = {
    "no_plan": "Script. The run has no plan.",
    "reduce_dropped_strict_match": "Script. The label is a strict match in the Map output and not in the final "
        "report.",
    "reduce_dropped_only_report_of_flaw": "Reader. The only finding that describes the labelled flaw is a Map finding "
        "that is not a strict match and that Reduce dropped.",
    "same_flaw_cwe_not_accepted": "Reader. A final finding within 10 lines describes the labelled flaw; its CWE is "
        "outside the accepted set.",
    "same_flaw_credited_to_other_label": "Reader. A final finding within 10 lines with an accepted CWE describes the "
        "labelled flaw; the one-to-one matcher gave it to another label.",
    "same_flaw_outside_line_tolerance": "Reader. A final finding in the label's file describes the labelled flaw in "
        "the label's code; it starts more than 10 lines from the label.",
    "same_flaw_other_anchor": "Reader. A final finding describes the labelled flaw at other code: a caller, a route, "
        "a configuration or another file.",
    "not_reported_unread_no_selector_match": "Reader and script. No finding describes the flaw; no recorded read "
        "near the label; no selector matched the file.",
    "not_reported_unread_other": "Reader and script. No finding describes the flaw; no recorded read near the label; "
        "the file is out of scope, or its shard did not finish, or the shard did not read the lines.",
    "not_reported_incidental_read": "Reader and script. No finding describes the flaw; the only reads near the label "
        "are by workers that held no signal in the file.",
    "not_reported_assigned_read": "Reader and script. No finding describes the flaw; a complete assigned worker read "
        "near the label inside its turn limit.",
    "not_reported_assigned_read_cut_short": "Reader and script. No finding describes the flaw; the assigned workers "
        "that read near the label ended at the turn limit or did not complete.",
    "not_reported_read_in_assigned_file": "Reader and script. No finding describes the flaw; a worker read near the "
        "label in an assigned file (saved outputs: the worker is not known).",
    "unjudged": "No reader judgment for this miss.",
}


def judged_finding(run, label, reading):
    """Where the finding a reader cites stands against the label: stage, line gap and CWE."""
    cited = reading.get("finding")
    finding = run["by_id"].get(cited) if cited else None
    ref = reading.get("finding_ref")
    if finding is not None:
        span = finding.get("line_range") or [None, None]
        file, start, cwe = norm_path(finding.get("file")), span[0], cwe_id(finding.get("cwe"))
        # A final finding at the same file, line and CWE stands for a duplicate that Reduce merged into it.
        in_final = cited in run["final_ids"] or (file, start, cwe) in run["final_detail"]
    elif ref:
        file, start, cwe, in_final = norm_path(ref.get("file")), ref.get("start_line"), cwe_id(ref.get("cwe")), True
    elif cited:
        raise ValueError(f"reading for {label['id']} cites {cited}, which is not a finding of {run['repo']}")
    else:
        return None
    gap = label_gap(label, file, start)
    return {"file": file, "start": start, "cwe": cwe, "in_final": in_final, "gap": gap,
            "compatible": gap is not None and gap <= TOLERANCE, "cwe_accepted": cwe in label["acceptable_cwes"]}


def final_mode(row, reading, judged):
    """The final mode of a miss, from its script evidence and a reader's verdict, in this order of checks."""
    if row["observed"] == "no_plan":
        return "no_plan"
    if row["evidence"]["strict_at_map"]:
        return "reduce_dropped_strict_match"
    if reading is None:
        return "unjudged"
    verdict = reading["verdict"]
    if verdict in ("match", "other_anchor") and judged is not None and not judged["in_final"]:
        return "reduce_dropped_only_report_of_flaw"
    if verdict == "match":
        if judged is None or judged["gap"] is None:
            return "same_flaw_other_anchor"
        if not judged["compatible"]:
            return "same_flaw_outside_line_tolerance"
        return "same_flaw_credited_to_other_label" if judged["cwe_accepted"] else "same_flaw_cwe_not_accepted"
    if verdict == "other_anchor":
        return "same_flaw_other_anchor"
    reach = read_mode(row)
    if reach == "unread_no_selector_match":
        return "not_reported_unread_no_selector_match"
    if reach.startswith("unread_"):
        return "not_reported_unread_other"
    if reach in ("read_in_unassigned_file", "read_only_by_unassigned_worker"):
        return "not_reported_incidental_read"
    if reach == "read_in_assigned_file":
        return "not_reported_read_in_assigned_file"
    if reach == "read_assigned_worker_complete":
        return "not_reported_assigned_read"
    return "not_reported_assigned_read_cut_short"


def reuse_reading(row, run, runs, readings):
    """A judgment made on another run of the same repository and label whose row has the same evidence fingerprint.
    The cited finding is found again by its content, because finding ids differ between runs."""
    for other in readings:
        if (other["repo"], other["label"]) != (row["repo"], row["label"]):
            continue
        if other.get("fingerprint") != row["evidence"]["fingerprint"]:
            continue
        reading = dict(other)
        source = next((r for k, r in runs.items() if k[0] == other["work"] and k[2] == row["repo"]), None)
        cited = source["by_id"].get(other.get("finding")) if source else None
        if cited:
            twin = next((f for f in run["by_id"].values()
                         if all(f.get(k) == cited.get(k) for k in ("file", "line_range", "cwe", "title"))), None)
            reading["finding"] = twin.get("id") if twin else None
            if twin is None:
                span = cited.get("line_range") or [None, None]
                reading["finding_ref"] = {"file": cited.get("file"), "start_line": span[0], "cwe": cited.get("cwe")}
        return reading, other["work"]
    return None, None


def apply_readings(rows, runs, bench, readings):
    """Add each reader judgment and the final mode to its row."""
    exact = {(r["work"], r["repo"], r["label"]): r for r in readings}
    for row in rows:
        if row["outcome"] != "missed":
            continue
        run = runs[(row["work"], row["arm"], row["repo"], row["rep"])]
        label = next(entry for entry in bench.labels(row["repo"]) if entry["id"] == row["label"])
        reading, reused = exact.get((row["work"], row["repo"], row["label"])), None
        if reading is None:
            reading, reused = reuse_reading(row, run, runs, readings)
        judged = judged_finding(run, label, reading) if reading else None
        row["reading"] = None if reading is None else {
            "verdict": reading["verdict"], "finding": reading.get("finding"), "label_note": reading.get("label_note"),
            "reason": reading.get("reason"), "reader": reading.get("reader"), "reused_from": reused,
            "judged": judged}
        row["final_mode"] = final_mode(row, reading, judged)


# ---------------------------------------------------------------------------------------------------------------------
# Feedback round: what changed between a first pass and its feedback run


def transitions(parent_rows, feedback_rows):
    """Labels whose match changed between a first pass and its feedback round, with the origin of each gain."""
    before = {r["label"]: r for r in parent_rows}
    out = []
    for row in feedback_rows:
        old = before.get(row["label"])
        if old is None:
            continue
        final_change = (old["outcome"], row["outcome"])
        map_change = (old["evidence"]["strict_at_map"], row["evidence"]["strict_at_map"])
        if final_change[0] == final_change[1] and map_change[0] == map_change[1]:
            continue
        entry = {"repo": row["repo"], "rep": row["rep"], "label": row["label"],
                 "final": "gained" if final_change == ("missed", "matched") else
                          "lost" if final_change == ("matched", "missed") else "same",
                 "map": "gained" if map_change == (False, True) else "lost" if map_change == (True, False) else "same",
                 "first_pass_observed": old["observed"], "first_pass_assignment": old["assignment"],
                 "first_pass_mode": old["mode"], "first_pass_final_mode": old.get("final_mode"),
                 "first_pass_matched_at_map": old["evidence"]["strict_at_map"],
                 "feedback_observed": row["observed"], "feedback_mode": row["mode"]}
        if entry["final"] == "gained":
            match = next((v for v in row["evidence"]["final_compatible"]
                          if v.get("strict_label") == row["label"]), None)
            shards = (match or {}).get("shards") or []
            entry["matching_finding"] = match
            entry["origin"] = ("unknown" if not shards else
                               "feedback_worker_finding" if all(s.startswith("refine-") for s in shards) else
                               "first_pass_finding_survived_second_reduce"
                               if not any(s.startswith("refine-") for s in shards) else "both")
            if match:
                twin = [v for v in old["evidence"]["map_compatible"]
                        if (v["file"], v["start"], v["cwe"]) == (match["file"], match["start"], match["cwe"])]
                entry["first_pass_reduce_of_that_finding"] = reduce_fate(twin) if twin else "not_in_first_pass_map"
        if entry["final"] == "lost":
            entry["feedback_reduce_of_first_match"] = reduce_fate(
                [v for v in row["evidence"]["map_compatible"] if v["cwe_accepted"]])
        out.append(entry)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Operational failures


def operations(run):
    """Failures of a run that are not label misses."""
    record = run["record"]
    out = {"work": run["work"], "arm": run["arm"], "repo": run["repo"], "rep": run["rep"], "status": run["status"]}
    attempts = record.get("attempts") or []
    out["attempts"] = len(attempts)
    out["attempt_statuses"] = [a.get("status") or a.get("state") for a in attempts]
    out["plan_failed_attempts"] = sum(a.get("status") == "plan_failed" for a in attempts)
    out["interrupted_attempts"] = sum(a.get("state") == "interrupted" for a in attempts)
    causes = []
    planner_calls = rejected_plans = 0
    if run.get("run_dir"):
        for attempt in sorted(Path(run["run_dir"]).glob("attempt-*")):
            if not attempt.is_dir():
                continue
            planner_calls += len(list(attempt.glob("plan-attempt-*.json")))
            for validation in sorted(attempt.glob("plan-validation-*.json")):
                rejected_plans += 1
                causes.append({"attempt": attempt.name, "kind": "plan_rejected", "error": str(load(validation))[:200]})
            failure = load(attempt / "failure.json")
            if failure:
                causes.append({"attempt": attempt.name, "kind": "attempt_failed", "outcome": failure.get("outcome"),
                               "error": str(failure.get("error"))[:200]})
    out.update(planner_calls=planner_calls, rejected_plans=rejected_plans, plan_failures=causes,
               failure_outcome=record.get("failure_outcome"))
    workers = list(run["workers"].values())
    first = [w for w in workers if w["kind"] == "map"]
    out["shards"] = len(first)
    out["shards_not_accepted"] = [{"id": w["id"], "status": w["status"], "outcome": w["outcome"],
                                   "parent_outcome": w.get("parent_outcome"), "error": (w["error"] or "")[:160]}
                                  for w in first if w["status"] != "complete" or w["outcome"] != "accepted"]
    out["shards_at_turn_limit"] = sum(bool(w["wrap_up_ran"]) for w in first)
    out["unresolved_signals"] = sum(len(w["unresolved_candidates"]) for w in first)
    out["shards_with_unresolved_signals"] = sum(bool(w["unresolved_candidates"]) for w in first)
    out["invalid_findings"] = sum(w.get("invalid_findings") or 0 for w in workers)
    out["read_errors"] = sum(w.get("read_errors") or 0 for w in workers)
    out["reduce_groups_failed"] = run["reduce_failed"]
    out["reducer_fallback_findings"] = (record.get("coverage") or {}).get("reducer_fallback_findings")
    usage = record.get("usage") or {}
    # A feedback record holds the parent's attempts and its own increment; a first-pass record holds its attempts.
    parts = [usage[k] for k in ("parent", "increment") if isinstance(usage.get(k), dict)] or [usage]
    own = parts[-1]
    out["accounting"] = usage.get("accounting")
    out["own_accounting"] = own.get("accounting")
    out["requests"] = sum(a.get("requests") or 0 for a in own.get("attempts") or [])
    out["requests_without_usage"] = sum(a.get("requests_without_usage") or 0 for a in own.get("attempts") or [])
    out["transient_retries"] = sum(a.get("transient_retries") or 0 for a in own.get("attempts") or [])
    refinement = record.get("refinement")
    if refinement:
        feedback = [w for w in workers if w["kind"] == "feedback"]
        parent_cost = (usage.get("parent") or {}).get("cost_usd")
        split = record.get("increment_split") or {}
        out["feedback"] = {
            "disposition": refinement.get("disposition"), "planner": refinement.get("planner"),
            "asked": refinement.get("asked"), "empty_plan": not refinement.get("asked"),
            "workers": len(feedback),
            "budget_skipped": [w["id"] for w in feedback if w["outcome"] == "budget_skipped"],
            "not_accepted": [{"id": w["id"], "status": w["status"], "outcome": w["outcome"]} for w in feedback
                             if w["outcome"] not in ("accepted", "budget_skipped")],
            "at_turn_limit": sum(bool(w["wrap_up_ran"]) for w in feedback),
            "findings": refinement.get("findings"), "cap_usd": refinement.get("cap_usd"),
            "cost_usd": refinement.get("cost_usd"), "cap_hit": refinement.get("cap_hit"),
            "over_cap": refinement.get("over_cap"), "within_cap": record.get("within_cap"),
            "increment_pct": record.get("increment_pct"), "increment_split": split,
            "round_spend_share_of_first_pass": (round(split.get("refinement_usd", 0) / parent_cost, 4)
                                                if parent_cost else None)}
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Digests


def redact(text):
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def excerpt(snapshot, file, start, end, margin=6, limit=70):
    try:
        lines = (Path(snapshot) / file).read_text(errors="replace").splitlines()
    except (OSError, ValueError, TypeError):
        return f"  (no source: {file})"
    if start is None:
        return "  (label has no line)"
    end = end if end is not None else start
    shown = list(range(max(1, start - margin), min(len(lines), end + margin) + 1))
    if len(shown) > limit:
        shown = shown[:limit // 2] + [None] + shown[-limit // 2:]
    out = []
    for number in shown:
        if number is None:
            out.append("      ...")
            continue
        out.append(f"  {'>' if start <= number <= end else ' '}{number:5d}  {lines[number - 1][:220]}")
    return "\n".join(out)


def short(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def describe_finding(view, run, label_file, shown):
    """Lines for one finding. A finding already shown in this digest gets one line."""
    detail = run["final_detail" if view["stage"] == "final" else "map_detail"].get(
        (view["file"], view["start"], view["cwe"])) or [{}]
    first = detail[0]
    where = "" if view["file"] == label_file else view["file"]
    line = (f"{view.get('ids') or '(no id)'} {where}:{view['start']}-{view.get('end') or '?'} {view['cwe']}"
            f"{' (accepted CWE)' if view['cwe_accepted'] else ' (CWE not accepted)'} gap={view['gap']}"
            f" from={view.get('shards')}")
    if "strict" in view:
        line += f" strict={view['strict']}" + (f" of {view['strict_label']}" if view.get("strict_label") else "")
    if "in_final" in view:
        line += f" in_final={view['in_final']}"
    key = (view["file"], view["start"], view["cwe"])
    out = [f"    - {line}"]
    if key not in shown:
        shown.add(key)
        out.append(f"      title: {short(view['title'], 180)}")
        if first.get("root_cause"):
            out.append(f"      root cause: {short(first['root_cause'], 300)}")
    for decision in view.get("reduce", []):
        text = f"      Reduce: {decision['id']} {decision['decision']}"
        if decision.get("reason"):
            text += f" ({short(decision['reason'], 120)})"
        kept = decision.get("kept_finding")
        if kept:
            text += (f"; kept {decision['kept']} at line {kept['start']} {kept['cwe']} gap={kept['gap']} "
                     f"accepted_cwe={kept['cwe_accepted']} in_final={kept['in_final']}")
        out.append(text)
    return out


def digest(row, run, label, snapshot):
    """A compact text record of one missed label, for a reader."""
    ev = row["evidence"]
    plan = ev["plan"]
    description = ((label.get("evidence") or {}).get("description") or "")
    out = [f"=== {row['work']} | {row['arm']} | {row['repo']}-{row['rep']} | {row['label']}",
           f"categories: observed={row['observed']} assignment={row['assignment']} script_mode={row['mode']}",
           f"label: {row['file']}:{row['start']}-{row['end']} class={row['vulnerability_class']} "
           f"primary={row['primary_cwe']} accepted={','.join(row['accepted_cwes'])}",
           f"label description: {short(description, 400) or '(withheld by the benchmark)'}"]
    alternatives = locations(label)[1:]
    if alternatives:
        out.append("other accepted locations: " + "; ".join(f"{f}:{s}-{e}" for f, s, e in alternatives[:6]))
    for other in ev["neighbours"]:
        out.append(f"neighbour label within 10 lines: {other['label']} lines {other['start']}-{other['end']} "
                   f"{other['primary_cwe']} matched={other['matched']} shares_accepted_cwe={other['shares_cwe']}")
    if ev["scope_hint"]:
        out.append("scope hint: the path looks like test, documentation, example or vendored code")
    out.append("code at the label (> marks label lines):")
    out.append(excerpt(snapshot, row["file"], row["start"], row["end"], margin=4, limit=44))
    out.append(f"plan: file_status={plan.get('file_status')} signals_in_file={plan.get('signals_in_file')} "
               f"signals_within_10={plan.get('signals_near')} nearest_signal_gap={plan.get('nearest_signal_gap')} "
               f"shards={plan.get('shards', [])[:6]} shards_near={plan.get('shards_near')}")
    for selector in plan.get("selectors_near", [])[:3]:
        out.append(f"  selector {selector}: {short(run['selectors'].get(selector), 160)}")
    for state in plan.get("shard_states", [])[:4]:
        out.append(f"  shard {state['id']}: status={state['status']} outcome={state['outcome']} "
                   f"turns={state['turns_used']} wrap_up={state['wrap_up_ran']} "
                   f"unresolved={state['unresolved_candidates']}")
    out.append(f"reads within 10 lines: {ev['reader_count']} worker(s); label lines fully returned to one worker: "
               f"{ev['read_label_lines']}")
    files = {f for f, _, _ in locations(label)}
    readers = sorted(ev["readers"], key=lambda r: (not r["assigned_to_file"], r["worker"]))
    for reader in readers[:4]:
        worker = run["workers"][reader["worker"]]
        role = "assigned" if reader["assigned_to_file"] else "NOT assigned"
        out.append(f"  {reader['worker']} ({reader['kind']}, {role}) status={reader['status']}/"
                   f"{reader['outcome']} turns={reader['turns_used']} wrap_up={reader['wrap_up_ran']} "
                   f"read {reader['ranges'][:3]} covers_label_lines={reader['covers_label_lines']}")
        question = run["questions"].get(reader["worker"])
        if question:
            out.append(f"    question: {short(question.get('question'), 240)}")
        answer = worker.get("answer") or {}
        own = [f for f in answer.get("findings") or [] if isinstance(f, dict)]
        here = [f for f in own if norm_path(f.get("file")) in files]
        out.append(f"    its answer: {len(own)} finding(s), {len(here)} in the label's file(s)")
        for finding in sorted(here, key=lambda f: (f.get("line_range") or [0])[0] or 0)[:6]:
            out.append(f"      * lines {finding.get('line_range')} {finding.get('cwe')} "
                       f"{short(finding.get('title'), 130)}")
        if worker.get("notes"):
            out.append(f"    its notes after the JSON: {short(worker['notes'], 500)}")
    if len(readers) > 4:
        out.append(f"  and {len(readers) - 4} more reader(s): " + ", ".join(
            f"{r['worker']}({'assigned' if r['assigned_to_file'] else 'not assigned'})" for r in readers[4:8]))
    shown = set()
    for title, key, most in (("final findings within 10 lines", "final_compatible", 3),
                             ("Map findings within 10 lines", "map_compatible", 5),
                             ("nearest final findings outside 10 lines, same file", "final_nearest_outside", 3),
                             ("nearest Map findings outside 10 lines, same file", "map_nearest_outside", 2)):
        views = ev[key]
        out.append(f"{title}: {len(views)}")
        for view in views[:most]:
            out += describe_finding(view, run, row["file"], shown)
    mentions = other_anchor_candidates(run, label)
    out.append(f"final findings in other files that name this file: {len(mentions)}")
    for finding in mentions[:3]:
        out.append(f"    - ['{finding.get('id')}'] {norm_path(finding.get('file'))}:{finding.get('line_range')} "
                   f"{finding.get('cwe')} {short(finding.get('title'), 150)}")
        out.append(f"      root cause: {short(finding.get('root_cause'), 260)}")
    out.append(f"evidence fingerprint: {ev['fingerprint']}")
    return redact("\n".join(out)) + "\n"


# ---------------------------------------------------------------------------------------------------------------------
# Tables


def share(count, total):
    return f"{100 * count / total:.1f}%" if total else "-"


def category_table(rows, key, order, title):
    missed = [r for r in rows if r["outcome"] == "missed"]
    counts = collections.Counter(r[key] for r in missed)
    out = [f"### {title}", "",
           f"{len(rows)} run-label pairs, {len(rows) - len(missed)} matched, {len(missed)} missed.", "",
           "| Recorded outcome | Misses | Share of misses | Share of pairs |", "|---|---:|---:|---:|"]
    for category in order[1:]:
        out.append(f"| {LABELS[category]} | {counts[category]} | {share(counts[category], len(missed))} | "
                   f"{share(counts[category], len(rows))} |")
    return "\n".join(out) + "\n"


def repo_table(rows, key, order, title):
    by = collections.defaultdict(collections.Counter)
    for r in rows:
        by[r["repo"]][r[key]] += 1
    out = [f"### {title}", "", "| Repository | Labels | " + " | ".join(order) + " |",
           "|---|---:|" + "---:|" * len(order)]
    total = collections.Counter()
    for repo in sorted(by):
        total.update(by[repo])
        out.append(f"| {repo} | {sum(by[repo].values())} | " + " | ".join(str(by[repo][c]) for c in order) + " |")
    out.append(f"| **Total** | {sum(total.values())} | " + " | ".join(str(total[c]) for c in order) + " |")
    return "\n".join(out) + "\n"


def cross_table(rows):
    """Misses without a location match, by the plan's assignment and by the recorded read."""
    rest = [r for r in rows if r["observed"] in ("no_read", "nearby_read_unreported")]
    saved = any(r["source"] == "saved" for r in rest)
    cells = collections.Counter()
    for r in rest:
        ev = r["evidence"]
        plan = ("file not assigned" if ev["plan"].get("file_status") != "selected" else
                "file assigned, no shard complete" if ev["plan"].get("shard_complete") is False else
                "file assigned" + ("" if saved else ", shard complete"))
        read = ("no read near" if not ev["read_near"] else "read near" if saved else
                "read near by an assigned worker" if ev["read_by_assigned_worker"] else
                "read near only by other workers")
        cells[(plan, read)] += 1
    order = ["no read near", "read near", "read near only by other workers", "read near by an assigned worker"]
    reads = sorted({read for _, read in cells}, key=order.index)
    plans = sorted({plan for plan, _ in cells}, reverse=True)
    out = ["### Misses without a location match: assignment against recorded read", "",
           f"{len(rest)} misses.", "", "| The plan | " + " | ".join(reads) + " | Total |",
           "|---|" + "---:|" * (len(reads) + 1)]
    for plan in plans:
        out.append(f"| {plan} | " + " | ".join(str(cells[(plan, read)]) for read in reads) +
                   f" | {sum(cells[(plan, read)] for read in reads)} |")
    out.append("| **Total** | " + " | ".join(str(sum(cells[(plan, read)] for plan in plans)) for read in reads) +
               f" | {len(rest)} |")
    return "\n".join(out) + "\n"


def read_strength_table(rows):
    """How strong the access evidence is for the misses with a nearby read."""
    near = [r for r in rows if r["observed"] == "nearby_read_unreported"]
    if not near:
        return ""
    full = sum(r["evidence"]["read_label_lines"] for r in near)
    out = ["### Strength of the read evidence, misses with a nearby read", "",
           "| Evidence | Misses | Share |", "|---|---:|---:|",
           f"| A read within 10 lines of the label | {len(near)} | 100.0% |",
           f"| The reads of one worker returned every label line | {full} | {share(full, len(near))} |"]
    if not any(r["source"] == "saved" for r in near):
        pointed = sum(r["evidence"]["read_by_signal_holder_near"] for r in near)
        both = sum(r["evidence"]["read_label_lines"] and r["evidence"]["read_by_signal_holder_near"] for r in near)
        out += [f"| A reader held a signal within 10 lines of the label | {pointed} | {share(pointed, len(near))} |",
                f"| Both | {both} | {share(both, len(near))} |"]
    return "\n".join(out) + "\n"


def mode_table(rows, key, title, nested=True):
    missed = [r for r in rows if r["outcome"] == "missed"]
    counts = collections.Counter((r["observed"] if nested else "", r.get(key) or "unjudged") for r in missed)
    repos = collections.defaultdict(set)
    for r in missed:
        repos[(r["observed"] if nested else "", r.get(key) or "unjudged")].add(r["repo"])
    head = "| Category | Mode | Misses | Share of misses | Repositories |" if nested else \
        "| Mode | Misses | Share of misses | Repositories |"
    out = [f"### {title}", "", head, "|---|---|---:|---:|---:|" if nested else "|---|---:|---:|---:|"]
    order = {c: i for i, c in enumerate(OBSERVED)}
    for (category, mode), count in sorted(counts.items(), key=lambda i: (order.get(i[0][0], 0), -i[1], i[0][1])):
        cells = ([category] if nested else []) + [mode, str(count), share(count, len(missed)),
                                                  str(len(repos[(category, mode)]))]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def verdict_table(rows):
    missed = [r for r in rows if r["outcome"] == "missed" and r.get("reading")]
    if not missed:
        return ""
    cells = collections.Counter((r["observed"], r["reading"]["verdict"]) for r in missed)
    out = ["### Reader verdicts inside each category", "",
           "| Category | Judged | " + " | ".join(VERDICTS) + " |", "|---|---:|" + "---:|" * len(VERDICTS)]
    for category in OBSERVED[1:]:
        total = sum(cells[(category, v)] for v in VERDICTS)
        out.append(f"| {LABELS[category]} | {total} | " + " | ".join(str(cells[(category, v)]) for v in VERDICTS) +
                   " |")
    out.append(f"| **Total** | {len(missed)} | " +
               " | ".join(str(sum(cells[(c, v)] for c in OBSERVED)) for v in VERDICTS) + " |")
    notes = collections.Counter(r["reading"]["label_note"] for r in missed if r["reading"].get("label_note"))
    if notes:
        out += ["", "Label notes of the reader: " + ", ".join(f"{k} {notes[k]}" for k in LABEL_NOTES if notes[k]) + "."]
    return "\n".join(out) + "\n"


def final_cross_table(rows):
    """Final modes against the observed-read categories: a different issue at the label's lines shows as a
    not-reported mode inside a location-match category."""
    missed = [r for r in rows if r["outcome"] == "missed" and r.get("final_mode")]
    cells = collections.Counter((r["final_mode"], r["observed"]) for r in missed)
    modes = collections.Counter(r["final_mode"] for r in missed)
    columns = [c for c in OBSERVED[1:] if any(cells[(m, c)] for m in modes)]
    out = ["### Final modes against the observed-read categories", "",
           "| Final mode | " + " | ".join(columns) + " | Total |", "|---|" + "---:|" * (len(columns) + 1)]
    for mode, count in sorted(modes.items(), key=lambda i: (-i[1], i[0])):
        out.append(f"| {mode} | " + " | ".join(str(cells[(mode, c)]) for c in columns) + f" | {count} |")
    out.append("| **Total** | " + " | ".join(str(sum(cells[(m, c)] for m in modes)) for c in columns) +
               f" | {len(missed)} |")
    return "\n".join(out) + "\n"


def cited_table(rows):
    """Where the finding stands that a reader cited as a report of the labelled flaw."""
    cited = [r for r in rows if r["outcome"] == "missed" and r.get("reading")
             and r["reading"]["verdict"] in ("match", "other_anchor")]
    if not cited:
        return ""
    cells = collections.Counter()
    for r in cited:
        judged = r["reading"]["judged"]
        place = ("finding not located" if judged is None else
                 "other file" if judged["gap"] is None else
                 "same file, start within 10 lines" if judged["compatible"] else
                 "same file, start more than 10 lines away")
        stage = "-" if judged is None else "final report" if judged["in_final"] else "Map output only"
        cwe = "-" if judged is None else "accepted" if judged["cwe_accepted"] else "not accepted"
        cells[(r["final_mode"], r["reading"]["verdict"], stage, place, cwe)] += 1
    out = ["### Where the cited finding stands, misses with a finding that states the labelled flaw", "",
           "| Final mode | Verdict | Stage of the finding | Place | CWE | Misses |", "|---|---|---|---|---|---:|"]
    for key, count in sorted(cells.items()):
        out.append("| " + " | ".join(key) + f" | {count} |")
    return "\n".join(out) + "\n"


def tables(rows, name):
    out = [f"## {name}", ""]
    out.append(category_table(rows, "observed", OBSERVED, "Observed-read definition"))
    out.append(category_table(rows, "assignment", ASSIGNMENT, "Assignment-based definition"))
    out.append(cross_table(rows))
    out.append(read_strength_table(rows))
    out.append(repo_table(rows, "observed", OBSERVED, "Observed-read definition, for each repository"))
    out.append(repo_table(rows, "assignment", ASSIGNMENT, "Assignment-based definition, for each repository"))
    out.append(mode_table(rows, "mode", "Script-decided modes inside each observed-read category"))
    if any(r.get("reading") for r in rows):
        out.append(verdict_table(rows))
        out.append(mode_table(rows, "final_mode", "Final modes", nested=False))
        out.append(final_cross_table(rows))
        out.append(cited_table(rows))
    return "\n".join(part for part in out if part)


def group_rows(rows):
    groups = collections.defaultdict(list)
    for row in rows:
        groups[(row["work"], row["arm"])].append(row)
    return groups


# ---------------------------------------------------------------------------------------------------------------------
# Command line


def run_dirs(work):
    for arm_dir in sorted((Path(work) / "runs").iterdir()):
        if not arm_dir.is_dir():
            continue
        for run_dir in sorted(arm_dir.iterdir()):
            if (run_dir / "record.json").exists():
                yield arm_dir.name, run_dir


def write_jsonl(path, items):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as handle:
        for item in items:
            handle.write(json.dumps(item, sort_keys=True) + "\n")


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def snapshot_of(run, extra):
    for candidate in extra or []:
        if (Path(candidate) / run["repo"]).is_dir():
            return Path(candidate) / run["repo"]
    return run.get("root")


def command_attribute(args):
    bench = Bench(args.realvuln)
    out = Path(args.out)
    all_rows, runs, ops = [], {}, []
    names = [Path(work).resolve().name for work in args.work]
    if len(set(names)) != len(names):
        raise SystemExit("Two work directories have the same name; the name is the key of a run. Use one call each.")
    for work in args.work:
        work = Path(work).resolve()
        for arm, run_dir in run_dirs(work):
            if args.arms and arm not in args.arms:
                continue
            run = load_trace_run(bench, work, arm, run_dir)
            run["work"] = work.name
            runs[(work.name, arm, run["repo"], run["rep"])] = run
            all_rows += attribute_run(bench, run)
            ops.append(operations(run))
    if args.readings:
        apply_readings(all_rows, runs, bench, [r for path in args.readings for r in read_jsonl(path)])
    write_jsonl(out / "rows.jsonl", all_rows)
    (out / "operations.json").write_text(json.dumps(ops, indent=1, sort_keys=True) + "\n")
    by_run = collections.defaultdict(list)
    for row in all_rows:
        by_run[(row["work"], row["arm"], row["repo"], row["rep"])].append(row)
    by_dir = {os.path.realpath(run["run_dir"]): key for key, run in runs.items()}
    changes = []
    for key, run in runs.items():
        parent = run.get("parent_dir")
        if not parent:
            continue
        parent_key = by_dir.get(os.path.realpath(parent)) or next(
            (k for k in runs if k[2:] == key[2:] and k[1] != key[1] and Path(parent).parents[2].name == k[0]), None)
        if parent_key:
            for change in transitions(by_run[parent_key], by_run[key]):
                changes.append(dict(change, work=key[0], arm=key[1], parent_work=parent_key[0]))
    write_jsonl(out / "transitions.jsonl", changes)
    text = ["# Miss attribution\n", "Work directories: " + ", ".join(str(Path(w).resolve()) for w in args.work) + "\n"]
    for (work, arm), rows in sorted(group_rows(all_rows).items()):
        text.append(tables(rows, f"{work} / {arm}"))
    bad = [r for r in all_rows if r["score_check"] is False]
    text.append(f"\nScore check: {len(bad)} label(s) differ from the matched labels in record.json.\n")
    (out / "tables.md").write_text("\n".join(text))
    if args.digests:
        for key, run in runs.items():
            labels = {label["id"]: label for label in bench.labels(run["repo"])}
            target = out / "digests" / key[0] / f"{run['repo']}-{run['rep']}.txt"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("\n".join(digest(row, run, labels[row["label"]], snapshot_of(run, args.snapshots))
                                        for row in by_run[key] if row["outcome"] == "missed"))
    print("\n".join(text))


def command_saved(args):
    bench = Bench(args.realvuln)
    reads = load(args.reads, {})
    saved_stage = {(i["repo"], i["rep"], i["label"]): i["stage"] for i in load(args.stages, [])} if args.stages else {}
    rows, runs = [], {}
    for path in sorted(Path(args.records).glob("*/record.json")):
        record = load(path)
        run = load_saved_run(bench, record, reads.get(f"{record['repo']}-{record['repetition']}"), args.arm, args.name)
        runs[(run["repo"], run["rep"])] = run
        rows += attribute_run(bench, run, saved_stage)
    if args.verdicts:
        verdicts = load(args.verdicts, {})
        for row in rows:
            if row["outcome"] != "missed":
                continue
            verdict = verdicts.get(f"{row['repo']}#{row['rep']}#{row['label']}")
            reading = None if verdict is None else {
                "verdict": verdict["verdict"], "finding_ref": verdict.get("finding_ref"),
                "reason": verdict.get("reason"), "reader": "saved root-cause judge"}
            label = next(entry for entry in bench.labels(row["repo"]) if entry["id"] == row["label"])
            judged = judged_finding(runs[(row["repo"], row["rep"])], label, reading) if reading else None
            row["reading"] = None if reading is None else {
                "verdict": reading["verdict"], "reason": reading["reason"], "reader": reading["reader"],
                "label_note": None, "judged": judged}
            row["final_mode"] = final_mode(row, reading, judged)
    out = Path(args.out)
    write_jsonl(out / "rows.jsonl", rows)
    text = ["# Miss attribution from saved outputs\n", tables(rows, f"{args.name} / {args.arm}")]
    bad = [r for r in rows if r["score_check"] is False]
    text.append(f"\nScore check: {len(bad)} label(s) differ from the matched labels in record.json.\n")
    if saved_stage:
        differ = [r for r in rows if saved_stage.get((r["repo"], r["rep"], r["label"])) != r["legacy_stage"]]
        text.append(f"Stage check: {len(differ)} label(s) differ from the saved stage file.\n")
    (out / "tables.md").write_text("\n".join(text))
    print("\n".join(text))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    attribute = commands.add_parser("attribute")
    attribute.add_argument("--realvuln", required=True)
    attribute.add_argument("--work", nargs="+", required=True)
    attribute.add_argument("--arms", nargs="*")
    attribute.add_argument("--snapshots", nargs="*", help="directories with <repo>/ source exports, for digests")
    attribute.add_argument("--readings", nargs="*", help="JSON lines of reader judgments")
    attribute.add_argument("--digests", action="store_true")
    attribute.add_argument("--out", required=True)
    attribute.set_defaults(run=command_attribute)
    saved = commands.add_parser("saved")
    saved.add_argument("--realvuln", required=True)
    saved.add_argument("--records", required=True, help="directory with <repo>-<rep>/record.json")
    saved.add_argument("--reads", required=True, help="mapreduce-reads.json of the earlier build")
    saved.add_argument("--stages", help="miss-breakdown.json of the earlier build, for the stages only it can tell")
    saved.add_argument("--verdicts", help="verdicts.json of the saved root-cause judge")
    saved.add_argument("--arm", default="mapreduce")
    saved.add_argument("--name", default="development")
    saved.add_argument("--out", required=True)
    saved.set_defaults(run=command_saved)
    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    main()
