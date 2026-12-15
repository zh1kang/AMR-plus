"""Offline checks of the RealVuln adapter against RealVuln's own scorer.

Set REALVULN to a RealVuln checkout to run the scoring tests; the rest need no benchmark.
Run: REALVULN=/path/to/Real-Vuln-Benchmark python3.11 -m unittest evals/realvuln/test_realvuln.py
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import realvuln

ROOT = os.environ.get("REALVULN")
REPO = "fixture-repo"
TRUTH = [
    {"id": "v-1", "is_vulnerable": True, "acceptable_cwes": ["CWE-89"], "file": "app/db.py",
     "location": {"start_line": 50, "end_line": 52}, "acceptable_locations": []},
    {"id": "v-2", "is_vulnerable": True, "acceptable_cwes": ["CWE-79"], "file": "app/db.py",
     "location": {"start_line": 120, "end_line": 120},
     "acceptable_locations": [{"file": "app/views.py", "start_line": 5, "end_line": 5}]},
    {"id": "trap-1", "is_vulnerable": False, "acceptable_cwes": ["CWE-22"], "file": "app/views.py",
     "location": {"start_line": 30, "end_line": 30}, "acceptable_locations": []},
    {"id": "ns-1", "is_vulnerable": True, "scoring": "non_scoring", "acceptable_cwes": ["CWE-918"],
     "file": "app/views.py", "location": {"start_line": 70, "end_line": 70}, "acceptable_locations": []},
]


def finding(file, line, cwe, end=None):
    return {"file": file, "start_line": line, "end_line": end or line, "cwe": cwe, "title": "t"}


class Fixture:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.snapshot = base / "snapshot"
        (self.snapshot / "app").mkdir(parents=True)
        for name in ("db.py", "views.py"):
            (self.snapshot / "app" / name).write_text("x = 1\n" * 200)
        if ROOT:
            self.bench_root = base / "bench"
            (self.bench_root / "ground-truth" / REPO).mkdir(parents=True)
            for name in ("parsers", "scorer", "config"):
                (self.bench_root / name).symlink_to(Path(ROOT).resolve() / name)
            (self.bench_root / "ground-truth" / REPO / "ground-truth.json").write_text(
                json.dumps({"repo_id": REPO, "findings": TRUTH}))
            (self.bench_root / "benchmark-manifest.json").write_text(json.dumps({"repos": {}}))

    def score(self, items, arm="mini-swe-agent"):
        rows, invalid = realvuln.normalize(items, self.snapshot)
        path = Path(self.temp.name) / f"{arm}.json"
        path.write_text(json.dumps(realvuln.semgrep(rows, arm)))
        scorer = realvuln.Scorer(realvuln.Benchmark(self.bench_root))
        return scorer.score(REPO, path, arm), invalid


class NormalizeTest(unittest.TestCase):
    def setUp(self):
        self.fixture = Fixture()
        self.addCleanup(self.fixture.temp.cleanup)
        self.snapshot = self.fixture.snapshot

    def test_invalid_findings_are_kept_out_and_counted(self):
        rows, invalid = realvuln.normalize([
            finding("app/missing.py", 1, "CWE-89"),
            finding("app/db.py", 0, "CWE-89"),
            finding("app/db.py", 201, "CWE-89"),
            finding("app/db.py", 5, "CWE-89, CWE-79"),
            {"file": "app/db.py", "cwe": "CWE-89"},
            finding("../etc/passwd", 1, "CWE-22"),
            "not an object",
        ], self.snapshot)
        self.assertEqual(rows, [])
        self.assertEqual(len(invalid), 7)

    def test_paths_cwe_spelling_and_duplicates_are_normalized(self):
        rows, invalid = realvuln.normalize([
            finding("/workspace/repo/app/db.py", 50, "cwe-89"),
            finding("./app/db.py", 50, "89", end=60),
            finding("app/db.py", 10, "CWE-79", end=999),
        ], self.snapshot)
        self.assertEqual(invalid, [])
        self.assertEqual([(r["file"], r["start_line"], r["end_line"], r["cwe"]) for r in rows],
                         [("app/db.py", 10, 200, "CWE-79"), ("app/db.py", 50, 50, "CWE-89")])

    def test_both_arms_produce_identical_rows(self):
        mini = [finding("app/db.py", 50, "CWE-89", end=52), finding("app/views.py", 5, "CWE-79")]
        amr = realvuln.amr_findings([
            {"file": "app/views.py", "line_range": [5, 5], "cwe": "CWE-79", "title": "t"},
            {"file": "app/db.py", "line_range": [50, 52], "cwe": "CWE-89", "title": "t"},
        ])
        self.assertEqual(realvuln.normalize(mini, self.snapshot), realvuln.normalize(amr, self.snapshot))

    def test_a_non_array_submission_is_invalid(self):
        rows, invalid = realvuln.normalize({"findings": []}, self.snapshot)
        self.assertEqual((rows, len(invalid)), ([], 1))

    def test_truncated_submission_reports_a_parse_error(self):
        items, error = realvuln.parse_submission('[{"file": "app/db.py", "start_line": 5')
        self.assertEqual((items, error is not None), ([], True))

    def test_blank_submission_is_a_parse_error(self):
        self.assertEqual(realvuln.parse_submission("  \n"), ([], "empty submission"))

    def test_empty_array_is_a_clean_answer(self):
        self.assertEqual(realvuln.parse_submission("[]\n"), ([], None))


class ProtocolTest(unittest.TestCase):
    def test_fixed_protocol_adds_the_report_turn_and_frozen_keeps_its_settings(self):
        frozen, fixed = (type("Args", (), {"protocol": p})() for p in ("frozen", "fixed"))
        self.assertEqual(realvuln.amr_settings(frozen), ["--batch-size", "10", "--planner-turns", "12", "--map-turns",
                                                   "16", "--reduce-turns", "4"])
        self.assertIn("--map-wrap-up", realvuln.amr_settings(fixed))
        self.assertEqual(realvuln.amr_settings(fixed)[realvuln.amr_settings(fixed).index("--map-turns") + 1], "48")


@unittest.skipUnless(ROOT, "set REALVULN to a RealVuln checkout")
class ScoringTest(unittest.TestCase):
    def setUp(self):
        self.fixture = Fixture()
        self.addCleanup(self.fixture.temp.cleanup)

    def test_tolerance_boundaries(self):
        for line, hit in [(40, True), (39, False), (62, True), (63, False)]:
            card, _ = self.fixture.score([finding("app/db.py", line, "CWE-89")])
            self.assertEqual(card["tp"], int(hit), line)

    def test_two_findings_in_one_file_both_count(self):
        card, _ = self.fixture.score([finding("app/db.py", 50, "CWE-89"), finding("app/db.py", 120, "CWE-79")])
        self.assertEqual((card["tp"], card["fp"], card["fn"]), (2, 0, 0))

    def test_alternate_location_matches(self):
        card, _ = self.fixture.score([finding("app/views.py", 5, "CWE-79")])
        self.assertEqual(card["matched_labels"], ["v-2"])

    def test_wrong_cwe_is_a_false_positive_but_counts_for_location(self):
        card, _ = self.fixture.score([finding("app/db.py", 50, "CWE-79")])
        self.assertEqual((card["tp"], card["fp"]), (0, 1))
        self.assertEqual(card["location_recall"], 0.5)

    def test_duplicates_score_once(self):
        card, _ = self.fixture.score([finding("app/db.py", 50, "CWE-89"), finding("app/db.py", 50, "CWE-89")])
        self.assertEqual((card["tp"], card["fp"], card["findings_scored"]), (1, 0, 1))

    def test_trap_and_non_scoring_locations(self):
        card, _ = self.fixture.score([finding("app/views.py", 30, "CWE-22"), finding("app/views.py", 70, "CWE-918")])
        self.assertEqual((card["tp"], card["fp"], card["ns"], card["tn"]), (0, 1, 1, 0))

    def test_empty_answer_misses_every_label(self):
        card, _ = self.fixture.score([])
        self.assertEqual((card["tp"], card["fp"], card["fn"], card["tn"], card["recall"]), (0, 0, 2, 1, 0.0))

    def test_invalid_rows_are_not_scored(self):
        card, invalid = self.fixture.score([{"file": "app/db.py", "cwe": "CWE-89"}])
        self.assertEqual((card["tp"], card["findings_scored"], len(invalid)), (0, 0, 1))


class AttemptLogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "history.json"

    def test_an_attempt_left_started_becomes_interrupted(self):
        realvuln.AttemptLog(self.path, 3).start()

        log = realvuln.AttemptLog(self.path, 3)

        self.assertEqual([e["state"] for e in log.entries], ["interrupted"])

    def test_interrupted_attempts_count_against_the_allowance(self):
        realvuln.AttemptLog(self.path, 3).start()

        self.assertEqual(realvuln.AttemptLog(self.path, 3).remaining(), 2)

    def test_attempt_directories_without_entries_are_counted(self):
        log = realvuln.AttemptLog(self.path, 3, on_disk=[0, 1])

        self.assertEqual((log.remaining(), log.next_index()), (1, 2))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


USAGE = {"input": 1000, "cached_input": 0, "output": 100, "cache_creation": 0}


class AmrCostTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.model = "deepseek-ai/DeepSeek-V4.1-Flash-1017"

    def attempt(self, name, records, reported=None):
        art = self.root / name
        for record_name, record in records.items():
            write_json(art / f"{record_name}.json", record)
        if reported is not None:
            write_json(art / "budget.json", {"usage": {"tokens_reported": reported, "tokens_unverified": 0,
                                                       "requests_without_usage": 0, "requests": len(records),
                                                       "transient_retries": 0}})
        return art

    def test_a_record_copied_by_a_resume_is_not_charged_again(self):
        first = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE}}, reported=1100)
        second = self.attempt("attempt-1", {"shard-0000": {"execution_id": "a", "usage": USAGE,
                                                           "reused_from": str(first)}}, reported=0)

        cost = realvuln.amr_cost([first, second], self.model)

        self.assertEqual(cost["input_tokens"], 1000)

    def test_two_invocations_with_identical_usage_are_both_charged(self):
        art = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE},
                                         "shard-0001": {"execution_id": "b", "usage": USAGE}}, reported=2200)

        self.assertEqual(realvuln.amr_cost([art], self.model)["input_tokens"], 2000)

    def test_records_matching_the_provider_budget_are_complete(self):
        art = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE}}, reported=1100)

        self.assertEqual(realvuln.amr_cost([art], self.model, expected=1)["accounting"], "complete")

    def test_an_attempt_without_a_budget_is_a_lower_bound(self):
        art = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE}})

        self.assertEqual(realvuln.amr_cost([art], self.model, expected=1)["accounting"], "lower_bound")

    def test_unrecorded_provider_tokens_are_a_lower_bound(self):
        art = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE}}, reported=5000)

        self.assertEqual(realvuln.amr_cost([art], self.model, expected=1)["accounting"], "lower_bound")

    def test_requests_without_usage_are_a_lower_bound_even_when_tokens_match(self):
        art = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE}}, reported=1100)
        write_json(art / "budget.json", {"usage": {"tokens_reported": 1100, "tokens_unverified": 500,
                                                   "requests_without_usage": 1, "requests": 2,
                                                   "transient_retries": 0}})

        self.assertEqual(realvuln.amr_cost([art], self.model, expected=1)["accounting"], "lower_bound")

    def test_a_started_attempt_without_artifacts_is_a_lower_bound(self):
        art = self.attempt("attempt-0", {"shard-0000": {"execution_id": "a", "usage": USAGE}}, reported=1100)

        self.assertEqual(realvuln.amr_cost([art], self.model, expected=2)["accounting"], "lower_bound")


class MiniStatusTest(unittest.TestCase):
    def test_submitted_and_parsed_is_complete(self):
        self.assertEqual(realvuln.mini_status("Submitted", "submission", True), "complete")

    def test_submitted_but_unparseable_is_not_complete(self):
        self.assertEqual(realvuln.mini_status("Submitted", "submission", False), "submitted_unparseable")

    def test_stopped_with_a_saved_file_keeps_its_source(self):
        self.assertEqual(realvuln.mini_status("LimitsExceeded", "saved_file", True), "stopped_with_saved_findings")

    def test_transient_failure_is_infrastructure(self):
        self.assertEqual(realvuln.mini_status("APIConnectionError", None, True), "infrastructure_unresolved")


def curve_rows(*reps, accounting="complete"):
    labels = {1: ["a", "b"], 2: ["b", "c"], 3: ["d"]}
    return [{"repo": "r", "arm": "mini-swe-agent", "repetition": rep, "cost_usd": 0.5, "labels": 4,
             "matched_labels": labels[rep], "accounting": accounting} for rep in reps]


class SpendCurveTest(unittest.TestCase):
    def test_union_recall_and_cost_accumulate_in_repetition_order(self):
        points = realvuln.spend_curve(curve_rows(2, 1))["r"]["mini-swe-agent"]["points"]

        self.assertEqual([(p["cost_usd"], p["union_recall"]) for p in points], [(0.5, 0.5), (1.0, 0.75)])

    def test_the_curve_stops_before_a_missing_repetition(self):
        arm = realvuln.spend_curve(curve_rows(1, 3))["r"]["mini-swe-agent"]

        self.assertEqual((len(arm["points"]), arm["missing_repetition"]), (1, 2))

    def test_an_unmeasured_repetition_ends_the_curve(self):
        rows = curve_rows(1, 2, 3)
        rows[1]["measured"] = False

        arm = realvuln.spend_curve(rows)["r"]["mini-swe-agent"]

        self.assertEqual((len(arm["points"]), arm["missing_repetition"]), (1, 2))

    def test_an_unmeasured_last_repetition_is_named(self):
        rows = curve_rows(1, 2)
        rows[1]["measured"] = False

        self.assertEqual(realvuln.spend_curve(rows)["r"]["mini-swe-agent"]["missing_repetition"], 2)

    def test_an_arm_without_a_measured_repetition_is_kept(self):
        rows = curve_rows(1)
        rows[0]["measured"] = False

        self.assertEqual(realvuln.spend_curve(rows)["r"]["mini-swe-agent"],
                         {"points": [], "missing_repetition": 1})

    def test_incomplete_accounting_marks_the_cost_as_a_lower_bound(self):
        points = realvuln.spend_curve(curve_rows(1, accounting="lower_bound"))["r"]["mini-swe-agent"]["points"]

        self.assertTrue(points[0]["cost_is_lower_bound"])


class PlannedJobsTest(unittest.TestCase):
    def args(self, **overrides):
        fields = {"repos": ["a", "b"], "arms": ["mapreduce", "mini-swe-agent"], "repetitions": 2,
                  "mini_repetitions": None, "mini_repetitions_file": None, "seed": 7, **overrides}
        return type("Args", (), fields)()

    def test_per_repository_mini_counts_set_the_mini_replicates(self):
        with tempfile.TemporaryDirectory() as temp:
            counts = Path(temp) / "counts.json"
            counts.write_text(json.dumps({"a": 3, "b": 1}))
            jobs = realvuln.planned_jobs(self.args(mini_repetitions_file=counts))

        self.assertEqual(sorted(j for j in jobs if j[1] == "mini-swe-agent"),
                         [("a", "mini-swe-agent", 1), ("a", "mini-swe-agent", 2), ("a", "mini-swe-agent", 3),
                          ("b", "mini-swe-agent", 1)])

    def test_the_same_seed_gives_the_same_order(self):
        self.assertEqual(realvuln.planned_jobs(self.args()), realvuln.planned_jobs(self.args()))

    def test_a_planned_job_without_a_record_is_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            write_json(work / "campaign.json", [{"jobs": [["a", "mapreduce", 1], ["a", "mapreduce", 2]]}])
            write_json(work / "runs" / "mapreduce" / "a-1" / "record.json", {})

            self.assertEqual(realvuln.missing_jobs(work), [("a", "mapreduce", 2)])


class MiniCostTest(unittest.TestCase):
    def test_a_started_attempt_without_a_trajectory_is_a_lower_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            usage = realvuln.mini_cost(Path(temp), "deepseek-ai/DeepSeek-V4.1-Flash-1017", [{"index": 0}])

        self.assertEqual(usage["accounting"], "lower_bound")


class ReplicateLockTest(unittest.TestCase):
    def test_a_second_controller_cannot_take_a_held_replicate(self):
        with tempfile.TemporaryDirectory() as temp, realvuln.replicate_lock(Path(temp)):
            with self.assertRaises(RuntimeError), realvuln.replicate_lock(Path(temp)):
                pass


FAKE_AGENT = """#!/usr/bin/env python3
import json, os, pathlib, sys
art = pathlib.Path(sys.argv[sys.argv.index("--artifacts") + 1])
if "--planner-model" in sys.argv and "--plan" in sys.argv:
    sys.exit("the planner model cannot be used with a saved plan")
