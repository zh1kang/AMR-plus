#!/usr/bin/env python3
"""Recover a Claude model's list prices from the `claude` CLI's own cost report.

Scans through the `cc` harness record tokens, not dollars, and the CLI is run on a subscription, so nothing is
billed. To put such a scan on the same dollar axis as the others, its tokens are priced at list. The CLI reports the
list cost of every call beside its token counts; a few calls with different mixes of input, output and cache tokens
are enough to solve for the four prices by least squares.

    python3 evals/needles/claude_prices.py claude-sonnet-5-5 claude-fable-5-2
"""

import json
import os
import subprocess
import sys
import tempfile

FIELDS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")


def call(model, prompt):
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG") if k in os.environ}
    argv = ["claude", "-p", "--output-format", "json", "--safe-mode", "--setting-sources", "", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--max-turns", "1", "--tools", "", "--model", model]
    with tempfile.TemporaryDirectory() as cwd:
        done = subprocess.run(argv, input=prompt, capture_output=True, text=True, env=env, cwd=cwd, timeout=600)
    out = json.loads(done.stdout)
    usage = next(iter((out.get("modelUsage") or {}).values()))
    return [usage.get(f) or 0 for f in FIELDS], usage.get("costUSD")


def solve(rows, costs):
    """Least squares for cost = tokens . prices, by the normal equations, without numpy."""
    n = len(FIELDS)
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(n)] for i in range(n)]
    atb = [sum(r[i] * c for r, c in zip(rows, costs)) for i in range(n)]
    for i in range(n):
        ata[i][i] += 1e-9
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(ata[r][col]))
        ata[col], ata[pivot], atb[col], atb[pivot] = ata[pivot], ata[col], atb[pivot], atb[col]
        for row in range(n):
            if row != col and ata[col][col]:
                factor = ata[row][col] / ata[col][col]
                ata[row] = [a - factor * b for a, b in zip(ata[row], ata[col])]
                atb[row] -= factor * atb[col]
    return [atb[i] / ata[i][i] if ata[i][i] else 0.0 for i in range(n)]


def main():
    filler = "The quick brown fox jumps over the lazy dog. " * 40
    prompts = ["Reply with the word: ok",
               filler + "\nReply with the word: ok",
               filler * 4 + "\nReply with the word: ok",
               "Write the numbers from 1 to 300, separated by spaces, and nothing else.",
               filler * 2 + "\nWrite the numbers from 1 to 120, separated by spaces, and nothing else.",
               "Reply with the word: ok",
               filler * 3 + "\nWrite the numbers from 1 to 40, separated by spaces, and nothing else."]
    for model in sys.argv[1:]:
        rows, costs = [], []
        for prompt in prompts:
            tokens, cost = call(model, prompt)
            rows.append(tokens)
            costs.append(cost)
        prices = solve(rows, costs)
        worst = max(abs(sum(t * p for t, p in zip(r, prices)) - c) for r, c in zip(rows, costs))
        print(json.dumps({"model": model, "usd_per_million": {f: round(p * 1e6, 4) for f, p in zip(FIELDS, prices)},
                          "largest_residual_usd": round(worst, 6), "calls": len(rows)}))


if __name__ == "__main__":
    main()
