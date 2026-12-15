#!/usr/bin/env python3
"""Build one-needle CVE cases from GitHub's reviewed security advisories.

A case is a real, published vulnerability pinned to the parent of the commit that fixed it, the way Cognition's
Security Swarm evaluation builds its cases. Everything is read from public GitHub data with the `gh` CLI.

    fetch    download reviewed advisories published after a date
    resolve  find each advisory's single fix commit, its parent, the files and lines the fix changed, and the
             size of the repository at the parent
    select   apply the eligibility rules, keep one case per repository, and draw the splits in a seeded order
    anchor   resolve a list of advisory IDs (the cases Cognition's post names) with the same rules
    prepare  export each case's parent commit as a snapshot without Git metadata

The work directory holds the raw advisories, one resolved file per advisory, and the snapshots. Keep it outside the
repository. The manifest `select` writes is the checked-in record.
"""

import argparse
import hashlib
import json
import random
import re
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ledger"))
from simulate_realvuln import is_test  # noqa: E402

COMMIT_URL = re.compile(r"github\.com/([^/\s]+)/([^/\s]+)/commit/([0-9a-f]{7,40})")
SOURCE_EXT = {
    "py": "python", "pyi": "python", "js": "javascript", "jsx": "javascript", "mjs": "javascript",
    "cjs": "javascript", "ts": "typescript", "tsx": "typescript", "go": "go", "rs": "rust", "rb": "ruby",
    "java": "java", "c": "c", "h": "c", "cc": "cpp", "cpp": "cpp", "cxx": "cpp", "hpp": "cpp", "hh": "cpp",
    "php": "php", "cs": "csharp", "scala": "scala", "kt": "kotlin", "kts": "kotlin", "swift": "swift",
    "dart": "dart", "ex": "elixir", "exs": "elixir", "erl": "erlang", "vue": "vue", "svelte": "svelte",
    "erb": "ruby", "twig": "php", "cshtml": "csharp", "razor": "csharp",
}
VENDORED = re.compile(r"(?i)(^|/)(vendor|vendors|third[-_]?party|node_modules|dist|build|target|out|generated|"
                      r"\.yarn|bower_components|external|deps)(/|$)")
NOT_SOURCE = re.compile(r"(?i)(^|/)(docs?|examples?|samples?|demo|benchmarks?|bench|fixtures?|testdata|"
                        r"\.github|\.circleci|scripts|tools|changelog|migrations?)(/|$)|\.min\.(js|css)$|"
                        r"(^|/)(setup|conftest)\.py$")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)
# Eligibility. A case is one well-defined needle: one fix commit that edits a few first-party source files.
MAX_FIX_REFS = 4
MAX_GOLD_FILES = 5
MAX_GOLD_LINES = 300
SMALL_MEDIUM_MAX_FILES = 2517  # the largest repository among the cases Cognition's post lists
MAX_FILES = 20000


def load(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(path)


def gh(*args, paginate=False):
    """One GitHub API call through the `gh` CLI. Returns parsed JSON, or None when GitHub answers 4xx."""
    cmd = ["gh", "api", "-X", "GET", *args] + (["--paginate"] if paginate else [])
    for attempt in range(4):
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode == 0:
            break
        if re.search(r"HTTP 4(04|09|22|51)", done.stderr):
            return None
        time.sleep(5 * (attempt + 1))
    else:
        raise SystemExit(f"gh api failed: {' '.join(args)}\n{done.stderr[:400]}")
    text, decoder, index, items = done.stdout, json.JSONDecoder(), 0, []
    if not paginate:
        return json.loads(text)
    while index < len(text):  # --paginate prints one JSON array per page
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text):
            break
        page, index = decoder.raw_decode(text, index)
        items += page if isinstance(page, list) else [page]
    return items