art.mkdir()
(art / "argv.json").write_text(json.dumps(sys.argv))
if "--task-file" in sys.argv:
    (art / "plan.json").write_text("{}")
(art / "config.json").write_text("{}")
(art / "report.json").write_text(json.dumps({"execution": {"status": "incomplete"}, "findings": []}))
if "--single-agent" in sys.argv:
    (art / "single-agent.json").write_text(json.dumps({"outcome": os.environ.get("FAKE_OUTCOME", "turn_limit")}))
"""


class FakeAgentCase(unittest.TestCase):
    """A run directory and arguments that point the runner at a fake agent binary."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        agent = root / "agent"
        agent.write_text(FAKE_AGENT)
        agent.chmod(0o755)
        self.out = root / "run"
        self.out.mkdir()
        environment = mock.patch.dict(os.environ, {"FAKE_KEY": "unused"})
        environment.start()
        self.addCleanup(environment.stop)
        self.args = type("Args", (), {
            "agent": agent, "api_base_url": "http://localhost", "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
            "output_tokens": 16, "map_concurrency": 1, "retries": 2, "api_key_env": "FAKE_KEY",
            "single_turns": 4, "agent_sha256": "x", "work": root, "scan_settings": [],
            "protocol": "frozen"})()


class RunAmrTest(FakeAgentCase):

    def test_an_unfinished_scan_uses_exactly_its_allowance(self):
        record = realvuln.run_amr(self.args, root_snapshot(self.temp.name), self.out)

        self.assertEqual(len(record["attempts"]), 3)

    def test_the_planner_model_goes_only_to_the_attempt_that_plans(self):
        self.args.planner_model = "moonshotai/Kimi-K3.1-Pro"

        record = realvuln.run_amr(self.args, root_snapshot(self.temp.name), self.out)

        commands = [json.loads((self.out / f"attempt-{index}" / "argv.json").read_text()) for index in range(3)]
        self.assertEqual(["--planner-model" in command for command in commands], [True, False, False])
        self.assertEqual(["--plan" in command for command in commands], [False, True, True])
        self.assertEqual([entry["status"] for entry in record["attempts"]], ["incomplete"] * 3)
        self.assertEqual(record["usage"]["planner_model"], "moonshotai/Kimi-K3.1-Pro")

    def test_a_restart_does_not_grant_extra_attempts(self):
        realvuln.AttemptLog(self.out / "history.json", 3).start()

        record = realvuln.run_amr(self.args, root_snapshot(self.temp.name), self.out)

        self.assertEqual([e["state"] for e in record["attempts"]], ["interrupted", "finished", "finished"])

    def test_an_interrupted_attempt_with_a_terminal_report_is_not_run_again(self):
        art = self.out / "attempt-0"
        write_json(art / "report.json", {"execution": {"status": "complete"}, "findings": []})
        realvuln.AttemptLog(self.out / "history.json", 3).start()

        record = realvuln.run_amr(self.args, root_snapshot(self.temp.name), self.out)

        self.assertEqual((len(record["attempts"]), record["status"]), (1, "complete"))

    def test_single_agent_keeps_a_model_outcome_without_another_attempt(self):
        record = realvuln.run_single(self.args, root_snapshot(self.temp.name), self.out)

        self.assertEqual((len(record["attempts"]), record["outcome"]), (1, "turn_limit"))

    def test_single_agent_retries_an_infrastructure_outcome(self):
        with mock.patch.dict(os.environ, {"FAKE_OUTCOME": "provider_error"}):
            record = realvuln.run_single(self.args, root_snapshot(self.temp.name), self.out)

        self.assertEqual(len(record["attempts"]), 3)

    def test_a_restart_after_a_settled_single_agent_attempt_runs_nothing(self):
        realvuln.run_single(self.args, root_snapshot(self.temp.name), self.out)

        record = realvuln.run_single(self.args, root_snapshot(self.temp.name), self.out)

        self.assertEqual(len(record["attempts"]), 1)


