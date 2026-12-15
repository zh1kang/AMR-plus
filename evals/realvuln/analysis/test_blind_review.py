"""Offline checks of the blinded review.

Run: python3 -m unittest discover -s evals/realvuln/analysis -p 'test_*.py' (from the repository root)
"""

import argparse
import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import blind_review as S  # noqa: E402


def finding(file, start, cwe="CWE-89", title="t", repetition=1, root_cause="", evidence=""):
    return {"file": file, "start_line": start, "end_line": start, "cwe": cwe, "title": title,
            "root_cause": root_cause, "evidence": evidence, "repetition": repetition}


def label(file="app/views.py", start=100, end=104, **extra):
    return {"id": "L1", "file": file, "primary_cwe": "CWE-89", "acceptable_cwes": ["CWE-89", "CWE-564"],
            "vulnerability_class": "sql_injection", "location": {"start_line": start, "end_line": end},
            "evidence": {"description": "Raw query built from the name parameter"}, **extra}


class ReportTest(unittest.TestCase):
    def test_a_pooled_report_keeps_the_first_run_of_each_file_line_and_cwe(self):
        rows = S.report_rows([finding("b.py", 5, title="second run", repetition=2),
                              finding("b.py", 5, title="first run", repetition=1),
                              finding("a.py", 9, repetition=2)])

        self.assertEqual([(r["file"], r["title"]) for r in rows], [("a.py", "t"), ("b.py", "first run")])

    def test_report_text_is_keyed_as_the_runner_validates_a_finding(self):
        texts = S.report_texts([
            {"file": "./src\\a.py", "line_range": [3, 4], "cwe": "89", "root_cause": "first", "evidence": "e"},
            {"file": "src/a.py", "line_range": [3, 9], "cwe": "CWE-89", "root_cause": "second"},
            {"file": "src/a.py", "line_range": [None, None], "cwe": "CWE-89"},
            {"file": "src/a.py", "line_range": [7, 7], "cwe": "many"}])

        self.assertEqual(texts, {("src/a.py", 3, "CWE-89"): {"root_cause": "first", "evidence": "e"}})


class RetrieveTest(unittest.TestCase):
    def test_the_label_file_comes_first_by_distance_then_citing_files_then_the_same_directory(self):
        rows = [finding("app/views.py", 300, title="far"), finding("app/views.py", 101, title="near"),
                finding("lib/db.py", 1, title="cites", evidence="called from app/views.py"),
                finding("app/forms.py", 1, title="same directory"), finding("docs/x.py", 1, title="unrelated")]

        full, brief, more = S.retrieve(label(), rows)

        self.assertEqual([(r["title"], r["tier"]) for r in full],
                         [("near", "A"), ("far", "A"), ("cites", "B"), ("same directory", "C")])
        self.assertEqual((brief, more), ([], 0))

    def test_a_function_name_cites_the_label_only_as_a_whole_word(self):
        target = label(location={"start_line": 100, "end_line": 104, "function": "sql_lab"})
        rows = [finding("lib/a.py", 1, title="x", root_cause="reached through sql_lab()"),
                finding("lib/b.py", 1, title="y", root_cause="reached through sql_lab_two()")]

        full, _, _ = S.retrieve(target, rows)

        self.assertEqual([(r["file"], r["tier"]) for r in full], [("lib/a.py", "B")])

    def test_an_accepted_location_is_part_of_the_label(self):
        target = label(acceptable_locations=[{"file": "app/models.py", "start_line": 40, "end_line": 41}])

        full, _, _ = S.retrieve(target, [finding("app/models.py", 44)])

        self.assertEqual([(r["tier"], S.line_distance(r, S.label_ranges(target)["app/models.py"])) for r in full],
                         [("A", 3)])

    def test_the_caps_bound_what_a_judge_sees_and_count_the_rest(self):
        rows = [finding("app/views.py", 100 + n, cwe=f"CWE-{n + 1}") for n in range(70)]
        rows += [finding("lib/db.py", n + 1, evidence="app/views.py") for n in range(5)]

        full, brief, more = S.retrieve(label(), rows)

        self.assertEqual((len(full), len(brief), more), (S.FULL_CAP, S.BRIEF_CAP, 75 - S.FULL_CAP - S.BRIEF_CAP))
        self.assertEqual([r["tier"] for r in full].count("B"), S.TIER_QUOTA["B"])
        self.assertEqual(full[0]["start_line"], 100)

    def test_a_report_with_nothing_near_the_label_has_no_candidate(self):
        self.assertEqual(S.retrieve(label(), [finding("docs/x.py", 1, title="unrelated")]), ([], [], 0))


class PromptTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = Path(tempfile.mkdtemp())
        (self.snapshot / "app").mkdir()
        (self.snapshot / "app" / "views.py").write_text("\n".join(f"line {n}" for n in range(1, 201)) + "\n")

    def prompt(self, target, rows):
        full, brief, more = S.retrieve(target, rows)
        shown = [{**row, "id": f"C{n + 1}"} for n, row in enumerate(full + brief)]
        return S.build_prompt(target, shown[:len(full)], shown[len(full):], more, self.snapshot)

    def test_the_prompt_has_the_annotation_the_code_and_the_candidates_and_nothing_of_the_arm(self):
        row = finding("app/views.py", 101, title="SQL injection", root_cause="string concatenation", evidence="raw()")

        prompt = self.prompt(label(), [row])

        for expected in ("description: Raw query built from the name parameter", "CWE (a hint): CWE-89; other accepted "
                         "CWEs: CWE-564", "app/views.py lines 100-104", "  100  line 100", "[C1] app/views.py:101-101 | "
                         "CWE-89 | SQL injection", "root cause: string concatenation", "evidence: raw()"):
            self.assertIn(expected, prompt)
        for hidden in ("repetition", "tier", "strict", "anchored", "L1"):
            self.assertNotIn(hidden, prompt)
        self.assertIsNone(S.SYSTEM_NAMES.search(prompt))

    def test_a_withheld_description_is_replaced_by_a_note(self):
        target = label(evidence={"description": "Reviewed Java source location; evidence retained privately."})

        prompt = self.prompt(target, [finding("app/views.py", 101)])

        self.assertIn("No description is published for this target.", prompt)
        self.assertNotIn("retained privately", prompt)

    def test_a_reference_to_a_worker_is_replaced(self):
        row = finding("app/views.py", 101, root_cause="see SHARD-0039-F2", evidence="Peer agent-2 reported the same")

        prompt = self.prompt(label(), [row])

        self.assertIn("see [another finding]", prompt)
        self.assertIn("[another reviewer] reported the same", prompt)
        self.assertIsNone(S.SYSTEM_NAMES.search(prompt))

    def test_a_system_name_in_a_prompt_is_detected(self):
        for text in ("found by DeLM", "the AMR+ report", "shard-0003", "Stage 2 pass", "a mapreduce worker"):
            self.assertIsNotNone(S.SYSTEM_NAMES.search(text), text)
        self.assertIsNone(S.SYSTEM_NAMES.search("the parameter is stored and streamed"))