def fix_commits(advisory):
    """Distinct (owner, repo, sha) fix-commit references of an advisory."""
    urls = [ref if isinstance(ref, str) else ref.get("url", "") for ref in advisory.get("references") or []]
    found = {}
    for url in urls:
        match = COMMIT_URL.search(url)
        if match:
            owner, repo, sha = match.groups()
            found[sha[:7]] = (owner, repo.removesuffix(".git"), sha)
    return list(found.values())


def kind(path):
    """source, test, or other, for one changed path."""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    if ext not in SOURCE_EXT:
        return "other"
    if is_test(path) or re.search(r"(?i)(^|/)(e2e|integration[-_]?tests?|testing|mocks?)(/|$)", path):
        return "test"
    if VENDORED.search(path) or NOT_SOURCE.search(path):
        return "other"
    return "source"


def changed_old_lines(patch):
    """Line numbers of the parent version that the patch removes or edits, and the lines it inserts after."""
    lines, old = [], None
    for row in (patch or "").splitlines():
        header = HUNK.match(row)
        if header:
            old = int(header.group(1))
            continue
        if old is None or row.startswith("\\"):
            continue
        if row.startswith("-"):
            lines.append(old)
            old += 1
        elif row.startswith("+"):
            lines.append(max(old - 1, 1))
        else:
            old += 1
    return sorted(set(lines))


def resolve_one(advisory):
    """Everything a case needs beyond the advisory, or the reason it is not a case."""
    out = {"ghsa": advisory["ghsa_id"], "resolved_at": time.strftime("%Y-%m-%d")}
    if advisory.get("withdrawn_at"):
        return {**out, "reject": "withdrawn"}
    commits = fix_commits(advisory)
    if not 1 <= len(commits) <= MAX_FIX_REFS:
        return {**out, "reject": f"{len(commits)} fix commits referenced"}
    fetched = [gh(f"repos/{owner}/{repo}/commits/{sha}") for owner, repo, sha in commits]
    if any(c is None for c in fetched):
        return {**out, "reject": "fix commit not found"}
    if any(len(c.get("parents") or []) != 1 for c in fetched):
        return {**out, "reject": "fix commit is not a single-parent commit"}
    # Several references are one case only when they are the same fix on different branches: the same repository
    # and the same set of edited source files. The earliest of them is the fix.
    names = {c["html_url"].split("github.com/")[1].split("/commit/")[0].lower() for c in fetched}
    edited = {tuple(sorted(f["filename"] for f in c.get("files") or [] if kind(f["filename"]) == "source"))
              for c in fetched}
    if len(names) != 1 or len(edited) != 1:
        return {**out, "reject": f"{len(commits)} fix commits referenced that are not one fix"}
    commit = min(fetched, key=lambda c: c["commit"]["committer"]["date"])
    out["fix_references"] = len(commits)
    full_name = commit["html_url"].split("github.com/")[1].split("/commit/")[0]
    files = commit.get("files") or []
    if len(files) >= 300:
        return {**out, "reject": "fix touches 300 or more files"}
    changed = [{"path": f["filename"], "status": f["status"], "kind": kind(f.get("previous_filename") or f["filename"]),
                "previous": f.get("previous_filename"), "additions": f["additions"], "deletions": f["deletions"],
                "patch": f.get("patch")} for f in files]
    parent = commit["parents"][0]["sha"]
    tree = gh(f"repos/{full_name}/git/trees/{parent}", "-f", "recursive=1")
    if tree is None:
        return {**out, "reject": "parent tree not found"}
    blobs = [item for item in tree.get("tree", []) if item["type"] == "blob"]
    meta = gh(f"repos/{full_name}") or {}
    return {**out, "repo": full_name, "fix_commit": commit["sha"], "parent": parent,
            "fix_committed_at": commit["commit"]["committer"]["date"],
            "fix_authored_at": commit["commit"]["author"]["date"], "changed": changed,
            "tree_truncated": bool(tree.get("truncated")), "files": len(blobs),
            "source_files": sum(kind(item["path"]) == "source" for item in blobs),
            "bytes": sum(item.get("size") or 0 for item in blobs),
            "stars": meta.get("stargazers_count"), "fork": meta.get("fork"), "archived": meta.get("archived")}


