#!/usr/bin/env python3
"""Unit tests for miss_modes.py.

The tests build a small benchmark and small work directories in a temporary folder. The parser and the matcher
come from a RealVuln checkout, which is only read: set REALVULN to its path.

    REALVULN=/path/to/realvuln python3 -m unittest discover -s evals/realvuln/analysis -p 'test_miss_modes.py'
"""
import collections
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import miss_modes as mm  # noqa: E402

REALVULN = Path(os.environ.get("REALVULN", "REALVULN-is-not-set"))
PROVIDER_KEYS = ("SAIL_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "AMR_API_KEY",
                 "AGENT_CODE_API_KEY")


def label(label_id, file, start, end, cwe, **extra):
    return dict({"id": label_id, "is_vulnerable": True, "vulnerability_class": "toy", "primary_cwe": cwe,
                 "acceptable_cwes": [cwe], "file": file, "location": {"start_line": start, "end_line": end},
                 "evidence": {"description": f"toy flaw {label_id}"}}, **extra)


TOY_LABELS = [
    label("toy-001", "a.py", 10, 12, "CWE-89"),
    label("toy-002", "a.py", 50, 50, "CWE-79"),
    label("toy-003", "b.py", 20, 22, "CWE-22"),
    label("toy-004", "c.py", 5, 5, "CWE-798"),
    label("toy-005", "d.py", 5, 5, "CWE-798"),
    label("toy-006", "e.py", 40, 41, "CWE-78"),
    label("toy-007", "f.py", 300, 300, "CWE-78"),
    label("toy-008", "g.py", 7, 7, "CWE-327"),
    label("toy-009", "h.py", 7, 7, "CWE-327"),
    label("toy-010", "a.py", 200, 200, "CWE-89", is_vulnerable=False),
    label("toy-011", "a.py", 210, 210, "CWE-89", scoring="non_scoring"),
    label("toy-012", "a.py", 30, 30, "CWE-89"),
    label("toy-013", "c.py", 100, 100, "CWE-200"),
]


def finding(finding_id, file, start, end, cwe, shard, title="t"):
    return {"id": finding_id, "file": file, "line_range": [start, end], "cwe": cwe, "title": title,
            "root_cause": f"root cause of {finding_id}", "evidence": "code", "shard_id": shard}


def flat(items):
    return [{"file": f["file"], "start_line": f["line_range"][0], "end_line": f["line_range"][1], "cwe": f["cwe"],
             "title": f["title"]} for f in items]


def worker(root, reads, status="complete", outcome="accepted", turns=5, wrap_up=False, answer=None, **extra):
    return dict({"status": status, "outcome": outcome, "turns_used": turns, "wrap_up_ran": wrap_up,
                 "unresolved_candidates": [], "error": None,
                 "reads": [{"path": f"{root}/{path}", "first_line": a, "last_line": b} for path, a, b in reads],
                 "response": json.dumps(answer or {"findings": [], "dispositions": []}) + "\nNote: checked."},
                **extra)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value))


