"""Offline checks of the VLoc coverage runner's attempt handling.

Run: python3 -m unittest evals/vloc/test_coverage_diagnostic.py (from evals/vloc)
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import coverage_diagnostic as cd

# Fake scan: writes the status named in its environment to the attempt's report, and a work queue.
FAKE_SCAN = """import json, os, pathlib, sys
art = pathlib.Path(sys.argv[1])
art.mkdir()
(art / "shards.json").write_text("[]")
status = os.environ["FAKE_STATUS"]
if status != "none":
    (art / "report.json").write_text(json.dumps({"execution": {"status": status}}))
"""


class RunAttemptsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.script = self.root / "fake_scan.py"
        self.script.write_text(FAKE_SCAN)
        self.commands = []

    def scan(self, status, allowance=3):
        def command(attempt, previous):
            self.commands.append(previous)
            return [sys.executable, self.script, attempt]

        return cd.run_attempts(self.root, "case-a", allowance, {"FAKE_STATUS": status}, command)

    def test_complete_status_stops_after_one_attempt(self):
        done = self.scan("complete")

        self.assertEqual(len(done["attempts"]), 1)

    def test_missing_status_is_attempted_again(self):
        done = self.scan("none")

        self.assertEqual((len(done["attempts"]), done["recognized"]), (3, False))

    def test_later_attempts_resume_from_the_previous_queue(self):
        self.scan("incomplete")

        self.assertEqual([p and p.name for p in self.commands], [None, "case-a.attempt-0", "case-a.attempt-1"])

    def test_an_attempt_left_started_counts_against_the_allowance(self):
        (self.root / "case-a.history.json").write_text(json.dumps([{"index": 0, "state": "started"}]))

        done = self.scan("incomplete")

        self.assertEqual([e["state"] for e in done["attempts"]], ["interrupted", "finished", "finished"])

    def test_an_interrupted_attempt_that_finished_is_not_run_again(self):
        attempt = self.root / "case-a.attempt-0"
        attempt.mkdir()
        (attempt / "report.json").write_text(json.dumps({"execution": {"status": "complete"}}))
        (self.root / "case-a.history.json").write_text(json.dumps([{"index": 0, "state": "started"}]))

        done = self.scan("complete")

        self.assertEqual((self.commands, done["status"]), ([], "complete"))

    def test_a_custom_settle_rule_stops_at_any_report(self):
        def command(attempt, previous):
            self.commands.append(previous)
            return [sys.executable, self.script, attempt]

        done = cd.run_attempts(self.root, "case-a", 3, {"FAKE_STATUS": "incomplete"}, command,
                               settled=lambda status: status is not None)

        self.assertEqual(len(done["attempts"]), 1)

    def test_earlier_attempts_are_kept(self):
        self.scan("incomplete")

        self.assertEqual(sorted(p.name for p in self.root.glob("case-a.attempt-*") if p.is_dir()),
                         ["case-a.attempt-0", "case-a.attempt-1", "case-a.attempt-2"])


class MapArtifactsTest(unittest.TestCase):
    def test_a_replay_whose_parent_is_gone_fails_visibly(self):
        with tempfile.TemporaryDirectory() as temp:
            art = Path(temp) / "replay"
            art.mkdir()
            (art / "config.json").write_text(json.dumps({"replay_reduce_of": str(Path(temp) / "gone")}))

            with self.assertRaises(SystemExit):
                cd.map_artifacts(art)


if __name__ == "__main__":
    unittest.main()
