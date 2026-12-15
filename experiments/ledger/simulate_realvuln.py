"""Simulate a ledger-driven second pass on finished RealVuln MapReduce replicates, without model calls.

For each replicate that has a plan, build its coverage ledger (ledger.py), take a pool of files the first pass left
uncovered, order the pool with a targeting rule, and spend a budget reading whole files in that order. A rule sees only
the ledger (paths, sizes, what was assigned, read and flagged), never the labels. The labels only score the result:

- reachable: missed labels whose file the second pass reads, among labels the first pass lost to coverage (no selector
  matched the file, or its lines were never reached). An upper bound: the second pass recognises everything it reads.
- expected: reachable times the repository's measured recognition rate, the share of labels MapReduce found when an
  assigned worker read their lines.
- cost: lines read times the replicate's own Map cost per line read (Map cost is linear in lines read).

The comparison is a second full replicate: the labels another planned replicate of the same repository adds, and its cost.

    python3 evals/ledger/simulate_realvuln.py --work WORK --benchmark REALVULN --results RESULTS_DIR --out OUT
"""

import argparse
import json
import random
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "realvuln"))
import ledger as L  # noqa: E402

COVERAGE_STAGES = {"not_selected", "lines_not_read", "not_dispatched", "shard_not_finished"}
READ_STAGES = {"found", "wrong_cwe", "reduce_dropped", "read_not_flagged"}
BUDGETS = [0.1, 0.25, 0.5, 1.0, 2.0, None]  # fractions of the replicate's own cost; None reads the whole pool
CODE = {"java", "kt", "scala", "groovy", "py", "js", "jsx", "mjs", "cjs", "ts", "tsx", "go", "rb", "php", "cs", "rs",
        "c", "cc", "cpp", "h", "hpp", "swift", "dart", "ex", "exs"}
MARKUP_CONFIG = {"html", "htm", "jsp", "jspx", "ejs", "hbs", "pug", "vue", "svelte", "erb", "jinja", "j2", "xml", "yml",
                 "yaml", "properties", "toml", "ini", "conf", "cfg", "env", "sql", "graphql", "gql", "json"}
GENERATED = ("lock", "min.js", "min.css", ".map", "package-lock.json", "yarn.lock", "pnpm-lock.yaml")
KEYWORDS = ("auth", "login", "logout", "session", "secur", "passw", "token", "jwt", "oauth", "crypt", "cipher", "hash",
            "secret", "key", "admin", "user", "account", "permission", "role", "access", "acl", "upload", "download",
            "file", "export", "import", "report", "query", "sql", "search", "filter", "controller", "servlet",
            "resource", "api", "route", "handler", "endpoint", "rest", "view", "template", "config", "setting",
            "payment", "order", "cart", "redirect", "url", "parse", "serial", "exec", "command", "shell", "process",
            "render", "mail", "xml")


TEST_DIR = re.compile(r"^(tests?|__tests__|specs?|e2e|testing|test-?utils?|testdata|fixtures?)$|(^|[-_])(e2e|tests?|it)([-_]|$)",
                      re.I)
TEST_FILE = re.compile(r"((Test|Tests|IT)\.(java|kt|scala)|\.(spec|test)\.[cm]?[jt]sx?|_test\.(go|py)|^test_[^/]*\.py)$")


def is_test(path):
    """Test code by a directory segment or the file name. RealVuln labels only application code."""
    *dirs, name = path.split("/")
    return any(TEST_DIR.search(d) for d in dirs) or bool(TEST_FILE.search(name))


def tier(path):
    """0 source code, 1 markup and configuration, 2 everything else (docs, generated, assets)."""
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith(GENERATED):
        return 2
    ext = name.rsplit(".", 1)[-1] if "." in name else name.lstrip(".")
    return 0 if ext in CODE else 1 if ext in MARKUP_CONFIG else 2


def keyword_score(path):
    lowered = path.lower()
    return sum(word in lowered for word in KEYWORDS)


