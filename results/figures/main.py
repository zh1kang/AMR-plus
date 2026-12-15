"""Mean recall at equal spend, and the difference from MapReduce, on the 16 held-out RealVuln repositories.

Data: ../heldout-equal-spend/equal_spend.json (evals/realvuln/analysis/equal_spend.py). Each arm is at 1x: the
MapReduce run, the MapReduce run with its feedback round (1.06 times the cost), or a pool of single-agent runs whose
summed cost fits the cost of the MapReduce run on each repository, merged into one report (rule `anchored`).
Top: mean recall over the repositories. Bottom: the mean difference of recall from MapReduce, with the 95% interval
of a paired bootstrap over repositories (10,000 resamples).
Output: main.pdf and main.png.

    python3 results/figures/main.py
    python3 results/figures/main.py --paper     # the paper's Times, into paper/
"""
import json
from pathlib import Path

from face import *

apply_face()

ARMS = [('mapreduce', 'AMR'), ('mapreduce-fb', 'AMR+'), ('cc-haiku-single', 'Claude\nCode'),
        ('delm', 'DeLM'), ('pi-single', 'Pi'), ('qwen-single', 'Qwen\nCode'), ('prime-single', 'Prime\nAgent'),
        ('mini-swe-agent', 'mini-swe-\nagent'), ('agent-code-single', 'agent-code\nsingle')]


def tones(arm):
    """(bar colour, point colour) of an arm."""
    if arm.startswith('mapreduce'):
        return MEDIUM[0], BLUE
    if arm == 'cc-haiku-single':
        return MEDIUM[4], STRONG[4]
    return GREY_500, GREY


cells = {arm: json.loads((HERE.parent / 'heldout-equal-spend/equal_spend.json').read_text())['arms'][arm]['at']['1.0']
         for arm, _ in ARMS}
x = list(range(len(ARMS)))

fig, axes = canvas(2, 1, width=WIDTH_TEXT, panel_height=1.5,
                   legend=[('AMR and AMR+', MEDIUM[0], 'box'), ('Pools, DeepSeek V4.1 Flash', GREY_500, 'box'),
                           ('Claude Code pool, Haiku 5.5', MEDIUM[4], 'box')],
                   quantity='Mean recall', gap_rows=0.42, extra=(0, 0, 0.14, 0))
ax = axes.flat[0]
ax.bar(x, [cells[arm]['mean_recall'] for arm, _ in ARMS], width=0.62, color=[tones(arm)[0] for arm, _ in ARMS], zorder=3)
for i, (arm, _) in enumerate(ARMS):
    ax.annotate(f"{cells[arm]['mean_recall']:.3f}", (i, cells[arm]['mean_recall']), xytext=(0, 2.5),
                textcoords='offset points', ha='center', va='bottom', fontsize=TICK_PT, color=INK)
ax.set_ylim(0, 0.66)
y_values(ax, [0, 0.1, 0.2, 0.3, 0.4, 0.5], fmt='{:.1f}')
panel_label(ax, 'At the cost of one AMR run')

ax = axes.flat[1]
ax.axhline(0, color=AXIS, lw=0.8, zorder=2)
for i, (arm, _) in enumerate(ARMS):
    diff = cells[arm].get('recall_difference')
    if diff is None:
        ax.plot([i], [0], ls='none', marker='o', ms=4, color=tones(arm)[1], zorder=4)
        continue
    ax.plot([i, i], [diff['low'], diff['high']], color=tones(arm)[1], lw=1.4, solid_capstyle='butt', zorder=3)
    ax.plot([i], [diff['mean']], ls='none', marker='o', ms=4, color=tones(arm)[1], zorder=4)
ax.set_ylim(-0.2, 0.1)
y_values(ax, [-0.15, -0.10, -0.05, 0, 0.05], fmt=lambda v: '0' if v == 0 else f'{v:+.2f}')
panel_label(ax, 'Difference from AMR, 95% interval')

for ax in axes.flat:
    ax.set_xlim(-0.6, len(ARMS) - 0.4)
    ax.xaxis.grid(False)
    ax.set_xticks(x)
    ax.set_xticklabels([name for _, name in ARMS])
room(axes.flat[1])
axes.flat[0].set_xlim(axes.flat[1].get_xlim())   # one x scale: the lower panel has the wider y values
axes.flat[0].set_xticklabels([])

for arm, name in ARMS:
    d = cells[arm].get('recall_difference')
    print(name.replace('\n', ' '), round(cells[arm]['mean_recall'], 3), d and [round(d[k], 3) for k in ('mean', 'low', 'high')])
save(fig, out('main'), flush=True)
