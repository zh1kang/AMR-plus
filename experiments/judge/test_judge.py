"""Offline checks of the judge: python3 -m unittest evals/judge/test_judge.py. No model calls."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import judge as J  # noqa: E402


class Fake:
    """A backend that answers from a list and counts its calls."""

    name = "fake:model"

    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def ask(self, prompt):
        self.calls += 1
        return self.replies.pop(0), {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.001}


def snapshot(root):
    (root / "app").mkdir(parents=True)
    (root / "app" / "views.py").write_text("\n".join(f"line {n}" for n in range(1, 201)) + "\n")
    (root / "app" / "other.py").write_text("x = 1\n")
    return root


TARGET = {"id": "t-1", "description": "SQL injection in user_view via the user_id parameter", "detail": "",
          "cwe": ["CWE-89"], "files": ["app/views.py"], "lines": {"app/views.py": [[74, 76]]},
          "function": "user_view", "patch": ""}


class JudgeTest(unittest.TestCase):
    def test_parse_verdict_accepts_braces_in_the_reason_and_rejects_unknown_findings(self):
        text = 'thinking... {"verdict": "match", "finding": "F2", "reason": "the DELETE /group/{code} handler"}'
        self.assertEqual(J.parse_verdict(text, {"F1", "F2"})["finding"], "F2")
        self.assertIsNone(J.parse_verdict(text, {"F1"}))
        self.assertIsNone(J.parse_verdict('{"verdict": "maybe", "finding": null}', {"F1"}))
        none = J.parse_verdict('{"verdict": "no_match", "finding": "F1", "reason": "x"}', {"F1"})
        self.assertEqual((none["verdict"], none["finding"]), ("no_match", None))
        self.assertIsNone(J.parse_verdict("no JSON here", {"F1"}))

    def test_excerpt_numbers_lines_and_marks_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = snapshot(Path(tmp))
            text = J.excerpt(root, "app/views.py", [[10, 11], [50, 50]], 1, 20)
            self.assertIn("    9  line 9", text)
            self.assertIn("   12  line 12", text)
            self.assertIn("   ...", text)
            self.assertIn("   51  line 51", text)
            self.assertNotIn("line 13", text)
            self.assertEqual(J.excerpt(root, "missing.py", [[1, 2]], 1, 20), "(file not in the snapshot)")

    def test_rank_puts_findings_in_the_target_file_first_nearest_first(self):
        findings = J.with_ids([
            {"file": "app/other.py", "start_line": 1, "end_line": 1, "cwe": "CWE-89", "title": "user_view SQL"},
            {"file": "app/views.py", "start_line": 150, "end_line": 152, "cwe": "CWE-79", "title": "xss"},
            {"file": "app/views.py", "start_line": 70, "end_line": 80, "cwe": "CWE-20", "title": "raw query"},
        ])
        self.assertEqual([f["id"] for f in J.rank(TARGET, findings)], ["F3", "F2", "F1"])

    def test_judge_caches_by_prompt_and_skips_the_model_for_an_empty_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = snapshot(Path(tmp) / "snap")
            cache = Path(tmp) / "cache"
            findings = [{"file": "app/views.py", "start_line": 74, "end_line": 76, "cwe": "CWE-943", "title": "raw"}]
            model = Fake(['{"verdict": "match", "finding": "F1", "reason": "same query"}'])
            first = J.judge(TARGET, findings, root, model, cache)
            second = J.judge(TARGET, findings, root, model, cache)
            self.assertEqual((first["verdict"], second["verdict"], model.calls), ("match", "match", 1))
            self.assertEqual(first["finding_ref"]["start_line"], 74)
            empty = J.judge(TARGET, [], root, model, cache)
            self.assertEqual((empty["verdict"], empty["judged"], model.calls), ("no_match", False, 1))
            self.assertEqual(J.spend([first, empty]), (0.001, 0))

    def test_an_unparseable_reply_is_an_error_and_is_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = snapshot(Path(tmp) / "snap")
            findings = [{"file": "app/views.py", "start_line": 74, "end_line": 76, "cwe": "CWE-89", "title": "raw"}]
            model = Fake(["nonsense", "more nonsense", '{"verdict": "no_match", "finding": null, "reason": "x"}'])
            self.assertEqual(J.judge(TARGET, findings, root, model, Path(tmp) / "cache")["verdict"], "error")
            self.assertEqual(J.judge(TARGET, findings, root, model, Path(tmp) / "cache")["verdict"], "no_match")

    def test_prompt_shows_the_target_code_the_patch_and_brief_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = snapshot(Path(tmp))
            target = {**TARGET, "patch": "--- app/views.py\n@@ -74,3 +74,3 @@\n-raw(q % user_id)\n+raw(q, [user_id])"}
            findings = J.with_ids([{"file": "app/views.py", "start_line": n, "end_line": n, "cwe": "CWE-89",
                                    "title": f"finding {n}", "root_cause": "format string"} for n in range(1, 31)])
            prompt = J.build_prompt(target, findings, root)
            self.assertIn("   74  line 74", prompt)
            self.assertIn("fix patch", prompt)
            self.assertIn("root cause: format string", prompt)
            self.assertIn("30 in the report; 14 shown with their code", prompt)
            self.assertIn("Other findings in the report", prompt)

    def test_a_target_can_bring_its_own_snapshot(self):
        # A scan of the patched code, checked against the flaw as it was before the patch.
        with tempfile.TemporaryDirectory() as tmp:
            vulnerable, patched = snapshot(Path(tmp) / "vulnerable"), snapshot(Path(tmp) / "patched")
            (patched / "app" / "views.py").write_text("\n".join(f"patched {n}" for n in range(1, 201)) + "\n")
            findings = J.with_ids([{"file": "app/views.py", "start_line": 90, "end_line": 90, "cwe": "CWE-89",
                                    "title": "raw query"}])
            prompt = J.build_prompt({**TARGET, "snapshot": str(vulnerable)}, findings, patched)
        self.assertIn("   74  line 74", prompt)
        self.assertIn("   90  patched 90", prompt)
        self.assertNotIn("patched 74", prompt)

    def test_targets_from_realvuln_labels_and_needles(self):
        label = {"id": "x-1", "primary_cwe": "CWE-639", "vulnerability_class": "idor", "file": "a/B.java",
                 "location": {"start_line": 5, "end_line": 9, "function": "f"},
                 "evidence": {"description": "Reviewed Java source location; evidence retained privately."}}
        target = J.realvuln_target(label)
        self.assertIn("No description is published", target["description"])
        self.assertEqual(target["lines"], {"a/B.java": [[5, 9]]})
        needle = {"id": "GHSA-x", "description": "d", "detail": "more", "cwe": ["CWE-22"], "gold_files": ["a.py"],
                  "gold_lines": {"a.py": [[3, 4]]}, "patch": "p"}
        self.assertEqual(J.needle_target(needle)["files"], ["a.py"])

    def test_rubric_is_versioned_by_its_text(self):
        self.assertEqual(len(J.RUBRIC_VERSION), 12)
        self.assertIn("different_defect", J.RUBRIC)
        self.assertEqual(json.loads(json.dumps(list(J.VERDICTS)))[0], "match")


if __name__ == "__main__":
    unittest.main()
