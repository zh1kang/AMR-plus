"""Copy a RealVuln work directory with another repetition number in each record.

budget_curve.py identifies a run by repository, arm and repetition. The second baseline run and its feedback round
were made in their own work directories as repetition 1, so they need the number 2 before the budget curve can read
them beside the first run. Only `record.json` and `results.json` are copied.

    python3 results/figures/repetition.py --repetition 2 SOURCE_WORK NEW_WORK
"""
import argparse
import json
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path, help="work directory, only read")
    parser.add_argument("target", type=Path, help="new work directory")
    parser.add_argument("--repetition", type=int, required=True)
    args = parser.parse_args()
    if args.target.exists():
        raise SystemExit(f"{args.target} exists")
    for path in sorted(args.source.glob("runs/*/*/record.json")):
        record = json.loads(path.read_text())
        record["repetition"] = args.repetition
        run = args.target / path.parent.relative_to(args.source)
        run.mkdir(parents=True)
        (run / "record.json").write_text(json.dumps(record, indent=1) + "\n")
        results = path.parent / "results.json"
        if results.exists():
            shutil.copyfile(results, run / "results.json")


if __name__ == "__main__":
    main()
