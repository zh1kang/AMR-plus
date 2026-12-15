# Tables of the blinded review

Written by `evals/realvuln/analysis/blind_review.py tables` from the saved judgments, without a model call.

## Judges and spend

| Judge | Requests | Billed spend |
| --- | ---: | ---: |
| moonshotai/Kimi-K3.1-Pro | 1602 | $10.83 |
| zai-org/GLM-5.3 | 1615 | $6.31 |
| Total | 3217 | $17.15 |

Cases in the list: 1740. Cases with a verdict of each judge: 1740. Of these, 138 had no candidate finding and are `different_or_none` by rule, without a call.

## Agreement of the two judges

Cases that both judges judged with a parsed verdict. Credit is `same_root_cause` or `same_issue_other_location`.

| Cases | n | Same verdict of four | Kappa, four verdicts | Same credit decision | Kappa, credit | Kappa, credit, no indeterminate case | Indeterminate, moonshotai/Kimi-K3.1-Pro | Indeterminate, zai-org/GLM-5.3 | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| all judged cases | 1601 | 95.3% | 0.89 | 95.9% | 0.89 | 0.90 | 0 (0.0%) | 1 (0.1%) | 0 + 1 |
| pilot | 20 | 100.0% | 1.00 | 100.0% | 1.00 | 1.00 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| required sample | 782 | 97.1% | 0.92 | 97.3% | 0.93 | 0.93 | 0 (0.0%) | 0 (0.0%) | 0 + 1 |
| target description published | 643 | 98.9% | 0.96 | 98.9% | 0.96 | 0.96 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| target description withheld | 958 | 92.8% | 0.85 | 93.8% | 0.86 | 0.87 | 0 (0.0%) | 1 (0.1%) | 0 + 1 |
| amr-plus-vs-amr:changed | 43 | 100.0% | 1.00 | 100.0% | 1.00 | 1.00 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-plus-vs-amr:both-match | 92 | 98.9% | 0.00 | 98.9% | 0.00 | 0.00 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-plus-vs-amr:both-miss | 84 | 91.7% | 0.84 | 91.7% | 0.83 | 0.83 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-plus-vs-stage2:changed | 63 | 98.4% | 0.96 | 98.4% | 0.96 | 0.96 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-plus-vs-stage2:both-match | 92 | 100.0% | 1.00 | 100.0% | 1.00 | 1.00 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-plus-vs-stage2:both-miss | 88 | 94.3% | 0.89 | 95.5% | 0.91 | 0.91 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-vs-delm:changed | 244 | 98.8% | 0.97 | 98.8% | 0.97 | 0.97 | 0 (0.0%) | 0 (0.0%) | 0 + 1 |
| amr-vs-delm:both-match | 88 | 98.9% | 0.00 | 98.9% | 0.00 | 0.00 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| amr-vs-delm:both-miss | 78 | 91.0% | 0.83 | 92.3% | 0.84 | 0.84 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |
| full-pass:amr | 636 | 94.2% | 0.86 | 94.8% | 0.87 | 0.87 | 0 (0.0%) | 1 (0.2%) | 0 + 0 |
| full-pass:amr-plus | 644 | 94.9% | 0.87 | 95.7% | 0.88 | 0.88 | 0 (0.0%) | 0 (0.0%) | 0 + 0 |

## Strict matching against each judge

The judge saw the findings before the anchored merge. `No candidate` cases are `different_or_none` by rule and are also counted in that column.

### all reviewed cases

| Strict rule, strict status, judge | Cases | same_root_cause | same_issue_other_location | different_or_none | indeterminate | error | No candidate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| anchored, strict match, moonshotai/Kimi-K3.1-Pro | 743 | 735 (98.9%) | 0 (0.0%) | 8 (1.1%) | 0 (0.0%) | 0 | 0 |
| anchored, strict miss, moonshotai/Kimi-K3.1-Pro | 997 | 398 (39.9%) | 39 (3.9%) | 560 (56.2%) | 0 (0.0%) | 0 | 138 |
| anchored, strict match, zai-org/GLM-5.3 | 743 | 735 (98.9%) | 0 (0.0%) | 7 (0.9%) | 0 (0.0%) | 1 | 0 |
| anchored, strict miss, zai-org/GLM-5.3 | 997 | 423 (42.4%) | 25 (2.5%) | 548 (55.0%) | 1 (0.1%) | 0 | 138 |
| direct, strict match, moonshotai/Kimi-K3.1-Pro | 767 | 757 (98.7%) | 0 (0.0%) | 10 (1.3%) | 0 (0.0%) | 0 | 0 |
| direct, strict miss, moonshotai/Kimi-K3.1-Pro | 973 | 376 (38.6%) | 39 (4.0%) | 558 (57.3%) | 0 (0.0%) | 0 | 138 |
| direct, strict match, zai-org/GLM-5.3 | 767 | 757 (98.7%) | 0 (0.0%) | 9 (1.2%) | 0 (0.0%) | 1 | 0 |
| direct, strict miss, zai-org/GLM-5.3 | 973 | 401 (41.2%) | 25 (2.6%) | 546 (56.1%) | 1 (0.1%) | 0 | 138 |

