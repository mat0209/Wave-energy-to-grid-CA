from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
import numpy as np

W, H = 1690, 1390
fig = plt.figure(figsize=(W / 100, H / 100))
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.axis("off")

EDGE = "#444444"
LINE = "#444444"
from matplotlib.colors import LinearSegmentedColormap
cmap = LinearSegmentedColormap.from_list("GreensT", plt.get_cmap("Greens")(np.linspace(0.0, 0.94, 256)))
norm = Normalize(0, 60)


def box(x0, y0, x1, y1, fc, ec=EDGE, lw=1.6, r=6):
    ax.add_patch(FancyBboxPatch((x0, y0), x1 - x0, y1 - y0,
                                boxstyle=f"round,pad=0,rounding_size={r}",
                                fc=fc, ec=ec, lw=lw, zorder=2))


def line(xs, ys):
    ax.plot(xs, ys, color=LINE, lw=1.6, zorder=1, solid_capstyle="butt")


def arrow(x0, y0, x1, y1):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0), zorder=1,
                arrowprops=dict(arrowstyle="-|>,head_length=0.7,head_width=0.35",
                                color=LINE, lw=1.6, shrinkA=0, shrinkB=0))


def txt(x, y, s, size, weight="normal", color="black", **kw):
    ax.text(x, y, s, fontsize=size, fontweight=weight, color=color,
            ha="center", va="center", zorder=3, **kw)


# ---- Header tree -----------------------------------------------------------
box(614, 32, 1628, 100, "white")
txt(1121, 65, "Wave energy pathway runs, 2030 → 2040 → 2045 (myopic)", 20.3, "bold")

line([1121, 1121], [100, 128]); line([865, 1378], [128, 128])
arrow(865, 128, 865, 177); arrow(1378, 128, 1378, 177)

box(617, 178, 1112, 257, "#d94801")
txt(865, 217, "California 25-node", 21, "bold", "white")
box(1130, 178, 1625, 257, "#6a51a3")
txt(1378, 217, "Oʻahu single bus", 21, "bold", "white")

cols = [750, 978, 1264, 1491]
CW = 194
for parent, (a, b) in [(865, (cols[0], cols[1])), (1378, (cols[2], cols[3]))]:
    line([parent, parent], [257, 320]); line([a, b], [320, 320])
    arrow(a, 320, a, 347); arrow(b, 320, b, 347)

scen = [("Base\nno clean target", "#efefef"),
        ("California RPS\nclean targets", "#fee88b"),
        ("Least cost\nno clean target", "#efefef"),
        ("Hawaiʻi RPS\nclean targets", "#fee88b")]
for cx, (label, fc) in zip(cols, scen):
    box(cx - CW / 2, 349, cx + CW / 2, 439, fc)
    txt(cx, 394, label, 16, linespacing=1.2)

# ---- Rows ------------------------------------------------------------------
row_top = [486, 598, 710, 822, 934, 1046, 1158]
RH = 94
refs = ["$25.4B/yr", "$33.0B/yr", "$774M/yr", "$1,202M/yr"]

data = {  # typed in from outputs/pathway_lv1.25_halfcap_max3.8/pathways_careful2045.csv and oahu/results/oahu/pathways.csv
    # (saving %, GW) per column: CA base, CA SB100, Oahu LC, Oahu RPS
    "P1": [(2.6, "19.4"), (12.4, "22.5"), (14.8, "1.24"), (44.9, "1.34")],
    "P2": [(0.0, "0.4"), (8.7, "21.5"), (13.6, "0.80"), (42.1, "1.14")],
    "P3": [(0.0, "0.0"), (5.1, "16.6"), (11.5, "0.66"), (39.4, "0.99")],
    "P4": [(3.7, "22.5"), (17.0, "26.2"), (32.4, "1.52"), (56.5, "1.52")],
    "P5": [(4.6, "22.5"), (16.5, "26.3"), (32.8, "1.56"), (56.7, "1.56")],
    "P6": [(0.2, "3.9"), (10.8, "22.5"), (26.2, "1.26"), (52.3, "1.36")],
}
p_colors = ["#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c"]
p_text = ["black", "black", "black", "black", "white", "white"]

# Left label + tree
box(30, 500, 149, 1240, "white")
txt(89, 870, "Wave\nenergy\nin the\nmodel", 19, linespacing=1.25)
line([149, 289], [870, 870])
centers = [t + RH / 2 for t in row_top]
line([289, 289], [centers[0], centers[-1]])
for c in centers:
    arrow(289, c, 401, c)

# Reference row
t = row_top[0]
box(403, t + 2, 607, t + 92, "white")
txt(505, t + 47, "No wave\n(reference)", 15.5, linespacing=1.2)
for cx, ref in zip(cols, refs):
    box(cx - CW / 2, t, cx + CW / 2, t + 95, "#e8e8e8")
    txt(cx, t + 23, "reference", 15, color="#555555")
    txt(cx, t + 70, ref, 16.5, "bold")

# P rows
for i, (name, vals) in enumerate(data.items()):
    t = row_top[i + 1]
    box(403, t + 2, 607, t + 92, p_colors[i])
    txt(505, t + 47, name, 16.5, "bold", p_text[i])
    for cx, (pct, gw) in zip(cols, vals):
        fc = cmap(norm(pct))
        tc = "white" if pct > 35 else "black"
        box(cx - CW / 2, t, cx + CW / 2, t + RH, fc)
        txt(cx, t + 23, f"{pct:.1f}%", 18.5, "bold", tc)
        txt(cx, t + 70, f"{gw} GW", 16, color=tc)

# ---- Colorbar --------------------------------------------------------------
x0, x1, y0, y1 = 653, 1589, 1287, 1312
grad = np.linspace(0, 1, 512)[None, :]
ax.imshow(grad, cmap=cmap, extent=(x0, x1, y1, y0), aspect="auto", zorder=1)
ax.add_patch(plt.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec="black", lw=1.0, zorder=2))
for v in range(0, 61, 10):
    x = x0 + (x1 - x0) * v / 60
    ax.plot([x, x], [y1, y1 + 6], color="black", lw=1.0)
    txt(x, y1 + 21, str(v), 15.5)
txt((x0 + x1) / 2, 1361, "2045 system cost saving vs. the no-wave run of the same model and policy (%)", 16.3)

for ext, kw in [("png", dict(dpi=600)), ("pdf", {}), ("svg", {})]:
    fig.savefig(Path(__file__).resolve().parent / f"wave_pathway_figure.{ext}", facecolor="white", **kw)
