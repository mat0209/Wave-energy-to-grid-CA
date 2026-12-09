"""O'ahu version of the California fig_pathway_cost_wave.png: system cost and wave in service per pathway year,
for every wave cost projection, least-cost vs RPS (40% 2030, 70% 2040, 95% hourly clean 2045).

Usage: python make_pathway_cost_wave.py   (reads results/oahu/pathways.csv)
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

RES = Path(__file__).parent / "results" / "oahu"
CASES = ["none", "P1", "P2", "P3", "P4", "P5", "P6"]
LABELS = ["No wave", "P1", "P2", "P3", "P4\nCorPower", "P5\nNature min", "P6\nNature max"]
TITLES = {"least_cost": "No clean-energy target (least cost)",
          "rps": "RPS (40% 2030, 70% 2040, 95% hourly clean 2045)"}
YEARS = [(2030, "#c9d6ea", "#f3c7f3"), (2040, "#7fa3d6", "#e070e0"), (2045, "#2a5caa", "#b000b0")]

t = pd.read_csv(RES / "pathways.csv")
fig, ax = plt.subplots(2, 2, figsize=(13, 8), sharex=True)
x, w = np.arange(len(CASES)), 0.27
for j, pol in enumerate(["least_cost", "rps"]):
    d = t[t.policy == pol]
    for k, (yr, c_cost, c_wave) in enumerate(YEARS):
        dd = d[d.year == yr].set_index("wave").reindex(CASES)
        ax[0, j].bar(x + (k - 1) * w, dd.system_cost_musd, w, color=c_cost, label=str(yr))
        ax[1, j].bar(x + (k - 1) * w, dd.wave_mw.fillna(0), w, color=c_wave, label=str(yr))
    ax[0, j].set_title(TITLES[pol], loc="left", fontweight="bold", fontsize=10)
    ax[0, j].set_ylabel("System cost ($M/yr)")
    ax[1, j].set_ylabel("Wave in service (MW)")
    ax[1, j].set_xticks(x, LABELS, fontsize=9)
    for a in ax[:, j]:
        a.spines[["top", "right"]].set_visible(False)
        a.grid(axis="y", alpha=0.3)
ymax_c = 1.1 * t.system_cost_musd.max()
ymax_w = 1.1 * t.wave_mw.max()
for j in range(2):
    ax[0, j].set_ylim(0, ymax_c)
    ax[1, j].set_ylim(0, ymax_w)
ax[0, 0].legend(frameon=False, ncol=3)
ax[1, 0].legend(frameon=False, ncol=3)
fig.suptitle("O'ahu pathway 2030→2040→2045: system cost and wave built by wave cost projection",
             fontweight="bold", x=0.01, ha="left")
fig.tight_layout()
fig.savefig(RES / "fig_pathway_cost_wave.png", dpi=150)
print(RES / "fig_pathway_cost_wave.png")
