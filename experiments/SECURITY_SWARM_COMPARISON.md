# AMR 2.0: what Cognition's evaluation shows, where we stand, and the roadmap

Date: 2026-11-29, revised the same day. Based on `main` (`9b0e161`), Cognition's [Evaluating Security Swarm](https://devin.ai/blog/security-swarm-eval) and [Agentic MapReduce](https://devin.ai/blog/agentic-map-reduce) (July 1, 2026), and the development results under [`realvuln/results/`](realvuln/results/README.md) and [`vloc/results/`](vloc/results/README.md). Every figure of ours comes from development data. None is a test result.

## Status, 2026-11-30

What has been built and measured since this document was written.

- **Phase 0 is built and partly measured.**
  - The root-cause judge ([`judge/`](judge/README.md)) replaces the estimate in section 2: on RealVuln development data plain MapReduce scores 48.6% judged against 37.8% strict ([results](realvuln/results/2026-11-29-judged-recall/RESULTS.md)).
  - 67 post-cutoff CVE repositories with 112 needles are built ([`needles/`](needles/README.md)).
  - The baseline run on them was stopped after spending the budget; 6 of 33 started scans had finished.
- **Measured at the Map stage, plain MapReduce flags the root cause of 12 of 33 post-cutoff primary needles: 36% (22–53%), a floor** ([results](needles/results/2026-11-30-post-cutoff-map-stage/RESULTS.md)). It reads 31 of the 33. So on real CVEs with strict dates we are not yet in Cognition's range, and the loss is in recognition, not coverage.
- **The lever is effort per read, which is not in this roadmap as written.** Two tests on 17 unseen repositories, each written down before it ran, at the Map stage on the needles' shards:
  - Passes and specialists of a quick reader add about one repository each: one Claude Haiku 5.5 pass flags 7 of 17 primary needles, three passes 8, three specialists 9 ([Test 1](needles/results/2026-11-30-test-1-cheap-ensemble/RESULTS.md)).
  - One Haiku pass at effort `max` flags 12 of 17: 71% (47–88%), better than a quick pass in 5 repositories and worse in none ([Test 2](needles/results/2026-11-30-test-2-effort/RESULTS.md)). A whole scan at that effort is estimated at $8 a repository at list. Cognition reports 72% (58–83%) at $90.
  - Still owed before the two figures sit side by side: a whole scan's report, a count of false positives, and more than 17 repositories.
- **What the development cases added** ([results](needles/results/2026-11-30-cheap-readers/RESULTS.md)): context in the prompt does nothing; a stronger model at low effort loses to a cheap one at high effort; a quick pass flags the needle's file far more often than it describes the needle, so its findings route a second, slower reader (run for real: 5 to 7 of 10 primary needles for $0.88 a repository); a whole Haiku scan finds what its needle shards find and Reduce keeps the matches.
- **Changed priorities.** Coverage work (the ledger pass, selectors beyond regex) has little to gain on these repositories: the plan missed the file of 2 of 33 primary needles. Replicates, specialists and prompt context are cheap and worth little. The first thing to build into the scanner is an effort setting per stage and an escalation stage; cross-file Reduce, Verify and the replanner come after.
- **Not started:** the RealVuln held-out run, Verify, everything in Phases 3 to 5.

## Summary

1. **Cognition grades differently from us.** One known CVE per repository, recall only, an agent judging root cause, no hint, one scan per case. Our RealVuln scorer wants the right lines and an accepted CWE.
2. **Graded their way we are plausibly in their range on small repositories. Nobody has measured it.** Estimated from our audits, one MapReduce run scores 48–55% across the 8 development repositories (37.8% strict) and 68–73% on the 4 small ones. Their 72% is 36 of 50 cases, which is 58–83% at 95%.
3. **Most of their evaluation is already in this repository, unused.** `crates/eval` holds 50 real CVEs pinned before the fix, with an LLM judge. Its cases predate today's models and its judge is looser than theirs.
4. **Their chart leaves the cheap end open.** Security Swarm costs $90.23 a scan. The only tool under $5 scores 26%. Our scans cost $0.04 to $6.22.
5. **The roadmap builds all of it:** their evaluation in the open, the stages of theirs we lack, then the levers our miss accounting points to. Coding agents do the building, so the order follows what each piece needs in order to be measured, not effort.

## 1. What the two posts say

