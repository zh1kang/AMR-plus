"""Offline checks of the RealVuln analysis scripts.

Run: python3 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py' (from the repository root)
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import budget_curve as B  # noqa: E402
import common as C  # noqa: E402
import heldout_breakdown as H  # noqa: E402
import reprice as R  # noqa: E402
import score_ablations as A  # noqa: E402


class CommonTest(unittest.TestCase):
    def test_arms_are_ordered_by_label_then_by_name(self):
        self.assertEqual(C.ordered({"zeta", "qwen-single", "mapreduce", "alpha"}),
                         ["mapreduce", "qwen-single", "alpha", "zeta"])

    def test_bootstrap_is_seeded_and_brackets_a_constant_difference(self):
        self.assertEqual(C.bootstrap([0.1, 0.2, 0.3]), C.bootstrap([0.1, 0.2, 0.3]))
        low, high = C.bootstrap([0.5] * 4)
        self.assertAlmostEqual(low, 0.5)
        self.assertAlmostEqual(high, 0.5)

    def test_won_tied_lost_ignores_float_noise(self):
        self.assertEqual(C.won_tied_lost([0.1, 1e-13, -0.2, 0.0]), [1, 2, 1])

    def test_dedup_anchored_merges_the_same_cwe_within_the_tolerance_and_keeps_the_lower_line(self):
        rows = [{"file": "A.py", "start_line": 20, "end_line": 20, "cwe": "CWE-89", "title": "later"},
                {"file": "a.py", "start_line": 12, "end_line": 12, "cwe": "cwe-89", "title": "first"},
                {"file": "a.py", "start_line": 13, "end_line": 13, "cwe": "CWE-79", "title": "other class"},
                {"file": "a.py", "start_line": 40, "end_line": 40, "cwe": "CWE-89", "title": "far"}]

        kept = C.dedup_anchored(rows)

        self.assertEqual([(r["start_line"], r["title"]) for r in kept], [(13, "other class"), (12, "first"),
                                                                         (40, "far")])

    def test_dedup_anchored_needs_the_title_when_there_is_no_cwe(self):
        rows = [{"file": "a.py", "start_line": 1, "cwe": None, "title": "one"},
                {"file": "a.py", "start_line": 2, "cwe": None, "title": "two"},
                {"file": "a.py", "start_line": 3, "cwe": None, "title": "one"}]

        self.assertEqual([r["start_line"] for r in C.dedup_anchored(rows)], [1, 2])


class RepriceTest(unittest.TestCase):
    def test_a_record_is_repriced_from_its_tokens_at_the_billed_prices(self):
        usage = {"input_tokens": 1_000_000, "cached_input_tokens": 2_000_000, "output_tokens": 100_000,
                 "cost_usd": 0.102}

        repriced = R.repriced(usage, "r")

        self.assertEqual((repriced["cost_usd_recorded"], repriced["cost_usd"]), (0.102, 0.132))

    def test_a_record_whose_tokens_do_not_give_its_cost_is_refused(self):
        with self.assertRaises(SystemExit):
            R.repriced({"input_tokens": 1_000_000, "cost_usd": 1.0}, "r")

    def test_a_refinement_record_is_repriced_part_by_part_and_a_claude_record_is_kept(self):
        parent = {"input_tokens": 1_000_000, "cost_usd": 0.07}
        increment = {"output_tokens": 1_000_000, "cost_usd": 0.22}

        repriced = R.repriced({"parent": parent, "increment": increment, "cost_usd": 0.29}, "r")

        self.assertEqual(repriced["cost_usd"], 0.39)
        self.assertEqual(R.repriced({"cost_source": "claude", "cost_usd": 3.0}, "r"), {"cost_source": "claude",
                                                                                         "cost_usd": 3.0})


class AblationBillingTest(unittest.TestCase):
    def test_a_kimi_planner_keeps_its_recorded_price_and_the_workers_are_repriced(self):
        usage = {"input_tokens": 1_000_000, "cost_usd": 0.07 + 1.5, "planner_model": "moonshotai/Kimi-K3.1-Pro",
                 "planner_input_tokens": 1_000_000, "planner_prices_per_million": [1.5, 0.2, 10.0]}

        billed, planner_billed, planner_recorded = A.bill_usage(usage, "r")

        self.assertAlmostEqual(billed, 0.09 + 1.5)
        self.assertAlmostEqual(planner_billed, planner_recorded)

    def test_the_manifest_names_existing_parents_and_every_arm_the_cohorts_use(self):
        manifest = json.loads((HERE / "ablations.json").read_text())
        arms = manifest["arms"]
        dirs = A.work_dirs(manifest, {"heldout": Path("/h"), "ablation": Path("/a")})

        self.assertEqual(dirs["t1"], [Path("/a/t1"), Path("/a/t1x")])
        for name, arm in arms.items():
            self.assertIn(arm["root"], manifest["roots"], name)
            self.assertIn(arm["step"], manifest["common_flags"], name)
            if "parent" in arm:
                self.assertIn(arm["parent"], arms, name)


def run(rep, cost, findings=(), accounting="complete"):
    return {"repetition": rep, "usage": {"cost_usd": cost, "accounting": accounting}, "_rows": list(findings)}


def count_runs(chosen):
    """A stand-in for the scorer: every rule reports the number of runs combined as tp."""
    return {rule: C.card(len(chosen), 0, 10) for rule in B.RULES}


class BudgetCurveTest(unittest.TestCase):
    def test_anchored_clusters_do_not_chain(self):
        items = [("a.py", 1, "CWE-89"), ("a.py", 9, "CWE-89"), ("a.py", 17, "CWE-89"), ("b.py", 1, "CWE-89")]
        self.assertEqual(C.cluster(items, lambda a, b: a == b),
                         [("a.py", 1, "CWE-89"), ("a.py", 17, "CWE-89"), ("b.py", 1, "CWE-89")])

    def test_cluster_keeps_unrelated_cwes_apart(self):
        items = [("a.py", 1, "CWE-89"), ("a.py", 2, "CWE-79")]
        self.assertEqual(len(C.cluster(items, lambda a, b: a == b)), 2)
        self.assertEqual(len(C.cluster(items, lambda a, b: True)), 1)

    def test_pool_stops_before_the_run_that_would_pass_the_budget(self):
        taken, spent = B.pool([run(n, 0.4) for n in (1, 2, 3)], 1.0)
        self.assertEqual((len(taken), spent), (2, 0.8))

    def test_card_scores_recall_precision_and_f3(self):
        card = C.card(5, 5, 20)
        self.assertEqual((card["recall"], card["precision"]), (0.25, 0.5))
        self.assertAlmostEqual(card["f3"], 10 * 0.5 * 0.25 / (9 * 0.5 + 0.25))
        self.assertEqual(C.card(0, 0, 0)["f3"], 0.0)

    def test_pooling_stops_at_the_first_missing_repetition(self):
        cells = B.arm_cells([run(1, 0.1), run(3, 0.1)], "pooled", 1.0, [3.0], count_runs)

        self.assertEqual((cells[3.0][0]["runs"], cells[3.0][0]["out_of_runs"]), (1, True))

    def test_a_pooled_arm_gets_every_budget_and_an_unaffordable_one_scores_empty(self):
        cells = B.arm_cells([run(n, 0.3) for n in (1, 2, 3, 4)], "pooled", 0.4, [0.25, 1, 3], count_runs)

        self.assertEqual([cells[m][0]["runs"] for m in (0.25, 1, 3)], [0, 1, 4])
        self.assertEqual(cells[0.25][0]["scores"]["anchored"]["tp"], 0)
        self.assertAlmostEqual(cells[3][0]["spend_fraction"], 1.2 / 1.2)

    def test_the_baseline_has_points_only_at_whole_multiples_over_every_replicate_set(self):
        runs = [run(n, cost) for n, cost in ((1, 0.2), (2, 0.4), (3, 0.6))]
        cells = B.arm_cells(runs, "baseline", 0.4, [0.25, 0.5, 1, 2, 3], count_runs)

        self.assertEqual(sorted(cells), [1.0, 2.0, 3.0])
        self.assertEqual([len(cells[k]) for k in (1.0, 2.0, 3.0)], [3, 3, 1])
        self.assertAlmostEqual(cells[3.0][0]["spend_fraction"], 3.0)

    def test_a_fixed_arm_is_plotted_at_its_own_cost(self):
        cells = B.arm_cells([run(1, 0.5, accounting="lower_bound")], "fixed", 0.4, [0.25, 1, 3], count_runs)

        self.assertEqual(list(cells), [1.0])
        self.assertAlmostEqual(cells[1.0][0]["spend_fraction"], 1.25)
        self.assertTrue(cells[1.0][0]["cost_is_lower_bound"])

    def test_the_curve_budgets_each_repository_by_its_mean_baseline_cost(self):
        records = {("r", "mapreduce"): [{**run(1, 0.2), "repo": "r"}, {**run(2, 0.4), "repo": "r"}],
                   ("r", "qwen-single"): [{**run(n, 0.1), "repo": "r"} for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)],
                   ("r", "mapreduce-pp"): [{**run(1, 0.35), "repo": "r"}],
                   ("unbudgeted", "qwen-single"): [{**run(1, 0.1), "repo": "unbudgeted"}]}
        report = B.curve(records, "mapreduce", {"mapreduce-pp"}, [0.5, 1, 2, 3],
                         lambda repo, chosen: count_runs(chosen))

        self.assertEqual(report["baseline_cost_usd"], {"r": 0.3})
        self.assertEqual([c[0]["runs"] for c in report["cells"]["qwen-single"]["r"].values()], [1, 3, 6, 9])
        self.assertEqual(report["kinds"], {"mapreduce": "baseline", "mapreduce-pp": "fixed", "qwen-single": "pooled"})
        self.assertEqual(report["summary"]["mapreduce"]["1.0"]["anchored"]["tp"], 1)
        self.assertEqual(report["summary"]["mapreduce"]["2.0"]["anchored"]["tp"], 2)
        self.assertIn("qwen-single", B.render(report))

    def test_records_are_read_with_their_scored_rows_and_unmeasured_ones_are_left_out(self):
        with tempfile.TemporaryDirectory() as temp:
            for arm, rep, extra in (("qwen-single", 1, {}), ("mapreduce-pp", 1,
                                                             {"escalation_disposition": "missing_evidence"})):
                out = Path(temp) / "runs" / arm / f"r-{rep}"
                out.mkdir(parents=True)
                (out / "record.json").write_text(json.dumps({"repo": "r", "arm": arm, "repetition": rep, **extra}))
                (out / "results.json").write_text(json.dumps({"results": [
                    {"path": "a.py", "start": {"line": 3}, "end": {"line": 4},
                     "extra": {"message": "t", "metadata": {"cwe": ["CWE-89"]}}}]}))

            records = B.load_records([temp])
            with self.assertRaises(SystemExit):
                B.load_records([temp, temp])

        self.assertEqual(list(records), [("r", "qwen-single")])
        self.assertEqual(records[("r", "qwen-single")][0]["_rows"],
                         [{"file": "a.py", "start_line": 3, "end_line": 4, "cwe": "CWE-89", "title": "t"}])


class HeldoutBreakdownTest(unittest.TestCase):
    LABELS = {"a": {"cwe": "CWE-89"}, "b": {"cwe": "CWE-89"}, "c": {"cwe": "CWE-79"}, "d": {"cwe": "CWE-840"}}

    def test_groups_count_each_arm_and_come_largest_first(self):
        found = {"mapreduce": {"a", "c"}, "delm": {"b"}}
        self.assertEqual(H.by_group(self.LABELS, found, "cwe", ["mapreduce", "delm"]),
                         [{"group": "CWE-89", "labels": 2, "mapreduce": 1, "delm": 1},
                          {"group": "CWE-79", "labels": 1, "mapreduce": 1, "delm": 0},
                          {"group": "CWE-840", "labels": 1, "mapreduce": 0, "delm": 0}])

    def test_overlap_keeps_the_reference_arm_out_of_the_union(self):
        found = {"mapreduce": {"a", "b"}, "delm": {"b", "c"}, "cc-haiku-single": {"d"}}
        result = H.overlap(self.LABELS, found, "mapreduce", ["delm", "cc-haiku-single"])
        self.assertEqual(result["pairs"][0], {"arm": "delm", "matched": 2, "both": 1, "baseline_only": 1,
                                              "arm_only": 1})
        self.assertEqual((result["others_union"], result["baseline_only"], result["others_only"], result["union"]),
                         (2, 1, 1, 3))
        self.assertEqual(result["matched_by_n_arms"], [1, 2, 1])

    def test_gain_sources_split_a_new_report_from_a_candidate_that_only_reduce_changed(self):
        sources = H.gain_sources(first_final={"a", "lost"}, feedback_final={"a", "new", "kept", "both"},
                                 first_map={"a", "kept", "both", "lost"}, new_reports={"new", "both"})
        self.assertEqual(sources, {"gained_from_follow_up_worker": 1, "gained_in_first_map_no_follow_up_report": 1,
                                   "gained_other": 1, "lost_no_follow_up_report": 1})


@unittest.skipUnless(os.environ.get("REALVULN"), "set REALVULN to a RealVuln checkout")
class BudgetCurveScoringTest(unittest.TestCase):
    def test_anchored_merges_a_repeat_that_the_scorer_counts_as_a_false_positive(self):
        truth = [{"id": "v-1", "is_vulnerable": True, "acceptable_cwes": ["CWE-89"], "file": "a.py",
                  "location": {"start_line": 50, "end_line": 52}, "acceptable_locations": []},
                 {"id": "v-2", "is_vulnerable": True, "acceptable_cwes": ["CWE-79"], "file": "b.py",
                  "location": {"start_line": 10, "end_line": 10}, "acceptable_locations": []}]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ground-truth" / "r").mkdir(parents=True)
            for name in ("parsers", "scorer", "config"):
                (root / name).symlink_to(Path(os.environ["REALVULN"]).resolve() / name)
            (root / "ground-truth" / "r" / "ground-truth.json").write_text(json.dumps({"repo_id": "r",
                                                                                        "findings": truth}))
            (root / "benchmark-manifest.json").write_text(json.dumps({"repos": {}}))
            evaluator = B.Evaluator(root)
            first = {"file": "a.py", "start_line": 50, "end_line": 50, "cwe": "CWE-89", "title": "t"}
            repeat = {**first, "start_line": 53, "end_line": 53}

            scores = evaluator.evaluate("r", [run(1, 0.1, [first]), run(2, 0.1, [repeat])])

        self.assertEqual((scores["scorer"]["tp"], scores["scorer"]["fp"]), (1, 1))
        self.assertEqual((scores["anchored"]["tp"], scores["anchored"]["fp"]), (1, 0))
        self.assertEqual((scores["repeats_family"]["tp"], scores["repeats_family"]["fp"]), (1, 0))
        self.assertEqual(scores["anchored"]["recall"], 0.5)


if __name__ == "__main__":
    unittest.main()
