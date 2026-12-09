"""Wave cost projections P1-P6: CapEx and OpEx over time (data/wave/cost_projections/).

Writes outputs/fig_wave_capex_opex.png and .pdf.
"""
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "wave" / "cost_projections"
OUT = ROOT / "outputs"

# same blues as the run-matrix row boxes
COLOURS = ["#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c"]
LABELS = ["P1", "P2", "P3", "P4  CorPower estimate", "P5  Nature paper, min", "P6  Nature paper, max"]
MARKERS = ["o", "s", "^", "D", "v", "P"]


def read(name):
    d = pd.read_csv(SRC / f"{name}.csv", index_col=0).drop(columns="Notes")
    d.columns = d.columns.astype(int)
    return d


capex = read("capex")              # M$/MW
opex = read("opex") * 1e3          # M$/MW-yr -> k$/MW-yr

fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
for ax, d, ylabel, title in ((axes[0], capex, "CapEx (M$/MW)", "(a) Capital cost"),
                             (axes[1], opex, "OpEx (k$/MW-yr)", "(b) Fixed operating cost")):
    for i, (row, vals) in enumerate(d.iterrows()):
        ax.plot(vals.index, vals.values, color=COLOURS[i], marker=MARKERS[i], markersize=7,
                markeredgecolor="#333333", markeredgewidth=0.7, linewidth=2.6, label=LABELS[i])
    # 2050 value labels, spread apart so they don't overlap
    end = d.iloc[:, -1].sort_values()
    gap = 0.045 * d.values.max()
    ys, last = [], -1e9
    for v in end.values:
        last = max(v, last + gap)
        ys.append(last)
    for (row, v), y in zip(end.items(), ys):
        i = list(d.index).index(row)
        ax.annotate(f"{v:.2f}" if d is capex else f"{v:.0f}", (2050, v), xytext=(2051.2, y),
                    va="center", fontsize=9, color=COLOURS[i] if i > 2 else "#555555",
                    fontweight="bold", arrowprops=dict(arrowstyle="-", color="#aaaaaa", lw=0.6))
    ax.set_xticks(list(d.columns))
    ax.set_xlim(2023, 2053.5)
    ax.set_ylim(0, None)
    ax.set_ylabel(ylabel.replace("$", r"\$"))
    ax.set_xlabel("Year")
    ax.set_title(title, loc="left", fontweight="bold")
    ax.grid(color="#e6e6e6")
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for yr in (2045,):
        ax.axvline(yr, color="#bbbbbb", linewidth=0.8, linestyle=":", zorder=0)

axes[0].legend(frameon=False, fontsize=10, title="Wave cost projection", title_fontsize=10)
fig.suptitle("Wave energy cost projections used in the California and Oʻahu runs",
             x=0.01, ha="left", fontweight="bold", fontsize=13)
fig.text(0.01, -0.02,
         "Values given for 2025, 2030, 2040 and 2050; the models use 2030, 2040 and 2045 (dotted line; 2045 interpolated). "
         "CapEx includes the export cable.\nP5 and P6: Nature paper, 2018 dollars, 2025 point is their 2020 cost. "
         "P4: CorPower 2032 estimate, scaled.",
         fontsize=9, color="#555555", va="top")
fig.tight_layout()
OUT.mkdir(exist_ok=True)
for ext in ("png", "pdf"):
    fig.savefig(OUT / f"fig_wave_capex_opex.{ext}", dpi=200, bbox_inches="tight")
print("wrote", OUT / "fig_wave_capex_opex.png")
