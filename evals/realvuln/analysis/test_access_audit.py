"""Offline checks of access_audit.py.

Run: python3 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py' (from the repository root)
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import access_audit as A  # noqa: E402

ROOT = "/data/snapshots/repo"


def record(execution="e", tools=(), count=None, reads=(), response="", reused=None):
    return {"execution_id": execution, "reused_from": reused, "tool_calls": list(tools),
            "tool_call_count": len(tools) if count is None else count, "response": response, "continuations": [],
            "reads": [{"path": path, "error": False} for path in reads]}


class RecordTest(unittest.TestCase):
    def check(self, name, **fields):
        return A.audit_record(name, record(**fields), Path(ROOT))

    def test_the_role_comes_from_the_record_name(self):
        names = ("plan-attempt-1.json", "shard-0003.json", "refine-plan-attempt-2.json", "refine-0001.json",
                 "reduce-0007.json")

        self.assertEqual([A.role_of(name) for name in names],
                         ["planner", "Map worker", "feedback planner", "follow-up worker", "reducer"])

    def test_a_worker_inside_the_snapshot_with_the_read_tools_has_no_flag(self):
        found = self.check("refine-0000.json", tools=["Glob", "Grep", "FileRead"], reads=[f"{ROOT}/src/a.py"],
                           response=f"The handler in {ROOT}/src/a.py does not check the caller.")

        self.assertEqual(found["other_tools"], [])
        self.assertEqual(found["reads_outside"], [])
        self.assertEqual(found["markers"], {"benchmark answers": [], "run files": [], "home folder": []})

    def test_a_relative_read_is_checked_from_the_snapshot(self):
        found = self.check("refine-plan-attempt-1.json", tools=["FileRead"], reads=["src/a.py", "../other/a.py"])

        self.assertEqual(found["reads_outside"], ["../other/a.py"])

    def test_another_tool_and_a_read_outside_the_snapshot_are_flagged(self):
        found = self.check("refine-0000.json", tools=["FileRead", "Bash"],
                           reads=[f"{ROOT}/../other/record.json", "/etc/passwd", f"{ROOT}-copy/a.py"])

        self.assertEqual(found["other_tools"], ["Bash"])
        self.assertEqual(found["reads_outside"], ["/data/snapshots/repo-copy/a.py", "/data/snapshots/repo/../other/"
                                                  "record.json", "/etc/passwd"])

    def test_text_from_outside_the_snapshot_is_matched_after_the_snapshot_path_is_removed(self):
        found = self.check("shard-0000.json", response="See /Users/x/amrpp-runs/heldout/ground-truth.json "
                                                        "with is_vulnerable.")

        self.assertEqual(found["markers"]["benchmark answers"], ["ground-truth", "is_vulnerable"])
        self.assertEqual(found["markers"]["run files"], ["amrpp-runs"])
        self.assertEqual(found["markers"]["home folder"], ["/users/"])
        self.assertEqual(found["contexts"]["is_vulnerable"],
                         "See /Users/x/amrpp-runs/heldout/ground-truth.json with is_vulnerable.")

    def test_calls_after_the_named_ones_are_counted(self):
        self.assertEqual(self.check("shard-0000.json", tools=["Grep"] * 128, count=140)["calls_not_named"], 12)


class AuditTest(unittest.TestCase):
    def test_only_the_records_that_an_attempt_paid_for_are_audited(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            art = work / "runs" / "arm" / "repo-1" / "attempt-0"
            art.mkdir(parents=True)
            (work / "settings.json").write_text(json.dumps({"api_base_url": "https://endpoint/v1"}))
            (art / "config.json").write_text(json.dumps({"repo_root": ROOT}))
            files = {"shard-0000.json": record("m", ["FileRead"], reads=[f"{ROOT}/a.py"], reused="/parent"),
                     "refine-plan-attempt-1.json": record("p", ["Glob", "FileRead"], reads=[f"{ROOT}/a.py"]),
                     "refine-0000.json": record("w", ["FileRead"], reads=["/outside/a.py"]),
                     "reduce-0000.json": record("r"), "refine-plan.json": {"investigations": []}}
            for name, data in files.items():
                (art / name).write_text(json.dumps(data))

            report = A.audit([work])
            text = A.render(report)

        self.assertEqual(sorted(report["roles"]), ["feedback planner", "follow-up worker", "reducer"])
        self.assertEqual(report["roles"]["reducer"]["tool_calls"], 0)
        self.assertEqual(report["roles"]["feedback planner"]["tools"], {"Glob": 1, "FileRead": 1})
        self.assertEqual(report["roles"]["follow-up worker"]["records_with_a_read_outside_the_snapshot"], 1)
        self.assertEqual([flag["record"] for flag in report["flagged"]],
                         ["work/runs/arm/repo-1/attempt-0/refine-0000.json"])
        self.assertEqual(report["work_directories"], ["work"])
        self.assertIn("  - read outside the snapshot: `/outside/a.py`", text)
        self.assertEqual(report["endpoints"], {"https://endpoint/v1": 1})
        self.assertIn("Records with a flag: 1.", text)


if __name__ == "__main__":
    unittest.main()
