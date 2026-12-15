"""Offline checks of the CVE case builder and runner: python3 -m unittest evals/needles/test_needles.py.

No network and no model calls: GitHub answers are written into the builder's cache first.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analyze as A  # noqa: E402
import build as B  # noqa: E402
import escalate as E  # noqa: E402
import mapstage as MS  # noqa: E402
import reread_sim as RS  # noqa: E402
import run as R  # noqa: E402
import secondpass as SP  # noqa: E402
import security_model as M  # noqa: E402

PATCH = "@@ -10,7 +10,8 @@ def load(path):\n ctx\n ctx\n-    return open(path).read()\n+    safe = check(path)\n" \
        "+    return open(safe).read()\n ctx\n ctx\n ctx\n ctx"


def advisory(ghsa="GHSA-aaaa-bbbb-cccc", published="2026-11-01T00:00:00Z"):
    return {"ghsa_id": ghsa, "cve_id": "CVE-2026-1", "summary": " Path traversal in load ", "description": "text",
            "severity": "high", "cwes": [{"cwe_id": "CWE-22"}], "published_at": published, "withdrawn_at": None,
            "vulnerabilities": [{"package": {"ecosystem": "pip", "name": "pkg"}}],
            "cvss_severities": {"cvss_v3": {"score": 7.5}},
            "references": ["https://github.com/o/r/commit/abcdef1234567", "https://nvd.nist.gov/x"]}


def resolved(parent="p1", fixed="2026-11-02T10:00:00Z", files=120, **extra):
    changed = [{"path": "src/io.py", "status": "modified", "kind": "source", "previous": None, "additions": 2,
                "deletions": 1, "patch": PATCH},
               {"path": "tests/test_io.py", "status": "modified", "kind": "test", "previous": None, "additions": 5,
                "deletions": 0, "patch": "@@ -1 +1,5 @@"}]
    return {"repo": "o/r", "fix_commit": "f" + parent, "parent": parent, "fix_committed_at": fixed,
            "changed": changed, "tree_truncated": False, "files": files, "source_files": 40, "bytes": 1000,
            "stars": 5, "fork": False, **extra}


class BuildTest(unittest.TestCase):
    def test_kind_separates_source_from_tests_vendored_and_docs(self):
        self.assertEqual(B.kind("src/app/views.py"), "source")
        self.assertEqual(B.kind("tests/test_views.py"), "test")
        self.assertEqual(B.kind("pkg/handler_test.go"), "test")
        self.assertEqual(B.kind("vendor/lib/x.go"), "other")
        self.assertEqual(B.kind("docs/conf.py"), "other")
        self.assertEqual(B.kind("README.md"), "other")
        self.assertEqual(B.kind("package-lock.json"), "other")

    def test_changed_old_lines_are_parent_line_numbers(self):
        # Context lines 10-11, the removed line is parent line 12, and the insertions hang on it.
        self.assertEqual(B.changed_old_lines(PATCH), [12])
        added_only = "@@ -5,2 +5,3 @@\n a\n+new\n b"
        self.assertEqual(B.changed_old_lines(added_only), [5])
        self.assertEqual(B.old_ranges_from_lines([3, 4, 5, 9]), [[3, 5], [9, 9]])

    def test_fix_commits_are_distinct_commit_references(self):
        adv = advisory()
        adv["references"] += ["https://github.com/o/r/commit/abcdef1234567890", "https://github.com/o/r/pull/3"]
        self.assertEqual(B.fix_commits(adv), [("o", "r", "abcdef1234567890")])

    def test_case_from_applies_the_eligibility_rules(self):
        case, reason = B.case_from(advisory(), resolved(), "2026-10-17")
        self.assertIsNone(reason)
        self.assertEqual((case["gold_files"], case["gold_lines"]), (["src/io.py"], {"src/io.py": [[12, 12]]}))
        self.assertEqual((case["language"], case["stratum"], case["fix_after_cutoff"]), ("python", "small_medium", True))
        self.assertEqual(case["description"], "Path traversal in load")
        self.assertEqual(case["fix_test_files"], ["tests/test_io.py"])
        self.assertFalse(B.case_from(advisory(), resolved(fixed="2026-10-01T00:00:00Z"), "2026-10-17")[0]["fix_after_cutoff"])
        self.assertEqual(B.case_from(advisory(), resolved(files=5000), "2026-10-17")[0]["stratum"], "large")
        self.assertIn("fork", B.case_from(advisory(), resolved(fork=True), "2026-10-17")[1])
        only_tests = resolved()
        only_tests["changed"] = only_tests["changed"][1:]
        self.assertIn("no first-party source", B.case_from(advisory(), only_tests, "2026-10-17")[1])
        self.assertEqual(B.case_from(advisory(), {"reject": "withdrawn"}, "2026-10-17"), (None, "withdrawn"))

    def test_scan_units_keep_a_later_fix_only_when_its_files_are_unchanged_in_the_snapshot(self):
        first, _ = B.case_from(advisory("GHSA-1111-1111-1111"), resolved("p1", "2026-11-02T10:00:00Z"), "2026-10-17")
        same, _ = B.case_from(advisory("GHSA-2222-2222-2222"), resolved("p2", "2026-11-05T10:00:00Z"), "2026-10-17")
        moved, _ = B.case_from(advisory("GHSA-3333-3333-3333"), resolved("p3", "2026-11-09T10:00:00Z"), "2026-10-17")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for sha, blob in (("p1", "aaa"), ("p2", "aaa"), ("p3", "bbb")):
                B.save(work / "trees" / f"{sha}.json", {"src/io.py": blob})
            units, left_out = B.scan_units([moved, same, first], work)
        self.assertEqual((len(units), left_out), (1, 1))
        self.assertEqual((units[0]["id"], units[0]["commit"]), ("GHSA-1111-1111-1111", "p1"))
        self.assertEqual([(n["id"], n["primary"]) for n in units[0]["needles"]],
                         [("GHSA-1111-1111-1111", True), ("GHSA-2222-2222-2222", False)])


class RunTest(unittest.TestCase):
    NEEDLE = {"id": "GHSA-1", "gold_lines": {"src/io.py": [[12, 12]], "src/b.py": [[40, 44]]}}

    def test_mechanical_hits_use_the_gold_file_and_a_line_tolerance(self):
        hit = R.mechanical(self.NEEDLE, [{"file": "src/io.py", "start_line": 20, "end_line": 25}])
        self.assertEqual((hit["file_hit"], hit["line_hit"]), (True, True))
        far = R.mechanical(self.NEEDLE, [{"file": "src/io.py", "start_line": 60, "end_line": 61}])
        self.assertEqual((far["file_hit"], far["line_hit"]), (True, False))
        self.assertFalse(R.mechanical(self.NEEDLE, [{"file": "src/c.py", "start_line": 12}])["file_hit"])

    def test_needle_stage_is_the_furthest_any_gold_file_got(self):
        entry = lambda **kw: {"status": "selected", "assigned": ["s1"], "read": [], "flagged": False, **kw}
        ledger = lambda **files: {"files": files}
        self.assertEqual(R.needle_stage(self.NEEDLE, None), "no_plan")
        self.assertEqual(R.needle_stage(self.NEEDLE, ledger()), "out_of_scope")
        both = {"src/io.py": entry(status="no_match", assigned=[]), "src/b.py": entry(read=[[1, 20]])}
        self.assertEqual(R.needle_stage(self.NEEDLE, {"files": both}), "lines_not_read")
        both["src/b.py"] = entry(read=[[30, 50]])
        self.assertEqual(R.needle_stage(self.NEEDLE, {"files": both}), "read_not_flagged")
        both["src/io.py"] = entry(status="no_match", assigned=[], read=[[1, 5]], flagged=True)
        self.assertEqual(R.needle_stage(self.NEEDLE, {"files": both}), "map_flagged")
        self.assertEqual(R.needle_stage(self.NEEDLE, {"files": {"src/io.py": entry(status="no_match", assigned=[])}}),
                         "not_selected")

    def test_intervals(self):
        low, high = R.wilson(36, 50)
        self.assertAlmostEqual(low, 0.583, places=2)
        self.assertAlmostEqual(high, 0.825, places=2)
        self.assertEqual(R.wilson(0, 0), [0.0, 0.0])
        low, high = R.bootstrap([0.0, 1.0] * 20, resamples=500)
        self.assertTrue(0.3 < low < 0.5 < high < 0.7)

    def test_arms_file_is_well_formed(self):
        arms = json.loads((HERE / "arms.json").read_text())
        self.assertEqual(arms["mapreduce"]["kind"], "mapreduce")
        self.assertTrue(all(arm["kind"] in ("mapreduce", "single") for arm in arms.values()))
        for name, arm in arms.items():
            for key in ("plan_from", "expand_from", "stage2_from", "reduce_from"):
                self.assertIn(arm.get(key, "mapreduce"), arms, name)
            if arm.get("files") == "gold-signals":
                # The plan's own selectors on the needles' files, batched as the frozen protocol batches them.
                # An arm may change what a worker is allowed (turns, say), never how signals become shards.
                self.assertTrue(arm.get("plan_from") and "--batch-size" not in arm.get("settings", {}), name)
            elif arm.get("files"):
                self.assertTrue(arm.get("plan_from") and arm["settings"]["--batch-size"] == "1", name)
            if arm.get("harness"):
                self.assertIn(arm["model"], R.LIST_PRICES, name)
                self.assertTrue(arm.get("effort"), f"{name}: a cc reader without an effort level does not think")
            if str(arm.get("map_context", "")).startswith("contexts/"):
                self.assertTrue((HERE / arm["map_context"]).is_file(), name)
        for file in ("configs.json", "configs-needle-shards.json", "configs-plans.json", "configs-effort.json", "configs-probes.json"):
            for name, config in json.loads((HERE / file).read_text()).items():
                for member in config["members"] + config.get("cost", []):
                    self.assertIn(member.rsplit(":", 1)[0], arms, f"{file}: {name}")

    def test_settings_are_the_frozen_protocol_unless_an_arm_replaces_one(self):
        self.assertEqual([part for pair in R.SETTINGS.items() for part in pair], R.RV.AMR_SETTINGS)
        sargs = R.SimpleNamespace(agent="agent", api_base_url="https://x/v1", model="m", output_tokens=16384,
                                  map_concurrency=16, harness_python="python3")
        plain = [str(c) for c in R.command(sargs, "snap", "art", {"kind": "mapreduce"})]
        self.assertEqual(plain, [str(c) for c in R.RV.agent_command(sargs, "snap", "art")] + R.RV.AMR_SETTINGS)
        reader = [str(c) for c in R.command(sargs, "snap", "art", {"harness": "cc", "effort": "high",
                                                                 "settings": {"--batch-size": "1"}})]
        self.assertEqual(reader[reader.index("--batch-size") + 1], "1")
        self.assertIn("http://127.0.0.1:9/v1", reader)  # a dead endpoint: only the harness's sign-in can pay
        self.assertIn("--worker-arg=high", reader)
        self.assertNotIn("https://x/v1", reader)
        # Transcripts go beside the attempt under a name realvuln.attempt_dirs does not take for an attempt.
        numbered = [str(c) for c in R.command(sargs, "snap", Path("out/attempt-2"), {"harness": "cc"})]
        self.assertIn("--worker-arg=out/transcripts-2", numbered)

    def test_list_priced_usage_counts_each_worker_record_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            usage = {"input": 1_000_000, "cached_input": 2_000_000, "output": 100_000, "cache_creation": 500_000}
            for attempt, records in (("attempt-0", {"shard-0001.json": {"execution_id": "a", "usage": usage}}),
                                     ("attempt-1", {"shard-0001.json": {"execution_id": "a", "usage": usage},
                                                    "shard-0002.json": {"reused_from": "x", "usage": usage},
                                                    "reduce-0001.json": {"execution_id": "b", "usage": usage}})):
                (out / attempt).mkdir()
                for name, data in records.items():
                    (out / attempt / name).write_text(json.dumps(data))
            got = R.usage_of(out, "claude-sonnet-5-5", 2)
            # Two distinct executions: 2 x (1M x $2 + 2M x $0.10 + 0.1M x $10 + 0.5M x $4)
            self.assertAlmostEqual(got["cost_usd"], 2 * (2.0 + 0.2 + 1.0 + 2.0))
            self.assertEqual((got["accounting"], got["output_tokens"]), ("list_price", 200_000))

    def test_a_stage2_arm_resumes_the_final_attempt_of_a_complete_source_replicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arm = {"kind": "mapreduce", "stage2_from": "first"}
            source = work / "runs" / "first" / "case-2"
            self.assertEqual(R.stage2_source(work, arm, "case", 2), (None, "first has no finished scan for it"))
            for index in (0, 1):
                (source / f"attempt-{index}").mkdir(parents=True)
                (source / f"attempt-{index}" / "plan.json").write_text("{}")
            (source / "attempt-1" / "report.json").write_text("{}")
            # An unfinished first pass would bill its remaining Map shards to the second stage.
            (source / "record.json").write_text(json.dumps({"status": "incomplete"}))
            self.assertEqual(R.stage2_source(work, arm, "case", 2),
                             (None, "first finished as 'incomplete', not complete"))
            (source / "record.json").write_text(json.dumps({"status": "complete"}))
            self.assertEqual(R.stage2_source(work, arm, "case", 2), (source / "attempt-1", None))
            (source / "attempt-1" / "report.json").unlink()
            self.assertEqual(R.stage2_source(work, arm, "case", 2),
                             (None, "first wrote no report and plan to resume"))
            (source / "attempt-1" / "report.json").write_text("{}")
            # stage2_rep pins the source replicate.
            pinned = {**arm, "stage2_rep": 2}
            self.assertEqual(R.stage2_source(work, pinned, "case", 3)[0], source / "attempt-1")
            self.assertIsNone(R.stage2_source(work, arm, "case", 3)[0])

    def test_preview_tables_start_fresh_for_each_arm(self):
        calls = []
        original = R.preview_case
        R.preview_case = lambda args, name, arm, case: calls.append(name) or [f"{name} {case['id']}"]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                arms = work / "arms.json"
                arms.write_text(json.dumps({"a": {"stage2_from": "x"}, "b": {"stage2_from": "x"}}))
                cases = work / "cases.json"
                cases.write_text(json.dumps({"cases": [{"id": "c1", "split": "dev", "order": 1}]}))
                for name in ("a", "b"):
                    (work / "previews" / name).mkdir(parents=True)
                args = R.SimpleNamespace(arms=arms, arm=["a", "b"], cases=cases, splits=["dev"], only=[], limit=0,
                                         work=work)
                R.cmd_preview(args)
                self.assertEqual((work / "previews" / "b" / "table.txt").read_text(), "b c1\n")
        finally:
            R.preview_case = original
        self.assertEqual(calls, ["a", "b"])

    def test_a_reduce_arm_replays_reduce_on_a_complete_source_every_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arm = {"kind": "mapreduce", "reduce_from": "first", "reduce_rep": 1}
            source = work / "runs" / "first" / "case-1"
            (source / "attempt-0").mkdir(parents=True)
            for name in ("plan.json", "report.json"):
                (source / "attempt-0" / name).write_text("{}")
            (source / "record.json").write_text(json.dumps({"status": "incomplete"}))
            self.assertEqual(R.reduce_source(work, arm, "case", 3),
                             (None, "first finished as 'incomplete', not complete"))
            (source / "record.json").write_text(json.dumps({"status": "complete"}))
            self.assertEqual(R.reduce_source(work, arm, "case", 3),
                             (None, "first wrote no Map findings to reduce"))
            (source / "attempt-0" / "map-findings.json").write_text("[]")
            replay = R.reduce_source(work, arm, "case", 3)[0]
            self.assertEqual(replay, source / "attempt-0")
            own = Path("out/attempt-0")
            # A retry replays the source again: a replay cannot resume.
            self.assertEqual(R.resume_args([own], None, Path("t"), replay=replay),
                             ["--plan", replay / "plan.json", "--replay-reduce", replay])

    def test_score_table_shows_findings_per_scan_and_labels_partial_costs(self):
        block = {"judged_match": {"mean": 0.5, "ci95": [0.1, 0.9]}}
        entry = lambda scope: {"repositories": 3, "scans": 9, "needles": 3, "primary": block,
                               "all_needles": block, "findings_mean": 12.3, "cost_usd_mean": 0.25,
                               "minutes_mean": 30.0, "cost_scope": scope}
        lines = R.score_table({"arms": {"full": entry("full"), "stage2": entry("stage2_and_reduce"),
                                        "reduce": entry("reduce")}})
        self.assertIn("findings/scan", lines[0])
        self.assertIn("   12.3   0.250  ", lines[1])
        self.assertIn("   12.3   0.250* ", lines[2])
        self.assertEqual(lines[4:], ["* stage2: $/scan excludes the reused Map stage",
                                     "* reduce: $/scan excludes the reused Map and Stage-2 stages"])
        self.assertEqual([R.cost_scope(a) for a in ({}, {"stage2_from": "x"}, {"reduce_from": "x"})],
                         ["full", "stage2_and_reduce", "reduce"])

    def test_resume_args_start_a_stage2_arm_from_its_source_and_retry_from_its_own_attempt(self):
        source, own, task = Path("src/attempt-1"), Path("out/attempt-0"), Path("out/task.txt")
        self.assertEqual(R.resume_args([], None, task, stage2=source),
                         ["--plan", source / "plan.json", "--resume-from", source])
        self.assertEqual(R.resume_args([own], None, task, stage2=source),
                         ["--plan", own / "plan.json", "--resume-from", own])
        self.assertEqual(R.resume_args([], Path("p.json"), task), ["--plan", Path("p.json")])
        self.assertEqual(R.resume_args([], None, task), ["--task-file", task])
        self.assertEqual(R.resume_args([own], None, task, expand=source),
                         ["--plan", source / "plan.json", "--resume-from", source, "--expand-coverage"])

    def test_the_stage2_arm_keeps_the_map_settings_of_its_source(self):
        arms = json.loads((HERE / "arms.json").read_text())
        for name, arm in arms.items():
            if not arm.get("stage2_from"):
                continue
            source = arms[arm["stage2_from"]]
            # Every escalation flag takes a value; Reduce settings do not touch the first pass.
            def first_pass(spec):
                extra, kept = list(spec.get("extra", [])), []
                while extra:
                    flag = extra.pop(0)
                    if flag.startswith("--escalate-"):
                        extra.pop(0)
                    elif not flag.startswith("--reduce-"):
                        kept.append(flag)
                return kept
            self.assertEqual(first_pass(arm), first_pass(source), name)
            self.assertEqual((arm.get("settings"), arm.get("output_tokens"), arm.get("agent"), arm.get("model")),
                             (source.get("settings"), source.get("output_tokens"), source.get("agent"),
                              source.get("model")), name)
            self.assertFalse(arm.get("plan_from") or arm.get("expand_from") or arm.get("files"), name)

    FAKE_AGENT = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
art = Path(argv[argv.index("--artifacts") + 1])
art.mkdir()
(art / "argv.json").write_text(json.dumps({"argv": argv, "key": os.environ.get("AGENT_CODE_API_KEY"),
                                           "sail": os.environ.get("SAIL_API_KEY")}))
row = {"shard_id": "shard-0052", "path": "pkg/a.py", "tier": "stage1_finding", "lens": "boundary",
       "inlined": "full", "prompt_chars": 4000, "approx_tokens": 1000,
       "related_inlined": [{"path": "pkg/c.py", "name": "load", "first_line": 3, "last_line": 9}]}
(art / "escalation-preview.json").write_text(json.dumps({
    "shards": [row, {**row, "shard_id": "shard-0053", "lens": "lifecycle_complexity"},
               {**row, "shard_id": "shard-0054", "path": "pkg/b.py", "tier": "neighbor", "inlined": "partial"}],
    "shard_count": 3, "approx_prompt_tokens": 3000,
    "not_selected": [{"path": "pkg/c.py", "tier": "selector_density"}]}))
"""

    def test_a_preview_renders_stage_two_against_a_dead_endpoint_without_a_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            agent = tmp / "bin" / "agent-fake"
            agent.parent.mkdir()
            agent.write_text(self.FAKE_AGENT)
            agent.chmod(0o755)
            work = tmp / "work"
            source = work / "runs" / "first" / "case-1"
            (source / "attempt-0").mkdir(parents=True)
            for name in ("plan.json", "report.json"):
                (source / "attempt-0" / name).write_text("{}")
            (source / "record.json").write_text(json.dumps({"status": "complete"}))
            context = tmp / "context.txt"
            context.write_text("repository notes")
            arm = {"kind": "mapreduce", "stage2_from": "first", "stage2_rep": 1, "agent": "agent-fake",
                   "extra": ["--escalate-top", "12", "--escalate-lenses", "2"], "map_context": str(context)}
            args = R.SimpleNamespace(work=work, snapshots=tmp / "snaps", which="vulnerable", agent="agent-fake",
                                     bin=agent.parent, model="m", output_tokens=65536, map_concurrency=16,
                                     retries=0, api_key_env="SAIL_API_KEY", single_turns=84,
                                     harness_python="python3", api_base_url="https://billed.example/v1")
            old = os.environ.get("SAIL_API_KEY")
            os.environ["SAIL_API_KEY"] = "secret"
            try:
                lines = R.preview_case(args, "second", arm, {"id": "case"})
                # A second preview replaces the first one's directory.
                self.assertEqual(R.preview_case(args, "second", arm, {"id": "case"}), lines)
            finally:
                if old is None:
                    os.environ.pop("SAIL_API_KEY")
                else:
                    os.environ["SAIL_API_KEY"] = old
            out = work / "previews" / "second" / "case-1" / "preview"
            sent = json.loads((out / "argv.json").read_text())
            argv = sent["argv"]
            self.assertEqual(argv[argv.index("--api-base-url") + 1], R.DEAD_ENDPOINT)
            self.assertEqual((sent["key"], sent["sail"]), ("unused", None))
            self.assertIn("--escalate-preview", argv)
            self.assertEqual(argv[argv.index("--resume-from") + 1], str(source / "attempt-0"))
            self.assertEqual(argv[argv.index("--plan") + 1], str(source / "attempt-0" / "plan.json"))
            self.assertEqual(argv[argv.index("--map-context-file") + 1], str(context))
            self.assertEqual(list(work.glob("runs/second*")), [])
            self.assertEqual(list(work.rglob("record.json")), [source / "record.json"])
            self.assertIn("   1 shard-0052 stage1_finding   boundary             full", lines[2])
            self.assertEqual(lines[3], "     related code: pkg/c.py:3-9 load")
            self.assertIn("   1 shard-0053", lines[4])
            self.assertIn("   2 shard-0054 neighbor", lines[5])
            self.assertEqual(lines[6], "     related code: pkg/c.py:3-9 load")
            self.assertIn("Stage-2 shards: 3 over 2 files", lines[7])
            self.assertEqual(lines[8], "Left out by the cap: pkg/c.py (selector_density)")
            # No finished source: nothing runs.
            self.assertIsNone(R.preview_case(args, "second", {**arm, "stage2_from": "none"}, {"id": "case"}))

    def test_file_plan_assigns_whole_files_and_keeps_the_plan_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            base = out / "plan.json"
            base.write_text(json.dumps({"version": 1, "task": "t", "task_sha256": "h", "snapshot_sha256": "s",
                                        "max_file_bytes": 1000000,
                                        "decomposition": {"selectors": [{"id": "rule-1"}], "limitations": "x"}}))
            plan = json.loads(R.file_plan(base, ["a/b.py", "c.go"], out).read_text())
            self.assertEqual((plan["task_sha256"], plan["snapshot_sha256"]), ("h", "s"))
            selectors = plan["decomposition"]["selectors"]
            self.assertEqual([s["path_prefix"] for s in selectors], ["a/b.py", "c.go"])
            self.assertEqual(selectors[0]["matcher"], {"kind": "lexical", "pattern": "\\A"})