class SampleTest(unittest.TestCase):
    def setUp(self):
        hit, miss = {"anchored": True, "direct": True}, {"anchored": False, "direct": False}
        self.status = {}
        for repo in ("r1", "r2"):
            for n in range(6):
                self.status[repo, f"m{n}"] = {"amr": hit, "amr-plus": hit, "stage2": hit, "delm": hit}
                self.status[repo, f"n{n}"] = {"amr": miss, "amr-plus": miss, "stage2": miss, "delm": miss}
        self.status["r1", "gain"] = {"amr": miss, "amr-plus": hit, "stage2": hit, "delm": miss}
        self.status["r1", "one-rule"] = {"amr": {"anchored": False, "direct": True}, "amr-plus": hit, "stage2": hit,
                                         "delm": hit}

    def test_a_label_changes_when_the_systems_differ_under_either_strict_rule(self):
        strata = S.comparison_strata(self.status, "amr-plus", "amr")

        self.assertEqual(strata["changed"], [("r1", "gain"), ("r1", "one-rule")])
        self.assertEqual((len(strata["both-match"]), len(strata["both-miss"])), (12, 12))

    def test_controls_are_a_seeded_sample_with_the_same_number_from_each_repository(self):
        keys = S.comparison_strata(self.status, "amr-plus", "amr")["both-match"]

        first = S.sample_controls(7, "c", "both-match", keys)

        self.assertEqual(first, S.sample_controls(7, "c", "both-match", list(reversed(keys))))
        self.assertNotEqual(first, S.sample_controls(8, "c", "both-match", keys))
        self.assertEqual([repo for repo, _ in first], ["r1"] * 3 + ["r2"] * 3)

    def test_every_sampled_label_is_a_case_for_both_systems_and_the_full_pass_covers_every_label(self):
        strata_of, comparisons = S.plan_cases(7, self.status)

        self.assertIn("amr-plus-vs-amr:changed", strata_of["r1", "gain", "amr"])
        self.assertIn("amr-plus-vs-amr:changed", strata_of["r1", "gain", "amr-plus"])
        self.assertEqual(sum(system == "stage2" for _, _, system in strata_of), 3 * 2 + 3 * 2)
        self.assertEqual(sum("full-pass:amr" in s for s in strata_of.values()), len(self.status))
        for name, spec in comparisons.items():
            for kind, keys in spec["labels"].items():
                for repo, label_id in keys:
                    for system in (spec["focus"], spec["reference"]):
                        self.assertIn(f"{name}:{kind}", strata_of[repo, label_id, system])
        self.assertEqual(comparisons["amr-plus-vs-amr"]["population"], {"changed": 2, "both-match": 12, "both-miss": 12})


class JudgeTest(unittest.TestCase):
    case = {"case": "c-1", "candidates": {"C1": {}, "C2": {}}}

    def test_a_credit_verdict_needs_the_id_of_a_shown_candidate(self):
        ids = {"C1", "C2"}

        self.assertEqual(S.parse_verdict('noise {"verdict": "same_root_cause", "finding": "C2", "reason": "r"}', ids),
                         {"verdict": "same_root_cause", "finding": "C2", "reason": "r"})
        self.assertIsNone(S.parse_verdict('{"verdict": "same_root_cause", "finding": "C9"}', ids))
        self.assertIsNone(S.parse_verdict('{"verdict": "match", "finding": "C1"}', ids))
        self.assertEqual(S.parse_verdict('{"verdict": "indeterminate", "finding": null}', ids)["finding"], None)
        self.assertEqual(S.parse_verdict('{"verdict": "different_or_none", "finding": "C7"}', ids)["finding"], None)
        self.assertIsNone(S.parse_verdict("no object here", ids))

    def test_a_call_is_priced_from_its_tokens_at_the_billed_prices(self):
        usage = {"prompt_tokens": 1_000_000, "completion_tokens": 100_000, "prompt_tokens_details": {"cached_tokens":
                                                                                                    400_000}}

        self.assertAlmostEqual(S.call_cost("moonshotai/Kimi-K3.1-Pro", usage), 0.6 * 1.5 + 0.4 * 0.2 + 0.1 * 10)
        self.assertEqual(S.call_cost("zai-org/GLM-5.3", None), 0)

    def reply(self, content):
        return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}

    def test_an_unparseable_reply_is_asked_once_more_and_both_attempts_are_kept(self):
        replies = iter([self.reply("I think it matches"), self.reply('{"verdict": "indeterminate", "finding": null}')])

        record = S.judge_case(self.case, "PROMPT", "zai-org/GLM-5.3", lambda body: next(replies))

        self.assertEqual(record["verdict"]["verdict"], "indeterminate")
        self.assertEqual(len(record["attempts"]), 2)
        self.assertAlmostEqual(record["cost_usd"], 2 * (1000 * 0.98 + 100 * 3.08) / 1e6)
        self.assertEqual(record["request"]["messages"], [{"role": "system", "content": S.RUBRIC},
                                                         {"role": "user", "content": "PROMPT"}])
        self.assertEqual({k: record["request"][k] for k in S.JUDGE_SETTINGS}, S.JUDGE_SETTINGS)

    def test_two_unusable_attempts_give_no_verdict(self):
        def ask(body):
            raise RuntimeError("HTTP 503")

        record = S.judge_case(self.case, "PROMPT", "zai-org/GLM-5.3", ask)

        self.assertIsNone(record["verdict"])
        self.assertEqual([a["error"] for a in record["attempts"]], ["HTTP 503", "HTTP 503"])

    def test_a_case_that_is_asked_again_keeps_its_earlier_attempts_and_their_cost(self):
        first = S.judge_case(self.case, "PROMPT", "zai-org/GLM-5.3", lambda body: self.reply("not an object"))

        again = S.judge_case(self.case, "PROMPT", "zai-org/GLM-5.3",
                             lambda body: self.reply('{"verdict": "different_or_none", "finding": null}'), first)

        self.assertIsNone(first["verdict"])
        self.assertEqual((len(first["attempts"]), len(again["attempts"])), (2, 3))
        self.assertEqual(again["verdict"]["verdict"], "different_or_none")
        self.assertAlmostEqual(again["cost_usd"], 1.5 * first["cost_usd"])

    def test_a_refused_request_stops_and_never_shows_the_key(self):
        error = urllib.error.HTTPError("u", 402, "Payment Required", {}, io.BytesIO(b'no credit for key sk-SECRET'))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(S.Fatal) as raised:
                S.post("https://example.invalid/v1", "sk-SECRET", {"model": "m"})

        self.assertIn("HTTP 402", str(raised.exception))
        self.assertNotIn("sk-SECRET", str(raised.exception))

    def test_a_busy_endpoint_is_asked_again_and_the_reply_is_saved_without_the_key(self):
        busy = urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO(b"busy"))
        good = mock.MagicMock()
        good.__enter__.return_value.read.return_value = b'{"echo": "sk-SECRET", "choices": []}'
        with mock.patch("urllib.request.urlopen", side_effect=[busy, good]):
            out = S.post("https://example.invalid/v1", "sk-SECRET", {"model": "m"}, sleep=lambda seconds: None)

        self.assertEqual(out, {"echo": "[redacted]", "choices": []})

    def test_the_subsets_hold_only_cases_with_candidates(self):
        cases = [{"case": "a", "candidates": {"C1": {}}, "pilot": True, "required": True},
                 {"case": "b", "candidates": {"C1": {}}, "pilot": False, "required": True},
                 {"case": "c", "candidates": {"C1": {}}, "pilot": False, "required": False},
                 {"case": "d", "candidates": {}, "pilot": False, "required": True}]

        self.assertEqual([[c["case"] for c in S.select_cases(cases, subset)] for subset in ("pilot", "required", "all")],
                         [["a"], ["a", "b"], ["a", "b", "c"]])


