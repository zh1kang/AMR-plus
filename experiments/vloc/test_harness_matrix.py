"""Offline checks of the harness × arm runner with a stand-in VLoc checkout and a fake agent binary.

Run: python3 -m unittest evals/vloc/test_harness_matrix.py (from the repository root)
"""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "harness_matrix.py"

SCORER = '''
def filter_ground_truth(paths):
    return [p for p in paths if not p.startswith("tests/")]

def score_phase_a(predictions, labels, abstained):
    hit = len(set(predictions) & set(labels))
    return {"file_f1": 0.0 if not hit else 2 * hit / (len(predictions) + len(labels))}

def score_phase_b(predictions, abstained):
    return {"true_negative": not predictions}
'''

# Writes the files a scan writes, flags app.py on the vulnerable snapshot, and records its argv.
FAKE_AGENT = '''#!/usr/bin/env python3
import json, sys
from pathlib import Path
argv = sys.argv[1:]
art = Path(argv[argv.index("--artifacts") + 1]); art.mkdir(parents=True)
snapshot = Path(argv[argv.index("security-scan") + 1])
predicted = ["app.py"] if "pickle.loads" in (snapshot / "app.py").read_text() else []
if "--board-agents" in argv and "deepseek" in " ".join(argv):
    sys.exit(3)
status = "complete"
if "--single-agent" in argv and argv[argv.index("--harness") + 1] == "agent-code":
    status, predicted = "no_dispatch", []
Path(argv[argv.index("-o") + 1]).write_text(json.dumps({"worker_failures": 0,
    "execution": {"status": status, "predicted_files": predicted}}))
(art / "budget.json").write_text(json.dumps({"usage": {"requests": 2, "tokens_reported": 100}}))
(art / "harness.json").write_text(json.dumps({"preset": argv[argv.index("--harness") + 1]}))
(art / "argv.json").write_text(json.dumps(argv))
'''


class HarnessMatrixTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        bench = root / "vloc"
        (bench / "data").mkdir(parents=True)
        (bench / "src/vulnerability_localization_benchmark").mkdir(parents=True)
        (bench / "src/vulnerability_localization_benchmark/scoring.py").write_text(SCORER)
        with (bench / "data/manifest.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, ["alpha_id", "repo_full_name", "cwe_description", "ground_truth_files"])
            writer.writeheader()
            writer.writerow({"alpha_id": "case1", "repo_full_name": "o/r", "cwe_description": json.dumps(["CWE-502"]),
                             "ground_truth_files": json.dumps(["app.py", "tests/test_app.py"])})
        archives = root / "archives" / "case1"
        archives.mkdir(parents=True)
        for name, body in (("pre_push.zip", "pickle.loads(data)\n"), ("post_push.zip", "json.loads(data)\n")):
            with ZipFile(archives / name, "w") as archive:
                archive.writestr("app.py", body)
        sample = root / "sample.json"
        sample.write_text(json.dumps({"seed": 1, "strata": [{"id": 1, "cases": ["case1"]}]}))
        agent = root / "agent"
        agent.write_text(FAKE_AGENT.replace("#!/usr/bin/env python3", f"#!{sys.executable}"))
        agent.chmod(0o755)
        self.root, self.bench, self.sample, self.agent = root, bench, sample, agent

    def runner(self, action, *extra):
        cmd = [sys.executable, RUNNER, action, "--work", self.root / "work"]
        if action == "run":
            cmd += ["--benchmark", self.bench, "--sample", self.sample, "--archives", self.root / "archives",
                    "--agent", self.agent]
        return subprocess.run([*cmd, *extra], capture_output=True, text=True, timeout=120)

    def test_runs_scores_resumes_and_summarizes(self):
        done = self.runner("run", "--workers", "3")
        self.assertEqual(done.returncode, 0, done.stderr)
        records = {path.stem: json.loads(path.read_text()) for path in (self.root / "work/records").glob("*.json")}
        # agent-code has no delm run; every other harness runs all three arms.
        self.assertEqual(len(records), 2 * (2 + 3 * 3))
        mr = records["qwen-mapreduce-read-case1-a"]
        self.assertEqual(mr["scores"], {"file_f1": 1.0})
        self.assertEqual(records["qwen-mapreduce-read-case1-b"]["scores"], {"true_negative": True})
        self.assertEqual(mr["usage"]["tokens_reported"], 100)
        self.assertEqual(mr["harness_manifest"], {"preset": "qwen"})
        failed = records["deepseek-delm-read-case1-a"]
        self.assertEqual((failed["exit"], failed["status"], failed["scores"]), (3, "no_report", None))

        argv = json.loads((Path(mr["artifacts"]) / "argv.json").read_text())
        self.assertEqual(argv[argv.index("--model") + 1], "Qwen/Qwen3.6-35B-A3B")
        self.assertEqual(argv[argv.index("--harness") + 1], "qwen")
        self.assertIn("--worker-arg=--base-url", argv)
        self.assertIn("--worker-arg=https://api.sailresearch.com/v1", argv)
        self.assertNotIn("--board-agents", argv)
        self.assertEqual(records["agent-code-single-read-case1-a"]["scores"], {"file_f1": 0.0},
                         "no_dispatch is a finished scan with no finding")
        control = json.loads((Path(records["agent-code-mapreduce-read-case1-a"]["artifacts"]) / "argv.json").read_text())
        self.assertFalse([arg for arg in control if arg.startswith("--worker-arg")])
        board = json.loads((Path(records["anti-gravity-delm-read-case1-a"]["artifacts"]) / "argv.json").read_text())
        self.assertEqual(board[board.index("--board-agents") + 1], "2")
        self.assertEqual(board[board.index("--map-turns") + 1], "84")
        self.assertEqual(argv[argv.index("--map-turns") + 1], "16")
        self.assertEqual(board[board.index("--model") + 1], "gemini-3.8-flash-medium")
        task = Path(argv[argv.index("--task-file") + 1]).read_text()
        self.assertIn("CWE-502", task)

        again = self.runner("run")
        self.assertEqual(again.returncode, 0, again.stderr)
        rerun = sorted(line.split()[0] for line in again.stdout.splitlines())
        self.assertEqual(rerun, ["deepseek-delm-read-case1-a", "deepseek-delm-read-case1-b"],
                         "only failed runs run again")

        table = self.runner("summary")
        self.assertEqual(table.returncode, 0, table.stderr)
        rows = {tuple(line.split()[:3]): line.split()[3:] for line in table.stdout.splitlines()[1:]}
        self.assertEqual(rows[("qwen", "mapreduce", "read")], ["2", "2", "0", "1.000", "-", "0", "1/1", "200"])
        self.assertEqual(rows[("deepseek", "delm", "read")][:3], ["2", "0", "2"])

        # A different hint is a different setting, so the finished run runs again.
        hinted = self.runner("run", "--harnesses", "qwen", "--arms", "mapreduce", "--phases", "a", "--hint", "none")
        self.assertEqual(hinted.returncode, 0, hinted.stderr)
        self.assertEqual([line.split()[0] for line in hinted.stdout.splitlines()], ["qwen-mapreduce-read-case1-a"])
        self.assertEqual(argv[argv.index("--worker-access") + 1], "read")

    def test_subsets_and_hint(self):
        done = self.runner("run", "--harnesses", "deepseek", "--arms", "mapreduce", "--phases", "a", "--hint", "none",
                           "--worker-access", "write")
        self.assertEqual(done.returncode, 0, done.stderr)
        records = list((self.root / "work/records").glob("*.json"))
        self.assertEqual([path.stem for path in records], ["deepseek-mapreduce-write-case1-a"])
        argv = json.loads((Path(json.loads(records[0].read_text())["artifacts"]) / "argv.json").read_text())
        self.assertNotIn("CWE-502", Path(argv[argv.index("--task-file") + 1]).read_text())
        self.assertEqual(argv[argv.index("--worker-access") + 1], "write")
        bad = self.runner("run", "--harnesses", "gpt")
        self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