class Fixture:
    """A toy benchmark, a first-pass work directory and a feedback work directory."""

    def __init__(self, base):
        self.base = Path(base)
        self.bench_root = self.base / "bench"
        write(self.bench_root / "benchmark-manifest.json", {})
        for name in ("parsers", "scorer"):
            (self.bench_root / name).symlink_to(REALVULN / name)
        write(self.bench_root / "ground-truth" / "toy" / "ground-truth.json", {"repo_id": "toy", "findings": TOY_LABELS})
        write(self.bench_root / "ground-truth" / "toyb" / "ground-truth.json",
              {"repo_id": "toyb", "findings": [label("toyb-001", "z.py", 3, 3, "CWE-89")]})
        self.root = self.base / "first" / "snapshots" / "toy"
        write(self.root / "c.py", "\n".join(
            ["import os"] * 4 + ["password = 'x'  # Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345"] +
            ["pass"] * 120) + "\n")
        self.first = self.base / "first"
        self.feedback = self.base / "feedback"
        self._first_pass()
        self._no_plan()
        self._feedback()

    def _common(self, art, root):
        write(art / "config.json", {"repo_root": str(root)})
        write(art / "files.json", [{"path": p, "status": s} for p, s in (
            ("a.py", "selected"), ("b.py", "selected"), ("c.py", "selected"), ("d.py", "no_match"),
            ("e.py", "no_match"), ("f.py", "selected"), ("g.py", "selected"), ("h.py", "selected"))])
        write(art / "plan.json", {"decomposition": {"selectors": [{"id": "rule-1", "purpose": "toy selector"}]}})
        signals = [("shard-0000", "a.py", 11), ("shard-0001", "b.py", 20), ("shard-0002", "c.py", 5),
                   ("shard-0003", "f.py", 10), ("shard-0004", "g.py", 7), ("shard-0005", "h.py", 7)]
        write(art / "shards.json", [{"id": shard, "signals": [{"file": file, "line": line, "selector_id": "rule-1",
                                                               "evidence": "x"}]} for shard, file, line in signals])
        write(art / "shard-0000.json", worker(root, [("a.py", 1, 60)]))
        write(art / "shard-0001.json", worker(root, [("b.py", 1, 120)]))
        write(art / "shard-0002.json", worker(root, [("c.py", 1, 30), ("d.py", 1, 10)]))
        write(art / "shard-0003.json", worker(root, [("f.py", 1, 50)]))
        write(art / "shard-0005.json", worker(root, [("h.py", 1, 20)], turns=49, wrap_up=True))

    def _first_pass(self):
        run_dir = self.first / "runs" / "mapreduce" / "toy-1"
        art = run_dir / "attempt-1"
        self._common(art, self.root)
        write(art / "shard-0004.json", worker(self.root, [("g.py", 1, 20)], status="incomplete", outcome="failed",
                                              unresolved_candidates=[1], error="provider error"))
        found = [finding("f-0000", "a.py", 11, 12, "CWE-89", "shard-0000"),
                 finding("f-0001", "a.py", 52, 52, "CWE-80", "shard-0000"),
                 finding("f-0002", "b.py", 20, 22, "CWE-22", "shard-0001"),
                 finding("f-0003", "b.py", 90, 95, "CWE-73", "shard-0001"),
                 finding("f-0004", "c.py", 101, 101, "CWE-209", "shard-0002")]
        final = [found[0], found[1], found[3]]
        write(art / "map-findings.json", found)
        write(art / "report.json", {"findings": final})
        write(art / "reduce-0000.json", {"status": "complete", "response": json.dumps(
            {"accepted": ["f-0000", "f-0001", "f-0003"],
             "rejections": {"f-0002": "duplicate of f-0003.", "f-0004": "not supported by the source"}})})
        write(art / "reduce-0001.json", {"status": "incomplete", "outcome": "invalid_output", "response": ""})
        write(run_dir / "attempt-0" / "plan-attempt-1.json", {})
        write(run_dir / "attempt-0" / "plan-validation-1.json", json.dumps("invalid selector in rule-3"))
        write(run_dir / "attempt-0" / "failure.json", {"outcome": "failed", "error": "invalid selector in rule-3"})
        write(run_dir / "record.json", {
            "repo": "toy", "repetition": 1, "status": "complete", "artifacts": str(art),
            "attempts": [{"status": "plan_failed"}, {"status": "complete"}],
            "findings": flat(final), "map_findings": flat(found),
            "scores": {"final": {"matched_labels": ["toy-001"]}, "map": {"matched_labels": ["toy-001", "toy-003"]}},
            "usage": {"accounting": "lower_bound", "attempts": [{"requests": 9, "requests_without_usage": 2}]}})
        self.first_run = run_dir

    def _no_plan(self):
        run_dir = self.first / "runs" / "mapreduce" / "toyb-1"
        art = run_dir / "attempt-0"
        write(art / "failure.json", {"outcome": "turn_limit", "error": "planner reached its turn limit"})
        write(run_dir / "record.json", {"repo": "toyb", "repetition": 1, "status": "failed", "artifacts": str(art),
                                        "attempts": [{"status": "plan_failed"}], "failure_outcome": "turn_limit",
                                        "findings": [], "map_findings": [],
                                        "scores": {"final": {"matched_labels": []}}})

    def _feedback(self):
        run_dir = self.feedback / "runs" / "mapreduce-fb" / "toy-1"
        art = run_dir / "attempt-0"
        self._common(art, self.root)
        write(art / "shard-0004.json", {"status": "incomplete", "outcome": "failed", "reads": [], "response": "",
                                        "error": "first-pass shard did not complete", "unresolved_candidates": []})
        write(art / "refine-0000.json", worker(self.root, [("c.py", 1, 30)]))
        write(art / "refine-0001.json", worker(self.root, [], outcome="budget_skipped"))
        write(art / "refine-summary.json", {"questions": [
            {"shard_id": "refine-0000", "start_files": ["c.py"], "question": "Is the password hardcoded?"},
            {"shard_id": "refine-0001", "start_files": ["e.py"], "question": "Is the command built from input?"}]})
        found = [finding("f-0000", "a.py", 11, 12, "CWE-89", "shard-0000"),
                 finding("f-0001", "a.py", 52, 52, "CWE-80", "shard-0000"),
                 finding("f-0002", "b.py", 20, 22, "CWE-22", "shard-0001"),
                 finding("f-0003", "b.py", 90, 95, "CWE-73", "shard-0001"),
                 finding("f-0004", "c.py", 5, 5, "CWE-798", "refine-0000"),
                 finding("f-0005", "c.py", 101, 101, "CWE-209", "shard-0002")]
        final = [found[1], found[2], found[3], found[4]]
        write(art / "map-findings.json", found)
        write(art / "report.json", {"findings": final})
        write(art / "reduce-0000.json", {"status": "complete", "response": json.dumps(
            {"accepted": ["f-0001", "f-0002", "f-0003", "f-0004"],
             "rejections": {"f-0000": "the query is parameterized", "f-0005": "not supported by the source"}})})
        write(run_dir / "record.json", {
            "repo": "toy", "repetition": 1, "status": "complete", "artifacts": str(art),
            "refinement_of": str(self.first_run), "within_cap": False, "increment_pct": 24.0,
            "increment_split": {"refinement_usd": 0.012, "reduce_and_other_usd": 0.002},
            "refinement": {"disposition": "refined", "planner": {"status": "accepted", "attempts": 1}, "asked": 2,
                           "findings": 1, "cap_usd": 0.01, "cost_usd": 0.012, "cap_hit": True, "over_cap": True},
            "findings": flat(final), "map_findings": flat(found),
            "scores": {"final": {"matched_labels": ["toy-003", "toy-004"]}},
            "usage": {"accounting": "complete", "parent": {"cost_usd": 0.05, "attempts": [{"requests": 9}]},
                      "increment": {"accounting": "complete",
                                    "attempts": [{"requests": 5, "requests_without_usage": 1}]}}})
        self.feedback_run = run_dir