class RunReplayTest(FakeAgentCase):
    def original(self):
        original_dir = Path(self.temp.name) / "original"
        final = original_dir / "attempt-0"
        write_json(final / "map-findings.json", [])
        write_json(final / "config.json", {"plan_only": False})
        write_json(final / "report.json", {"execution": {"status": "complete"}, "findings": []})
        write_json(final / "plan.json", {})
        write_json(final / "shard-0000.json", {"execution_id": "m", "usage": USAGE})
        write_json(final / "reduce-0000.json", {"execution_id": "r", "usage": USAGE})
        write_json(final / "budget.json", {"usage": {"tokens_reported": 2200, "tokens_unverified": 0,
                                                     "requests_without_usage": 0, "requests": 2,
                                                     "transient_retries": 0}})
        cost = realvuln.amr_cost([final], self.args.model)["cost_usd"]
        return original_dir, {"repo": "r", "repetition": 1, "model": self.args.model, "snapshot_commit": "c",
                              "map_findings": [], "artifacts": str(final), "seconds": 60, "attempts": [{}],
                              "usage": {"accounting": "complete", "cost_usd": cost}}

    def replay(self):
        original_dir, original = self.original()
        bench = mock.Mock()
        with mock.patch.object(realvuln, "prepare", return_value=root_snapshot(self.temp.name)):
            return realvuln.run_replay(self.args, bench, original, original_dir, self.out)

    def test_the_replay_runs_reduce_with_the_finished_scan_as_input(self):
        record = self.replay()

        self.assertEqual((record["replay_disposition"], len(record["attempts"])), ("replayed", 1))

    def test_the_replay_cost_leaves_out_the_original_reduce(self):
        record = self.replay()

        self.assertEqual(record["usage"]["map_and_planner"]["input_tokens"], USAGE["input"])

    def test_a_verified_parent_keeps_complete_accounting(self):
        self.assertTrue(self.replay()["usage"]["parent_verified"])

    def test_a_lost_parent_record_makes_the_cost_a_lower_bound(self):
        original_dir, original = self.original()
        (original_dir / "attempt-0" / "shard-0000.json").unlink()
        with mock.patch.object(realvuln, "prepare", return_value=root_snapshot(self.temp.name)):
            record = realvuln.run_replay(self.args, mock.Mock(), original, original_dir, self.out)

        self.assertEqual(record["usage"]["accounting"], "lower_bound")

    def test_a_parent_whose_planner_failed_keeps_its_result(self):
        original_dir, original = self.original()
        final = original_dir / "attempt-0"
        for name in ("plan.json", "report.json"):
            (final / name).unlink()
        write_json(final / "failure.json", {"status": "failed"})
        original["status"] = "plan_failed"
        with mock.patch.object(realvuln, "prepare", return_value=root_snapshot(self.temp.name)):
            record = realvuln.run_replay(self.args, mock.Mock(), original, original_dir, self.out)

        self.assertEqual((record["replay_disposition"], record["status"]), ("parent_without_map", "plan_failed"))

    def test_a_parent_missing_its_plan_is_unavailable(self):
        original_dir, original = self.original()
        (original_dir / "attempt-0" / "plan.json").unlink()
        with mock.patch.object(realvuln, "prepare", return_value=root_snapshot(self.temp.name)):
            record = realvuln.run_replay(self.args, mock.Mock(), original, original_dir, self.out)

        self.assertEqual(record["replay_disposition"], "missing_evidence")

    def test_missing_parent_artifacts_are_reported_unavailable(self):
        original_dir, original = self.original()
        original["artifacts"] = str(original_dir / "gone")
        with mock.patch.object(realvuln, "prepare", return_value=root_snapshot(self.temp.name)):
            record = realvuln.run_replay(self.args, mock.Mock(), original, original_dir, self.out)

        self.assertEqual((record["replay_disposition"], record["status"]), ("missing_evidence", "replay_unavailable"))