def scored(arm, rep, case, needle, verdict, primary=True, cost=1.0, line_hit=False):
    return {"arm": arm, "rep": rep, "case": case, "needle": needle, "primary": primary, "verdict": verdict,
            "cost_usd": cost, "seconds": 60, "line_hit": line_hit}


class SignalPlanTest(unittest.TestCase):
    def test_signal_plan_keeps_the_selectors_that_matched_the_given_files(self):
        selector = lambda name: {"id": name, "purpose": name, "languages": [],
                                 "matcher": {"kind": "lexical", "pattern": name}}
        signal = lambda name, path, line, span: {"selector_id": name, "file": path, "line": line, "byte_range": span}
        with tempfile.TemporaryDirectory() as tmp:
            base, out = Path(tmp) / "attempt-0", Path(tmp) / "out"
            base.mkdir()
            out.mkdir()
            (base / "plan.json").write_text(json.dumps({"task": "t", "snapshot_sha256": "s", "decomposition": {
                "selectors": [selector("a"), selector("b"), selector("c"), selector("empty")], "limitations": "l"}}))
            (base / "shards.json").write_text(json.dumps([
                {"id": "shard-0000", "signals": [signal("a", "gold.py", 3, [10, 14]), signal("a", "two.py", 1, [0, 4]),
                                                 signal("b", "other.py", 2, [5, 9])]},
                # `empty` matched the empty string twice on one line of gold.py: it matched it everywhere.
                {"id": "shard-0001", "signals": [signal("empty", "gold.py", 7, [40, 40]),
                                                 signal("empty", "gold.py", 7, [41, 41]),
                                                 signal("c", "gold.py", 1, [0, 0])]}]))
            plan = json.loads(R.signal_plan(base, ["gold.py", "two.py"], out).read_text())
            note = json.loads((out / "plan-signals-note.json").read_text())
            self.assertIsNone(R.signal_plan(base, ["unmatched.py"], out))
        got = [(s["id"], s["path_prefix"], s["matcher"]["pattern"]) for s in plan["decomposition"]["selectors"]]
        self.assertEqual(got, [("a", "gold.py", "a"), ("a.f2", "two.py", "a"), ("c", "gold.py", "c")])
        self.assertEqual((plan["task"], plan["snapshot_sha256"]), ("t", "s"))
        self.assertEqual(note["left_out"], ["empty"])


