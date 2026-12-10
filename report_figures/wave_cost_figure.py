"""Wave cost projections P1-P6: (a) CapEx and (b) fixed OpEx, 2025-2050.

Reads data/wave/cost_projections/{capex,opex}.csv and writes wave_cost_figure.{png,pdf,svg} next to this script.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "data" / "wave" / "cost_projections"


def load(name, scale=1.0):
    df = pd.read_csv(SRC / f"{name}.csv", index_col=0).drop(columns="Notes", errors="ignore")
    years = [int(y) for y in df.columns]
    rows = df.astype(float) * scale
    return years, [rows.iloc[i].tolist() for i in range(6)]


years, capex = load("capex")
_, opex = load("opex", 1000.0)  # M$/MW-yr -> k$/MW-yr

labels = ["P1  Baca et al.", "P2  Baca et al.", "P3  Baca et al.", "P4  CorPower",
          "P5  Gonzalez et al.", "P6  Gonzalez et al."]
colors = ["#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c"]
markers = ["o", "s", "^", "D", "v", "P"]
label_colors = ["#555555"] * 3 + colors[3:]

plt.rcParams.update({"font.size": 9, "axes.titlesize": 11})
fig, axes = plt.subplots(1, 2, figsize=(10, 3.7))


def end_labels(ax, vals, fmt, gap):
    """Value labels to the right of 2050, spread apart with leader lines."""
    order = sorted(range(6), key=lambda i: vals[i])
    pos = {}
    last = -1e9
    for i in order:
        y = max(vals[i] - gap * 0.4, last + gap)
        pos[i] = y
        last = y
    # recentre so the stack sits around the data
    shift = (sum(vals) - sum(pos.values())) / 6
    shift = max(shift, -min(pos.values()) + gap * 0.3)
    for i in range(6):
        y = pos[i] + shift
        ax.plot([2050.4, 2051.0], [vals[i], y], color="#bbbbbb", lw=0.7, zorder=1)
        ax.text(2051.3, y, fmt(vals[i]), va="center", ha="left", fontsize=8.5,
                fontweight="bold", color=label_colors[i])


def panel(ax, data, title, ylabel, ylim, yticks, fmt, gap, legend=False):
    for i in range(6):
        ax.plot(years, data[i], color=colors[i], lw=2.2, marker=markers[i],
                markersize=7 if markers[i] != "P" else 8,
                markerfacecolor=colors[i], markeredgecolor="#333333",
                markeredgewidth=0.8, label=labels[i], zorder=3 + i)
    ax.axvline(2045, color="#bbbbbb", ls=":", lw=0.9, zorder=0)
    ax.set_xlim(2022, 2054.5)
    ax.set_xticks(years)
    ax.set_ylim(*ylim)
    ax.set_yticks(yticks)
    ax.grid(True, color="#e6e6e6", lw=0.7, zorder=0)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_xlabel("Year")
    ax.set_ylabel(ylabel)
    ax.set_title(title, loc="left", fontweight="bold")
    end_labels(ax, [d[-1] for d in data], fmt, gap)
    if legend:
        ax.legend(title="Wave cost projection", frameon=False, loc="upper right",
                  bbox_to_anchor=(0.93, 1.0), fontsize=9, title_fontsize=9,
                  handlelength=3.2)


panel(axes[0], capex, "(a) Capital cost", "CapEx (M$/MW)", (0, 12.7),
      range(0, 13, 2), lambda v: f"{v:.2f}", 0.6, legend=True)
panel(axes[1], opex, "(b) Fixed operating cost", "OpEx (k$/MW-yr)", (0, 111),
      range(0, 101, 20), lambda v: f"{v:.2f}", 5.2)

fig.tight_layout(w_pad=3)
for ext, kw in [("png", dict(dpi=300)), ("pdf", {}), ("svg", {})]:
    fig.savefig(HERE / f"wave_cost_figure.{ext}", facecolor="white", **kw)
