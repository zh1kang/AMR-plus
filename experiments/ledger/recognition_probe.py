"""Recognition probe: do read-and-unflagged misses persist under a different reader? (PLAN.md step 2a.)

Development set only. The gate-1 miss audit marks 17 sampled labels as locally solvable: a Map worker read the
vulnerable code and reported nothing. The frozen baseline's shard prompts were not kept, so each label's file is
rebuilt as its own Map shard: a saved plan with one whole-file selector per file, and `--batch-size 1`, so the harness
builds every shard itself. Each label file gets a matched control: a file of the same repository and extension that
the plan selected, holds no label and is closest in length. Every reader sees the same shards.

Subcommands:
  select  write probe.json: the 17 labels, their files and the matched controls
  plans   write one plan per repository under WORK/plans
  run     run one reader over every repository's plan, REPEATS times
  score   score each shard's Map findings with RealVuln's matcher and write the tables

    python3 evals/ledger/recognition_probe.py select --realvuln REALVULN --out OUT
    python3 evals/ledger/recognition_probe.py plans --probe OUT/probe.json --work WORK
    python3 evals/ledger/recognition_probe.py run --probe OUT/probe.json --work WORK --reader deepseek --agent AGENT
    python3 evals/ledger/recognition_probe.py score --probe OUT/probe.json --work WORK --realvuln REALVULN --out OUT
"""

import argparse
import dataclasses
import gzip
import json
import os
import shutil
import statistics as st
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "realvuln"))
import simulate_realvuln as S  # noqa: E402

RESULTS = HERE.parent / "realvuln" / "results"
BASELINE = RESULTS / "2026-11-23-frozen-baseline"
AUDIT = RESULTS / "gate1-miss-audit"
LEDGERS = RESULTS / "2026-11-26-ledger-simulation" / "ledgers.json.gz"
SETTINGS = ["--batch-size", "1", "--map-turns", "16", "--reduce-turns", "4", "--scan-output-tokens", "16384"]
# A `cc` reader without `effort` answers without thinking: `claude -p` thinks only when given an effort level.
READERS = {
    "deepseek": {"model": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "harness": None},
    "sonnet": {"model": "claude-sonnet-5-5", "harness": "cc"},
    "sonnet-high": {"model": "claude-sonnet-5-5", "harness": "cc", "effort": "high"},
    "fable-high": {"model": "claude-fable-5-2", "harness": "cc", "effort": "high"},
}
SAIL = "https://api.sailresearch.com/v1"
U64_MAX = 18446744073709551615


def load(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def label_files(entry):
    return {entry["file"], *(a.get("file") for a in entry.get("acceptable_locations", []))}


def lines(path):
    try:
        return max(len(path.read_text(errors="replace").splitlines()), 1)
    except OSError:
        return 0


def pick_control(target, selected, size, excluded):
    """The selected non-test file of the target's extension and kind, not minified, closest in length."""
    ext = target.rsplit(".", 1)[-1]
    pool = [p for p in selected if p.rsplit(".", 1)[-1] == ext and p not in excluded and not S.is_test(p)
            and size.get(p) and S.tier(p) == S.tier(target) and ".min." not in p.rsplit("/", 1)[-1]]
    return min(pool, key=lambda p: (abs(size[p] - size[target]), p))


def select(args):
    import realvuln as rv
    bench = rv.Benchmark(args.realvuln)
    buckets = {c["label"]: c["bucket"] for c in load(AUDIT / "classifications.json")}
    items = [i for i in load(AUDIT / "sample.json")["items"] if buckets[i["label"]] == "locally_solvable"]
    ledgers = json.loads(gzip.decompress(LEDGERS.read_bytes()))
    probe = {"labels": [], "controls": [], "files": {}}
    for item in items:
        probe["labels"].append({"label": item["label"], "repo": item["repo"], "file": item["file"],
                                "cwe": item["cwe"],
                                "missed_in": [r["rep"] for r in item["replicates"] if r["stage"] == "read_not_flagged"]})
    for repo in sorted({x["repo"] for x in probe["labels"]}):
        truth = json.loads(bench.ground_truth(repo).read_text())["findings"]
        with_labels = set().union(*(label_files(f) for f in truth))
        snapshot = args.work / "snapshots" / repo if args.work else None
        targets = sorted({x["file"] for x in probe["labels"] if x["repo"] == repo})
        selected = sorted({p for key, led in ledgers.items() if key.rsplit("-", 1)[0] == repo
                           for p, f in led["files"].items() if f.get("status") == "selected"})
        size = {p: f["lines"] for led in ledgers.values() for p, f in led["files"].items() if "lines" in f}
        taken = set(targets)
        for target in targets:
            control = pick_control(target, selected, size, taken | with_labels)
            taken.add(control)
            probe["controls"].append({"repo": repo, "file": control, "matched_to": target})
        for path in sorted(taken):
            probe["files"][f"{repo}:{path}"] = size.get(path) or (lines(snapshot / path) if snapshot else 0)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "probe.json").write_text(json.dumps(probe, indent=1) + "\n")
    print(f"{len(probe['labels'])} labels in {len({(x['repo'], x['file']) for x in probe['labels']})} files, "
          f"{len(probe['controls'])} controls, {len({x['repo'] for x in probe['labels']})} repositories")


