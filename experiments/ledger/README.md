# Coverage ledger

Offline tools for the coverage ledger and a ledger-driven second pass. No model calls.

What the work claims is in [`CLAIM.md`](CLAIM.md). What to run next, and proposed changes to the claim, are in [`PLAN.md`](PLAN.md). How the held-out test is run is in [`HELDOUT.md`](HELDOUT.md). A comparison against Cognition's Security Swarm evaluation, grading gaps, and post-ledger next steps lives in [`../SECURITY_SWARM_COMPARISON.md`](../SECURITY_SWARM_COMPARISON.md).

- [`ledger.py`](ledger.py) builds the ledger of one finished MapReduce scan from its artifact directory. For each file in the inventory it records:
  - whether the plan put the file in scope and selected it
  - which dispatched Map shards were assigned it
  - which lines any Map worker read
  - whether Map flagged it

  It also records each shard's files, status, cost and lines read.
- [`simulate_realvuln.py`](simulate_realvuln.py) simulates a second pass on the RealVuln frozen-baseline replicates. It takes the files the first pass left uncovered, orders them with a targeting rule that sees only the ledger, and spends a budget reading whole files. RealVuln's labels score the result.
- [`report_simulation.py`](report_simulation.py) prints the tables.
- [`pilot_realvuln.py`](pilot_realvuln.py) runs the live pass. It picks each replicate's file list with a rule and budget, then resumes the replicate with `--expand-coverage --expand-coverage-files LIST`. A strictly additive run keeps every first-pass shard as it was and reduces all findings afresh. `--replay` adds a Reduce-only control.
- [`report_pilot.py`](report_pilot.py) compares the pilot with its baseline, the Reduce-only control and the simulation. Results are in [`../realvuln/results/2026-11-26-ledger-pilot`](../realvuln/results/2026-11-26-ledger-pilot/RESULTS.md).
- [`rank_ceiling.py`](rank_ceiling.py) compares ranking rules, `folder_size` included, against the whole pool at 0.1× and 0.25×, from committed results only. Output is in [`../realvuln/results/2026-11-26-dev-analysis/ranking.txt`](../realvuln/results/2026-11-26-dev-analysis/ranking.txt).
- [`audit_review.py`](audit_review.py) draws the seeded sample of the miss-audit and wrong-CWE classifications that a person checks before they are cited. Output is in [`../realvuln/results/audit-review`](../realvuln/results/audit-review/REVIEW.md).
- [`partial_rerun.py`](partial_rerun.py) simulates a partial re-run at the pilot's spend, from committed results, and counts which labels a second replicate adds. Output is in [`../realvuln/results/2026-11-28-partial-rerun`](../realvuln/results/2026-11-28-partial-rerun/RESULTS.md).
- [`additivity.py`](additivity.py) measures what the pilot's pass adds on top of a second run, and on top of two runs against a partial third run at equal spend, from committed results. Output is in [`../realvuln/results/2026-11-28-additivity`](../realvuln/results/2026-11-28-additivity/RESULTS.md).
- [`recognition_probe.py`](recognition_probe.py) replays the miss audit's 17 locally solvable labels, each file as a one-file Map shard with a matched no-label control, under DeepSeek and Claude readers at set effort levels. Output is in [`../realvuln/results/2026-11-29-recognition-probe`](../realvuln/results/2026-11-29-recognition-probe/RESULTS.md).
- [`plan_pool.py`](plan_pool.py) compares new plans' assigned files, label files and unassigned lines with the frozen-baseline plans. Output is in [`../realvuln/results/2026-11-28-plan-pool`](../realvuln/results/2026-11-28-plan-pool/RESULTS.md).
- [`map_efficiency_ab.py`](map_efficiency_ab.py) runs the step 2b A/B: one plan per repository, replayed under the frozen RealVuln protocol with and without the MAP efficiency options, then scored and priced. Output is in [`../realvuln/results/2026-11-29-map-efficiency-ab`](../realvuln/results/2026-11-29-map-efficiency-ab/RESULTS.md).
- [`heldout.py`](heldout.py) is the held-out test's frozen analysis: `estimate` prices the test, `collect` gathers a campaign's records and ledgers, and `analyze` decides CLAIM.md's H1 and reports H2, H3 and the descriptive figures. On the development results it reproduces the additivity analysis cell for cell.
- [`semantic_recall_estimate.py`](semantic_recall_estimate.py) reconstructs bounded Cognition-style semantic recall from the committed RealVuln baseline, miss breakdown, CWE audit, and Gate 1 audit. Used in [`../SECURITY_SWARM_COMPARISON.md`](../SECURITY_SWARM_COMPARISON.md).
- [`test_ledger.py`](test_ledger.py) holds offline checks: `python3 -m unittest evals/ledger/test_ledger.py`.

```sh
python3 evals/ledger/ledger.py "$RUNS/realvuln-baseline/<artifact dir>" "$RUNS/realvuln-baseline/snapshots/<repo>"
"$PY" evals/ledger/simulate_realvuln.py --work "$RUNS/realvuln-baseline" --benchmark "$DEPS/realvuln" \
  --results evals/realvuln/results/2026-11-23-frozen-baseline --out "$RUNS/ledger-sim"
python3 evals/ledger/report_simulation.py "$RUNS/ledger-sim/simulation.json"
```

The simulation needs the campaign work directory: the shard records with their reads, and the snapshots. Results are in [`../realvuln/results/2026-11-26-ledger-simulation`](../realvuln/results/2026-11-26-ledger-simulation/RESULTS.md).
