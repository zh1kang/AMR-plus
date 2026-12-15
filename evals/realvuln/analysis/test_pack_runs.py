"""Offline checks of pack_runs.py.

Run: python3 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py' (from the repository root)
"""

import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import pack_runs as P  # noqa: E402


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))


class PackTest(unittest.TestCase):
    def test_the_archive_has_what_each_attempt_made_and_a_manifest_of_what_is_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root / "a" / "amr"
            run = work / "runs" / "arm" / "repo-1"
            write(work / "reduce-settings.json", {"arm": "arm"})
            write(work / "seeds" / "repo" / "seed.json", {"candidates": 2})
            write(work / "seeds" / "repo" / "shard-0000.json", {"execution_id": "m"})
            write(work / "snapshots" / "repo" / "app.py", "code")
            write(run / "record.json", {"repo": "repo"})
            write(run / "attempt-0.log", "log")
            write(run / "attempt-0" / "plan.json", {})
            write(run / "attempt-0" / "report.json", {"findings": []})
            write(run / "attempt-0" / "refine-planner-prompt.txt", "prompt")
            write(run / "attempt-0" / "shard-0000.json", {"execution_id": "m", "reused_from": "/seed"})
            write(run / "attempt-0" / "reduce-0000.json", {"execution_id": "r", "reused_from": None})
            write(run / "attempt-1" / "reduce-0000.json", {"execution_id": "r", "reused_from": str(run / "attempt-0")})
            write(run / "attempt-1" / "reduce-0001.json", {"execution_id": "r2", "reused_from": None})
            out = root / "out" / "a.tar.gz"

            manifest = P.pack(root, [work], out)

            with tarfile.open(out) as archive:
                names = sorted(archive.getnames())
                packed = json.loads(archive.extractfile("MANIFEST.json").read())

        self.assertEqual(names, [
            "MANIFEST.json", "a/amr/reduce-settings.json", "a/amr/runs/arm/repo-1/attempt-0.log",
            "a/amr/runs/arm/repo-1/attempt-0/reduce-0000.json",
            "a/amr/runs/arm/repo-1/attempt-0/refine-planner-prompt.txt", "a/amr/runs/arm/repo-1/attempt-0/report.json",
            "a/amr/runs/arm/repo-1/attempt-1/reduce-0001.json", "a/amr/runs/arm/repo-1/record.json",
            "a/amr/seeds/repo/seed.json"])
        self.assertEqual(packed, manifest)
        attempts = manifest["a/amr"]["attempts"]
        self.assertEqual(attempts["runs/arm/repo-1/attempt-0"],
                         {"packed": 3, "reused_records_left_out": 1, "scan_inputs_left_out": 1})
        self.assertEqual(attempts["runs/arm/repo-1/attempt-1"],
                         {"packed": 1, "reused_records_left_out": 1, "scan_inputs_left_out": 0})

    def test_a_file_that_is_not_a_worker_record_is_not_taken_for_a_reused_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "refine-plan.json"
            write(path, {"reused_from": "/parent", "investigations": []})
            self.assertFalse(P.reused(path))
            write(path, "not json")
            self.assertFalse(P.reused(path))


if __name__ == "__main__":
    unittest.main()
