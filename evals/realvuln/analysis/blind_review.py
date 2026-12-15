#!/usr/bin/env python3
"""Blinded review of what RealVuln's strict score captures on archived held-out reports.

One case is a pair of a label and one system's report on that label's repository. Two judge models decide, without
the system's name and without the strict verdict, whether the report has a finding that identifies the same underlying
vulnerability as the label. The strict score stays the primary measure; this study describes where the two rules
disagree.

Stages, each a subcommand:

    extract   read the archived run folders and write the findings each system was scored on, with their text
    cases     build the case list (strata, seeded sample, seeded order) and the prompt of every case
    judge     call one judge model on a subset of the cases and save every request and response
    pack      pack the saved calls of one judge into one file for the repository
    labels    write the location and the accepted CWEs of every label, for the exploratory table
    tables    write the tables, the summary and the adjudication sheet from the packed calls; no model call

`extract` needs the archived run folders. `cases` and `labels` need a RealVuln checkout, and `cases` also the exported
snapshots. `judge` needs the key of the endpoint in SAIL_API_KEY. `tables` needs only the files that `cases`, `labels`
and `pack` wrote.

The instruction of the judge is blind_review_rubric.md. It follows experiments/judge/RUBRIC.md; the preregistration of a
run says what changed.
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import bootstrap  # noqa: E402

RUBRIC = (HERE / "blind_review_rubric.md").read_text()
RUBRIC_SHA256 = hashlib.sha256(RUBRIC.encode()).hexdigest()
SEED = 20261212

# The four reports under review: the archive folder and arm of each, and whether it is a pool of runs.
SYSTEMS = {
    "amr": {"work": "amr", "arm": "mapreduce", "pooled": False},
    "amr-plus": {"work": "amr-fb", "arm": "mapreduce-fb", "pooled": False},
    "stage2": {"work": "amr-pp", "arm": "mapreduce-pp", "pooled": False},
    "delm": {"work": "pooled", "arm": "delm", "pooled": True},
}
# (name, focus, reference, the paper's claim under strict scoring). A gain is a label that the focus matches and the
# reference does not.
COMPARISONS = (
    ("amr-plus-vs-amr", "amr-plus", "amr", "ahead"),
    ("amr-plus-vs-stage2", "amr-plus", "stage2", "no_difference"),
    ("amr-vs-delm", "amr", "delm", "ahead"),
)
FULL_PASS_SYSTEMS = ("amr", "amr-plus")
STRICT_RULES = ("anchored", "direct")
CONTROLS_PER_REPOSITORY = 3
PILOT_CASES = 20

VERDICTS = ("same_root_cause", "same_issue_other_location", "different_or_none", "indeterminate")
CREDIT = ("same_root_cause", "same_issue_other_location")
CREDIT_RULES = {"lenient": CREDIT, "root_cause": ("same_root_cause",)}

# Retrieval of candidate findings. Tier A: the label's file. Tier B: another file whose text names the label's file
# or function. Tier C: another file in the label's directory, or one that shares identifiers with the label.
FULL_CAP = 16
TIER_QUOTA = {"A": 10, "B": 3, "C": 3}
BRIEF_CAP = 40
OVERLAP_MIN = 3
SAME_DIRECTORY_BONUS = 3
TEXT_CAP = 700
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")
STOP = {"this", "that", "with", "from", "have", "which", "when", "where", "there", "their", "allows", "allow",
        "attacker", "vulnerability", "vulnerable", "issue", "could", "would", "should", "using", "used", "user",
        "users", "data", "code", "file", "files", "function", "return", "returns", "value", "true", "false", "null",
        "none", "self", "string", "public", "private", "class", "import", "const", "static", "void", "into", "does",
        "without", "because", "before", "after", "other", "also", "been", "being", "they", "will", "request",
        "response", "security", "impact", "patches", "details", "summary", "version", "versions", "affected"}

# A finding's text can name a worker of the system that wrote it. These references are replaced, and a prompt that
# still names a system or a worker is refused.
WORKER_REFERENCES = ((re.compile(r"(?i)\bshard-\d+(?:-f\d+)?\b"), "[another finding]"),
                     (re.compile(r"(?i)\b(?:peer|board)[- ]agent-?\d+\b"), "[another reviewer]"))
SYSTEM_NAMES = re.compile(r"(?i)\b(?:amr\+?|amr-plus|delm|map-?reduce|agentic|board-agent|shard-\d+|stage ?2|"
                          r"feedback round)\b")

API_BASE_URL = "https://api.sailresearch.com/v1"
# Dollars per million tokens (input, cached input, output) at the endpoint's default `asap` tier.
PRICES = {"moonshotai/Kimi-K3.1-Pro": (1.5, 0.2, 10.0), "zai-org/GLM-5.3": (0.98, 0.18, 3.08)}
JUDGE_SETTINGS = {"temperature": 0, "max_tokens": 8000, "reasoning_effort": "low"}
FATAL_HTTP = (400, 401, 402, 403, 404)
ADJUDICATION_AGREEMENTS_PER_VERDICT = 20
# Lines around a label's range inside which RealVuln's matcher accepts a finding.
MATCHER_TOLERANCE = 10
RELATIONS = ("in tolerance, accepted CWE", "in tolerance, other CWE", "same file, outside tolerance", "other file")


def load(path):
    return json.loads(Path(path).read_text())


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    temp.replace(path)


def read_gz(path):
    with gzip.open(path, "rt") as handle:
        return handle.read()


def write_gz(path, text):
    """A gzip file without a timestamp, so that the same text gives the same bytes."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as handle:
        handle.write(text.encode())
    path.write_bytes(buffer.getvalue())


def read_jsonl_gz(path):
    return [json.loads(line) for line in read_gz(path).splitlines() if line.strip()]