### full-pass:amr

| Strict rule, strict status, judge | Cases | same_root_cause | same_issue_other_location | different_or_none | indeterminate | error | No candidate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| anchored, strict match, moonshotai/Kimi-K3.1-Pro | 292 | 289 (99.0%) | 0 (0.0%) | 3 (1.0%) | 0 (0.0%) | 0 | 0 |
| anchored, strict miss, moonshotai/Kimi-K3.1-Pro | 403 | 157 (39.0%) | 17 (4.2%) | 229 (56.8%) | 0 (0.0%) | 0 | 59 |
| anchored, strict match, zai-org/GLM-5.3 | 292 | 289 (99.0%) | 0 (0.0%) | 3 (1.0%) | 0 (0.0%) | 0 | 0 |
| anchored, strict miss, zai-org/GLM-5.3 | 403 | 170 (42.2%) | 11 (2.7%) | 221 (54.8%) | 1 (0.2%) | 0 | 59 |
| direct, strict match, moonshotai/Kimi-K3.1-Pro | 295 | 292 (99.0%) | 0 (0.0%) | 3 (1.0%) | 0 (0.0%) | 0 | 0 |
| direct, strict miss, moonshotai/Kimi-K3.1-Pro | 400 | 154 (38.5%) | 17 (4.2%) | 229 (57.2%) | 0 (0.0%) | 0 | 59 |
| direct, strict match, zai-org/GLM-5.3 | 295 | 292 (99.0%) | 0 (0.0%) | 3 (1.0%) | 0 (0.0%) | 0 | 0 |
| direct, strict miss, zai-org/GLM-5.3 | 400 | 167 (41.8%) | 11 (2.8%) | 221 (55.2%) | 1 (0.2%) | 0 | 59 |

### full-pass:amr-plus

| Strict rule, strict status, judge | Cases | same_root_cause | same_issue_other_location | different_or_none | indeterminate | error | No candidate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| anchored, strict match, moonshotai/Kimi-K3.1-Pro | 304 | 301 (99.0%) | 0 (0.0%) | 3 (1.0%) | 0 (0.0%) | 0 | 0 |
| anchored, strict miss, moonshotai/Kimi-K3.1-Pro | 391 | 161 (41.2%) | 17 (4.3%) | 213 (54.5%) | 0 (0.0%) | 0 | 51 |
| anchored, strict match, zai-org/GLM-5.3 | 304 | 302 (99.3%) | 0 (0.0%) | 2 (0.7%) | 0 (0.0%) | 0 | 0 |
| anchored, strict miss, zai-org/GLM-5.3 | 391 | 174 (44.5%) | 13 (3.3%) | 204 (52.2%) | 0 (0.0%) | 0 | 51 |
| direct, strict match, moonshotai/Kimi-K3.1-Pro | 309 | 306 (99.0%) | 0 (0.0%) | 3 (1.0%) | 0 (0.0%) | 0 | 0 |
| direct, strict miss, moonshotai/Kimi-K3.1-Pro | 386 | 156 (40.4%) | 17 (4.4%) | 213 (55.2%) | 0 (0.0%) | 0 | 51 |
| direct, strict match, zai-org/GLM-5.3 | 309 | 307 (99.4%) | 0 (0.0%) | 2 (0.6%) | 0 (0.0%) | 0 | 0 |
| direct, strict miss, zai-org/GLM-5.3 | 386 | 169 (43.8%) | 13 (3.4%) | 204 (52.8%) | 0 (0.0%) | 0 | 51 |

## Sensitivity of each comparison

### amr-plus-vs-amr

