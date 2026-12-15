#!/usr/bin/env python3
"""Write the per-repository context that a Map pass gets through `--map-context-file`.

Two kinds, each from a finished MapReduce replicate's own artifacts, so neither sees anything the scan did not:

    plan    the plan's selector purposes and limitations, as written by the planner. Map workers normally see only
            a selector's ID beside each candidate, not what the selector is for. No model call.
    model   a short security model of the repository, written by one model call from a digest: the directory
            tree, the README's opening, the plan, and a sample of the lines each selector matched. It says how the
            code normally authenticates, validates and reaches dangerous operations, so a worker that sees a few
            files can tell which code departs from the rest.

    python3 evals/needles/security_model.py --kind model --cases CASES --splits dev --work WORK --snapshots SNAPSHOTS
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "realvuln"))
import realvuln as RV  # noqa: E402

CWE = re.compile(r"(?i)\(?\bCWE[-–—:# ]?\s?\d+\)?")
PLAN_HEADER = "WHAT THE PLAN LOOKED FOR IN THIS REPOSITORY (candidates below carry the rule's ID):"
MODEL_HEADER = ("SECURITY MODEL OF THIS REPOSITORY (written before the scan from its layout and the plan; "
                "check it against the code you read):")
ASK = """Write the security model of the repository described below. It will be given to code reviewers who each \
see only a few files, so that they can tell when a piece of code departs from how the rest of the repository does \
things.

Use at most 350 words, as short plain bullets under these headings:
1. What it is, and who can reach it (which inputs come from someone untrusted).
2. Entry points: how handlers, commands, parsers or public functions are declared.
3. How access is controlled, and where the check normally sits.
4. How untrusted input is validated, normalized or escaped, naming the helper functions.
5. Dangerous operations, and the safe wrapper the code normally uses for each.
6. Rules the code normally follows. A place that breaks one is a likely bug.

State only what the evidence below supports, and write "not seen" under a heading otherwise. Do not list \
vulnerabilities and do not name weakness classes by number."""


def scrub(text):
    """Drop CWE identifiers, as the engine does for plan context, so the context carries no weakness-class hint."""
    # Collapse runs of spaces left by a removed identifier; keep line breaks, which a written model's headings need.
    text = re.sub(r"[ \t]{2,}", " ", CWE.sub("", text or ""))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def plan_context(plan):
    decomposition = plan.get("decomposition") or {}
    rows = [f"- {s['id']}: {scrub(s.get('purpose'))}" for s in decomposition.get("selectors", [])]
    limits = scrub(decomposition.get("limitations"))
    return "\n".join([PLAN_HEADER, *rows] + ([f"What the plan does not cover: {limits}"] if limits else []))


def digest(plan, shards, snapshot, per_selector=10):
    """What the model writer sees: layout, README opening, the plan, and sample matches."""
    files = sorted(p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file())
    tops = Counter("/".join(f.split("/")[:2]) if "/" in f else f for f in files)
    layout = "\n".join(f"  {name} ({count})" if count > 1 else f"  {name}" for name, count in tops.most_common(60))
    readme = next((p for p in sorted(snapshot.glob("README*")) if p.is_file()), None)
    opening = "\n".join(readme.read_text(errors="replace").splitlines()[:50]) if readme else "(no README)"
    samples = {}
    for shard in shards:
        for signal in shard["signals"]:
            rows = samples.setdefault(signal["selector_id"], [])
            if len(rows) < per_selector:
                rows.append(f"    {signal['file']}:{signal.get('line')}: {str(signal.get('evidence'))[:160]}")
    matched = "\n".join(f"  {sid}\n" + "\n".join(rows) for sid, rows in samples.items())
    return (f"LAYOUT ({len(files)} files; top-level entries with file counts):\n{layout}\n\n"
            f"README OPENING:\n{opening[:3000]}\n\n{plan_context(plan)}\n\nSAMPLE OF MATCHED LINES:\n{matched[:14000]}")


def ask_claude(model, effort, prompt):
    """One call of the `claude` CLI on its own sign-in, with no tools and a clean environment. Nothing is billed;
    the cost returned is the CLI's list-price figure."""
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG") if k in os.environ}
    argv = ["claude", "-p", "--output-format", "json", "--safe-mode", "--setting-sources", "", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--max-turns", "1", "--tools", "", "--model", model,
            "--effort", effort or "high"]
    with tempfile.TemporaryDirectory() as cwd:
        done = subprocess.run(argv, input=prompt, capture_output=True, text=True, env=env, cwd=cwd, timeout=900)
    try:
        out = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude exited {done.returncode}: {(done.stderr or done.stdout)[:300]}") from None
    if out.get("is_error"):
        raise RuntimeError(f"claude error: {str(out.get('result'))[:300]}")
    return (out.get("result") or "").strip(), out.get("total_cost_usd") or 0.0