def write_jsonl_gz(path, rows):
    write_gz(path, "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))


def digest(*parts):
    return hashlib.sha256(":".join(str(part) for part in parts).encode()).hexdigest()


def slug(model):
    return re.sub(r"[^A-Za-z0-9.]+", "-", model).strip("-").lower()


# --- extract: the findings each system was scored on ----------------------------------------------------------------

def normal_path(path):
    """A reported path as realvuln.normalize() leaves it."""
    path = str(path or "").strip().replace("\\", "/")
    if path.startswith("/workspace/repo/"):
        path = path[len("/workspace/repo/"):]
    while path.startswith("./"):
        path = path[2:]
    return path


def report_texts(report_findings):
    """{(file, start line, CWE): {root_cause, evidence}} of a report's findings; the first finding of a key wins, as
    in the runner's validation."""
    texts = {}
    for item in report_findings:
        span = item.get("line_range") or [None, None]
        match = re.match(r"(?i)^(?:CWE-)?([1-9][0-9]*)$", str(item.get("cwe") or "").strip())
        try:
            start = int(span[0])
        except (TypeError, ValueError):
            continue
        if not match:
            continue
        texts.setdefault((normal_path(item.get("file")), start, f"CWE-{match.group(1)}"),
                         {"root_cause": str(item.get("root_cause") or ""), "evidence": str(item.get("evidence") or "")})
    return texts


def scored_rows(run_dir):
    """The validated findings a run was scored on (its results.json)."""
    return [{"file": r["path"], "start_line": r["start"]["line"], "end_line": r["end"]["line"],
             "cwe": r["extra"]["metadata"]["cwe"][0], "title": r["extra"]["message"]}
            for r in load(Path(run_dir) / "results.json")["results"]]


def run_findings(run_dir, repetition):
    """The scored findings of one run with the text of its saved report."""
    run_dir = Path(run_dir)
    record = load(run_dir / "record.json")
    texts = {}
    if record.get("artifacts") and (Path(record["artifacts"]) / "report.json").exists():
        texts = report_texts(load(Path(record["artifacts"]) / "report.json").get("findings") or [])
    out = []
    for row in scored_rows(run_dir):
        text = texts.get((row["file"], row["start_line"], row["cwe"]))
        if text is None:
            raise SystemExit(f"{run_dir}: no report text for {row['file']}:{row['start_line']} {row['cwe']}")
        out.append({**row, **text, "repetition": repetition})
    return out


def cmd_extract(args):
    curve = load(args.curve)
    repos = sorted(curve["baseline_cost_usd"])
    pool_runs = {repo: curve["cells"]["delm"][repo]["1.0"][0]["runs"] for repo in repos}
    systems = {}
    for system, spec in SYSTEMS.items():
        for repo in repos:
            repetitions = range(1, pool_runs[repo] + 1) if spec["pooled"] else [1]
            rows = []
            for repetition in repetitions:
                rows += run_findings(args.archive / spec["work"] / "runs" / spec["arm"] / f"{repo}-{repetition}",
                                     repetition)
            systems.setdefault(system, {})[repo] = rows
    write_gz(args.out, json.dumps({"pool_runs_at_1x": pool_runs, "systems": systems}, sort_keys=True) + "\n")
    print(json.dumps({system: sum(len(rows) for rows in by_repo.values()) for system, by_repo in systems.items()}))


# --- the report of a system ------------------------------------------------------------------------------------------

def report_rows(findings):
    """One system's report on one repository: its runs' findings in repetition order, one row for each (file, start
    line, CWE), sorted as the budget curve sorts a pooled report."""
    seen, rows = set(), []
    for row in sorted(findings, key=lambda r: r["repetition"]):
        key = (row["file"], row["start_line"], row["cwe"])
        if key not in seen:
            seen.add(key)
            rows.append(row)
    rows.sort(key=lambda r: (r["file"], r["start_line"], r["cwe"], r["end_line"], r["title"]))
    return rows


def strict_matches(evaluator, rows, truth):
    """Label ids that RealVuln's matcher credits, under direct scoring and after the anchored merge."""
    matched = lambda some: sorted(r.ground_truth_id for r in evaluator.match(some, truth) if r.classification == "TP")
    return {"direct": matched(rows), "anchored": matched(evaluator.merged(rows, evaluator.related))}


# --- retrieval --------------------------------------------------------------------------------------------------------

def tokens(text):
    return {word.lower() for word in WORD.findall(text or "")} - STOP


def label_ranges(label):
    """{file: [[first, last]]} of the label's location and its accepted locations."""
    ranges = {}
    for file, location in [(label["file"], label.get("location") or {})] + [
            (loc.get("file"), loc) for loc in label.get("acceptable_locations") or []]:
        if not file:
            continue
        start = location.get("start_line")
        if start is None:
            ranges.setdefault(file, [])
        else:
            end = location.get("end_line")
            ranges.setdefault(file, []).append([start, end if end is not None else start])
    return ranges


def line_distance(row, ranges):
    if not ranges:
        return 0
    start = row["start_line"]
    return min(0 if first <= start <= last else min(abs(start - first), abs(start - last)) for first, last in ranges)


def published_description(label):
    text = ((label.get("evidence") or {}).get("description") or "").strip()
    return "" if not text or "retained privately" in text else text


def retrieve(label, rows):
    """The candidate findings of a report for one label: (full, brief, more).

    `full` are shown with text and code, `brief` with location and title, and `more` counts the candidates of tiers A
    and B that are not shown. Each returned row has its `tier`."""
    ranges = label_ranges(label)
    function = ((label.get("location") or {}).get("function") or "").strip()
    names = [(3, file) for file in ranges] + [(2, file.rsplit("/", 1)[-1]) for file in ranges]
    key = tokens(" ".join([published_description(label), function, label.get("vulnerability_class") or ""]
                          + [Path(file).stem for file in ranges]))
    directories = {file.rsplit("/", 1)[0] for file in ranges if "/" in file}
    order = lambda row: (row["file"], row["start_line"], row["cwe"], row["title"])
    tier_a, tier_b, tier_c = [], [], []
    for row in rows:
        if row["file"] in ranges:
            tier_a.append((line_distance(row, ranges[row["file"]]), order(row), {**row, "tier": "A"}))
            continue
        text = " ".join([row["title"], row.get("root_cause") or "", row.get("evidence") or ""])
        cited = max([score for score, name in names if name in text], default=0)
        if not cited and len(function) >= 4 and re.search(rf"(?<![A-Za-z0-9_]){re.escape(function)}(?![A-Za-z0-9_])",
                                                         text):
            cited = 1
        if cited:
            tier_b.append((-cited, order(row), {**row, "tier": "B"}))
            continue
        same_directory = "/" in row["file"] and row["file"].rsplit("/", 1)[0] in directories
        overlap = len(tokens(text + " " + Path(row["file"]).stem) & key) + SAME_DIRECTORY_BONUS * same_directory
        if overlap >= OVERLAP_MIN:
            tier_c.append((-overlap, order(row), {**row, "tier": "C"}))
    tiers = {"A": [row for *_, row in sorted(tier_a, key=lambda item: item[:2])],
             "B": [row for *_, row in sorted(tier_b, key=lambda item: item[:2])],
             "C": [row for *_, row in sorted(tier_c, key=lambda item: item[:2])]}
    full = [row for tier in "ABC" for row in tiers[tier][:TIER_QUOTA[tier]]]
    rest = tiers["A"][TIER_QUOTA["A"]:] + tiers["B"][TIER_QUOTA["B"]:]
    fill = max(FULL_CAP - len(full), 0)
    full, rest = full + rest[:fill], rest[fill:]
    return full, rest[:BRIEF_CAP], len(rest) - len(rest[:BRIEF_CAP])


# --- prompt -----------------------------------------------------------------------------------------------------------

def excerpt(snapshot, path, ranges, pad, cap):
    """Numbered source lines around the [first, last] ranges, at most `cap` lines."""
    try:
        lines = (Path(snapshot) / path).read_text(errors="replace").splitlines()
    except OSError:
        return "(file not in the snapshot)"
    wanted = set()
    for first, last in ranges or [[1, min(len(lines), cap)]]:
        wanted.update(range(max(first - pad, 1), min(last + pad, len(lines)) + 1))
    out, previous = [], None
    for number in sorted(wanted)[:cap]:
        if previous is not None and number != previous + 1:
            out.append("   ...")
        out.append(f"{number:5d}  {lines[number - 1][:240]}")
        previous = number
    if len(wanted) > cap:
        out.append(f"   ... ({len(wanted) - cap} more lines not shown)")
    return "\n".join(out) or "(no lines)"


def blind(text):
    """A finding's text without references to a worker of the system that wrote it."""
    for pattern, neutral in WORKER_REFERENCES:
        text = pattern.sub(neutral, text)
    return text


def candidate_line(row):
    return f"[{row['id']}] {row['file']}:{row['start_line']}-{row['end_line']} | {row['cwe']} | {blind(row['title'])}"


def build_prompt(label, full, brief, more, snapshot):
    """The user message of one case. `full` and `brief` carry the `id` the judge names."""
    ranges = label_ranges(label)
    location = label.get("location") or {}
    description = published_description(label) or (
        "No description is published for this target. Infer the flaw from the CWE, the class and the code at the "
        "location below.")
    others = [cwe for cwe in label.get("acceptable_cwes") or [] if cwe != label["primary_cwe"]]
    span = lambda pairs: ", ".join(f"{first}-{last}" for first, last in pairs)
    where = f"{label['file']}" + (f" lines {span(ranges[label['file']][:1])}" if ranges[label["file"]] else "")
    parts = ["TARGET", f"description: {description}",
             f"vulnerability class (a hint): {(label.get('vulnerability_class') or 'not given').replace('_', ' ')}",
             f"CWE (a hint): {label['primary_cwe']}" + (f"; other accepted CWEs: {', '.join(others)}" if others else ""),
             f"location (a hint): {where}" + (f"; function {location['function']}" if location.get("function") else "")]
    accepted = [(loc["file"], [[loc["start_line"], loc.get("end_line") or loc["start_line"]]])
                for loc in label.get("acceptable_locations") or [] if loc.get("file") and loc.get("start_line")]
    if accepted:
        parts.append("other accepted locations: " + "; ".join(f"{file} lines {span(pairs)}" for file, pairs in accepted))
    parts.append(f"target code, {label['file']}:\n" + excerpt(snapshot, label["file"], ranges[label["file"]][:1], 12, 100))
    for file, pairs in accepted[:3]:
        parts.append(f"code at the accepted location, {file}:\n" + excerpt(snapshot, file, pairs, 6, 30))
    total = len(full) + len(brief) + more
    parts.append(f"\nCANDIDATE FINDINGS ({total} retrieved from the report; {len(full)} shown with text and code)")
    for row in full:
        parts.append(candidate_line(row))
        for field in ("root_cause", "evidence"):
            if row.get(field):
                parts.append(f"    {field.replace('_', ' ')}: {blind(row[field])[:TEXT_CAP]}")
        code = excerpt(snapshot, row["file"], [[row["start_line"], row["end_line"]]], 4, 40)
        parts.append("    code:\n" + "\n".join("    " + line for line in code.splitlines()))
    if brief:
        parts.append("\nOther retrieved findings (location and title only):")
        parts += [candidate_line(row) for row in brief]
    if more:
        parts.append(f"({more} more retrieved findings are not shown)")
    return "\n".join(parts)


# --- cases ------------------------------------------------------------------------------------------------------------

def case_id(seed, repo, label, system):
    return "c-" + digest(seed, "case", repo, label, system)[:10]


def comparison_strata(status, focus, reference):
    """{stratum: [label key]} of one comparison. `status[key][system][rule]` is the strict match of a label.

    A label is `changed` when the two systems differ under either strict rule. The control strata hold the labels that
    both systems match, or both miss, under both rules."""
    strata = {"changed": [], "both-match": [], "both-miss": []}
    for key in sorted(status):
        focus_hits = [status[key][focus][rule] for rule in STRICT_RULES]
        reference_hits = [status[key][reference][rule] for rule in STRICT_RULES]
        if focus_hits != reference_hits:
            strata["changed"].append(key)
        elif all(focus_hits):
            strata["both-match"].append(key)
        elif not any(focus_hits):
            strata["both-miss"].append(key)
    return strata


def sample_controls(seed, comparison, kind, keys, per_repository=CONTROLS_PER_REPOSITORY):
    """A seeded sample of control labels, the same number from each repository where it has that many."""
    by_repo = {}
    for repo, label in keys:
        by_repo.setdefault(repo, []).append(label)
    out = []
    for repo in sorted(by_repo):
        rng = random.Random(digest(seed, "controls", comparison, kind, repo))
        out += [(repo, label) for label in sorted(rng.sample(sorted(by_repo[repo]),
                                                              min(per_repository, len(by_repo[repo]))))]
    return out


def plan_cases(seed, status):
    """Every case of the study: {(repo, label, system): [stratum]} and the label lists of each comparison."""
    strata_of, comparisons = {}, {}
    for name, focus, reference, claim in COMPARISONS:
        strata = comparison_strata(status, focus, reference)
        chosen = {"changed": strata["changed"],
                  "both-match": sample_controls(seed, name, "both-match", strata["both-match"]),
                  "both-miss": sample_controls(seed, name, "both-miss", strata["both-miss"])}
        comparisons[name] = {"focus": focus, "reference": reference, "claim": claim,
                             "population": {kind: len(keys) for kind, keys in strata.items()},
                             "labels": {kind: [list(key) for key in keys] for kind, keys in chosen.items()}}
        for kind, keys in chosen.items():
            for repo, label in keys:
                for system in (focus, reference):
                    strata_of.setdefault((repo, label, system), []).append(f"{name}:{kind}")
    for repo, label in sorted(status):
        for system in FULL_PASS_SYSTEMS:
            strata_of.setdefault((repo, label, system), []).append(f"full-pass:{system}")
    return strata_of, comparisons


def cmd_cases(args):
    sys.path.insert(0, str(HERE.parent))
    import budget_curve

    evaluator = budget_curve.Evaluator(args.realvuln)
    findings = json.loads(read_gz(args.findings))
    repos = sorted(findings["pool_runs_at_1x"])
    labels, reports, status, totals = {}, {}, {}, {}
    for repo in repos:
        truth, vulnerable = evaluator.truth(repo)
        for label in vulnerable:
            labels[repo, label["id"]] = label
            status[repo, label["id"]] = {}
        for system in SYSTEMS:
            rows = report_rows(findings["systems"][system][repo])
            reports[system, repo] = rows
            matched = strict_matches(evaluator, rows, truth)
            for rule in STRICT_RULES:
                totals[f"{system}:{rule}"] = totals.get(f"{system}:{rule}", 0) + len(matched[rule])
                for label in vulnerable:
                    status[repo, label["id"]].setdefault(system, {})[rule] = label["id"] in matched[rule]
    strata_of, comparisons = plan_cases(args.seed, status)
    cases, prompts = [], []
    for (repo, label_id, system), strata in sorted(strata_of.items()):
        name = case_id(args.seed, repo, label_id, system)
        full, brief, more = retrieve(labels[repo, label_id], reports[system, repo])
        rng = random.Random(digest(args.seed, "candidates", name))
        rng.shuffle(full)
        rng.shuffle(brief)
        shown = [{**row, "id": f"C{index + 1}"} for index, row in enumerate(full + brief)]
        full, brief = shown[:len(full)], shown[len(full):]
        case = {"case": name, "repo": repo, "label": label_id, "system": system, "strata": strata,
                "required": any(not s.startswith("full-pass:") for s in strata),
                "strict": status[repo, label_id][system],
                "description_published": bool(published_description(labels[repo, label_id])),
                "candidates": {row["id"]: {"file": row["file"], "start_line": row["start_line"], "cwe": row["cwe"],
                                           "tier": row["tier"], "shown": "full" if index < len(full) else "brief"}
                               for index, row in enumerate(shown)},
                "candidates_not_shown": more, "order": digest(args.seed, "order", name)}
        if shown:
            prompt = build_prompt(labels[repo, label_id], full, brief, more, args.snapshots / repo)
            named = SYSTEM_NAMES.search(prompt)
            if named:
                raise SystemExit(f"the prompt of {name} names a system or a worker: {named.group(0)!r}")
            case["prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
            prompts.append({"case": name, "prompt": prompt})
        cases.append(case)
    cases.sort(key=lambda case: case["order"])
    pilot = [case["case"] for case in cases if case["required"] and case["candidates"]][:PILOT_CASES]
    for index, case in enumerate(cases):
        case["order"] = index
        case["pilot"] = case["case"] in pilot
    by_case = {row["case"]: row for row in prompts}
    out = Path(args.out)
    save(out / "cases.json", {
        "seed": args.seed, "rubric_sha256": RUBRIC_SHA256, "labels": len(labels), "strict_matched_labels": totals,
        "retrieval": {"full_cap": FULL_CAP, "tier_quota": TIER_QUOTA, "brief_cap": BRIEF_CAP,
                      "overlap_min": OVERLAP_MIN, "text_cap": TEXT_CAP},
        "comparisons": comparisons, "cases": cases})
    write_jsonl_gz(out / "prompts.jsonl.gz", [by_case[case["case"]] for case in cases if case["case"] in by_case])
    required = [case for case in cases if case["required"]]
    print(json.dumps({"labels": len(labels), "strict_matched_labels": totals, "cases": len(cases),
                      "cases_with_candidates": len(prompts), "required_cases": len(required),
                      "required_with_candidates": sum(bool(case["candidates"]) for case in required),
                      "comparisons": {name: {kind: len(keys) for kind, keys in c["labels"].items()}
                                      for name, c in comparisons.items()}}, indent=1))


def cmd_labels(args):
    sys.path.insert(0, str(args.realvuln))
    from scorer.matcher import load_ground_truth

    out = {}
    for case in load(args.study / "cases.json")["cases"]:
        if case["repo"] not in out:
            truth = load_ground_truth(str(args.realvuln / "ground-truth" / case["repo"] / "ground-truth.json"))
            out[case["repo"]] = {entry["id"]: {key: entry.get(key) for key in (
                "file", "location", "acceptable_locations", "primary_cwe", "acceptable_cwes")}
                for entry in truth["findings"]}
    used = {(case["repo"], case["label"]) for case in load(args.study / "cases.json")["cases"]}
    save(args.study / "labels.json", {repo: {name: entry for name, entry in entries.items() if (repo, name) in used}
                                      for repo, entries in out.items()})


# --- judge ------------------------------------------------------------------------------------------------------------

def parse_verdict(text, ids):
    """The verdict object in a model reply, or None. A credit verdict needs the id of a shown candidate."""
    text, decoder = text or "", json.JSONDecoder()
    for start in reversed([m.start() for m in re.finditer(r"\{", text)]):
        try:
            data, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict) or data.get("verdict") not in VERDICTS:
            continue
        finding = data.get("finding") if data.get("finding") in ids else None
        if data["verdict"] in CREDIT and finding is None:
            continue
        return {"verdict": data["verdict"], "finding": finding, "reason": str(data.get("reason") or "")[:600]}
    return None


def request_body(model, prompt):
    return {"model": model, **JUDGE_SETTINGS,
            "messages": [{"role": "system", "content": RUBRIC}, {"role": "user", "content": prompt}]}


def call_cost(model, usage):
    """Dollars of one response at the billed prices, from its token counts."""
    cached = ((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    fresh = ((usage or {}).get("prompt_tokens") or 0) - cached
    price = PRICES[model]
    return (fresh * price[0] + cached * price[1] + ((usage or {}).get("completion_tokens") or 0) * price[2]) / 1e6


class Fatal(RuntimeError):
    """The endpoint refused the request in a way that another attempt cannot change."""


def post(base_url, key, body, timeout=600, attempts=5, sleep=time.sleep):
    """One chat completion. The key never appears in what this returns or raises."""
    request = urllib.request.Request(f"{base_url.rstrip('/')}/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    error = "no attempt"
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode(errors="replace").replace(key, "[redacted]"))
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode(errors="replace").replace(key, "[redacted]")
            error = f"HTTP {exc.code}: {detail}"
            if exc.code in FATAL_HTTP:
                raise Fatal(error) from None
        except (OSError, ValueError) as exc:
            error = f"{type(exc).__name__}: {str(exc).replace(key, '[redacted]')[:300]}"
        sleep(4 * (attempt + 1))
    raise RuntimeError(error)


def judge_case(case, prompt, model, ask, previous=None):
    """One saved call record: the request, every attempt with its raw response, and the parsed verdict.

    A reply that cannot be parsed is asked once more; after that the case is an `error`, never a verdict. `previous`
    is the saved record of a case that is asked again; its attempts and their cost stay in the new record."""
    body = request_body(model, prompt)
    record = {"case": case["case"], "judge": model, "request": body, "verdict": None,
              "attempts": list(previous["attempts"]) if previous else [],
              "cost_usd": previous["cost_usd"] if previous else 0.0}
    for _ in range(2):
        started = time.time()
        try:
            response = ask(body)
        except Fatal:
            raise
        except RuntimeError as exc:
            record["attempts"].append({"error": str(exc), "seconds": round(time.time() - started, 1)})
            continue
        record["attempts"].append({"response": response, "seconds": round(time.time() - started, 1)})
        record["cost_usd"] = round(record["cost_usd"] + call_cost(model, response.get("usage")), 8)
        choices = response.get("choices") or [{}]
        record["verdict"] = parse_verdict((choices[0].get("message") or {}).get("content"), set(case["candidates"]))
        if record["verdict"] is not None:
            break
    return record


def saved_spend(root):
    """Dollars of every saved call under a run folder, over all judges."""
    return sum(load(path).get("cost_usd") or 0 for path in Path(root).glob("calls/*/*.json"))


def select_cases(cases, subset):
    keep = {"pilot": lambda case: case["pilot"], "required": lambda case: case["required"],
            "all": lambda case: True}[subset]
    return [case for case in cases if case["candidates"] and keep(case)]


def cmd_judge(args):
    if args.judge not in PRICES:
        raise SystemExit(f"no price for {args.judge}")
    key = os.environ.get(args.api_key_env)
    if not key:
        raise SystemExit(f"{args.api_key_env} is not set")
    plan = load(args.cases / "cases.json")
    prompts = {row["case"]: row["prompt"] for row in read_jsonl_gz(args.cases / "prompts.jsonl.gz")}
    folder = args.out / "calls" / slug(args.judge)
    folder.mkdir(parents=True, exist_ok=True)
    todo = []
    for case in select_cases(plan["cases"], args.subset):
        path = folder / f"{case['case']}.json"
        if not path.exists() or (args.retry_errors and load(path)["verdict"] is None):
            todo.append(case)
    lock, state = threading.Lock(), {"spent": saved_spend(args.out), "done": 0, "stopped": None}
    print(f"{args.judge}: {len(todo)} cases to judge; ${state['spent']:.2f} spent so far in {args.out}", flush=True)
    ask = lambda body: post(args.api_base_url, key, body)

    def one(case):
        with lock:
            if state["stopped"] or state["spent"] >= args.max_usd:
                state["stopped"] = state["stopped"] or f"spend reached ${args.max_usd:.2f}"
                return
        try:
            path = folder / f"{case['case']}.json"
            record = judge_case(case, prompts[case["case"]], args.judge, ask, load(path) if path.exists() else None)
        except Fatal as exc:
            with lock:
                state["stopped"] = str(exc)
            return
        save(folder / f"{case['case']}.json", record)
        with lock:
            state["spent"] = saved_spend(args.out) if args.retry_errors else state["spent"] + record["cost_usd"]
            state["done"] += 1
            if state["done"] % 50 == 0:
                print(f"  {state['done']}/{len(todo)} judged, ${state['spent']:.2f} spent", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(one, todo))
    print(f"{args.judge}: judged {state['done']} of {len(todo)}; ${state['spent']:.2f} spent in {args.out}"
          + (f"; stopped: {state['stopped']}" if state["stopped"] else ""), flush=True)
    if state["stopped"]:
        raise SystemExit(2)


def cmd_pack(args):
    for folder in sorted((args.run / "calls").iterdir()):
        rows = sorted((load(path) for path in folder.glob("*.json")), key=lambda row: row["case"])
        write_jsonl_gz(args.out / "judgments" / f"{folder.name}.jsonl.gz", rows)
        print(f"{folder.name}: {len(rows)} calls, ${sum(row['cost_usd'] for row in rows):.2f}")


# --- statistics -------------------------------------------------------------------------------------------------------

def kappa(pairs):
    """Cohen's kappa of a list of (first rating, second rating); None when chance agreement is complete."""
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    categories = {a for a, _ in pairs} | {b for _, b in pairs}
    expected = sum((sum(a == c for a, _ in pairs) / n) * (sum(b == c for _, b in pairs) / n) for c in categories)
    return None if expected >= 1 else (observed - expected) / (1 - expected)


def sign_test(first, second):
    """Two-sided exact binomial probability of a split at least as uneven as (first, second) under equal chances."""
    n = first + second
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(first, second) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def agreement(pairs):
    """Agreement of two judges over (first verdict, second verdict) pairs, on the four verdicts and on credit."""
    binary = [(a in CREDIT, b in CREDIT) for a, b in pairs]
    rate = lambda some: sum(a == b for a, b in some) / len(some) if some else None
    decided = [(a in CREDIT, b in CREDIT) for a, b in pairs if "indeterminate" not in (a, b)]
    return {"cases": len(pairs), "agree_four": rate(pairs), "kappa_four": kappa(pairs),
            "agree_credit": rate(binary), "kappa_credit": kappa(binary),
            "cases_without_indeterminate": len(decided), "kappa_credit_without_indeterminate": kappa(decided),
            "indeterminate": [sum(pair[i] == "indeterminate" for pair in pairs) for i in (0, 1)]}


def sensitivity_class(focus_credit, reference_credit, gain):
    """What the judged rule says of one label that changed under strict scoring. For a gain the strict rule credits
    the focus only; for a loss it credits the reference only."""
    winner, loser = (focus_credit, reference_credit) if gain else (reference_credit, focus_credit)
    if winner and not loser:
        return "holds"
    if winner and loser:
        return "both_credited"
    if not winner and not loser:
        return "neither_credited"
    return "reversed"


def conclusion(claim, strict_difference, judged):
    """`holds`, `weakens` or `reverses`, from the judged counts of each judge: [(focus only, reference only)].

    A claim that the focus is ahead holds when every judge credits the focus on more labels than the reference, by at
    least half the strict difference. It reverses when every judge credits the reference on more labels. A claim of no
    difference holds when no judge shows an uneven split (exact sign test, 0.05), and reverses when every judge shows
    one in the same direction."""
    differences = [focus - reference for focus, reference in judged]
    if claim == "ahead":
        if all(d < 0 for d in differences):
            return "reverses"
        if all(d > 0 and 2 * d >= strict_difference for d in differences):
            return "holds"
        return "weakens"
    uneven = [(d > 0) - (d < 0) if sign_test(focus, reference) < 0.05 else 0
              for d, (focus, reference) in zip(differences, judged)]
    if not any(uneven):
        return "holds"
    if all(uneven) and len(set(uneven)) == 1:
        return "reverses"
    return "weakens"


def finding_relation(label, finding):
    """Where a finding stands against a label under the location and CWE checks of RealVuln's matcher."""
    same_file = within = False
    for file, ranges in label_ranges(label).items():
        if file != finding["file"]:
            continue
        same_file = True
        within = within or not ranges or any(
            first - MATCHER_TOLERANCE <= finding["start_line"] <= last + MATCHER_TOLERANCE for first, last in ranges)
    if within:
        return RELATIONS[0] if finding["cwe"] in label["acceptable_cwes"] else RELATIONS[1]
    return RELATIONS[2] if same_file else RELATIONS[3]


def credited_once(rows):
    """Case names that keep their credit when one finding can credit one label only, as RealVuln's matcher does.

    `rows` are (case, report, finding key, verdict) of credited cases; `same_root_cause` verdicts claim first."""
    used, kept = set(), set()
    for case, report, finding, verdict in sorted(rows, key=lambda row: (VERDICTS.index(row[3]), row[0])):
        if (report, finding) not in used:
            used.add((report, finding))
            kept.add(case)
    return kept


# --- tables -----------------------------------------------------------------------------------------------------------

def load_judgments(folder, cases):
    """{judge: {case: {verdict, finding, reason, judged}}}. A case without candidates gets `different_or_none` by
    rule, with `judged` false. A case with candidates and no saved call is absent."""
    by_case = {case["case"]: case for case in cases}
    out, spend, calls = {}, {}, {}
    for path in sorted(Path(folder).glob("judgments/*.jsonl.gz")):
        rows = read_jsonl_gz(path)
        if not rows:
            continue
        judge = rows[0]["judge"]
        spend[judge] = sum(row["cost_usd"] for row in rows)
        calls[judge] = sum(len(row["attempts"]) for row in rows)
        verdicts = {}
        for row in rows:
            verdict = row["verdict"] or {"verdict": "error", "finding": None, "reason": ""}
            verdicts[row["case"]] = {**verdict, "judged": True}
        for case in cases:
            if not case["candidates"]:
                verdicts[case["case"]] = {"verdict": "different_or_none", "finding": None, "judged": False,
                                          "reason": "no candidate finding was retrieved from the report"}
        out[judge] = {name: verdict for name, verdict in verdicts.items() if name in by_case}
    return out, spend, calls


def percent(value, digits=1):
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def number(value, digits=2):
    return "-" if value is None else f"{value:.{digits}f}"


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] + ["---:"] * (len(header) - 1)) + " |"]
    return "\n".join(lines + ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows])


