#!/usr/bin/env python3
"""Compare single-agent work directories written by single_agent.py.

Reports, per setup: scores and cost; per model: independent single-run hit rates by case, simulated pooling of
k independent runs (union and majority vote), how often a submission names a gold file on vulnerable versus
patched code, and whether runs opened the gold files they failed to report.

Usage: analyze_single_agent.py --benchmark /path/to/vloc LABEL=WORKDIR [LABEL=WORKDIR ...]
A label's model is the text before its first space, e.g. "gpt-6-luna sequential=/path".
"""

import argparse
import itertools
import json
import re
import statistics as st
from collections import Counter, defaultdict
from math import comb
from pathlib import Path

from evaluate import load, local_module

READ = re.compile(r"\b(cat|sed|head|tail|nl|less|awk)\b")


def records(work):
    return [load(p) for p in sorted((work / "records").glob("*.json"))]


def submissions(record):
    """Every submission in a scan: one per repeat, or the scan's prediction when it had no repeats."""
    repeats = record["attempts"][-1].get("repeats")
    if repeats is None:
        return [record["predictions"]] if record["status"] == "complete" else []
    return [s["predictions"] for s in repeats if s["submitted"]]


def first_submission(record):
    found = submissions(record)
    return found[0] if found else None


def fisher_one_sided(a, n1, b, n2):
    k, total = a + b, n1 + n2
    return sum(comb(n1, i) * comb(n2, k - i) for i in range(a, min(n1, k) + 1)) / comb(total, k)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("setups", nargs="+", help="LABEL=WORKDIR")
    args = parser.parse_args()
    scoring = local_module("vloc_scorer", args.benchmark / "src/vulnerability_localization_benchmark/scoring.py")
    setups = {label: records(Path(path)) for label, path in (item.split("=", 1) for item in args.setups)}

    def score(phase, preds, gold):
        if phase == "a":
            return scoring.score_phase_a(preds, gold, not preds)
        return scoring.score_phase_b(preds, not preds)

    print("== Setups")
    for label, rows in setups.items():
        a = [r for r in rows if r["phase"] == "a" and r["scores"]]
        b = [r for r in rows if r["phase"] == "b" and r["scores"]]
        cost = [r["attempts"][-1]["usage"].get("cost_usd", 0.0) for r in rows]
        print(f"  {label:26s} scans={len(rows):3d} complete={sum(r['status'] == 'complete' for r in rows):3d} "
              f"F1={st.mean(r['scores']['file_f1'] for r in a):.3f} hits={sum(r['scores']['recall'] > 0 for r in a)}/"
              f"{len(a)} clean={sum(r['scores']['true_negative'] for r in b)}/{len(b)} "
              f"cost=${st.mean(cost):.4f} (max ${max(cost):.4f})")

    gold, repo = {}, {}
    samples = defaultdict(list)
    every = defaultdict(lambda: {"a": [], "b": []})
    reading = defaultdict(Counter)
    for label, rows in setups.items():
        model = label.split()[0]
        for r in rows:
            repo[r["case"]] = r["repository"]
            if r["phase"] == "a":
                gold[r["case"]] = r["gold"]
            if (first := first_submission(r)) is not None:
                samples[(model, r["case"], r["phase"])].append(first)
            for preds in submissions(r):
                every[(model, r["case"])][r["phase"]].append(set(preds))
            present = set(r.get("present", []))
            if r["phase"] == "a" and r["status"] == "complete" and present:
                opened = seen = False
                artifacts = {s["artifact"] for s in r["attempts"][-1].get("repeats") or [{"artifact": r["artifact"]}]}
                for artifact in artifacts:
                    for message in load(Path(artifact), {}).get("messages", []):
                        if message["role"] == "assistant":
                            for action in message.get("extra", {}).get("actions", []):
                                command = action["command"]
                                opened |= bool(READ.search(command)) and any(
                                    g in command or g.split("/")[-1] in command for g in present)
                        elif message["role"] == "tool":
                            seen |= any(g in (message.get("content") or "") for g in present)
                hit = bool(set(r["predictions"]) & present)
                reading[model].update({"runs": 1, "gold path in output": seen or opened, "gold file opened": opened,
                                       "opened, not reported": opened and not hit, "reported gold": hit})

    models = sorted({key[0] for key in samples})
    print("\n== Independent single-run samples per case (first submission of every scan)")
    for model in models:
        print(f"  {model}")
        for case in sorted({k[1] for k in samples if k[0] == model}, key=lambda c: repo[c]):
            sa = [score("a", p, gold[case]) for p in samples.get((model, case, "a"), [])]
            sb = [score("b", p, gold[case]) for p in samples.get((model, case, "b"), [])]
            print(f"    {repo[case]:28s} vulnerable hits {sum(s['recall'] > 0 for s in sa)}/{len(sa)}  "
                  f"patched clean {sum(s['true_negative'] for s in sb)}/{len(sb)}")

    print("\n== Pooling k independent runs (all k-subsets per case)")
    for model in models:
        for k in (1, 2, 3, 4):
            for rule in ("union", "majority"):
                if k == 1 and rule == "majority":
                    continue
                hits, f1s, clean, used = [], [], [], Counter()
                for (m, case, phase), lists in samples.items():
                    if m != model or len(lists) < k:
                        continue
                    used[phase] += 1
                    values = []
                    for combo in itertools.combinations(lists, k):
                        votes = Counter(f for preds in combo for f in set(preds))
                        need = 1 if rule == "union" else k // 2 + 1
                        values.append(score(phase, sorted(f for f, v in votes.items() if v >= need), gold[case]))
                    if phase == "a":
                        hits.append(st.mean(v["recall"] > 0 for v in values))
                        f1s.append(st.mean(v["file_f1"] for v in values))
                    else:
                        clean.append(st.mean(v["true_negative"] for v in values))
                print(f"  {model:13s} k={k} {rule:8s} P(hit)={st.mean(hits):.2f} F1={st.mean(f1s):.3f} "
                      f"P(clean)={st.mean(clean):.2f} cases={used['a']}/{used['b']}")

    print("\n== Submissions naming a gold file: vulnerable versus patched snapshot")
    for model in models:
        totals = {"a": [0, 0], "b": [0, 0]}
        for (m, case), phases in every.items():
            if m != model:
                continue
            for phase in "ab":
                totals[phase][0] += sum(bool(s & set(gold[case])) for s in phases[phase])
                totals[phase][1] += len(phases[phase])
        (a, n1), (b, n2) = totals["a"], totals["b"]
        p_value = fisher_one_sided(a, n1, b, n2)
        print(f"  {model}: vulnerable {a}/{n1}, patched {b}/{n2}, one-sided Fisher p={p_value:.2f}")

    print("\n== Gold files reached by vulnerable scans")
    for model in models:
        print(f"  {model}: {dict(reading[model])}")


if __name__ == "__main__":
    main()
