"""Where a chart will be read: a page on GitHub (the default, a sans face) or the paper (`--paper`, Times).

    from face import *
    apply_face()
    ...
    save(fig, out('name'))      # name.pdf and name.png, or paper/name.pdf and paper/name.png with --paper
"""
import sys
from pathlib import Path

import matplotlib.pyplot as plt

from style import *  # noqa: F401,F403
from style import WIDTH_1COL, WIDTH_TEXT, apply_style

HERE = Path(__file__).resolve().parent
PAPER = '--paper' in sys.argv
WIDTH = WIDTH_1COL if PAPER else WIDTH_TEXT   # a page on GitHub scales the chart to its own width


def apply_face():
    apply_style()
    if not PAPER:
        plt.rcParams.update({'font.family': 'sans-serif',
                             'font.sans-serif': ['Helvetica Neue', 'Helvetica', 'Arial', 'DejaVu Sans']})


def out(name):
    """The output path of a chart, without its extension."""
    if not PAPER:
        return HERE / name
    (HERE / 'paper').mkdir(exist_ok=True)
    return HERE / 'paper' / name
