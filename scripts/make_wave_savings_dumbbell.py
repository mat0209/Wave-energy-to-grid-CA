"""Dumbbell chart of the 28 runs: 2045 system cost saving from wave, without vs. with a clean-energy target,
for each wave cost projection (sorted by 2045 CapEx), California and Oʻahu side by side.
Uses the same results as make_run_matrix.py.  Writes outputs/fig_wave_savings_dumbbell.png and .pdf.
"""
import matplotlib.pyplot as plt
import numpy as np

from make_run_matrix import BLUES, GREY, INK, OUT, WAVES, capex_2045, results

cols = results()
cap = capex_2045()
proj = sorted(WAVES[1:], key=cap.get)                  # cheapest wave first (top)
save = lambda col, w: 100 * (col[0][0] - col[WAVES.index(w)][0]) / col[0][0]
gw = lambda col, w: col[WAVES.index(w)][1]
NOTARGET, TARGET = "#9a9a9a", "#e0a100"

fig, axes = plt.subplots(1, 2, figsize=(12, 5.6), sharey=True, gridspec_kw=dict(wspace=0.08))
panels = [("California  ·  25 nodes", "#d94801", cols[0], cols[1], "SB 100", 22, "{:.1f} GW"),
          ("Oʻahu  ·  single bus", "#6a51a3", cols[2], cols[3], "Hawaiʻi RPS", 66, "{:.2f} GW")]
y = np.arange(len(proj))[::-1]
for ax, (name, hue, lo, hi, pol, xmax, gfmt) in zip(axes, panels):
    for yi, w in zip(y, proj):
        a, b = save(lo, w), save(hi, w)
        ax.plot([a, b], [yi, yi], color="#d6d6d6", lw=5, solid_capstyle="round", zorder=1)
        ax.scatter(a, yi, s=110, color=NOTARGET, zorder=3, edgecolor="white", linewidth=1)
        ax.scatter(b, yi, s=150, color=TARGET, zorder=3, edgecolor="white", linewidth=1)
        ax.text(a - 0.012 * xmax, yi, f"{a:.1f}%", ha="right", va="center", fontsize=9.5, color=GREY)
        ax.text(b + 0.02 * xmax, yi + 0.1, f"{b:.1f}%", ha="left", va="center", fontsize=11, weight="bold", color=INK)
        ax.text(b + 0.02 * xmax, yi - 0.2, gfmt.format(gw(hi, w)) + " built", ha="left", va="center",
                fontsize=8.5, color=GREY)
    ax.set_xlim(-0.12 * xmax, xmax)
    ax.set_xticks(np.arange(0, xmax + 1, 5 if xmax < 30 else 10))
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.grid(axis="x", color="#ececec")
    ax.set_axisbelow(True)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", colors=GREY, labelsize=9.5)
    ax.set_title(name, loc="left", fontsize=13, weight="bold", color=hue, pad=22)
    ax.text(0, 1.015, f"●", transform=ax.transAxes, color=NOTARGET, fontsize=11, va="bottom")
    ax.text(0.03, 1.015, "No target", transform=ax.transAxes, color=GREY, fontsize=10, va="bottom")
    ax.text(0.2, 1.015, "●", transform=ax.transAxes, color=TARGET, fontsize=13, va="bottom")
    ax.text(0.235, 1.015, pol, transform=ax.transAxes, color=GREY, fontsize=10, va="bottom")
    ax.set_xlabel("2045 system cost saving vs. no wave", color=GREY, fontsize=10)

axes[0].set_yticks(y, [""] * len(proj))
for yi, w in zip(y, proj):
    axes[0].add_patch(plt.Rectangle((-0.205, yi - 0.17), 0.028, 0.34, transform=axes[0].get_yaxis_transform(),
                                    fc=BLUES[WAVES.index(w) - 1], ec="none", clip_on=False))
    axes[0].text(-0.16, yi + 0.12, w, transform=axes[0].get_yaxis_transform(), ha="left", va="center",
                 fontsize=12, weight="bold", color=INK)
    axes[0].text(-0.16, yi - 0.2, f"${cap[w]:.2f}M/MW", transform=axes[0].get_yaxis_transform(), ha="left",
                 va="center", fontsize=8.5, color=GREY)
axes[0].text(-0.205, len(proj) - 0.35, "Wave projection,\n2045 CapEx", transform=axes[0].get_yaxis_transform(),
             fontsize=8.5, color=GREY, va="bottom", linespacing=1.2)
axes[0].set_ylim(-0.6, len(proj) - 0.4)

fig.text(0.035, 1.07, "A clean-energy target is what makes wave pay off", fontsize=17, weight="bold", color=INK)
fig.text(0.035, 1.005, "Cost saving from adding wave, by cost projection (cheapest at top). The jump from grey to gold is "
         "the extra value a clean target gives wave.\nOʻahu saves three to five times the share California does, because wave there "
         "displaces imported oil and biodiesel.", fontsize=10.5, color=GREY, linespacing=1.35)
fig.text(0.035, -0.06, "Saving = (no-wave cost − cost) / no-wave cost, 2045 annualized capital + operating cost. Note the "
         "different x scales. Wave sites capped at min(½ upper bound, 3.8 GW);\nCalifornia transmission up to +25%. "
         "SB 100: 95% clean hourly in 2045. Hawaiʻi RPS: 95% clean hourly in 2045.", fontsize=8, color=GREY,
         linespacing=1.4, va="top")
for ext in ("png", "pdf"):
    fig.savefig(OUT / f"fig_wave_savings_dumbbell.{ext}", dpi=220, bbox_inches="tight", facecolor="white")
print("wrote", OUT / "fig_wave_savings_dumbbell.png")
