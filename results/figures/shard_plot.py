"""Recall of one MapReduce run against the share of its Map shards included, on the 16 held-out repositories.

Data: data/shard_curve.json (shard_curve.py). Random order is the mean of 50 random shard orders; queue order is the
run's own order. The ring is the mean recall of the final reports after Reduce, from the `mapreduce` rows of
heldout-equal-spend/runs.jsonl.
Output: shards.pdf and shards.png.

    python3 results/figures/shard_plot.py
    python3 results/figures/shard_plot.py --paper     # the paper's Times, into paper/
"""
import json
from pathlib import Path
from statistics import mean

from face import *

apply_face()

data = json.loads((HERE / 'data/shard_curve.json').read_text())
x = [100 * p for p in data['points']]
repos = data['repos']
runs = [json.loads(line) for line in (HERE.parent / 'heldout-equal-spend/runs.jsonl').read_text().splitlines()]
final = mean(r['recall'] for r in runs if r['work'] == 'amr' and r['arm'] == 'mapreduce')

fig, axes = canvas(1, 2, width=WIDTH, panel_height=1.9,
                   legend=[('Random shard order', BLUE), ('Queue order', LIGHT), ('After Reduce', BLUE, 'ring')],
                   quantity='Recall', xlabel="Share of the run's shards (%)")
ax = axes.flat[0]
ax.plot(x, [mean(r['random'][j] for r in repos.values()) for j in range(len(x))], color=BLUE, lw=1.6, zorder=3)
ax.plot(x, [mean(r['queue'][j] for r in repos.values()) for j in range(len(x))], color=LIGHT, lw=1.4, zorder=2)
ax.plot([100], [final], ls='none', marker='o', ms=4.5, mfc='white', mec=BLUE, mew=1.3, zorder=4)
ax.set_xlim(0, 100)
ax.set_ylim(0, 0.56)
y_values(ax, [0, 0.1, 0.2, 0.3, 0.4, 0.5], fmt='{:.1f}')
ax.set_xticks([0, 25, 50, 75, 100])
room(ax)
panel_label(ax, 'Mean of 16 repos')

ax = axes.flat[1]
for r in repos.values():
    ax.plot(x, r['random'], color=BLUE, lw=0.9, alpha=0.45)
    ax.plot([100], [r['random'][-1]], ls='none', marker='o', ms=2.6, color=BLUE)
ax.set_xlim(0, 100)
ax.set_ylim(0, 0.95)
y_values(ax, [0, 0.2, 0.4, 0.6, 0.8], fmt='{:.1f}')
ax.set_xticks([0, 25, 50, 75, 100])
room(ax)
panel_label(ax, 'Each repo, random order')

print('after Reduce', round(final, 4))
save(fig, out('shards'), flush=True)
