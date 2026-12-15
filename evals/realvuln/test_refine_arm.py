"""Offline checks of the mapreduce-fb runner with a fake agent binary.

Run: python3 -m unittest evals/realvuln/test_refine_arm.py
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import realvuln
import refine_arm

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
USAGE = {"input": 1000, "cached_input": 0, "output": 100, "cache_creation": 0}

# Writes what a resumed refinement scan writes. FAKE_STATUS and FAKE_CAUSES set the report; FAKE_NO_REPORT makes
# it stop without one; FAKE_MAP_RERUN makes one first-pass record its own run. Every call is appended to calls.jsonl.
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
write("shards.json", [{"id": "shard-0000"}])
shard = {"status": "complete", "execution_id": "m", "usage": usage, "reused_from": str(source)}
if os.environ.get("FAKE_MAP_RERUN"):
    shard = {"status": "complete", "execution_id": "m2", "usage": usage}
write("shard-0000.json", shard)
write("refine-plan-attempt-1.json", {"status": "complete", "execution_id": "p" + art.name, "usage": usage})
write("refine-0000.json", {"status": "complete", "execution_id": "w" + art.name, "usage": usage})
write("refine-summary.json", {"disposition": "refined", "asked": 1, "dispatched": 1, "cap_hit": False,
                              "cost_usd": 0.0001, "usage": usage})
write("refine-plan.json", {"status": "accepted"})
write("map-findings.json", [{"file": "app/db.py", "line_range": [1, 1], "cwe": "CWE-89", "title": "t"}])
tokens = 2 * 1100 + (1100 if os.environ.get("FAKE_MAP_RERUN") else 0)
write("budget.json", {"usage": {"tokens_reported": tokens, "tokens_unverified": 0, "requests_without_usage": 0,
                                "requests": 2, "transient_retries": 0}})
if os.environ.get("FAKE_NO_REPORT"):
    sys.exit(1)
causes = [c for c in os.environ.get("FAKE_CAUSES", "").split(",") if c]
write("report.json", {"execution": {"status": os.environ.get("FAKE_STATUS", "complete"),
                                    "incomplete_causes": causes, "coverage": {}, "reducer": "complete"},
                      "findings": [], "worker_failures": 0})
sys.exit(2)
"""


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


