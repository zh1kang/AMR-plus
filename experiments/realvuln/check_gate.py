"""Pilot gate for a RealVuln campaign stage. Usage: check_gate.py <work-dir> <repo>

Prints PASS, FAIL or INCONCLUSIVE with reasons. Exit 0 only on PASS.
Checks record integrity only; there is no recall threshold.
"""
import json
import math
import sys
from pathlib import Path

from realvuln import ARMS, INFRASTRUCTURE

WORK, REPO = Path(sys.argv[1]), sys.argv[2]
load = lambda p: json.loads(Path(p).read_text())
fail, inconclusive = [], []

settings = load(WORK / "settings.json")
if not settings.get("image_id"):
    fail.append("settings: empty image_id")
if settings.get("harness_dirty") or settings.get("benchmark_dirty"):
    fail.append("settings: dirty harness or benchmark checkout")
summary = {(r["arm"], r["repetition"]): r for r in load(WORK / "summary.json") if r["repo"] == REPO}
curve = load(WORK / "curve.json").get(REPO, {})
for arm in ARMS:
    path = WORK / "runs" / arm / f"{REPO}-1" / "record.json"
    if not path.exists():
        fail.append(f"{arm}: no record")
        continue
    record, row = load(path), summary.get((arm, 1))
    if row is None:
        fail.append(f"{arm}: no summary row")
        continue
    usage = record["usage"]
    # A request that failed in transit and was retried reports no usage, so its cost is unknown and the total is a
    # lower bound. That is a correct record of a provider event. Any other cause of a lower bound is an integrity
    # failure: records that disagree with the provider count, an interrupted attempt, or a missing trajectory.
    if usage.get("accounting") == "lower_bound":
        reasons = {a.get("reason") for a in usage.get("attempts", []) if a.get("accounting") != "complete"}
        provider_only = (reasons <= {"requests without usage"} and not usage.get("attempts_without_artifacts")
                         and not usage.get("attempts_without_trajectory"))
        if not provider_only:
            fail.append(f"{arm}: accounting lower_bound for {sorted(map(str, reasons)) or 'missing artifacts'}")
    elif usage.get("accounting") != "complete":
        fail.append(f"{arm}: accounting {usage.get('accounting')}")
    if not (math.isfinite(usage["cost_usd"]) and usage["cost_usd"] > 0):
        fail.append(f"{arm}: cost {usage['cost_usd']}")
    if not record["seconds"] > 0:
        fail.append(f"{arm}: elapsed {record['seconds']}")
    attempts = record.get("attempt_log") or record.get("attempts") or []
    if not 1 <= len(attempts) <= 3:
        fail.append(f"{arm}: {len(attempts)} attempts logged")
    if row["tp"] + row["fn"] != row["labels"]:
        fail.append(f"{arm}: tp+fn {row['tp'] + row['fn']} != labels {row['labels']}")
    points = (curve.get(arm) or {}).get("points") or []
    if len(points) != 1:
        fail.append(f"{arm}: {len(points)} curve points")
    elif abs(points[0]["cost_usd"] - usage["cost_usd"]) > 1e-6 or points[0]["labels"] != sorted(
            record["scores"]["final"]["matched_labels"]):
        fail.append(f"{arm}: curve point disagrees with its record")
    if arm == "agent-code-single" and record.get("outcome") is None:
        fail.append(f"{arm}: no outcome")
    if arm == "agent-code-single" and record.get("outcome") in INFRASTRUCTURE:
        inconclusive.append(f"{arm}: infrastructure outcome {record['outcome']}")
    if arm == "mapreduce" and (record.get("status") is None or record.get("coverage") is None):
        fail.append(f"{arm}: no status or coverage")
    if arm == "mini-swe-agent":
        if record.get("exit_status") is None:
            fail.append(f"{arm}: no exit_status")
        if not record.get("parsed"):
            inconclusive.append(f"{arm}: answer not parsed ({record.get('status')})")
    if record["status"] == "infrastructure_unresolved":
        inconclusive.append(f"{arm}: infrastructure unresolved")
    print(f"{arm:18s} status={record['status']} outcome={record.get('outcome') or record.get('exit_status')} "
          f"attempts={len(attempts)} cost=${usage['cost_usd']:.4f} accounting={usage.get('accounting')} "
          f"unverified_tokens={sum(a.get('unverified_tokens', 0) for a in usage.get('attempts', []))} "
          f"recall={row['recall']:.3f} tp={row['tp']} fp={row['fp']} minutes={record['seconds'] / 60:.1f}")
verdict = "FAIL" if fail else "INCONCLUSIVE" if inconclusive else "PASS"
print(verdict)
for reason in fail + inconclusive:
    print("  -", reason)
sys.exit(0 if verdict == "PASS" else 1)