def analyse(plan, judgments, label_data=None):
    """Every number of the study from the case list and the saved verdicts. `label_data` adds the exploratory
    table."""
    cases = plan["cases"]
    judges = sorted(judgments)
    by_key = {(case["repo"], case["label"], case["system"]): case for case in cases}
    done = [case for case in cases if all(case["case"] in judgments[j] for j in judges)]
    done_names = {case["case"] for case in done}
    verdict = lambda judge, case: judgments[judge][case["case"]]["verdict"]
    credit = lambda judge, case, rule="lenient": verdict(judge, case) in CREDIT_RULES[rule]
    summary = {"judges": judges, "cases": len(cases), "cases_reviewed": len(done),
               "cases_decided_by_rule": sum(not case["candidates"] for case in done)}

    # Agreement of the two judges, on the cases that both judged.
    called = [case for case in done if case["candidates"]]
    groups = {"all judged cases": called, "pilot": [case for case in called if case["pilot"]],
              "required sample": [case for case in called if case["required"]],
              "target description published": [case for case in called if case["description_published"]],
              "target description withheld": [case for case in called if not case["description_published"]]}
    for name, *_ in COMPARISONS:
        for kind in ("changed", "both-match", "both-miss"):
            groups[f"{name}:{kind}"] = [case for case in called if f"{name}:{kind}" in case["strata"]]
    for system in FULL_PASS_SYSTEMS:
        groups[f"full-pass:{system}"] = [case for case in called if f"full-pass:{system}" in case["strata"]]
    summary["agreement"] = {}
    if len(judges) == 2:
        for name, group in groups.items():
            parsed = [case for case in group if "error" not in (verdict(judges[0], case), verdict(judges[1], case))]
            summary["agreement"][name] = {
                **agreement([(verdict(judges[0], case), verdict(judges[1], case)) for case in parsed]),
                "errors": [sum(verdict(j, case) == "error" for case in group) for j in judges]}
    summary["verdicts"] = {judge: {name: {v: sum(verdict(judge, case) == v for case in group)
                                          for v in (*VERDICTS, "error")}
                                   for name, group in groups.items()} for judge in judges}

    # Strict matching against each judge.
    summary["strict_against_judge"] = {}
    scopes = {"all reviewed cases": done,
              **{f"full-pass:{system}": [case for case in done if f"full-pass:{system}" in case["strata"]]
                 for system in FULL_PASS_SYSTEMS}}
    for scope, group in scopes.items():
        for rule in STRICT_RULES:
            for judge in judges:
                for hit in (True, False):
                    rows = [case for case in group if case["strict"][rule] is hit]
                    summary["strict_against_judge"].setdefault(scope, {}).setdefault(rule, {}).setdefault(judge, {})[
                        "strict_match" if hit else "strict_miss"] = {
                        "cases": len(rows), "no_candidate": sum(not case["candidates"] for case in rows),
                        **{v: sum(verdict(judge, case) == v for case in rows) for v in (*VERDICTS, "error")}}

    # Sensitivity of each comparison.
    summary["comparisons"] = {}
    for name, focus, reference, claim in COMPARISONS:
        spec = plan["comparisons"][name]
        labels = {kind: [tuple(key) for key in keys] for kind, keys in spec["labels"].items()}
        full = {focus, reference} == set(FULL_PASS_SYSTEMS) and all(
            case["case"] in done_names for case in cases if case["system"] in FULL_PASS_SYSTEMS)
        reviewed = sorted({(case["repo"], case["label"]) for case in cases} if full
                          else {key for keys in labels.values() for key in keys})
        pair = lambda key: (by_key.get((*key, focus)), by_key.get((*key, reference)))
        reviewed = [key for key in reviewed if all(case["case"] in done_names for case in pair(key))]
        entry = {"focus": focus, "reference": reference, "claim": claim, "labels_reviewed": len(reviewed),
                 "all_labels_reviewed": full, "population": spec["population"],
                 "sampled": {kind: len(keys) for kind, keys in labels.items()}, "strict": {}, "judged": {}}
        for rule in STRICT_RULES:
            gained = [key for key in reviewed if pair(key)[0]["strict"][rule] and not pair(key)[1]["strict"][rule]]
            lost = [key for key in reviewed if pair(key)[1]["strict"][rule] and not pair(key)[0]["strict"][rule]]
            entry["strict"][rule] = {"gained": len(gained), "lost": len(lost), "difference": len(gained) - len(lost)}
            for judge in judges:
                for credit_rule in CREDIT_RULES:
                    counts = {side: dict.fromkeys(("holds", "both_credited", "neither_credited", "reversed"), 0)
                              for side in ("gained", "lost")}
                    unsettled = 0
                    for side, keys in (("gained", gained), ("lost", lost)):
                        for key in keys:
                            a, b = pair(key)
                            counts[side][sensitivity_class(credit(judge, a, credit_rule),
                                                           credit(judge, b, credit_rule), side == "gained")] += 1
                            unsettled += any(verdict(judge, c) in ("indeterminate", "error") for c in (a, b))
                    entry["judged"].setdefault(judge, {}).setdefault(credit_rule, {})[rule] = {
                        **counts, "labels_with_indeterminate_or_error": unsettled}
        for judge in judges:
            for credit_rule in CREDIT_RULES:
                split = {"focus_only": 0, "reference_only": 0, "both": 0, "neither": 0}
                by_stratum = {}
                for key in reviewed:
                    a, b = pair(key)
                    fa, fb = credit(judge, a, credit_rule), credit(judge, b, credit_rule)
                    cell = "both" if fa and fb else "focus_only" if fa else "reference_only" if fb else "neither"
                    split[cell] += 1
                    kind = next((k for k, keys in labels.items() if key in keys), "not sampled")
                    by_stratum.setdefault(kind, dict.fromkeys(split, 0))[cell] += 1
                entry["judged"][judge][credit_rule]["split"] = {
                    **split, "difference": split["focus_only"] - split["reference_only"],
                    "sign_test": sign_test(split["focus_only"], split["reference_only"]), "by_stratum": by_stratum}
        for credit_rule in CREDIT_RULES:
            entry.setdefault("conclusion", {})[credit_rule] = conclusion(
                claim, entry["strict"]["anchored"]["difference"],
                [(entry["judged"][j][credit_rule]["split"]["focus_only"],
                  entry["judged"][j][credit_rule]["split"]["reference_only"]) for j in judges]) if judges else None
        summary["comparisons"][name] = entry

    # Judged recall of the full pass.
    summary["full_pass"] = None
    full_cases = {system: [case for case in cases if case["system"] == system
                           and f"full-pass:{system}" in case["strata"]] for system in FULL_PASS_SYSTEMS}
    if judges and all(case["case"] in done_names for group in full_cases.values() for case in group):
        repos = sorted({case["repo"] for case in cases})
        measures = {}
        for rule in STRICT_RULES:
            measures[f"strict {rule}"] = lambda case, rule=rule: case["strict"][rule]
        for judge in judges:
            for credit_rule in CREDIT_RULES:
                measures[f"{judge} {credit_rule}"] = lambda case, j=judge, r=credit_rule: credit(j, case, r)
                kept = credited_once([
                    (case["case"], (case["system"], case["repo"]),
                     tuple(case["candidates"][judgments[judge][case["case"]]["finding"]][k]
                           for k in ("file", "start_line", "cwe")), verdict(judge, case))
                    for group in full_cases.values() for case in group if credit(judge, case, credit_rule)])
                measures[f"{judge} {credit_rule}, one label for each finding"] = (
                    lambda case, kept=kept: case["case"] in kept)
        if len(judges) == 2:
            for credit_rule in CREDIT_RULES:
                measures[f"both judges {credit_rule}"] = lambda case, r=credit_rule: all(
                    credit(j, case, r) for j in judges)
        out = {}
        for measure, hit in measures.items():
            recall = {system: {repo: (lambda group: sum(hit(case) for case in group) / len(group))(
                [case for case in full_cases[system] if case["repo"] == repo]) for repo in repos}
                for system in FULL_PASS_SYSTEMS}
            diffs = [recall["amr-plus"][repo] - recall["amr"][repo] for repo in repos]
            low, high = bootstrap(diffs)
            out[measure] = {"amr": sum(recall["amr"].values()) / len(repos),
                            "amr-plus": sum(recall["amr-plus"].values()) / len(repos),
                            "credited_labels": {system: sum(hit(case) for case in full_cases[system])
                                                for system in FULL_PASS_SYSTEMS},
                            "difference": sum(diffs) / len(repos), "interval": [low, high], "per_repository": recall}
        summary["full_pass"] = {"repositories": len(repos), "labels": len(full_cases["amr"]), "measures": out}
    # Exploratory: the full pass, split by whether the benchmark publishes a description of the label.
    summary["full_pass_by_description"] = None
    if summary["full_pass"]:
        summary["full_pass_by_description"] = {}
        for system in FULL_PASS_SYSTEMS:
            for published in (True, False):
                group = [case for case in full_cases[system] if case["description_published"] is published]
                summary["full_pass_by_description"].setdefault(system, {})[
                    "published" if published else "withheld"] = {
                    "labels": len(group),
                    **{f"strict {rule}": sum(case["strict"][rule] for case in group) for rule in STRICT_RULES},
                    **{f"{judge} {credit_rule}": sum(credit(judge, case, credit_rule) for case in group)
                       for judge in judges for credit_rule in ("root_cause", "lenient")}}

    # Exploratory: where the finding that a judge credits stands against a label that the direct rule misses.
    summary["credited_strict_misses"] = None
    if label_data:
        summary["credited_strict_misses"] = {}
        for system in FULL_PASS_SYSTEMS:
            group = [case for case in done if f"full-pass:{system}" in case["strata"] and not case["strict"]["direct"]]
            for judge in judges:
                cells = {v: dict.fromkeys(RELATIONS, 0) for v in CREDIT}
                for case in group:
                    if verdict(judge, case) in CREDIT:
                        chosen = case["candidates"][judgments[judge][case["case"]]["finding"]]
                        cells[verdict(judge, case)][finding_relation(label_data[case["repo"]][case["label"]], chosen)] += 1
                summary["credited_strict_misses"].setdefault(system, {})[judge] = {"strict_misses": len(group), **cells}
    return summary


