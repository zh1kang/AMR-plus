#!/usr/bin/env python3
"""Second reading of a random sample of reader judgments.

`sample` draws the same labels for a given seed and writes their packets with no verdict,
so that the second reader judges blind. `compare` reports agreement with the first reader.
"""
import argparse
import collections
import json
import random
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SAME_FLAW = {"match", "other_anchor"}


def packets(folder):
    found = {}
    for chunk in sorted(Path(folder).glob("reader-*/chunk-*.txt")):
        preface = ""
        for text in re.split(r"(?m)^(?==== amr|\(The first pass matched)", chunk.read_text()):
            if not text.strip():
                continue
            if not text.startswith("=== "):
                preface = text
                continue
            head = text.splitlines()[0].split(" | ")
            found[(head[2].rsplit("-", 1)[0], head[3].strip())] = preface + text
            preface = ""
    return found


def trimmed(text):
    """Drop the plan and read sections: the second reader judges findings, not access."""
    kept, skip = [], False
    for line in text.splitlines():
        if line.startswith(("plan:", "reads within")):
            skip = True
        elif not line.startswith(" "):
            skip = False
        if not skip:
            kept.append(line)
    return "\n".join(kept) + "\n"


def sample(args):
    index = [json.loads(line) for line in Path(args.reading, "index.jsonl").read_text().splitlines()]
    texts = packets(args.reading)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    chosen = []
    for reader in sorted({row["reader"] for row in index}):
        pool = sorted((row["repo"], row["label"]) for row in index if row["reader"] == reader)
        picked = sorted(random.Random(f"{args.seed}-{reader}").sample(pool, args.per_reader))
        Path(out, f"sample-{reader}.txt").write_text("".join(trimmed(texts[key]) for key in picked))
        chosen += [{"reader": reader, "repo": repo, "label": label} for repo, label in picked]
    Path(out, "sample.jsonl").write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in chosen))
    print(f"{len(chosen)} labels sampled with seed {args.seed}")


def group(verdict):
    if verdict is None:
        return None
    return "same_flaw_reported" if verdict in SAME_FLAW else "flaw_not_reported"


def compare(args):
    first = {}
    for path in sorted(Path(args.reading).glob("reader-*.jsonl")):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            first[(row["repo"], row["label"])] = row
    second = [json.loads(line) for line in Path(args.second).read_text().splitlines() if line.strip()]
    counts = collections.Counter()
    for row in second:
        mine = first[(row["repo"], row["label"])]
        for arm, a, b in (
            ("first_pass", mine.get("verdict"), row.get("verdict")),
            ("feedback", (mine.get("fb") or {}).get("verdict"), (row.get("fb") or {}).get("verdict")),
        ):
            if a is None or b is None:
                continue
            counts[(arm, "judged")] += 1
            counts[(arm, "same_verdict")] += a == b
            counts[(arm, "same_group")] += group(a) == group(b)
            if group(a) != group(b):
                print(f"group differs: {arm} {row['label']} first={a} second={b}")
            elif a != b:
                print(f"verdict differs inside the group: {arm} {row['label']} first={a} second={b}")
        if mine.get("verdict") and row.get("verdict"):
            counts[("first_pass", "same_finding")] += (
                group(mine["verdict"]) == "same_flaw_reported"
                and group(row["verdict"]) == "same_flaw_reported"
                and mine.get("finding") == row.get("finding")
            )
            counts[("first_pass", "both_same_flaw")] += (
                group(mine["verdict"]) == "same_flaw_reported" and group(row["verdict"]) == "same_flaw_reported"
            )
    for key in sorted(counts):
        print(key[0], key[1], counts[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("sample")
    one.add_argument("--reading", required=True)
    one.add_argument("--out", required=True)
    one.add_argument("--per-reader", type=int, default=10)
    one.add_argument("--seed", default="20261212")
    one.set_defaults(run=sample)
    two = sub.add_parser("compare")
    two.add_argument("--reading", required=True)
    two.add_argument("--second", required=True)
    two.set_defaults(run=compare)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
