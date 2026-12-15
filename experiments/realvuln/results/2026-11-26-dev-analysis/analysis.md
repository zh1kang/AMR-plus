# Development-set analysis: what a second pass should read first

Pool over 22 planned replicates (unassigned, non-test files): 18,960 files, 2,763,041 lines, 214 coverage-lost label locations, 0.077 per 1,000 lines.

## Density by size

| Bucket | Files | Lines | Labels | Labels per 1k lines | Lift |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0-49 | 9,908 | 311,894 | 27 | 0.087 | 1.12x |
| 50-149 | 6,315 | 515,531 | 101 | 0.196 | 2.53x |
| 150-399 | 1,799 | 410,337 | 57 | 0.139 | 1.79x |
| 400-999 | 652 | 372,790 | 21 | 0.056 | 0.73x |
| 1000+ | 286 | 1,152,489 | 8 | 0.007 | 0.09x |

## Density by tier

| Bucket | Files | Lines | Labels | Labels per 1k lines | Lift |
| --- | ---: | ---: | ---: | ---: | ---: |
| code | 15,043 | 1,270,740 | 167 | 0.131 | 1.70x |
| markup/config | 2,219 | 1,147,483 | 47 | 0.041 | 0.53x |
| other | 1,698 | 344,818 | 0 | 0.000 | 0.00x |

## Density by keywords

| Bucket | Files | Lines | Labels | Labels per 1k lines | Lift |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 6,600 | 743,669 | 38 | 0.051 | 0.66x |
| 1 | 7,281 | 709,284 | 121 | 0.171 | 2.20x |
| 2 | 3,162 | 711,889 | 44 | 0.062 | 0.80x |
| 3 | 1,917 | 598,199 | 11 | 0.018 | 0.24x |

## Density by near_flagged

| Bucket | Files | Lines | Labels | Labels per 1k lines | Lift |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 3,053 | 366,009 | 102 | 0.279 | 3.60x |
| 1 | 1,401 | 199,964 | 10 | 0.050 | 0.65x |
| 2 | 5,467 | 449,806 | 52 | 0.116 | 1.49x |
| 3 | 1,486 | 149,931 | 11 | 0.073 | 0.95x |
| 4 | 2,366 | 365,542 | 21 | 0.057 | 0.74x |
| 5 | 777 | 133,081 | 0 | 0.000 | 0.00x |
| 6 | 4,410 | 1,098,708 | 18 | 0.016 | 0.21x |

## Density by near_assigned

| Bucket | Files | Lines | Labels | Labels per 1k lines | Lift |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 5,969 | 626,257 | 125 | 0.200 | 2.58x |
| 1 | 1,761 | 208,610 | 18 | 0.086 | 1.11x |
| 2 | 6,222 | 540,454 | 50 | 0.093 | 1.19x |
| 3 | 842 | 85,647 | 4 | 0.047 | 0.60x |
| 4 | 845 | 325,477 | 7 | 0.022 | 0.28x |
| 5 | 254 | 38,031 | 0 | 0.000 | 0.00x |
| 6 | 3,067 | 938,565 | 10 | 0.011 | 0.14x |

## Second-pass outcomes

270 label-cells reached by a live second pass (52 found).

### Found rate by size

| Bucket | Reached | Found | Found rate |
| --- | ---: | ---: | ---: |
| 0-49 | 61 | 18 | 0.30 |
| 1000+ | 3 | 0 | 0.00 |
| 150-399 | 74 | 5 | 0.07 |
| 400-999 | 12 | 1 | 0.08 |
| 50-149 | 120 | 28 | 0.23 |

### Found rate by tier

| Bucket | Reached | Found | Found rate |
| --- | ---: | ---: | ---: |
| code | 254 | 49 | 0.19 |
| markup/config | 16 | 3 | 0.19 |

### Found rate by keywords

| Bucket | Reached | Found | Found rate |
| --- | ---: | ---: | ---: |
| 0 | 20 | 8 | 0.40 |
| 1 | 177 | 33 | 0.19 |
| 2 | 48 | 6 | 0.12 |
| 3 | 25 | 5 | 0.20 |

### Found rate by near_flagged

| Bucket | Reached | Found | Found rate |
| --- | ---: | ---: | ---: |
| 0 | 164 | 26 | 0.16 |
| 1 | 2 | 0 | 0.00 |
| 2 | 61 | 16 | 0.26 |
| 3 | 10 | 8 | 0.80 |
| 4 | 20 | 0 | 0.00 |
| 6 | 13 | 2 | 0.15 |

### Found rate by near_assigned

| Bucket | Reached | Found | Found rate |
| --- | ---: | ---: | ---: |
| 0 | 199 | 39 | 0.20 |
| 1 | 10 | 3 | 0.30 |
| 2 | 51 | 5 | 0.10 |
| 4 | 6 | 4 | 0.67 |
| 6 | 4 | 1 | 0.25 |

### Found labels per 1,000 lines (density x found rate)

| Feature | Bucket | Labels per 1k lines in pool | Found rate | Found per 1k lines |
| --- | --- | ---: | ---: | ---: |
| size | 0-49 | 0.087 | 0.30 | 0.026 |
| size | 150-399 | 0.139 | 0.07 | 0.009 |
| size | 400-999 | 0.056 | 0.08 | 0.005 |
| size | 50-149 | 0.196 | 0.23 | 0.046 |
| tier | code | 0.131 | 0.19 | 0.025 |
| tier | markup/config | 0.041 | 0.19 | 0.008 |
| near_flagged | 0 | 0.279 | 0.16 | 0.044 |
| near_flagged | 2 | 0.116 | 0.26 | 0.030 |
| near_flagged | 3 | 0.073 | 0.80 | 0.059 |
| near_flagged | 4 | 0.057 | 0.00 | 0.000 |
| near_flagged | 6 | 0.016 | 0.15 | 0.003 |
| near_assigned | 0 | 0.200 | 0.20 | 0.039 |
| near_assigned | 1 | 0.086 | 0.30 | 0.026 |
| near_assigned | 2 | 0.093 | 0.10 | 0.009 |
| near_assigned | 4 | 0.022 | 0.67 | 0.014 |

- found: median 86 lines, median rank share 0.63, near_flagged median 1
- missed: median 116 lines, median rank share 0.64, near_flagged median 0

| Repository | Reached | Found | Found rate |
| --- | ---: | ---: | ---: |
| fineract | 72 | 12 | 0.17 |
| realvuln-juice-shop | 62 | 20 | 0.32 |
| realvuln-openmrs-core | 96 | 6 | 0.06 |
| realvuln-shopizer | 40 | 14 | 0.35 |

Labels gained over the baseline across all cells: 65; of these, 12 were in files the second pass did not read (found through the fresh Reduce or by workers following references).