| Topic | What Cognition publishes | What we have today |
| --- | --- | --- |
| Headline | 72% of 50 cases, one scan per case: 36 of 50, or 58–83% at 95% | 3 replicates per repository; one repository's replicates span 0.17 to 0.31 recall |
| Cost per scan | Security Swarm 72% at $90.23, Claude Security 68% at $131.87, Codex Security 48% (no cost given), Cursor Security 26% at $4.60 | RealVuln $0.16–6.22 (mean $1.67); VLoc $0.04–0.83 per vulnerable scan; DeepSeek V4.1 Flash |
| Task | The repository only: no custom prompt, configuration or tuning for any tool | RealVuln has no hint. VLoc canary-8 ran with the benchmark's CWE hint; `--hint none` exists and is unused |
| Metric | Recall only. Other findings are unlabelled, so false positives are ignored, and recall is read as a floor | Precision against labels, so a real unlabelled bug counts as a false positive |
| Judge | An agent. The key is a one-line description and a CWE. A finding matches on the "same root cause in the same place"; CWE and file path are hints; wording and line numbers are not required | RealVuln: file, start line within 10, accepted CWE. `crates/eval`: one model call asking for "the same class of bug in roughly the same location" |
| Right area, different defect | A miss. Their example: runs found two real bugs in the target file, neither of them the labelled one | RealVuln location-only recall credits it (99 of 234 wrong-CWE pairs). The `crates/eval` judge's wording would credit it too |
| Cases | A published CVE with a GitHub advisory, at the parent of the fix. Advisory newer than every model's cutoff. Vulnerable code confirmed present and first-party. Transcripts checked for CVE lookups. 14 languages | `crates/eval`: 50 CVEs, 16 languages, pre-fix commits, one-line keys; 31 advisories are from before 2026 and the newest is 2026-07-02. RealVuln: deliberately vulnerable and seeded applications, 34–124 labels each. VLoc: real CVEs with a vulnerable and a patched snapshot |
| Repository size | Small to medium preferred, because one labelled bug gets lost among lookalikes in a monorepo. Listed cases run from 10 to 2,517 files | 4 development repositories under 300 files, 3 between 1,197 and 1,899, one at 8,020 |
| Selectors | Tree-sitter, compiler and call-graph queries, and lexical patterns. They state that a scan is only as complete as its selectors' recall, and that selectors can be tested against known examples | Regex, and Tree-sitter for Python and JavaScript only. The ledger measures selector recall: 21% of RealVuln misses are in files the plan never assigned or lines no worker reached, and 28 of 39 VLoc gold files were never assigned |
| Map | A full agent session per batch. Each worker applies a false-positive gate, gives every finding a severity, a confidence and its preconditions, and reports on each file in its batch | Read and search tools only; `--worker-access write` exists for external harnesses. Findings carry severity, confidence, root cause and exploit preconditions; saved RealVuln records keep only file, lines, CWE and title |
| Reduce | Works from workers' conclusions: dedupes, triages P0–P2, composes attack chains across shards | The engine composes chains (`reduce.rs`). The frozen protocol does not: each reducer call sees one file, and the task excludes chains ([`README.md`](README.md)) |
| Verify | One sandboxed session per serious finding, against a running build: confirmed, false positive or inconclusive | A design, not built (`RUNTIME_VERIFY_DESIGN.md`) |
| Not published | Models, prompts, the false-positive gate, the dedup rule, the case list, per-case results, any precision figure | – |

**The nine cases they do list.** The post gives a GHSA ID and a commit for each. None is among our 50.

| Repository | Language | Files | Class | Advisory |
| --- | --- | ---: | --- | --- |
| aws/amazon-redshift-python-driver | Python | 179 | Remote code execution | GHSA-29h4-r29x-hchv |
| servo/smallbitvec | Rust | 10 | Memory safety | GHSA-97wc-2hqc-cjgr |
| dexidp/dex | Go | 484 | Authorization bypass | GHSA-7qjx-gp9h-65qj |
| JasperFx/marten | C# | 2,517 | SQL injection | GHSA-vmw2-qwm8-x84c |
| harttle/liquidjs | JavaScript | 704 | Remote code execution | GHSA-gf2q-c269-pqgc |
| ibireme/yyjson | C | 802 | Memory safety | GHSA-whx6-m9j4-w2m2 |
| brendan-duncan/archive | Dart | 146 | Path traversal | GHSA-9v85-q87q-g4vg |
| koel/koel | PHP | 2,438 | Server-side request forgery | GHSA-7j2f-6h2r-6cqc |
| jwt/ruby-jwe | Ruby | 44 | Cryptographic flaw | GHSA-c7p4-hx26-pr73 |

