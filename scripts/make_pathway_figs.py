"""Pathway summary figures for one variant of the California runs.

    pypsa-usa/.venv/bin/python scripts/make_pathway_figs.py [--variant lv1.25_halfcap]

Writes to the variant's folder (outputs/pathway/ or outputs/pathway_<variant>/):
  fig_pathway_cost_wave.png   system cost and wave in service by wave cost projection, base vs SB 100
  fig_cost_projections.png    wave CapEx projections P1-P6 (blues) vs floating offshore wind and batteries:
                              (a) overnight CapEx $/kW, (b) annualised cost the model sees (k$/MW-yr)
  fig_lcoe.png                simple LCOE of every new-build option over time, map-legend colours

Costs other than wave are the model's own inputs: PyPSA-USA's NREL ATB tables
(resources/.../costs/costs_<year>.csv, ATB Moderate / Market, as set in the network config) and the
annualised capital_cost / marginal_cost of each new-build vintage in the prepared network.
Wave costs: data/wave/wave_costs.csv (Projections P1-P6), annualised in wave_power (7%, 20 years).
"""
import argparse
import logging
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
import numpy as np
import pandas as pd
import pypsa

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "notebooks"))
import ca_helpers as ca  # noqa: E402
import ca_pathway  # noqa: E402
import wave_power  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--variant", default="lv1.25_halfcap", choices=list(ca_pathway.VARIANTS))
VARIANT = ca_pathway.VARIANTS[ap.parse_args().variant]
OUT = VARIANT["out"]
COSTS = REPO / "pypsa-usa/workflow/resources/california-pathway-county/costs"
YEARS = [2030, 2040, 2045]
SCEN = ["P1", "P2", "P3", "P4", "P5", "P6"]
SCEN_LABEL = {"P4": "P4 (CorPower)", "P5": "P5 (Nature min)", "P6": "P6 (Nature max)"}
BLUES = dict(zip(SCEN, plt.cm.Blues(np.linspace(0.35, 1.0, 6))))
WAVE_SHADES = dict(zip(SCEN, plt.cm.RdPu(np.linspace(0.45, 1.0, 6))))   # magenta family, map colour #ff00ff
# Map-legend colours (scripts/make_pypsa_maps.py, Fig. 6 of Gonzalez et al. 2024)
MAP = {"Wind": "#00bfff", "Offshore Wind": "#0000ff", "Solar": "#ffd700", "Gas": "#808080",
       "Nuclear": "#8a2be2", "Wave": "#ff00ff", "Storage": "#c1ffc1", "Clean firm (H2)": "#2e8b7a"}
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
logging.disable(logging.WARNING)


# ---------------------------------------------------------------------------------------------------------
def transmission_costs() -> pd.DataFrame:
    """Annual transmission cost per pathway and year (G$/yr): total = the AC + DC rows of that year's cost
    table (existing grid annuity + new lines, as counted in system cost); new = capital_cost x added MW of the
    AC/DC links in service that year. The free wave export cables are not included."""
    import xarray as xr
    rows = []
    for d in sorted(OUT.glob("25bus_*")):
        nc = d / "network.nc"
        if not nc.exists():
            continue
        policy = "sb100" if "_sb100_" in d.name else "base"
        wave = "none" if "nowave" in d.name else d.name.split("wave-")[1].split("_")[0]
        ds = xr.open_dataset(nc)
        L = pd.DataFrame({k[6:]: ds[k].values for k in ["links_carrier", "links_p_nom", "links_p_nom_opt",
                                                         "links_capital_cost", "links_build_year", "links_lifetime"]})
        ds.close()
        L = L[L.carrier.isin(["AC", "DC"])]
        for y in YEARS:
            c = pd.read_csv(d / str(y) / "costs.csv", index_col=0)["total_G$"]
            act = L[(L.build_year <= y) & (L.build_year + L.lifetime > y)]
            new = float(((act.p_nom_opt - act.p_nom).clip(lower=0) * act.capital_cost).sum()) / 1e9
            rows.append({"policy": policy, "wave": wave, "year": y,
                         "tx_total": float(c.reindex(["Ac", "Dc"]).fillna(0).sum()), "tx_new": new})
    return pd.DataFrame(rows).set_index(["policy", "wave", "year"])