Labels reviewed for both systems: 695 (every label).

| Strict rule, side, judge, credit rule | Labels | Holds | Both credited | Neither credited | Reversed |
| --- | ---: | ---: | ---: | ---: | ---: |
| anchored, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 16 | 9 | 7 | 0 | 0 |
| anchored, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 16 | 10 | 6 | 0 | 0 |
| anchored, gained by amr-plus, zai-org/GLM-5.3, lenient | 16 | 9 | 7 | 0 | 0 |
| anchored, gained by amr-plus, zai-org/GLM-5.3, root_cause | 16 | 10 | 6 | 0 | 0 |
| anchored, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 4 | 0 | 4 | 0 | 0 |
| anchored, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 4 | 0 | 4 | 0 | 0 |
| anchored, lost by amr-plus, zai-org/GLM-5.3, lenient | 4 | 0 | 4 | 0 | 0 |
| anchored, lost by amr-plus, zai-org/GLM-5.3, root_cause | 4 | 0 | 4 | 0 | 0 |
| direct, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 18 | 9 | 9 | 0 | 0 |
| direct, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 18 | 10 | 8 | 0 | 0 |
| direct, gained by amr-plus, zai-org/GLM-5.3, lenient | 18 | 9 | 9 | 0 | 0 |
| direct, gained by amr-plus, zai-org/GLM-5.3, root_cause | 18 | 10 | 8 | 0 | 0 |
| direct, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 4 | 0 | 4 | 0 | 0 |
| direct, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 4 | 0 | 4 | 0 | 0 |
| direct, lost by amr-plus, zai-org/GLM-5.3, lenient | 4 | 0 | 4 | 0 | 0 |
| direct, lost by amr-plus, zai-org/GLM-5.3, root_cause | 4 | 0 | 4 | 0 | 0 |

| Judge, credit rule | Only amr-plus credited | Only amr credited | Both | Neither | Judged difference | Strict difference, anchored | Strict difference, direct | Sign test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| moonshotai/Kimi-K3.1-Pro, lenient | 21 | 5 | 458 | 211 | +16 | +12 | +14 | 0.002 |
| moonshotai/Kimi-K3.1-Pro, root_cause | 20 | 4 | 442 | 229 | +16 | +12 | +14 | 0.002 |
| zai-org/GLM-5.3, lenient | 27 | 8 | 462 | 198 | +19 | +12 | +14 | 0.002 |
| zai-org/GLM-5.3, root_cause | 26 | 9 | 450 | 210 | +17 | +12 | +14 | 0.006 |

Conclusion under the judged rule on the reviewed labels: **holds** (with credit for the same root cause only: holds).

### amr-plus-vs-stage2

Labels reviewed for both systems: 126 (32 changed, 46 of 289 matched by both, 48 of 371 missed by both).

| Strict rule, side, judge, credit rule | Labels | Holds | Both credited | Neither credited | Reversed |
| --- | ---: | ---: | ---: | ---: | ---: |
| anchored, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 15 | 6 | 9 | 0 | 0 |
| anchored, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 15 | 7 | 8 | 0 | 0 |
| anchored, gained by amr-plus, zai-org/GLM-5.3, lenient | 15 | 7 | 8 | 0 | 0 |
| anchored, gained by amr-plus, zai-org/GLM-5.3, root_cause | 15 | 7 | 8 | 0 | 0 |
| anchored, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 15 | 9 | 5 | 1 | 0 |
| anchored, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 15 | 10 | 4 | 1 | 0 |
| anchored, lost by amr-plus, zai-org/GLM-5.3, lenient | 15 | 9 | 5 | 1 | 0 |
| anchored, lost by amr-plus, zai-org/GLM-5.3, root_cause | 15 | 10 | 4 | 1 | 0 |
| direct, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 16 | 6 | 10 | 0 | 0 |
| direct, gained by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 16 | 7 | 9 | 0 | 0 |
| direct, gained by amr-plus, zai-org/GLM-5.3, lenient | 16 | 7 | 9 | 0 | 0 |
| direct, gained by amr-plus, zai-org/GLM-5.3, root_cause | 16 | 7 | 9 | 0 | 0 |
| direct, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, lenient | 15 | 9 | 5 | 1 | 0 |
| direct, lost by amr-plus, moonshotai/Kimi-K3.1-Pro, root_cause | 15 | 10 | 4 | 1 | 0 |
| direct, lost by amr-plus, zai-org/GLM-5.3, lenient | 15 | 9 | 5 | 1 | 0 |
| direct, lost by amr-plus, zai-org/GLM-5.3, root_cause | 15 | 10 | 4 | 1 | 0 |

