"""Constants and helpers shared by the RealVuln analysis scripts: prices, arm labels, bootstrap and anchored merges."""

import random

# Dollars per token (input, cached input, output) of DeepSeek V4.1 Flash on Sail. The runner records Sail's `balanced`
# tier (realvuln.PRICES); Sail billed every request at its default `asap` tier.
RECORDED_PRICES = (0.07e-6, 0.005e-6, 0.22e-6)
BILLED_PRICES = (0.09e-6, 0.006e-6, 0.30e-6)
# Kimi-K3.1-Pro ran only as a planner, recorded and billed at the same prices, in dollars per million tokens.
KIMI_PRICES_PER_MILLION = [1.5, 0.2, 10.0]
# Largest accepted gap between a recorded cost and the same tokens priced again at the recorded prices.
PRICE_TOLERANCE = 2e-6

# Display label of every arm, in table order.
ARM_LABELS = {
    "mapreduce": "MapReduce baseline",
    "mapreduce-pp": "MapReduce + Stage 2",
    "mapreduce-fb": "MapReduce + feedback round",
    "delm": "DeLM (2 agents)",
    "cc-haiku-single": "Claude Code, Haiku 5.5 (reference)",
    "pi-single": "Pi",
    "qwen-single": "Qwen Code",
    "prime-single": "Prime Agent",
    "mini-swe-agent": "mini-swe-agent",
    "agent-code-single": "agent-code single",
}
HARNESS_ARMS = ("delm", "cc-haiku-single", "pi-single", "qwen-single", "prime-single", "mini-swe-agent",
                "agent-code-single")

BOOTSTRAP_RESAMPLES = 10000
BOOTSTRAP_SEED = 20261203
# Two findings in one file whose start lines differ by at most this many lines can be one finding.
LINE_TOLERANCE = 10


def ordered(arms):
    """The arms in table order; arms without a label follow, sorted."""
    return [arm for arm in ARM_LABELS if arm in arms] + sorted(set(arms) - set(ARM_LABELS))


def price(tokens, prices):
    return sum(count * rate for count, rate in zip(tokens, prices))


def bootstrap(diffs):
    """95% percentile interval of the mean of `diffs`, resampled with replacement."""
    rng = random.Random(BOOTSTRAP_SEED)
    n = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(BOOTSTRAP_RESAMPLES))
    return means[int(0.025 * BOOTSTRAP_RESAMPLES)], means[int(0.975 * BOOTSTRAP_RESAMPLES) - 1]


def won_tied_lost(diffs):
    return [sum(d > 1e-12 for d in diffs), sum(abs(d) <= 1e-12 for d in diffs), sum(d < -1e-12 for d in diffs)]


def card(tp, fp, labels):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / labels if labels else 0.0
    f3 = 10 * precision * recall / (9 * precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "recall": recall, "precision": precision, "f3": f3}


def cluster(items, same):
    """Anchors of (file, line, cwe) items, the label-blind merge of the budget curve: in sorted order, an item joins
    the first anchor in its file within LINE_TOLERANCE lines whose CWE passes `same`, and otherwise becomes an
    anchor."""
    anchors = []
    for file, line, cwe in sorted(items):
        if not any(a[0] == file and abs(line - a[1]) <= LINE_TOLERANCE and same(a[2], cwe) for a in anchors):
            anchors.append((file, line, cwe))
    return anchors


def dedup_anchored(rows):
    """Offline replay of the deterministic Reduce: findings with the same file (case-insensitive) and the same CWE whose
    start lines are within LINE_TOLERANCE of an anchor merge into it. A finding without a CWE also needs the anchor's
    title. Rows are visited by file, CWE, start line, end line and title, so ties go to the lower line. The Rust
    `--reduce-deterministic` uses the same rule but visits findings by confidence first."""
    def text(row, key):
        return (row.get(key) or "").strip().lower()

    ordered_rows = sorted(rows, key=lambda r: (r["file"].lower(), text(r, "cwe"), r.get("start_line") or 0,
                                               r.get("end_line") or 0, r.get("title") or ""))
    anchors = []
    for row in ordered_rows:
        file, cwe, title, line = row["file"].lower(), text(row, "cwe"), text(row, "title")[:40], row.get("start_line")
        duplicate = False
        for anchor in anchors:
            if anchor["file"].lower() != file or text(anchor, "cwe") != cwe:
                continue
            if not cwe and text(anchor, "title")[:40] != title:
                continue
            anchor_line = anchor.get("start_line")
            if anchor_line is not None and line is not None:
                if abs(anchor_line - line) <= LINE_TOLERANCE:
                    duplicate = True
                    break
            elif anchor_line is None and line is None and text(anchor, "title")[:40] == title:
                duplicate = True
                break
        if not duplicate:
            anchors.append(row)
    return anchors
