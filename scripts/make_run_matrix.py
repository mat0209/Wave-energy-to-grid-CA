"""Diagram of how the California 25-node and Oʻahu pathway runs are organized.

Columns: model x policy.  Rows: wave cost projection.  Each cell shows the 2045 system
cost saving against the no-wave run of the same model and policy (coloured on one % scale)
and the wave capacity in service in 2045.
Writes outputs/fig_run_matrix.png and .pdf.
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import cm, colors
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
CA_CSV = OUT / "pathway_lv1.25_halfcap_max3.8" / "pathways_careful2045.csv"
OAHU_CSV = Path.home() / "Documents/oahu-wave/oahu/results/oahu/pathways.csv"
WAVES = ["none", "P1", "P2", "P3", "P4", "P5", "P6"]
BLUES = ["#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c"]
INK, GREY = "#222222", "#6b6b6b"      # also used by make_wave_savings_dumbbell.py


def results():
    """[column][row] -> (2045 system cost, wave GW); columns CA base, CA SB 100, Oʻahu least cost, Oʻahu RPS."""
    ca = pd.read_csv(CA_CSV).query("year == 2045").set_index(["policy", "wave"])
    oa = pd.read_csv(OAHU_CSV).query("year == 2045").set_index(["policy", "wave"])
    cols = []
    for pol in ("base", "sb100"):
        cols.append([(ca.loc[(pol, w), "system cost G$"], ca.loc[(pol, w), "wave GW"]) for w in WAVES])
    for pol in ("least_cost", "rps"):
        cols.append([(oa.loc[(pol, w), "system_cost_musd"], (oa.loc[(pol, w), "wave_mw"] or 0) / 1e3)
                     for w in WAVES])
    return cols


def capex_2045():
    c = pd.read_csv(ROOT / "data" / "wave" / "wave_costs.csv").pivot(index="year", columns="scenario",
                                                                       values="capex_musd_per_mw")
    return {s: float(np.interp(2045, c.index, c[s])) for s in c.columns}


SETS = [  # (title, header colour, policies)
    ("California 25-node", "#d94801",
     [("Base\nno clean target", "#f0f0f0"), ("SB 100\nclean targets", "#ffe98a")]),
    ("Oʻahu single bus", "#6a51a3",
     [("Least cost\nno clean target", "#f0f0f0"), ("Hawaiʻi RPS\nclean targets", "#ffe98a")]),
]
ROWS = [("No wave\n(reference)", "#ffffff")] + [(f"P{i + 1}", c) for i, c in enumerate(BLUES)]


def draw():
    fig, ax = plt.subplots(figsize=(14.5, 14.3))
    ax.set_xlim(0, 14.5)
    ax.axis("off")
    ax.set_aspect("equal")

    def box(x, y, w, h, text, fc="white", fs=12, color="black", weight="normal"):
        ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.08",
                                    fc=fc, ec="#444444", lw=1.2))
        ax.text(x, y, text, ha="center", va="center", fontsize=fs, color=color, weight=weight, linespacing=1.25)

    def arrow(x0, y0, x1, y1):
        ax.annotate("", (x1, y1), (x0, y0), arrowprops=dict(arrowstyle="-|>", color="#444444", lw=1.2,
                                                            mutation_scale=16, shrinkA=0, shrinkB=0))

    def line(xs, ys):
        ax.plot(xs, ys, color="#444444", lw=1.2, solid_capstyle="butt")

    col_x = [6.45, 8.45, 10.95, 12.95]          # four run columns
    row_y = [6.85 - 0.98 * i for i in range(7)]  # seven rows

    # ---- top tree: model -> run sets -> policies ----
    top_cx = (col_x[0] + col_x[-1]) / 2
    box(top_cx, 10.95, col_x[-1] - col_x[0] + 2.4, 0.6,
        "Wave energy pathway runs, 2030 → 2040 → 2045 (myopic)", fs=13.5, weight="bold")
    line([top_cx, top_cx], [10.65, 10.4])
    set_x = [(col_x[2 * i] + col_x[2 * i + 1]) / 2 for i in range(2)]
    line([set_x[0], set_x[-1]], [10.4, 10.4])
    for i, (title, fc, policies) in enumerate(SETS):
        arrow(set_x[i], 10.4, set_x[i], 9.97)
        box(set_x[i], 9.62, 4.35, 0.7, title, fc=fc, fs=14, color="white", weight="bold")
        line([set_x[i], set_x[i]], [9.27, 8.72])
        line([col_x[2 * i], col_x[2 * i + 1]], [8.72, 8.72])
        for j, (pol, pfc) in enumerate(policies):
            x = col_x[2 * i + j]
            arrow(x, 8.72, x, 8.48)
            box(x, 8.07, 1.7, 0.8, pol, fc=pfc, fs=11)

    # ---- left tree: wave in the model -> no wave / projections ----
    box(0.65, 3.9, 1.05, 6.5, "Wave\nenergy\nin the\nmodel", fs=13)
    row_label_x = 4.3
    for k, (lab, fc) in enumerate(ROWS):
        tc = "white" if k >= 5 else "black"
        box(row_label_x, row_y[k], 1.8, 0.8, lab, fc=fc, fs=12 if k else 10.5, color=tc,
            weight="bold" if k else "normal")
    line([1.175, 2.4], [3.9, 3.9])
    line([2.4, 2.4], [row_y[0], row_y[-1]])
    for k in range(7):
        arrow(2.4, row_y[k], row_label_x - 0.9, row_y[k])

    # ---- result tiles: 2045 system cost saving against the no-wave run of the same column ----
    base = plt.get_cmap("Greens")
    cmap = colors.LinearSegmentedColormap.from_list("g", base(np.linspace(0.04, 0.92, 256)))
    wave_fmt = [lambda v: f"{v:.1f} GW", lambda v: f"{v:.2f} GW"]            # California, Oʻahu
    money = [lambda v: f"${v:.1f}B/yr", lambda v: f"${v:,.0f}M/yr"]

    cols = results()
    pct = [[100 * (col[0][0] - cost) / col[0][0] for cost, _ in col[1:]] for col in cols]
    norm = colors.Normalize(0, 5 * -(-max(map(max, pct)) // 5))   # 0 to the next multiple of 5 %
    TW, TH = 1.7, 0.42
    for c, col in enumerate(cols):
        for k, (cost, wave) in enumerate(col):
            x, y = col_x[c], row_y[k]
            if k == 0:
                ax.add_patch(FancyBboxPatch((x - TW / 2, y - TH), TW, 2 * TH, boxstyle="square,pad=0",
                                            fc="#e6e6e6", ec="none"))
                ax.text(x, y + TH / 2, "reference", ha="center", va="center", fontsize=10.5, color="#444444")
                ax.text(x, y - TH / 2, money[c // 2](cost), ha="center", va="center", fontsize=11.5, weight="bold")
            else:
                v = pct[c][k - 1]
                ax.add_patch(FancyBboxPatch((x - TW / 2, y - TH), TW, 2 * TH, boxstyle="square,pad=0",
                                            fc=cmap(norm(max(v, 0))), ec="none"))
                tc = "white" if norm(v) > 0.55 else "black"
                ax.text(x, y + TH / 2, f"{v:.1f}%", ha="center", va="center", fontsize=13, weight="bold", color=tc)
                ax.text(x, y - TH / 2, wave_fmt[c // 2](wave), ha="center", va="center", fontsize=11, color=tc)
            ax.add_patch(FancyBboxPatch((x - TW / 2, y - TH), TW, 2 * TH, boxstyle="round,pad=0,rounding_size=0.06",
                                        fc="none", ec="#333333", lw=1.2))

    x0 = col_x[0] - TW / 2
    cax = ax.inset_axes([x0, 0.05, col_x[-1] + TW / 2 - x0, 0.2], transform=ax.transData)
    cb = plt.colorbar(cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax, orientation="horizontal")
    cb.ax.tick_params(labelsize=10)
    cb.set_label("2045 system cost saving vs. the no-wave run of the same model and policy (%)", fontsize=11, labelpad=3)

    ax.text(1.0, -1.1,
            "Myopic: each year is optimized on its own, starting from the fleet built in earlier years, with no knowledge of later years.\n"
            "Saving = (no-wave cost − cost) / no-wave cost, using 2045 annualized capital + operating cost of the whole system\n"
            "  (California includes the existing grid). The no-wave row shows the reference cost each column is compared with.\n"
            "California: SB 100 = 60% renewable (2030), 95% clean annual (2040), 95% clean hourly (2045); every run has the AB 32 CO₂ cap,\n"
            "  15% reserve margin and CAISO interface limits; other costs from NREL ATB 2024 Moderate.\n"
            "Oʻahu: RPS = 40% (2030), 70% (2040), 95% clean hourly (2045); 30% energy reserve margin.\n"
            "Wave CapEx 2030 → 2050 (M$/MW, export cable included): P1 5.64 → 1.46, P2 7.31 → 2.09, P3 8.36 → 2.72,\n"
            "  P4 3.10 → 1.01 (CorPower estimate), P5 2.94 → 0.68 (Nature paper, min), P6 3.17 → 1.80 (Nature paper, max).\n"
            "Both: 7% discount rate, 20-year wave life. California: 9 wave sites, transmission up to +25%, sites ≤ min(½ upper bound, 3.8 GW).\n"
            "  Oʻahu: 6 wave sites, single bus (no grid network), sites ≤ 3.8 GW.",
            va="top", fontsize=9.5, color="#555555", linespacing=1.4)
    ax.set_ylim(-3.2, 11.4)

    OUT.mkdir(exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"fig_run_matrix.{ext}", dpi=200, bbox_inches="tight")
    print("wrote", OUT / "fig_run_matrix.png")


if __name__ == "__main__":
    draw()