def plans(args):
    import realvuln as rv
    probe = load(args.probe)
    snapshot_sha = {}
    for path in (BASELINE / "records" / "mapreduce").glob("*/record.json"):
        rec = load(path)
        sha = (rec.get("provenance") or {}).get("snapshot_sha256")
        if sha:
            snapshot_sha[rec["repo"]] = sha
    out = args.work / "plans"
    out.mkdir(parents=True, exist_ok=True)
    by_repo = defaultdict(list)
    for x in probe["labels"] + probe["controls"]:
        if x["file"] not in by_repo[x["repo"]]:
            by_repo[x["repo"]].append(x["file"])
    for repo, files in sorted(by_repo.items()):
        selectors = [{"id": f"probe-{index + 1}", "purpose": "File assigned for investigation.", "languages": [],
                      "path_prefix": path, "matcher": {"kind": "lexical", "pattern": r"\A"}}
                     for index, path in enumerate(sorted(files))]
        plan = {"version": 1, "prompt_version": 3, "task_kind": "localization", "task": rv.TASK,
                "task_sha256": rv.hashlib.sha256(rv.TASK.encode()).hexdigest(), "snapshot_sha256": snapshot_sha[repo],
                "max_file_bytes": U64_MAX, "planner_model": READERS["deepseek"]["model"],
                "scope": "Visible UTF-8 regular files, including ignored paths",
                "decomposition": {"selectors": selectors, "limitations": "Recognition probe: assigns whole files."}}
        (out / f"{repo}.json").write_text(json.dumps(plan, indent=1) + "\n")
        print(f"{repo}: {len(files)} files")


def run(args):
    reader = READERS[args.reader]
    plan_paths = sorted((args.work / "plans").glob("*.json"))
    if reader["harness"]:
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG") if k in os.environ}
        env["AGENT_CODE_API_KEY"] = "unused"
        provider = ["--api-base-url", "http://127.0.0.1:9/v1"]
        harness = ["--harness", reader["harness"], "--harnesses-dir", str(REPO_ROOT / "harnesses"),
                   "--harness-python", args.harness_python]
    else:
        key = os.environ.get(args.api_key_env)
        if not key:
            raise SystemExit(f"{args.api_key_env} is not set")
        env = {**os.environ, "AGENT_CODE_API_KEY": key}
        provider, harness = ["--api-base-url", SAIL], []

    def job(pair):
        plan_path, rep = pair
        repo = plan_path.stem
        art = args.work / "runs" / args.reader / f"{repo}-{rep}"
        if (art / "report.json").exists():
            return f"{art.name}: done"
        if art.exists():
            shutil.rmtree(art)
        art.parent.mkdir(parents=True, exist_ok=True)
        cmd = [str(args.agent), *provider, "--model", reader["model"], "security-scan",
               str(args.work / "snapshots" / repo), "--completion", "--format", "json", "--artifacts", str(art),
               "--plan", str(plan_path), *SETTINGS, "--max-concurrency", str(args.concurrency), *harness]
        if reader["harness"]:
            cmd += ["--worker-arg=--transcripts", f"--worker-arg={art}-transcripts"]
        if reader.get("effort"):
            cmd += ["--worker-arg=--effort", f"--worker-arg={reader['effort']}"]
        with open(f"{art}.log", "wb") as log:
            code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=REPO_ROOT).returncode
        status = (load(art / "report.json", {}).get("execution") or {}).get("status")
        return f"{art.name}: exit {code}, {status}"

    jobs = [(p, rep) for rep in range(1, args.repeats + 1) for p in plan_paths]
    with ThreadPoolExecutor(args.scans) as pool:
        for line in pool.map(job, jobs):
            print(line, flush=True)


