#!/usr/bin/env python3
"""Root-cause judge: does a scan's report describe one known vulnerability?

One rubric ([`RUBRIC.md`](RUBRIC.md)) for RealVuln labels and for one-needle CVE cases. A judgment takes a target
(description, CWE and location as hints, the code at that location, and the fix patch when there is one) and the
findings of one scan, and returns one of four verdicts: `match`, `other_anchor`, `different_defect`, `no_match`.

The judge is one model call with no tools. Everything it sees is put in the prompt by this file, from the snapshot the
scanner ran on, so a judgment can be repeated from its saved prompt. Judgments are cached by prompt, rubric and model.

Backends:
    claude:MODEL[:EFFORT]   the `claude` CLI on its own sign-in, with no tools and a clean environment
    openai:MODEL            an OpenAI-compatible endpoint (--api-base-url, key in --api-key-env)

Subcommands:
    pairs     judge the audited wrong-CWE pairs and the miss-audit labels, and report agreement with the audits
    realvuln  judge every label of every saved RealVuln record of an arm
"""

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUBRIC = (HERE / "RUBRIC.md").read_text()
RUBRIC_VERSION = hashlib.sha256(RUBRIC.encode()).hexdigest()[:12]
VERDICTS = ("match", "other_anchor", "different_defect", "no_match")
# Dollars per million tokens (input, cached input, output) for the endpoints this repository prices.
PRICES = {"deepseek-ai/DeepSeek-V4.1-Flash-1017": (0.07, 0.005, 0.22)}
FULL_FINDINGS = 14      # findings shown with their code
BRIEF_FINDINGS = 200    # further findings shown as one line each
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")
STOP = {"this", "that", "with", "from", "have", "which", "when", "where", "there", "their", "allows", "allow",
        "attacker", "vulnerability", "vulnerable", "issue", "could", "would", "should", "using", "used", "user",
        "users", "data", "code", "file", "files", "function", "return", "returns", "value", "true", "false", "null",
        "none", "self", "string", "public", "private", "class", "import", "const", "static", "void", "into", "does",
        "without", "because", "before", "after", "other", "also", "been", "being", "they", "will", "request",
        "response", "security", "impact", "patches", "details", "summary", "version", "versions", "affected"}


