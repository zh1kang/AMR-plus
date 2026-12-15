"""One-run comparison of every arm on the RealVuln held-out repositories.

Each arm contributes its first run (repetition 1) on each repository. Scores come from the records' `final` scores
(the same RealVuln scorer for every arm). Repositories are the statistical unit: paired bootstrap over repositories
for the difference of mean recall and mean F3 against the baseline, and repositories won, tied and lost.
A missing record is reported, never silently dropped.
"""

import json
import random
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
REPOS = sorted((D / "repos.txt").read_text().split())
ARMS = [
    ("mapreduce", D / "records/mapreduce"),
    ("mapreduce-pp", D / "records/mapreduce-pp"),
    ("mapreduce-fb", D / "records/mapreduce-fb"),
    ("agent-code-single", D / "records/agent-code-single"),
    ("mini-swe-agent", D / "records/mini-swe-agent"),
    ("qwen-single", D / "records/qwen-single"),
    ("pi-single", D / "records/pi-single"),
    ("prime-single", D / "records/prime-single"),
    ("delm", D / "records/delm"),
    ("cc-haiku-single", D / "records/cc-haiku-single"),
]
LABEL = {
    "mapreduce": "AMR baseline", "mapreduce-pp": "AMR + Stage 2", "mapreduce-fb": "AMR + feedback round",
    "agent-code-single": "agent-code single", "mini-swe-agent": "mini-swe-agent", "qwen-single": "Qwen Code",
    "pi-single": "Pi", "prime-single": "Prime Agent", "delm": "DeLM (2 agents)",
    "cc-haiku-single": "Claude Code, Haiku 5.5 (reference)",
}
BOOT = 10000


def load(arm, base):
    rows, missing = {}, []
    for repo in REPOS:
        path = base / f"{repo}-1.json"
        if not path.exists():
            missing.append(repo)
            continue
        r = json.loads(path.read_text())
        s = r["scores"]["final"] if "final" in r["scores"] else r["scores"]
        rows[repo] = {"tp": s["tp"], "fp": s["fp"], "fn": s["fn"], "recall": s["recall"], "f3": s["f3"],
                      "precision": s["precision"], "cost": r["usage"]["cost_usd"], "status": r["status"],
                      "accounting": r["usage"].get("accounting"),
                      "map_recall": (r["scores"].get("map") or {}).get("recall")}
    return rows, missing


def boot(diffs, seed=20261202):
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(BOOT))
    return means[int(0.025 * BOOT)], means[int(0.975 * BOOT) - 1], sum(m <= 0 for m in means) / BOOT


def main():
    data = {arm: load(arm, base) for arm, base in ARMS}
    base = data["mapreduce"][0]
    out = {"repos": REPOS, "arms": {}}
    lines = ["| Arm | Repos | Mean recall | Pooled recall | Mean F3 | Precision | FP per report | Total cost | Cost vs AMR |",
             "|---|---|---|---|---|---|---|---|---|"]
    base_cost = sum(v["cost"] for v in base.values())
    for arm, _ in ARMS:
        rows, missing = data[arm]
        n = len(rows)
        if not n:
            continue
        tp = sum(v["tp"] for v in rows.values()); fp = sum(v["fp"] for v in rows.values())
        fn = sum(v["fn"] for v in rows.values()); cost = sum(v["cost"] for v in rows.values())
        summary = {"n": n, "missing": missing, "mean_recall": sum(v["recall"] for v in rows.values()) / n,
                   "pooled_recall": tp / (tp + fn), "mean_f3": sum(v["f3"] for v in rows.values()) / n,
                   "precision": tp / (tp + fp) if tp + fp else 0.0, "fp_per_report": fp / n, "cost": cost,
                   "incomplete": sorted(k for k, v in rows.items() if v["status"] != "complete"),
                   "lower_bound_cost": sorted(k for k, v in rows.items() if v["accounting"] != "complete")}
        shared = sorted(set(rows) & set(base))
        if arm != "mapreduce" and shared:
            for metric in ("recall", "f3"):
                diffs = [rows[r][metric] - base[r][metric] for r in shared]
                lo, hi, p = boot(diffs)
                summary[f"{metric}_diff_vs_amr"] = {"mean": sum(diffs) / len(diffs), "ci95": [lo, hi],
                                                    "share_boot_le_0": p,
                                                    "won": sum(d > 1e-9 for d in diffs),
                                                    "tied": sum(abs(d) <= 1e-9 for d in diffs),
                                                    "lost": sum(d < -1e-9 for d in diffs)}
        out["arms"][arm] = summary
        lines.append(f"| {LABEL[arm]} | {n} | {summary['mean_recall']:.3f} | {summary['pooled_recall']:.3f} | "
                     f"{summary['mean_f3']:.3f} | {summary['precision']:.2f} | {summary['fp_per_report']:.1f} | "
                     f"${cost:.2f} | {cost / base_cost:.2f}x |")
    lines += ["", "| Arm | Recall diff vs AMR (95% CI) | F3 diff vs AMR (95% CI) | Recall won / tied / lost |",
              "|---|---|---|---|"]
    for arm, _ in ARMS[1:]:
        s = out["arms"].get(arm, {})
        if "recall_diff_vs_amr" not in s:
            continue
        r, f = s["recall_diff_vs_amr"], s["f3_diff_vs_amr"]
        lines.append(f"| {LABEL[arm]} | {r['mean']:+.3f} ({r['ci95'][0]:+.3f}, {r['ci95'][1]:+.3f}) | "
                     f"{f['mean']:+.3f} ({f['ci95'][0]:+.3f}, {f['ci95'][1]:+.3f}) | "
                     f"{r['won']} / {r['tied']} / {r['lost']} |")
    lines += ["", "Per repository recall (cost):", "",
              "| Repo | " + " | ".join(LABEL[a].split(" (")[0] for a, _ in ARMS) + " |",
              "|---|" + "---|" * len(ARMS)]
    for repo in REPOS:
        cells = []
        for arm, _ in ARMS:
            v = data[arm][0].get(repo)
            cells.append(f"{v['recall']:.2f} (${v['cost']:.2f})" if v else "-")
        lines.append(f"| {repo.replace('realvuln-', '').replace('vc-', '')[:34]} | " + " | ".join(cells) + " |")
    out["per_repo"] = {arm: data[arm][0] for arm, _ in ARMS}
    (D / "one_run.json").write_text(json.dumps(out, indent=1) + "\n")
    (D / "table.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    for arm, s in out["arms"].items():
        if s["missing"] or s["incomplete"] or s["lower_bound_cost"]:
            print(f"{arm}: missing={s['missing']} incomplete={s['incomplete']} lower_bound_cost={s['lower_bound_cost']}",
                  file=sys.stderr)


if __name__ == "__main__":
    main()