def render(summary, spend, calls):
    judges = summary["judges"]
    lines = ["# Tables of the blinded review", "",
             "Written by `evals/realvuln/analysis/blind_review.py tables` from the saved judgments, without a model call.",
             "", "## Judges and spend", "",
             table(["Judge", "Requests", "Billed spend"],
                   [[judge, calls.get(judge, 0), f"${spend.get(judge, 0):.2f}"] for judge in judges]
                   + [["Total", sum(calls.values()), f"${sum(spend.values()):.2f}"]]), "",
             f"Cases in the list: {summary['cases']}. Cases with a verdict of each judge: {summary['cases_reviewed']}. "
             f"Of these, {summary['cases_decided_by_rule']} had no candidate finding and are `different_or_none` by "
             "rule, without a call.", ""]
    if summary["agreement"]:
        lines += ["## Agreement of the two judges", "",
                  "Cases that both judges judged with a parsed verdict. "
                  "Credit is `same_root_cause` or `same_issue_other_location`.", "",
                  table(["Cases", "n", "Same verdict of four", "Kappa, four verdicts", "Same credit decision",
                         "Kappa, credit", "Kappa, credit, no indeterminate case",
                         f"Indeterminate, {judges[0]}", f"Indeterminate, {judges[1]}", "Errors"],
                        [[name, a["cases"], percent(a["agree_four"]), number(a["kappa_four"]),
                          percent(a["agree_credit"]), number(a["kappa_credit"]),
                          number(a["kappa_credit_without_indeterminate"]),
                          f"{a['indeterminate'][0]} ({percent(a['indeterminate'][0] / a['cases'] if a['cases'] else None)})",
                          f"{a['indeterminate'][1]} ({percent(a['indeterminate'][1] / a['cases'] if a['cases'] else None)})",
                          f"{a['errors'][0]} + {a['errors'][1]}"]
                         for name, a in summary["agreement"].items()]), ""]
    lines += ["## Strict matching against each judge", "",
              "The judge saw the findings before the anchored merge. "
              "`No candidate` cases are `different_or_none` by rule and are also counted in that column.", ""]
    for scope, by_rule in summary["strict_against_judge"].items():
        rows = []
        for rule, by_judge in by_rule.items():
            for judge, cells in by_judge.items():
                for name, cell in cells.items():
                    if cell["cases"]:
                        rows.append([f"{rule}, {name.replace('_', ' ')}, {judge}", cell["cases"],
                                     *(f"{cell[v]} ({percent(cell[v] / cell['cases'])})" for v in VERDICTS),
                                     cell["error"], cell["no_candidate"]])
        if rows:
            lines += [f"### {scope}", "",
                      table(["Strict rule, strict status, judge", "Cases", *VERDICTS, "error", "No candidate"], rows), ""]
    lines += ["## Sensitivity of each comparison", ""]
    for name, entry in summary["comparisons"].items():
        lines += [f"### {name}", "",
                  f"Labels reviewed for both systems: {entry['labels_reviewed']}"
                  + (" (every label)." if entry["all_labels_reviewed"] else
                     f" ({entry['sampled']['changed']} changed, {entry['sampled']['both-match']} of "
                     f"{entry['population']['both-match']} matched by both, {entry['sampled']['both-miss']} of "
                     f"{entry['population']['both-miss']} missed by both)."), ""]
        rows = []
        for rule in STRICT_RULES:
            for side in ("gained", "lost"):
                for judge in judges:
                    for credit_rule in CREDIT_RULES:
                        cell = entry["judged"][judge][credit_rule][rule]
                        rows.append([f"{rule}, {side} by {entry['focus']}, {judge}, {credit_rule}",
                                     entry["strict"][rule][side], *(cell[side][k] for k in
                                                                    ("holds", "both_credited", "neither_credited",
                                                                     "reversed"))])
        lines += [table(["Strict rule, side, judge, credit rule", "Labels", "Holds", "Both credited",
                         "Neither credited", "Reversed"], rows), ""]
        rows = [[f"{judge}, {credit_rule}", s["focus_only"], s["reference_only"], s["both"], s["neither"],
                 f"{s['difference']:+d}", f"{entry['strict']['anchored']['difference']:+d}",
                 f"{entry['strict']['direct']['difference']:+d}", number(s["sign_test"], 3)]
                for judge in judges for credit_rule in CREDIT_RULES
                for s in [entry["judged"][judge][credit_rule]["split"]]]
        lines += [table(["Judge, credit rule", f"Only {entry['focus']} credited", f"Only {entry['reference']} credited",
                         "Both", "Neither", "Judged difference", "Strict difference, anchored",
                         "Strict difference, direct", "Sign test"], rows), "",
                  f"Conclusion under the judged rule on the reviewed labels: **{entry['conclusion']['lenient']}** "
                  f"(with credit for the same root cause only: {entry['conclusion']['root_cause']}).", ""]
    if summary["full_pass"]:
        full = summary["full_pass"]
        lines += ["## Full pass: recall of AMR and AMR+", "",
                  f"{full['labels']} labels of {full['repositories']} repositories, each repository weighted equally. "
                  "The interval is a 95% paired bootstrap over repositories, 10,000 resamples.", "",
                  table(["Measure", "AMR", "AMR+", "Credited labels, AMR", "Credited labels, AMR+", "Difference",
                         "95% interval"],
                        [[measure, percent(m["amr"], 2), percent(m["amr-plus"], 2), m["credited_labels"]["amr"],
                          m["credited_labels"]["amr-plus"], f"{100 * m['difference']:+.2f}",
                          f"{100 * m['interval'][0]:+.2f} to {100 * m['interval'][1]:+.2f}"]
                         for measure, m in full["measures"].items()]), ""]
    if summary.get("full_pass_by_description"):
        rows = [[f"{system}, description {kind}", *cells.values()]
                for system, by_kind in summary["full_pass_by_description"].items() for kind, cells in by_kind.items()]
        header = list(next(iter(summary["full_pass_by_description"]["amr"].values())))
        lines += ["## Exploratory, not preregistered: the full pass by published description", "",
                  "Credited labels, not weighted by repository. "
                  "For a label without a published description the judge infers the flaw from the CWE, the class and "
                  "the code.", "", table(["System, labels", *header], rows), ""]
    if summary.get("credited_strict_misses"):
        rows = [[f"{system}, {judge}, {v}", sum(cells[v].values()), *(cells[v][r] for r in RELATIONS)]
                for system, by_judge in summary["credited_strict_misses"].items()
                for judge, cells in by_judge.items() for v in CREDIT]
        lines += ["## Exploratory, not preregistered: the finding behind a credited strict miss", "",
                  "Labels of the full pass that the direct strict rule misses and a judge credits. "
                  "The columns say where the finding that the judge names stands under the matcher's own checks: "
                  f"the same file with the start line within {MATCHER_TOLERANCE} lines of the label's range, and an "
                  "accepted CWE. A finding that passes both checks is a strict miss when the matcher gave it to "
                  "another label.", "",
                  table(["System, judge, verdict", "Credited strict misses", *RELATIONS], rows), ""]
    return "\n".join(lines)


