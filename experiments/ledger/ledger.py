"""Coverage ledger of one finished Agentic MapReduce scan, built from its artifact directory.

For every file in the scan's inventory the ledger records whether the plan put it in scope and selected it, whether a
dispatched Map shard was assigned it, which lines any Map worker read, and whether Map flagged it. For every shard it
records its files, status, cost and the lines its worker read. No model calls; the inputs are files.json, shards.json,
the shard records and map-findings.json that every scan writes.

    python3 evals/ledger/ledger.py ARTIFACT_DIR SNAPSHOT [-o ledger.json]
"""

import argparse
import json
from pathlib import Path

IN_SCOPE = {"selected", "no_match"}
# Dollars per million tokens: input, cached input, output.
DEFAULT_PRICES = (0.07, 0.005, 0.22)


def load(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def merge(lines):
    """Sorted inclusive [first, last] ranges covering a set of line numbers."""
    ranges = []
    for n in sorted(lines):
        if ranges and n == ranges[-1][1] + 1:
            ranges[-1][1] = n
        else:
            ranges.append([n, n])
    return ranges


def cost(usage, prices=DEFAULT_PRICES):
    usage = usage or {}
    return ((usage.get("input") or 0) * prices[0] + (usage.get("cached_input") or 0) * prices[1]
            + (usage.get("output") or 0) * prices[2]) / 1e6


def shard_reads(record, snapshot):
    """Repository-relative path -> set of line numbers one shard record read without error."""
    reads = {}
    items = (record.get("reads") or []) + ((record.get("checkpoint") or {}).get("reads") or [])
    for item in items:
        if item.get("error") or item.get("first_line") is None:
            continue
        try:
            rel = Path(item["path"]).resolve().relative_to(snapshot).as_posix()
        except ValueError:
            continue
        last = item.get("last_line") or item["first_line"]
        reads.setdefault(rel, set()).update(range(item["first_line"], last + 1))
    return reads


def line_count(path):
    try:
        with open(path, "rb") as handle:
            return sum(1 for _ in handle) or 1
    except OSError:
        return 1


def build(art, snapshot, prices=DEFAULT_PRICES):
    """The ledger of a scan, or None if the scan has no plan (no files.json)."""
    art, snapshot = Path(art), Path(snapshot).resolve()
    files_json = load(art / "files.json")
    if files_json is None:
        return None
    shards_json = load(art / "shards.json", [])
    records = {p.stem: load(p, {}) for p in art.glob("shard-*.json")}
    flagged = {m.get("file") for m in load(art / "map-findings.json", [])}

    shards, assigned, read = [], {}, {}
    for batch in shards_json:
        record = records.get(batch["id"])
        files = sorted({s["file"] for s in batch["signals"]})
        reads = shard_reads(record, snapshot) if record else {}
        for path, lines in reads.items():
            read.setdefault(path, set()).update(lines)
        if record:
            for path in files:
                assigned.setdefault(path, []).append(batch["id"])
        shards.append({"id": batch["id"], "files": files, "dispatched": record is not None,
                       "status": (record or {}).get("status"), "outcome": (record or {}).get("outcome"),
                       "cost_usd": round(cost((record or {}).get("usage"), prices), 6),
                       "lines_read": sum(len(v) for v in reads.values())})

    files = {}
    for entry in files_json:
        path, status = entry["path"], entry["status"]
        if status not in IN_SCOPE:
            files[path] = {"status": status}
            continue
        lines = line_count(snapshot / path)
        got = read.get(path, set())
        files[path] = {"status": status, "signals": entry.get("signal_count", 0), "lines": lines,
                       "assigned": sorted(assigned.get(path, [])), "read": merge(got),
                       "read_share": round(min(len(got), lines) / lines, 4), "flagged": path in flagged}
    return {"files": files, "shards": shards}


def summary(ledger):
    rows = [f for f in ledger["files"].values() if f["status"] in IN_SCOPE]
    lines = sum(f["lines"] for f in rows) or 1
    read = sum(min(f["lines"], sum(b - a + 1 for a, b in f["read"])) for f in rows)
    return {"in_scope_files": len(rows), "selected_files": sum(f["status"] == "selected" for f in rows),
            "assigned_files": sum(bool(f["assigned"]) for f in rows), "read_files": sum(bool(f["read"]) for f in rows),
            "unread_files": sum(not f["read"] for f in rows), "flagged_files": sum(f["flagged"] for f in rows),
            "in_scope_lines": lines, "lines_read_share": round(read / lines, 4),
            "map_cost_usd": round(sum(s["cost_usd"] for s in ledger["shards"]), 4)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    ledger = build(args.artifacts, args.snapshot)
    if ledger is None:
        raise SystemExit(f"{args.artifacts} has no plan")
    ledger["summary"] = summary(ledger)
    text = json.dumps(ledger, separators=(",", ":")) + "\n"
    if args.output:
        args.output.write_text(text)
    print(json.dumps(ledger["summary"], indent=1))


if __name__ == "__main__":
    main()