class StatisticsTest(unittest.TestCase):
    def test_kappa_of_a_known_table(self):
        pairs = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15

        self.assertAlmostEqual(S.kappa(pairs), 0.4)
        self.assertEqual(S.kappa([("y", "y"), ("n", "n")]), 1.0)
        self.assertIsNone(S.kappa([("y", "y")] * 3))
        self.assertIsNone(S.kappa([]))

    def test_agreement_counts_the_four_verdicts_and_the_credit_decision(self):
        pairs = [("same_root_cause", "same_issue_other_location"), ("different_or_none", "different_or_none"),
                 ("indeterminate", "different_or_none"), ("same_root_cause", "different_or_none")]

        out = S.agreement(pairs)

        self.assertEqual((out["cases"], out["agree_four"], out["agree_credit"]), (4, 0.25, 0.75))
        self.assertEqual((out["indeterminate"], out["cases_without_indeterminate"]), ([1, 0], 3))

    def test_the_sign_test_is_exact_and_two_sided(self):
        self.assertEqual(S.sign_test(0, 0), 1.0)
        self.assertEqual(S.sign_test(5, 5), 1.0)
        self.assertAlmostEqual(S.sign_test(6, 0), 2 / 64)
        self.assertAlmostEqual(S.sign_test(1, 7), 2 * 9 / 256)

    def test_a_changed_label_is_classed_from_the_side_the_strict_rule_credits(self):
        self.assertEqual([S.sensitivity_class(f, r, True) for f, r in ((1, 0), (1, 1), (0, 0), (0, 1))],
                         ["holds", "both_credited", "neither_credited", "reversed"])
        self.assertEqual([S.sensitivity_class(f, r, False) for f, r in ((0, 1), (1, 1), (0, 0), (1, 0))],
                         ["holds", "both_credited", "neither_credited", "reversed"])

    def test_a_claim_that_one_system_is_ahead_holds_weakens_or_reverses(self):
        self.assertEqual(S.conclusion("ahead", 12, [(10, 2), (9, 3)]), "holds")
        self.assertEqual(S.conclusion("ahead", 12, [(10, 2), (6, 3)]), "weakens")
        self.assertEqual(S.conclusion("ahead", 12, [(10, 2), (3, 3)]), "weakens")
        self.assertEqual(S.conclusion("ahead", 12, [(10, 2), (2, 5)]), "weakens")
        self.assertEqual(S.conclusion("ahead", 12, [(1, 2), (2, 5)]), "reverses")

    def test_a_claim_of_no_difference_holds_until_the_judges_show_an_uneven_split(self):
        self.assertEqual(S.conclusion("no_difference", 0, [(8, 6), (5, 9)]), "holds")
        self.assertEqual(S.conclusion("no_difference", 0, [(12, 1), (5, 9)]), "weakens")
        self.assertEqual(S.conclusion("no_difference", 0, [(12, 1), (11, 2)]), "reverses")
        self.assertEqual(S.conclusion("no_difference", 0, [(12, 1), (1, 12)]), "weakens")

    def test_a_finding_is_placed_against_a_label_as_the_matcher_checks_it(self):
        target = label(acceptable_locations=[{"file": "app/models.py", "start_line": 40, "end_line": 41}])
        place = lambda file, line, cwe: S.finding_relation(target, {"file": file, "start_line": line, "cwe": cwe})

        self.assertEqual(place("app/views.py", 90, "CWE-564"), "in tolerance, accepted CWE")
        self.assertEqual(place("app/views.py", 114, "CWE-20"), "in tolerance, other CWE")
        self.assertEqual(place("app/models.py", 51, "CWE-20"), "in tolerance, other CWE")
        self.assertEqual(place("app/views.py", 115, "CWE-89"), "same file, outside tolerance")
        self.assertEqual(place("lib/db.py", 100, "CWE-89"), "other file")

    def test_one_finding_credits_one_label_and_a_root_cause_verdict_claims_first(self):
        rows = [("a", "r", ("f.py", 1, "CWE-1"), "same_issue_other_location"),
                ("b", "r", ("f.py", 1, "CWE-1"), "same_root_cause"),
                ("c", "r", ("f.py", 9, "CWE-1"), "same_issue_other_location"),
                ("d", "other", ("f.py", 1, "CWE-1"), "same_issue_other_location")]

        self.assertEqual(S.credited_once(rows), {"b", "c", "d"})


