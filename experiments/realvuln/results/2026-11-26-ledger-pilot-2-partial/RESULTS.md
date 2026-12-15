# Ledger second pass with a runtime spending cap (partial, stopped)

Date: 2026-11-26. A rerun of the [first pilot](../2026-11-26-ledger-pilot/RESULTS.md) with two changes:
- **Runtime cap:** the agent enforces the budget while it runs (`--expand-coverage-budget`, binary `1977da4`), instead of the list being cut at an estimated cost.
- **No test files:** test files are left out of the ranking.

Same 20 cells and the same 0.25× budget. It was stopped after 5 cells, at the user's request, to limit spend.

| Cell | Baseline recall | Pilot recall | Extra-pass Map spend / cap | Total cost (× run) | Files read |
| --- | ---: | ---: | --- | ---: | ---: |
| fineract-1 keywords | 0.081 | 0.089 | $1.00 / $0.99 (1.02×) | $1.03 (0.26×) | 1,063 |
| fineract-1 smallest_first | 0.081 | 0.105 | $0.98 / $0.99 (1.00×) | $1.01 (0.26×) | 2,762 |
| juice-shop-1 keywords | 0.383 | 0.457 | $0.12 / $0.11 (1.12×) | $0.16 (0.38×) | 199 |
| juice-shop-1 smallest_first | 0.383 | 0.420 | $0.11 / $0.11 (1.04×) | $0.15 (0.35×) | 359 |
| juice-shop-2 keywords | 0.420 | 0.457 | $0.08 / $0.08 (0.99×) | $0.10 (0.33×) | 184 |

- **The cap now holds** within 0–12% for the extra-pass Map work. Total cost also includes the fresh Reduce, which is a large share on small juice-shop budgets.
- **Two earlier launches were stopped** because the cap overshot, by up to 2.7×. The first reserved too little because cheap shards finish first; the second because shard costs are heavy-tailed. They cost $8.75 and $15.63, and this partial run $10.58.
- **Five cells are too few to compare with the first pilot.** These are development results on repositories already studied.
