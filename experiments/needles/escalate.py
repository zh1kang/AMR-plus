#!/usr/bin/env python3
"""Simulate an escalation stage from measured parts. Nothing is run.

    python3 evals/needles/escalate.py --rows OUT/mapstage-rows.json \
        --stage1 ns-haiku:1 ns-haiku-spec-access:1 --readers probe-haiku-max probe-fable

Stage 1 is a set of cheap passes over the plan's shards. Stage 2 hands every file in which stage 1 wrote a finding
to a second reader, one file per shard. A needle is found if stage 1 matched it, or if stage 1 wrote a finding in one
of the needle's files and the second reader matched the needle when handed that file. The probe arms ran exactly that
one-file shard for every needle, so the two parts can be joined per needle, as `reread_sim.py` joins a ranking with a
probe.

Limits. One probe run per needle is noisy: a re-read that was run came out two needles under its simulation. The
cost of stage 2 is not here: it is the number of files stage 1 flags in a whole scan times the reader's price per
file, and the needle-shard arms cover the needles' files only.
"""

import argparse
import json
from pathlib import Path


def member(text):
    arm, _, rep = text.rpartition(":")
    return arm, int(rep)


def escalate(rows, universe, stage1, readers):
    """rows: mapstage rows. universe: (arm, rep) whose needles count. -> counts per scope and reader."""
    needles = {(r["case"], r["needle"]): r["primary"] for r in rows if (r["arm"], r["rep"]) == universe}
    first = {}
    for row in rows:
        if (row["arm"], row["rep"]) in stage1 and (row["case"], row["needle"]) in needles:
            entry = first.setdefault((row["case"], row["needle"]), {"match": False, "file": False, "line": False})
            entry["match"] |= row.get("verdict") == "match"
            entry["file"] |= bool(row.get("file_hit"))
            entry["line"] |= bool(row.get("line_hit"))
    had = lambda key, field: first.get(key, {}).get(field, False)
    out = {}
    for scope in ("primary", "all_needles"):
        keys = [key for key, primary in needles.items() if primary or scope == "all_needles"]
        block = {"needles": len(keys), "stage1_match": sum(had(k, "match") for k in keys),
                 "stage1_finding_in_a_needle_file": sum(had(k, "file") for k in keys),
                 "stage1_finding_at_the_lines": sum(had(k, "line") for k in keys), "readers": {}}
        for reader in readers:
            seen = {(r["case"], r["needle"]): r.get("verdict") == "match" for r in rows
                    if (r["arm"], r["rep"]) == (reader, 1)}
            block["readers"][reader] = {
                "probe_ran": sum(k in seen for k in keys),
                "probe_match": sum(bool(seen.get(k)) for k in keys),
                "with_stage1": sum(bool(had(k, "match") or (had(k, "file") and seen.get(k))) for k in keys),
                "with_stage1_if_every_needle_file_were_read": sum(bool(had(k, "match") or seen.get(k)) for k in keys)}
        out[scope] = block
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rows", type=Path, required=True, help="mapstage-rows.json holding every arm named here")
    parser.add_argument("--universe", default="mapreduce:1", help="the scan whose needles count")
    parser.add_argument("--stage1", nargs="+", required=True, metavar="ARM:REP")
    parser.add_argument("--readers", nargs="+", required=True, help="probe arms, replicate 1")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = json.loads(args.rows.read_text())
    result = {"stage1": args.stage1, "universe": args.universe,
              **escalate(rows, member(args.universe), {member(m) for m in args.stage1}, args.readers)}
    for scope in ("primary", "all_needles"):
        block = result[scope]
        print(f"{scope}: {block['needles']} needles; stage 1 matches {block['stage1_match']}, writes a finding in a "
              f"needle file for {block['stage1_finding_in_a_needle_file']} and at the lines for "
              f"{block['stage1_finding_at_the_lines']}")
        for reader, entry in block["readers"].items():
            print(f"  + {reader} on the files stage 1 flagged: {entry['with_stage1']} "
                  f"(handed the file it matches {entry['probe_match']} of {entry['probe_ran']}; "
                  f"{entry['with_stage1_if_every_needle_file_were_read']} if every needle file were read)")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "escalate.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
