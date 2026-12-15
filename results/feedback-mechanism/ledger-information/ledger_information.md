Runs: 80 with the ledger (L), 80 without (N). Excluded: 0. Recall, precision and F3 are in percent, rule anchored unless named.

| Outcome | L | N | L minus N | 95% interval | Won, tied, lost |
| --- | ---: | ---: | ---: | --- | --- |
| recall | 46.87 | 46.40 | +0.48 | -0.24 to +1.24 | 8, 3, 5 |
| recall scorer | 47.34 | 46.98 | +0.36 | -0.43 to +1.15 | 7, 4, 5 |
| f3 | 39.96 | 40.02 | -0.05 | -0.70 to +0.59 | 8, 0, 8 |
| precision | 22.58 | 24.05 | -1.47 | -2.75 to -0.47 | 3, 0, 13 |
| matched labels | 18.950 | 18.712 | +0.237 | -0.038 to +0.525 | 8, 3, 5 |
| unmatched findings | 146.412 | 142.950 | +3.462 | +2.275 to +4.475 | 15, 0, 1 |
| candidate recall | 46.64 | 46.09 | +0.55 | -0.07 to +1.19 | 9, 2, 5 |
| candidate recall scorer | 50.67 | 50.16 | +0.51 | -0.06 to +1.10 | 8, 5, 3 |
| new labels from follow up candidates | 0.525 | 0.325 | +0.200 | -0.050 to +0.475 | 8, 4, 4 |
| new labels from follow up candidates scorer | 0.537 | 0.375 | +0.163 | -0.088 to +0.438 | 8, 4, 4 |
| new labels in the report | 1.025 | 0.838 | +0.188 | -0.087 to +0.463 | 8, 3, 5 |

Budget and aim of the round, mean for each repository and run.

| Measure | L | N | L minus N | 95% interval | Won, tied, lost |
| --- | ---: | ---: | ---: | --- | --- |
| planner billed usd | 0.015 | 0.013 | +0.003 | +0.001 to +0.005 | 12, 0, 4 |
| workers billed usd | 0.135 | 0.131 | +0.004 | -0.021 to +0.030 | 8, 0, 8 |
| round billed usd | 0.150 | 0.144 | +0.006 | -0.019 to +0.032 | 11, 0, 5 |
| round recorded usd | 0.116 | 0.111 | +0.004 | -0.015 to +0.024 | 10, 0, 6 |
| reduce billed usd | 0.075 | 0.066 | +0.009 | -0.003 to +0.024 | 9, 0, 7 |
| cap usd | 0.594 | 0.594 | +0.000 | +0.000 to +0.000 | 0, 16, 0 |
| investigations asked | 5.713 | 5.975 | -0.263 | -0.450 to -0.088 | 1, 6, 9 |
| investigations dispatched | 4.737 | 5.150 | -0.412 | -0.912 to +0.125 | 5, 2, 9 |
| investigations skipped | 0.150 | 0.087 | +0.063 | +0.000 to +0.188 | 1, 15, 0 |
| planner turns | 15.850 | 13.500 | +2.350 | +1.375 to +3.375 | 12, 4, 0 |
| worker turns | 136.662 | 135.000 | +1.662 | -11.612 to +16.200 | 6, 0, 10 |
| planner tool calls | 34.500 | 26.363 | +8.137 | +3.662 to +13.713 | 12, 0, 4 |
| worker tool calls | 247.763 | 240.375 | +7.388 | -16.575 to +35.425 | 6, 0, 10 |
| planner files read | 19.050 | 14.425 | +4.625 | +1.263 to +8.750 | 12, 0, 4 |
| worker files read | 59.737 | 56.300 | +3.438 | -2.825 to +10.662 | 8, 0, 8 |
| start files | 25.488 | 25.913 | -0.425 | -2.075 to +1.250 | 8, 0, 8 |
| start files never read by the first pass | 4.438 | 0.950 | +3.487 | +1.863 to +5.375 | 15, 0, 1 |
| start files with a first pass finding | 10.350 | 15.213 | -4.862 | -6.487 to -3.175 | 1, 1, 14 |
| investigations with a first pass finding in a start file | 4.513 | 5.650 | -1.137 | -1.612 to -0.675 | 1, 2, 13 |
| first pass findings in start files | 59.688 | 105.912 | -46.225 | -70.475 to -24.987 | 0, 0, 16 |
| follow up candidates | 10.463 | 12.475 | -2.013 | -4.225 to +0.213 | 6, 0, 10 |
| follow up candidates near a first pass candidate | 3.850 | 9.363 | -5.513 | -8.375 to -2.837 | 3, 0, 13 |

| Total over all runs | L | N |
| --- | ---: | ---: |
| planner billed usd | 1.227 | 1.015 |
| workers billed usd | 10.776 | 10.491 |
| round billed usd | 12.004 | 11.506 |
| round recorded usd | 9.240 | 8.882 |
| reduce billed usd | 6.017 | 5.309 |
| cap usd | 47.557 | 47.557 |
| investigations asked | 457.000 | 478.000 |
| investigations dispatched | 379.000 | 412.000 |
| investigations skipped | 12.000 | 7.000 |
| planner turns | 1268.000 | 1080.000 |
| worker turns | 10933.000 | 10800.000 |
| planner tool calls | 2760.000 | 2109.000 |
| worker tool calls | 19821.000 | 19230.000 |
| planner files read | 1524.000 | 1154.000 |
| worker files read | 4779.000 | 4504.000 |
| start files | 2039.000 | 2073.000 |
| start files never read by the first pass | 355.000 | 76.000 |
| start files with a first pass finding | 828.000 | 1217.000 |
| investigations with a first pass finding in a start file | 361.000 | 452.000 |
| first pass findings in start files | 4775.000 | 8473.000 |
| follow up candidates | 837.000 | 998.000 |
| follow up candidates near a first pass candidate | 308.000 | 749.000 |

| Arm | Repetition | Repositories | Recall | Candidate recall |
| --- | ---: | ---: | ---: | ---: |
| ledger | 1 | 16 | 47.81 | 47.46 |
| ledger | 2 | 16 | 46.84 | 46.50 |
| ledger | 3 | 16 | 47.20 | 46.70 |
| ledger | 4 | 16 | 46.70 | 46.91 |
| ledger | 5 | 16 | 45.81 | 45.62 |
| no_ledger | 1 | 16 | 46.24 | 45.82 |
| no_ledger | 2 | 16 | 46.36 | 45.95 |
| no_ledger | 3 | 16 | 46.52 | 46.62 |
| no_ledger | 4 | 16 | 46.16 | 45.88 |
| no_ledger | 5 | 16 | 46.70 | 46.17 |

| Positive control: recall against the saved first pass | First pass | Arm | Gain | 95% interval |
| --- | ---: | ---: | ---: | --- |
| ledger | 45.34 | 46.87 | +1.53 | +0.56 to +2.58 |
| no_ledger | 45.34 | 46.40 | +1.06 | +0.39 to +1.71 |
| saved_feedback_run | 45.34 | 47.01 | +1.66 | +0.59 to +2.85 |

Standard error of L minus N: 0.39. Difference found with 80% power: 1.16.

Without the runs that are incomplete for a cause of their own (0 of L, 0 of N): L minus N +0.48, interval -0.24 to +1.24.

Statement class: no_effect_detected.
