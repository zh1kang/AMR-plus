#!/usr/bin/env python3
"""Pack work directories with every attempt into one compressed archive, without the files that an attempt copied.

A resumed attempt writes each worker record of its parent again, with `reused_from` set, and copies the plan, the
file inventory and the shard list. These copies are most of a work directory and hold nothing that the attempt
made. The archive leaves out:

  reused records   a worker record with `reused_from`: its source is the saved run or an earlier attempt
  scan inputs      plan.json, files.json and shards.json of an attempt
  seeds            the seed folders of reduce_repeats.py but for seed.json
  snapshots        the exported repositories and links to them
  locks            the lock file of a controller

All other files are packed: the records of each run, its attempt logs and history, and in each attempt the
configuration, the report, the candidates, the provider budget, the records that the attempt paid for and the
feedback files. MANIFEST.json in the archive counts the packed and the left-out files of each attempt.

    python3 evals/realvuln/analysis/pack_runs.py --out ARCHIVE.tar.gz --root ROOT WORK [WORK ...]

Each WORK is under ROOT, and the archive names are relative to ROOT.
"""

import argparse
import io
import json
import tarfile
from pathlib import Path

SCAN_INPUTS = {"plan.json", "files.json", "shards.json"}
SKIPPED_DIRS = {"snapshots"}


def reused(path):
    """Whether `path` is a worker record that an attempt copied from another attempt."""
    if path.suffix != ".json":
        return False
    try:
        data = json.loads(path.read_text())
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and "execution_id" in data and bool(data.get("reused_from"))


def choose(work):
    """(files to pack, {attempt: counts}) of one work directory."""
    packed, manifest = [], {}
    for path in sorted(work.rglob("*")):
        relative = path.relative_to(work)
        if path.is_symlink() or not path.is_file() or SKIPPED_DIRS & set(relative.parts) or path.name == ".lock":
            continue
        if relative.parts[0] == "seeds":
            if path.name == "seed.json":
                packed.append(path)
            continue
        if path.parent.name.startswith("attempt-"):
            counts = manifest.setdefault(str(path.parent.relative_to(work)),
                                         {"packed": 0, "reused_records_left_out": 0, "scan_inputs_left_out": 0})
            if path.name in SCAN_INPUTS:
                counts["scan_inputs_left_out"] += 1
                continue
            if reused(path):
                counts["reused_records_left_out"] += 1
                continue
            counts["packed"] += 1
        packed.append(path)
    return packed, manifest


def pack(root, works, out):
    manifest = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "w:gz", compresslevel=9) as archive:
        for work in works:
            files, counts = choose(work)
            manifest[str(work.relative_to(root))] = {"files": len(files), "attempts": counts}
            for path in files:
                archive.add(path, arcname=str(path.relative_to(root)), recursive=False)
        data = (json.dumps(manifest, indent=1) + "\n").encode()
        info = tarfile.TarInfo("MANIFEST.json")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, nargs="+", help="work directories under --root, only read")
    parser.add_argument("--root", type=Path, required=True, help="folder that the archive names are relative to")
    parser.add_argument("--out", type=Path, required=True, help="the .tar.gz file to write")
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = pack(root, [work.resolve() for work in args.work], args.out)
    attempts = [counts for work in manifest.values() for counts in work["attempts"].values()]
    print(f"{args.out}: {args.out.stat().st_size / 1e6:.1f} MB, {sum(work['files'] for work in manifest.values())} "
          f"files, {len(attempts)} attempts, "
          f"{sum(counts['reused_records_left_out'] for counts in attempts)} reused records left out")


if __name__ == "__main__":
    main()
