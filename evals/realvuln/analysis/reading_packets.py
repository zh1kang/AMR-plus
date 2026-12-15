#!/usr/bin/env python3
"""Build the reading packets of the reader pass: one packet for each label that a first pass or its feedback round
missed, split into chunk files for N readers with disjoint labels. Deterministic; no model call.

usage: reading_packets.py --realvuln RV --first WORK --feedback WORK --readers 4 --out DIR

A packet is the first-pass digest of miss_modes.py. When the feedback round also missed the label and its finding
evidence differs, the packet adds every finding near the label in the feedback run, with the text of the new ones.
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import miss_modes as mm  # noqa: E402

CHUNK_BYTES = 52_000


def keys(evidence):
    return {(v["stage"], v["file"], v["start"], v["cwe"])
            for name in ("final_compatible", "map_compatible", "final_nearest_outside", "map_nearest_outside")
            for v in evidence[name]}


def delta(row, run, label, first_row):
    """The feedback run's findings near a label, with text for those the first pass did not have."""
    ev = row["evidence"]
    old = keys(first_row["evidence"]) if first_row else set()
    out = [f"--- AMR+ (feedback round) run of the same label: outcome=missed observed={row['observed']} "
           f"script_mode={row['mode']}. Finding ids below are ids of the AMR+ run."]
    for reader in ev["readers"]:
        if reader["kind"] != "feedback":
            continue
        worker = run["workers"][reader["worker"]]
        question = run["questions"].get(reader["worker"]) or {}
        own = [f for f in (worker.get("answer") or {}).get("findings") or [] if isinstance(f, dict)]
        out.append(f"  feedback worker {reader['worker']} read {reader['ranges'][:3]} status={reader['status']}/"
                   f"{reader['outcome']} turns={reader['turns_used']} wrap_up={reader['wrap_up_ran']}; "
                   f"{len(own)} finding(s); question: {mm.short(question.get('question'), 200)}")
    for title, name in (("final findings within 10 lines", "final_compatible"),
                        ("Map and feedback findings within 10 lines", "map_compatible"),
                        ("nearest final findings outside 10 lines, same file", "final_nearest_outside"),
                        ("nearest Map and feedback findings outside 10 lines, same file", "map_nearest_outside")):
        out.append(f"  {title}: {len(ev[name])}")
        for view in ev[name][:5]:
            new = (view["stage"], view["file"], view["start"], view["cwe"]) not in old
            shown = set() if new else {(view["file"], view["start"], view["cwe"])}
            lines = mm.describe_finding(view, run, row["file"], shown)
            lines[0] = lines[0].replace("    - ", "    - NEW " if new else "    - kept ", 1)
            out += lines
    gone = old - keys(ev)
    if gone:
        out.append("  first-pass findings no longer listed near the label: " +
                   "; ".join(f"{stage} line {start} {cwe}" for stage, _, start, cwe in sorted(gone, key=str)))
    mentions = mm.other_anchor_candidates(run, label)
    out.append(f"  final findings in other files that name this file: {len(mentions)}")
    for finding in mentions[:3]:
        out.append(f"    - ['{finding.get('id')}'] {mm.norm_path(finding.get('file'))}:{finding.get('line_range')} "
                   f"{finding.get('cwe')} {mm.short(finding.get('title'), 150)}")
    return mm.redact("\n".join(out)) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--realvuln", required=True)
    parser.add_argument("--first", required=True)
    parser.add_argument("--feedback", required=True)
    parser.add_argument("--readers", type=int, default=4)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    bench = mm.Bench(args.realvuln)
    packets = collections.defaultdict(list)  # repo -> [(label, text, index entry)]
    first_work, feedback_work = Path(args.first).resolve(), Path(args.feedback).resolve()
    feedback_runs = {}
    for arm, run_dir in mm.run_dirs(feedback_work):
        run = mm.load_trace_run(bench, feedback_work, arm, run_dir)
        run["work"] = feedback_work.name
        feedback_runs[(run["repo"], run["rep"])] = (run, {r["label"]: r for r in mm.attribute_run(bench, run)})
    for arm, run_dir in mm.run_dirs(first_work):
        run = mm.load_trace_run(bench, first_work, arm, run_dir)
        run["work"] = first_work.name
        rows = {r["label"]: r for r in mm.attribute_run(bench, run)}
        fb_run, fb_rows = feedback_runs.get((run["repo"], run["rep"]), (None, {}))
        for label in bench.labels(run["repo"]):
            row, fb_row = rows[label["id"]], fb_rows.get(label["id"])
            entry = {"repo": run["repo"], "label": label["id"], "first": row["outcome"],
                     "feedback": fb_row["outcome"] if fb_row else None, "needs_fb_verdict": False,
                     "first_fingerprint": row["evidence"]["fingerprint"],
                     "feedback_fingerprint": fb_row["evidence"]["fingerprint"] if fb_row else None}
            if row["outcome"] == "missed":
                text = mm.digest(row, run, label, run.get("root"))
                if fb_row is None:
                    pass
                elif fb_row["outcome"] == "matched":
                    text += "--- AMR+ (feedback round) run of the same label: outcome=matched. Give no fb verdict.\n"
                elif fb_row["evidence"]["fingerprint"] == row["evidence"]["fingerprint"]:
                    text += ("--- AMR+ (feedback round) run of the same label: outcome=missed, same finding "
                             "evidence. Give no fb verdict.\n")
                else:
                    text += delta(fb_row, fb_run, label, row)
                    entry["needs_fb_verdict"] = True
            elif fb_row and fb_row["outcome"] == "missed":
                text = ("(The first pass matched this label; the feedback round lost it. Judge the AMR+ run below "
                        "and give it as the fb verdict; set the first-pass verdict to null.)\n" +
                        mm.digest(fb_row, fb_run, label, fb_run.get("root")))
                entry["needs_fb_verdict"] = True
            else:
                continue
            packets[run["repo"]].append((label["id"], text, entry))
    out = Path(args.out)
    bins = [[] for _ in range(args.readers)]
    sizes = [0] * args.readers
    for repo, items in sorted(packets.items(), key=lambda kv: -sum(len(t) for _, t, _ in kv[1])):
        target = sizes.index(min(sizes))
        bins[target] += items
        sizes[target] += sum(len(text) for _, text, _ in items)
    index = []
    for number, items in enumerate(bins, 1):
        folder = out / f"reader-{number}"
        folder.mkdir(parents=True, exist_ok=True)
        chunk, size, chunks = [], 0, []
        for label, text, entry in items:
            if chunk and size + len(text) > CHUNK_BYTES:
                chunks.append(chunk)
                chunk, size = [], 0
            chunk.append((label, text, entry))
            size += len(text)
        if chunk:
            chunks.append(chunk)
        for chunk_number, chunk in enumerate(chunks, 1):
            name = f"chunk-{chunk_number:02d}.txt"
            (folder / name).write_text("\n".join(text for _, text, _ in chunk))
            for label, _, entry in chunk:
                index.append(dict(entry, reader=number, chunk=name))
    mm.write_jsonl(out / "index.jsonl", index)
    for number, size in enumerate(sizes, 1):
        count = sum(1 for e in index if e["reader"] == number)
        print(f"reader-{number}: {count} labels, {size} bytes, "
              f"{len({e['chunk'] for e in index if e['reader'] == number})} chunks, "
              f"repos {sorted({e['repo'] for e in index if e['reader'] == number})}")
    print(f"{len(index)} packets, {sum(e['needs_fb_verdict'] for e in index)} need a feedback verdict")


if __name__ == "__main__":
    main()