EXTERNAL_AGENT = """#!/usr/bin/env python3
import json, os, pathlib, sys
art = pathlib.Path(sys.argv[sys.argv.index("--artifacts") + 1])
art.mkdir()
(art / "argv.json").write_text(json.dumps(sys.argv[1:]))
(art / "env.json").write_text(json.dumps(sorted(k for k in os.environ if k.endswith("_KEY"))))
(art / "config.json").write_text("{}")
(art / "harness.json").write_text(json.dumps({"worker": {"kind": "external"}}))
(art / "report.json").write_text(json.dumps({"execution": {"status": "complete"}, "findings": []}))
outcome = os.environ.get("FAKE_OUTCOME", "accepted")
usage = {"input": 100, "output": 10, "cached_input": 0, "cache_creation": 0}
names = ["board-agent-1", "board-agent-2"] if "--board-agents" in sys.argv else ["single-agent"]
for n, name in enumerate(names):
    (art / f"{name}.json").write_text(json.dumps({"outcome": outcome if n == 0 else "accepted",
                                                  "execution_id": f"{art.name}-{n}", "usage": usage}))
(art / "budget.json").write_text(json.dumps({"usage": {"tokens_reported": 110 * len(names), "tokens_unverified": 0,
                                                       "requests_without_usage": 0, "requests": len(names),
                                                       "transient_retries": 0}}))
transcripts = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--worker-arg=") and
                    "/transcripts-" in a), None)
if transcripts and os.environ.get("FAKE_CLAUDE_COST"):
    pathlib.Path(transcripts).mkdir()
    (pathlib.Path(transcripts) / "cc-single-1.jsonl").write_text(
        '{"type": "system"}\\nnot json\\n' + json.dumps({"type": "result", "total_cost_usd": 0.25}) + "\\n")
"""