def adjudication(plan, judgments, prompts, seed):
    """The blinded sheet for the human check and its key: every disagreement of the two judges and a seeded sample of
    their agreements, in a seeded order."""
    judges = sorted(judgments)
    rows, agreed = [], {}
    for case in plan["cases"]:
        if not case["candidates"] or not all(case["case"] in judgments[j] for j in judges):
            continue
        first, second = (judgments[j][case["case"]]["verdict"] for j in judges)
        if first != second:
            rows.append((case, "disagreement"))
        else:
            agreed.setdefault(first, []).append(case)
    for verdict, group in sorted(agreed.items()):
        rng = random.Random(digest(seed, "adjudication", verdict))
        group = sorted(group, key=lambda case: case["case"])
        rows += [(case, "agreement sample") for case in rng.sample(group, min(ADJUDICATION_AGREEMENTS_PER_VERDICT,
                                                                             len(group)))]
    rows.sort(key=lambda row: digest(seed, "sheet", row[0]["case"]))
    sheet, key = [], []
    for index, (case, why) in enumerate(rows):
        review = f"R{index + 1:04d}"
        sheet.append({"review_id": review, "reviewer_verdict": "", "reviewer_finding": "", "reviewer_reason": "",
                      "reviewer": "", "evidence": prompts[case["case"]]})
        key.append({"review_id": review, "case": case["case"], "selected_as": why,
                    **{f"judge_{n + 1}_{field}": judgments[judge][case["case"]].get(field)
                       for n, judge in enumerate(judges) for field in ("verdict", "finding", "reason")}})
    return sheet, key, judges


