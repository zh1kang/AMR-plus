"""Offline checks of the Reduce repeat runner and the dry endpoint, with a fake agent binary.

Run: python3 -m unittest evals/realvuln/test_reduce_repeats.py
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import dry_endpoint
import reduce_repeats

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
USAGE = {"input": 1000, "cached_input": 0, "output": 100, "cache_creation": 0}
CANDIDATES = [{"id": "f-0000", "cwe": "CWE-89", "file": "app.py", "line_range": [1, 2], "severity": "P1",
               "title": "a", "evidence": "e"},
              {"id": "f-0001", "cwe": "CWE-79", "file": "app.py", "line_range": [4, 4], "severity": "P2",
               "title": "b", "evidence": "e"}]

# Writes what a scan resumed with a feedback budget of zero writes: the saved Map record as a reused one, one reducer
# record of its own and a report with the first candidate. FAKE_CAUSES sets the incomplete causes, FAKE_MAP_RERUN makes
# the Map record its own run, FAKE_NEW_CANDIDATE adds a candidate. Every call is appended to calls.jsonl.
FAKE_AGENT = """#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
art = pathlib.Path(args[args.index("--artifacts") + 1])
source = pathlib.Path(args[args.index("--resume-from") + 1])
with open(art.parent / "calls.jsonl", "a") as calls:
    calls.write(json.dumps(args) + "\\n")
art.mkdir()
def write(name, data):
    (art / name).write_text(json.dumps(data))
usage = {"input": 1000, "cached_input": 0, "output": 100, "cache_creation": 0}
write("config.json", {"plan_only": False})
write("plan.json", {})
shard = {"status": "complete", "execution_id": "m", "usage": usage, "reused_from": str(source)}
if os.environ.get("FAKE_MAP_RERUN"):
    shard = {"status": "complete", "execution_id": "m2", "usage": usage}
write("shard-0000.json", shard)
write("reduce-0000.json", {"status": "complete", "execution_id": "r" + art.name, "usage": usage})
candidates = json.loads((source / "map-findings.json").read_text())
if os.environ.get("FAKE_NEW_CANDIDATE"):
    candidates.append(dict(candidates[0], id="f-0009"))
(art / "map-findings.json").write_text(json.dumps(candidates))
tokens = 1100 + (1100 if os.environ.get("FAKE_MAP_RERUN") else 0)
write("budget.json", {"usage": {"tokens_reported": tokens, "tokens_unverified": 0, "requests_without_usage": 0,
                                "requests": 1, "transient_retries": 0}})
causes = [c for c in os.environ.get("FAKE_CAUSES", "").split(",") if c]
write("report.json", {"execution": {"status": "incomplete" if causes else "complete", "incomplete_causes": causes,
                                    "coverage": {}, "reducer": "complete"},
                      "findings": [dict(candidates[0], severity="P0")], "worker_failures": 0})