def case_from(advisory, resolved, cutoff):
    """The manifest entry of an eligible case, or (None, reason)."""
    if resolved.get("reject"):
        return None, resolved["reject"]
    gold = [f for f in resolved["changed"] if f["kind"] == "source" and f["status"] in ("modified", "renamed")]
    if not gold:
        return None, "the fix edits no first-party source file"
    if len(gold) > MAX_GOLD_FILES:
        return None, f"the fix edits more than {MAX_GOLD_FILES} source files"
    if any(f["patch"] is None for f in gold):
        return None, "a gold file has no patch text"
    lines = {(f["previous"] or f["path"]): changed_old_lines(f["patch"]) for f in gold}
    if sum(len(v) for v in lines.values()) > MAX_GOLD_LINES:
        return None, f"the fix changes more than {MAX_GOLD_LINES} source lines"
    if any(not v for v in lines.values()):
        return None, "a gold file has no changed line"
    if resolved["tree_truncated"] or resolved["files"] > MAX_FILES:
        return None, f"repository has more than {MAX_FILES} files"
    if resolved.get("fork"):
        return None, "repository is a fork"
    languages = [SOURCE_EXT[p.rsplit(".", 1)[-1].lower()] for p in lines]
    language = max(sorted(set(languages)), key=languages.count)
    ecosystems = sorted({v["package"]["ecosystem"] for v in advisory.get("vulnerabilities") or []})
    patch = "\n".join(f"--- {f['previous'] or f['path']}\n{f['patch']}" for f in gold)
    return {
        "id": advisory["ghsa_id"], "cve": advisory.get("cve_id"),
        "cwe": [c["cwe_id"] for c in advisory.get("cwes") or []],
        "severity": advisory.get("severity"),
        "cvss": ((advisory.get("cvss_severities") or {}).get("cvss_v3") or {}).get("score")
        or ((advisory.get("cvss_severities") or {}).get("cvss_v4") or {}).get("score"),
        "language": language, "ecosystem": ecosystems,
        "repo": f"https://github.com/{resolved['repo']}", "commit": resolved["parent"],
        "fix_commit": resolved["fix_commit"],
        "published": advisory["published_at"][:10], "fix_committed": resolved["fix_committed_at"][:10],
        "fix_committed_at": resolved["fix_committed_at"],
        "fix_after_cutoff": resolved["fix_committed_at"][:10] > cutoff,
        "file": sorted(lines)[0], "gold_files": sorted(lines),
        "gold_lines": {path: old_ranges_from_lines(v) for path, v in sorted(lines.items())},
        "fix_test_files": sorted(f["path"] for f in resolved["changed"] if f["kind"] == "test"),
        "description": advisory["summary"].strip(),
        "detail": clean_detail(advisory.get("description") or ""),
        "patch": patch[:6000],
        "files": resolved["files"], "source_files": resolved["source_files"], "bytes": resolved["bytes"],
        "stars": resolved.get("stars"),
        "stratum": "small_medium" if resolved["files"] <= SMALL_MEDIUM_MAX_FILES else "large",
    }, None


NEEDLE_FIELDS = ("id", "cve", "cwe", "severity", "cvss", "fix_commit", "published", "fix_committed", "file",
                 "gold_files", "gold_lines", "fix_test_files", "description", "detail", "patch")
UNIT_FIELDS = ("id", "repo", "commit", "language", "ecosystem", "files", "source_files", "bytes", "stars", "stratum")


def blobs(work, repo, sha):
    """Path -> blob hash of one commit's tree, cached in the work directory."""
    cache = work / "trees" / f"{sha}.json"
    saved = load(cache)
    if saved is None:
        tree = gh(f"repos/{repo}/git/trees/{sha}", "-f", "recursive=1") or {}
        saved = {item["path"]: item["sha"] for item in tree.get("tree", []) if item["type"] == "blob"}
        save(cache, saved)
    return saved


