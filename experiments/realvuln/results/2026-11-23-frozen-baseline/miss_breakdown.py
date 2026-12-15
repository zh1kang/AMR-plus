"""Where each RealVuln label is lost in each MapReduce replicate: scope, selection, dispatch, reading, Map, Reduce, CWE.

usage: miss_breakdown.py WORK BENCH RECORDS OUT

WORK is the campaign work directory (with runs/ and snapshots/), BENCH the RealVuln checkout, RECORDS this
directory's records/. "Read" means some Map worker read a line within 10 lines of the label (the matcher's tolerance)."""
import json, sys
from pathlib import Path

WORK, BENCH, RECORDS, OUT = map(Path, sys.argv[1:5])
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import realvuln as rv  # noqa: E402

bench = rv.Benchmark(BENCH)
scorer = rv.Scorer(bench)
TOL = 10
ORDER = ["found", "wrong_cwe", "reduce_dropped", "read_not_flagged", "lines_not_read", "shard_not_finished",
         "not_dispatched", "not_selected", "out_of_scope", "no_plan"]


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def located(repo, results, truth):
    """Labels a results file hits at the right file and lines, any CWE."""
    if not results.exists():
        return set()
    findings = scorer.get_parser("mapreduce").parse(str(results))
    import dataclasses
    hits = scorer.match([dataclasses.replace(f, cwe=rv.ANY_CWE) for f in findings], scorer.any_cwe(truth))
    return {r.ground_truth_id for r in hits if r.classification == "TP"}


def merge(lines):
    out = []
    for n in sorted(lines):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def locations(label):
    loc = label.get("location") or {}
    yield label["file"], loc.get("start_line"), loc.get("end_line")
    for alt in label.get("acceptable_locations", []):
        yield alt.get("file"), alt.get("start_line"), alt.get("end_line")


rows, reads_out = [], {}
for rec_path in sorted((RECORDS / "mapreduce").glob("*/record.json")):
    record = load(rec_path)
    repo, rep = record["repo"], record["repetition"]
    truth = scorer.load_ground_truth(str(bench.ground_truth(repo)))
    labels = [f for f in load(bench.ground_truth(repo))["findings"]
              if f.get("is_vulnerable") and not scorer.is_non_scoring(f)]
    run = WORK / "runs" / "mapreduce" / f"{repo}-{rep}"
    found = set((record.get("scores") or {}).get("final", {}).get("matched_labels") or [])
    loc_final = located(repo, run / "results.json", truth)
    loc_map = located(repo, run / "map-results.json", truth)
    art = WORK / record["artifacts"] if record.get("artifacts") else None
    snapshot = (WORK / "snapshots" / repo).resolve()
    files = {f["path"]: f for f in load(art / "files.json", [])} if art else {}
    shards = load(art / "shards.json", []) if art else []
    shard_records = {p.stem: load(p, {}) for p in art.glob("shard-*.json")} if art else {}
    file_shards = {}
    for batch in shards:
        for s in batch["signals"]:
            file_shards.setdefault(s["file"], set()).add(batch["id"])
    read = {}
    for r in shard_records.values():
        for item in (r.get("reads") or []) + ((r.get("checkpoint") or {}).get("reads") or []):
            if item.get("error") or item.get("first_line") is None:
                continue
            try:
                rel = Path(item["path"]).resolve().relative_to(snapshot).as_posix()
            except ValueError:
                continue
            read.setdefault(rel, set()).update(range(item["first_line"], (item.get("last_line") or item["first_line"]) + 1))
    reads_out[f"{repo}-{rep}"] = {"status": record["status"], "selected_files": sorted(p for p, f in files.items() if f["status"] == "selected"),
                                  "reads": {p: merge(v) for p, v in sorted(read.items())}}

    def stage_at(path, start, end):
        if not files:
            return "no_plan"
        lines = read.get(path, set())
        window = set(range((start or 1) - TOL, (end or start or 1) + TOL + 1)) if start else None
        if (window and lines & window) or (not window and lines):
            return "read"
        f = files.get(path)
        if f is None or f["status"] == "outside_scope":
            return "out_of_scope"
        if f["status"] != "selected":
            return "not_selected"
        ids = file_shards.get(path, set())
        ran = [shard_records[i] for i in ids if i in shard_records]
        if not ran:
            return "not_dispatched"
        if not any(r.get("status") == "complete" for r in ran):
            return "shard_not_finished"
        return "lines_not_read"

    for label in labels:
        lid = label["id"]
        if lid in found:
            stage = "found"
        elif lid in loc_final:
            stage = "wrong_cwe"
        elif lid in loc_map:
            stage = "reduce_dropped"
        else:
            stages = [stage_at(*loc) for loc in locations(label)]
            stage = "read_not_flagged" if "read" in stages else min(stages, key=ORDER.index)
        sel = any(files.get(p, {}).get("status") == "selected" for p, _, _ in locations(label))
        rows.append({"repo": repo, "rep": rep, "status": record["status"], "label": lid, "file": label["file"], "selected": sel,
                     "cwe": label["primary_cwe"], "stage": stage})

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "miss-breakdown.json").write_text(json.dumps(rows, indent=0) + "\n")
(OUT / "mapreduce-reads.json").write_text(json.dumps(reads_out, separators=(",", ":")) + "\n")

from collections import Counter, defaultdict
by = defaultdict(Counter)
for r in rows:
    by[r["repo"]][r["stage"]] += 1
print("per run-label stage counts (3 replicates pooled)")
print(f"{'repo':46s}" + "".join(f"{s[:12]:>13s}" for s in ORDER))
tot = Counter()
for repo, c in sorted(by.items()):
    tot.update(c)
    print(f"{repo:46s}" + "".join(f"{c[s]:13d}" for s in ORDER))
print(f"{'TOTAL':46s}" + "".join(f"{tot[s]:13d}" for s in ORDER))

# labels some run found and another missed: why the missing run lost it
per_label = defaultdict(dict)
for r in rows:
    per_label[(r["repo"], r["label"])][r["rep"]] = r["stage"]
gap = Counter()
gap_repo = defaultdict(Counter)
never = Counter()
for (repo, lid), reps in per_label.items():
    if "found" in reps.values():
        for s in reps.values():
            if s != "found":
                gap[s] += 1
                gap_repo[repo][s] += 1
    else:
        best = min(reps.values(), key=ORDER.index)
        never[best] += 1
print("\nfound by another replicate, missed here: stage in the missing replicate")
for s in ORDER[1:]:
    print(f"  {s:20s}{gap[s]}")
print("\nnever found by any replicate: furthest stage any replicate reached")
for s in ORDER[1:]:
    print(f"  {s:20s}{never[s]}")
(OUT / "miss-summary.json").write_text(json.dumps({"stage_order": ORDER, "per_repo": {k: dict(v) for k, v in by.items()},
    "total": dict(tot), "union_gap": dict(gap), "union_gap_per_repo": {k: dict(v) for k, v in gap_repo.items()},
    "never_found_furthest_stage": dict(never)}, indent=1) + "\n")
