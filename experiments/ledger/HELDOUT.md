# Running the held-out test

The commands and checks for [PLAN.md](PLAN.md) step 5, the test [CLAIM.md](CLAIM.md) describes. Nothing here has been run on the held-out set.

It builds on the frozen RealVuln protocol in [`evals/README.md`](../README.md): same model, endpoint, prices, output cap and MapReduce settings. Read its prerequisites first.

## Rules

- **Nothing changes after the first held-out run starts.** That covers the binary, the runners, the settings, the rules and [`heldout.py`](heldout.py). A fix means a new freeze, and the write-up says so.
- **No decision uses a held-out result.** The runner prints each replicate's recall as it finishes. The staging check below reads cost and failures only.
- **Every run is reported,** including failed replicates and pass cells that did not finish.
- **Held-out labels are not opened by hand.** The scorer reads them.
- **The computer stays awake** for each long command: run it under `caffeinate -dims`, on mains power.
- **The environment stays the same from the first baseline command to the last.** The runner records the Python packages' versions and the Docker image's ID in `settings.json`, and refuses to continue if either changes. Use one Python throughout, and leave Docker as it was at the start: running if it was running, stopped if it was stopped.

## Estimate

```sh
python3 evals/ledger/heldout.py estimate
```

About $146, and $60 to $266 across the range the development replicates showed. The manifest's Map formula ran low on the development Java repositories (1.37 times at the geometric mean), and planner and Reduce added 37%. Expect 12 to 20 hours of running: the four largest repositories have 200,000 to 410,000 source lines, and development replicates of that size took 2 to 4 hours each.

Get the estimate approved before step 2.

## 1. Freeze

1. Merge everything the test needs into `main`. Run the CI gate on that commit and record it in PLAN.md.
2. Check out the commit in its own worktree and build there. The runner pins the harness commit and the binary's hash, so the worktree must not move while the campaign runs.

   ```sh
   export DEPS=$HOME/amr-deps RUNS=$HOME/amr-runs PYTHONDONTWRITEBYTECODE=1
   git worktree add "$DEPS/heldout-src" <commit>
   cd "$DEPS/heldout-src"
   cargo +1.97 build --release --locked -p agent-code
   export AGENT="$DEPS/heldout-src/target/release/agent"
   shasum -a 256 "$AGENT"
   ```

3. Tag the commit so the write-up can name it: `git tag heldout-freeze <commit>`. Release workflows only run on `v*` tags.
4. Set the names every later step uses, from the worktree's root.

   ```sh
   export PY=<python 3.11 with the runners' packages>
   export WORK="$RUNS/heldout-baseline" PASS="$RUNS/heldout-pass" OUT="$RUNS/heldout-results"
   ALL=($("$PY" -c "import json; h = json.load(open('evals/realvuln/holdout.json')); print(*[r['repo'] for s in ('large', 'medium', 'small') for r in h[s]])"))
   ```

   - `ALL` is the 16 repositories: 8 large, 4 medium, 4 small.
   - `OUT` stays outside the worktree until the write-up. The runner refuses to restart from a checkout with new files in it.

## 2. Preflight, no spend

```sh
"$PY" evals/realvuln/realvuln.py prepare --realvuln "$DEPS/realvuln" --work "$WORK" --repos "${ALL[@]}"
"$PY" -m unittest evals/ledger/test_ledger.py
[ -n "$SAIL_API_KEY" ] && echo key set
```

- `prepare` checks the benchmark's ground-truth hash and exports each repository at its pinned commit.
- It prints answer-bearing paths and hint lines per repository. Stop if a repository has an answer-bearing path, and report it.
- Check free disk space: allow 10 GB for snapshots and artifacts.

This preflight was run once on 2026-11-29 in a separate directory, with no model calls: see PLAN.md. Run it again in `$WORK`; the run does not reuse that directory.

## 3. Baseline, one replicate first

```sh
cd evals/realvuln
caffeinate -dims "$PY" realvuln.py run --realvuln "$DEPS/realvuln" --work "$WORK" \
  --repos "${ALL[@]}" --arms mapreduce --repetitions 1 \
  --agent "$AGENT" --model-registry "$DEPS/registry.json" \
  --map-concurrency 48 --amr-workers 16 2>&1 | tee -a "$RUNS/heldout-baseline.log"
"$PY" realvuln.py table --realvuln "$DEPS/realvuln" --work "$WORK"
cd ../..
```

`--amr-workers 16` starts all 16 scans at once, so every plan is written in the first 15 minutes or so. The frozen baseline ran 24 at once without rate limiting.

**Early projection.** About 15 minutes in, from a second terminal in the worktree:

```sh
"$PY" evals/ledger/heldout.py project --work "$WORK"
```

