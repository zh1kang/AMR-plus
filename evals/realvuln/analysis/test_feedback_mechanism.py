"""Offline checks of feedback_mechanism.py, with a stand-in for the RealVuln scorer.

Run: python3 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py' (from the repository root)
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import common as C  # noqa: E402
import feedback_mechanism as F  # noqa: E402
import realvuln as RV  # noqa: E402

LABELS = ["L1", "L2", "L3", "L4"]
USAGE = {"input_tokens": 1_000_000, "cached_input_tokens": 0, "output_tokens": 0, "accounting": "complete"}
CHECKS = {"candidates_equal_saved": True, "tokens_outside_reduce": 0, "untraced_findings": 0}


def score(repo, rows):
    """A stand-in scorer: the title of a finding names the label it matches; any other title is unmatched."""
    matched = sorted({row["title"] for row in rows if row["title"] in LABELS})
    card = {**C.card(len(matched), sum(row["title"] not in LABELS for row in rows), len(LABELS)), "matched": matched}
    return {"anchored": card, "scorer": dict(card)}, list(LABELS)


def rows_of(titles):
    return [{"file": "app.py", "start_line": 10 * index, "end_line": 10 * index, "cwe": "CWE-89", "title": title}
            for index, title in enumerate(titles, 1)]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def repeat(work, arm, repo, rep, titles, **fields):
    out = Path(work) / "runs" / arm / f"{repo}-{rep}"
    write(out / "record.json", {"repo": repo, "repetition": rep, "arm": arm, "status": "complete", "attempts": [{}],
                                "usage": USAGE, "checks": CHECKS, **fields})
    write(out / "results.json", RV.semgrep(rows_of(titles), arm))


class StatisticsTest(unittest.TestCase):
    def test_paired_gives_the_second_minus_the_first_over_shared_repositories(self):
        result = F.paired({"a": 0.2, "b": 0.4, "c": 0.9}, {"a": 0.3, "b": 0.4})

        self.assertEqual(result["repositories"], 2)
        self.assertAlmostEqual(result["difference"], 0.05)
        self.assertEqual(result["won_tied_lost"], [1, 1, 0])
        self.assertLessEqual(result["interval"][0], result["difference"])
        self.assertGreaterEqual(result["interval"][1], result["difference"])

    def test_the_detectable_difference_follows_the_spread_of_the_paired_differences(self):
        result = F.detectable({"repositories": 16, "sd_of_differences": 0.04})

        self.assertAlmostEqual(result["standard_error"], 0.01)
        self.assertAlmostEqual(result["difference_at_80_percent_power"], 0.029976)
        self.assertAlmostEqual(result["half_width_of_95_percent_t_interval"], 0.021314)

    def test_costs_are_given_at_the_recorded_and_the_billed_prices(self):
        recorded, at_billed = F.billed({"input_tokens": 1_000_000, "cached_input_tokens": 1_000_000,
                                        "output_tokens": 1_000_000, "planner_input_tokens": 1_000_000})

        self.assertAlmostEqual(recorded, 2 * 0.07 + 0.005 + 0.22)
        self.assertAlmostEqual(at_billed, 2 * 0.09 + 0.006 + 0.30)

    def test_the_statement_class_follows_the_fixed_rule(self):
        self.assertEqual(F.wording(0.004, 0.016, [0.005, 0.03]), "gain_repeatable")
        self.assertEqual(F.wording(0.008, 0.016, [0.005, 0.03]), "gain_repeatable")
        self.assertEqual(F.wording(0.004, 0.016, [-0.001, 0.03]), "spread_approaches_gain")
        self.assertEqual(F.wording(0.012, 0.016, [0.005, 0.03]), "spread_approaches_gain")
        self.assertEqual(F.wording(0.02, 0.016, [0.005, 0.03]), "spread_exceeds_gain")
        self.assertEqual(F.wording(0.001, -0.002, [-0.01, 0.01]), "spread_exceeds_gain")

    def test_the_ledger_statement_follows_the_interval(self):
        self.assertEqual(F.ledger_statement([0.001, 0.02]), "ledger_information_improves_the_round")
        self.assertEqual(F.ledger_statement([-0.01, 0.02]), "no_effect_detected")
        self.assertEqual(F.ledger_statement([-0.02, -0.001]), "ledger_information_lowers_the_round")


class RowsTest(unittest.TestCase):
    def test_every_attempt_of_every_run_folder_is_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "L-1"
            write(work / "runs" / "arm" / "r-1" / "record.json", {})
            write(work / "runs" / "arm" / "r-1" / "history.json", [
                {"index": 0, "state": "interrupted", "status": "no_report", "causes": []},
                {"index": 1, "state": "finished", "status": "complete", "causes": [], "exit": 2, "seconds": 9}])
            write(work / "runs" / "arm" / "q-1" / "history.json", [{"index": 0, "state": "started"}])
            write(work / "runs" / "arm" / ".lock", "")

            rows = F.attempt_rows([work])

        self.assertEqual([(row["run"], row["attempt"], row["state"], row["run_has_a_record"]) for row in rows],
                         [("q-1", 0, "started", False), ("r-1", 0, "interrupted", True),
                          ("r-1", 1, "finished", True)])
        self.assertEqual(rows[2]["seconds"], 9)

    def test_a_flat_row_has_the_scores_without_the_label_lists(self):
        card = {**C.card(1, 2, 4), "matched": ["L1"]}
        row = F.flat({"repo": "r", "scores": {"anchored": card, "scorer": card, "labels": LABELS},
                      "checks": {"untraced_findings": 0}, "new_labels": {"anchored": ["L2"], "scorer": []},
                      "budget": {"planner": {"turns": 3}}})

        self.assertEqual(row["scores_anchored_recall"], 0.25)
        self.assertEqual(row["scores_scorer_fp"], 2)
        self.assertEqual((row["new_labels_anchored"], row["new_labels_scorer"]), (1, 0))
        self.assertEqual((row["checks_untraced_findings"], row["budget_planner_turns"]), (0, 3))
        self.assertNotIn("matched", json.dumps(row))


class RepositoryFileTest(unittest.TestCase):
    def test_a_relative_read_path_is_taken_from_the_scan_root(self):
        self.assertEqual(F.repository_file("src/a.py", "/data/repo"), "src/a.py")
        self.assertEqual(F.repository_file("/data/repo/src/a.py", "/data/repo"), "src/a.py")

    def test_a_path_that_leaves_the_scan_root_has_no_repository_name(self):
        self.assertIsNone(F.repository_file("/data/repo-copy/a.py", "/data/repo"))
        self.assertIsNone(F.repository_file("../other/a.py", "/data/repo"))

    def test_a_file_read_by_a_relative_and_an_absolute_path_is_one_file(self):
        records = [{"usage": {"input": 0, "cached_input": 0, "output": 0},
                    "reads": [{"path": "a.py"}, {"path": "/data/repo/a.py"}, {"path": "/etc/passwd"}]}]

        usage = F.role_usage(records, Path("/data/repo"))

        self.assertEqual((usage["files_read"], usage["files_read_outside_the_snapshot"]), (1, 1))


class ReduceRepeatsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.first, self.second = tmp / "first", tmp / "second"
        self.saved_first, self.saved_second = tmp / "saved-first", tmp / "saved-second"
        # Repository r: L1 in every repeat of both, L2 in one repeat of the first and in every repeat of the second.
        repeat(self.first, "reduce-a", "r", 1, ["L1", "L2", "x"])
        repeat(self.first, "reduce-a", "r", 2, ["L1", "x"])
        repeat(self.second, "reduce-b", "r", 1, ["L1", "L2", "L3"])
        repeat(self.second, "reduce-b", "r", 2, ["L1", "L2"])
        # Repository q: the same report in every repeat.
        for work, arm in ((self.first, "reduce-a"), (self.second, "reduce-b")):
            for rep in (1, 2):
                repeat(work, arm, "q", rep, ["L1"])
        repeat(self.saved_first, "a", "r", 1, ["L1", "L2"])
        repeat(self.saved_first, "a", "q", 1, ["L1"])
        repeat(self.saved_second, "b", "r", 1, ["L1", "L2", "L3"])
        repeat(self.saved_second, "b", "q", 1, ["L1"])

    def report(self):
        return F.reduce_repeats(score, self.first, self.second, self.saved_first, self.saved_second)

    def test_the_mean_of_each_repeat_and_its_spread_are_over_repositories(self):
        report = self.report()

        first = report["conditions"]["first"]
        self.assertEqual(first["by_repetition"]["anchored"]["recall"], {1: (0.5 + 0.25) / 2, 2: 0.25})
        self.assertAlmostEqual(first["spread_of_the_mean"]["anchored"]["recall"]["mean"], 0.3125)
        self.assertAlmostEqual(first["spread_of_the_mean"]["anchored"]["recall"]["max"], 0.375)
        self.assertAlmostEqual(first["per_repository"]["r"]["range"], 0.25)
        self.assertEqual(first["per_repository"]["q"]["sd"], 0.0)
        self.assertEqual(first["by_repetition"]["anchored"]["fp"], {1: 0.5, 2: 0.5})

    def test_the_gain_averages_the_repeats_inside_each_repository_first(self):
        gain = self.report()["gain"]["anchored"]["recall"]

        self.assertAlmostEqual(gain["per_repository"]["r"], 0.625 - 0.375)
        self.assertAlmostEqual(gain["per_repository"]["q"], 0.0)
        self.assertAlmostEqual(gain["difference"], 0.125)
        self.assertEqual(gain["won_tied_lost"], [1, 1, 0])

    def test_the_saved_single_runs_are_placed_among_the_repeats(self):
        saved = self.report()["saved_single_runs"]

        self.assertAlmostEqual(saved["first"]["recall"], 0.375)
        self.assertEqual((saved["first"]["repeats_below"], saved["first"]["repeats_above"]), (1, 0))
        self.assertTrue(saved["first"]["inside_the_range_of_the_repeats"])
        self.assertAlmostEqual(saved["gain"], 0.125)
        # Pairs of one repeat of each condition: 0.5-0.375, 0.5-0.25, 0.375-0.375, 0.375-0.25.
        self.assertEqual(saved["single_repeat_pairs_with_a_gain_at_or_above_the_saved_gain"], 3)

    def test_labels_are_stable_unstable_or_never_matched(self):
        labels = self.report()["labels"]

        self.assertEqual(labels["per_repository"]["r"]["first"], {"stable": 1, "unstable": 1, "never": 2})
        self.assertEqual(labels["per_repository"]["r"]["second"], {"stable": 2, "unstable": 1, "never": 1})
        self.assertEqual(labels["unstable"]["first"]["r"], {"L2": 1})
        self.assertEqual(labels["unstable"]["second"]["r"], {"L3": 1})
        self.assertEqual(labels["totals"]["first"], {"stable": 2, "unstable": 1, "never": 5})
        self.assertEqual(labels["cross"], {"never -> never": 4, "never -> unstable": 1, "stable -> stable": 2,
                                           "unstable -> stable": 1})

    def test_a_repeat_that_fails_a_check_is_excluded_and_listed(self):
        repeat(self.first, "reduce-a", "r", 3, ["L1", "L2", "L3", "L4"],
               checks={**CHECKS, "candidates_equal_saved": False})

        report = self.report()

        self.assertEqual([(row["repo"], row["repetition"]) for row in report["excluded"]], [("r", 3)])
        self.assertEqual(report["conditions"]["first"]["runs"], 4)
        self.assertNotIn(3, report["conditions"]["first"]["by_repetition"]["anchored"]["recall"])

    def test_the_sensitivity_analysis_leaves_out_a_repeat_with_a_failure_of_its_own(self):
        repeat(self.first, "reduce-a", "r", 3, ["L1", "L2", "L3", "L4"], incomplete_causes=["reducer_fallback"])
        repeat(self.first, "reduce-a", "q", 3, ["L1"], incomplete_causes=["unresolved_shards"])

        report = self.report()

        self.assertEqual(report["conditions"]["first"]["runs"], 6)
        clean = report["sensitivity_without_own_failures"]
        self.assertEqual(clean["repeats_left_out"], 1)
        self.assertAlmostEqual(clean["recall"]["per_repository"]["r"], 0.625 - 0.375)
        self.assertAlmostEqual(report["gain"]["anchored"]["recall"]["per_repository"]["r"], 0.625 - 0.583333333)

    def test_the_cost_counts_every_repeat(self):
        self.assertAlmostEqual(self.report()["conditions"]["first"]["cost_billed_usd"], 4 * 0.09)

    def test_the_tables_are_rendered(self):
        text = F.render_reduce_repeats(self.report())

        self.assertIn("| Recall | 31.25 | 43.75 | +12.50 |", text)
        self.assertIn("| unstable -> stable | 1 |", text)


def worker(execution, reads=(), turns=2, tools=3, reused=None, tokens=1_000_000):
    return {"execution_id": execution, "reused_from": reused, "turns_used": turns, "tool_call_count": tools,
            "usage": {"input": tokens, "cached_input": 0, "output": 0, "cache_creation": 0},
            "reads": [{"path": path, "error": False} for path in reads]}


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name).resolve()
        self.root = self.tmp_path / "snapshot"
        self.root.mkdir()
        for name in ("read.py", "unread.py", "other.py"):
            (self.root / name).write_text("line\n" * 100)
        self.parent = self.tmp_path / "parent"
        repeat(self.parent, "mapreduce", "r", 1, ["L1"])

    def run_of(self, arm, name, titles, follow_up, start_files):
        """A feedback run whose report has `titles`. The first pass read read.py and reported L1 there; `follow_up`
        are (file, line, title) candidates of the follow-up worker."""
        work = self.tmp_path / name
        (work / "snapshots").mkdir(parents=True)
        (work / "snapshots" / "r").symlink_to(self.root, target_is_directory=True)
        repeat(work, arm, "r", 1, titles, refinement_disposition="refined", first_pass_shards_run=0, cap_usd=0.5)
        out = work / "runs" / arm / "r-1"
        candidates = [{"shard_id": "shard-0000", "file": "read.py", "line_range": [10, 10], "cwe": "CWE-89",
                       "title": "L1"}]
        candidates += [{"shard_id": "refine-0000", "file": file, "line_range": [line, line], "cwe": "CWE-89",
                        "title": title} for file, line, title in follow_up]
        rows, _ = RV.normalize(RV.amr_findings(candidates), self.root)
        write(out / "map-results.json", RV.semgrep(rows, arm))
        art = out / "attempt-0"
        write(art / "config.json", {"repo_root": str(self.root)})
        write(art / "map-findings.json", candidates)
        write(art / "shards.json", [{"id": "shard-0000"}])
        write(art / "shard-0000.json", worker("m", [str(self.root / "read.py")], reused="parent"))
        write(art / "refine-plan.json", {"investigations": [{"start_files": start_files}]})
        write(art / "refine-summary.json", {"asked": 1, "dispatched": 1, "reused": 0, "skipped": 0, "failed": 0,
                                            "findings": len(follow_up), "cap_hit": False, "over_cap": False,
                                            "planner": {"status": "accepted"}})
        write(art / "refine-plan-attempt-1.json", worker(f"p-{name}", [str(self.root / "other.py")], turns=5))
        write(art / "refine-0000.json", worker(f"w-{name}", [str(self.root / "unread.py"), "/outside/file"], turns=7))
        write(art / "reduce-0000.json", worker(f"r-{name}", tokens=500_000))
        return work

    def report(self):
        with_ledger = self.run_of("fb", "l1", ["L1", "L2"], [("unread.py", 40, "L2")], ["unread.py"])
        without = self.run_of("fb-n", "n1", ["L1"], [("read.py", 15, "x")], ["read.py", "other.py"])
        return F.ledger(score, lambda a, b: a == b, [with_ledger], [without], self.parent, self.parent)

    def test_the_difference_is_the_ledger_arm_minus_the_arm_without_it(self):
        recall = self.report()["outcomes"]["recall"]

        self.assertAlmostEqual(recall["second"], 0.5)
        self.assertAlmostEqual(recall["first"], 0.25)
        self.assertAlmostEqual(recall["difference"], 0.25)

    def test_new_labels_are_those_that_no_first_pass_candidate_matched(self):
        report = self.report()

        rows = {row["arm"]: row for row in report["rows"]}
        self.assertEqual(rows["ledger"]["new_labels"]["anchored"], ["L2"])
        self.assertEqual(rows["no_ledger"]["new_labels"]["anchored"], [])
        self.assertAlmostEqual(report["outcomes"]["new_labels_from_follow_up_candidates"]["difference"], 1.0)
        self.assertAlmostEqual(report["outcomes"]["candidate_recall"]["difference"], 0.25)

    def test_the_aim_of_the_investigations_is_measured_against_the_first_pass(self):
        rows = {row["arm"]: row["investigations"] for row in self.report()["rows"]}

        self.assertEqual(rows["ledger"]["start_files_never_read_by_the_first_pass"], 1)
        self.assertEqual(rows["ledger"]["start_files_with_a_first_pass_finding"], 0)
        self.assertEqual(rows["ledger"]["follow_up_candidates_near_a_first_pass_candidate"], 0)
        self.assertEqual(rows["no_ledger"]["start_files"], 2)
        self.assertEqual(rows["no_ledger"]["start_files_never_read_by_the_first_pass"], 1)
        self.assertEqual(rows["no_ledger"]["start_files_with_a_first_pass_finding"], 1)
        self.assertEqual(rows["no_ledger"]["with_a_first_pass_finding_in_a_start_file"], 1)
        self.assertEqual(rows["no_ledger"]["first_pass_findings_in_start_files"], 1)
        self.assertEqual(rows["no_ledger"]["follow_up_candidates_near_a_first_pass_candidate"], 1)

    def test_the_budget_counts_the_planner_and_the_workers_and_not_a_reused_record(self):
        row = next(row for row in self.report()["rows"] if row["arm"] == "ledger")

        budget = row["budget"]
        self.assertAlmostEqual(budget["planner"]["cost_billed_usd"], 0.09)
        self.assertAlmostEqual(budget["workers"]["cost_recorded_usd"], 0.07)
        self.assertAlmostEqual(budget["round"]["cost_billed_usd"], 0.18)
        self.assertAlmostEqual(budget["reduce"]["cost_billed_usd"], 0.045)
        self.assertEqual((budget["planner"]["turns"], budget["workers"]["turns"]), (5, 7))
        self.assertEqual(budget["workers"]["files_read"], 1)
        self.assertEqual(budget["workers"]["files_read_outside_the_snapshot"], 1)

    def test_the_positive_control_compares_each_arm_with_the_saved_first_pass(self):
        control = self.report()["positive_control"]

        self.assertAlmostEqual(control["ledger"]["difference"], 0.25)
        self.assertAlmostEqual(control["no_ledger"]["difference"], 0.0)
        self.assertAlmostEqual(control["saved_feedback_run"]["difference"], 0.0)

    def test_the_sensitivity_analysis_leaves_out_a_run_with_a_failure_of_its_own(self):
        with_ledger = self.run_of("fb", "l3", ["L1", "L2"], [], ["read.py"])
        path = with_ledger / "runs" / "fb" / "r-1" / "record.json"
        write(path, {**json.loads(path.read_text()), "incomplete_causes": ["refine_failed"]})
        without = self.run_of("fb-n", "n3", ["L1"], [], ["read.py"])

        report = F.ledger(score, lambda a, b: a == b, [with_ledger], [without], self.parent)

        self.assertAlmostEqual(report["outcomes"]["recall"]["difference"], 0.25)
        clean = report["sensitivity_without_own_failures"]
        self.assertEqual(clean["runs_left_out"], {"ledger": 1, "no_ledger": 0})
        self.assertIsNone(clean["recall"])

    def test_a_run_that_ran_a_first_pass_shard_is_excluded(self):
        work = self.run_of("fb", "l2", ["L1"], [], ["read.py"])
        path = work / "runs" / "fb" / "r-1" / "record.json"
        write(path, {**json.loads(path.read_text()), "first_pass_shards_run": 1})
        without = self.run_of("fb-n", "n2", ["L1"], [], ["read.py"])

        report = F.ledger(score, lambda a, b: a == b, [work], [without], self.parent)

        self.assertEqual([(row["arm"], row["repo"]) for row in report["excluded"]], [("ledger", "r")])
        self.assertEqual(report["runs"], {"ledger": 0, "no_ledger": 1})
        self.assertIsNone(report["outcomes"]["recall"])
        self.assertIsNone(report["statement"])
        self.assertIn("share no repository", F.render_ledger(report))

    def test_the_tables_are_rendered(self):
        text = F.render_ledger(self.report())

        self.assertIn("| recall | 50.00 | 25.00 | +25.00 |", text)
        self.assertIn("Statement class: ledger_information_improves_the_round.", text)


if __name__ == "__main__":
    unittest.main()
