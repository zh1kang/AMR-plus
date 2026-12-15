"""Offline checks of the coverage ledger and the second-pass simulation helpers.

Run: python3 -m unittest evals/ledger/test_ledger.py (from the repository root)
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import additivity as A  # noqa: E402
import budget_curve as B  # noqa: E402
import ledger as L  # noqa: E402
import recognition_probe as R  # noqa: E402
import partial_rerun as P  # noqa: E402
import semantic_recall_estimate as E  # noqa: E402
import simulate_realvuln as S  # noqa: E402


class HeldoutTest(unittest.TestCase):
    @staticmethod
    def runs(passes):
        """Four repositories, two replicates each, 10 labels: t and u repeat r and s. `passes` maps (repo, rep) of r
        and s to the labels the pass matched."""
        found = {("r", 1): ["a", "b"], ("r", 2): ["a", "c"], ("s", 1): ["a"], ("s", 2): ["b"]}
        twin = {"r": "t", "s": "u"}
        found.update({(twin[repo], rep): labels for (repo, rep), labels in list(found.items())})
        passes = {**passes, **{(twin[repo], rep): labels for (repo, rep), labels in passes.items()}}
        records = {key: {"scores": {"final": {"matched_labels": labels}}} for key, labels in found.items()}
        cells = {(*key, "keywords"): {"baseline_matched": found[key],
                                      "final": {"matched_labels": labels, "tp": len(labels), "fn": 10 - len(labels)}}
                 for key, labels in passes.items()}
        return records, cells

    def test_interval_is_seeded_and_brackets_the_mean(self):
        import heldout as H

        values = [1.0, 2.0, 0.5, 3.0, 1.5, 2.5, 0.8, 1.2]
        low, high = H.interval(values, 0.95)
        self.assertEqual((low, high), H.interval(values, 0.95))
        self.assertTrue(0 < low < sum(values) / len(values) < high)
        wide = H.interval(values, 0.975)
        self.assertTrue(wide[0] <= low and high <= wide[1])
        self.assertLess(H.interval([-1.0, 2.0, -0.5, 1.0], 0.95)[0], 0)
        self.assertIsNone(H.interval([1.0], 0.95))

    def test_t_interval_uses_students_quantiles(self):
        import heldout as H

        for (p, df), expected in {(0.975, 1): 12.706, (0.975, 3): 3.182, (0.975, 7): 2.365, (0.9875, 3): 4.177,
                                  (0.9875, 7): 2.841}.items():
            self.assertAlmostEqual(H.t_quantile(p, df), expected, places=3)
        low, high = H.t_interval([1.0, 3.0], 0.95)
        self.assertAlmostEqual(low, 2 - 12.706, places=2)
        self.assertAlmostEqual(high, 2 + 12.706, places=2)
        self.assertIsNone(H.t_interval([1.0], 0.95))

    def test_h1_counts_only_labels_the_second_run_lacks_and_charges_dropped_ones(self):
        import heldout as H

        # r-1's pass adds x (new to r-2); r-2's adds b, which r-1 already has; s-1's drops a and adds y and z.
        records, cells = self.runs({("r", 1): ["a", "b", "x"], ("r", 2): ["a", "c", "b"], ("s", 1): ["y", "z"],
                                    ("s", 2): ["b", "w"]})
        second, h1 = H.h1_report(records, [], cells, ["keywords"])
        gains = {(c["repo"], c["a"]): c["on_top"] for c in second if c["repo"] in "rs"}
        self.assertEqual(gains, {("r", 1): 1, ("r", 2): 0, ("s", 1): 1, ("s", 2): 1})
        self.assertEqual(h1["keywords"]["per_repo"]["r"]["on_top"], 5.0)
        self.assertEqual(h1["keywords"]["per_repo"]["s"]["on_top"], 10.0)
        self.assertEqual(h1["keywords"]["pairs_adding_nothing"], 2)
        # Gains of 5, 10, 5, 10 points: mean 7.5, and the 97.5% t interval's lower end is 7.5 - 4.177 * 2.887 / 2.
        self.assertAlmostEqual(h1["keywords"]["on_top"]["ci_corrected"][0], 1.471, places=2)
        self.assertEqual(h1["decision"], {"holds": True, "rules_passing": ["keywords"], "level": 0.975,
                                          "repositories": 4})

    def test_h1_does_not_hold_when_the_pass_adds_nothing_new_and_end_to_end_counts_missing_runs_as_empty(self):
        import heldout as H

        records, cells = self.runs({("r", 1): ["a", "b", "c"], ("r", 2): ["a", "c", "b"], ("s", 1): ["a", "b"],
                                    ("s", 2): ["b", "a"]})
        _, h1 = H.h1_report(records, [], cells, ["keywords"])
        self.assertFalse(h1["decision"]["holds"])
        # A third replicate of r has no report: as B it finds nothing, as A its pass adds nothing.
        whole = H.end_to_end(records, [("r", 3, "plan_failed")], cells, "keywords")
        self.assertAlmostEqual(whole["r"], 100 * ((0 + 1) + (0 + 1) + (0 + 0)) / 6 / 10)

    def test_load_runs_keeps_reported_replicates_and_lists_missing_pass_cells(self):
        import heldout as H

        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root))
        for rep, status in ((1, "complete"), (2, "incomplete"), (3, "plan_failed")):
            (root / "records" / f"r-{rep}").mkdir(parents=True)
            (root / "records" / f"r-{rep}" / "record.json").write_text(json.dumps(
                {"repo": "r", "repetition": rep, "status": status}))
        (root / "pilot" / "records").mkdir(parents=True)
        rows = [{"repo": "r", "rep": 1, "arm": "keywords", "status": "complete", "final": {}},
                {"repo": "r", "rep": 1, "arm": "replay", "status": "complete", "final": {}},
                {"repo": "r", "rep": 2, "arm": "keywords", "status": "failed"},
                {"repo": "r", "rep": 3, "arm": "keywords", "status": "complete", "final": {}}]
        for n, row in enumerate(rows):
            (root / "pilot" / "records" / f"{n}.json").write_text(json.dumps(row))
        records, unreported, cells, replays, missing = H.load_runs(root / "records", root / "pilot", ["r"],
                                                                   ["keywords", "smallest_first"])
        self.assertEqual(sorted(records), [("r", 1), ("r", 2)])
        self.assertEqual(unreported, [("r", 3, "plan_failed")])
        self.assertEqual(sorted(cells), [("r", 1, "keywords")])
        self.assertEqual(sorted(replays), [("r", 1)])
        self.assertEqual(missing, [("r", 1, "smallest_first", "not_run"), ("r", 2, "keywords", "failed"),
                                   ("r", 2, "smallest_first", "not_run")])


    def test_collect_copies_records_with_paths_relative_to_the_work_directory(self):
        import argparse

        import heldout as H

        root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(lambda: __import__("shutil").rmtree(root))
        work, pilot, out = root / "work", root / "pass", root / "out"
        art = work / "runs" / "mapreduce" / "r-1" / "attempt-0"
        art.mkdir(parents=True)
        (work / "snapshots" / "r").mkdir(parents=True)
        (work / "snapshots" / "r" / "a.py").write_text("x\n")
        (art / "files.json").write_text(json.dumps([{"path": "a.py", "status": "no_match"}]))
        (art.parent / "record.json").write_text(json.dumps(
            {"repo": "r", "repetition": 1, "status": "complete", "artifacts": str(art)}))
        (pilot / "records").mkdir(parents=True)
        (pilot / "pilot.json").write_text(json.dumps({"agent": "/somewhere/bin/agent", "budget": 0.25}))
        (pilot / "records" / "r-1-keywords.json").write_text(json.dumps(
            {"repo": "r", "rep": 1, "arm": "keywords", "artifacts": str(pilot / "runs" / "r-1-keywords" / "attempt-0")}))
        with contextlib.redirect_stdout(io.StringIO()):
            H.collect(argparse.Namespace(work=work, pilot=pilot, out=out))
        record = json.loads((out / "records" / "mapreduce" / "r-1" / "record.json").read_text())
        self.assertEqual(record["artifacts"], "runs/mapreduce/r-1/attempt-0")
        self.assertEqual(json.loads((out / "pilot" / "pilot.json").read_text())["agent"], "agent")
        row = json.loads((out / "pilot" / "records" / "r-1-keywords.json").read_text())
        self.assertEqual(row["artifacts"], "runs/r-1-keywords/attempt-0")
        self.assertEqual(sorted(H.load_gz(out / "ledgers.json.gz")), ["r-1"])
        self.assertNotIn(str(root), "".join(p.read_text() for p in out.rglob("*.json")))


def run(rep, cost, findings=(), accounting="complete"):
    return {"repetition": rep, "usage": {"cost_usd": cost, "accounting": accounting}, "_rows": list(findings)}


def count_runs(chosen):
    """A stand-in for the scorer: every rule reports the number of runs combined as tp."""
    return {rule: B.card(len(chosen), 0, 10) for rule in B.RULES}


class BudgetCurveTest(unittest.TestCase):
    def test_anchored_clusters_do_not_chain(self):
        items = [("a.py", 1, "CWE-89"), ("a.py", 9, "CWE-89"), ("a.py", 17, "CWE-89"), ("b.py", 1, "CWE-89")]
        self.assertEqual(B.cluster(items, lambda a, b: a == b),
                         [("a.py", 1, "CWE-89"), ("a.py", 17, "CWE-89"), ("b.py", 1, "CWE-89")])

    def test_cluster_keeps_unrelated_cwes_apart(self):
        items = [("a.py", 1, "CWE-89"), ("a.py", 2, "CWE-79")]
        self.assertEqual(len(B.cluster(items, lambda a, b: a == b)), 2)
        self.assertEqual(len(B.cluster(items, lambda a, b: True)), 1)

    def test_pool_stops_before_the_run_that_would_pass_the_budget(self):
        taken, spent = B.pool([run(n, 0.4) for n in (1, 2, 3)], 1.0)
        self.assertEqual((len(taken), spent), (2, 0.8))

    def test_card_scores_recall_precision_and_f3(self):
        card = B.card(5, 5, 20)
        self.assertEqual((card["recall"], card["precision"]), (0.25, 0.5))
        self.assertAlmostEqual(card["f3"], 10 * 0.5 * 0.25 / (9 * 0.5 + 0.25))
        self.assertEqual(B.card(0, 0, 0)["f3"], 0.0)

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


class PilotGuardTest(unittest.TestCase):
    def test_reused_out_refuses_any_setting_that_decides_a_cell(self):
        import pilot_realvuln as PR

        meta = {"repos": ["a", "b"], "rules": ["keywords", "smallest_first"], "budget": 0.25,
                "exclude_tests": False, "runtime_budget": False, "agent_sha256": "x", "model": "m",
                "output_tokens": 16384}
        self.assertIsNone(PR.reused_out_conflict({}, meta))
        self.assertIsNone(PR.reused_out_conflict(dict(meta), {**meta, "repos": ["a"], "rules": ["keywords"]}))
        changes = {"budget": 0.1, "exclude_tests": True, "runtime_budget": True, "agent_sha256": "y",
                   "model": "n", "output_tokens": 8192, "expand_coverage_max_lines": 40,
                   "expand_coverage_plan_context": True}
        for key, value in changes.items():
            self.assertEqual(PR.reused_out_conflict(dict(meta), {**meta, key: value})[0], key)
        self.assertEqual(PR.reused_out_conflict(dict(meta), {**meta, "rules": ["random"]})[0], "rules")


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        snap, art = root / "snap", root / "art"
        (snap / "src").mkdir(parents=True)
        art.mkdir()
        (snap / "src/auth.py").write_text("".join(f"line {n}\n" for n in range(10)))
        (snap / "src/util.py").write_text("x\n" * 4)
        (snap / "README.md").write_text("doc\n" * 2)
        (art / "files.json").write_text(json.dumps([
            {"path": "src/auth.py", "status": "selected", "signal_count": 2},
            {"path": "src/util.py", "status": "no_match", "signal_count": 0},
            {"path": "README.md", "status": "no_match", "signal_count": 0},
            {"path": "tests/t.py", "status": "outside_scope", "signal_count": 0}]))
        (art / "shards.json").write_text(json.dumps([
            {"id": "shard-0000", "signals": [{"file": "src/auth.py", "line": 3}]},
            {"id": "shard-0001", "signals": [{"file": "src/auth.py", "line": 8}]}]))
        (art / "shard-0000.json").write_text(json.dumps({
            "status": "complete", "outcome": "accepted",
            "usage": {"input": 1_000_000, "cached_input": 0, "output": 0},
            "reads": [{"path": str(snap / "src/auth.py"), "first_line": 1, "last_line": 5, "error": False},
                      {"path": str(snap / "src/util.py"), "first_line": 2, "last_line": 3, "error": False},
                      {"path": str(snap / "src/util.py"), "first_line": 9, "last_line": 9, "error": True}]}))
        (art / "map-findings.json").write_text(json.dumps([{"file": "src/auth.py"}]))
        self.snap, self.art = snap, art

    def test_ledger_records_scope_assignment_reads_and_flags(self):
        ledger = L.build(self.art, self.snap)
        auth, util = ledger["files"]["src/auth.py"], ledger["files"]["src/util.py"]
        self.assertEqual(auth["assigned"], ["shard-0000"], "an undispatched shard assigns nothing")
        self.assertEqual(auth["read"], [[1, 5]])
        self.assertEqual(auth["read_share"], 0.5)
        self.assertTrue(auth["flagged"])
        self.assertEqual((util["assigned"], util["read"], util["flagged"]), ([], [[2, 3]], False),
                         "a worker's incidental read is recorded, its failed read is not")
        self.assertEqual(ledger["files"]["tests/t.py"], {"status": "outside_scope"})
        self.assertEqual([s["dispatched"] for s in ledger["shards"]], [True, False])
        self.assertAlmostEqual(ledger["shards"][0]["cost_usd"], 0.07)
        summary = L.summary(ledger)
        self.assertEqual((summary["in_scope_files"], summary["assigned_files"], summary["unread_files"]), (3, 1, 1))

        pools = S.pools(ledger)
        self.assertEqual(sorted(pools["unread"]), ["README.md"])
        self.assertEqual(sorted(pools["unassigned"]), ["README.md", "src/util.py"])

    def test_no_plan_has_no_ledger(self):
        (self.art / "files.json").unlink()
        self.assertIsNone(L.build(self.art, self.snap))

    def test_rules_put_code_first_and_spend_respects_the_budget(self):
        ledger = L.build(self.art, self.snap)
        pool = S.pools(ledger)["unassigned"]
        order = sorted(pool, key=S.rules(ledger)["code_first"])
        self.assertEqual(order, ["src/util.py", "README.md"])
        chosen, spent = S.spend(order, ledger["files"], per_line=1.0, budget=3)
        self.assertEqual((chosen, spent), (["README.md"], 2.0), "a file over the remaining budget is skipped")
        self.assertEqual(S.tier("web/package-lock.json"), 2)
        self.assertEqual(S.tier("conf/app.properties"), 1)

    def test_folder_size_reads_code_near_flagged_files_and_mid_sized_files_first(self):
        ledger = {"files": {"app/web/Flagged.java": {"lines": 100, "flagged": True, "assigned": ["shard-0000"]},
                            "app/web/Small.java": {"lines": 30}, "app/web/Mid.java": {"lines": 120},
                            "lib/far/Far.java": {"lines": 60}, "app/web/page.html": {"lines": 80}}}
        pool = ["app/web/page.html", "lib/far/Far.java", "app/web/Small.java", "app/web/Mid.java"]
        order = sorted(pool, key=S.rules(ledger)["folder_size"])
        self.assertEqual(order, ["app/web/Mid.java", "app/web/Small.java", "lib/far/Far.java", "app/web/page.html"])
        self.assertEqual(S.dir_distance("lib/far/Far.java", ["app/web/Flagged.java"]), 4)

    def test_test_paths_are_recognised_by_directory_or_name(self):
        for path in ["api/src/test/java/A.java", "fineract-e2e-tests-core/src/B.java", "web/__tests__/a.js",
                     "src/a.spec.ts", "pkg/x_test.go", "app/tests/x.py", "x/FooTest.java"]:
            self.assertTrue(S.is_test(path), path)
        for path in ["src/main/java/org/Context.java", "Contest.java", "src/app/x.component.ts",
                     "src/main/java/latest/Api.java"]:
            self.assertFalse(S.is_test(path), path)

    def test_partial_rerun_splits_shard_cost_by_lines_and_skips_files_over_the_cap(self):
        ledger = {"files": {"a.py": {"lines": 30}, "b.py": {"lines": 10}, "c.py": {"lines": 50}},
                  "shards": [{"files": ["a.py", "b.py"], "dispatched": True, "cost_usd": 0.4},
                             {"files": ["c.py"], "dispatched": True, "cost_usd": 0.5},
                             {"files": ["a.py"], "dispatched": False, "cost_usd": None}]}
        cost = P.file_costs(ledger)
        self.assertEqual({p: round(c, 6) for p, c in cost.items()}, {"a.py": 0.3, "b.py": 0.1, "c.py": 0.5})
        chosen, spent = P.take(["c.py", "a.py", "b.py"], cost, cap=0.45)
        self.assertEqual((chosen, round(spent, 6)), ({"a.py", "b.py"}, 0.4))

    def test_partial_rerun_pair_counts(self):
        def row(stage, selected=True):
            return {"stage": stage, "selected": selected}
        stages = {("fineract", 1, "x"): row("read_not_flagged"), ("fineract", 2, "x"): row("found"),
                  ("fineract", 1, "y"): row("not_selected", False), ("fineract", 2, "y"): row("found"),
                  ("other", 1, "z"): row("found"), ("other", 2, "z"): row("read_not_flagged")}
        counts = P.pair_counts(stages, {"fineract": [1, 2], "other": [1, 2]})
        self.assertEqual({k: counts["large"][k] for k in ("pairs", "in_first_assigned", "in_first_unassigned")},
                         {"pairs": 2, "in_first_assigned": 1, "in_first_unassigned": 1})
        self.assertEqual((counts["all"]["read_not_flagged_in_assigned"], counts["all"]["found_by_other"]), (2, 2))

    def test_additivity_counts_only_labels_the_second_run_missed_and_averages_per_replicate(self):
        self.assertEqual(A.on_top({"a"}, {"a", "p", "q"}, {"a", "q", "b"}), 1)
        self.assertEqual(A.on_top({"a", "x"}, {"a"}, {"x"}), 0)
        record = lambda labels: {"scores": {"final": {"matched_labels": labels}}}
        records = {("r", 1): record(["a"]), ("r", 2): record(["a", "q"]), ("r", 3): record(["b"])}
        pilot = {("r", 1, "keywords"): {"baseline_matched": ["a"], "final": {"matched_labels": ["a", "p", "q"],
                                                                             "tp": 3, "fn": 7}}}
        cells = A.second_run_cells(records, pilot)
        self.assertEqual(sorted((c["b"], c["pass"], c["second"], c["on_top"], c["new_found_by_second"])
                                for c in cells), [(2, 2, 1, 1, 1), (3, 2, 1, 2, 0)])
        self.assertEqual(A.per_repo(cells, "on_top"), {"r": 15.0})

    def test_recognition_probe_control_is_the_closest_unlabelled_file_of_the_same_kind(self):
        size = {"src/a.js": 100, "src/b.js": 96, "src/c.js": 104, "lib/x.min.js": 100, "tests/t.js": 100,
                "src/d.ts": 100, "src/e.js": 99}
        selected = sorted(size)
        self.assertEqual(R.pick_control("src/a.js", selected, size, {"src/a.js", "src/e.js"}), "src/b.js")
        self.assertEqual(R.pick_control("src/a.js", selected, size, {"src/a.js"}), "src/e.js")

    def test_semantic_recall_estimate_excludes_different_bugs_and_separates_planned_reps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "2026-11-23-frozen-baseline" / "miss").mkdir(parents=True)
            (root / "cwe-audit").mkdir(parents=True)
            (root / "2026-11-23-frozen-baseline" / "summary.json").write_text(json.dumps([
                {"repo": "demo", "arm": "mapreduce", "files": 100, "labels": 10, "status": "complete"},
                {"repo": "demo", "arm": "mapreduce", "files": 100, "labels": 10, "status": "plan_failed"},
                {"repo": "demo", "arm": "mini-swe-agent", "files": 100, "labels": 10, "status": "complete"},
            ]))
            (root / "2026-11-23-frozen-baseline" / "miss" / "miss-summary.json").write_text(json.dumps({
                "per_repo": {"demo": {"found": 4, "read_not_flagged": 4}}
            }))
            (root / "cwe-audit" / "summary.json").write_text(json.dumps({
                "per_repo": {"demo": {"same_family": 1, "wrong_root_cause": 2, "different_bug_in_tolerance": 3}}
            }))
            rows = E.repo_rows(root, low_wrc=0.5, high_wrc=0.8, low_sm=0.2, high_sm=0.25)
            self.assertEqual(len(rows), 1)
            r = rows[0]
            self.assertAlmostEqual(r["strict_all"], 4 / 20)
            self.assertAlmostEqual(r["strict_planned"], 4 / 10)
            self.assertAlmostEqual(r["sem_low_planned"], (4 + 1 + 1.0 + 0.8) / 10)
            self.assertAlmostEqual(r["sem_high_planned"], (4 + 1 + 1.6 + 1.0) / 10)
            self.assertAlmostEqual(r["location_planned"], (4 + 1 + 2 + 3) / 10)
            self.assertAlmostEqual(r["cwe_low_all"], (4 + 1 + 1.0) / 20)

    def test_semantic_recall_estimate_counts_anchor_credit_per_run_and_label(self):
        reps = lambda *stages: [{"rep": i + 1, "stage": stage} for i, stage in enumerate(stages)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gate1-miss-audit").mkdir()
            (root / "gate1-miss-audit" / "sample.json").write_text(json.dumps({"items": [
                {"label": "fineract-java-0127", "replicates": reps("read_not_flagged", "read_not_flagged", "no_plan")},
                {"label": "djangoat-038", "replicates": reps("found", "read_not_flagged", "read_not_flagged")},
                {"label": "not-in-the-audit", "replicates": reps(*["read_not_flagged"] * 3)},
            ]}))
            credited, pairs, low, high = E.anchor_rate(root, resamples=200)
            self.assertEqual((credited, pairs), (3, 7))
            self.assertTrue(0 <= low <= 3 / 7 <= high <= 1)
        # The committed audit: every credited replicate is one the miss breakdown calls read and unflagged.
        credited, pairs, _, _ = E.anchor_rate(E.DEFAULT_RESULTS, resamples=10)
        self.assertEqual((credited, pairs), (10, 54))


if __name__ == "__main__":
    unittest.main()