class AnalyzeTest(unittest.TestCase):
    ROWS = [
        scored("mapreduce", 1, "r1", "n1", "no_match"), scored("mapreduce", 1, "r1", "n1b", "match", primary=False),
        scored("mapreduce", 1, "r2", "n2", "match"), scored("mapreduce", 1, "r3", "n3", "other_anchor"),
        scored("mr-rerun", 1, "r1", "n1", "match", cost=0.5),
        scored("mr-rerun", 1, "r1", "n1b", "no_match", primary=False, cost=0.5),
        scored("mr-rerun", 1, "r2", "n2", "no_match", cost=0.5),
        scored("mr-full", 1, "r1", "n1", "match", cost=0.25),
    ]

    def test_a_universe_counts_repositories_a_member_never_scanned_as_misses(self):
        scans = A.index(self.ROWS)
        rerun = {"members": ["mr-rerun:1"]}
        # mr-rerun has no scan of r3. Without a universe r3 is left out; with one it is a miss that cost nothing.
        self.assertEqual(sorted(A.evaluate(scans, rerun)), ["r1", "r2"])
        fixed = A.evaluate(scans, rerun, scans[("mapreduce", 1)])
        self.assertEqual(sorted(fixed), ["r1", "r2", "r3"])
        self.assertFalse(fixed["r3"]["needles"]["n3"]["match"])
        self.assertEqual((fixed["r3"]["cost"], fixed["r3"]["covered"], fixed["r1"]["covered"]), (0, False, True))
        self.assertAlmostEqual(A.summarize(fixed)["primary_match"]["mean"], round(1 / 3, 4))
        self.assertEqual(A.summarize(fixed)["covered"], 2)

    def test_the_sign_test_is_exact_and_two_sided(self):
        self.assertEqual(A.sign_test(0, 0), 1.0)
        self.assertEqual(A.sign_test(5, 0), 0.0625)
        self.assertEqual(A.sign_test(0, 5), 0.0625)
        self.assertEqual(A.sign_test(3, 1), 0.625)

    def test_a_configuration_pools_reports_and_sums_cost(self):
        scans = A.index(self.ROWS)
        plain = A.evaluate(scans, {"members": ["mapreduce:1"]})
        self.assertEqual(sorted(plain), ["r1", "r2", "r3"])
        self.assertEqual(A.per_repo(plain, "match", "primary"), {"r1": 0.0, "r2": 1.0, "r3": 0.0})
        self.assertEqual(A.per_repo(plain, "lenient", "primary")["r3"], 1.0)
        self.assertEqual(A.per_repo(plain, "match", "all")["r1"], 0.5)
        twice = A.evaluate(scans, {"members": ["mapreduce:1", "mr-rerun:1"]})
        # Only the repositories every member scanned; a needle is found if any member found it.
        self.assertEqual(sorted(twice), ["r1", "r2"])
        self.assertEqual(A.per_repo(twice, "match", "all"), {"r1": 1.0, "r2": 1.0})
        self.assertEqual(twice["r1"]["cost"], 1.5)
        full = A.evaluate(scans, {"members": ["mr-full:1"], "cost": ["mapreduce:1", "mr-full:1"]})
        self.assertEqual((sorted(full), full["r1"]["cost"]), (["r1"], 1.25))

    def test_comparison_is_paired_on_shared_repositories(self):
        scans = A.index(self.ROWS)
        plain = A.evaluate(scans, {"members": ["mapreduce:1"]})
        twice = A.evaluate(scans, {"members": ["mapreduce:1", "mr-rerun:1"]})
        paired = A.compare(plain, twice)["primary_match"]
        self.assertEqual((paired["repositories"], paired["first"], paired["second"]), (2, 0.5, 1.0))
        self.assertEqual((paired["second_better"], paired["first_better"]), (1, 0))