def scan_units(cases, work):
    """One scan per repository: the parent of its earliest eligible fix.

    That fix is the repository's primary needle. A later fix is a secondary needle of the same snapshot when every
    file it edits is byte-identical in the snapshot and at its own parent, so its vulnerable lines are the same
    lines there. Later fixes that fail the check are left out and counted.
    """
    by_repo, units, left_out = {}, [], 0
    for case in cases:
        by_repo.setdefault(case["repo"].lower(), []).append(case)
    for _, group in sorted(by_repo.items()):
        group.sort(key=lambda c: (c["fix_committed_at"], c["id"]))
        base, repo = group[0], group[0]["repo"].split("github.com/")[1]
        needles = [{**{k: base[k] for k in NEEDLE_FIELDS}, "primary": True}]
        for other in group[1:]:
            here, there = blobs(work, repo, base["commit"]), blobs(work, repo, other["commit"])
            if all(here.get(path) and here.get(path) == there.get(path) for path in other["gold_files"]):
                needles.append({**{k: other[k] for k in NEEDLE_FIELDS}, "primary": False})
            else:
                left_out += 1
        units.append({**{k: base[k] for k in UNIT_FIELDS}, "needles": needles})
    return units, left_out


def old_ranges_from_lines(lines):
    ranges = []
    for n in sorted(lines):
        if ranges and n <= ranges[-1][1] + 1:
            ranges[-1][1] = n
        else:
            ranges.append([n, n])
    return ranges