class ExternalCase(FakeAgentCase):
    def setUp(self):
        super().setUp()
        self.args.agent.write_text(EXTERNAL_AGENT)
        for name, value in {"cc_model": "claude-haiku-5-5", "claude_key_env": "FAKE_CLAUDE_KEY",
                            "delm_key_env": "FAKE_DELM_KEY", "arm_worker_args": {}, "image": "sha256:img",
                            "model_registry": Path("/registry.json"), "output_tokens": 65536}.items():
            setattr(self.args, name, value)
        environment = mock.patch.dict(os.environ, {"FAKE_CLAUDE_KEY": "c", "FAKE_DELM_KEY": "d",
                                                   "SAIL_API_KEY": "s", "ANTHROPIC_API_KEY": "a"})
        environment.start()
        self.addCleanup(environment.stop)

    def run_arm(self, arm, **env):
        with mock.patch.dict(os.environ, env):
            return realvuln.run_external(self.args, root_snapshot(self.temp.name), self.out, arm)

    def argv(self, index=0):
        return json.loads((self.out / f"attempt-{index}" / "argv.json").read_text())


class ExternalArmTest(ExternalCase):
    def test_qwen_runs_the_built_in_preset_on_the_sail_endpoint(self):
        flags = realvuln.external_flags(self.args, "qwen-single", Path("/t"))

        self.assertEqual(flags[:3], ["--single-agent", "--harness", "qwen"])
        self.assertIn("--worker-arg=--base-url", flags)
        self.assertEqual(flags[flags.index("--worker-arg=--base-url") + 1], "--worker-arg=http://localhost")

    def test_pi_and_prime_run_through_the_worker_command_with_their_preset(self):
        for arm, preset in (("pi-single", "pi"), ("prime-single", "prime")):
            self.args.arm_worker_args = {arm: ["--binary", "/bin/" + preset]}
            flags = realvuln.external_flags(self.args, arm, Path("/t"))

            self.assertIn("--worker-command", flags)
            self.assertEqual(flags[flags.index("--worker-arg=--preset") + 1], f"--worker-arg={preset}")
            self.assertEqual(flags[flags.index("--worker-arg=--binary") + 1], f"--worker-arg=/bin/{preset}")
            self.assertNotIn("--harness", flags)

    def test_claude_code_asks_for_high_effort_and_gets_no_sail_endpoint(self):
        flags = realvuln.external_flags(self.args, "cc-haiku-single", Path("/t"))

        self.assertEqual(flags[flags.index("--worker-arg=--effort") + 1], "--worker-arg=high")
        self.assertNotIn("--worker-arg=--base-url", flags)

    def test_delm_runs_two_board_agents_on_mini_swe_agent_with_the_output_cap(self):
        flags = realvuln.external_flags(self.args, "delm", Path("/t"))

        self.assertEqual(flags[:5], ["--board-agents", "2", "--harness", "mini-swe-agent", "--harnesses-dir"])
        kwargs = json.loads(flags[flags.index("--worker-arg=--model-kwargs") + 1].split("=", 1)[1])
        self.assertEqual(kwargs, {"api_base": "http://localhost", "max_tokens": 65536})
        self.assertEqual(flags[flags.index("--worker-arg=--image") + 1], "--worker-arg=sha256:img")

    def test_each_arm_sees_only_its_own_key(self):
        claude, delm, qwen = (realvuln.arm_env(self.args, arm) for arm in ("cc-haiku-single", "delm", "qwen-single"))

        self.assertEqual((claude["ANTHROPIC_API_KEY"], claude["AGENT_CODE_API_KEY"]), ("c", "c"))
        self.assertFalse({"SAIL_API_KEY", "OPENAI_API_KEY", "FAKE_KEY", "FAKE_DELM_KEY"} & set(claude))
        self.assertEqual((delm["OPENAI_API_KEY"], delm["SAIL_API_KEY"]), ("d", "d"))
        self.assertNotIn("ANTHROPIC_API_KEY", delm)
        self.assertEqual((qwen["SAIL_API_KEY"], qwen["AGENT_CODE_API_KEY"]), ("unused", "unused"))

    def test_a_sail_arm_is_priced_from_its_reported_tokens(self):
        record = self.run_arm("qwen-single")

        self.assertEqual((record["usage"]["accounting"], record["outcome"]), ("complete", "accepted"))
        self.assertAlmostEqual(record["usage"]["cost_usd"], 100 * 0.07e-6 + 10 * 0.22e-6, places=6)
        self.assertEqual(record["harness"], {"worker": {"kind": "external"}})
        self.assertEqual(self.argv()[self.argv().index("--map-turns") + 1], "4")

    def test_an_infrastructure_outcome_is_attempted_again_and_a_model_outcome_is_not(self):
        self.assertEqual(len(self.run_arm("pi-single", FAKE_OUTCOME="provider_error")["attempts"]), 3)
        for path in self.out.iterdir():
            realvuln.shutil.rmtree(path) if path.is_dir() else path.unlink()
        self.assertEqual(len(self.run_arm("pi-single", FAKE_OUTCOME="turn_limit")["attempts"]), 1)

    def test_a_board_with_one_answering_agent_is_settled(self):
        record = self.run_arm("delm", FAKE_OUTCOME="provider_error")

        self.assertEqual((len(record["attempts"]), record["board_outcomes"]), (1, ["provider_error", "accepted"]))
        self.assertEqual(record["usage"]["accounting"], "complete")

    def test_claude_code_is_priced_from_its_own_reported_cost(self):
        record = self.run_arm("cc-haiku-single", FAKE_CLAUDE_COST="1")

        self.assertEqual((record["usage"]["cost_usd"], record["usage"]["cost_source"]),
                         (0.25, "claude_code_total_cost_usd"))
        self.assertEqual(record["usage"]["accounting"], "complete")
        self.assertEqual(self.argv()[self.argv().index("--model") + 1], "claude-haiku-5-5")
        self.assertNotIn("SAIL_API_KEY", json.loads((self.out / "attempt-0" / "env.json").read_text()))

    def test_claude_code_without_a_reported_cost_is_a_lower_bound(self):
        self.assertEqual(self.run_arm("cc-haiku-single")["usage"]["accounting"], "lower_bound")


