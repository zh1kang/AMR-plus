| Comparison | Runs per condition | Recall without | Recall with | Difference (95% interval) | Won/tied/lost | Difference, direct scoring | Unmatched per report |
| --- | ---: | ---: | ---: | --- | --- | --- | ---: |
| Follow-up candidates, model Reduce | 10 | 45.86 | 46.79 | +0.93 [0.19, 1.75] | 8/4/4 | +0.94 [0.20, 1.77] | +4.9 |
| - first batch | 5 | 46.00 | 46.72 | +0.73 [-0.04, 1.56] | 8/5/3 | +0.88 [0.20, 1.64] | +4.9 |
| - second batch | 5 | 45.72 | 46.85 | +1.13 [0.33, 2.04] | 8/6/2 | +1.00 [0.14, 1.95] | +4.9 |
| Follow-up candidates, Reduce prompt that only merges duplicates | 5 | 46.04 | 47.06 | +1.02 [0.19, 1.96] | 7/7/2 | +0.84 [-0.12, 1.87] | +5.1 |
| Follow-up candidates, merge without a model | 1 | 45.82 | 46.86 | +1.04 [0.30, 1.91] | 5/11/0 | +1.19 [0.33, 2.27] | +6.1 |
| Ledger, complete round | 5 | 46.15 | 46.92 | +0.77 [0.07, 1.52] | 8/4/4 | +0.69 [-0.05, 1.46] | +2.8 |

Start files per round that the first pass never read: 6.1 with the ledger, 1.0 without it.