def fig_cost_wave():
    t = pd.read_csv(OUT / "pathways_careful2045.csv")
    cases = ["none"] + SCEN
    xt = ["No wave"] + [SCEN_LABEL.get(s, s).replace(" (", "\n").rstrip(")") for s in SCEN]
    cost_blue = dict(zip(YEARS, ["#c6d4ea", "#7fa3d6", "#2c5eab"]))
    wave_mag = dict(zip(YEARS, ["#f2c4ef", "#de6fde", "#b000b0"]))
    fig, axes = plt.subplots(2, 2, figsize=(13, 8), sharex=True)
    cmax = t["system cost G$"].max() * 1.08
    wmax = t["wave GW"].max() * 1.1
    titles = {"base": "No clean-energy target (base)",
              "sb100": "SB 100 (60% RPS 2030, 95% clean 2040, 95% hourly clean 2045)"}
    x = np.arange(len(cases))
    has_tx = VARIANT["network"] != "pathway25"   # only the runs that may build transmission
    tx = transmission_costs() if has_tx else None
    if has_tx:
        tx.round(3).to_csv(OUT / "transmission_cost_by_year.csv")
    for j, pol in enumerate(["base", "sb100"]):
        d = t[t.policy == pol].set_index(["wave", "year"])
        for i, (col, colors, ylab, ymax) in enumerate([("system cost G$", cost_blue, "System cost (G$/yr)", cmax),
                                                        ("wave GW", wave_mag, "Wave in service (GW)", wmax)]):
            ax = axes[i, j]
            for k, y in enumerate(YEARS):
                vals = [d[col].get((c, y), np.nan) for c in cases]
                ax.bar(x + (k - 1) * 0.27, vals, 0.27, color=colors[y], label=str(y), zorder=3)
                if has_tx and i == 0:
                    tot = [tx.tx_total.get((pol, c, y), np.nan) for c in cases]
                    new = [tx.tx_new.get((pol, c, y), np.nan) for c in cases]
                    ax.scatter(x + (k - 1) * 0.27, tot, marker="D", s=26, color="#ff8c00", edgecolor="black",
                               linewidth=0.6, zorder=5, label="Transmission, total" if k == 0 else None)
                    ax.scatter(x + (k - 1) * 0.27, new, marker="D", s=22, facecolor="white", edgecolor="#d35400",
                               linewidth=1.1, zorder=5, label="of which new lines" if k == 0 else None)
            ax.set_ylim(0, ymax)
            ax.set_ylabel(ylab)
            ax.grid(axis="y", color="#e6e6e6", zorder=0)
            if j == 0:
                ax.legend(frameon=False, ncol=3 if i else 5, loc="upper right", fontsize=8.5 if i == 0 else 10,
                          columnspacing=1.0)
            if i == 0:
                ax.set_title(titles[pol], loc="left", fontsize=10.5, fontweight="bold")
            ax.set_xticks(x, xt, fontsize=9)
    if "max3.8" in OUT.name:
        sub = ("transmission up to +25% line volume over the pathway, wave sites capped at half their upper bound, "
               "at most 3,800 MW")
    elif "halfcap" in OUT.name:
        sub = "transmission up to +25% line volume over the pathway, wave sites capped at half their upper bound"
    else:
        sub = "no new transmission, wave sites capped at 3,800 MW"
    if has_tx:
        sub += ")\n(◆ on each cost bar: annual transmission cost, existing grid + new lines; ◇: new lines only"
    fig.suptitle("California 25-node pathway 2030→2040→2045: system cost and wave built by wave cost projection\n"
                 f"({sub})", x=0.01, ha="left", fontweight="bold", fontsize=11.5)
    fig.tight_layout()
    fig.savefig(OUT / "fig_pathway_cost_wave.png", dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------------------------------------------------
def atb(carrier: str, param: str = "capex_per_kw") -> pd.Series:
    """ATB value per model year, using the scenario/model case the network was built with."""
    cfg = ca.yaml.safe_load(ca.NETWORKS[VARIANT["network"]][1].read_text())["costs"]["atb"]
    out = {}
    for y in YEARS:
        c = pd.read_csv(COSTS / f"costs_{y}.csv")
        r = c[(c["pypsa-name"] == carrier) & (c.parameter == param) & (c.atb_scenario == cfg["scenario"])
              & (c.atb_model_case == cfg["model_case"])]
        out[y] = float(r.value.iloc[0])
    return pd.Series(out)


def wave_table() -> pd.DataFrame:
    t = pd.read_csv(wave_power.DATA / "wave_costs.csv")
    a = wave_power.annuity(wave_power.DEFAULTS["discount_rate"], wave_power.DEFAULTS["lifetime"])
    t["capex_usd_per_kw"] = t.capex_musd_per_mw * 1e3
    t["annual_kusd_per_mw"] = (a * t.capex_musd_per_mw + t.opex_musd_per_mw_yr) * 1e3
    return t


def model_costs() -> tuple[pd.DataFrame, pd.Series]:
    """Median annualised capital_cost ($/MW-yr), marginal cost ($/MWh) per new-build carrier and vintage,
    and the mean available capacity factor of each renewable carrier over its candidate sites."""
    n = pypsa.Network(ca.NETWORKS[VARIANT["network"]][0])
    rows = []
    for comp in ["generators", "storage_units"]:
        df = getattr(n, comp)
        new = df[df.build_year.isin(YEARS) & df.p_nom_extendable]
        g = new.groupby(["carrier", "build_year"]).agg(capital_cost=("capital_cost", "median"),
                                                        marginal_cost=("marginal_cost", "median"))
        if comp == "storage_units":
            g["max_hours"] = new.groupby(["carrier", "build_year"]).max_hours.median()
            g["eff"] = new.groupby(["carrier", "build_year"]).efficiency_dispatch.median()
        rows.append(g)
    costs = pd.concat(rows)
    pmp = n.get_switchable_as_dense("Generator", "p_max_pu").loc[YEARS[0]]
    g = n.generators[n.generators.build_year == YEARS[0]]
    # weighted by buildable capacity (p_nom_max), so a few poor sites with little room don't drag it down
    wgt = g.p_nom_max.where(np.isfinite(g.p_nom_max), np.nan)
    m = pmp[g.index].mean()
    cf = (m * wgt).groupby(g.carrier).sum() / wgt.groupby(g.carrier).sum()
    cf = cf.where(wgt.groupby(g.carrier).sum() > 0, m.groupby(g.carrier).mean())
    return costs, cf


def fig_cost_projections(costs: pd.DataFrame):
    w = wave_table()
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.4))
    others = [("Floating offshore wind", "offwind_floating", "#222222", "-", "o"),
              ("Battery, 4 h", "4hr_battery_storage", "#2ca02c", "--", "s"),
              ("Battery, 8 h", "8hr_battery_storage", "#2ca02c", ":", "D")]
    for ax, kind in zip(axes, ["capex", "annual"]):
        for s in SCEN:
            d = w[w.scenario == s].sort_values("year")
            ax.plot(d.year, d.capex_usd_per_kw if kind == "capex" else d.annual_kusd_per_mw,
                    color=BLUES[s], lw=2.4, marker="o", ms=4, label=f"Wave {SCEN_LABEL.get(s, s)}")
        for label, car, color, ls, mk in others:
            if kind == "capex":
                v = atb(car)
            else:
                v = costs.loc[car].capital_cost / 1e3
            ax.plot(v.index, v.values, color=color, ls=ls, lw=2.2, marker=mk, ms=5, label=label)
        ax.grid(color="#e9e9e9")
        ax.set_xlabel("Year")
        ax.set_xlim(2024, 2051)
        ax.set_ylim(0, None)
    axes[0].set_ylabel(r"Overnight CapEx (\$/kW, 2023\$)")
    axes[0].set_title("(a) Overnight capital cost", loc="left", fontweight="bold")
    axes[1].set_ylabel("Annualised CapEx + fixed O&M (k$/MW-yr)")
    axes[1].set_title("(b) Annual cost per MW the model sees", loc="left", fontweight="bold")
    axes[1].legend(frameon=False, fontsize=8.5, loc="upper right")
    fig.text(0.01, -0.06,
             "Wave: data/wave/wave_costs.csv (CapEx includes the export cable), annualised at 7% over 20 years. "
             "Offshore wind and batteries: NREL ATB 2024 (Moderate, Market) via PyPSA-USA,\nannualised with ATB "
             "financing (real WACC ≈ 5%) over 30 / 20 years; offshore wind CapEx excludes the export cable "
             "(PyPSA-USA adds it per site). Batteries: $/kW of power for the whole 4 h / 8 h system.",
             fontsize=8, color="#555555")
    fig.tight_layout()
    fig.savefig(OUT / "fig_cost_projections.png", dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------------------------------------------------
# Capacity factors assumed for dispatchable plants (LCOE depends on how much they run)
ASSUMED_CF = {"CCGT": 0.55, "CCGT-95CCS": 0.85, "OCGT": 0.20, "nuclear": 0.90, "hydrogen_ct": 0.20}
LCOE_SERIES = [  # (label, carrier, map category, linestyle)
    ("Solar", "solar", "Solar", "-"),
    ("Onshore wind", "onwind", "Wind", "-"),
    ("Floating offshore wind", "offwind_floating", "Offshore Wind", "-"),
    ("Gas CC (55% CF)", "CCGT", "Gas", "-"),
    ("Gas CC + 95% CCS (85% CF)", "CCGT-95CCS", "Gas", "--"),
    ("Gas CT (20% CF)", "OCGT", "Gas", ":"),
    ("Nuclear (90% CF)", "nuclear", "Nuclear", "-"),
    ("Hydrogen CT (20% CF)", "hydrogen_ct", "Clean firm (H2)", "-"),
    ("Battery 4 h ($/MWh out, 1 cycle/day)", "4hr_battery_storage", "Storage", "-"),
    ("Battery 8 h ($/MWh out, 1 cycle/day)", "8hr_battery_storage", "Storage", "--"),
]


def fig_lcoe(costs: pd.DataFrame, cf: pd.Series) -> pd.DataFrame:
    rows = []
    for label, car, cat, ls in LCOE_SERIES:
        if car not in costs.index.get_level_values(0):
            continue
        c = costs.loc[car]
        if "max_hours" in c and c.max_hours.notna().all():  # storage: per MWh discharged
            v = c.capital_cost / (365 * c.max_hours * c.eff)
        else:
            f = ASSUMED_CF.get(car, cf.get(car, np.nan))
            v = c.capital_cost / (f * 8760) + c.marginal_cost.clip(lower=0)
        rows.append((label, cat, ls, v))
    w = wave_table()
    wave_cf = float(cf.get("wave", np.nan))
    if np.isnan(wave_cf):  # wave is added at solve time, not in the prepared network: same CF as the model
        prof = wave_power.wave_profiles(pd.RangeIndex(2920), wave_power.DEFAULTS["availability"],
                                        wave_power.DEFAULTS["array_loss"])
        wave_cf = float(prof.mean().mean())

    fig, ax = plt.subplots(figsize=(11.5, 6.6))
    stroke = [pe.Stroke(linewidth=4.2, foreground="#555555"), pe.Normal()]   # pale colours need an outline
    for label, cat, ls, v in rows:
        pale = cat in ("Storage", "Solar")
        ax.plot(v.index, v.values, color=MAP[cat], ls=ls, lw=2.6, marker="o", ms=4.5, label=label,
                path_effects=stroke if pale else None)
    for s in SCEN:
        d = w[w.scenario == s].sort_values("year")
        ax.plot(d.year, d.annual_kusd_per_mw * 1e3 / (wave_cf * 8760), color=WAVE_SHADES[s], lw=2.4,
                marker="o", ms=4, label=f"Wave {SCEN_LABEL.get(s, s)} ({wave_cf:.0%} CF)")
    d = w[w.scenario == "P4"].sort_values("year")
    ax.plot(d.year, d.annual_kusd_per_mw * 1e3 / (0.35 * 8760), color=WAVE_SHADES["P4"], lw=1.4, ls=(0, (1, 1.5)),
            label="Wave P4 if CF were 35%")
    ax.set_ylim(0, 300)
    ax.set_xlim(2024, 2051)
    ax.set_ylabel(r"LCOE (\$/MWh, 2023\$)")
    ax.set_xlabel("Year (build year)")
    ax.grid(color="#ececec")
    ax.set_title("Simple LCOE of new-build options in the California model", loc="left", fontweight="bold")
    ax.legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1.01, 1.0))
    fig.text(0.01, -0.07,
             "LCOE = (annualised CapEx + fixed O&M) / (CF × 8,760 h) + variable cost incl. fuel; no CO₂ price, "
             "no curtailment, no grid cost. Renewable CFs: available CF over the model's candidate sites, weighted by buildable capacity "
             f"(solar {cf.get('solar', np.nan):.0%}, onshore wind {cf.get('onwind', np.nan):.0%}, offshore wind "
             f"{cf.get('offwind_floating', np.nan):.0%},\nwave {wave_cf:.0%}). Dispatchable CFs are assumptions "
             "(in labels). Storage: cost per MWh discharged at one full cycle a day, charging energy excluded. "
             "Lines off the top are above 300 $/MWh.",
             fontsize=8, color="#555555")
    fig.tight_layout()
    fig.savefig(OUT / "fig_lcoe.png", dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    table = pd.DataFrame({label: v for label, _, _, v in rows}).T
    for s in SCEN:
        d = w[w.scenario == s].set_index("year")
        lc = d.annual_kusd_per_mw * 1e3 / (wave_cf * 8760)
        table.loc[f"Wave {s}"] = [float(np.interp(y, lc.index, lc.values)) for y in table.columns]
    return table.round(0)


if __name__ == "__main__":
    fig_cost_wave()
    costs, cf = model_costs()
    fig_cost_projections(costs)
    lcoe = fig_lcoe(costs, cf)
    lcoe.to_csv(OUT / "lcoe_by_year.csv")
    print(lcoe.to_string())
    print("mean available CF:", cf.round(3).to_dict())
    print("wrote", OUT / "fig_pathway_cost_wave.png", OUT / "fig_cost_projections.png", OUT / "fig_lcoe.png")
