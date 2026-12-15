"""Summarize the live second-pass pilot (pilot_realvuln.py) against its baseline, the Reduce-only control and the
simulation.

For each baseline replicate and rule: recall of the baseline, of a fresh Reduce of the baseline's Map findings
(replay), and of the pilot; the pilot's cost beyond the baseline; and, among the labels the first pass lost to
coverage whose file the pilot listed (reachable), how many the pilot found. That share is the second pass's measured
recognition rate, the number the simulation had to assume.

    python3 evals/ledger/report_pilot.py --pilot OUT --results BASELINE_RESULTS --simulation SIMULATION_JSON \\
      --realvuln REALVULN
"""

import argparse
import gzip
import json
import statistics as st
from pathlib import Path

COVERAGE_STAGES = {"not_selected", "lines_not_read", "not_dispatched", "shard_not_finished"}


def load(path):
    return json.loads(Path(path).read_text())


def short(repo):
    return repo.replace("realvuln-", "")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--simulation", type=Path, required=True)
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln checkout, for label locations")
    parser.add_argument("--json", type=Path, help="write the per-cell rows here")
    args = parser.parse_args()

    sim = load(args.simulation)
    labels = {r["repo"]: r["labels"] for r in sim["runs"]}
    expected = {(r["repo"], r["rep"]): r for r in sim["runs"]}
    stages = {}
    for row in load(args.results / "miss" / "miss-breakdown.json"):
        stages[(row["repo"], row["rep"], row["label"])] = row
    truth_files = {}
    for repo in labels:
        for f in load(args.realvuln / "ground-truth" / repo / "ground-truth.json")["findings"]:
            truth_files[(repo, f["id"])] = {f["file"], *(a.get("file") for a in f.get("acceptable_locations", []))}
    packed = args.pilot / "file-lists.json.gz"
    lists = json.loads(gzip.decompress(packed.read_bytes())) if packed.exists() else None
    records = {(r["repo"], r["rep"], r["arm"]): r for r in map(load, sorted((args.pilot / "records").glob("*.json")))}

    rows = []
    for (repo, rep, arm), rec in sorted(records.items()):
        if arm == "replay" or "final" not in rec:
            continue
        n = labels[repo]
        base = set(rec["baseline_matched"])
        found = set(rec["final"]["matched_labels"])
        replay = records.get((repo, rep, "replay"), {}).get("final", {}).get("matched_labels")
        # Files whose shards ran; before the runtime budget, every listed file ran.
        cell_dir = args.pilot / "runs" / f"{repo}-{rep}-{arm}"
        if lists:
            listed = set(lists.get(f"{repo}-{rep}-{arm}/run") or lists[f"{repo}-{rep}-{arm}"])
        else:
            run_list = cell_dir / "files-run.txt"
            listed = set((run_list if run_list.exists() else cell_dir / "files.txt").read_text().split())
        lost = {lab for (r, p, lab), row in stages.items() if r == repo and p == rep and (
            row["stage"] in COVERAGE_STAGES or (row["stage"] == "read_not_flagged" and not row["selected"]))}
        reachable = {lab for lab in lost if truth_files[(repo, lab)] & listed}
        cell = expected[(repo, rep)]["sim"]["unassigned"]["0.25"][arm]
        rows.append({
            "repo": repo, "rep": rep, "rule": arm, "status": rec["status"], "labels": n,
            "files_listed": rec.get("files_run", rec["listed"]["files"]), "baseline_recall": len(base) / n,
            "replay_recall": len(replay) / n if replay is not None else None, "pilot_recall": len(found) / n,
            "gained": sorted(found - base), "lost": sorted(base - found),
            "reachable": len(reachable), "reachable_found": len(reachable & found),
            "simulated_reachable": cell["reachable"], "location_recall": rec["final"]["location_recall"],
            "precision": rec["final"]["precision"], "baseline_cost_usd": rec["baseline_cost_usd"],
            "cost_usd": rec["usage"]["cost_usd"], "estimate_usd": rec["listed"]["estimate_usd"],
            "second_pass_tp": rec.get("second_pass_map", {}).get("tp"),
            "second_pass_findings": rec.get("second_pass_map", {}).get("findings_scored")})

    print(f"{'cell':26s} {'files':>5s} {'base':>6s} {'replay':>6s} {'pilot':>6s} {'+/-':>7s} "
          f"{'reach':>5s} {'found':>5s} {'cost':>7s} {'est':>7s} {'x base':>6s}")
    for r in rows:
        replay = f"{r['replay_recall']:.3f}" if r["replay_recall"] is not None else "-"
        print(f"{short(r['repo'])[:14]+'-'+str(r['rep'])+' '+r['rule'][:9]:26s} {r['files_listed']:5d} "
              f"{r['baseline_recall']:6.3f} {replay:>6s} {r['pilot_recall']:6.3f} "
              f"+{len(r['gained'])}/-{len(r['lost'])} {r['reachable']:5d} {r['reachable_found']:5d} "
              f"${r['cost_usd']:6.2f} ${r['estimate_usd']:6.2f} {r['cost_usd'] / r['baseline_cost_usd']:6.2f}")
    for rule in sorted({r["rule"] for r in rows}):
        sel = [r for r in rows if r["rule"] == rule]
        repos = sorted({r["repo"] for r in sel})
        by = lambda key: st.mean(st.mean(key(r) for r in sel if r["repo"] == repo) for repo in repos)
        reach = sum(r["reachable"] for r in sel)
        print(f"\n{rule}: mean over repositories of the replicate means")
        print(f"  recall baseline {by(lambda r: r['baseline_recall']):.3f} -> pilot {by(lambda r: r['pilot_recall']):.3f}"
              f" (+{by(lambda r: r['pilot_recall'] - r['baseline_recall']) * 100:.1f} points)")
        withreplay = [r for r in sel if r["replay_recall"] is not None]
        if withreplay:
            print(f"  over the Reduce-only control: +"
                  f"{st.mean(r['pilot_recall'] - r['replay_recall'] for r in withreplay) * 100:.1f} points (cell mean)")
        print(f"  cost {by(lambda r: r['cost_usd'] / r['baseline_cost_usd']):.2f}x the baseline replicate; "
              f"estimate {by(lambda r: r['estimate_usd'] / r['baseline_cost_usd']):.2f}x")
        print(f"  reachable labels {reach}, found {sum(r['reachable_found'] for r in sel)}"
              f" -> measured recognition {sum(r['reachable_found'] for r in sel) / max(reach, 1):.2f}")
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main()