class SecurityModelTest(unittest.TestCase):
    PLAN = {"decomposition": {"selectors": [{"id": "rule-1", "purpose": "Locate path joins (CWE-22) in extraction"},
                                            {"id": "rule-2", "purpose": "Locate auth checks"}],
                              "limitations": "Lexical only; does not prove CWE 79 taint flow."}}

    def test_plan_context_lists_purposes_without_weakness_numbers(self):
        text = M.plan_context(self.PLAN)
        self.assertIn("- rule-1: Locate path joins in extraction", text)
        self.assertIn("What the plan does not cover: Lexical only; does not prove taint flow.", text)
        self.assertNotIn("CWE", text)
        # A written model keeps its line breaks; only the gap a removed identifier leaves is closed.
        self.assertEqual(M.scrub("### 1. What\n- uses (CWE-22)  checks\n\n\n\n### 2. Entry"),
                         "### 1. What\n- uses checks\n\n### 2. Entry")

    def test_digest_shows_layout_plan_and_sample_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text("x\n")
            (root / "README.md").write_text("# Demo\nA tool.\n")
            shards = [{"id": "s1", "signals": [{"file": "src/a.py", "line": 3, "selector_id": "rule-1",
                                               "evidence": "os.path.join(root, name)"}] * 15}]
            text = M.digest(self.PLAN, shards, root)
        self.assertIn("LAYOUT (2 files", text)
        self.assertIn("# Demo", text)
        self.assertEqual(text.count("os.path.join(root, name)"), 10)