def shared_depth(path, others):
    parts = path.split("/")[:-1]
    best = 0
    for other in others:
        o = other.split("/")[:-1]
        n = 0
        while n < min(len(parts), len(o)) and parts[n] == o[n]:
            n += 1
        best = max(best, n)
    return best


def dir_distance(path, others):
    """Folder steps from this file's directory to the nearest other file's directory (0: same folder), capped at 6."""
    mine = path.split("/")[:-1]
    best = 6
    for other in others:
        theirs = other.split("/")[:-1]
        k = 0
        while k < min(len(mine), len(theirs)) and mine[k] == theirs[k]:
            k += 1
        best = min(best, (len(mine) - k) + (len(theirs) - k))
        if best == 0:
            break
    return best


def rules(ledger):
    """Name -> sort key over the pool; lower keys are read first. Every key ends in the file size, so ties favour cheap
    files."""
    files = ledger["files"]
    flagged = [p for p, f in files.items() if f.get("flagged")]
    assigned = [p for p, f in files.items() if f.get("assigned")]
    flagged_dirs = {p: -shared_depth(p, flagged) for p in files}
    return {
        "smallest_first": lambda p: (files[p]["lines"],),
        "code_first": lambda p: (tier(p), files[p]["lines"]),
        "keywords": lambda p: (tier(p), -keyword_score(p), files[p]["lines"]),
        "near_flagged": lambda p: (tier(p), flagged_dirs[p], files[p]["lines"]),
        "near_assigned": lambda p: (tier(p), -shared_depth(p, assigned) if assigned else 0, files[p]["lines"]),
        "keywords_near_flagged": lambda p: (tier(p), -keyword_score(p) + flagged_dirs[p], files[p]["lines"]),
        # Designed on the development analysis (dev-analysis/RESULTS.md), so its development figures are optimistic.
        "folder_size": lambda p: (tier(p), dir_distance(p, flagged), not 50 <= files[p]["lines"] < 400,
                                  files[p]["lines"]),
    }


def pools(ledger):
    scope = {p: f for p, f in ledger["files"].items() if f["status"] in L.IN_SCOPE}
    return {"unread": [p for p, f in scope.items() if not f["read"]],
            "unassigned": [p for p, f in scope.items() if not f["assigned"]]}