class Matcher:
    """Strict and location-only matches of one set of findings, through the RealVuln runner's scorer."""

    def __init__(self, realvuln):
        import realvuln as rv
        self.rv = rv
        self.scorer = rv.Scorer(rv.Benchmark(realvuln))
        self.tmp = Path(tempfile.mkdtemp())

    def matched(self, repo, findings):
        rows = []
        for f in findings:
            span = f.get("line_range") or [None, None]
            if not f.get("file") or span[0] is None:
                continue
            rows.append({"file": f["file"], "start_line": int(span[0]), "end_line": int(span[1] or span[0]),
                         "cwe": str(f.get("cwe") or ""), "title": str(f.get("title") or "")[:300]})
        import partial_rerun as P
        path = self.tmp / "results.json"
        path.write_text(json.dumps(self.rv.semgrep(P.rows(rows, self.rv), "mapreduce")))
        sc = self.scorer
        parsed = sc.get_parser("mapreduce").parse(str(path))
        truth = sc.load_ground_truth(str(sc.bench.ground_truth(repo)))
        strict = {r.ground_truth_id for r in sc.match(parsed, truth) if r.classification == "TP"}
        loose = sc.match([dataclasses.replace(f, cwe=self.rv.ANY_CWE) for f in parsed], sc.any_cwe(truth))
        return strict, {r.ground_truth_id for r in loose if r.classification == "TP"}


def score(args):
    probe = load(args.probe)
    matcher = Matcher(args.realvuln)
    labels_by_file = defaultdict(list)
    for x in probe["labels"]:
        labels_by_file[(x["repo"], x["file"])].append(x["label"])
    controls = {(x["repo"], x["file"]) for x in probe["controls"]}
    cells = []
    for reader in READERS:
        for art in sorted((args.work / "runs" / reader).glob("*-[0-9]")):
            if not art.is_dir():
                continue
            repo, rep = art.name.rsplit("-", 1)
            report = load(art / "report.json", {})
            shards = {b["id"]: sorted({s["file"] for s in b["signals"]}) for b in load(art / "shards.json", [])}
            by_shard = defaultdict(list)
            for f in load(art / "map-findings.json", []):
                by_shard[f.get("shard_id")].append(f)
            for shard_id, files in shards.items():
                record = load(art / f"{shard_id}.json")
                if record is None or len(files) != 1:
                    continue
                path = files[0]
                findings = by_shard[shard_id]
                strict, loose = matcher.matched(repo, findings)
                usage = record.get("usage") or {}
                cells.append({"reader": reader, "repo": repo, "rep": int(rep), "file": path, "shard": shard_id,
                              "kind": "label" if (repo, path) in labels_by_file else "control",
                              "status": record.get("status"), "findings": len(findings),
                              "findings_in_file": sum(f.get("file") == path for f in findings),
                              "labels": labels_by_file.get((repo, path), []),
                              "strict": sorted(strict & set(labels_by_file.get((repo, path), []))),
                              "located": sorted(loose & set(labels_by_file.get((repo, path), []))),
                              "other_matches": sorted(strict - set(labels_by_file.get((repo, path), []))),
                              "tokens": {k: usage.get(k) for k in ("input", "cached_input", "output")},
                              "tool_calls": len(record.get("tool_calls") or []),
                              "seconds": round((record.get("elapsed_ms") or 0) / 1000, 1),
                              "scan_status": (report.get("execution") or {}).get("status")})
            assert all((c["repo"], c["file"]) in labels_by_file or (c["repo"], c["file"]) in controls
                       for c in cells)
    report = {"probe": probe, "cells": cells}
    text = render(probe, cells)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "probe-cells.json").write_text(json.dumps(report, indent=1) + "\n")
    (args.out / "table.txt").write_text(text)
    print(text, end="")


