# CVE needles

Real, published vulnerabilities, each pinned to the parent of the commit that fixed it, and scanned with no hint. This is the open counterpart of the evaluation Cognition describes in [Evaluating Security Swarm](https://devin.ai/blog/security-swarm-eval), and Phase 0.2 and 0.3 of [`../SECURITY_SWARM_COMPARISON.md`](../SECURITY_SWARM_COMPARISON.md).

- [`build.py`](build.py) turns GitHub's reviewed advisories into cases and exports the snapshots.
- [`run.py`](run.py) scans the cases and scores them, with the [root-cause judge](../judge/README.md).
- [`analyze.py`](analyze.py) pools scans into configurations ([`configs.json`](configs.json)) and compares them, paired by repository.
- [`security_model.py`](security_model.py) writes the per-repository context for the Map context arms.
- [`arms.json`](arms.json) defines the arms. [`contexts/`](contexts) holds the specialist passes' text.
- [`cases/`](cases) holds the manifests.
- [`test_needles.py`](test_needles.py) holds offline checks: `python3 -m unittest evals/needles/test_needles.py`.

## Cases

[`cases/2026-11-post-cutoff.json`](cases/2026-11-post-cutoff.json), built 2026-11-29 from the 1,074 reviewed advisories published after 2026-10-17.

| Split | Repositories | Needles | Use |
| --- | ---: | ---: | --- |
| `dev` | 16 | 25 | Designing and choosing methods |
| `test_a` | 37 | 54 | Scanned by a method only after the method is fixed |
| `large` | 14 | 33 | Repositories over 2,517 files; not scanned yet |

The rules, which the manifest also records:

- **Reviewed, not withdrawn, published after the cutoff.**
- **The fix commit is after the cutoff too.** This is stricter than Cognition's rule, which dates the advisory only. A fix can be public for weeks before its advisory. It costs 498 of the 1,074 advisories.
- **One fix.** The advisory references one fix commit, or up to four that are the same fix on different branches (same repository, same edited source files). The fix has one parent.
- **A small, first-party fix.** It edits 1 to 5 source files that exist at the parent and changes at most 300 of their lines. Tests, docs, vendored and generated paths do not count, so a dependency bump is not a case.
- **Not a fork, and at most 20,000 files.**
- **One snapshot per repository:** the parent of its earliest eligible fix, which is the *primary needle*. A later eligible fix is a further needle of the same snapshot when every file it edits is byte-identical there. 49 later fixes failed that check and are left out.
- **Gold files and lines** are the source files the fix edits and the parent's lines it removes, changes or inserts after.

The cutoff is the scanner's build date: `DeepSeek-V4.1-Flash-1017`. A model cannot have trained on what was published after it was built.

[`cases/cognition-anchor.json`](cases/cognition-anchor.json) holds the five of Cognition's nine listed cases that pass these rules ([`cases/cognition-listed.json`](cases/cognition-listed.json) has all nine). They are older than the scanner, so they check the pipeline and nothing more.

## What the scanner is given

The exported snapshot, without Git metadata, and RealVuln's frozen task word for word. No CWE, no advisory, no file name. The model has read and search tools only, so it cannot look anything up. `score` also searches every report for the advisory and CVE identifiers.

## Measures

- **Primary needle, judged match:** the share of repositories whose primary needle the report describes. One needle per repository is what Cognition reports.
- **All needles:** every needle, averaged within a repository first.
- **Lenient:** also counts the judge's `other_anchor`.
- **Line hit and file hit:** mechanical checks against the gold lines (within 10) and gold files, for reference.
- **Stage:** for a MapReduce scan, how far the needle's file got: out of scope, not selected, not assigned, lines not read, read and not flagged, flagged by Map.
- **Map stage** ([`mapstage.py`](mapstage.py)): read from the shard records of every scan, finished or not. For each needle: did the plan queue a shard for its file, did a finished worker read its lines, and does a Map finding describe it. With `--per-reader` each finished worker that read the lines is judged on its own findings, which separates a needle most workers flag from one none of dozens does.

- **Patched-snapshot check** (`run.py run --which fixed`, then `mapstage.py --which fixed`): the same reader on the repository after the fix. The judge is shown the flaw as it was and the reader's findings on the patched code, so a `match` is a reader reporting a flaw that is gone. A saved plan is bound to its snapshot, so arms run on patched snapshots take their plan from a `plan_only` arm run there (`plan-haiku`, then `hp-probe-haiku`).
- **Fixed denominators** (`analyze.py --universe ARM:REP`): every repository that scan covers counts, and a configuration with no scan of a repository misses its needles. A needle-shard arm has no scan where the plan matched none of the needles' files.

## Three ways to run an arm

- **A whole scan** (`mapreduce`, `mr-rerun`, `ctx-plan`, ...) gives the report a user would get. It costs about $4 on a small or medium repository here, and all but a few percent of that is spent on shards that never touch the needle.
- **Needle shards** (`ns-plain`, `ns-ctx-plan`, `ns-haiku`, ...) keep the plan's own selectors and restrict them to the needles' files. A Map worker does not depend on any other, so these shards flag what the whole scan's shards for the same files would. They measure the Map stage on needles at a few percent of the cost. They say nothing about findings elsewhere, false positives or Reduce, so a method chosen this way still needs whole scans before a claim about reports.
- **A routed re-read** (`route-sonnet-10`, `route-fable-11-30`, ...) is a method, not a probe: it never looks at the needles. It ranks the files of the first pass's plan by selector matches and hands the files at the given ranks to another reader, one file per shard. It needs the plan and its shard list only, so it runs on a first pass that was stopped. A plan holds 32 selectors, so one arm takes at most 32 files; a second arm takes the next ranks, and `reread_sim.py --live` reads the arms together and reports every size up to the last rank from the one run.

## Run

```sh
export DEPS=$HOME/amr-deps RUNS=$HOME/amr-runs PY=<python 3.11>
"$PY" evals/needles/build.py fetch   --work "$RUNS/needles" --since 2026-10-17
"$PY" evals/needles/build.py resolve --work "$RUNS/needles"
"$PY" evals/needles/build.py select  --work "$RUNS/needles" --cutoff 2026-10-17 --sizes 16 200 \
  --out evals/needles/cases/2026-11-post-cutoff.json
"$PY" evals/needles/build.py prepare --work "$RUNS/needles" --cases evals/needles/cases/2026-11-post-cutoff.json \
  --splits dev test_a

"$PY" evals/needles/run.py run --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --arm mapreduce agent-code-single \
  --agent target/release/agent --workers 4 --max-spend 30 --max-scan-spend 6 --max-shards 800
"$PY" evals/needles/run.py score --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --arm mapreduce agent-code-single \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --out OUT
"$PY" evals/needles/analyze.py --rows OUT/rows.json --compare "plain x3 (same plan)" "plain + three specialists"
```

`fetch` and `resolve` need the `gh` CLI signed in; they read public data. `run` needs `SAIL_API_KEY`.

### Spend

A billed arm does not start without all three caps.

- `--max-spend` is the campaign cap. It counts every worker record on disk in the work directory, finished scan or not, across every controller on that directory, plus a reserve for each scan in flight. When it is reached, no scan starts and the scans in flight are stopped.
- `--max-scan-spend` stops one scan that passes its own cap.
- `--max-shards` stops a scan whose plan queues more shards than that. A plan can queue any amount of work: `--completion` takes no budget.

A stopped scan keeps its records and is marked `stopped`. What workers in flight had used when they were stopped is on no record, so the count is a floor; the reserve is there for that.

Price a campaign from a pilot of three scans before starting it. The first campaign here was not, and its cap counted finished scans only: see the incident in the development log.

```sh
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev test_a \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --arm mapreduce \
  --judge claude:sonnet --cache "$RUNS/judge-cache" --per-reader --out OUT
```

A routed re-read, then what it found and cost at each number of files:

```sh
"$PY" evals/needles/run.py run --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --agent "$RUNS/bin/agent-base" \
  --arm route-sonnet-10 route-sonnet-11-30 --workers 3
"$PY" evals/needles/mapstage.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" \
  --arm mapreduce route-sonnet-10 route-sonnet-11-30 --judge claude:sonnet --cache "$RUNS/judge-cache" \
  --per-reader --out OUT
"$PY" evals/needles/reread_sim.py --cases evals/needles/cases/2026-11-post-cutoff.json --splits dev \
  --work "$RUNS/postcutoff" --snapshots "$RUNS/needles/snapshots" --rows OUT/mapstage-rows.json \
  --live route-sonnet-10 route-sonnet-11-30 --sizes 5 10 20 30 --out OUT
```