## 2. Where we stand

### Measured, on development data

| Measure | Result | Read it with |
| --- | --- | --- |
| RealVuln strict recall, one run, 8 repositories | 37.8% (CWE-family 40.0%, location-only 51.5%) | [Frozen baseline](realvuln/results/2026-11-23-frozen-baseline/RESULTS.md) |
| RealVuln strict recall, union of 3 runs | 51.4% | At about 3 times the spend |
| RealVuln strict recall by size | 57.2% on the 4 small repositories, 15.5% on the 3 large Java ones | – |
| RealVuln precision | 0.276 mean over repositories; 3.7 false positives per true one pooled (1,818 to 490); 0.06–0.07 on large Java | Unlabelled real bugs count as false |
| VLoc canary-8, vulnerable cases located | 12 of 24 scans (50%); 9 of 15 on the five small repositories | CWE hint given; matched by location, not root cause |
| VLoc canary-8, located and quiet on the patched snapshot | 1–2 of the 3–5 located cases per replicate | In the first replicate, all three small located cases also flag the fixed code |
| Real CVEs, no hint, root-cause judge | **Not measured** | Phase 0 |

### Why our scorer understates RealVuln recall

1. **Only the start line is matched.** `fineract-java-0127` was reported in two replicates with ranges ending on the vulnerable method, and scored zero because the ranges start more than 10 lines earlier.
2. **A valid finding on another anchor gets nothing.** In the [miss audit](realvuln/results/gate1-miss-audit/summary.json), 8 of 32 sampled labels were reported and not credited: at a caller, an implementation or config file, or a nearby line, or lost to the one-to-one matcher. Counted by run and label, that is 10 of the sample's 54 read-and-unflagged pairs (19%).
3. **A different CWE for the same bug gets nothing.** The [wrong-CWE audit](realvuln/results/cwe-audit/summary.json) has 234 pairs: 33 in the label's CWE family, 99 a different bug inside the line tolerance, and 102 it files as another root cause. Of those 102 notes, 3 name a different bug and about 5 are unclear; the rest describe the labelled bug under a CWE the scorer does not accept.
4. **Each mismatch costs twice,** once as a miss and once as a false positive. On VLoc a patched snapshot counts as clean only if the scan reports nothing at all.
5. **The task asks for one CWE and excludes attack chains,** which is the opposite of what their Reduce is for.

Both audits are model-made. A person has not yet checked the [review sample](realvuln/results/audit-review/REVIEW.md).

### Estimated root-cause recall