def clean_detail(text, limit=2500):
    """Advisory description without images and long code blocks, cut to a limit."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"```.*?```", lambda m: m.group(0) if len(m.group(0)) < 600 else "```[long block removed]```",
                  text, flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit]


def raw_advisories(work):
    items = []
    for path in sorted((work / "raw").glob("*.json")):
        items += load(path)
    return {a["ghsa_id"]: a for a in items}


def cmd_fetch(args):
    items = gh("/advisories", "-f", "type=reviewed", "-f", f"published=>{args.since}", "-f", "per_page=100",
               "-f", "sort=published", "-f", "direction=asc", paginate=True)
    save(args.work / "raw" / f"since-{args.since}.json", items)
    print(f"{len(items)} reviewed advisories published after {args.since}")


def cmd_resolve(args):
    advisories = raw_advisories(args.work)
    def pending(advisory):
        """Not resolved yet, or resolved before several references to one fix were accepted."""
        saved = load(args.work / "resolved" / f"{advisory['ghsa_id']}.json")
        return saved is None or bool(re.fullmatch(rf"[2-{MAX_FIX_REFS}] fix commits referenced", saved.get("reject", "")))

    todo = [a for a in advisories.values() if pending(a)]
    print(f"{len(advisories)} advisories, {len(todo)} to resolve", flush=True)
    for index, advisory in enumerate(todo):
        if args.limit and index >= args.limit:
            break
        save(args.work / "resolved" / f"{advisory['ghsa_id']}.json", resolve_one(advisory))
        if (index + 1) % 50 == 0:
            print(f"  {index + 1}/{len(todo)}", flush=True)


def cmd_select(args):
    advisories = raw_advisories(args.work)
    cases, rejected = [], {}
    for ghsa, advisory in sorted(advisories.items()):
        resolved = load(args.work / "resolved" / f"{ghsa}.json")
        if resolved is None or advisory["published_at"][:10] <= args.cutoff:
            continue
        case, reason = case_from(advisory, resolved, args.cutoff)
        if case is None:
            rejected[reason] = rejected.get(reason, 0) + 1
        elif not case["fix_after_cutoff"]:
            rejected["fix commit is not after the cutoff"] = rejected.get("fix commit is not after the cutoff", 0) + 1
        else:
            cases.append(case)
    units, left_out = scan_units(cases, args.work)
    rng = random.Random(args.seed)
    pool = {stratum: [u for u in units if u["stratum"] == stratum] for stratum in ("small_medium", "large")}
    for group in pool.values():
        group.sort(key=lambda u: u["id"])
        rng.shuffle(group)
    sizes = dict(zip(("dev", "test_a"), args.sizes))
    chosen = []
    for order, unit in enumerate(pool["small_medium"]):
        split = "dev" if order < sizes["dev"] else "test_a" if order < sizes["dev"] + sizes["test_a"] else "reserve"
        chosen.append({**unit, "split": split, "order": order})
    for order, unit in enumerate(pool["large"]):
        chosen.append({**unit, "split": "large", "order": order})
    manifest = {
        "purpose": "CVE needles: published GitHub advisories, each pinned to the parent of its fix commit.",
        "source": "GitHub Advisory Database, reviewed advisories (CC BY 4.0), and the fixed repositories.",
        "cutoff": args.cutoff, "seed": args.seed, "built": time.strftime("%Y-%m-%d"),
        "rule": [
            f"Reviewed, not withdrawn, published after {args.cutoff}, with exactly one fix commit referenced.",
            f"The fix commit has one parent and was committed after {args.cutoff}.",
            f"The fix edits 1 to {MAX_GOLD_FILES} first-party source files that exist at the parent, and changes "
            f"at most {MAX_GOLD_LINES} of their lines. Tests, docs, vendored and generated paths do not count.",
            f"The repository is not a fork and has at most {MAX_FILES} files at the parent.",
            "One scan per repository: the snapshot is the parent of its earliest eligible fix, which is the "
            "primary needle. A later eligible fix is a secondary needle when every file it edits is byte-identical "
            "in that snapshot and at its own parent.",
            f"Small and medium repositories ({SMALL_MEDIUM_MAX_FILES} files or fewer) are shuffled with the seed "
            f"and split in that order: dev {sizes['dev']}, test_a {sizes['test_a']}, the rest reserve. Larger "
            "repositories are `large`.",
        ],
        "counts": {"advisories": len(advisories), "eligible_advisories": len(cases), "repositories": len(units),
                   "needles": sum(len(u["needles"]) for u in units), "later_fixes_left_out": left_out,
                   "rejected": dict(sorted(rejected.items(), key=lambda kv: -kv[1])),
                   "splits": {s: {"repositories": sum(c["split"] == s for c in chosen),
                                  "needles": sum(len(c["needles"]) for c in chosen if c["split"] == s)}
                              for s in ("dev", "test_a", "reserve", "large")}},
        "cases": chosen,
    }
    body = json.dumps(manifest["cases"], sort_keys=True).encode()
    manifest["cases_sha256"] = hashlib.sha256(body).hexdigest()
    save(args.out, manifest)
    print(json.dumps(manifest["counts"], indent=2))


def cmd_anchor(args):
    cases, notes, listed = [], {}, {}
    for item in load(args.ids):
        advisory = gh(f"/advisories/{item['id']}")
        if advisory is None:
            notes[item["id"]] = "advisory not found"
            continue
        resolved = resolve_one(advisory)
        save(args.work / "resolved" / f"{advisory['ghsa_id']}.json", resolved)
        case, reason = case_from(advisory, resolved, args.cutoff)
        if case is None:
            notes[item["id"]] = reason
            continue
        listed[case["id"]] = item.get("commit", "")
        cases.append(case)
    units, _ = scan_units(cases, args.work)
    for order, unit in enumerate(units):
        needle = unit["needles"][0]
        unit.update(split="anchor", order=order, listed_commit=listed[unit["id"]],
                    listed_commit_is=("parent" if listed[unit["id"]] == unit["commit"] else
                                      "fix" if listed[unit["id"]] == needle["fix_commit"] else "other"))
    save(args.out, {"purpose": "The cases Cognition's Security Swarm evaluation post lists, resolved with our rules.",
                    "source": "https://devin.ai/blog/security-swarm-eval and the GitHub Advisory Database.",
                    "cutoff": args.cutoff, "not_cases": notes, "cases": units})
    print(f"{len(units)} anchor cases; not cases: {notes}")
    for unit in units:
        print(f"  {unit['id']} {unit['repo'].split('github.com/')[1]:40s} published "
              f"{unit['needles'][0]['published']} files {unit['files']:5d} listed commit is the "
              f"{unit['listed_commit_is']}")


def tree_sha256(root):
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(root).rglob("*") if p.is_file() and not p.is_symlink()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def export(repo_url, sha, dest, scratch):
    """Export one commit to `dest` without Git metadata."""
    for path in (scratch, dest):
        if path.exists():
            shutil.rmtree(path)
    scratch.mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", "-C", str(scratch), *a], check=True, capture_output=True)
    run("init", "-q")
    run("fetch", "-q", "--depth", "1", repo_url, sha)
    fetched = run("rev-parse", "FETCH_HEAD").stdout.decode().strip()
    if fetched != sha:
        raise RuntimeError(f"fetched {fetched}, wanted {sha}")
    archive = scratch / "snapshot.tar"
    run("archive", "--format=tar", "-o", str(archive), fetched)
    dest.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter="data")
    shutil.rmtree(scratch)


def cmd_prepare(args):
    manifest = load(args.cases)
    wanted = [c for c in manifest["cases"] if c["split"] in args.splits]
    for case in wanted:
        primary = case["needles"][0]
        commits = (("vulnerable", case["commit"]),) + ((("fixed", primary["fix_commit"]),) if args.fixed else ())
        for which, sha in commits:
            dest = args.work / "snapshots" / which / case["id"]
            meta_path = args.work / "snapshots" / which / f"{case['id']}.json"
            if meta_path.exists():
                continue
            try:
                export(case["repo"], sha, dest, args.work / "git" / f"{case['id']}-{which}")
            except (subprocess.CalledProcessError, RuntimeError, tarfile.TarError, OSError) as exc:
                print(f"{case['id']} {which}: export failed: {str(exc)[:200]}", flush=True)
                continue
            files = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
            missing = sorted({path for needle in case["needles"] for path in needle["gold_files"]
                              if which == "vulnerable" and not (dest / path).is_file()})
            names = [n for needle in case["needles"] for n in (needle["id"], needle.get("cve")) if n]
            leaks = []
            for name in files:
                try:
                    text = (dest / name).read_text(errors="ignore")
                except OSError:
                    continue
                if any(n in text for n in names):
                    leaks.append(name)
            save(meta_path, {"id": case["id"], "commit": sha, "files": len(files), "gold_missing": missing,
                             "advisory_id_in_files": leaks, "content_sha256": tree_sha256(dest)})
            print(f"prepared {case['id']} {which}: {len(files)} files"
                  + (f", gold files missing: {missing}" if missing else "")
                  + (f", advisory ID appears in: {leaks[:3]}" if leaks else ""), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("fetch", "resolve", "select", "anchor", "prepare"):
        p = sub.add_parser(name)
        p.add_argument("--work", type=Path, required=True, help="Work directory outside the repository")
        if name == "fetch":
            p.add_argument("--since", required=True, help="Advisories published after this date (YYYY-MM-DD)")
        if name == "resolve":
            p.add_argument("--limit", type=int, default=0)
        if name in ("select", "anchor"):
            p.add_argument("--cutoff", required=True, help="Advisory and fix must be after this date")
            p.add_argument("--out", type=Path, required=True)
        if name == "select":
            p.add_argument("--seed", type=int, default=20261129)
            p.add_argument("--sizes", type=int, nargs=2, default=[30, 80], metavar=("DEV", "TEST_A"))
        if name == "anchor":
            p.add_argument("--ids", type=Path, required=True, help="JSON list of {id, commit}")
        if name == "prepare":
            p.add_argument("--cases", type=Path, required=True)
            p.add_argument("--splits", nargs="+", required=True)
            p.add_argument("--fixed", action="store_true", help="Also export the fix commit")
    args = parser.parse_args()
    args.work = args.work.resolve()
    globals()[f"cmd_{args.command}"](args)


if __name__ == "__main__":
    main()
