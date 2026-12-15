# Additivity of the ledger pass, simulated

Date: 2026-11-28. Development evidence for [`CLAIM.md`](../../../ledger/CLAIM.md) H1 and H2. Offline, no spend. Development set only: nothing here is a test result.

Question: does the pass in [pilot 1](../2026-11-26-ledger-pilot/RESULTS.md) find labels a second run does not?

## Method

[`additivity.py`](../../../ledger/additivity.py), from committed results and the RealVuln checkout.

- **Union.** A combination of runs finds a label if any of their final reports matches it.
- **On top of a second run.** For each pilot cell on replicate A and each other planned [frozen-baseline](../2026-11-23-frozen-baseline/RESULTS.md) replicate B of the same repository: the pass's labels and B's labels together, minus A's and B's. 16 ordered pairs per rule.
- **On top of two runs.** On openmrs-core and shopizer, the only pilot repositories with three planned replicates, for each ordered (B, C): the pass on top of A and B, against a partial run C at the pilot cell's measured spend. The partial run is simulated as in the [matched-budget re-run](../2026-11-28-partial-rerun/RESULTS.md). 12 cells per rule.
- **Means.** Over B (or (B, C)) for each A, then replicates, then repositories.

## Results

On top of a second run, recall points:

| Rule | Pass over A | Second run over A | Pass on top of A and B | Share kept |
| --- | ---: | ---: | ---: | ---: |
| `keywords` | +2.8 | +7.8 | +1.7 | 62% |
| `smallest_first` | +3.3 | +7.8 | +2.8 | 86% |

- **`keywords`:** B also found 9 of the 31 labels the pass newly matched. The pass adds nothing on top of B in 5 of 16 pairs. Per repository: fineract +2.8, juice-shop +0.6, openmrs-core +0.7, shopizer +2.9.
- **`smallest_first`:** B also found 7 of 41. The pass adds nothing on top of B in 1 of 16 pairs. Per repository: +1.2, +2.5, +3.7, +4.0.
- Per-repository standard deviation of the gain on top: 1.3 points for both rules.

On top of two runs, at the pilot cell's spend, recall points:

| Rule | Spend | Pass | Random partial third run | Re-Map of A's files | `keywords` partial third run | Full third run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `keywords` | 0.31× | +2.1 | +1.2 | +1.2 | +0.8 | +3.7 |
| `smallest_first` | 0.33× | +4.2 | +1.3 | +1.2 | +1.0 | +3.7 |

Pass minus the random partial third run, per cell: `keywords` mean +0.9 (range −2.3 to +3.4); `smallest_first` mean +2.9 (range −0.8 to +6.0). Per-repository rows are in [`table.txt`](table.txt).

## Findings

- **The pass is mostly additive.** 62–86% of its gain survives a second run, and B found 17–29% of the labels the pass added.
- **A partial re-run loses its value once a second run exists.** At the pass's spend it adds about +1.2 on top of two runs, against +2.4 to +2.8 on top of one (step 1b). The pass keeps more.
- **The rules differ on additivity.** `keywords` adds +0.6 to +0.7 on top of a second run on juice-shop and openmrs-core; `smallest_first` adds +2.5 to +3.7 there.

## Limits

- 4 repositories, 16 pairs per rule; the third-run comparison rests on 2 repositories and 12 cells per rule. One label is about 2 points on openmrs-core.
- The pass's report comes from a fresh Reduce over A's and the pass's findings; B's and C's come from their own Reduce. Combinations are scored as label unions, without a joint Reduce. Scoring A's and B's findings together gives the same labels as their union in all 24 cells checked.
- The simulated partial runs cost Map only and cannot lose labels; the pass's cost includes its Reduce. Both favour the partial runs.

## Files

- `additivity.json`: every cell
- `table.txt`: the script's output

```sh
python3 evals/ledger/additivity.py --realvuln "$DEPS/realvuln" --out evals/realvuln/results/2026-11-28-additivity
```