def write_shard(art, name, execution_id, output_tokens, **fields):
    art.mkdir(parents=True, exist_ok=True)
    (art / name).write_text(json.dumps({"execution_id": execution_id, "usage": {"input": 0, "cached_input": 0,
                                                                                 "output": output_tokens}, **fields}))


class SpendTest(unittest.TestCase):
    MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017"

    def test_spend_counts_unfinished_scans_and_each_invocation_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            run = work / "runs" / "mapreduce" / "case-1"
            write_shard(run / "attempt-0", "shard-0000.json", "a", 1_000_000)
            write_shard(run / "attempt-0", "shard-0001.json", "b", 1_000_000)
            # A resumed attempt copies a finished record forward and names its source; a fresh one has a new ID.
            write_shard(run / "attempt-1", "shard-0000.json", "a", 1_000_000, reused_from="attempt-0")
            write_shard(run / "attempt-1", "shard-0002.json", "c", 1_000_000)
            # A model on a subscription is not billed.
            write_shard(work / "runs" / "probe-haiku" / "case-1" / "attempt-0", "shard-0000.json", "d", 1_000_000)
            spend = R.Spend(work, {"mapreduce": {}, "probe-haiku": {"model": "claude-haiku-5-5"}}, self.MODEL)
            # A million output tokens of the scanner cost $0.22.
            self.assertAlmostEqual(spend.of(run), 0.66)
            self.assertAlmostEqual(spend.total(), 0.66)
            self.assertAlmostEqual(spend.of(run), R.RV.amr_cost(R.RV.attempt_dirs(run), self.MODEL)["cost_usd"])
            self.assertFalse((run / "record.json").exists())  # nothing finished, and the spend is still seen
            write_shard(run / "attempt-1", "shard-0003.json", "e", 1_000_000)
            self.assertAlmostEqual(spend.total(), 0.88)

    def test_over_budget_stops_everything_at_the_campaign_cap_counting_a_reserve(self):
        spend = {"a": 4.0, "b": 3.0, "done": 2.0}
        self.assertEqual(R.over_budget(spend, ["a", "b"], {}, 10.0, 0, 0, 0.4), {})
        stopped = R.over_budget(spend, ["a", "b"], {}, 10.0, 0, 0, 0.5)
        self.assertEqual(set(stopped), {"a", "b"})
        self.assertEqual(R.over_budget(spend, ["a", "b"], {}, 0, 0, 0, 0.5), {})

    def test_over_budget_stops_one_scan_over_its_own_cap_or_with_too_large_a_plan(self):
        spend = {"a": 4.0, "b": 1.0, "c": 0.1}
        stopped = R.over_budget(spend, ["a", "b", "c"], {"a": 50, "b": 60, "c": 29448}, 100.0, 3.0, 2000, 0.5)
        self.assertEqual(set(stopped), {"a", "c"})
        self.assertIn("per-scan cap", stopped["a"])
        self.assertIn("29448 shards", stopped["c"])

    def test_a_stopped_replicate_is_not_launched_again(self):
        guard = R.Guard(R.SimpleNamespace(work=Path("."), model=self.MODEL, map_concurrency=16, max_spend=0,
                                          max_scan_spend=0, max_shards=0), {})
        guard.stopped[Path("x")] = "over"
        self.assertEqual(guard.launch(Path("x"), ["false"], "/dev/null", {}), 75)


