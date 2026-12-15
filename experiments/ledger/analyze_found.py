"""What a second pass should read first: label density and second-pass outcomes on the development set.

Development-set analysis only. It uses the RealVuln labels of the 8 frozen-baseline repositories, which every design
choice so far has already seen, to describe where coverage-lost labels sit. Nothing here may be reported as a result.

1. Density. Over the unassigned, non-test files of each planned baseline replicate (the second pass's pool), how many
   coverage-lost labels each kind of file holds per 1,000 lines. Cost is linear in lines read, so this is labels per
   dollar by feature: size, tier, path keywords, closeness to a file Map flagged, and closeness to an assigned file.
2. Outcomes. For every coverage-lost label whose file a pilot's second pass read: was it found, and how do found and
   missed labels differ (size, tier, closeness, rank position in the list).

    python3 evals/ledger/analyze_found.py --realvuln REALVULN --work WORK --out OUT \\
      [--pilot2 PILOT2_WORK_DIR]
"""

import argparse
import gzip
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import simulate_realvuln as S  # noqa: E402

RESULTS = HERE.parent / "realvuln" / "results"
BASELINE = RESULTS / "2026-11-23-frozen-baseline"
SIMULATION = RESULTS / "2026-11-26-ledger-simulation"
PILOT1 = RESULTS / "2026-11-26-ledger-pilot"
PILOT2 = RESULTS / "2026-11-26-ledger-pilot-2-partial"
COVERAGE = {"not_selected", "lines_not_read", "not_dispatched", "shard_not_finished"}
SIZE_BUCKETS = [(0, 50), (50, 150), (150, 400), (400, 1000), (1000, 10**9)]


def load(path):
    return json.loads(Path(path).read_text())


def size_bucket(lines):
    for low, high in SIZE_BUCKETS:
        if low <= lines < high:
            return f"{low}-{high - 1}" if high < 10**9 else f"{low}+"
    return "?"


def features(path, ledger, flagged, assigned):
    f = ledger["files"][path]
    return {"lines": f["lines"], "size": size_bucket(f["lines"]), "tier": ["code", "markup/config", "other"][S.tier(path)],
            "keywords": min(S.keyword_score(path), 3), "near_flagged": S.dir_distance(path, flagged),
            "near_assigned": S.dir_distance(path, assigned)}


