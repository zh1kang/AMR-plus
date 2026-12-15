#!/usr/bin/env python3
"""Turn the readers' output files into the readings file that `miss_modes.py attribute --readings` takes.

A reader line holds the verdict for the first pass and, when the feedback run has other evidence, one for that run.
Each becomes one reading, keyed by work directory name, repository and label, with the evidence fingerprint it
was judged on, so that the same judgment is reused only for a run that shows the same evidence.
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reading", required=True, help="folder with index.jsonl and reader-N.jsonl")
    parser.add_argument("--first", default="amr", help="name of the first-pass work directory")
    parser.add_argument("--feedback", default="amr-fb", help="name of the feedback work directory")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    folder = Path(args.reading)
    index = {(row["repo"], row["label"]): row
             for row in map(json.loads, (folder / "index.jsonl").read_text().splitlines())}
    readings, seen = [], set()
    for path in sorted(folder.glob("reader-*.jsonl")):
        reader = path.stem
        for line in path.read_text().splitlines():
            row = json.loads(line)
            key = (row["repo"], row["label"])
            entry = index[key]
            if key in seen:
                raise ValueError(f"two judgments for {key}")
            seen.add(key)
            common = {"repo": row["repo"], "label": row["label"], "label_note": row["label_note"],
                      "confidence": row["confidence"], "reader": reader}
            if (entry["first"] == "missed") != (row["verdict"] is not None):
                raise ValueError(f"first-pass verdict of {key} does not fit the packet")
            if row["verdict"] is not None:
                readings.append(dict(common, work=args.first, verdict=row["verdict"], finding=row["finding"],
                                     reason=row["reason"], fingerprint=entry["first_fingerprint"]))
            if bool(entry["needs_fb_verdict"]) != bool(row.get("fb")):
                raise ValueError(f"feedback verdict of {key} does not fit the packet")
            if row.get("fb"):
                readings.append(dict(common, work=args.feedback, verdict=row["fb"]["verdict"],
                                     finding=row["fb"].get("finding"), reason=row["fb"].get("reason"),
                                     fingerprint=entry["feedback_fingerprint"]))
    if seen != set(index):
        raise ValueError(f"{len(set(index) - seen)} packet(s) have no judgment")
    with open(args.out, "w") as handle:
        for reading in readings:
            handle.write(json.dumps(reading, sort_keys=True) + "\n")
    print(f"{len(readings)} readings from {len(seen)} packets")


if __name__ == "__main__":
    main()
