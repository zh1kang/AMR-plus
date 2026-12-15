"""Check the reducer requests of a dry run of reduce_repeats.py against the saved attempts they repeat.

A dry run sends every request to dry_endpoint.py, which saves the request bodies and makes no model call. For each
repeat this script reads those bodies and the saved final attempt, and reports:

  requests_by_kind         every request must be a reducer request
  inputs_equal_candidates  the findings of the requests, in group order, are the saved map-findings.json
  groups / saved_groups    the number of distinct reducer requests and of saved reducer records
  repeated_requests        reducer requests with the text of an earlier one: the client sent a request again
  decisions_on_same_groups saved reducer decisions (complete records) that account for exactly the IDs of the group
                           with the same number; a decision on another set of IDs would show another grouping
  instruction_texts        distinct texts before the findings over all requests; 1 means that no request differs
                           by arm or repository in anything but its findings
  word counts              requests in which a word that could name the arm, the labels or the run location occurs,
                           by the place of the word (the instructions, or a field of a finding)

    python3 evals/realvuln/analysis/reduce_inputs.py --requests DRY/requests --work DRY/amr DRY/amr-fb --out OUT
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import realvuln as RV  # noqa: E402
from dry_endpoint import REDUCE_MARK, text_of  # noqa: E402

# Words that could tell a reducer which arm made its input, what the labels are, or where the run is.
WORDS = {
    "arm": r"amr-fb|amr\+|mapreduce|map-reduce|feedback|refine|refinement|ledger|second pass|follow-up|stage 2",
    "labels": r"ground[-_ ]?truth|realvuln|real-vuln|is_vulnerable|acceptable_cwes|benchmark|scorecard",
    "location": r"amrpp-runs|mechanism-runs|heldout|/Users/",
}


def reduce_text(body):
    """The task text of a reducer request, or None for another kind of request."""
    for message in body.get("messages", []):
        text = text_of(message)
        if REDUCE_MARK in text:
            return text
    return None


def split(text):
    """(instructions, findings) of a reducer task text."""
    at = text.index(REDUCE_MARK) + len(REDUCE_MARK)
    return text[:at], json.loads(text[at:])


def word_places(instructions, findings):
    """{(class, word, place)} for each word of WORDS found in the instructions or in a field of a finding."""
    places = set()
    for name, pattern in WORDS.items():
        for match in re.finditer(pattern, instructions, re.IGNORECASE):
            places.add((name, match.group(0).lower(), "instructions"))
        for finding in findings:
            for field, value in finding.items():
                for match in re.finditer(pattern, json.dumps(value), re.IGNORECASE):
                    places.add((name, match.group(0).lower(), f"finding.{field}"))
    return places


def decision_ids(record):
    """The IDs a saved reducer record decided, or None when it has no parsed decision."""
    decision = RV.json_object(record.get("response") or "") if record.get("status") == "complete" else None
    if not decision:
        return None
    return set(decision.get("accepted") or []) | set(decision.get("rejections") or {})


def check_repeat(bodies, saved):
    """The checks of one repeat: `bodies` are its request bodies, `saved` is the saved final attempt."""
    kinds = Counter("reduce" if reduce_text(body) is not None else "other" for body in bodies)
    texts = [text for text in (reduce_text(body) for body in bodies) if text is not None]
    groups = [split(text) for text in dict.fromkeys(texts)]
    groups.sort(key=lambda group: group[1][0]["id"] if group[1] else "")
    candidates = RV.load(saved / "map-findings.json")
    records = [RV.load(path) for path in sorted(saved.glob("reduce-[0-9]*.json"))]
    decided = [(index, decision_ids(record)) for index, record in enumerate(records)]
    same = sum(1 for index, ids in decided
               if ids is not None and index < len(groups) and ids == {f["id"] for f in groups[index][1]})
    words = Counter()
    for instructions, findings in groups:
        words.update(word_places(instructions, findings))
    return {"requests_by_kind": dict(kinds), "groups": len(groups), "repeated_requests": len(texts) - len(groups),
            "saved_groups": len(records),
            "candidates": len(candidates),
            "inputs_equal_candidates": [f for _, findings in groups for f in findings] == candidates,
            "saved_decisions": sum(ids is not None for _, ids in decided), "decisions_on_same_groups": same,
            "_instructions": sorted({instructions for instructions, _ in groups}),
            "_systems": sorted({text_of(m) for body in bodies for m in body.get("messages", [])
                                if m.get("role") == "system"}),
            "_shapes": sorted({json.dumps({key: value for key, value in body.items() if key != "messages"},
                                          sort_keys=True) for body in bodies}),
            "_words": words}


def check(requests, works):
    rows, instructions, systems, shapes, words = [], set(), set(), set(), Counter()
    for work in works:
        for path in sorted(Path(work).glob("runs/*/*/record.json")):
            record = RV.load(path)
            arm = Path(record["reduce_repeat_of"]).parents[3].name
            log = Path(requests) / arm / record["repo"]
            bodies = [RV.load(file)["body"] for file in sorted(log.glob("request-*.json"))]
            result = check_repeat(bodies, Path(record["reduce_repeat_of"]))
            instructions.update(result.pop("_instructions"))
            systems.update(result.pop("_systems"))
            shapes.update(result.pop("_shapes"))
            words.update(result.pop("_words"))
            rows.append({"saved_arm": arm, "repo": record["repo"], **result, "runner_checks": record["checks"]})
    return {"repeats": rows, "instruction_texts": sorted(instructions), "system_texts": sorted(systems),
            "request_shapes": sorted(shapes),
            "requests_with_word": [{"class": name, "word": word, "place": place, "requests": count}
                                   for (name, word, place), count in sorted(words.items())]}


def render(report):
    rows = report["repeats"]
    ok = lambda row: (set(row["requests_by_kind"]) <= {"reduce"} and row["inputs_equal_candidates"]
                      and row["groups"] == row["saved_groups"]
                      and row["decisions_on_same_groups"] == row["saved_decisions"]
                      and row["runner_checks"]["candidates_equal_saved"]
                      and row["runner_checks"]["tokens_outside_reduce"] == 0)
    lines = ["| Saved arm | Repository | Requests | Distinct reducer requests | Repeated requests | "
             "Saved reducer records | Candidates | Inputs equal the saved candidates | "
             "Saved decisions on the same groups | All checks |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |"]
    for row in rows:
        lines.append(f"| {row['saved_arm']} | {row['repo']} | {sum(row['requests_by_kind'].values())} | "
                     f"{row['groups']} | {row['repeated_requests']} | {row['saved_groups']} | {row['candidates']} | "
                     f"{'yes' if row['inputs_equal_candidates'] else 'NO'} | "
                     f"{row['decisions_on_same_groups']} of {row['saved_decisions']} | "
                     f"{'yes' if ok(row) else 'NO'} |")
    lines += ["", f"Repeats with all checks passed: {sum(ok(row) for row in rows)} of {len(rows)}.",
              f"Distinct instruction texts over all requests: {len(report['instruction_texts'])}.",
              f"Distinct system texts: {len(report['system_texts'])}.",
              f"Distinct request settings (all fields but the messages): {len(report['request_shapes'])}.", "",
              "| Class | Word | Place | Requests |", "| --- | --- | --- | ---: |"]
    lines += [f"| {word['class']} | `{word['word']}` | {word['place']} | {word['requests']} |"
              for word in report["requests_with_word"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--requests", type=Path, required=True, help="request logs: <saved arm>/<repository>/")
    parser.add_argument("--work", type=Path, nargs="+", required=True, help="work directories of the dry run")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = check(args.requests, args.work)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "reduce_inputs.json").write_text(json.dumps(report, indent=1) + "\n")
    text = render(report)
    (args.out / "reduce_inputs.md").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