@unittest.skipUnless((REALVULN / "scorer" / "matcher.py").exists(), "REALVULN does not point to a RealVuln checkout")
class Attribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.fx = Fixture(cls.temp.name)
        cls.bench = mm.Bench(cls.fx.bench_root)
        cls.parent = mm.load_trace_run(cls.bench, cls.fx.first, "mapreduce", cls.fx.first_run)
        cls.parent["work"] = "first"
        cls.rows = {r["label"]: r for r in mm.attribute_run(cls.bench, cls.parent)}
        cls.fb_run = mm.load_trace_run(cls.bench, cls.fx.feedback, "mapreduce-fb", cls.fx.feedback_run)
        cls.fb_run["work"] = "feedback"
        cls.fb_rows = {r["label"]: r for r in mm.attribute_run(cls.bench, cls.fb_run)}

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_no_provider_key_is_set(self):
        self.assertEqual([k for k in PROVIDER_KEYS if os.environ.get(k)], [])

    def test_only_scoring_labels_are_rows(self):
        self.assertEqual(len(self.rows), 11)
        self.assertNotIn("toy-010", self.rows)
        self.assertNotIn("toy-011", self.rows)

    def test_strict_match_and_score_check(self):
        self.assertEqual(self.rows["toy-001"]["outcome"], "matched")
        self.assertEqual([l for l, r in self.rows.items() if r["outcome"] == "matched"], ["toy-001"])
        self.assertTrue(all(r["score_check"] for r in self.rows.values()))

    def test_observed_read_categories(self):
        expected = {"toy-001": "matched", "toy-002": "final_cwe_rejected", "toy-003": "map_only",
                    "toy-004": "nearby_read_unreported", "toy-005": "nearby_read_unreported", "toy-006": "no_read",
                    "toy-007": "no_read", "toy-008": "nearby_read_unreported", "toy-009": "nearby_read_unreported",
                    "toy-012": "nearby_read_unreported", "toy-013": "map_only"}
        self.assertEqual({l: r["observed"] for l, r in self.rows.items()}, expected)

    def test_assignment_categories(self):
        expected = {"toy-004": "assigned_unreported", "toy-005": "not_assigned", "toy-006": "not_assigned",
                    "toy-007": "assigned_unreported", "toy-008": "assigned_unfinished",
                    "toy-009": "assigned_unreported", "toy-012": "assigned_unreported"}
        self.assertEqual({l: self.rows[l]["assignment"] for l in expected}, expected)
        for same in ("toy-001", "toy-002", "toy-003", "toy-013"):
            self.assertEqual(self.rows[same]["assignment"], self.rows[same]["observed"])

    def test_legacy_stages_follow_the_earlier_order(self):
        expected = {"toy-001": "found", "toy-002": "wrong_cwe", "toy-003": "reduce_dropped",
                    "toy-004": "read_not_flagged", "toy-005": "read_not_flagged", "toy-006": "not_selected",
                    "toy-007": "lines_not_read", "toy-008": "read_not_flagged"}
        self.assertEqual({l: self.rows[l]["legacy_stage"] for l in expected}, expected)

    def test_script_modes(self):
        expected = {"toy-002": "final_near_rejected_cwe", "toy-003": "reduce_dropped_strict_match_as_duplicate",
                    "toy-004": "read_assigned_worker_complete", "toy-005": "read_in_unassigned_file",
                    "toy-006": "unread_no_selector_match", "toy-007": "unread_assigned_lines_not_read",
                    "toy-008": "read_assigned_worker_unfinished", "toy-009": "read_assigned_worker_at_turn_limit",
                    "toy-012": "read_assigned_worker_complete", "toy-013": "map_rejected_cwe_dropped_as_unsupported"}
        self.assertEqual({l: self.rows[l]["mode"] for l in expected}, expected)
        self.assertLessEqual(set(expected.values()), set(mm.MODE_RULES))

    def test_read_evidence(self):
        ev = self.rows["toy-004"]["evidence"]
        self.assertTrue(ev["read_near"] and ev["read_label_lines"] and ev["read_by_assigned_worker"])
        self.assertTrue(ev["read_by_signal_holder_near"])
        self.assertEqual(ev["readers"][0]["worker"], "shard-0002")
        other = self.rows["toy-005"]["evidence"]
        self.assertTrue(other["read_near"])
        self.assertFalse(other["read_by_assigned_worker"])
        self.assertFalse(self.rows["toy-007"]["evidence"]["read_near"])

    def test_reduce_decisions(self):
        decisions, failed = mm.reduce_decisions(self.parent["art"])
        self.assertEqual(decisions["f-0002"]["decision"], "rejected_duplicate")
        self.assertEqual(decisions["f-0002"]["kept"], "f-0003")
        self.assertEqual(decisions["f-0004"]["decision"], "rejected_other")
        self.assertEqual(decisions["f-0000"]["decision"], "accepted")
        self.assertEqual([g["group"] for g in failed], ["reduce-0001"])
        view = self.rows["toy-003"]["evidence"]["map_compatible"][0]
        self.assertEqual(view["reduce"][0]["kept_finding"]["start"], 90)
        self.assertFalse(view["in_final"])

    def test_no_plan_run(self):
        run = mm.load_trace_run(self.bench, self.fx.first, "mapreduce", self.fx.first / "runs/mapreduce/toyb-1")
        run["work"] = "first"
        rows = mm.attribute_run(self.bench, run)
        self.assertEqual([(r["observed"], r["assignment"], r["mode"]) for r in rows],
                         [("no_plan", "no_plan", "no_plan")])
        ops = mm.operations(run)
        self.assertEqual(ops["failure_outcome"], "turn_limit")
        self.assertEqual(ops["plan_failures"][0]["outcome"], "turn_limit")

    def test_final_modes_from_readings(self):
        readings = [
            {"work": "first", "repo": "toy", "label": "toy-002", "verdict": "match", "finding": "f-0001"},
            {"work": "first", "repo": "toy", "label": "toy-003", "verdict": "match", "finding": "f-0003"},
            {"work": "first", "repo": "toy", "label": "toy-004", "verdict": "no_match", "finding": None},
            {"work": "first", "repo": "toy", "label": "toy-005", "verdict": "different_defect", "finding": "f-0003"},
            {"work": "first", "repo": "toy", "label": "toy-006", "verdict": "no_match", "finding": None},
            {"work": "first", "repo": "toy", "label": "toy-007", "verdict": "other_anchor", "finding": "f-0003"},
            {"work": "first", "repo": "toy", "label": "toy-008", "verdict": "no_match", "finding": None},
            {"work": "first", "repo": "toy", "label": "toy-012", "verdict": "match", "finding": "f-0000"},
            {"work": "first", "repo": "toy", "label": "toy-013", "verdict": "match", "finding": "f-0004"},
        ]
        rows = [json.loads(json.dumps(r)) for r in self.rows.values()]
        mm.apply_readings(rows, {("first", "mapreduce", "toy", 1): self.parent}, self.bench, readings)
        modes = {r["label"]: r.get("final_mode") for r in rows if r["outcome"] == "missed"}
        self.assertEqual(modes, {
            "toy-002": "same_flaw_cwe_not_accepted", "toy-003": "reduce_dropped_strict_match",
            "toy-004": "not_reported_assigned_read", "toy-005": "not_reported_incidental_read",
            "toy-006": "not_reported_unread_no_selector_match", "toy-007": "same_flaw_other_anchor",
            "toy-008": "not_reported_assigned_read_cut_short", "toy-009": "unjudged",
            "toy-012": "same_flaw_outside_line_tolerance", "toy-013": "reduce_dropped_only_report_of_flaw"})
        self.assertLessEqual(set(modes.values()), set(mm.FINAL_RULES))
        judged = next(r for r in rows if r["label"] == "toy-012")["reading"]["judged"]
        self.assertEqual((judged["gap"], judged["compatible"], judged["cwe_accepted"], judged["in_final"]),
                         (19, False, True, True))
        text = mm.tables(rows, "toy")
        self.assertIn("### Final modes against the observed-read categories", text)
        self.assertIn("| same_flaw_outside_line_tolerance | match | final report | "
                      "same file, start more than 10 lines away | accepted | 1 |", text)

    def test_a_reading_with_an_unknown_finding_is_an_error(self):
        rows = [json.loads(json.dumps(self.rows["toy-002"]))]
        readings = [{"work": "first", "repo": "toy", "label": "toy-002", "verdict": "match", "finding": "f-9999"}]
        with self.assertRaises(ValueError):
            mm.apply_readings(rows, {("first", "mapreduce", "toy", 1): self.parent}, self.bench, readings)

    def test_a_reading_is_reused_only_for_the_same_evidence(self):
        first = self.rows["toy-007"]
        runs = {("first", "mapreduce", "toy", 1): self.parent, ("feedback", "mapreduce-fb", "toy", 1): self.fb_run}
        reading = {"work": "first", "repo": "toy", "label": "toy-007", "verdict": "other_anchor", "finding": "f-0003",
                   "fingerprint": first["evidence"]["fingerprint"]}
        row = json.loads(json.dumps(self.fb_rows["toy-007"]))
        self.assertEqual(row["evidence"]["fingerprint"], first["evidence"]["fingerprint"])
        mm.apply_readings([row], runs, self.bench, [reading])
        self.assertEqual((row["final_mode"], row["reading"]["reused_from"]), ("same_flaw_other_anchor", "first"))
        # The final findings near toy-002 differ between the two runs, so its judgment is not carried over.
        changed = json.loads(json.dumps(self.fb_rows["toy-002"]))
        self.assertNotEqual(changed["evidence"]["fingerprint"], self.rows["toy-002"]["evidence"]["fingerprint"])
        mm.apply_readings([changed], runs, self.bench, [dict(reading, label="toy-002", verdict="match",
                          finding="f-0001", fingerprint=self.rows["toy-002"]["evidence"]["fingerprint"])])
        self.assertEqual(changed["final_mode"], "unjudged")

    def test_feedback_run_uses_parent_reads_of_a_failed_shard(self):
        self.assertEqual(self.fb_rows["toy-008"]["observed"], "nearby_read_unreported")
        self.assertEqual(self.fb_run["workers"]["shard-0004"]["parent_outcome"], "failed")

    def test_feedback_transitions(self):
        changes = {c["label"]: c for c in mm.transitions(list(self.rows.values()), list(self.fb_rows.values()))}
        self.assertEqual(set(changes), {"toy-001", "toy-003", "toy-004"})
        self.assertEqual((changes["toy-001"]["final"], changes["toy-001"]["map"]), ("lost", "same"))
        self.assertEqual(changes["toy-001"]["feedback_reduce_of_first_match"], "rejected_other")
        self.assertEqual((changes["toy-003"]["final"], changes["toy-003"]["map"]), ("gained", "same"))
        self.assertEqual(changes["toy-003"]["origin"], "first_pass_finding_survived_second_reduce")
        self.assertEqual(changes["toy-003"]["first_pass_reduce_of_that_finding"], "rejected_duplicate")
        self.assertTrue(changes["toy-003"]["first_pass_matched_at_map"])
        self.assertEqual((changes["toy-004"]["final"], changes["toy-004"]["map"]), ("gained", "gained"))
        self.assertEqual(changes["toy-004"]["origin"], "feedback_worker_finding")
        self.assertEqual(changes["toy-004"]["first_pass_reduce_of_that_finding"], "not_in_first_pass_map")
        self.assertEqual(changes["toy-004"]["first_pass_observed"], "nearby_read_unreported")

    def test_operations(self):
        ops = mm.operations(self.parent)
        self.assertEqual((ops["attempts"], ops["plan_failed_attempts"], ops["rejected_plans"]), (2, 1, 1))
        self.assertEqual([s["id"] for s in ops["shards_not_accepted"]], ["shard-0004"])
        self.assertEqual((ops["shards_at_turn_limit"], ops["unresolved_signals"]), (1, 1))
        self.assertEqual((ops["requests"], ops["requests_without_usage"], ops["accounting"]), (9, 2, "lower_bound"))
        self.assertEqual([g["group"] for g in ops["reduce_groups_failed"]], ["reduce-0001"])
        fb = mm.operations(self.fb_run)
        self.assertEqual((fb["requests"], fb["requests_without_usage"]), (5, 1))
        self.assertEqual(fb["feedback"]["budget_skipped"], ["refine-0001"])
        self.assertTrue(fb["feedback"]["over_cap"])
        self.assertFalse(fb["feedback"]["within_cap"])
        self.assertFalse(fb["feedback"]["empty_plan"])
        self.assertEqual(fb["feedback"]["round_spend_share_of_first_pass"], 0.24)

    def test_digest_redacts_a_secret(self):
        row = self.rows["toy-004"]
        label_entry = next(l for l in self.bench.labels("toy") if l["id"] == "toy-004")
        text = mm.digest(row, self.parent, label_entry, self.fx.root)
        self.assertIn("toy-004", text)
        self.assertIn("[REDACTED]", text)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz012345", text)

    def test_saved_outputs(self):
        record = json.loads((self.fx.first_run / "record.json").read_text())
        reads = {"selected_files": ["a.py", "b.py", "c.py", "f.py", "g.py", "h.py"],
                 "reads": {"a.py": [[1, 60]], "c.py": [[1, 30]], "d.py": [[1, 10]], "f.py": [[1, 50]]}}
        run = mm.load_saved_run(self.bench, record, reads)
        rows = {r["label"]: r for r in mm.attribute_run(self.bench, run, {("toy", 1, "toy-006"): "out_of_scope"})}
        expected = {"toy-002": "final_near_rejected_cwe", "toy-003": "reduce_dropped_strict_match",
                    "toy-004": "read_in_assigned_file", "toy-005": "read_in_unassigned_file",
                    "toy-006": "unread_out_of_scope", "toy-007": "unread_assigned_lines_not_read",
                    "toy-008": "unread_assigned_lines_not_read", "toy-013": "map_rejected_cwe_dropped"}
        self.assertEqual({l: rows[l]["mode"] for l in expected}, expected)
        self.assertEqual(rows["toy-004"]["assignment"], "assigned_unreported")
        self.assertEqual(rows["toy-005"]["assignment"], "not_assigned")
        self.assertIsNone(rows["toy-004"]["evidence"]["read_by_assigned_worker"])
        verdict = {"verdict": "other_anchor", "finding_ref": {"file": "b.py", "start_line": 90, "cwe": "CWE-73"}}
        label_entry = next(l for l in self.bench.labels("toy") if l["id"] == "toy-004")
        judged = mm.judged_finding(run, label_entry, verdict)
        self.assertEqual(mm.final_mode(rows["toy-004"], verdict, judged), "same_flaw_other_anchor")
        self.assertEqual(mm.final_mode(rows["toy-004"], {"verdict": "no_match"}, None),
                         "not_reported_read_in_assigned_file")

    def test_command_line(self):
        out = Path(self.temp.name) / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            mm.main(["attribute", "--realvuln", str(self.fx.bench_root), "--work", str(self.fx.first),
                     str(self.fx.feedback), "--digests", "--out", str(out)])
        rows = mm.read_jsonl(out / "rows.jsonl")
        self.assertEqual(collections.Counter(r["work"] for r in rows), {"first": 12, "feedback": 11})
        self.assertEqual(len(mm.read_jsonl(out / "transitions.jsonl")), 3)
        self.assertEqual(len(json.loads((out / "operations.json").read_text())), 3)
        self.assertIn("Score check: 0 label(s) differ", (out / "tables.md").read_text())
        self.assertTrue((out / "digests" / "first" / "toy-1.txt").read_text().startswith("=== first | mapreduce"))