- It prints the shards each plan queued and the cost they project to for this stage.
- The shard count depends on the plan: one development repository's two plans queued 306 and 1,170 shards. jeecgboot and ofbiz-framework hold SQL, JSON and XML files of 1 to 13 MB, which a broad selector could match many times.
- Multiply the projection by 3 for the baseline, then by 1.67 for the pass and control. If that is above the approved amount, stop the command and get a new approval before going on. Stopping costs each running replicate one of its 3 attempts.

**Staging check.** When the command ends, read the cost column and `"$WORK/missing.json"`.

- Three times the measured cost, times 1.67 for the pass and control, is the new estimate. Go on if it is within the approved amount.
- A replicate that ended `plan_failed` or `failed` is a result, not a reason to stop. It is reported, and its two siblings still run.
- Stop only for a fault in the tooling (a crash, wrong accounting, a refused setting). Say what happened before changing anything.

## 4. Baseline, the other two replicates

The same command with `--repetitions 3`. Finished replicates are kept. A restart is the same command again: it keeps finished results and never adds attempts.

```sh
cd evals/realvuln
caffeinate -dims "$PY" realvuln.py run --realvuln "$DEPS/realvuln" --work "$WORK" \
  --repos "${ALL[@]}" --arms mapreduce --repetitions 3 \
  --agent "$AGENT" --model-registry "$DEPS/registry.json" \
  --map-concurrency 48 --amr-workers 16 2>&1 | tee -a "$RUNS/heldout-baseline.log"
cd ../..
"$PY" evals/ledger/heldout.py collect --work "$WORK" --out "$OUT"
```

Check that `"$WORK/missing.json"` is `[]` and that `collect` reports a ledger for every replicate with a plan.

## 5. The pass and the Reduce-only control

```sh
caffeinate -dims "$PY" evals/ledger/pilot_realvuln.py --work "$WORK" --realvuln "$DEPS/realvuln" \
  --results "$OUT" --out "$PASS" --agent "$AGENT" --repos "${ALL[@]}" \
  --rules keywords smallest_first --budget 0.25 --runtime-budget --exclude-tests --replay \
  --attempts 3 --cells 6 2>&1 | tee -a "$RUNS/heldout-pass.log"
"$PY" evals/ledger/heldout.py collect --work "$WORK" --pilot "$PASS" --out "$OUT"
```

- These are the `pass_flags` in [`pass2-prereg.json`](../realvuln/pass2-prereg.json), plus `--cells 6`, which only sets how many cells run at once.
- A restart is the same command again. Finished cells are kept. The runner refuses the directory if a setting that decides a cell has changed.
- It skips replicates without a report and prints each one.

## 6. Analysis

```sh
"$PY" evals/realvuln/results/2026-11-23-frozen-baseline/miss_breakdown.py "$WORK" "$DEPS/realvuln" "$OUT/records" "$OUT/miss"
"$PY" evals/ledger/simulate_realvuln.py --work "$WORK" --benchmark "$DEPS/realvuln" --results "$OUT" --out "$RUNS/heldout-sim"
cp "$RUNS/heldout-sim/simulation.json" "$OUT/simulation.json"
"$PY" evals/ledger/heldout.py analyze --realvuln "$DEPS/realvuln" --results "$OUT" --out "$OUT"
```

- `analyze` decides H1 on the large stratum and writes `analysis.json` and `analysis.txt`.
- For the other strata, add `--repos` with the medium or small repositories and `--out "$OUT/medium"` or `"$OUT/small"`. They are descriptive: 4 repositories each.
- The miss breakdown tests the secondary claim: do the shares of misses repeat?

## 7. Write-up

Copy `$OUT` to `evals/realvuln/results/<date>-heldout` on a branch of the main checkout, and add a `RESULTS.md` with:

- the frozen commit, the binary's hash and the settings file
- every replicate and pass cell with its status, and total cost with its accounting
- H1's decision as `analysis.txt` prints it, then H2, H3 and the descriptive figures
- the large stratum's four repositories of at least 1,000 files on their own
- anything that departed from this file

## Rehearsal

These steps were run on a development repository on 2026-11-29: [results](../realvuln/results/2026-11-29-heldout-rehearsal/RESULTS.md). Every step worked as written. What it showed about the run to come:

- **Time.** One juice-shop replicate took 26 to 44 minutes, and a few shards ran 10 to 20 minutes. Plan for the long end of the estimate.
- **Attempts.** One of three replicates needed all 3. A sleeping computer would have used them up.
- **The cap.** It stops new shards, not a running one, so a small budget can overshoot. Report each cell's measured spend.
- **Statuses.** Most pass cells end `incomplete` after a reducer fallback. They have reports and count.