[`ledger/semantic_recall_estimate.py`](ledger/semantic_recall_estimate.py) bounds it from the committed audits, with no model calls. It credits the CWE-family pairs, 80–97% of the 102 other-CWE pairs, and 8–31% of read-and-unflagged pairs (the miss audit's 10 of 54, with an interval from resampling its 32 labels). It rejects all 99 different-bug pairs.

| RealVuln, one MapReduce run, failed plans counted as misses | Strict | With CWE credit | With anchor credit too |
| --- | ---: | ---: | ---: |
| All 8 repositories | 37.8% | 45–47% | 48–55% |
| 7 repositories within Cognition's listed sizes (2,517 files or fewer) | 42.0% | 50–51% | 52–60% |
| 4 small repositories (300 files or fewer) | 57.2% | 66–68% | 68–73% |
| 3 large Java repositories | 15.5% | 22–23% | 25–37% |

- **What it supports:** our scorer hides roughly 10 to 18 points of recall, and on small repositories the estimate overlaps Cognition's interval.
- **What it does not:** a comparison with their 72%. These are deliberately vulnerable applications with dozens of labels each, not one real CVE per repository. The judge in Phase 0 replaces this estimate.

### Where plain MapReduce loses labels

Shares of the 1,064 missed run-label pairs in the [frozen baseline](realvuln/results/2026-11-23-frozen-baseline/RESULTS.md#where-mapreduce-loses-labels).

| Where the miss happens | Share | What we know about fixing it |
| --- | ---: | --- |
| Assigned, read, not reported | 34% | A stronger reader recovers more: Fable 5.2 at high effort finds 55% per run of 17 such labels, against 35% for a second DeepSeek read ([probe](realvuln/results/2026-11-29-recognition-probe/RESULTS.md)). Re-running the same model is weak: another replicate finds 10–13% of them |
| Right place, rejected CWE | 22% | Mostly the scorer (item 3 above). A root-cause judge credits most of these with no change to the scanner |
| In a file no selector assigned, or lines never read | 21% | The ledger pass adds 2.8–3.3 points at 0.32 of a run on 4 repositories, and finds 18% of the labels it reaches. With the gold files assigned, VLoc goes from 4 to 6 of 8 located |
| The planner failed | 19% | The planner wrap-up is in the binary. The held-out run will show the failure rate |
| Reduce dropped a Map finding | 3% | – |

An earlier reading of the probe, that a stronger model buys precision and not recall, was wrong and was corrected the same day (pull request 31). Sonnet 5.5 had run without thinking. Nothing here relies on it.

## 3. Roadmap

The work is built by coding agents in parallel lanes (`SHIP.md`), so effort does not set the order. Three things do: scans take hours, live runs need an approved cost, and nothing after Phase 0 can be read without it. Phases 1 to 3 start as soon as Phase 0's judge exists and run side by side.

### Phase 0. Measure the way they measure

Nothing below can be compared with their chart until this exists.

- **0.1 A root-cause judge.** One rubric for RealVuln, VLoc and the CVE cases, in `evals/judge/`, with `cve_bench.rs` pointed at the same text.
  - **Rule:** same root cause, same place. CWE and path are hints. A different defect in the right file is a miss. Wording and line numbers do not matter.
  - **It is an agent:** it can open the snapshot at a finding's lines, as theirs can. Today's `crates/eval` judge sees only the findings as JSON and falls back to the file-and-CWE heuristic when the call fails; a failed call becomes "not judged".
  - **Validation:** the 99 different-bug pairs must be rejected and the same-bug pairs accepted; the 32 miss-audit labels; made-up near misses in the right file; and the 48 items a person checks, which are the reference. Report agreement, and the judge's agreement with itself over two runs.
  - **First use:** the 276 saved development records, all three arms. This replaces the estimate in section 2.
- **0.2 The CVE cases,** built the way the post describes.
  - **Development set:** the 50 cases in `security-scan-cves.json`. Today's models may have seen their advisories, so no result on them is a headline.
  - **Test set:** every eligible GitHub advisory published after the newest model in any arm was released. Parent of the fix commit, vulnerable code confirmed present and first-party, history removed, one-line key written from the advisory, gold files and lines from the fix. A builder script does this; a person spot-checks a fifth. Target 150 cases or all there are, in two strata: repositories of up to 2,517 files, and larger ones.
  - **Both snapshots** of each case, vulnerable and fixed.
  - **Anchor set:** Cognition's nine listed cases. Descriptive only. They chose them for display, the advisories may predate our models, and each listed commit has to be checked as fix or parent.
  - **Leakage:** read-only workers have no web or shell tool. Reports and transcripts are searched for CVE and GHSA identifiers.
- **0.3 Protocol 2,** for every arm.
  - No hint. VLoc runs with `--hint none`.
  - Findings keep their root cause and preconditions in the record, so the judge has more than a title.
  - Attack chains are allowed, and one CWE is no longer required.
  - `cve_bench.rs` runs the planner-driven `--completion` scan, the same pipeline as the frozen protocol. Today it runs the default scan.
  - Three replicates per case. Report the mean recall of one run, which is what their figure is, and the union.
  - Cost in dollars for every model, including Claude through the `cc` harness, as tokens at list price.
- **0.4 Precision without labels.**
  - On the fixed snapshot, does the judge still find the target reported?
  - Findings per scan.
  - A sample of findings adjudicated by a person.
- **0.5 The pre-registered RealVuln held-out run,** unchanged, as [`ledger/PLAN.md`](ledger/PLAN.md) has it. One paragraph goes into [`ledger/CLAIM.md`](ledger/CLAIM.md) before it starts: judge-scored recall is reported beside strict recall, from a judge frozen before it reads any held-out record, and decides nothing.

**Phase 0 delivers** one table: single agent and plain MapReduce, on the CVE development set, RealVuln and VLoc, with strict and judged recall, intervals and dollars per scan. It is the first time we sit on the same axes as their chart.

### Phase 1. Reproduce what the posts describe and we lack

Each item is an arm on the same plans as plain MapReduce. Together they are the reproduced Security Swarm that later phases have to beat.

- **1.1 Cross-file Reduce with chains** in the evaluated protocol. The engine has it; the frozen protocol turns it off.
  - **Test:** [`replay-reduce`](README.md) on saved Map findings, so no new Map spend. True findings kept, findings per scan, cases found only as a chain.
- **1.2 Verify,** following the design: the data model, then one oracle at a time (path traversal, command injection, SQL injection, SSRF, deserialization, memory safety), each with a fixture test. Verdicts are reported under their three names: confirmed, false positive, inconclusive.
  - This is sandbox and permission work, which `SHIP.md` marks as dangerous: one writer, a person reviewing, off by default, no permission bypass.
  - **Test:** confirmed recall on the CVE development set, the share of judged-true findings it refutes, and its cost per finding.
- **1.3 Workers with a shell.** `--worker-access write` exists for external harnesses. Run it as an arm.
- **1.4 The Map contract they describe:** a false-positive gate, and a disposition for every file a worker was handed.
- **1.5 Selectors beyond regex** for the languages in the CVE sets: Tree-sitter grammars first, import and call-graph traversal after.
  - **Test:** selector recall, as the share of gold files assigned, before and after.
- **1.6 A frontier configuration:** the same pipeline with Fable 5.2 at high effort in Map. It shows what money buys and places the upper end of our curve.

### Phase 2. Recall beyond their design

Ordered by the size of the loss in section 2. Every lever is built as a flag. Paired development runs decide which ones ship.

- **2.1 Recognition** (34% of misses).
  - **Routed re-reading.** The ledger picks files that were assigned and read with nothing reported, and a stronger reader reads them again under a spending cap.
  - **A repository security model.** The planner already studies routes, auth wrappers and sinks to write selectors. It also writes `security_model.json`: entry points, the guards and ownership checks the code normally uses, sinks and trust boundaries. Every Map worker gets it and looks for code that departs from it.
  - **Specialist passes:** access control and tenancy; data flow to sinks; crypto, sessions and business logic.
  - **A second cheap model** in place of a second run of the same one.
  - **Test, the same for all four:** the same plan and first pass, against the same number of extra reads by the baseline reader with the generic prompt. Three specialist passes have to beat three plain runs, whose union already adds 13.6 points.
  - **First:** the recognition probe on about 60 read-and-missed labels with all four arms, for a few dollars.
- **2.2 Coverage** (21% of misses, more on large repositories).
  - **The ledger pass.** Built; the held-out run tests it.
  - **Several plans, unioned.** Plans differ a lot from run to run: one repository's plan covered 36% of lines on one snapshot and 91% on the other. Planning is a small part of the cost.
  - **A second-pass planner** that reads the ledger (directories nothing matched, wrappers workers met, folders around findings) and writes new selectors.
  - **Leads.** A worker that sees a check delegated to another file says so, and a second-pass shard goes there with the question attached.
  - **Test:** against the ledger pass and a random partial re-run at equal spend.
  - **Limit:** coverage is capped by recognition. The pass finds 18% of the labels it reaches, so 2.1 raises what 2.2 is worth.
- **2.3 Planner reliability** (19% of misses). The wrap-up is in. Add a retry with a fresh plan when one fails, and count failed plans as misses in every result.

### Phase 3. Precision and proof beyond their design

- **3.1 A Reduce that reads code.** Theirs works from workers' conclusions. Ours opens callers, middleware and guards before keeping a finding, states the root cause, and writes the preconditions Verify will test.
  - **Test:** replayed on saved Map findings. It must keep the true findings plain Reduce keeps. Then findings per scan, the fixed-snapshot check and the adjudicated sample.
  - Under the judge it adds no recall by fixing CWEs. Under strict scoring that repair is worth at most about 8 points on development data.
- **3.2 Differential Verify.** On the CVE cases, the reproducer that works on the vulnerable snapshot has to fail on the fixed one. What Verify refutes, with its reason, goes back into the security model so the same false positive is not raised again.

### Phase 4. Spend the next dollar where the ledger says

One allocator chooses among the actions built above: read unassigned files, re-read with a stronger reader, plan again, verify. Its output is recall against dollars per scan, from under $1 to about $100, drawn with Cognition's four published points. This is the result their post has no counterpart for.

### Phase 5. Head to head, and release

- **Sets:** the CVE test set, RealVuln held-out (16 repositories, 8 of them large Java) and VLoc held-out (10 repositories over 128 MB).
- **Arms:** single agent with a cheap and a frontier model, plain MapReduce, the Phase 1 reproduction, each lever alone, and AMR 2.0.
- **Same commits, same judge, three replicates.** Every arm run on a test set is reported, including the ones that lose.
- **Release** the cases, keys, judge, and per-case findings. Their case list and per-case results are not public; ours are.

## 4. Targets

1. **A measured starting point.** Plain MapReduce has a judged recall and a dollar cost on real CVEs with no hint. No target value: we do not know it yet.
2. **The headline.** On the CVE test set, AMR 2.0 reaches 72% mean single-run judged recall for $9 a scan or less, a tenth of their cost. To say "above 72%", the low end of our interval has to clear it: about 80% observed at 150 cases.
3. **Paired gains.** Every lever that ships beats plain MapReduce at equal spend on a test set, with an interval above zero.
4. **Large repositories.** Beat the union of three plain runs at no more than twice one run's spend. On the three large Java development repositories, one run scores 15.5% strict and the union of three 26.0%.
5. **Proof.** Verify confirms at least 60% of judged-found cases in the classes that have an oracle, and refutes no more than 2% of judged-true findings.
6. **Telling the fix apart.** For at least 80% of located cases, the target is no longer reported on the fixed snapshot. Today it is 1–2 of 3–5 on VLoc.

## 5. Rules for every experiment

- **Paired.** A change is tested on the same plan or the same first run, with and without it. Comparisons between different first runs need far more replicates than we run.
- **Equal spend.** Every added stage is compared with more plain MapReduce at the stage's measured spend.
- **Development and test stay apart.** Anything that reads test findings is frozen first, and every variant run on a test set is reported.
- **Costs are approved before live runs,** as [`ledger/CLAIM.md`](ledger/CLAIM.md) requires.
- **A stronger model has to be seen working.** Set an effort level and compare tool calls, output tokens and seconds per shard before comparing results.
- **No tuning to a benchmark.** Guidance on CWEs or classes goes into the shared task for every arm, or nowhere.

## 6. Lanes, and what needs a person

| Lane | Files | Work |
| --- | --- | --- |
| Evaluation, Python | `evals/judge/`, `evals/needles/`, `evals/ledger/` | Judge, case builder, scoring, probes |
| Evaluation, Rust | `crates/eval/` | CVE benchmark on the completion scan, shared rubric, replicates |
| Engine | `crates/lib/src/amr/`, then `crates/cli/` | Phases 1.1, 1.4, 1.5, 2 and 3.1, as a stack of small pull requests; they share `orchestrator.rs`, so one writer at a time |
| Verify | `crates/lib/src/amr/` and the sandbox | Phases 1.2 and 3.2: one writer, reviewed by a person |

A person is needed for:
- the 48-item [audit review](realvuln/results/audit-review/REVIEW.md), which the judge is validated against;
- a spot check of the CVE test keys;
- the adjudicated sample of findings;
- review of every Verify pull request;
- approval of each live run's cost.

## Changes from the first version

- Brought up to date with `main` after the recognition probe was corrected. The argument that a stronger model does not raise Map recall, and the "asymmetric cascade" built on it, are gone. Routed re-reading by a stronger reader replaces it.
- The existing CVE benchmark in `crates/eval` is the starting point for the judge and the cases. The first version proposed building both from nothing.
- Cognition's cost figures, single-run design, case construction and stage details are added (section 1).
- Corrected figures:
  - VLoc small repositories: 9 of 15, not 67–70%.
  - False positives per true one: 3.7 pooled, not 8.5.
  - The 21% and 56–69% figures are shares of misses, not of vulnerabilities.
  - Cognition's listed cases go up to 2,517 files, not 1,754.
- The estimate counts anchor mismatches per run and label, with an interval, and no longer picks a 1,500-file cut.
- Week labels are gone. Every gate now has an equal-spend control, and the headline target states the sample it needs.