@unittest.skipUnless((REALVULN / "scorer" / "matcher.py").exists(), "REALVULN does not point to a RealVuln checkout")
class Matcher(unittest.TestCase):
    """The scoring rule: one finding for one label, same file, start line within 10 lines, accepted CWE."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name) / "bench"
        write(root / "benchmark-manifest.json", {})
        for name in ("parsers", "scorer"):
            (root / name).symlink_to(REALVULN / name)
        labels = [label("m-001", "x.py", 10, 10, "CWE-89"), label("m-002", "x.py", 12, 12, "CWE-89"),
                  label("m-003", "y.py", 50, 60, "CWE-79",
                        acceptable_locations=[{"file": "z.py", "start_line": 5, "end_line": 5}])]
        write(root / "ground-truth" / "m" / "ground-truth.json", {"repo_id": "m", "findings": labels})
        cls.bench = mm.Bench(root)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def scored(self, *items):
        rows = mm.normalize([{"file": f, "start_line": s, "end_line": s, "cwe": c, "title": ""} for f, s, c in items])
        return mm.scored_findings(self.bench, "mapreduce", rows=rows)

    def test_one_finding_matches_one_label(self):
        labels, _ = self.bench.strict("m", self.scored(("x.py", 11, "CWE-89")))
        self.assertEqual(len(labels), 1)

    def test_tolerance_is_ten_lines_from_the_range(self):
        self.assertIn("m-003", self.bench.strict("m", self.scored(("y.py", 70, "CWE-79")))[0])
        self.assertNotIn("m-003", self.bench.strict("m", self.scored(("y.py", 71, "CWE-79")))[0])
        self.assertIn("m-003", self.bench.strict("m", self.scored(("y.py", 40, "CWE-79")))[0])
        self.assertNotIn("m-003", self.bench.strict("m", self.scored(("y.py", 39, "CWE-79")))[0])

    def test_acceptable_location_and_cwe(self):
        self.assertIn("m-003", self.bench.strict("m", self.scored(("z.py", 9, "CWE-79")))[0])
        findings = self.scored(("y.py", 55, "CWE-80"))
        self.assertNotIn("m-003", self.bench.strict("m", findings)[0])
        self.assertIn("m-003", self.bench.located("m", findings)[0])

    def test_runner_deduplication(self):
        rows = mm.normalize([{"file": "./x.py", "start_line": 3, "end_line": 4, "cwe": "89", "title": "a"},
                             {"file": "x.py", "start_line": 3, "end_line": 9, "cwe": "CWE-89", "title": "b"},
                             {"file": "x.py", "start_line": 3, "end_line": 3, "cwe": "CWE-79", "title": "c"},
                             {"file": "x.py", "start_line": 0, "cwe": "CWE-79"}, {"file": "x.py", "cwe": "CWE-79"}])
        self.assertEqual([(r["file"], r["start_line"], r["cwe"], r["title"]) for r in rows],
                         [("x.py", 3, "CWE-79", "c"), ("x.py", 3, "CWE-89", "a")])


class Helpers(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(mm.merge_ranges([[5, 9], [1, 3], [4, 4], [20, 30]]), [[1, 9], [20, 30]])
        self.assertEqual(mm.clip([[1, 9], [20, 30]], 8, 22), [[8, 9], [20, 22]])
        self.assertTrue(mm.covers([[1, 5], [6, 9]], 2, 8))
        self.assertFalse(mm.covers([[1, 5], [7, 9]], 2, 8))

    def test_window_and_gap(self):
        self.assertEqual(mm.window(20, 25), (10, 35))
        self.assertEqual(mm.window(20, None), (10, 30))
        self.assertIsNone(mm.window(None, None))
        self.assertEqual([mm.line_gap(line, 20, 25) for line in (8, 20, 23, 25, 37)], [12, 0, 0, 0, 12])
        self.assertIsNone(mm.line_gap(None, 20, 25))

    def test_label_gap_uses_the_nearest_accepted_location(self):
        entry = label("g", "a.py", 100, 110, "CWE-1", acceptable_locations=[
            {"file": "b.py", "start_line": 5, "end_line": 5}, {"file": "a.py", "start_line": 300, "end_line": 300}])
        self.assertEqual(mm.label_gap(entry, "a.py", 290), 10)
        self.assertEqual(mm.label_gap(entry, "b.py", 1), 4)
        self.assertIsNone(mm.label_gap(entry, "c.py", 1))

    def test_paths(self):
        self.assertEqual(mm.norm_path("./src\\a.py"), "src/a.py")
        self.assertEqual(mm.relative_to_root("/work/snap/repo/src/a.py", "/work/snap/repo"), "src/a.py")
        self.assertIsNone(mm.relative_to_root("/etc/passwd", "/work/snap/repo"))
        self.assertEqual(mm.relative_to_root("src/a.py", "/work/snap/repo"), "src/a.py")

    def test_json_object_keeps_the_notes_after_the_answer(self):
        answer, notes = mm.json_object('Here: {"findings": [{"id": 1}]}\nNote: no further issue.')
        self.assertEqual(answer, {"findings": [{"id": 1}]})
        self.assertEqual(notes, "Note: no further issue.")
        self.assertEqual(mm.json_object("no object"), (None, "no object"))
        self.assertEqual(mm.json_object("{bad} {\"a\": 1}")[0], {"a": 1})

    def test_cwe_id(self):
        self.assertEqual([mm.cwe_id(v) for v in ("89", "cwe-89", "CWE-089x", None)], ["CWE-89", "CWE-89", None, None])

    def test_redact(self):
        text = mm.redact("Authorization: Bearer abcdefghijklmnopqrstuvwxyz and SAIL_API_KEY=abc123 and sk-" + "a" * 20)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", text)
        self.assertNotIn("abc123", text)
        self.assertNotIn("a" * 20, text)
        self.assertNotIn("secret", mm.redact('headers = {"Authorization": "Basic secret"}'))
        self.assertNotIn("Zm9vOmJhcg", mm.redact("authorization=Zm9vOmJhcg1234567890abcd"))
        prose = "Missing authorization: admin log endpoint only requires a valid token"
        self.assertEqual(mm.redact(prose), prose)

    def test_scope_hint(self):
        hit = ["tests/test_a.py", "docs/guide.md", "docker/examples/x.env", "src/FooTest.java", "README.md"]
        self.assertTrue(all(mm.SCOPE_HINT.search(path) for path in hit))
        self.assertFalse(mm.SCOPE_HINT.search("src/main/java/Contest.java"))

    def test_every_script_and_final_mode_has_a_rule(self):
        self.assertTrue(all(text.strip() for text in mm.MODE_RULES.values()))
        self.assertTrue(all(text.strip() for text in mm.FINAL_RULES.values()))


if __name__ == "__main__":
    unittest.main()
