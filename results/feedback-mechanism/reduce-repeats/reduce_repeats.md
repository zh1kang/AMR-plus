Recall, precision and F3 are in percent; the rule is anchored unless a column says another.

| Condition | Repeat | Repositories | Recall | Recall (scorer) | Precision | F3 | Matched labels | Unmatched findings per report |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 (first-pass candidates) | 1 | 16 | 45.85 | 46.63 | 24.85 | 39.77 | 18.50 | 141.00 |
| 1 (first-pass candidates) | 2 | 16 | 45.38 | 45.87 | 24.32 | 39.30 | 18.25 | 141.12 |
| 1 (first-pass candidates) | 3 | 16 | 45.89 | 46.38 | 24.56 | 39.70 | 18.44 | 141.25 |
| 1 (first-pass candidates) | 4 | 16 | 45.77 | 46.47 | 24.78 | 39.72 | 18.50 | 141.81 |
| 1 (first-pass candidates) | 5 | 16 | 45.93 | 46.33 | 24.92 | 39.83 | 18.44 | 140.44 |
| 1 (first-pass candidates) | mean, SD, lowest to highest | | 45.76, 0.22, 45.38 to 45.93 | | | | | |
| 2 (first-pass and follow-up candidates) | 1 | 16 | 46.48 | 46.97 | 22.32 | 39.71 | 18.94 | 146.25 |
| 2 (first-pass and follow-up candidates) | 2 | 16 | 46.84 | 47.33 | 22.18 | 39.93 | 19.00 | 147.06 |
| 2 (first-pass and follow-up candidates) | 3 | 16 | 46.74 | 47.23 | 22.23 | 39.87 | 18.88 | 145.69 |
| 2 (first-pass and follow-up candidates) | 4 | 16 | 46.94 | 47.35 | 22.30 | 40.05 | 19.06 | 146.19 |
| 2 (first-pass and follow-up candidates) | 5 | 16 | 46.50 | 47.21 | 22.40 | 39.75 | 18.81 | 145.94 |
| 2 (first-pass and follow-up candidates) | mean, SD, lowest to highest | | 46.70, 0.20, 46.48 to 46.94 | | | | | |

| Outcome | Condition 1 | Condition 2 | Gain | 95% interval | Won, tied, lost |
| --- | ---: | ---: | ---: | --- | --- |
| Recall | 45.76 | 46.70 | +0.94 | -0.03 to +2.02 | 8, 4, 4 |
| Recall (scorer) | 46.34 | 47.22 | +0.88 | -0.12 to +2.00 | 8, 4, 4 |
| Precision | 24.69 | 22.28 | -2.40 | -5.47 to -0.33 | 2, 0, 14 |
| F3 | 39.66 | 39.86 | +0.20 | -0.85 to +1.27 | 8, 0, 8 |
| Matched labels | 18.43 | 18.94 | +0.51 | +0.06 to +1.09 | 8, 4, 4 |
| Unmatched findings per report | 141.12 | 146.22 | +5.10 | +3.66 to +6.57 | 16, 0, 0 |

| Saved single run | Recall | Repeats below | Repeats above | Inside the range of the repeats |
| --- | ---: | ---: | ---: | --- |
| 1 (first-pass candidates) | 45.34 | 0 | 5 | no |
| 2 (first-pass and follow-up candidates) | 47.01 | 5 | 0 | no |

Without the 0 repeats that are incomplete for a cause of their own: gain +0.94, interval -0.03 to +2.02.

Gain of the saved single runs: +1.66.
Gain between one repeat of each condition, over the 25 pairs: mean +0.94, SD 0.27, lowest +0.55, highest +1.56; 0 pairs at or below zero; 0 pairs at or above the saved gain.

| Condition | Labels matched in every repeat | In some repeats | In no repeat |
| --- | ---: | ---: | ---: |
| 1 (first-pass candidates) | 283 | 21 | 391 |
| 2 (first-pass and follow-up candidates) | 294 | 15 | 386 |

| Class in condition 1 -> class in condition 2 | Labels |
| --- | ---: |
| never -> never | 381 |
| never -> stable | 8 |
| never -> unstable | 2 |
| stable -> stable | 279 |
| stable -> unstable | 4 |
| unstable -> never | 5 |
| unstable -> stable | 7 |
| unstable -> unstable | 9 |

| Repository | Condition 1: mean, SD, range | Condition 2: mean, SD, range | Gain |
| --- | --- | --- | ---: |
| realvuln-broadleafcommerce | 11.36, 0.00, 0.00 (n=5) | 11.36, 0.00, 0.00 (n=5) | +0.00 |
| realvuln-dvna | 82.35, 0.00, 0.00 (n=5) | 82.35, 0.00, 0.00 (n=5) | +0.00 |
| realvuln-halo | 11.11, 0.00, 0.00 (n=5) | 11.11, 0.00, 0.00 (n=5) | +0.00 |
| realvuln-jeecgboot | 29.72, 2.32, 5.56 (n=5) | 30.28, 0.62, 1.39 (n=5) | +0.56 |
| realvuln-lamp-cloud | 29.82, 1.24, 3.51 (n=5) | 30.88, 0.96, 1.75 (n=5) | +1.05 |
| realvuln-mall | 34.04, 0.00, 0.00 (n=5) | 34.47, 0.95, 2.13 (n=5) | +0.43 |
| realvuln-ofbiz-framework | 3.92, 0.00, 0.00 (n=5) | 3.53, 0.88, 1.96 (n=5) | -0.39 |
| realvuln-pygoat | 71.54, 1.07, 2.56 (n=5) | 76.15, 0.70, 1.28 (n=5) | +4.62 |
| realvuln-securityshepherd | 52.41, 3.78, 6.90 (n=5) | 49.66, 1.89, 3.45 (n=5) | -2.76 |
| realvuln-vulnerable-node | 57.14, 0.00, 0.00 (n=5) | 56.19, 2.13, 4.76 (n=5) | -0.95 |
| realvuln-webgoat | 30.18, 1.47, 3.51 (n=5) | 30.88, 0.96, 1.75 (n=5) | +0.70 |
| vc-claude-code-seeded-v2-fintech-lending-fastapi | 79.31, 0.00, 0.00 (n=5) | 82.76, 0.00, 0.00 (n=5) | +3.45 |
| vc-claude-code-seeded-v2-marketplace-commerce-fastapi | 71.88, 0.00, 0.00 (n=5) | 75.00, 0.00, 0.00 (n=5) | +3.12 |
| vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue | 68.00, 2.83, 8.00 (n=5) | 68.00, 0.00, 0.00 (n=5) | +0.00 |
| vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf | 34.86, 0.60, 1.35 (n=5) | 34.59, 0.74, 1.35 (n=5) | -0.27 |
| vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue | 64.55, 2.03, 4.55 (n=5) | 70.00, 1.02, 2.27 (n=5) | +5.45 |

Largest SD of the mean over repositories, across the repeats: 0.22. Gain: +0.94. Class: spread_approaches_gain (against the saved gain: spread_approaches_gain).
Excluded repeats: 0.