class RefineArmCase(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        agent = self.root / "agent"
        agent.write_text(FAKE_AGENT)
        agent.chmod(0o755)
        self.out = self.root / "work" / "runs" / refine_arm.DEFAULT_ARM / "r-1"
        environment = mock.patch.dict(os.environ, {"FAKE_KEY": "unused"})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("FAKE_STATUS", "FAKE_CAUSES", "FAKE_NO_REPORT", "FAKE_MAP_RERUN"):
            os.environ.pop(name, None)
        self.args = type("Args", (), {
            "agent": agent, "api_base_url": "http://localhost", "model": MODEL, "output_tokens": 16,
            "map_concurrency": 1, "retries": 2, "api_key_env": "FAKE_KEY", "agent_sha256": "new",
            "work": self.root / "work", "parent": self.root / "parent", "repos": [],
            "scan_settings": ["--map-turns", "48", "--map-wrap-up"], "harness_commit": "c",
            "harness_dirty": True, "scale_questions": False, "planner_model": None,
            "planner_reasoning_effort": None, "planner_outside_cap": False, "parent_planner_model": None,
            "arm_name": refine_arm.DEFAULT_ARM, "no_ledger": False})()

    def parent(self, cost_complete=True):
        original_dir = self.root / "parent" / "runs" / "mapreduce" / "r-1"
        final = original_dir / "attempt-0"
        write_json(final / "config.json", {"plan_only": False})
        write_json(final / "plan.json", {})
        write_json(final / "shard-0000.json", {"status": "complete", "execution_id": "m", "usage": USAGE})
        write_json(final / "reduce-0000.json", {"status": "complete", "execution_id": "r", "usage": USAGE})
        write_json(final / "budget.json", {"usage": {"tokens_reported": 2200, "tokens_unverified": 0,
                                                     "requests_without_usage": 0, "requests": 2,
                                                     "transient_retries": 0}})
        cost = realvuln.amr_cost([final], MODEL)
        original = {"repo": "r", "repetition": 1, "model": MODEL, "snapshot_commit": "c", "artifacts": str(final),
                    "seconds": 60, "attempts": [{}], "status": "complete",
                    "usage": {"accounting": "complete" if cost_complete else "lower_bound",
                              "cost_usd": cost["cost_usd"]}}
        return original_dir, original

    def run_arm(self):
        original_dir, original = self.parent()
        snapshot = self.root / "snapshot"
        snapshot.mkdir(exist_ok=True)
        return refine_arm.run_refinement(self.args, original, original_dir, self.out, snapshot), original

    def calls(self):
        return [json.loads(line) for line in (self.out / "calls.jsonl").read_text().splitlines()]


class CommandTest(RefineArmCase):

    def test_the_cap_is_a_fifth_of_the_parent_cost_and_the_scan_resumes_the_parent(self):
        record, original = self.run_arm()

        call = self.calls()[0]
        cap = round(0.2 * original["usage"]["cost_usd"], 6)
        self.assertEqual(call[call.index("--refine-budget-usd") + 1], f"{cap:.6f}")
        self.assertEqual(call[call.index("--refine-prices") + 1], "0.07,0.005,0.22")
        self.assertEqual(call[call.index("--refine-max-questions") + 1], "6")
        self.assertEqual(call[call.index("--resume-from") + 1], original["artifacts"])
        self.assertIn("--map-wrap-up", call)
        self.assertNotIn("--reduce-dedup-only", call)
        self.assertNotIn("--escalate-top", call)
        self.assertEqual(record["cap_usd"], cap)

    def test_the_planner_has_no_setting_of_its_own_by_default(self):
        record, _ = self.run_arm()

        self.assertFalse([flag for flag in self.calls()[0] if flag.startswith("--refine-planner")])
        self.assertNotIn("planner", record["usage"])
        self.assertIsNone(refine_arm.planner_settings(self.args))

    def test_a_planner_model_is_passed_with_its_prices_and_priced_outside_the_increment(self):
        strong = "moonshotai/Kimi-K3.1-Pro"
        self.args.planner_model, self.args.planner_reasoning_effort = strong, "low"
        self.args.planner_outside_cap = True
        record, original = self.run_arm()

        call = self.calls()[0]
        self.assertEqual(call[call.index("--refine-planner-model") + 1], strong)
        self.assertEqual(call[call.index("--refine-planner-reasoning-effort") + 1], "low")
        self.assertEqual(call[call.index("--refine-planner-prices") + 1], "1.5,0.2,10")
        self.assertEqual(call[call.index("--refine-prices") + 1], "0.07,0.005,0.22", "the worker cap is unchanged")
        usage = record["usage"]
        # The fake planner and the fake worker each use 1000 input and 100 output tokens.
        self.assertEqual((usage["increment"]["input_tokens"], usage["increment"]["output_tokens"]), (1000, 100))
        self.assertEqual((usage["planner"]["input_tokens"], usage["planner"]["output_tokens"]), (1000, 100))
        self.assertEqual(usage["planner"]["model"], strong)
        self.assertAlmostEqual(usage["planner"]["cost_usd"], 1000 * 1.5e-6 + 100 * 10e-6)
        self.assertAlmostEqual(usage["increment"]["cost_usd"], 1000 * 0.07e-6 + 100 * 0.22e-6)
        self.assertAlmostEqual(usage["cost_usd"], original["usage"]["cost_usd"] + usage["increment"]["cost_usd"]
                               + usage["planner"]["cost_usd"])
        self.assertEqual(usage["accounting"], "complete")

    def test_the_worker_model_as_planner_outside_the_cap_keeps_its_prices(self):
        self.args.planner_outside_cap = True
        record, _ = self.run_arm()

        call = self.calls()[0]
        self.assertNotIn("--refine-planner-model", call)
        self.assertEqual(call[call.index("--refine-planner-prices") + 1], "0.07,0.005,0.22")
        self.assertAlmostEqual(record["usage"]["planner"]["cost_usd"], 1000 * 0.07e-6 + 100 * 0.22e-6)

    def test_the_standard_round_does_not_pass_the_no_ledger_flag(self):
        self.run_arm()

        self.assertNotIn("--refine-no-ledger", self.calls()[0])

    def test_the_no_ledger_round_adds_one_flag_to_the_standard_command(self):
        self.run_arm()
        standard = self.calls()[0]
        self.out = self.root / "work" / "runs" / "no-ledger" / "r-1"
        self.args.arm_name, self.args.no_ledger = "no-ledger", True
        self.run_arm()

        call = self.calls()[0]
        self.assertEqual(call[-1], "--refine-no-ledger")
        swap = lambda flags: [flag.replace("/no-ledger/", f"/{refine_arm.DEFAULT_ARM}/") for flag in flags]
        self.assertEqual(swap(call[:-1]), standard)

    def test_prices_are_sail_prices_per_million_tokens(self):
        self.assertEqual(refine_arm.prices_per_million(MODEL), [0.07, 0.005, 0.22])


    def test_the_scaled_question_limit_follows_the_parent_shard_count_within_its_bounds(self):
        self.args.scale_questions = True

        limits = [refine_arm.max_questions(self.args, {"shards": shards}) for shards in (11, 60, 61, 126, 1164)]

        self.assertEqual(limits, [6, 6, 7, 13, 20])

class SettledTest(RefineArmCase):

    def test_a_complete_scan_takes_one_attempt_and_reruns_no_map_shard(self):
        record, _ = self.run_arm()

        self.assertEqual((len(record["attempts"]), record["status"]), (1, "complete"))
        self.assertEqual(record["first_pass_shards_run"], 0)
        self.assertEqual(record["refinement_disposition"], "refined")
        self.assertEqual(record["reduce_mode"], "normal")
        self.assertEqual(record["refinement"]["asked"], 1)

    def test_an_inherited_map_gap_is_not_attempted_again(self):
        os.environ.update(FAKE_STATUS="incomplete", FAKE_CAUSES="unresolved_shards")
        record, _ = self.run_arm()

        self.assertEqual(len(record["attempts"]), 1)

    def test_a_failed_refinement_worker_resumes_from_the_arms_own_attempt(self):
        os.environ.update(FAKE_STATUS="incomplete", FAKE_CAUSES="refine_failed")
        record, original = self.run_arm()

        self.assertEqual(len(record["attempts"]), 3)
        sources = [call[call.index("--resume-from") + 1] for call in self.calls()]
        self.assertEqual(sources, [original["artifacts"], str(self.out / "attempt-0"), str(self.out / "attempt-1")])

    def test_an_attempt_without_a_report_resumes_from_the_parent(self):
        os.environ["FAKE_NO_REPORT"] = "1"
        record, original = self.run_arm()

        self.assertEqual(record["refinement_disposition"], "infrastructure_failed")
        sources = {call[call.index("--resume-from") + 1] for call in self.calls()}
        self.assertEqual(sources, {original["artifacts"]})

    def test_a_restart_after_a_settled_attempt_runs_nothing(self):
        self.run_arm()
        record, _ = self.run_arm()

        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(len(record["attempts"]), 1)


class CostTest(RefineArmCase):

    def test_the_increment_counts_refinement_records_and_reconciles_with_the_budget(self):
        record, original = self.run_arm()

        increment = record["usage"]["increment"]
        self.assertEqual(increment["accounting"], "complete")
        self.assertEqual(increment["input_tokens"], 2000, "the planner and one worker, not the reused shard")
        self.assertEqual(record["usage"]["accounting"], "complete")
        self.assertAlmostEqual(record["usage"]["cost_usd"], original["usage"]["cost_usd"] + increment["cost_usd"])
        # The fake refinement costs as much as the parent, so it is 100% of it and over the 20% cap.
        self.assertEqual(record["increment_pct"], 100.0)
        self.assertEqual(record["increment_split"]["reduce_and_other_usd"], 0.0)
        self.assertFalse(record["within_cap"])

    def test_a_lower_bound_parent_makes_the_cost_a_lower_bound(self):
        original_dir, original = self.parent(cost_complete=False)
        (self.root / "snapshot").mkdir()
        record = refine_arm.run_refinement(self.args, original, original_dir, self.out, self.root / "snapshot")

        self.assertEqual(record["usage"]["accounting"], "lower_bound")

    def test_a_map_shard_run_by_the_arm_is_counted(self):
        os.environ["FAKE_MAP_RERUN"] = "1"
        record, _ = self.run_arm()

        self.assertEqual(record["first_pass_shards_run"], 1)

    def test_summary_files_are_not_charged(self):
        art = self.root / "art"
        write_json(art / "refine-summary.json", {"usage": USAGE})
        write_json(art / "refine-plan.json", {"usage": USAGE})
        write_json(art / "refine-0003.json", {"execution_id": "w", "usage": USAGE})

        self.assertEqual(realvuln.amr_cost([art], MODEL, patterns=refine_arm.RECORD_PATTERNS)["input_tokens"], 1000)


class DispositionTest(RefineArmCase):

    def test_a_parent_whose_planner_failed_keeps_its_result(self):
        original_dir, original = self.parent()
        final = original_dir / "attempt-0"
        (final / "plan.json").unlink()
        write_json(final / "failure.json", {"status": "failed"})
        original["status"] = "plan_failed"
        record = refine_arm.run_refinement(self.args, original, original_dir, self.out, self.root)

        self.assertEqual((record["refinement_disposition"], record["status"]), ("parent_without_map", "plan_failed"))
        self.assertFalse((self.out / "calls.jsonl").exists())

    def test_a_parent_missing_its_plan_is_unavailable(self):
        original_dir, original = self.parent()
        (original_dir / "attempt-0" / "plan.json").unlink()
        record = refine_arm.run_refinement(self.args, original, original_dir, self.out, self.root)

        self.assertEqual(record["refinement_disposition"], "missing_evidence")


class SettingsTest(RefineArmCase):

    def parent_settings(self):
        settings = {"agent_sha256": "old", "model": MODEL, "amr_settings": self.args.scan_settings}
        write_json(self.args.parent / "settings.json", settings)
        return settings

    def test_settings_are_pinned_and_a_change_is_refused(self):
        parent = self.parent_settings()
        refine_arm.prepare_work(self.args, parent, None)
        pinned = realvuln.load(self.args.work / "refine-settings.json")
        self.assertEqual(pinned["parent_agent_sha256"], "old")
        self.assertEqual(pinned["cap_fraction"], 0.2)
        self.assertEqual(realvuln.load(self.args.work / "settings.json"), parent)

        self.args.agent_sha256 = "other"
        with self.assertRaises(SystemExit):
            refine_arm.prepare_work(self.args, parent, None)

    def test_the_standard_round_pins_no_ledger_setting(self):
        refine_arm.prepare_work(self.args, self.parent_settings(), None)

        pinned = realvuln.load(self.args.work / "refine-settings.json")
        self.assertEqual(pinned["refine_flags"], ["--refine-max-questions", "6"])
        self.assertNotIn("arm", pinned)

    def test_the_no_ledger_round_is_pinned_and_cannot_continue_a_standard_work_directory(self):
        parent = self.parent_settings()
        refine_arm.prepare_work(self.args, parent, None)
        self.args.arm_name, self.args.no_ledger = "no-ledger", True
        with self.assertRaises(SystemExit):
            refine_arm.prepare_work(self.args, parent, None)

        self.args.work = self.root / "other-work"
        refine_arm.prepare_work(self.args, parent, None)
        pinned = realvuln.load(self.args.work / "refine-settings.json")
        self.assertEqual(pinned["refine_flags"], ["--refine-max-questions", "6", "--refine-no-ledger"])
        self.assertEqual(pinned["arm"], "no-ledger")

    def test_the_no_ledger_round_needs_its_own_arm_name(self):
        self.args.no_ledger = True
        with self.assertRaises(SystemExit):
            refine_arm.check_arm_name(self.args)
        self.args.arm_name = "no-ledger"
        refine_arm.check_arm_name(self.args)

    def test_a_restart_with_the_same_settings_is_accepted(self):
        parent = self.parent_settings()
        refine_arm.prepare_work(self.args, parent, None)
        refine_arm.prepare_work(self.args, parent, None)


class ScoreTest(RefineArmCase):

    def test_the_arm_gets_a_map_score_from_map_and_refinement_findings(self):
        snapshot = self.args.work / "snapshots" / "r"
        (snapshot / "app").mkdir(parents=True)
        (snapshot / "app" / "db.py").write_text("x = 1\n")
        scorer = mock.Mock()
        scorer.score.side_effect = lambda repo, path, arm: {"rows": len(json.loads(Path(path).read_text())["results"])}
        record = {"findings": [], "map_findings": [{"file": "app/db.py", "start_line": 1, "end_line": 1,
                                                    "cwe": "CWE-89", "title": "t"}]}

        scored = refine_arm.score_run(scorer, self.args, "r", refine_arm.DEFAULT_ARM, 1, record)

        self.assertEqual((scored["final"]["rows"], scored["map"]["rows"]), (0, 1))

    def test_a_rescore_keeps_the_map_score(self):
        with mock.patch.object(realvuln, "summarize") as summarize:
            refine_arm.summarize(self.args, "bench")

        summarize.assert_called_once_with(self.args, "bench", None, score=refine_arm.score_run)


if __name__ == "__main__":
    unittest.main()
