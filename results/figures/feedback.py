"""Recall of each held-out repository with and without the feedback round.

Data: ../heldout-equal-spend/budget_curve.json (evals/realvuln/analysis/budget_curve.py, rule `anchored`): the
MapReduce run of each repository and the same run with its feedback round. Repositories are in the order of the
recall of the MapReduce run. The feedback round reuses the plan and the Map results of its run, so the pair differs
only by the round.
Output: feedback.pdf and feedback.png.

    python3 results/figures/feedback.py
    python3 results/figures/feedback.py --paper     # the paper's Times, into paper/
"""
import json
from pathlib import Path

from face import *

apply_face()

NAMES = {
    'vc-claude-code-seeded-v2-fintech-lending-fastapi': 'fintech-lending',
    'vc-claude-code-seeded-v2-marketplace-commerce-fastapi': 'marketplace',
    'vc-deepseek-v4-flash-seeded-v3-property-management-fastify-vue': 'property-mgmt',
    'vc-deepseek-v4-pro-kolega-code-seeded-v4-healthcare-clinic-jakartaee-jsf': 'healthcare-clinic',
    'vc-kimi-code-seeded-v3-logistics-dispatch-fastify-vue': 'logistics',
    'realvuln-ofbiz-framework': 'ofbiz',
}

cells = json.loads((HERE.parent / 'heldout-equal-spend/budget_curve.json').read_text())['cells']


def recall(arm, repo):
    (cell,) = cells[arm][repo]['1.0']
    return cell['scores']['anchored']['recall']


repos = sorted(cells['mapreduce'], key=lambda r: recall('mapreduce', r))
base = [recall('mapreduce', r) for r in repos]
fed = [recall('mapreduce-fb', r) for r in repos]
x = list(range(len(repos)))

fig, axes = canvas(1, 1, width=WIDTH_TEXT, panel_height=1.9,
                   legend=[('AMR', GREY, 'dot'), ('AMR+', BLUE, 'dot')],
                   quantity='Recall', extra=(0, 0, 0.68, 0))
ax = axes.flat[0]
for i, (b, f) in enumerate(zip(base, fed)):
    ax.plot([i, i], [b, f], color=BLUE if f >= b else GREY, lw=1.4, solid_capstyle='butt', zorder=3)
ax.plot(x, base, ls='none', marker='o', ms=3.6, color=GREY, zorder=4)
ax.plot(x, fed, ls='none', marker='o', ms=3.6, color=BLUE, zorder=5)
ax.set_ylim(0, 0.98)
y_values(ax, [0, 0.2, 0.4, 0.6, 0.8], fmt='{:.1f}')
ax.set_xlim(-0.6, len(repos) - 0.4)
ax.xaxis.grid(False)
ax.set_xticks(x)
ax.set_xticklabels([NAMES.get(r, r.removeprefix('realvuln-')) for r in repos], rotation=45, ha='right',
                   rotation_mode='anchor')
room(ax)
panel_label(ax, '16 held-out repos')

won = sum(f > b + 1e-12 for b, f in zip(base, fed))
lost = sum(f < b - 1e-12 for b, f in zip(base, fed))
print('won', won, 'tied', len(repos) - won - lost, 'lost', lost, 'mean gain', round(sum(fed) / 16 - sum(base) / 16, 4))
save(fig, out('feedback'), flush=True)
