#!/usr/bin/env python3
"""Block until every case of the given splits has a record for an arm, then print what is there.

    python3 evals/needles/wait_for.py --cases CASES --splits dev --work WORK --arm mapreduce [--rep 1]

A controller that lost a race for a replicate skips it, so this is how a later stage waits for an earlier one.
"""

import argparse
import json
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--splits", nargs="+", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--arm", nargs="+", required=True)
    parser.add_argument("--rep", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=6 * 3600)
    parser.add_argument("--interval", type=int, default=20)
    args = parser.parse_args()
    cases = [c["id"] for c in json.loads(args.cases.read_text())["cases"] if c["split"] in args.splits]
    wanted = [args.work / "runs" / arm / f"{case}-{args.rep}" / "record.json" for arm in args.arm for case in cases]
    deadline = time.time() + args.timeout
    while time.time() < deadline and not all(p.exists() for p in wanted):
        time.sleep(args.interval)
    done = sum(p.exists() for p in wanted)
    print(f"{done} of {len(wanted)} records for {' '.join(args.arm)} on {' '.join(args.splits)}")
    raise SystemExit(0 if done == len(wanted) else 1)


if __name__ == "__main__":
    main()