def study(tmp, verdicts):
    """A study folder with two repositories, one label each, the two full-pass systems and the given verdicts:
    {judge: {(repo, system): verdict}}."""
    strict = {("r1", "amr"): False, ("r1", "amr-plus"): True, ("r2", "amr"): True, ("r2", "amr-plus"): True}
    cases = []
    for (repo, system), hit in sorted(strict.items()):
        strata = [f"full-pass:{system}", "amr-plus-vs-amr:" + ("changed" if repo == "r1" else "both-match")]
        cases.append({"case": f"c-{repo}-{system}", "repo": repo, "label": "L", "system": system, "strata": strata,
                      "required": True, "pilot": repo == "r1", "strict": {"anchored": hit, "direct": hit},
                      "description_published": True, "candidates_not_shown": 0, "order": len(cases),
                      "candidates": {"C1": {"file": "f.py", "start_line": 3, "cwe": "CWE-89", "tier": "A",
                                            "shown": "full"}}})
    comparisons = {name: {"focus": focus, "reference": reference, "claim": claim,
                          "population": {"changed": 0, "both-match": 0, "both-miss": 0},
                          "labels": {"changed": [], "both-match": [], "both-miss": []}}
                   for name, focus, reference, claim in S.COMPARISONS}
    comparisons["amr-plus-vs-amr"]["labels"] = {"changed": [["r1", "L"]], "both-match": [["r2", "L"]], "both-miss": []}
    comparisons["amr-plus-vs-amr"]["population"] = {"changed": 1, "both-match": 1, "both-miss": 0}
    S.save(tmp / "cases.json", {"seed": 7, "comparisons": comparisons, "cases": cases})
    S.write_jsonl_gz(tmp / "prompts.jsonl.gz", [{"case": c["case"], "prompt": f"EVIDENCE {c['order']}"} for c in cases])
    for judge, by_case in verdicts.items():
        rows = [{"case": f"c-{repo}-{system}", "judge": judge, "request": {}, "cost_usd": 0.01,
                 "attempts": [{"response": {}}],
                 "verdict": None if verdict == "error" else {
                     "verdict": verdict, "finding": "C1" if verdict in S.CREDIT else None, "reason": f"{judge} reason"}}
                for (repo, system), verdict in sorted(by_case.items())]
        S.write_jsonl_gz(tmp / "judgments" / f"{S.slug(judge)}.jsonl.gz", rows)


class TablesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        study(self.tmp, {
            "judge/A": {("r1", "amr"): "different_or_none", ("r1", "amr-plus"): "same_root_cause",
                        ("r2", "amr"): "same_root_cause", ("r2", "amr-plus"): "same_root_cause"},
            "judge/B": {("r1", "amr"): "same_issue_other_location", ("r1", "amr-plus"): "same_root_cause",
                        ("r2", "amr"): "same_root_cause", ("r2", "amr-plus"): "indeterminate"}})
        with contextlib.redirect_stdout(io.StringIO()):
            S.cmd_tables(argparse.Namespace(study=self.tmp))
        self.summary = json.loads((self.tmp / "summary.json").read_text())

    def test_the_tables_come_from_the_saved_judgments(self):
        self.assertEqual(self.summary["judges"], ["judge/A", "judge/B"])
        self.assertEqual(self.summary["spend_usd"], {"judge/A": 0.04, "judge/B": 0.04})
        agreement = self.summary["agreement"]["all judged cases"]
        self.assertEqual((agreement["cases"], agreement["agree_four"], agreement["agree_credit"]), (4, 0.5, 0.5))
        self.assertEqual(self.summary["agreement"]["pilot"]["cases"], 2)
        self.assertIn("## Sensitivity of each comparison", (self.tmp / "tables.md").read_text())

    def test_strict_status_is_set_against_each_verdict(self):
        cells = self.summary["strict_against_judge"]["all reviewed cases"]["anchored"]

        self.assertEqual(cells["judge/A"]["strict_match"]["same_root_cause"], 3)
        self.assertEqual(cells["judge/B"]["strict_miss"]["same_issue_other_location"], 1)

    def test_a_strict_gain_holds_for_one_judge_and_is_already_found_for_the_other(self):
        entry = self.summary["comparisons"]["amr-plus-vs-amr"]

        self.assertTrue(entry["all_labels_reviewed"])
        self.assertEqual(entry["strict"]["anchored"], {"gained": 1, "lost": 0, "difference": 1})
        self.assertEqual(entry["judged"]["judge/A"]["lenient"]["anchored"]["gained"]["holds"], 1)
        self.assertEqual(entry["judged"]["judge/B"]["lenient"]["anchored"]["gained"]["both_credited"], 1)
        self.assertEqual(entry["judged"]["judge/B"]["root_cause"]["anchored"]["gained"]["holds"], 1)
        self.assertEqual(entry["judged"]["judge/B"]["lenient"]["split"]["difference"], -1)
        self.assertEqual(entry["conclusion"]["lenient"], "weakens")

    def test_the_full_pass_gives_recall_with_each_repository_weighted_equally(self):
        measures = self.summary["full_pass"]["measures"]

        self.assertEqual((measures["strict anchored"]["amr"], measures["strict anchored"]["amr-plus"]), (0.5, 1.0))
        self.assertEqual((measures["judge/B lenient"]["amr"], measures["judge/B lenient"]["amr-plus"]), (1.0, 0.5))
        self.assertEqual(measures["both judges lenient"]["credited_labels"], {"amr": 1, "amr-plus": 1})
        self.assertEqual(measures["judge/A root_cause"]["difference"], 0.5)
        self.assertEqual(self.summary["full_pass_by_description"]["amr"]["published"],
                         {"labels": 2, "strict anchored": 1, "strict direct": 1, "judge/A root_cause": 1,
                          "judge/A lenient": 1, "judge/B root_cause": 1, "judge/B lenient": 2})
        self.assertEqual(self.summary["full_pass_by_description"]["amr"]["withheld"]["labels"], 0)

    def test_the_exploratory_table_places_the_finding_behind_a_credited_strict_miss(self):
        plan = json.loads((self.tmp / "cases.json").read_text())
        labels = {repo: {"L": {"file": "f.py", "location": {"start_line": 5, "end_line": 5},
                               "acceptable_cwes": ["CWE-22"]}} for repo in ("r1", "r2")}

        summary = S.analyse(plan, S.load_judgments(self.tmp, plan["cases"])[0], labels)

        self.assertIsNone(self.summary["credited_strict_misses"])
        cells = summary["credited_strict_misses"]["amr"]
        self.assertEqual(cells["judge/A"]["strict_misses"], 1)
        self.assertEqual(sum(cells["judge/A"]["same_issue_other_location"].values()), 0)
        self.assertEqual(cells["judge/B"]["same_issue_other_location"]["in tolerance, other CWE"], 1)
        self.assertIn("Exploratory, not preregistered", S.render(summary, {}, {}))

    def test_the_sheet_has_every_disagreement_and_no_verdict_of_a_judge(self):
        text = (self.tmp / "adjudication_sheet.csv").read_text()
        sheet = list(csv.DictReader(io.StringIO(text)))
        key = list(csv.DictReader(io.StringIO((self.tmp / "adjudication_key.csv").read_text())))

        self.assertEqual(sorted(row["selected_as"] for row in key), ["agreement sample"] * 2 + ["disagreement"] * 2)
        self.assertEqual(list(sheet[0]), ["review_id", "reviewer_verdict", "reviewer_finding", "reviewer_reason",
                                          "reviewer", "evidence"])
        self.assertEqual([row["review_id"] for row in sheet], [row["review_id"] for row in key])
        for hidden in ("judge", "same_root_cause", "amr", "c-r1", "disagreement"):
            self.assertNotIn(hidden, text)
        self.assertTrue(all(row["evidence"].startswith("EVIDENCE ") and not row["reviewer_verdict"] for row in sheet))

    def test_a_case_without_a_candidate_is_decided_by_rule_and_an_unparsed_reply_is_an_error(self):
        tmp = Path(tempfile.mkdtemp())
        study(tmp, {"judge/A": {("r1", "amr"): "error", ("r1", "amr-plus"): "same_root_cause",
                                ("r2", "amr-plus"): "same_root_cause"}})
        plan = json.loads((tmp / "cases.json").read_text())
        next(c for c in plan["cases"] if c["case"] == "c-r2-amr")["candidates"] = {}

        judgments, _, _ = S.load_judgments(tmp, plan["cases"])
        summary = S.analyse(plan, judgments)

        self.assertEqual(judgments["judge/A"]["c-r2-amr"]["judged"], False)
        self.assertEqual(summary["cases_decided_by_rule"], 1)
        self.assertEqual(summary["verdicts"]["judge/A"]["all judged cases"]["error"], 1)
        self.assertEqual(summary["full_pass"]["measures"]["judge/A lenient"]["credited_labels"], {"amr": 0, "amr-plus": 2})

    def test_a_missing_full_pass_gives_no_recall_and_the_comparison_keeps_its_sample(self):
        tmp = Path(tempfile.mkdtemp())
        study(tmp, {"judge/A": {("r1", "amr"): "different_or_none", ("r1", "amr-plus"): "same_root_cause"}})
        plan = json.loads((tmp / "cases.json").read_text())

        summary = S.analyse(plan, S.load_judgments(tmp, plan["cases"])[0])

        self.assertIsNone(summary["full_pass"])
        self.assertEqual((summary["cases_reviewed"], summary["comparisons"]["amr-plus-vs-amr"]["labels_reviewed"]), (2, 1))
        self.assertFalse(summary["comparisons"]["amr-plus-vs-amr"]["all_labels_reviewed"])


if __name__ == "__main__":
    unittest.main()