def ask(args, prompt):
    if args.writer:
        model, _, effort = args.writer.partition(":")[2].partition(":")
        return ask_claude(model, effort, prompt)
    body = json.dumps({"model": args.model, "temperature": 0, "max_tokens": 4000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    request = urllib.request.Request(f"{args.api_base_url.rstrip('/')}/chat/completions", data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {os.environ[args.api_key_env]}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                out = json.loads(response.read())
            break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError("endpoint did not answer")
    usage = out.get("usage") or {}
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    price = RV.PRICES[args.model]
    cost = ((usage.get("prompt_tokens") or 0) - cached) * price[0] + cached * price[1] \
        + (usage.get("completion_tokens") or 0) * price[2]
    return (out["choices"][0]["message"].get("content") or "").strip(), cost


def write_one(args, case):
    out = args.work / args.dir / f"{case['id']}.md"
    if out.exists():
        return 0.0
    source = args.work / "runs" / args.source_arm / f"{case['id']}-{args.source_rep}"
    planned = [p for p in RV.attempt_dirs(source) if (p / "plan.json").exists()]
    if not planned:
        print(f"{case['id']}: no plan", flush=True)
        return 0.0
    plan, shards = RV.load(planned[-1] / "plan.json"), RV.load(planned[-1] / "shards.json", [])
    cost = 0.0
    if args.kind == "plan":
        text = plan_context(plan)
    else:
        snapshot = args.snapshots / "vulnerable" / case["id"]
        written, cost = ask(args, ASK + "\n\n" + digest(plan, shards, snapshot))
        if not written:
            print(f"{case['id']}: empty model", flush=True)
            return cost
        text = MODEL_HEADER + "\n" + scrub(written)[:6000]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n")
    RV.save(out.with_suffix(".json"), {"case": case["id"], "kind": args.kind, "cost_usd": round(cost, 6),
                                       "accounting": "list_price" if args.writer else "billed",
                                       "model": (args.writer or args.model) if args.kind == "model" else None,
                                       "source": str(planned[-1])})
    return cost


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kind", choices=["plan", "model"], required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--splits", nargs="+", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--snapshots", type=Path, required=True)
    parser.add_argument("--dir", help="Subdirectory of --work for the context files (default: context-KIND)")
    parser.add_argument("--source-arm", default="mapreduce")
    parser.add_argument("--source-rep", type=int, default=1)
    parser.add_argument("--model", default="deepseek-ai/DeepSeek-V4.1-Flash-1017", choices=sorted(RV.PRICES))
    parser.add_argument("--api-base-url", default="https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    parser.add_argument("--writer", help="claude:MODEL[:EFFORT] writes the model with the claude CLI in place of "
                                         "--model on the endpoint; nothing is billed")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.writer and not args.writer.startswith("claude:"):
        raise SystemExit("--writer takes claude:MODEL[:EFFORT]")
    args.work, args.snapshots = args.work.resolve(), args.snapshots.resolve()
    args.dir = args.dir or f"context-{args.kind}"
    cases = [c for c in RV.load(args.cases)["cases"] if c["split"] in args.splits]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        costs = list(pool.map(lambda case: write_one(args, case), cases))
    print(f"{args.kind} context for {len(cases)} cases in {args.work / args.dir}; ${sum(costs):.3f}")


if __name__ == "__main__":
    main()