def write_csv(path, rows, header):
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def cmd_tables(args):
    plan = load(args.study / "cases.json")
    judgments, spend, calls = load_judgments(args.study, plan["cases"])
    if not judgments:
        raise SystemExit(f"no judgments in {args.study / 'judgments'}")
    labels = load(args.study / "labels.json") if (args.study / "labels.json").exists() else None
    summary = analyse(plan, judgments, labels)
    summary["spend_usd"] = {judge: round(value, 4) for judge, value in spend.items()}
    summary["requests"] = calls
    save(args.study / "summary.json", summary)
    (args.study / "tables.md").write_text(render(summary, spend, calls) + "\n")
    prompts = {row["case"]: row["prompt"] for row in read_jsonl_gz(args.study / "prompts.jsonl.gz")}
    sheet, key, judges = adjudication(plan, judgments, prompts, plan["seed"])
    write_csv(args.study / "adjudication_sheet.csv", sheet,
              ["review_id", "reviewer_verdict", "reviewer_finding", "reviewer_reason", "reviewer", "evidence"])
    write_csv(args.study / "adjudication_key.csv", key,
              ["review_id", "case", "selected_as"] + [f"judge_{n + 1}_{field}" for n in range(len(judges))
                                                      for field in ("verdict", "finding", "reason")])
    save(args.study / "adjudication_judges.json", {f"judge_{n + 1}": judge for n, judge in enumerate(judges)})
    print(f"{len(sheet)} rows in the adjudication sheet; tables in {args.study / 'tables.md'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract")
    extract.add_argument("--archive", type=Path, required=True, help="folder with the archived work directories")
    extract.add_argument("--curve", type=Path, required=True, help="budget_curve.json, for the runs of the pool at 1x")
    extract.add_argument("--out", type=Path, required=True, help="findings.json.gz")
    cases = commands.add_parser("cases")
    cases.add_argument("--findings", type=Path, required=True)
    cases.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout at the pinned commit")
    cases.add_argument("--snapshots", type=Path, required=True, help="folder of the exported repository snapshots")
    cases.add_argument("--seed", type=int, default=SEED)
    cases.add_argument("--out", type=Path, required=True)
    judge = commands.add_parser("judge")
    judge.add_argument("--judge", required=True, help="model id on the endpoint")
    judge.add_argument("--cases", type=Path, required=True, help="folder with cases.json and prompts.jsonl.gz")
    judge.add_argument("--subset", choices=["pilot", "required", "all"], required=True)
    judge.add_argument("--out", type=Path, required=True, help="run folder for the saved calls")
    judge.add_argument("--max-usd", type=float, required=True, help="stop when the run folder's spend reaches this")
    judge.add_argument("--workers", type=int, default=8)
    judge.add_argument("--retry-errors", action="store_true")
    judge.add_argument("--api-base-url", default=API_BASE_URL)
    judge.add_argument("--api-key-env", default="SAIL_API_KEY")
    pack = commands.add_parser("pack")
    pack.add_argument("--run", type=Path, required=True)
    pack.add_argument("--out", type=Path, required=True)
    labels = commands.add_parser("labels")
    labels.add_argument("--study", type=Path, required=True)
    labels.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout at the pinned commit")
    tables = commands.add_parser("tables")
    tables.add_argument("--study", type=Path, required=True)
    args = parser.parse_args()
    {"extract": cmd_extract, "cases": cmd_cases, "judge": cmd_judge, "pack": cmd_pack, "labels": cmd_labels,
     "tables": cmd_tables}[args.command](args)


if __name__ == "__main__":
    main()
