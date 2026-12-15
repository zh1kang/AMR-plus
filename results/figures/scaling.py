"""Mean recall against spend for MapReduce and the single-agent harnesses on the RealVuln held-out repositories.

Data: two budget curves of evals/realvuln/analysis/budget_curve.py (merge rule `anchored`) on the billed-price records.
- data/scaling-16/budget_curve.json: the baseline, the feedback round and the harness pools on all 16 repositories.
  B is the cost of the MapReduce run on each repository.
- data/scaling-small8/budget_curve.json: the same with the second MapReduce run and its feedback round as
  repetition 2. B is the mean cost of the two MapReduce runs on each repository. Used only for the 8 smallest
  repositories, the ones with a second run.
x is the budget multiple times the mean share of the budget a pool spent (a pool stops before the run that would pass
the budget), so each point sits at what was spent. MapReduce at 2x is the merged report of both runs.
A pooled point is dropped when any repository ran out of runs before 90% of its budget.
Budgets start at 1/4: below it a pool on a large repository often cannot afford one run.
Output: scaling.pdf and scaling.png.

    python3 results/figures/scaling.py
    python3 results/figures/scaling.py --paper     # the paper's Times, into paper/
"""
import json
from pathlib import Path
from statistics import mean

from face import *

apply_face()

SMALL8 = ['realvuln-dvna', 'realvuln-vulnerable-node', 'realvuln-pygoat', 'realvuln-webgoat',
          'vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue',
          'vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue',
          'vc-claude-code-seeded-v2-marketplace-commerce-fastapi',
          'vc-claude-code-seeded-v2-fintech-lending-fastapi']
SINGLE = ['agent-code-single', 'delm', 'mini-swe-agent', 'pi-single', 'prime-single', 'qwen-single']
MULTIPLES = ['0.25', '0.5', '1.0', '2.0']


def curve(path, arm, repos=None):
    """[(spend multiple, mean recall)] for one arm, over `repos` (default: every repository)."""
    cells = json.loads(Path(path).read_text())['cells'][arm]
    repos = repos or sorted(cells)
    points = []
    for m in MULTIPLES:
        entries = [cells[r].get(m) for r in repos]
        if not all(entries) or any(e.get('out_of_runs') for es in entries for e in es):
            continue
        recall = mean(mean(e['scores']['anchored']['recall'] for e in es) for es in entries)
        share = mean(mean(e['spend_fraction'] for e in es) for es in entries)
        # A pool's spend_fraction is the share of its budget; MapReduce's is already a multiple of B.
        spent = share if arm.startswith('mapreduce') else float(m) * share
        points.append((spent, recall))
    return points


PANELS = [
    ('16 held-out repos', HERE / 'data/scaling-16/budget_curve.json', None),
    ('8 smallest repos', HERE / 'data/scaling-small8/budget_curve.json', SMALL8),
]
CLAUDE = STRONG[1] if PAPER else STRONG[4]   # the paper's red; on the page, the purple of main.py

fig, axes = canvas(1, 2, width=WIDTH, panel_height=1.9,
                   legend=[('AMR', BLUE), ('AMR+', LIGHT, 'dot'),
                           ('Pools, DeepSeek', GREY), ('Claude Code pool, Haiku 5.5', CLAUDE)],
                   quantity='Mean recall', xlabel='Spend (multiple of one AMR run)')
plotted = {}
for ax, (name, path, repos) in zip(axes.flat, PANELS):
    for arm in SINGLE:
        pts = curve(path, arm, repos)
        ax.plot(*zip(*pts), color=GREY, lw=1.0, alpha=0.85, marker='o', ms=2.2)
        plotted[(name, arm)] = pts
    pts = curve(path, 'cc-haiku-single', repos)
    ax.plot(*zip(*pts), color=CLAUDE, lw=1.2, marker='o', ms=2.6)
    plotted[(name, 'cc')] = pts
    pts = curve(path, 'mapreduce', repos)
    ax.plot(*zip(*pts), color=BLUE, lw=1.6, marker='o', ms=3.6, zorder=4)
    plotted[(name, 'mapreduce')] = pts
    if repos is None:
        fb = curve(path, 'mapreduce-fb', repos)
        ax.plot(*zip(*fb), color=LIGHT, ls='none', marker='o', ms=3.6, zorder=4)
        plotted[(name, 'fb')] = fb
    ax.set_xscale('log', base=2)
    ax.set_xticks([1 / 8, 1 / 4, 1 / 2, 1, 2])
    ax.set_xticklabels(['1/8', '1/4', '1/2', '1', '2'])
    ax.set_xlim(0.075, 2.3)
    ticks = [0.1, 0.2, 0.3, 0.4, 0.5] if repos is None else [0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    ax.set_ylim(ticks[0], ticks[-1] + 0.06)
    y_values(ax, ticks, fmt='{:.1f}')
    room(ax)
    panel_label(ax, name)

for k, v in plotted.items():
    print(k, [(round(x, 3), round(y, 3)) for x, y in v])
save(fig, out('scaling'), flush=True)
