# Rehearsal of the held-out runbook

Date: 2026-11-29. A dry run of [`HELDOUT.md`](../../../ledger/HELDOUT.md) on one development repository, `realvuln-juice-shop`. Development set only: nothing here is a test result, and no held-out repository was run.

Question: do the commands, the frozen pass settings and the analysis work end to end on fresh records?

## Method

- **Source.** A worktree at `582dd31`. Its Rust source is the same as `main`'s after pull requests 27 to 29.
- **Binary.** Release build, SHA-256 `770799aabcef…`.
- **Steps.** `HELDOUT.md` steps 2 to 6 as written, with one repository in place of 16:
  1. `prepare` and the offline tests
  2. the baseline with `--repetitions 1`, then `--repetitions 3`
  3. `collect`
  4. the pass under `keywords` and `smallest_first` with the Reduce-only control, under the `pass_flags` of [`pass2-prereg.json`](../../pass2-prereg.json)
  5. the miss breakdown, the simulation and `heldout.py analyze`
- **Spend.** $2.67 ($1.57 baseline, $1.10 pass and control), a lower bound: some requests reported no usage. 1 hour 49 minutes.

## Results

Every step ran, and the worktree stayed clean.

| Replicate | Status | Attempts | Cost | Minutes | Strict recall |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | complete | 3 | $0.71 | 44 | 0.346 |
| 2 | complete | 2 | $0.50 | 40 | 0.296 |
| 3 | complete | 2 | $0.36 | 26 | 0.309 |

| Replicate | Arm | Status | Labels gained / lost | Cost / baseline | Second-pass Map spend / cap |
| --- | --- | --- | --- | ---: | ---: |
| 1 | `keywords` | incomplete | +4 / −1 | 0.32 | 1.04 |
| 1 | `smallest_first` | incomplete | +3 / −0 | 0.29 | 0.95 |
| 1 | Reduce-only | complete | +2 / −1 | 0.05 | |
| 2 | `keywords` | complete | +3 / −1 | 0.31 | 1.03 |
| 2 | `smallest_first` | incomplete | +5 / −0 | 0.29 | 0.95 |
| 2 | Reduce-only | complete | +0 / −0 | 0.03 | |
| 3 | `keywords` | incomplete | +3 / −0 | 0.30 | 0.90 |
| 3 | `smallest_first` | incomplete | +0 / −0 | 0.53 | 1.89 |
| 3 | Reduce-only | incomplete | +0 / −0 | 0.05 | |

`analysis.txt` has the analysis as the held-out run will print it. With one repository there is no interval, so H1 prints as not holding. In recall points:

| Rule | Pass over A | Second run over A | Pass on top of A and B | Random partial third run |
| --- | ---: | ---: | ---: | ---: |
| `keywords` | +3.3 | +6.2 | +2.9 | +1.3 |
| `smallest_first` | +3.3 | +6.2 | +1.9 | +1.4 |

## Findings

- **The runbook works as written.**
  - The staged baseline kept the first replicate and added the other two.
  - `collect` built a ledger for each replicate.
  - The pass ran all 9 cells in one attempt each.
  - `analyze` read the fresh records.
- **The cap stops new shards; it does not cut off a running one.** In 5 of 6 cells the second pass's Map spend was 0.90 to 1.04 of the cap. In replicate 3 under `smallest_first` it was 1.89: one shard ran to the turn limit and cost $0.090, the whole cap, where the reserve for a shard was $0.009.
  - A small budget is exposed to this; a large repository's budget is many shards wide.
  - The measured spend is reported, and H2 matches the partial run to it.
- **Most pass cells end `incomplete`.** 5 of 6 pass cells and 1 of 3 controls: a reducer group fell back, or one shard did not finish. They have reports and are scored, as in pilot 1.
- **Replicates were slower than in the frozen baseline.** 26 to 44 minutes against 31 to 35, with a few shards running 10 to 20 minutes. Replicate 1 needed all 3 attempts.
- **The juice-shop gains are in line with pilot 1** (+3.1 and +4.3 over A there). Reduce alone moved one replicate by +2 and −1 labels, so a single repository's gain of a few labels is not evidence.

## Changes made after the rehearsal

- `collect` writes paths relative to the work directory.
- `analyze` prints each rule's lowest and highest cell cost and each repository's unassigned pool.
- CLAIM.md's cap line says what the cap does and does not stop.

## Files

- `records/`, `pilot/`, `ledgers.json.gz`, `settings.json`, `campaign.json`, `summary.json`, `curve.json`, `missing.json`: what `collect` wrote
- `miss/`, `simulation.json`: the miss breakdown and the simulation
- `analysis.json`, `analysis.txt`: `heldout.py analyze --repos realvuln-juice-shop`