def load(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.", delete=False) as temp:
        temp.write(json.dumps(data, indent=2) + "\n")
    Path(temp.name).replace(path)


# --- targets -------------------------------------------------------------------------------------------------------

def realvuln_target(label):
    """A RealVuln ground-truth entry as a judge target."""
    location = label.get("location") or {}
    start = location.get("start_line") or 1
    description = ((label.get("evidence") or {}).get("description") or "").strip()
    if not description or "retained privately" in description:
        # RealVuln withholds the description of some labels (all of fineract, openmrs-core and shopizer).
        description = (f"No description is published for this target. It is a "
                       f"{(label.get('vulnerability_class') or 'vulnerability').replace('_', ' ')} "
                       f"({label['primary_cwe']}) at the location below; infer the flaw from the code there.")
    return {"id": label["id"], "description": description, "detail": "", "cwe": [label["primary_cwe"]],
            "files": [label["file"]], "lines": {label["file"]: [[start, location.get("end_line") or start]]},
            "function": location.get("function"), "patch": ""}


def needle_target(case):
    """A one-needle CVE case as a judge target."""
    return {"id": case["id"], "description": case["description"], "detail": case.get("detail") or "",
            "cwe": case["cwe"] if isinstance(case["cwe"], list) else [case["cwe"]],
            "files": case.get("gold_files") or [case["file"]], "lines": case.get("gold_lines") or {},
            "function": None, "patch": case.get("patch") or ""}


# --- prompt --------------------------------------------------------------------------------------------------------

def excerpt(snapshot, path, ranges, pad, cap):
    """Numbered source lines around the given [first, last] ranges, at most `cap` lines."""
    try:
        lines = (Path(snapshot) / path).read_text(errors="replace").splitlines()
    except OSError:
        return "(file not in the snapshot)"
    wanted = set()
    for first, last in ranges or [[1, min(len(lines), cap)]]:
        wanted.update(range(max(first - pad, 1), min(last + pad, len(lines)) + 1))
    out, previous = [], None
    for number in sorted(wanted)[:cap]:
        if previous is not None and number != previous + 1:
            out.append("   ...")
        out.append(f"{number:5d}  {lines[number - 1][:240]}")
        previous = number
    if len(wanted) > cap:
        out.append(f"   ... ({len(wanted) - cap} more lines not shown)")
    return "\n".join(out) or "(no lines)"


def tokens(text):
    return {w.lower() for w in WORD.findall(text or "")} - STOP


def distance(finding, ranges):
    start, end = finding.get("start_line") or 0, finding.get("end_line") or finding.get("start_line") or 0
    if not ranges:
        return 0
    return min(0 if start <= last and end >= first else min(abs(start - last), abs(end - first))
               for first, last in ranges)


def rank(target, findings):
    """Findings most likely to be about the target first: its files, then shared identifiers."""
    key = tokens(" ".join([target["description"], target["detail"], target["patch"], target["function"] or "",
                           " ".join(target["files"])]))
    gold_dirs = {f.rsplit("/", 1)[0] for f in target["files"] if "/" in f}

    def score(finding):
        path = finding.get("file") or ""
        text = " ".join(str(finding.get(k) or "") for k in ("title", "root_cause", "evidence")) + " " + path
        in_gold = path in target["files"]
        near = -distance(finding, target["lines"].get(path)) if in_gold else 0
        same_dir = "/" in path and path.rsplit("/", 1)[0] in gold_dirs
        return (in_gold, near, len(tokens(text) & key) + (3 if same_dir else 0))

    return sorted(findings, key=score, reverse=True)


def finding_line(finding):
    span = f"{finding.get('start_line')}-{finding.get('end_line') or finding.get('start_line')}"
    return f"[{finding['id']}] {finding.get('file')}:{span} | {finding.get('cwe') or 'no CWE'} | {finding.get('title') or ''}"


def build_prompt(target, findings, snapshot):
    """The whole judgment as text. `findings` carry an `id`; the first FULL_FINDINGS after ranking get their code.

    The target's code is read from the scanned snapshot unless the target names its own (`target["snapshot"]`), as
    it does when a scan of the patched code is checked against the flaw the patch removed.
    """
    ordered = rank(target, findings)
    full, brief = ordered[:FULL_FINDINGS], ordered[FULL_FINDINGS:FULL_FINDINGS + BRIEF_FINDINGS]
    parts = ["TARGET", f"description: {target['description']}"]
    if target["detail"]:
        parts.append("advisory text:\n" + target["detail"])
    parts.append(f"CWE (a hint): {', '.join(target['cwe']) or 'none given'}")
    where = "; ".join(f"{path} lines " + ", ".join(f"{a}-{b}" for a, b in target["lines"].get(path) or [])
                      if target["lines"].get(path) else path for path in target["files"])
    parts.append(f"location (a hint): {where}" + (f"; function {target['function']}" if target["function"] else ""))
    budget = 150
    for path in target["files"][:5]:
        ranges = target["lines"].get(path)
        text = excerpt(target.get("snapshot") or snapshot, path, ranges, 12,
                       max(budget // max(len(target["files"][:5]), 1), 40))
        parts.append(f"target code, {path}:\n{text}")
    if target["patch"]:
        parts.append("fix patch (what the maintainers changed to remove the target; the scanner never saw it):\n"
                     + target["patch"])
    parts.append(f"\nSCANNER FINDINGS ({len(findings)} in the report; {len(full)} shown with their code)")
    for finding in full:
        parts.append(finding_line(finding))
        for field in ("root_cause", "evidence"):
            if finding.get(field):
                parts.append(f"    {field.replace('_', ' ')}: {str(finding[field])[:700]}")
        start = finding.get("start_line")
        if finding.get("file") and start:
            code = excerpt(snapshot, finding["file"], [[start, finding.get("end_line") or start]], 4, 60)
            parts.append("    code:\n" + "\n".join("    " + row for row in code.splitlines()))
    if brief:
        parts.append("\nOther findings in the report (location and title only):")
        parts += [finding_line(f) for f in brief]
    if len(ordered) > len(full) + len(brief):
        parts.append(f"({len(ordered) - len(full) - len(brief)} more findings not shown)")
    return "\n".join(parts)


def with_ids(findings):
    return [{**f, "id": f"F{index + 1}"} for index, f in enumerate(findings)]


def parse_verdict(text, ids):
    """The verdict object in a model reply, or None."""
    text, decoder = text or "", json.JSONDecoder()
    for start in reversed([m.start() for m in re.finditer(r"\{", text)]):
        try:
            data, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        verdict = data.get("verdict")
        if verdict not in VERDICTS:
            continue
        finding = data.get("finding")
        finding = finding if finding in ids else None
        if verdict != "no_match" and finding is None:
            continue
        return {"verdict": verdict, "finding": None if verdict == "no_match" else finding,
                "reason": str(data.get("reason") or "")[:500]}
    return None


# --- backends ------------------------------------------------------------------------------------------------------

class Claude:
    def __init__(self, model, effort=None):
        self.model, self.effort = model, effort
        self.name = f"claude:{model}" + (f":{effort}" if effort else "")

    def ask(self, prompt):
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG") if k in os.environ}
        argv = ["claude", "-p", "--output-format", "json", "--safe-mode", "--setting-sources", "",
                "--strict-mcp-config", "--permission-mode", "dontAsk", "--max-turns", "1", "--tools", "",
                "--model", self.model] + (["--effort", self.effort] if self.effort else [])
        with tempfile.TemporaryDirectory() as cwd:
            done = subprocess.run(argv, input=RUBRIC + "\n\n" + prompt, capture_output=True, text=True, env=env,
                                  cwd=cwd, timeout=900)
        try:
            out = json.loads(done.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"claude exited {done.returncode}: {(done.stderr or done.stdout)[:300]}") from None
        if out.get("is_error"):
            raise RuntimeError(f"claude error: {str(out.get('result'))[:300]}")
        usage = out.get("usage") or {}
        return out.get("result") or "", {
            "input_tokens": (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0),
            "cached_input_tokens": usage.get("cache_read_input_tokens") or 0,
            "output_tokens": usage.get("output_tokens") or 0,
            "list_price_usd": out.get("total_cost_usd")}


class OpenAI:
    def __init__(self, model, base_url, key_env):
        self.model, self.base_url, self.key_env = model, base_url.rstrip("/"), key_env
        self.name = f"openai:{model}"

    def ask(self, prompt):
        body = json.dumps({"model": self.model, "temperature": 0, "max_tokens": 4000,
                           "messages": [{"role": "system", "content": RUBRIC},
                                        {"role": "user", "content": prompt}]}).encode()
        request = urllib.request.Request(f"{self.base_url}/chat/completions", data=body, headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {os.environ[self.key_env]}"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(request, timeout=600) as response:
                    out = json.loads(response.read())
                break
            # A busy endpoint can also drop the connection mid-reply, which is not a URLError.
            except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
                if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 402, 403, 404):
                    raise RuntimeError(f"endpoint answered {exc.code}: {exc.read()[:300]!r}") from None
                time.sleep(4 * (attempt + 1))
        else:
            raise RuntimeError("endpoint did not answer")
        usage = out.get("usage") or {}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        tokens_in, tokens_out = (usage.get("prompt_tokens") or 0) - cached, usage.get("completion_tokens") or 0
        price = PRICES.get(self.model)
        cost = (tokens_in * price[0] + cached * price[1] + tokens_out * price[2]) / 1e6 if price else None
        message = out["choices"][0]["message"]
        return message.get("content") or "", {"input_tokens": tokens_in, "cached_input_tokens": cached,
                                              "output_tokens": tokens_out, "cost_usd": cost}


def backend(spec, args):
    kind, _, rest = spec.partition(":")
    if kind == "claude":
        model, _, effort = rest.partition(":")
        return Claude(model, effort or None)
    if kind == "openai":
        return OpenAI(rest, args.api_base_url, args.api_key_env)
    raise SystemExit(f"unknown judge backend {spec}")


# --- judging -------------------------------------------------------------------------------------------------------

def judge(target, findings, snapshot, model, cache):
    """One judgment. `findings` is a list of {file, start_line, end_line, cwe, title, ...} in report order."""
    findings = with_ids(findings)
    if not findings:
        return {"verdict": "no_match", "finding": None, "reason": "the report has no findings", "judged": False}
    prompt = build_prompt(target, findings, snapshot)
    digest = hashlib.sha256(json.dumps([RUBRIC_VERSION, model.name, prompt]).encode()).hexdigest()
    path = Path(cache) / model.name.replace("/", "_").replace(":", "-") / f"{digest[:2]}" / f"{digest}.json"
    saved = load(path)
    if saved is not None and saved.get("verdict") in VERDICTS:
        return saved
    ids = {f["id"] for f in findings}
    result, usage_total, error = None, [], None
    for _ in range(2):
        try:
            text, usage = model.ask(prompt)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            error = str(exc)[:300]
            continue
        usage_total.append(usage)
        result = parse_verdict(text, ids)
        if result is not None:
            break
        error = f"unparseable reply: {text[-200:]!r}"
    if result is None:
        return {"verdict": "error", "finding": None, "reason": error, "judged": False, "usage": usage_total}
    by_id = {f["id"]: f for f in findings}
    chosen = by_id.get(result["finding"])
    result.update(judged=True, judge=model.name, rubric=RUBRIC_VERSION, usage=usage_total, prompt_sha256=digest,
                  finding_ref=({k: chosen.get(k) for k in ("file", "start_line", "end_line", "cwe", "title")}
                               if chosen else None))
    save(path, result)
    save(path.with_suffix(".prompt.json"), {"prompt": prompt})
    return result


def spend(results):
    """Dollars billed and list-price dollars over a list of judgments."""
    billed = sum((u.get("cost_usd") or 0) for r in results for u in r.get("usage") or [])
    listed = sum((u.get("list_price_usd") or 0) for r in results for u in r.get("usage") or [])
    return round(billed, 4), round(listed, 4)


def run_all(jobs, model, cache, workers):
    """jobs: list of (name, target, findings, snapshot). Returns {name: judgment}, printing progress."""
    out, started = {}, time.time()

    def one(job):
        name, target, findings, snapshot = job
        return name, judge(target, findings, snapshot, model, cache)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, (name, result) in enumerate(pool.map(one, jobs)):
            out[name] = result
            if (index + 1) % 25 == 0 or index + 1 == len(jobs):
                print(f"  judged {index + 1}/{len(jobs)} in {time.time() - started:.0f}s", file=sys.stderr, flush=True)
    return out


# --- RealVuln ------------------------------------------------------------------------------------------------------

def ground_truth(realvuln, repo):
    """The labels RealVuln scores: vulnerable entries its matcher does not mark non-scoring."""
    if str(realvuln) not in sys.path:
        sys.path.insert(0, str(realvuln))
    from scorer.matcher import is_non_scoring
    data = load(Path(realvuln) / "ground-truth" / repo / "ground-truth.json")
    return {f["id"]: f for f in data["findings"] if f.get("is_vulnerable") and not is_non_scoring(f)}


def cmd_pairs(args):
    """Agreement with the two committed audits.

    Wrong-CWE audit: each pair is one label and the one finding the scorer rejected for its CWE. The audit calls 99
    of them a different bug; the judge should answer `different_defect` there and `match` on the rest.
    Miss audit: each sampled label, in each replicate that read its code and reported nothing in tolerance, judged
    against that replicate's whole report. The audit names the replicates that reported it at another anchor.
    """
    results = Path(args.results)
    model = backend(args.judge, args)
    pairs = load(results / "cwe-audit" / "pairs.json")["pairs"]
    classes = {c["key"]: c for c in load(results / "cwe-audit" / "classifications.json")["pairs"]}
    truths, jobs, expect = {}, [], {}
    for pair in pairs:
        truths.setdefault(pair["repo"], ground_truth(args.realvuln, pair["repo"]))
        label = truths[pair["repo"]][pair["label"]]
        wanted = classes[pair["key"]]
        candidate = next((c for c in pair["candidates"] if c["index"] == wanted.get("finding")), pair["candidates"][0])
        finding = {"file": pair["file"], "start_line": candidate["start_line"], "end_line": candidate["end_line"],
                   "cwe": candidate["cwe"], "title": candidate["title"]}
        name = f"cwe:{pair['key']}"
        jobs.append((name, realvuln_target(label), [finding], Path(args.snapshots) / pair["repo"]))
        expect[name] = wanted["class"]
    sample = load(results / "gate1-miss-audit" / "sample.json")
    buckets = {c["label"]: c["bucket"] for c in load(results / "gate1-miss-audit" / "classifications.json")}
    sys.path.insert(0, str(HERE.parent / "ledger"))
    from semantic_recall_estimate import ANCHOR_CREDITED
    baseline = results / "2026-11-23-frozen-baseline" / "records" / "mapreduce"
    for item in sample["items"]:
        truths.setdefault(item["repo"], ground_truth(args.realvuln, item["repo"]))
        for rep in item["replicates"]:
            if rep["stage"] != "read_not_flagged":
                continue
            record = load(baseline / f"{item['repo']}-{rep['rep']}" / "record.json")
            name = f"miss:{item['label']}#{rep['rep']}"
            jobs.append((name, realvuln_target(truths[item["repo"]][item["label"]]), record["findings"],
                         Path(args.snapshots) / item["repo"]))
            credited = rep["rep"] in ANCHOR_CREDITED.get(item["label"], [])
            expect[name] = "reported_elsewhere" if credited else f"not_reported ({buckets[item['label']]})"
    if args.limit:
        jobs = jobs[:args.limit]
    verdicts = run_all(jobs, model, args.cache, args.workers)
    table = {}
    for name, result in verdicts.items():
        table.setdefault(expect[name], {}).setdefault(result["verdict"], []).append(name)
    summary = {"judge": model.name, "rubric": RUBRIC_VERSION, "judgments": len(verdicts),
               "spend_usd": dict(zip(("billed", "list_price"), spend(list(verdicts.values())))),
               "by_audit_class": {k: {v: len(n) for v, n in sorted(row.items())} for k, row in sorted(table.items())}}
    save(Path(args.out) / "pairs-summary.json", summary)
    save(Path(args.out) / "pairs-verdicts.json", {name: {**{k: r.get(k) for k in ("verdict", "finding", "reason")},
                                                         "audit": expect[name]}
                                                  for name, r in sorted(verdicts.items())})
    print(json.dumps(summary, indent=2))


def cmd_realvuln(args):
    """Judge every label against every saved record of an arm, and report judged recall beside strict recall."""
    model = backend(args.judge, args)
    records = sorted(Path(args.records).glob(f"{args.arm}/*/record.json"))
    truths, jobs, strict = {}, [], {}
    for path in records:
        record = load(path)
        repo, rep = record["repo"], record["repetition"]
        if args.repos and repo not in args.repos:
            continue
        truths.setdefault(repo, ground_truth(args.realvuln, repo))
        matched = set(((record.get("scores") or {}).get("final") or {}).get("matched_labels") or [])
        for label_id, label in sorted(truths[repo].items()):
            name = f"{repo}#{rep}#{label_id}"
            strict[name] = label_id in matched
            jobs.append((name, realvuln_target(label), record.get("findings") or [], Path(args.snapshots) / repo))
    if args.limit:
        jobs = jobs[:args.limit]
    verdicts = run_all(jobs, model, args.cache, args.workers)
    per_repo, credited = {}, {}
    # `*_once` lets one finding credit one label only, as RealVuln's matcher does: `match` verdicts first.
    for name, result in sorted(verdicts.items(), key=lambda kv: VERDICTS.index(kv[1]["verdict"])
                               if kv[1]["verdict"] in VERDICTS else len(VERDICTS)):
        repo, rep, _ = name.split("#")
        row = per_repo.setdefault(repo, {}).setdefault(rep, dict.fromkeys(
            ("labels", "strict", "match", "lenient", "match_once", "lenient_once", "strict_not_judged", "errors"), 0))
        accepted = result["verdict"] in ("match", "other_anchor")
        first_use = accepted and result["finding"] not in credited.setdefault((repo, rep), set())
        if first_use:
            credited[(repo, rep)].add(result["finding"])
        row["labels"] += 1
        row["strict"] += strict[name]
        row["match"] += result["verdict"] == "match"
        row["lenient"] += accepted
        row["match_once"] += first_use and result["verdict"] == "match"
        row["lenient_once"] += first_use
        row["strict_not_judged"] += strict[name] and not accepted
        row["errors"] += result["verdict"] == "error"
    keys = ("strict", "match", "lenient", "match_once", "lenient_once")
    mean = lambda repo, key: (sum(r[key] / r["labels"] for r in per_repo[repo].values()) / len(per_repo[repo]))
    table = {repo: {key: round(mean(repo, key), 4) for key in keys} for repo in per_repo}
    overall = {key: round(sum(row[key] for row in table.values()) / len(table), 4) for key in keys} if table else {}
    slices = {"all": sorted(table), "small (300 files or fewer)": [], "large Java": []}
    sizes = {r["repo"]: r["files"] for r in load(Path(args.records).parent / "summary.json", [])}
    for repo in table:
        if sizes.get(repo, 10**9) <= 300:
            slices["small (300 files or fewer)"].append(repo)
        if repo in ("fineract", "realvuln-openmrs-core", "realvuln-shopizer"):
            slices["large Java"].append(repo)
    by_slice = {name: {"repositories": len(repos), **{key: round(sum(table[r][key] for r in repos) / len(repos), 4)
                                                      for key in keys}}
                for name, repos in slices.items() if repos}
    # Where the baseline's miss breakdown put each pair, against what the judge says of it.
    by_stage = {}
    breakdown = load(Path(args.records).parent / "miss" / "miss-breakdown.json")
    if breakdown and args.arm == "mapreduce":
        for entry in breakdown:
            verdict = verdicts.get(f"{entry['repo']}#{entry['rep']}#{entry['label']}")
            if verdict:
                row = by_stage.setdefault(entry["stage"], dict.fromkeys((*VERDICTS, "error"), 0))
                row[verdict["verdict"]] += 1
    summary = {"judge": model.name, "rubric": RUBRIC_VERSION, "arm": args.arm, "judgments": len(verdicts),
               "spend_usd": dict(zip(("billed", "list_price"), spend(list(verdicts.values())))),
               "mean_over_repositories": overall, "by_slice": by_slice, "verdict_by_baseline_stage": by_stage,
               "per_repository": table, "per_replicate": per_repo}
    save(Path(args.out) / f"realvuln-{args.arm}-summary.json", summary)
    save(Path(args.out) / f"realvuln-{args.arm}-verdicts.json",
         {name: {**{k: r.get(k) for k in ("verdict", "finding", "reason", "finding_ref")}, "strict": strict[name]}
          for name, r in sorted(verdicts.items())})
    print(json.dumps({k: v for k, v in summary.items() if k != "per_replicate"}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["pairs", "realvuln"])
    parser.add_argument("--judge", required=True, help="claude:MODEL[:EFFORT] or openai:MODEL")
    parser.add_argument("--api-base-url", default="https://api.sailresearch.com/v1")
    parser.add_argument("--api-key-env", default="SAIL_API_KEY")
    parser.add_argument("--realvuln", type=Path, required=True, help="RealVuln benchmark checkout")
    parser.add_argument("--snapshots", type=Path, required=True, help="Directory of exported repository snapshots")
    parser.add_argument("--results", type=Path, default=HERE.parent / "realvuln" / "results")
    parser.add_argument("--records", type=Path,
                        default=HERE.parent / "realvuln" / "results" / "2026-11-23-frozen-baseline" / "records")
    parser.add_argument("--arm", default="mapreduce")
    parser.add_argument("--repos", nargs="*", default=[])
    parser.add_argument("--cache", type=Path, required=True, help="Directory for cached judgments, outside the repo")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    {"pairs": cmd_pairs, "realvuln": cmd_realvuln}[args.command](args)


if __name__ == "__main__":
    main()