def render(probe, cells):
    out = []
    readers = [r for r in READERS if any(c["reader"] == r for c in cells)]
    labels = probe["labels"]
    stages = {i["label"]: [r["stage"] for r in i["replicates"] if r["stage"] != "no_plan"]
              for i in load(AUDIT / "sample.json")["items"]}
    out += ["Per label: strict / location-only hits over completed replays of the label's file. `baseline` is the "
            "frozen baseline's planned DeepSeek replicates on their original shards, scored on final reports.", "",
            "| Label | Repository | baseline found | " + " | ".join(f"{r} strict | {r} located" for r in readers) + " |",
            "| --- | --- | ---: | " + " | ".join("---: | ---:" for _ in readers) + " |"]
    base_rates = []
    summary = {}
    for r in readers:
        summary[r] = {"strict": [], "located": [], "any_strict": 0, "any_located": 0}
    for x in labels:
        found = stages[x["label"]].count("found")
        base_rates.append(found / len(stages[x["label"]]))
        row = [x["label"], x["repo"], f"{found}/{len(stages[x['label']])}"]
        for r in readers:
            runs = [c for c in cells if c["reader"] == r and c["repo"] == x["repo"] and c["file"] == x["file"]
                    and c["status"] == "complete"]
            s = sum(x["label"] in c["strict"] for c in runs)
            loc = sum(x["label"] in c["located"] for c in runs)
            row += [f"{s}/{len(runs)}", f"{loc}/{len(runs)}"]
            if runs:
                summary[r]["strict"].append(s / len(runs))
                summary[r]["located"].append(loc / len(runs))
                summary[r]["any_strict"] += s > 0
                summary[r]["any_located"] += loc > 0
        out.append("| " + " | ".join(row) + " |")
    out += ["", "| Reader | Labels with a replay | Mean strict hit rate | Labels hit at least once (strict) | "
                "Mean location hit rate | Labels located at least once |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
            f"| baseline | {len(base_rates)} | {st.mean(base_rates):.0%} | "
            f"{sum(stages[x['label']].count('found') > 0 for x in labels)} | – | – |"]
    for r in readers:
        s = summary[r]
        out.append(f"| {r} | {len(s['strict'])} | {st.mean(s['strict']) if s['strict'] else 0:.0%} | "
                   f"{s['any_strict']} | {st.mean(s['located']) if s['located'] else 0:.0%} | {s['any_located']} |")
    out += ["", "Flag rates: share of completed shards with at least one Map finding in the assigned file, and mean "
                "findings per shard.", "",
            "| Reader | Kind | Shards | Incomplete | With a finding | Findings per shard |",
            "| --- | --- | ---: | ---: | ---: | ---: |"]
    for r in readers:
        for kind in ("label", "control"):
            sel = [c for c in cells if c["reader"] == r and c["kind"] == kind]
            done = [c for c in sel if c["status"] == "complete"]
            flagged = sum(c["findings_in_file"] > 0 for c in done)
            out.append(f"| {r} | {kind} | {len(sel)} | {len(sel) - len(done)} | "
                       f"{flagged}/{len(done)} ({flagged / max(len(done), 1):.0%}) | "
                       f"{st.mean(c['findings_in_file'] for c in done) if done else 0:.1f} |")
    other = sum(len(c["other_matches"]) for c in cells)
    out += ["", f"Strict matches to other labels in the probe's label files, summed over replays: {other}. Control "
                "files hold no label.", ""]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["select", "plans", "run", "score"])
    parser.add_argument("--realvuln", type=Path, help="RealVuln checkout at the baseline commit")
    parser.add_argument("--work", type=Path, help="work directory with snapshots/ (from realvuln.py prepare)")
    parser.add_argument("--probe", type=Path, help="probe.json written by select")
    parser.add_argument("--out", type=Path, help="results directory")
    parser.add_argument("--reader", choices=sorted(READERS))
    parser.add_argument("--agent", type=Path, help="release build of the agent binary")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scans", type=int, default=2, help="scans at once")
    parser.add_argument("--concurrency", type=int, default=8, help="Map shards at once per scan")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    parser.add_argument("--harness-python", default=sys.executable)
    args = parser.parse_args()
    if args.work:
        args.work = args.work.expanduser().resolve()
    {"select": select, "plans": plans, "run": run, "score": score}[args.command](args)


if __name__ == "__main__":
    main()
