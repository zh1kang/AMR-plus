"""Did the planner wrap-up change the second pass's pool? (PLAN.md step 1a.)

Development-set analysis only. Compares plans made by the current binary (plan-only scans) with the frozen-baseline
plans of the same repositories, at the plan level: what the plan queued for Map, before any dispatch.

- selected: files the plan's selectors matched
- assigned: files in the plan's queued shards
- label files assigned: scoring labels with their main file or an acceptable location in an assigned file
- unassigned lines: lines of in-scope files no shard holds, all and non-test (the second pass's pool)

    python3 evals/ledger/plan_pool.py --realvuln REALVULN --snapshots SNAPSHOTS --plans REPO=ART_DIR ... [--out OUT]
    python3 evals/ledger/plan_pool.py --realvuln REALVULN --from OUT/plans.json.gz   # re-render from committed lists
"""

import argparse
import gzip
import json
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ledger as L  # noqa: E402
import simulate_realvuln as S  # noqa: E402

SIMULATION = HERE.parent / "realvuln" / "results" / "2026-11-26-ledger-simulation"


def plan_files(art, snapshot):
    """A plan's in-scope files with their line counts, selected files and queued-shard files."""
    files = L.load(Path(art) / "files.json")
    if files is None:
        return None
    shards = L.load(Path(art) / "shards.json", [])
    scope = {e["path"]: L.line_count(Path(snapshot) / e["path"]) for e in files if e["status"] in L.IN_SCOPE}
    return {"in_scope": scope, "selected": sorted(e["path"] for e in files if e["status"] == "selected"),
            "assigned": sorted({s["file"] for b in shards for s in b["signals"]})}


def from_ledger(ledger):
    scope = {p: f["lines"] for p, f in ledger["files"].items() if f["status"] in L.IN_SCOPE}
    return {"in_scope": scope, "selected": sorted(p for p, f in ledger["files"].items() if f["status"] == "selected"),
            "assigned": sorted({p for s in ledger["shards"] for p in s["files"]})}


def measure(plan, label_files):
    assigned = set(plan["assigned"])
    pool = {p: n for p, n in plan["in_scope"].items() if p not in assigned}
    return {"in_scope_files": len(plan["in_scope"]), "selected_files": len(plan["selected"]),
            "assigned_files": len(assigned),
            "label_files_assigned": sum(bool(locs & assigned) for locs in label_files.values()),
            "labels": len(label_files),
            "unassigned_lines": sum(pool.values()),
            "unassigned_non_test_lines": sum(n for p, n in pool.items() if not S.is_test(p))}


def labels(realvuln, repo):
    sys.path.insert(0, str(realvuln))
    from scorer.matcher import is_non_scoring
    truth = json.loads((Path(realvuln) / "ground-truth" / repo / "ground-truth.json").read_text())["findings"]
    return {f["id"]: {f["file"], *(a.get("file") for a in f.get("acceptable_locations", []))}
            for f in truth if f.get("is_vulnerable") and not is_non_scoring(f)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True)
    parser.add_argument("--snapshots", type=Path, help="directory of RealVuln snapshots, one per repository")
    parser.add_argument("--plans", nargs="*", default=[], help="REPO=ARTIFACT_DIR of a new plan-only scan")
    parser.add_argument("--from", dest="source", type=Path, help="plans.json.gz written by an earlier --out")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    if args.source:
        new = json.loads(gzip.decompress(args.source.read_bytes()))
    else:
        new = []
        for item in args.plans:
            repo, art = item.split("=", 1)
            plan = plan_files(art, args.snapshots / repo)
            new.append({"repo": repo, "run": Path(art).parent.name, "plan": plan})
    ledgers = json.loads(gzip.decompress((SIMULATION / "ledgers.json.gz").read_bytes()))
    repos = sorted({n["repo"] for n in new})
    rows = []
    for repo in repos:
        label_files = labels(args.realvuln, repo)
        for key, ledger in sorted(ledgers.items()):
            if key.rsplit("-", 1)[0] == repo:
                rows.append({"repo": repo, "plan": f"baseline {key.rsplit('-', 1)[1]}",
                             **measure(from_ledger(ledger), label_files)})
        for n in new:
            if n["repo"] == repo:
                rows.append({"repo": repo, "plan": f"new {n['run']}",
                             **(measure(n["plan"], label_files) if n["plan"] else {"failed": True})})

    out = ["| Repository | Plan | In scope | Selected | Assigned | Label files assigned | Unassigned lines | "
           "Unassigned non-test lines |", "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in rows:
        if r.get("failed"):
            out.append(f"| {r['repo']} | {r['plan']} | no plan | | | | | |")
            continue
        out.append(f"| {r['repo']} | {r['plan']} | {r['in_scope_files']:,} | {r['selected_files']:,} | "
                   f"{r['assigned_files']:,} | {r['label_files_assigned']} / {r['labels']} | "
                   f"{r['unassigned_lines']:,} | {r['unassigned_non_test_lines']:,} |")
    out.append("")
    for repo in repos:
        for kind in ("baseline", "new"):
            sel = [r for r in rows if r["repo"] == repo and r["plan"].startswith(kind) and not r.get("failed")]
            if sel:
                out.append(f"- {repo}, {kind} ({len(sel)} plans): label files assigned "
                           f"{st.mean(r['label_files_assigned'] / r['labels'] for r in sel):.1%}, unassigned "
                           f"non-test lines {st.mean(r['unassigned_non_test_lines'] for r in sel):,.0f}")
    text = "\n".join(out) + "\n"
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "plans.json.gz").write_bytes(gzip.compress(json.dumps(new, separators=(",", ":")).encode(),
                                                               mtime=0))
        (args.out / "rows.json").write_text(json.dumps(rows, indent=1) + "\n")
        (args.out / "table.txt").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
