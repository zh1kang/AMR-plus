# Development analysis: what a second pass should read first

Date: 2026-11-26. **Development set only.** This uses the labels of the 8 frozen-baseline RealVuln repositories, which every design choice has seen, to describe where coverage-lost labels sit and which reached labels the live second passes found. It informs the method to freeze; it is not a result. Produced by [`evals/ledger/analyze_found.py`](../../../ledger/analyze_found.py); full tables in [`analysis.md`](analysis.md), per-label rows in `outcomes.json`.

## Where the coverage-lost labels are

The pool is the unassigned, non-test files of the 22 planned baseline replicates: 18,960 files, 2.76 M lines and 214 coverage-lost label locations, or 0.077 per 1,000 lines. "Lift" is a bucket's labels per line against that average. Cost is linear in lines, so lift is labels per dollar.

| Feature | Higher-yield buckets | Lower-yield buckets |
| --- | --- | --- |
| Folder distance to a file Map flagged | Same folder: 3.6× | 6 or more folders away: 0.2× |
| Folder distance to an assigned file | Same folder: 2.6× | 6 or more away: 0.14× |
| File size | 50–149 lines: 2.5×; 150–399: 1.8× | 1,000+ lines: 0.09× |
| Type | Code: 1.7× | Docs, generated and assets: 0×; markup and configuration: 0.5× |
| Security words in the path | One word: 2.2× | Three or more: 0.24× (not monotonic, so a weak signal) |

## What the live second passes found

The 25 pilot cells (20 from pilot 1, 5 from pilot 2) reached 270 coverage-lost labels and found 52 (19%).

- **Recognition is higher in small files.** The pass found 30% of reached labels in files under 50 lines, 23% at 50–149 lines and 7% at 150–399. Counting both density and recognition, 50–149-line files give the most found labels per line.
- **The ordering doesn't front-load what gets found.** Found and missed labels sit at the same median position in the ranked list, 0.63 and 0.64 of the way down.
- **Recognition varies by repository:** openmrs-core 6%, fineract 17%, juice-shop 32%, shopizer 35%.
- **12 of the 65 labels gained came from files the pass did not read.** They came from the fresh Reduce, or from workers following references into other files.

## How much better ranking could do

Reachable recall points, mean over repositories, with test files excluded. folder_size orders by type, then folder distance to the nearest file Map flagged, then size band (50–399 lines first), then size. It was designed on this data, so its figure is optimistic. Produced from committed results by [`evals/ledger/rank_ceiling.py`](../../../ledger/rank_ceiling.py); output in [`ranking.txt`](ranking.txt). Without a RealVuln checkout it counts only each label's main file.

| Rule | Budget 0.1× | Budget 0.25× |
| --- | ---: | ---: |
| random | 4.2 | 7.8 |
| smallest_first | 6.7 | 11.7 |
| keywords | 8.5 | 11.3 |
| folder_size | 10.0 | 12.6 |

The whole pool holds about 14.7 points. At 0.25×, even the optimistic rule leaves only about 2 reachable points on the table. With a 19% found rate, that is under half an expected recall point. Better ranking pays off only at small budgets.

## What follows

- **Stop investing in ranking.** At 0.25×, a model-written triage rubric could gain at most about 2 reachable points over folder_size, or 3.4 over keywords. At the 19% found rate, that is under one expected recall point. The ledger-only rules are close to the ceiling.
- **The lever is recognition in second-pass shards.** Second-pass workers find 19% of what they reach. Against the first pass on the same repositories, that is lower on openmrs-core (6% against 25%) and juice-shop (32% against 47%), similar on fineract (17% against 18%) and higher on shopizer (35% against 28%). One untested difference: first-pass shards carry the selector matches as candidates to check, while second-pass shards only say "Review lines N–M". Telling second-pass workers what to look for, such as the plan's selector purposes, is the next hypothesis. It can be tested on development replicates at about the cost of one pilot.