class MapStageTest(unittest.TestCase):
    def test_parse_findings_reads_the_object_inside_a_fenced_reply(self):
        reply = 'Notes {not json}.\n```json\n{"findings": [{"file": "a.py", "line_range": [3, 9], "cwe": "CWE-22", ' \
                '"title": "t", "root_cause": "uses {braces}"}, {"no": "file"}]}\n```'
        rows = MS.parse_findings(reply)
        self.assertEqual([(r["file"], r["start_line"], r["end_line"]) for r in rows], [("a.py", 3, 9)])
        self.assertEqual(MS.parse_findings("nothing here"), [])
        self.assertEqual(MS.parse_findings(None), [])

    def scan(self, tmp, records):
        """A replicate whose plan queued three shards: two for gold.py, one for other.py."""
        snapshot, run = Path(tmp) / "snap", Path(tmp) / "run"
        snapshot.mkdir()
        art = run / "attempt-0"
        art.mkdir(parents=True)
        (art / "shards.json").write_text(json.dumps([
            {"id": "shard-0000", "signals": [{"file": "gold.py", "line": 5}]},
            {"id": "shard-0001", "signals": [{"file": "gold.py", "line": 40}, {"file": "other.py", "line": 1}]},
            {"id": "shard-0002", "signals": [{"file": "other.py", "line": 9}]}]))
        for name, record in records.items():
            (art / f"{name}.json").write_text(json.dumps(record))
        return MS.shard_table(run, snapshot), snapshot

    def test_needle_row_tells_planned_read_and_reached_apart(self):
        needle = {"gold_lines": {"gold.py": [[20, 22]]}}
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = (Path(tmp) / "snap").resolve()
            read = lambda first, last: [{"path": str(snapshot / "gold.py"), "first_line": first, "last_line": last}]
            reply = '{"findings": [{"file": "gold.py", "line_range": [20, 21], "title": "t"}]}'
            table, _ = self.scan(tmp, {
                "shard-0000": {"outcome": "accepted", "reads": read(1, 30), "response": reply},
                "shard-0002": {"outcome": "turn_limit", "reads": read(15, 25), "response": reply}})
        row = MS.needle_row(needle, table, finished=False)
        # One of the two shards queued for gold.py finished, and it read the lines: read, but not yet reached.
        self.assertEqual((row["planned"], row["lines_read"], row["readers"], row["state"]),
                         (True, True, 1, "censored"))
        self.assertEqual((row["gold_shards"], row["gold_accepted"]), (2, 1))
        self.assertEqual(MS.needle_row(needle, table, finished=True)["state"], "reached")
        # Findings are taken from shards that finished only.
        self.assertEqual(sum(len(s["findings"]) for s in table.values()), 1)
        elsewhere = MS.needle_row({"gold_lines": {"absent.py": [[1, 2]]}}, table, finished=False)
        self.assertEqual((elsewhere["planned"], elsewhere["state"]), (False, "not_planned"))
        self.assertEqual(MS.needle_row(needle, None, finished=False)["state"], "no_plan")

    def test_a_later_attempt_keeps_an_accepted_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            table, snapshot = self.scan(tmp, {"shard-0000": {"outcome": "accepted", "response": '{"findings": []}'}})
            run = Path(tmp) / "run"
            later = run / "attempt-1"
            later.mkdir()
            (later / "shards.json").write_text((run / "attempt-0" / "shards.json").read_text())
            (later / "shard-0000.json").write_text(json.dumps({"outcome": "turn_limit"}))
            (later / "shard-0001.json").write_text(json.dumps({"outcome": "accepted", "response": "{}"}))
            table = MS.shard_table(run, snapshot)
        self.assertEqual([table[f"shard-000{i}"]["outcome"] for i in range(3)], ["accepted", "accepted", None])

    def test_rates_count_a_repository_once(self):
        rows = [{"case": "a", "hit": True}, {"case": "a", "hit": False}, {"case": "b", "hit": True}]
        result = MS.rate(rows, lambda r: r["hit"], primary=False)
        self.assertEqual((result["mean"], result["hits"], result["needles"], result["repositories"]),
                         (0.75, 2, 3, 2))
        self.assertIsNone(MS.rate([], lambda r: True, primary=True))


