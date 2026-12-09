"""California wave LCOE over time for P1-P6, with the break-even LCOE revealed by the P2 runs (dashed).

LCOE ($/MWh delivered) = (annuity(7%, 20 yr) x CapEx + OpEx) / (CF x 8760 h x cable efficiency 0.98)

Break-even ("revealed") threshold: in an optimal run, a wave site that is built only partway (more than 1 kW,
less than 99% of its cap) sits exactly at break-even, so its LCOE that year equals the system value of wave there.
If no site is partly built, the year only gives a bound: below the cheapest unbuilt site's LCOE.
Run set: pathway_lv1.25_halfcap_max3.8, wave P2.  Writes <run set>/fig_wave_lcoe_threshold.png/.pdf + .csv
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "outputs" / "pathway_lv1.25_halfcap_max3.8"
COSTS = ROOT / "data" / "wave" / "wave_costs.csv"
R, LIFE, CABLE_EFF, H = 0.07, 20, 0.98, 8760
YEARS = [2030, 2040, 2045]
SITES = ["San Diego", "Channel Islands", "Santa Barbara", "Morro-Diablo", "Big Sur", "Monterey",
         "San Francisco", "Mendocino", "Humboldt"]
COLOURS = ["#c6dbef", "#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08519c"]
LABELS = {"P1": "P1", "P2": "P2", "P3": "P3", "P4": "P4 CorPower", "P5": "P5 Nature min", "P6": "P6 Nature max"}
POLICY = {"sb100": ("SB 100 break-even", "#d94801"), "base": ("No-target break-even", "#555555")}

ann = R / (1 - (1 + R) ** -LIFE)
costs = pd.read_csv(COSTS).pivot(index="year", columns="scenario")


def annual_cost(scen, year):
    """$ per MW-yr, CapEx/OpEx interpolated between the table years."""
    cap = np.interp(year, costs.index, costs["capex_musd_per_mw"][scen]) * 1e6
    opx = np.interp(year, costs.index, costs["opex_musd_per_mw_yr"][scen]) * 1e6
    return ann * cap + opx


def lcoe(scen, year, cf):
    return annual_cost(scen, year) / (cf * H * CABLE_EFF)


# capacity factor per site, from the 2045 wave generators' p_max_pu (same profile every year)
net = DIR / "25bus_sb100_2030-2045_wave-P2_careful2045" / "network.nc"
ds = xr.open_dataset(net)
pm = ds["generators_t_p_max_pu"]
dim = [d for d in pm.dims if d.endswith("_i")][0]
CF = {s: float(pm.sel({dim: f"{s} wave 2045"}).mean()) for s in SITES}
cf_mean = float(np.mean(list(CF.values())))
caps = {s: min(0.5 * ub, 3800.0) for s, ub in
        pd.read_csv(ROOT / "data" / "wave" / "site_capacity_bounds.csv", index_col=0)
        ["Capacity Upper Bound (MW)"].items()}

# revealed break-even from the P2 runs
allruns = pd.read_csv(DIR / "pathways_careful2045.csv").query("wave != 'none'").set_index(["policy", "wave", "year"])
summ = allruns.xs("P2", level="wave")
rows = []
for pol in POLICY:
    for y in YEARS:
        mw = {s: summ.loc[(pol, y), f"wave MW {s}"] for s in SITES}
        partial = [s for s in SITES if 1.0 < mw[s] < 0.99 * caps[s]]
        full = [s for s in SITES if mw[s] >= 0.99 * caps[s]]
        empty = [s for s in SITES if mw[s] <= 1.0]
        if partial:                               # exact: a partly built site is at break-even
            vals = [lcoe("P2", y, CF[s]) for s in partial]
            rows.append(dict(policy=pol, year=y, kind="exact", value=float(np.mean(vals)), sites=", ".join(partial)))
        elif full and empty:                      # bracketed: between the dearest full site and cheapest empty one
            lo = max(lcoe("P2", y, CF[s]) for s in full)
            hi = min(lcoe("P2", y, CF[s]) for s in empty)
            rows.append(dict(policy=pol, year=y, kind="exact", value=(lo + hi) / 2,
                             sites=f"between {max(full, key=lambda s: lcoe('P2', y, CF[s]))} (full, ${lo:.0f}) and "
                                   f"{min(empty, key=lambda s: lcoe('P2', y, CF[s]))} (empty, ${hi:.0f})"))
        else:                                     # nothing built: only an upper bound
            built_any = (allruns.xs((pol, y), level=["policy", "year"])
                         [[f"wave MW {s}" for s in SITES]].sum(axis=1) > 1.0).any()
            scens = ["P2"] if built_any else list(LABELS)   # no run built wave: every projection's run agrees
            v, s_, sc = min((lcoe(sc, y, CF[s]), s, sc) for sc in scens for s in SITES)
            rows.append(dict(policy=pol, year=y, kind="upper bound", value=v, sites=f"{s_} at {sc}"))
thr = pd.DataFrame(rows)
thr.round(1).to_csv(DIR / "wave_breakeven_threshold.csv", index=False)
print(thr.round(1).to_string(index=False))
print("site CFs:", {k: round(v, 3) for k, v in CF.items()}, "mean", round(cf_mean, 3))

# ---- figure ----
yy = np.arange(2025, 2051)
fig, ax = plt.subplots(figsize=(11, 6.4))
for i, scen in enumerate(LABELS):
    ax.plot(yy, [lcoe(scen, y, cf_mean) for y in yy], color=COLOURS[i], linewidth=2.6, label=LABELS[scen], zorder=3)
# site range for P2: best (Humboldt) to worst (San Diego) site
best, worst = max(CF.values()), min(CF.values())
ax.fill_between(yy, [lcoe("P2", y, best) for y in yy], [lcoe("P2", y, worst) for y in yy],
                color=COLOURS[1], alpha=0.22, linewidth=0, zorder=1,
                label=f"P2 range across sites (CF {worst:.0%}–{best:.0%})")

for pol, (lab, col) in POLICY.items():
    dx = -0.35 if pol == "sb100" else 0.35        # nudge the two policies apart where their markers coincide
    t = thr[thr.policy == pol].set_index("year")
    ex = t[t.kind == "exact"]
    if len(ex):
        xs = list(ex.index)
        if len(xs) == 1:                          # one exact year: draw it as a short level segment
            ax.hlines(ex.value.iloc[0], xs[0] - 2.5, xs[0] + 2.5, colors=col, linestyles="--", linewidth=2.4, zorder=4)
        else:
            ax.plot(xs, ex.value, color=col, linestyle="--", linewidth=2.4, zorder=4)
        ax.scatter(xs, ex.value, color=col, s=55, zorder=5, label=f"{lab} (revealed by P2 runs)")
        for y, r in ex.iterrows():
            ax.annotate(f"${r.value:.0f}", (y, r.value), xytext=(7, 7 if pol == "sb100" else -14),
                        textcoords="offset points", fontsize=10, color=col, fontweight="bold")
    ub = t[t.kind == "upper bound"]
    if len(ub):
        ax.scatter(ub.index + dx, ub.value, marker="v", s=70, facecolor="white", edgecolor=col, linewidth=1.8,
                   zorder=5, label=f"{lab}: below this (no site built)")
        for y, r in ub.iterrows():
            ax.annotate(f"< ${r.value:.0f}", (y + dx, r.value), xytext=(-8 if pol == "sb100" else 8, -16),
                        textcoords="offset points", fontsize=9, color=col, ha="right" if pol == "sb100" else "left")

ax.set_xlim(2025, 2050)
ax.set_ylim(0, 300)
ax.set_xticks([2025, 2030, 2035, 2040, 2045, 2050])
for y in YEARS:
    ax.axvline(y, color="#dddddd", linewidth=0.8, zorder=0)
ax.set_xlabel("Year")
ax.set_ylabel(r"Wave LCOE (\$/MWh delivered)")
ax.set_title("California wave LCOE by cost projection vs. the break-even wave must beat", loc="left",
             fontweight="bold", fontsize=12)
ax.grid(axis="y", color="#e6e6e6")
ax.set_axisbelow(True)
for sp in ("top", "right"):
    ax.spines[sp].set_visible(False)
ax.legend(frameon=False, fontsize=9.5, loc="upper right", ncol=2)
fig.text(0.01, -0.01,
         f"Lines: LCOE at the average site capacity factor ({cf_mean:.0%}); 7% over 20 years, CapEx and OpEx interpolated "
         "between table years, 2% export-cable loss.\nBreak-even: LCOE (P2) of the site each P2 run built only partway, "
         "where wave's cost equals its system value (energy + clean-energy credit + reliability). Triangles: no site\n"
         "built that year, so break-even is below the cheapest unbuilt site's LCOE (2030: no run built wave, so all six projections bound it). Run set: transmission up to +25%, sites ≤ "
         "min(½ upper bound, 3.8 GW). Model years: 2030, 2040, 2045.",
         fontsize=8.5, color="#555555", va="top")
fig.tight_layout()
for ext in ("png", "pdf"):
    fig.savefig(DIR / f"fig_wave_lcoe_threshold.{ext}", dpi=200, bbox_inches="tight")
print("wrote", DIR / "fig_wave_lcoe_threshold.png")