class PoolSizeTest(unittest.TestCase):
    def test_runs_reach_three_baselines_at_the_mean_cost_within_one_and_twenty(self):
        sizes = realvuln.pool_sizes({"a": 0.30, "b": 1.0, "c": 0.001}, {"qwen-single": 0.09, "delm": 0.04})

        self.assertEqual(sizes["qwen-single"], {"a": 10, "b": 20, "c": 1})
        self.assertEqual(sizes["delm"], {"a": 20, "b": 20, "c": 1})

    def test_a_repository_without_a_baseline_is_refused(self):
        with self.assertRaises(SystemExit):
            realvuln.pool_sizes({"a": 0.3}, {"qwen-single": 0.1}, ["a", "b"])

    def test_the_baseline_cost_is_the_mean_over_replicates_failed_ones_included(self):
        with tempfile.TemporaryDirectory() as temp:
            for rep, cost, status in ((1, 0.2, "complete"), (2, 0.4, "plan_failed")):
                write_json(Path(temp) / "runs" / "mapreduce" / f"a-{rep}" / "record.json",
                           {"repo": "a", "status": status, "usage": {"cost_usd": cost}})

            self.assertAlmostEqual(realvuln.baseline_costs(temp)["a"], 0.3)

    def test_the_repetitions_file_sets_counts_per_arm_and_repository(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "reps.json"
            write_json(path, {"qwen-single": {"a": 7}})
            args = type("Args", (), {"repetitions_file": path, "repetitions": 3, "mini_repetitions_file": None,
                                     "mini_repetitions": None})()

            self.assertEqual(realvuln.repetitions(args, "a", "qwen-single"), 7)
            self.assertEqual(realvuln.repetitions(args, "a", "mapreduce"), 3)
            with self.assertRaises(SystemExit):
                realvuln.repetitions(args, "b", "qwen-single")


ESCALATE_AGENT = """#!/usr/bin/env python3
import json, os, pathlib, sys
argv = sys.argv[1:]
art = pathlib.Path(argv[argv.index("--artifacts") + 1])
source = pathlib.Path(argv[argv.index("--resume-from") + 1])
art.mkdir()
(art / "argv.json").write_text(json.dumps(argv))
for name in ("config.json", "plan.json", "shards.json"):
    (art / name).write_text((source / name).read_text())
(art / "shard-0000.json").write_text(json.dumps({**json.loads((source / "shard-0000.json").read_text()),
                                                 "reused_from": str(source)}))
statuses = os.environ.get("FAKE_STATUSES", "complete").split(",")
attempt = int(art.name.split("-")[1])
usage = {"input": 1000, "output": 100, "cached_input": 0, "cache_creation": 0}
for name in ("shard-0001", "reduce-0000"):
    (art / f"{name}.json").write_text(json.dumps({"execution_id": f"{art.name}-{name}", "usage": usage,
                                                   "status": "complete", "response": json.dumps(
        {"accepted": ["f-0000"], "rejections": {"f-0001": "duplicate of f-0000", "f-0002": "weak"}})}))
(art / "budget.json").write_text(json.dumps({"usage": {"tokens_reported": 2200, "tokens_unverified": 0,
                                                       "requests_without_usage": 0, "requests": 2,
                                                       "transient_retries": 0}}))
(art / "escalation.json").write_text(json.dumps({
    "selected_files": [{"stage2_findings_count": 2}], "dispatched_shards": 1, "reused_shards": 0,
    "failed_shards": int(statuses[attempt] != "complete"), "failures": []}))
(art / "map-findings.json").write_text(json.dumps([{"file": "a.py", "line_range": [1, 2], "cwe": "CWE-89"}]))
(art / "report.json").write_text(json.dumps({"execution": {"status": statuses[attempt]}, "findings": []}))
"""


class RunEscalationTest(FakeAgentCase):
    def setUp(self):
        super().setUp()
        self.args.agent.write_text(ESCALATE_AGENT)
        self.args.scan_settings = ["--map-turns", "48"]
        self.args.agent_sha256 = "x"
        self.args.harness_commit, self.args.harness_dirty = "c", False

    def original(self):
        original_dir = Path(self.temp.name) / "original"
        final = original_dir / "attempt-0"
        write_json(final / "config.json", {})
        write_json(final / "plan.json", {})
        write_json(final / "shards.json", [{"id": "shard-0000"}])
        write_json(final / "shard-0000.json", {"execution_id": "m", "usage": USAGE, "status": "complete"})
        write_json(final / "budget.json", {"usage": {"tokens_reported": 1100, "tokens_unverified": 0,
                                                     "requests_without_usage": 0, "requests": 1,
                                                     "transient_retries": 0}})
        cost = realvuln.amr_cost([final], self.args.model)["cost_usd"]
        return original_dir, {"repo": "r", "repetition": 1, "model": self.args.model, "snapshot_commit": "c",
                              "artifacts": str(final), "seconds": 60, "attempts": [{}], "status": "complete",
                              "findings": [], "map_findings": [], "usage": {"accounting": "complete",
                                                                            "cost_usd": cost}}

    def escalate(self, original_dir=None, original=None, **env):
        if original is None:
            original_dir, original = self.original()
        with mock.patch.dict(os.environ, env):
            return realvuln.run_escalation(self.args, original, original_dir, self.out,
                                           root_snapshot(self.temp.name))

    def argv(self, index):
        return json.loads((self.out / f"attempt-{index}" / "argv.json").read_text())

    def test_the_first_attempt_resumes_the_parent_with_stage_two_and_a_dedup_only_reduce(self):
        record = self.escalate()
        argv = self.argv(0)

        self.assertEqual((record["escalation_disposition"], record["status"], len(record["attempts"])),
                         ("escalated", "complete", 1))
        self.assertEqual(argv[argv.index("--resume-from") + 1], str(Path(self.temp.name) / "original" / "attempt-0"))
        self.assertEqual(argv[-3:], ["--escalate-top", "16", "--reduce-dedup-only"])
        self.assertIn("--map-turns", argv)

    def test_cost_is_the_parent_plus_only_the_new_calls(self):
        record = self.escalate()
        usage = record["usage"]

        self.assertEqual((usage["accounting"], usage["parent_verified"]), ("complete", True))
        self.assertEqual(usage["increment"]["input_tokens"], 2000)
        self.assertAlmostEqual(usage["cost_usd"], usage["parent"]["cost_usd"] + usage["increment"]["cost_usd"])
        self.assertEqual(record["first_pass_shards_run"], 0)

    def test_an_incomplete_attempt_is_resumed_from_its_own_report(self):
        record = self.escalate(FAKE_STATUSES="incomplete,complete")

        self.assertEqual((len(record["attempts"]), record["status"]), (2, "complete"))
        self.assertEqual(self.argv(1)[self.argv(1).index("--resume-from") + 1], str(self.out / "attempt-0"))
        self.assertEqual(record["usage"]["increment"]["input_tokens"], 4000)

    def test_the_record_keeps_map_findings_escalation_and_rejections(self):
        record = self.escalate()

        self.assertEqual(record["map_findings"], [{"file": "a.py", "start_line": 1, "end_line": 2, "cwe": "CWE-89",
                                                   "title": None}])
        self.assertEqual((record["shards"], record["shards_complete"]), (1, 1))
        self.assertEqual(record["escalation"]["stage2_findings"], 2)
        self.assertEqual(record["reduce_rejections"],
                         {"rejected": 2, "named_kept_duplicate": 1, "kept_by_dedup_rule": 1})

    def test_a_parent_whose_planner_failed_keeps_its_result_and_cost(self):
        original_dir, original = self.original()
        final = original_dir / "attempt-0"
        (final / "plan.json").unlink()
        write_json(final / "failure.json", {"status": "failed"})
        original["status"] = "plan_failed"

        record = self.escalate(original_dir, original)

        self.assertEqual((record["escalation_disposition"], record["status"]), ("parent_without_map", "plan_failed"))
        self.assertEqual(record["usage"]["cost_usd"], original["usage"]["cost_usd"])
        self.assertTrue(realvuln.is_measured(record))

    def test_missing_parent_artifacts_are_reported_unavailable(self):
        original_dir, original = self.original()
        original["artifacts"] = str(original_dir / "gone")

        record = self.escalate(original_dir, original)

        self.assertEqual(record["escalation_disposition"], "missing_evidence")
        self.assertFalse(realvuln.is_measured(record))


class DuplicateRuleTest(unittest.TestCase):
    def test_a_rejection_counts_only_when_it_names_another_accepted_finding(self):
        accepted = {"a"}
        self.assertTrue(realvuln.names_kept_duplicate("Duplicate of `a`.", "b", accepted))
        self.assertTrue(realvuln.names_kept_duplicate('Duplicate of "a"; reported twice', "c", accepted))
        self.assertFalse(realvuln.names_kept_duplicate("duplicate of c", "b", accepted))
        self.assertFalse(realvuln.names_kept_duplicate("duplicate of a", "a", accepted))
        self.assertFalse(realvuln.names_kept_duplicate("insufficient evidence", "b", accepted))
        self.assertFalse(realvuln.names_kept_duplicate("duplicate of", "b", accepted))

    def test_a_decision_is_read_from_text_around_its_json(self):
        self.assertEqual(realvuln.json_object('Here:\n```json\n{"accepted": []}\n```'), {"accepted": []})
        self.assertIsNone(realvuln.json_object("no json"))


def root_snapshot(base):
    snapshot = Path(base) / "snapshot"
    snapshot.mkdir(exist_ok=True)
    return snapshot


if __name__ == "__main__":
    unittest.main()