| Judge, credit rule | Only amr-plus credited | Only stage2 credited | Both | Neither | Judged difference | Strict difference, anchored | Strict difference, direct | Sign test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| moonshotai/Kimi-K3.1-Pro, lenient | 7 | 10 | 86 | 23 | -3 | +0 | +1 | 0.629 |
| moonshotai/Kimi-K3.1-Pro, root_cause | 7 | 10 | 83 | 26 | -3 | +0 | +1 | 0.629 |
| zai-org/GLM-5.3, lenient | 8 | 10 | 84 | 24 | -2 | +0 | +1 | 0.815 |
| zai-org/GLM-5.3, root_cause | 8 | 11 | 82 | 25 | -3 | +0 | +1 | 0.648 |

Conclusion under the judged rule on the reviewed labels: **holds** (with credit for the same root cause only: holds).

### amr-vs-delm

Labels reviewed for both systems: 224 (133 changed, 44 of 210 matched by both, 47 of 351 missed by both).

| Strict rule, side, judge, credit rule | Labels | Holds | Both credited | Neither credited | Reversed |
| --- | ---: | ---: | ---: | ---: | ---: |
| anchored, gained by amr, moonshotai/Kimi-K3.1-Pro, lenient | 82 | 53 | 26 | 3 | 0 |
| anchored, gained by amr, moonshotai/Kimi-K3.1-Pro, root_cause | 82 | 54 | 25 | 3 | 0 |
| anchored, gained by amr, zai-org/GLM-5.3, lenient | 82 | 56 | 24 | 2 | 0 |
| anchored, gained by amr, zai-org/GLM-5.3, root_cause | 82 | 56 | 24 | 2 | 0 |
| anchored, lost by amr, moonshotai/Kimi-K3.1-Pro, lenient | 42 | 18 | 24 | 0 | 0 |
| anchored, lost by amr, moonshotai/Kimi-K3.1-Pro, root_cause | 42 | 19 | 23 | 0 | 0 |
| anchored, lost by amr, zai-org/GLM-5.3, lenient | 42 | 17 | 24 | 1 | 0 |
| anchored, lost by amr, zai-org/GLM-5.3, root_cause | 42 | 18 | 23 | 1 | 0 |
| direct, gained by amr, moonshotai/Kimi-K3.1-Pro, lenient | 76 | 53 | 21 | 2 | 0 |
| direct, gained by amr, moonshotai/Kimi-K3.1-Pro, root_cause | 76 | 54 | 20 | 2 | 0 |
| direct, gained by amr, zai-org/GLM-5.3, lenient | 76 | 56 | 19 | 1 | 0 |
| direct, gained by amr, zai-org/GLM-5.3, root_cause | 76 | 56 | 19 | 1 | 0 |
| direct, lost by amr, moonshotai/Kimi-K3.1-Pro, lenient | 49 | 18 | 30 | 1 | 0 |
| direct, lost by amr, moonshotai/Kimi-K3.1-Pro, root_cause | 49 | 19 | 29 | 1 | 0 |
| direct, lost by amr, zai-org/GLM-5.3, lenient | 49 | 17 | 30 | 2 | 0 |
| direct, lost by amr, zai-org/GLM-5.3, root_cause | 49 | 18 | 29 | 2 | 0 |

| Judge, credit rule | Only amr credited | Only delm credited | Both | Neither | Judged difference | Strict difference, anchored | Strict difference, direct | Sign test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| moonshotai/Kimi-K3.1-Pro, lenient | 63 | 20 | 114 | 27 | +43 | +40 | +27 | 0.000 |
| moonshotai/Kimi-K3.1-Pro, root_cause | 61 | 20 | 112 | 31 | +41 | +40 | +27 | 0.000 |
| zai-org/GLM-5.3, lenient | 65 | 19 | 111 | 29 | +46 | +40 | +27 | 0.000 |
| zai-org/GLM-5.3, root_cause | 65 | 20 | 110 | 29 | +45 | +40 | +27 | 0.000 |

Conclusion under the judged rule on the reviewed labels: **holds** (with credit for the same root cause only: holds).

## Full pass: recall of AMR and AMR+

