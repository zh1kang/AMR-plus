"""Draw a seeded sample of the miss-audit and wrong-CWE classifications for a person to check (PLAN.md step 0).

The miss audit's 17 `locally_solvable` labels are all kept, since step 2a replayed them; the other buckets and the
three wrong-CWE classes are sampled. Each item shows the label, the auditor's call and, for wrong-CWE pairs, the
finding, with a box to tick.

    python3 evals/ledger/audit_review.py --realvuln "$DEPS/realvuln" --out evals/realvuln/results/audit-review
"""

import argparse
import json
import random
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "realvuln" / "results"
SEED = 20261129
MISS_TAKE = {"locally_solvable": None, "scorer_mismatch": 4, "cross_file": 3}
CWE_TAKE = 8


def load(path):
    return json.loads(Path(path).read_text())


def draw(items, take, rng):
    items = sorted(items, key=lambda item: item["label" if "label" in item else "key"])
    return items if take is None or take >= len(items) else sorted(rng.sample(items, take),
                                                                  key=lambda item: items.index(item))


def labels(realvuln, repo):
    truth = load(Path(realvuln) / "ground-truth" / repo / "ground-truth.json")
    url = truth["repo_url"].removesuffix(".git").rstrip("/")
    return {entry["id"]: {**entry, "source": f"{url}/blob/{truth['commit_sha']}"} for entry in truth["findings"]}


def describe(label):
    start, end = label["location"]["start_line"], label["location"]["end_line"]
    span = f"line {start}" if start == end else f"lines {start}–{end}"
    link = f"{label['source']}/{label['file']}#L{start}" + ("" if start == end else f"-L{end}")
    text = " ".join(label["evidence"]["description"].split())
    return (f"[`{label['file']}` {span}]({link}), {label['primary_cwe']} ({label['vulnerability_class']}). "
            f"{text[:500]}{'…' if len(text) > 500 else ''}")


def sample(realvuln):
    rng = random.Random(SEED)
    miss = load(RESULTS / "gate1-miss-audit" / "classifications.json")
    repo_of = {item["label"]: item["repo"] for item in load(RESULTS / "gate1-miss-audit" / "sample.json")["items"]}
    pairs = {pair["key"]: pair for pair in load(RESULTS / "cwe-audit" / "pairs.json")["pairs"]}
    calls = load(RESULTS / "cwe-audit" / "classifications.json")["pairs"]
    cache = {}

    def label(repo, label_id):
        if repo not in cache:
            cache[repo] = labels(realvuln, repo)
        return cache[repo][label_id]

    picked = []
    for bucket, take in MISS_TAKE.items():
        for item in draw([m for m in miss if m["bucket"] == bucket], take, rng):
            repo = repo_of[item["label"]]
            picked.append({"audit": "miss", "id": item["label"], "repo": repo, "call": bucket,
                           "label": describe(label(repo, item["label"])), "reason": item["rationale"],
                           "evidence": [f"`{e['path']}` {e['lines']}: {e['fact']}" for e in item.get("evidence", [])]})
    for cls in ("same_family", "different_bug_in_tolerance", "wrong_root_cause"):
        for call in draw([c for c in calls if c["class"] == cls], CWE_TAKE, rng):
            pair = pairs[call["key"]]
            finding = next(c for c in pair["candidates"] if c["index"] == call["finding"])
            picked.append({"audit": "wrong_cwe", "id": call["key"], "repo": pair["repo"], "call": cls,
                           "label": describe(label(pair["repo"], pair["label"])), "reason": call["note"],
                           "evidence": [f"Finding {finding['index']}: {finding['cwe']}, lines "
                                        f"{finding['start_line']}–{finding['end_line']}: {finding['title']}"]})
    return picked


def render(picked):
    miss = sum(p["audit"] == "miss" for p in picked)
    lines = [
        "# Audit review",
        "",
        "PLAN.md step 0: a person checks a sample of the model-made audit classifications before they are cited.",
        "Drawn by [`audit_review.py`](../../../ledger/audit_review.py) with seed "
        f"{SEED}: {miss} of the 32 miss-audit labels (all 17 `locally_solvable`, which step 2a replayed) and "
        f"{len(picked) - miss} of the 234 wrong-CWE pairs ({CWE_TAKE} per class).",
        "",
        "For each item, open the label's link (the repository at RealVuln's pinned commit), read the code, tick one "
        "box, and note why when you disagree. Then fill in the tally.",
        "",
        "- **Miss audit calls.** `locally_solvable`: a worker read the vulnerable code, and spotting it needs no "
        "other file. `cross_file`: spotting it needs code from another file. `scorer_mismatch`: a finding already "
        "names this bug, but the scorer did not credit it (lines outside tolerance, or taken by another label).",
        "- **Wrong-CWE calls.** `same_family`: the finding is the label's bug under a CWE of the same family. "
        "`different_bug_in_tolerance`: the finding is a different bug within the line tolerance. "
        "`wrong_root_cause`: the finding is at the label's lines with a CWE outside its families, either a "
        "different reading of the same code or the same bug under a related CWE the families do not cover.",
        "",
        "## Tally",
        "",
        "| Audit | Checked | Agree | Disagree |",
        "| --- | ---: | ---: | ---: |",
        f"| Miss audit | {miss} | | |",
        f"| Wrong CWE | {len(picked) - miss} | | |",
        "",
    ]
    section = None
    for n, item in enumerate(picked, 1):
        if item["audit"] != section:
            section = item["audit"]
            lines += ["## Miss audit" if section == "miss" else "## Wrong CWE", ""]
        lines += [f"### {n}. `{item['id']}` ({item['repo']}): `{item['call']}`", "",
                  f"- **Label.** {item['label']}", f"- **Auditor.** {item['reason']}"]
        lines += [f"- **Evidence.** {e}" for e in item["evidence"]]
        lines += ["", "- [ ] Agree", "- [ ] Disagree", "- Notes:", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    picked = sample(args.realvuln)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "sample.json").write_text(json.dumps(picked, indent=1) + "\n")
    (args.out / "REVIEW.md").write_text(render(picked))


if __name__ == "__main__":
    main()
