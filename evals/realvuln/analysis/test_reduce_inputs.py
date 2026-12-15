"""Offline checks of reduce_inputs.py.

Run: python3 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py' (from the repository root)
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import reduce_inputs as I  # noqa: E402

INSTRUCTIONS = "Decide which findings to keep.\nInput findings: "


def finding(number, **fields):
    return {"id": f"f-{number:04d}", "file": "app.py", "title": "SQL injection", "shard_id": "shard-0000", **fields}


def body(findings, instructions=INSTRUCTIONS, **settings):
    return {"model": "m", "max_tokens": 8, **settings,
            "messages": [{"role": "system", "content": "You are confined."},
                         {"role": "user", "content": instructions + json.dumps(findings)}]}


def decision(accepted, rejected=()):
    return {"status": "complete",
            "response": json.dumps({"accepted": accepted, "rejections": {key: "duplicate" for key in rejected}})}


class CheckRepeatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.saved = Path(self.tmp.name)
        self.candidates = [finding(1), finding(2), finding(3)]
        (self.saved / "map-findings.json").write_text(json.dumps(self.candidates))
        (self.saved / "reduce-0000.json").write_text(json.dumps(decision(["f-0001"], ["f-0002"])))
        (self.saved / "reduce-0001.json").write_text(json.dumps(decision(["f-0003"])))

    def check(self, bodies):
        return I.check_repeat(bodies, self.saved)

    def test_requests_that_carry_the_saved_candidates_in_the_saved_groups_pass(self):
        # The endpoint may log the groups in any order.
        result = self.check([body(self.candidates[2:]), body(self.candidates[:2])])

        self.assertEqual(result["requests_by_kind"], {"reduce": 2})
        self.assertTrue(result["inputs_equal_candidates"])
        self.assertEqual((result["groups"], result["saved_groups"]), (2, 2))
        self.assertEqual((result["saved_decisions"], result["decisions_on_same_groups"]), (2, 2))
        self.assertEqual(len(result["_instructions"]), 1)
        self.assertEqual(len(result["_shapes"]), 1)

    def test_a_request_sent_again_is_counted_and_does_not_change_the_groups(self):
        result = self.check([body(self.candidates[:2]), body(self.candidates[:2]), body(self.candidates[2:])])

        self.assertEqual(result["requests_by_kind"], {"reduce": 3})
        self.assertEqual((result["groups"], result["repeated_requests"]), (2, 1))
        self.assertTrue(result["inputs_equal_candidates"])
        self.assertEqual(result["decisions_on_same_groups"], 2)

    def test_a_changed_candidate_fails_the_input_check(self):
        changed = [finding(1, title="Another title"), finding(2)]

        self.assertFalse(self.check([body(changed), body(self.candidates[2:])])["inputs_equal_candidates"])

    def test_a_missing_candidate_fails_the_input_check(self):
        self.assertFalse(self.check([body(self.candidates[:2])])["inputs_equal_candidates"])

    def test_another_grouping_shows_in_the_decisions(self):
        result = self.check([body(self.candidates[:1]), body(self.candidates[1:])])

        self.assertTrue(result["inputs_equal_candidates"])
        self.assertEqual(result["decisions_on_same_groups"], 0)

    def test_a_saved_record_without_a_decision_is_not_counted(self):
        (self.saved / "reduce-0001.json").write_text(json.dumps({"status": "incomplete", "response": None}))

        result = self.check([body(self.candidates[:2]), body(self.candidates[2:])])

        self.assertEqual((result["saved_decisions"], result["decisions_on_same_groups"]), (1, 1))

    def test_a_request_of_another_kind_is_counted(self):
        other = {"model": "m", "messages": [{"role": "user", "content": "Review this shard."}]}

        result = self.check([body(self.candidates[:2]), body(self.candidates[2:]), other])

        self.assertEqual(result["requests_by_kind"], {"reduce": 2, "other": 1})

    def test_distinct_instructions_and_settings_are_kept(self):
        result = self.check([body(self.candidates[:2]), body(self.candidates[2:], "Other text.\nInput findings: ",
                                                             temperature=0)])

        self.assertEqual(len(result["_instructions"]), 2)
        self.assertEqual(len(result["_shapes"]), 2)


class WordPlacesTest(unittest.TestCase):
    def test_words_are_reported_with_their_class_and_place(self):
        places = I.word_places("Merge the findings of the feedback pass.",
                               [finding(1, shard_id="refine-0002", file="/Users/x/heldout/app.py")])

        self.assertEqual(places, {("arm", "feedback", "instructions"), ("arm", "refine", "finding.shard_id"),
                                  ("location", "/users/", "finding.file"), ("location", "heldout", "finding.file")})

    def test_a_clean_request_has_no_word(self):
        self.assertEqual(I.word_places(INSTRUCTIONS, [finding(1)]), set())


class CheckTest(unittest.TestCase):
    def test_each_repeat_is_matched_with_the_request_log_of_its_saved_arm_and_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            saved = tmp / "heldout" / "amr-fb" / "runs" / "mapreduce-fb" / "repo-1" / "attempt-0"
            saved.mkdir(parents=True)
            candidates = [finding(1), finding(2, shard_id="refine-0000")]
            (saved / "map-findings.json").write_text(json.dumps(candidates))
            (saved / "reduce-0000.json").write_text(json.dumps(decision(["f-0001", "f-0002"])))
            repeat = tmp / "work" / "runs" / "reduce-mapreduce-fb" / "repo-1"
            repeat.mkdir(parents=True)
            checks = {"candidates_equal_saved": True, "tokens_outside_reduce": 0}
            (repeat / "record.json").write_text(json.dumps(
                {"repo": "repo", "reduce_repeat_of": str(saved), "checks": checks}))
            log = tmp / "requests" / "amr-fb" / "repo"
            log.mkdir(parents=True)
            (log / "request-00001.json").write_text(json.dumps({"kind": "reduce", "body": body(candidates)}))

            report = I.check(tmp / "requests", [tmp / "work"])
            text = I.render(report)

        self.assertEqual(len(report["repeats"]), 1)
        self.assertEqual(report["repeats"][0]["saved_arm"], "amr-fb")
        self.assertEqual(report["requests_with_word"],
                         [{"class": "arm", "word": "refine", "place": "finding.shard_id", "requests": 1}])
        self.assertIn("Repeats with all checks passed: 1 of 1.", text)
        self.assertIn("| arm | `refine` | finding.shard_id | 1 |", text)


if __name__ == "__main__":
    unittest.main()