class RereadSimTest(unittest.TestCase):
    STATS = {"a.py": {"signals": 9, "readers": 1, "findings": 0},
             "b.py": {"signals": 4, "readers": 5, "findings": 2},
             "c.py": {"signals": 4, "readers": 0, "findings": 0},
             "d.py": {"signals": 1, "readers": 3, "findings": 0}}

    def test_rankings_order_files_by_what_the_first_pass_recorded(self):
        self.assertEqual(RS.ranking(self.STATS, "signals"), ["a.py", "b.py", "c.py", "d.py"])
        # Quiet: read by a finished worker and not flagged. c.py was never read and b.py was flagged.
        self.assertEqual(RS.ranking(self.STATS, "quiet-signals"), ["a.py", "d.py"])
        self.assertEqual(RS.ranking(self.STATS, "readers"), ["b.py", "d.py", "a.py", "c.py"])
        self.assertEqual(RS.ranking(self.STATS, "flagged-first"), ["b.py", "a.py", "c.py", "d.py"])
        self.assertEqual(RS.rank_of(["a.py", "b.py", "c.py"], {"c.py": [[1, 2]], "b.py": [[3, 4]]}), 2)
        self.assertIsNone(RS.rank_of(["a.py"], {"z.py": [[1, 2]]}))

    def test_a_reread_finds_a_missed_needle_only_if_routed_and_recognised(self):
        needle = lambda case, base, reader, rank: {
            "case": case, "base": base, "reader": reader, "candidates": 10,
            "ranks": {rule: rank for rule in RS.RULES}}
        needles = [needle("r1", True, False, None),   # the first pass has it
                   needle("r1", False, True, 3),      # routed within 5 and the reader sees it
                   needle("r2", False, True, 8),      # the reader sees it, but only a re-read of 8 files reaches it
                   needle("r3", False, False, 1)]     # routed first, and the reader misses it
        out = RS.simulate(needles, [5, 10])
        self.assertEqual(out["first_pass"]["found"], 1)
        self.assertEqual(out["ceiling"]["found"], 3)
        self.assertEqual([out["signals"][n]["found"] for n in (5, 10)], [2, 3])
        # Without the first pass's Map stage, the needle only the first pass has is lost.
        self.assertEqual([out["signals_alone"][n]["found"] for n in (5, 10)], [1, 2])
        # A repository counts once: r1 has both needles at 5 files, r2 and r3 have none.
        self.assertAlmostEqual(out["signals"][5]["rate"], round((1 + 0 + 0) / 3, 4))
        # A random 5 of 10 files reaches each recognised needle half the time.
        self.assertAlmostEqual(out["random"][5]["found"], 2.0)


class SignalFilesTest(unittest.TestCase):
    def test_files_are_ranked_by_selector_matches(self):
        signal = lambda name, path, line, span: {"selector_id": name, "file": path, "line": line, "byte_range": span}
        with tempfile.TemporaryDirectory() as tmp:
            base, out = Path(tmp) / "attempt-0", Path(tmp) / "out"
            base.mkdir()
            out.mkdir()
            (base / "plan.json").write_text(json.dumps({"task": "t", "decomposition": {"selectors": []}}))
            (base / "shards.json").write_text(json.dumps([
                {"id": "shard-0000", "signals": [
                    signal("a", "busy.py", 1, [0, 4]), signal("a", "busy.py", 2, [9, 13]),
                    signal("b", "busy.py", 1, [0, 2]), signal("a", "busy.py", 1, [5, 8]),  # the same line and rule
                    signal("a", "z.py", 4, [0, 4]), signal("a", "m.py", 4, [0, 4]),
                    signal("a", ".ci/hidden.py", 1, [0, 4]), signal("a", ".ci/hidden.py", 2, [9, 13])]},
                # `empty` matched the empty string everywhere, so it would rank files by their length.
                {"id": "shard-0001", "signals": [signal("empty", "long.py", line, [at, at])
                                                 for line in (1, 2, 3, 4, 5) for at in (line * 10, line * 10 + 1)]}]))
            self.assertEqual(R.signal_counts(base), {"busy.py": 3, "z.py": 1, "m.py": 1, ".ci/hidden.py": 2})
            # A plan's path prefix cannot name a file under a dot directory; ties go by path.
            self.assertEqual(R.signal_files(base, 1, 30), ["busy.py", "m.py", "z.py"])
            self.assertEqual(R.signal_files(base, 2, 3), ["m.py", "z.py"])
            plan = json.loads(R.file_plan(base / "plan.json", R.signal_files(base, 2, 3), out, 2).read_text())
            note = json.loads((out / "plan-files-note.json").read_text())
        self.assertEqual([(s["id"], s["path_prefix"]) for s in plan["decomposition"]["selectors"]],
                         [("file-2", "m.py"), ("file-3", "z.py")])
        self.assertEqual(note, {"first_rank": 2, "files": ["m.py", "z.py"]})
        # The simulation ranks by the same rule.
        stats = {"busy.py": {"signals": 3}, "z.py": {"signals": 1}, "m.py": {"signals": 1},
                 ".ci/hidden.py": {"signals": 2}, "read-only.py": {"signals": 0}}
        self.assertEqual(RS.ranking(stats, "signals"), ["busy.py", "m.py", "z.py"])

    def test_flagged_files_are_the_ones_a_first_stage_wrote_findings_in(self):
        reply = lambda *files: json.dumps({"findings": [{"file": f, "line_range": [1, 2], "title": "t"}
                                                        for f in files]})
        with tempfile.TemporaryDirectory() as tmp:
            snapshot, run = Path(tmp) / "snapshot", Path(tmp) / "runs" / "cheap" / "case-1"
            (snapshot / "src").mkdir(parents=True)
            for name in ("a.py", "b.py", "c.py"):
                (snapshot / "src" / name).write_text("x = 1\n")
            art = run / "attempt-0"
            art.mkdir(parents=True)
            (art / "shards.json").write_text(json.dumps([
                {"id": f"shard-000{n}", "signals": [{"file": "src/a.py", "selector_id": "s", "line": n}]}
                for n in range(3)]))
            (art / "shard-0000.json").write_text(json.dumps(
                {"outcome": "accepted", "response": reply("src/b.py", "src/a.py", "gone.py")}))
            (art / "shard-0001.json").write_text(json.dumps({"outcome": "accepted", "response": reply("src/b.py")}))
            # A shard that was not accepted contributes no finding, as in a scan.
            (art / "shard-0002.json").write_text(json.dumps({"outcome": "failed", "response": reply("src/c.py")}))
            self.assertEqual(R.flagged_files([run], snapshot, 1, 32), ["src/b.py", "src/a.py"])
            self.assertEqual(R.flagged_files([run], snapshot, 2, 2), ["src/a.py"])

    def test_a_file_range_names_at_most_one_plan_of_files(self):
        self.assertEqual(R.file_range("signals:30"), (1, 30))
        self.assertEqual(R.file_range("signals:11-30"), (11, 30))
        self.assertEqual(R.file_range("flagged:cheap+other:33-64"), (33, 64))
        for bad in ("signals:0", "signals:5-3", "signals:1-33", "signals:40"):
            with self.assertRaises(ValueError):
                R.file_range(bad)

    def test_tokens_are_priced_by_the_model_that_spent_them(self):
        usage = {"input": 1_000_000, "cached_input": 2_000_000, "output": 100_000, "cache_creation": 500_000}
        deepseek = "deepseek-ai/DeepSeek-V4.1-Flash-1017"
        self.assertAlmostEqual(R.dollars(usage, deepseek), 0.07 + 0.01 + 0.022)
        self.assertAlmostEqual(R.dollars(usage, "claude-fable-5-2"), 8.0 + 0.4 + 4.0 + 8.0)
        self.assertEqual(R.dollars(None, deepseek), 0)