def lost_labels(stages, repo, rep):
    return {lab for (r, p, lab), row in stages.items() if r == repo and p == rep and (
        row["stage"] in COVERAGE or (row["stage"] == "read_not_flagged" and not row["selected"]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True)
    parser.add_argument("--pilot2", type=Path, help="pilot 2 work directory, for the file lists of its runs")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    ledgers = json.loads(gzip.decompress((SIMULATION / "ledgers.json.gz").read_bytes()))
    stages = {(r["repo"], r["rep"], r["label"]): r for r in load(BASELINE / "miss" / "miss-breakdown.json")}
    repos = sorted({key.rsplit("-", 1)[0] for key in ledgers})
    label_files = {}
    for repo in repos:
        for f in load(args.realvuln / "ground-truth" / repo / "ground-truth.json")["findings"]:
            label_files[(repo, f["id"])] = {f["file"], *(a.get("file") for a in f.get("acceptable_locations", []))}

    # 1. Density over the second pass's pool.
    density = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))  # feature -> bucket -> [files, lines, labels]
    for key, ledger in ledgers.items():
        repo, rep = key.rsplit("-", 1)
        rep = int(rep)
        files = ledger["files"]
        flagged = [p for p, f in files.items() if f.get("flagged")]
        assigned = [p for p, f in files.items() if f.get("assigned")]
        pool = [p for p, f in files.items() if f["status"] == "no_match" and not S.is_test(p)]
        lost = lost_labels(stages, repo, rep)
        per_file = defaultdict(int)
        for lab in lost:
            for path in label_files[(repo, lab)] & set(pool):
                per_file[path] += 1
        for path in pool:
            feats = features(path, ledger, flagged, assigned)
            for name in ("size", "tier", "keywords", "near_flagged", "near_assigned"):
                cell = density[name][str(feats[name])]
                cell[0] += 1
                cell[1] += feats["lines"]
                cell[2] += per_file.get(path, 0)
        density["all"]["pool"][0] += len(pool)
        density["all"]["pool"][1] += sum(files[p]["lines"] for p in pool)
        density["all"]["pool"][2] += sum(per_file.values())

    # 2. Outcomes of the live second passes.
    lists = json.loads(gzip.decompress((PILOT1 / "file-lists.json.gz").read_bytes()))
    cells = []
    for pilot, directory in (("pilot1", PILOT1), ("pilot2", PILOT2)):
        for path in sorted((directory / "records").glob("*.json")):
            rec = load(path)
            if rec["arm"] == "replay" or "final" not in rec:
                continue
            name = f"{rec['repo']}-{rec['rep']}-{rec['arm']}"
            if pilot == "pilot1":
                order = lists[name]
                ran = set(order)
            else:
                if not args.pilot2:
                    continue
                run_dir = args.pilot2 / "runs" / name
                order = (run_dir / "files.txt").read_text().split()
                ran = set((run_dir / "files-run.txt").read_text().split())
                order = [p for p in order if p in ran]
            cells.append((pilot, rec, order, ran))

    outcomes = []
    for pilot, rec, order, ran in cells:
        repo, rep = rec["repo"], rec["rep"]
        ledger = ledgers[f"{repo}-{rep}"]
        files = ledger["files"]
        flagged = [p for p, f in files.items() if f.get("flagged")]
        assigned = [p for p, f in files.items() if f.get("assigned")]
        rank = {p: i for i, p in enumerate(order)}
        found = set(rec["final"]["matched_labels"])
        second = set((rec.get("second_pass_map") or {}).get("matched_labels") or [])
        for lab in lost_labels(stages, repo, rep):
            hit = [p for p in label_files[(repo, lab)] if p in ran and p in files]
            if not hit:
                continue
            path = min(hit, key=lambda p: rank.get(p, 10**9))
            outcomes.append({"pilot": pilot, "repo": repo, "rep": rep, "rule": rec["arm"], "label": lab, "file": path,
                             "found": lab in found, "second_pass_map_located": lab in second,
                             "rank_share": round(rank.get(path, len(order)) / max(len(order), 1), 3),
                             **features(path, ledger, flagged, assigned)})
        gained = found - set(rec["baseline_matched"])
        rec["_gained_outside"] = sorted(lab for lab in gained if not (label_files[(repo, lab)] & ran))

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "outcomes.json").write_text(json.dumps(outcomes, indent=1) + "\n")
    lines = ["# Development-set analysis: what a second pass should read first", ""]
    pool = density["all"]["pool"]
    lines += [f"Pool over 22 planned replicates (unassigned, non-test files): {pool[0]:,} files, {pool[1]:,} lines, "
              f"{pool[2]} coverage-lost label locations, {pool[2] / pool[1] * 1000:.3f} per 1,000 lines.", ""]
    for name in ("size", "tier", "keywords", "near_flagged", "near_assigned"):
        lines += [f"## Density by {name}", "", "| Bucket | Files | Lines | Labels | Labels per 1k lines | Lift |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        base = pool[2] / pool[1]
        def order_key(item):
            try:
                return float(item[0].split("-")[0].rstrip("+"))
            except ValueError:
                return item[0]
        for bucket, (n, ln, lab) in sorted(density[name].items(), key=order_key):
            rate = lab / ln if ln else 0
            lines.append(f"| {bucket} | {n:,} | {ln:,} | {lab} | {rate * 1000:.3f} | {rate / base:.2f}x |")
        lines.append("")
    lines += ["## Second-pass outcomes", "",
              f"{len(outcomes)} label-cells reached by a live second pass "
              f"({sum(o['found'] for o in outcomes)} found).", ""]
    for name in ("size", "tier", "keywords", "near_flagged", "near_assigned"):
        lines += [f"### Found rate by {name}", "", "| Bucket | Reached | Found | Found rate |", "| --- | ---: | ---: | ---: |"]
        groups = defaultdict(list)
        for o in outcomes:
            groups[str(o[name])].append(o["found"])
        for bucket, vals in sorted(groups.items()):
            lines.append(f"| {bucket} | {len(vals)} | {sum(vals)} | {sum(vals) / len(vals):.2f} |")
        lines.append("")
    lines += ["### Found labels per 1,000 lines (density x found rate)", "",
              "| Feature | Bucket | Labels per 1k lines in pool | Found rate | Found per 1k lines |",
              "| --- | --- | ---: | ---: | ---: |"]
    for name in ("size", "tier", "near_flagged", "near_assigned"):
        groups = defaultdict(list)
        for o in outcomes:
            groups[str(o[name])].append(o["found"])
        for bucket, (n, ln, lab) in sorted(density[name].items()):
            vals = groups.get(bucket, [])
            if not ln or len(vals) < 5:
                continue
            rate = sum(vals) / len(vals)
            lines.append(f"| {name} | {bucket} | {lab / ln * 1000:.3f} | {rate:.2f} | {lab / ln * 1000 * rate:.3f} |")
    lines.append("")
    for label, sel in (("found", [o for o in outcomes if o["found"]]), ("missed", [o for o in outcomes if not o["found"]])):
        if sel:
            lines.append(f"- {label}: median {st.median(o['lines'] for o in sel):.0f} lines, median rank share "
                         f"{st.median(o['rank_share'] for o in sel):.2f}, near_flagged median "
                         f"{st.median(o['near_flagged'] for o in sel):.0f}")
    by_repo = defaultdict(lambda: [0, 0])
    for o in outcomes:
        by_repo[o["repo"]][0] += 1
        by_repo[o["repo"]][1] += o["found"]
    lines += ["", "| Repository | Reached | Found | Found rate |", "| --- | ---: | ---: | ---: |"]
    for repo, (n, f) in sorted(by_repo.items()):
        lines.append(f"| {repo} | {n} | {f} | {f / n:.2f} |")
    outside = sum(len(rec["_gained_outside"]) for _, rec, _, _ in cells)
    gained = sum(len(set(rec["final"]["matched_labels"]) - set(rec["baseline_matched"])) for _, rec, _, _ in cells)
    lines += ["", f"Labels gained over the baseline across all cells: {gained}; of these, {outside} were in files the "
              "second pass did not read (found through the fresh Reduce or by workers following references)."]
    (args.out / "analysis.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