sys.exit(2)
"""


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


class RepeatCase(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        agent = self.root / "agent"
        agent.write_text(FAKE_AGENT)
        agent.chmod(0o755)
        environment = mock.patch.dict(os.environ, {"FAKE_KEY": "unused"})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("FAKE_CAUSES", "FAKE_MAP_RERUN", "FAKE_NEW_CANDIDATE"):
            os.environ.pop(name, None)
        self.args = type("Args", (), {
            "agent": agent, "api_base_url": "http://localhost", "model": MODEL, "output_tokens": 16,
            "map_concurrency": 1, "retries": 2, "api_key_env": "FAKE_KEY", "agent_sha256": "new",
            "scan_settings": ["--map-turns", "48", "--map-wrap-up"], "harness_commit": "c", "harness_dirty": True,
            "arm_name": "reduce-mapreduce"})()
        self.source = self.root / "parent" / "runs" / "mapreduce" / "r-1" / "attempt-0"
        write_json(self.source / "config.json", {"plan_only": False})
        write_json(self.source / "plan.json", {})
        write_json(self.source / "shard-0000.json", {"status": "complete", "execution_id": "m", "usage": USAGE})
        write_json(self.source / "reduce-0000.json", {"status": "complete", "execution_id": "r", "usage": USAGE})
        write_json(self.source / "reduce-0001.json", {"status": "complete", "execution_id": "s", "usage": USAGE})
        write_json(self.source / "map-findings.json", CANDIDATES)
        self.original = {"repo": "r", "model": MODEL, "snapshot_commit": "c", "artifacts": str(self.source)}
        self.seed = self.root / "work" / "seeds" / "r"
        self.out = self.root / "work" / "runs" / "reduce-mapreduce" / "r-1"
        self.snapshot = self.root / "snapshot"
        self.snapshot.mkdir()
        (self.snapshot / "app.py").write_text("a\nb\nc\nd\ne\n")

    def run_repeat(self):
        reduce_repeats.make_seed(self.source, self.seed)
        return reduce_repeats.run_repeat(self.args, self.original, self.seed, self.out, self.snapshot, 1)

    def calls(self):
        return [json.loads(line) for line in (self.out / "calls.jsonl").read_text().splitlines()]


class SeedTest(RepeatCase):

    def test_the_seed_has_every_file_of_the_attempt_but_the_reducer_records(self):
        manifest = reduce_repeats.make_seed(self.source, self.seed)

        names = sorted(path.name for path in self.seed.iterdir())
        self.assertEqual(names, ["config.json", "map-findings.json", "plan.json", "seed.json", "shard-0000.json"])
        self.assertEqual(manifest["reducer_records_removed"], 2)
        self.assertEqual(manifest["answered_incomplete_shards_given_a_checkpoint"], [])
        self.assertEqual(manifest["candidates"], 2)
        self.assertEqual((self.seed / "map-findings.json").read_bytes(),
                         (self.source / "map-findings.json").read_bytes())

    def test_a_shard_with_an_answer_judged_incomplete_gets_its_checkpoint(self):
        answered = {"checkpoint": None, "continuations": [], "elapsed_ms": 7, "error": None, "execution_id": "e-1",
                    "outcome": "invalid_location", "reads": [{"path": "a.py"}], "response": "the answer",
                    "status": "incomplete", "tool_call_count": 2, "tool_calls": ["Grep", "FileRead"], "turns_used": 3,
                    "usage": {"cache_creation": 1, "cached_input": 20, "input": 300, "output": 40},
                    "wrap_up_ran": False}
        failed = {"checkpoint": None, "error": "worker error", "response": None, "status": "incomplete"}
        (self.source / "shard-0001.json").write_text(json.dumps(answered, indent=2))
        (self.source / "shard-0002.json").write_text(json.dumps(failed, indent=2))

        manifest = reduce_repeats.make_seed(self.source, self.seed)

        self.assertEqual(manifest["answered_incomplete_shards_given_a_checkpoint"], ["shard-0001"])
        seeded = json.loads((self.seed / "shard-0001.json").read_text())
        self.assertEqual(seeded["checkpoint"], {
            "cache_read_tokens": 20, "cache_write_tokens": 1, "continuations": [], "cost_usd": 0.0, "elapsed_ms": 7,
            "execution_id": "e-1", "input_tokens": 300, "output_tokens": 40, "reads": [{"path": "a.py"}],
            "text": "the answer", "tool_call_count": 2, "tool_calls": ["Grep", "FileRead"], "turns_used": 3,
            "wrap_up_ran": False})
        self.assertEqual({**seeded, "checkpoint": None, "status": "incomplete"}, answered)
        self.assertEqual(seeded["status"], "complete")
        self.assertEqual(json.loads((self.seed / "shard-0002.json").read_text()), failed)
        self.assertEqual(json.loads((self.source / "shard-0001.json").read_text()), answered)

    def test_a_seed_that_exists_is_kept(self):
        first = reduce_repeats.make_seed(self.source, self.seed)
        (self.source / "shard-0000.json").unlink()

        self.assertEqual(reduce_repeats.make_seed(self.source, self.seed), first)
        self.assertTrue((self.seed / "shard-0000.json").exists())


class CommandTest(RepeatCase):

    def test_the_scan_resumes_the_seed_with_a_feedback_budget_of_zero(self):
        self.run_repeat()

        call = self.calls()[0]
        self.assertEqual(call[call.index("--refine-budget-usd") + 1], "0")
        self.assertEqual(call[call.index("--refine-prices") + 1], "0.07,0.005,0.22")
        self.assertEqual(call[call.index("--refine-max-questions") + 1], "6")
        self.assertEqual(call[call.index("--resume-from") + 1], str(self.seed))
        self.assertEqual(call[call.index("--plan") + 1], str(self.seed / "plan.json"))
        self.assertIn("--map-wrap-up", call)

    def test_the_question_limit_is_the_saved_one(self):
        write_json(self.source / "config.json", {"refine": {"max_questions": 9}})

        self.run_repeat()

        call = self.calls()[0]
        self.assertEqual(call[call.index("--refine-max-questions") + 1], "9")


class AttemptTest(RepeatCase):

    def test_a_complete_repeat_takes_one_attempt(self):
        record = self.run_repeat()

        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(record["status"], "complete")
        self.assertEqual(record["repetition"], 1)
        self.assertEqual(record["reduce_repeat_of"], str(self.source))

    def test_a_reducer_fallback_is_attempted_again_from_the_repeats_own_attempt(self):
        os.environ["FAKE_CAUSES"] = "reducer_fallback"

        record = self.run_repeat()

        calls = self.calls()
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[1][calls[1].index("--resume-from") + 1], str(self.out / "attempt-0"))
        self.assertEqual(record["incomplete_causes"], ["reducer_fallback"])

    def test_a_fallback_beside_an_unresolved_shard_is_attempted_again_from_the_seed(self):
        os.environ["FAKE_CAUSES"] = "reducer_fallback,unresolved_shards"

        self.run_repeat()

        calls = self.calls()
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[2][calls[2].index("--resume-from") + 1], str(self.seed))

    def test_an_inherited_map_gap_is_not_attempted_again(self):
        os.environ["FAKE_CAUSES"] = "unresolved_shards"

        self.run_repeat()

        self.assertEqual(len(self.calls()), 1)


class ChecksTest(RepeatCase):

    def test_a_repeat_that_ran_only_reducers_passes_every_check(self):
        record = self.run_repeat()

        self.assertEqual(record["checks"], {"candidates_equal_saved": True, "tokens_outside_reduce": 0,
                                            "untraced_findings": 0, "candidates": 2, "reported": 1})
        self.assertEqual(record["usage"]["input_tokens"], 1000)
        self.assertEqual(record["usage"]["accounting"], "complete")

    def test_a_map_shard_that_the_repeat_ran_is_counted(self):
        os.environ["FAKE_MAP_RERUN"] = "1"

        record = self.run_repeat()

        self.assertEqual(record["checks"]["tokens_outside_reduce"], 1100)

    def test_other_candidates_than_the_saved_ones_fail_the_check(self):
        os.environ["FAKE_NEW_CANDIDATE"] = "1"

        record = self.run_repeat()

        self.assertFalse(record["checks"]["candidates_equal_saved"])

    def test_a_finding_is_traced_when_only_its_severity_changed(self):
        changed = dict(CANDIDATES[0], severity="P0")
        retitled = dict(CANDIDATES[1], title="other")
        unknown = dict(CANDIDATES[0], id="f-0007")

        self.assertEqual(reduce_repeats.untraced([changed], CANDIDATES), [])
        self.assertEqual(reduce_repeats.untraced([retitled, unknown], CANDIDATES), ["f-0001", "f-0007"])

    def test_the_results_files_hold_the_reported_and_the_candidate_findings(self):
        self.run_repeat()

        reported = json.loads((self.out / "results.json").read_text())["results"]
        candidates = json.loads((self.out / "map-results.json").read_text())["results"]
        self.assertEqual([row["start"]["line"] for row in reported], [1])
        self.assertEqual([row["start"]["line"] for row in candidates], [1, 4])


class CopyTest(unittest.TestCase):

    def test_run_files_name_the_copy_and_snapshot_files_are_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            saved, out = Path(temp).resolve() / "saved", Path(temp).resolve() / "out"
            write_json(saved / "amr" / "runs" / "record.json", {"artifacts": f"{saved}/amr/runs/attempt-0"})
            source = saved / "amr" / "snapshots" / "r" / "notes.txt"
            source.parent.mkdir(parents=True)
            source.write_text(f"see {saved}")
            (saved / "amr" / "runs" / "data.bin").write_bytes(b"\xff\xfe")
            (saved / "fb" / "snapshots").mkdir(parents=True)
            (saved / "fb" / "snapshots" / "r").symlink_to(saved / "amr" / "snapshots" / "r")

            counts = reduce_repeats.copy_saved(saved / "amr", out / "amr", str(saved), str(out))
            reduce_repeats.copy_saved(saved / "fb", out / "fb", str(saved), str(out))

            self.assertEqual(counts, (3, 1))
            self.assertEqual(json.loads((out / "amr" / "runs" / "record.json").read_text())["artifacts"],
                             f"{out}/amr/runs/attempt-0")
            self.assertEqual((out / "amr" / "snapshots" / "r" / "notes.txt").read_text(), f"see {saved}")
            self.assertEqual((out / "amr" / "runs" / "data.bin").read_bytes(), b"\xff\xfe")
            self.assertEqual(os.readlink(out / "fb" / "snapshots" / "r"), f"{out}/amr/snapshots/r")


class DryEndpointTest(unittest.TestCase):

    def body(self, text):
        return {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": text}]}

    def test_a_reducer_request_gets_every_finding_accepted(self):
        body = self.body('Reconcile.\nInput findings: [{"id":"f-0000"},{"id":"f-0001"}]')

        kind, text = dry_endpoint.answer(body, dry_endpoint.EMPTY_PLAN)

        self.assertEqual(kind, "reduce")
        self.assertEqual(json.loads(text), {"accepted": ["f-0000", "f-0001"], "rejections": {}, "priorities": {}})

    def test_a_feedback_planner_request_gets_the_plan_and_a_worker_request_no_finding(self):
        plan = '{"investigations": [1]}'

        self.assertEqual(dry_endpoint.answer(self.body(dry_endpoint.PLANNER_MARK + " of a review."), plan),
                         ("feedback-planner", plan))
        self.assertEqual(dry_endpoint.answer(self.body(dry_endpoint.WORKER_MARK + " about a codebase."), plan),
                         ("feedback-worker", dry_endpoint.NO_FINDING))

    def test_another_request_gets_no_answer(self):
        self.assertEqual(dry_endpoint.answer(self.body("You are a security reviewer."), ""), ("other", None))

    def test_the_stream_ends_with_usage(self):
        stream = dry_endpoint.events("ok", 400).decode()

        self.assertIn('"finish_reason": "stop"', stream)
        self.assertIn('"prompt_tokens": 100', stream)
        self.assertTrue(stream.endswith("data: [DONE]\n\n"))


if __name__ == "__main__":
    unittest.main()