def spend(order, files, per_line, budget):
    """Files read in order until the next one would exceed the budget (None: read all)."""
    chosen, spent = [], 0.0
    for path in order:
        price = files[path]["lines"] * per_line
        if budget is not None and spent + price > budget:
            continue
        chosen.append(path)
        spent += price
    return chosen, spent


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, required=True, help="RealVuln campaign work directory")
    parser.add_argument("--benchmark", type=Path, required=True, help="RealVuln checkout")
    parser.add_argument("--results", type=Path, required=True, help="frozen-baseline results directory")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--shuffles", type=int, default=100)
    args = parser.parse_args()

    import realvuln as rv
    bench = rv.Benchmark(args.benchmark)
    scorer = rv.Scorer(bench)
    stages = {}
    for row in json.loads((args.results / "miss" / "miss-breakdown.json").read_text()):
        stages[(row["repo"], row["rep"], row["label"])] = row

    truth, recognition = {}, {}
    for row in stages.values():
        repo = row["repo"]
        if repo not in truth:
            labels = [f for f in json.loads(bench.ground_truth(repo).read_text())["findings"]
                      if f.get("is_vulnerable") and not scorer.is_non_scoring(f)]
            truth[repo] = {f["id"]: {f["file"], *(a.get("file") for a in f.get("acceptable_locations", []))}
                           for f in labels}
        if row["stage"] in READ_STAGES and row["selected"]:
            hit, seen = recognition.get(repo, (0, 0))
            recognition[repo] = (hit + (row["stage"] == "found"), seen + 1)
    recognition = {repo: hit / seen for repo, (hit, seen) in recognition.items()}

    runs, ledgers_out = [], {}
    records = sorted((args.results / "records" / "mapreduce").glob("*/record.json"))
    for path in records:
        record = json.loads(path.read_text())
        repo, rep = record["repo"], record["repetition"]
        ledger = L.build(args.work / record["artifacts"], args.work / "snapshots" / repo)
        if ledger is None:
            continue
        summary = L.summary(ledger)
        ledgers_out[f"{repo}-{rep}"] = ledger
        lines_read = sum(s["lines_read"] for s in ledger["shards"] if s["dispatched"])
        per_line = summary["map_cost_usd"] / max(lines_read, 1)
        run_cost = record["usage"]["cost_usd"]
        labels = truth[repo]
        found = set(record["scores"]["final"]["matched_labels"])
        coverage_missed = {lid for lid in labels if lid not in found and (
            stages[(repo, rep, lid)]["stage"] in COVERAGE_STAGES
            or (stages[(repo, rep, lid)]["stage"] == "read_not_flagged" and not stages[(repo, rep, lid)]["selected"]))}
        row = {"repo": repo, "rep": rep, "labels": len(labels), "found": len(found), "cost_usd": run_cost,
               "per_line_usd": per_line, "summary": summary, "coverage_missed": len(coverage_missed), "sim": {}}
        for pool_name, pool in pools(ledger).items():
            row["sim"][pool_name] = {"pool_files": len(pool),
                                     "pool_lines": sum(ledger["files"][p]["lines"] for p in pool)}
            orders = {name: sorted(pool, key=key) for name, key in rules(ledger).items()}
            rng = random.Random(f"{repo}-{rep}-{pool_name}")
            for budget in BUDGETS:
                cap = None if budget is None else budget * run_cost
                tag = "all" if budget is None else str(budget)
                cell = {}
                for name, order in orders.items():
                    chosen, spent = spend(order, ledger["files"], per_line, cap)
                    reach = {lid for lid in coverage_missed if labels[lid] & set(chosen)}
                    cell[name] = {"files": len(chosen), "cost_usd": round(spent, 4), "reachable": len(reach)}
                samples = []
                for _ in range(args.shuffles if budget is not None else 1):
                    order = pool[:]
                    rng.shuffle(order)
                    chosen, spent = spend(order, ledger["files"], per_line, cap)
                    samples.append((len(chosen), spent, len({lid for lid in coverage_missed if labels[lid] & set(chosen)})))
                cell["random"] = {"files": statistics.mean(s[0] for s in samples),
                                  "cost_usd": round(statistics.mean(s[1] for s in samples), 4),
                                  "reachable": statistics.mean(s[2] for s in samples)}
                row["sim"][pool_name][tag] = cell
        runs.append(row)

    # A second full replicate: what another planned replicate of the same repository adds, at its cost.
    found_sets = {}
    for path in records:
        record = json.loads(path.read_text())
        if record["status"] != "plan_failed":
            found_sets[(record["repo"], record["repetition"])] = (set(record["scores"]["final"]["matched_labels"]),
                                                                  record["usage"]["cost_usd"])
    for row in runs:
        mine, cost = found_sets[(row["repo"], row["rep"])]
        others = [v for (repo, rep), v in found_sets.items() if repo == row["repo"] and rep != row["rep"]]
        row["second_replicate"] = {
            "gain": statistics.mean(len(mine | theirs) - len(mine) for theirs, _ in others) if others else None,
            "cost_ratio": statistics.mean(c / cost for _, c in others) if others else None}

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "simulation.json").write_text(json.dumps({"recognition_rate": recognition, "budgets": BUDGETS,
                                                          "runs": runs}, indent=1) + "\n")
    (args.out / "ledgers.json").write_text(json.dumps(ledgers_out, separators=(",", ":")) + "\n")
    print(json.dumps({"runs": len(runs), "recognition_rate": {k: round(v, 3) for k, v in recognition.items()}}))


if __name__ == "__main__":
    main()