class LiveRereadTest(unittest.TestCase):
    def test_a_needle_counts_once_a_file_at_its_rank_or_better_flagged_it(self):
        needle = lambda case, base, found: {"case": case, "base": base, "found_rank": found}
        needles = [needle("r1", True, None),   # the first pass has it, the re-read does not
                   needle("r1", False, 3),     # the shard for the third file flagged it
                   needle("r2", False, 12),    # found, but only once twelve files are read
                   needle("r3", True, 1),      # both
                   needle("r4", False, None)]  # neither
        out = RS.live(needles, [5, 20])
        self.assertEqual(out["first_pass"]["found"], 2)
        self.assertEqual([out["reread_alone"][n]["found"] for n in (5, 20)], [2, 3])
        self.assertEqual([out["with_first_pass"][n]["found"] for n in (5, 20)], [3, 4])
        # A repository counts once: r1 holds two needles, both found with the first pass at five files.
        self.assertAlmostEqual(out["with_first_pass"][5]["rate"], round((1 + 0 + 1 + 0) / 4, 4))
        self.assertAlmostEqual(out["reread_alone"][5]["rate"], round((0.5 + 0 + 1 + 0) / 4, 4))


class EscalateTest(unittest.TestCase):
    def test_a_second_reader_only_sees_the_files_stage_one_flagged(self):
        def row(arm, needle, verdict, file_hit=False, primary=True):
            return {"arm": arm, "rep": 1, "case": needle, "needle": needle, "primary": primary, "verdict": verdict,
                    "file_hit": file_hit, "line_hit": False}
        rows = [row("mapreduce", n, "no_match", primary=n != "d") for n in "abcd"]
        rows += [row("cheap", "a", "match", True),              # stage 1 has it
                 row("cheap", "b", "different_defect", True),   # flagged the file, described something else
                 row("cheap", "c", "no_match"),                 # never wrote anything in the file
                 row("cheap", "d", "no_match", True, primary=False)]
        rows += [row("probe", "a", "no_match"), row("probe", "b", "match"), row("probe", "c", "match"),
                 row("probe", "d", "match", primary=False)]
        out = E.escalate(rows, ("mapreduce", 1), {("cheap", 1)}, ["probe"])
        primary = out["primary"]
        self.assertEqual((primary["needles"], primary["stage1_match"], primary["stage1_finding_in_a_needle_file"]),
                         (3, 1, 2))
        # b is rescued: its file was flagged and the second reader sees the flaw. c is not: nothing sent it there.
        self.assertEqual(primary["readers"]["probe"]["with_stage1"], 2)
        self.assertEqual(primary["readers"]["probe"]["with_stage1_if_every_needle_file_were_read"], 3)
        self.assertEqual(out["all_needles"]["readers"]["probe"]["with_stage1"], 3)


class SecondPassTest(unittest.TestCase):
    def test_the_second_pass_reads_only_what_the_first_pass_lost(self):
        shard = lambda accepted, cost=1.0: {"accepted": accepted, "cost": cost}
        first = {"s1": shard(True), "s2": shard(False), "s3": shard(False)}
        deep = {"s1": shard(True, 2.0), "s2": shard(True, 2.0), "s3": shard(True, 2.0)}
        again = {"s1": shard(True), "s2": shard(True), "s3": shard(True)}
        needle = lambda case, a, d, b: {"case": case, "first": first, "deep": deep, "again": again,
                                        "flags": {"first": set(a), "deep": set(d), "again": set(b)}}
        needles = [needle("r1", ["s1"], [], []),          # the first pass has it
                   needle("r2", [], ["s2"], []),          # in a shard the first pass lost: the second pass finds it
                   needle("r3", [], ["s1"], ["s1"]),      # the deep run sees it in a shard the first pass kept:
                   needle("r4", [], [], [])]              #   not the second pass's to find, but a re-run can
        out = SP.compare(needles, orders=400)
        self.assertEqual((out["first"], out["first_plus_second_pass"], out["first_plus_whole_rerun"]), (1, 2, 2))
        self.assertEqual(out["shards_lost_in_first_pass"], 8)
        # The pass pays for two lost shards at the deep price, 4.0; a re-run buys every shard for that.
        self.assertEqual(out["mean_cost_second_pass_usd"], 4.0)
        self.assertAlmostEqual(out["first_plus_matched_rerun"], 2.0)

    def test_a_matched_rerun_buys_only_what_the_budget_covers(self):
        import random
        again = {f"s{n}": 1.0 for n in range(10)}
        rng = random.Random(1)
        self.assertEqual(SP.matched_rerun(True, again, set(), 0.0, 50, rng), 1.0)
        self.assertEqual(SP.matched_rerun(False, again, {"s0"}, 0.0, 50, rng), 0.0)
        # One shard of ten holds the needle and the money buys three: about three chances in ten.
        self.assertAlmostEqual(SP.matched_rerun(False, again, {"s0"}, 3.0, 4000, rng), 0.3, delta=0.03)


if __name__ == "__main__":
    unittest.main()