695 labels of 16 repositories, each repository weighted equally. The interval is a 95% paired bootstrap over repositories, 10,000 resamples.

| Measure | AMR | AMR+ | Credited labels, AMR | Credited labels, AMR+ | Difference | 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| strict anchored | 45.34% | 47.01% | 292 | 304 | +1.66 | +0.59 to +2.85 |
| strict direct | 45.75% | 47.79% | 295 | 309 | +2.05 | +0.90 to +3.24 |
| moonshotai/Kimi-K3.1-Pro lenient | 68.79% | 71.64% | 463 | 479 | +2.85 | +0.97 to +5.26 |
| moonshotai/Kimi-K3.1-Pro lenient, one label for each finding | 62.87% | 65.64% | 421 | 439 | +2.77 | +1.54 to +4.11 |
| moonshotai/Kimi-K3.1-Pro root_cause | 66.87% | 69.15% | 446 | 462 | +2.28 | +1.07 to +3.67 |
| moonshotai/Kimi-K3.1-Pro root_cause, one label for each finding | 61.72% | 64.54% | 411 | 430 | +2.82 | +1.57 to +4.16 |
| zai-org/GLM-5.3 lenient | 69.74% | 72.67% | 470 | 489 | +2.93 | +1.19 to +5.02 |
| zai-org/GLM-5.3 lenient, one label for each finding | 63.84% | 66.80% | 428 | 447 | +2.96 | +1.58 to +4.61 |
| zai-org/GLM-5.3 root_cause | 68.37% | 70.82% | 459 | 476 | +2.46 | +0.85 to +4.28 |
| zai-org/GLM-5.3 root_cause, one label for each finding | 62.81% | 65.72% | 420 | 439 | +2.91 | +1.36 to +4.67 |
| both judges lenient | 67.32% | 70.30% | 450 | 470 | +2.98 | +1.28 to +5.03 |
| both judges root_cause | 66.19% | 68.62% | 441 | 458 | +2.43 | +0.81 to +4.27 |

## Exploratory, not preregistered: the full pass by published description

Credited labels, not weighted by repository. For a label without a published description the judge infers the flaw from the CWE, the class and the code.

| System, labels | labels | strict anchored | strict direct | moonshotai/Kimi-K3.1-Pro root_cause | moonshotai/Kimi-K3.1-Pro lenient | zai-org/GLM-5.3 root_cause | zai-org/GLM-5.3 lenient |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| amr, description published | 246 | 173 | 175 | 217 | 220 | 216 | 216 |
| amr, description withheld | 449 | 119 | 120 | 229 | 243 | 243 | 254 |
| amr-plus, description published | 246 | 181 | 184 | 227 | 229 | 227 | 227 |
| amr-plus, description withheld | 449 | 123 | 125 | 235 | 250 | 249 | 262 |

## Exploratory, not preregistered: the finding behind a credited strict miss

Labels of the full pass that the direct strict rule misses and a judge credits. The columns say where the finding that the judge names stands under the matcher's own checks: the same file with the start line within 10 lines of the label's range, and an accepted CWE. A finding that passes both checks is a strict miss when the matcher gave it to another label.

| System, judge, verdict | Credited strict misses | in tolerance, accepted CWE | in tolerance, other CWE | same file, outside tolerance | other file |
| --- | ---: | ---: | ---: | ---: | ---: |
| amr, moonshotai/Kimi-K3.1-Pro, same_root_cause | 154 | 4 | 107 | 33 | 10 |
| amr, moonshotai/Kimi-K3.1-Pro, same_issue_other_location | 17 | 0 | 2 | 6 | 9 |
| amr, zai-org/GLM-5.3, same_root_cause | 167 | 4 | 113 | 39 | 11 |
| amr, zai-org/GLM-5.3, same_issue_other_location | 11 | 0 | 0 | 6 | 5 |
| amr-plus, moonshotai/Kimi-K3.1-Pro, same_root_cause | 156 | 3 | 109 | 35 | 9 |
| amr-plus, moonshotai/Kimi-K3.1-Pro, same_issue_other_location | 17 | 0 | 2 | 3 | 12 |
| amr-plus, zai-org/GLM-5.3, same_root_cause | 169 | 3 | 123 | 36 | 7 |
| amr-plus, zai-org/GLM-5.3, same_issue_other_location | 13 | 0 | 0 | 3 | 10 |

