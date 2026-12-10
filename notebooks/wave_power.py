"""Wave power for the California scenarios: add_wave(), the per-site cap constraint and the result table.

Each site in data/wave/wave_sites.csv gets an offshore hub bus with an extendable `wave` generator
(3-hourly profile from data/wave/generation_profiles.csv: one year by step, not tied to a calendar year, laid on
the network's 2019 weather-year snapshots) connected to its coastal node.
CapEx and OpEx come from data/wave/wave_costs.csv (Projections P1-P6, from data/wave/cost_projections/),
interpolated to each investment period. The CapEx projections already include the export cable, so the
hub -> shore link costs nothing by default: it has a fixed rating equal to the site cap and only its losses.

Multi-year (myopic) networks get one wave generator per site and investment period ("<site> wave <year>",
build_year = year, that year's cost); add_site_cap_constraint() keeps all vintages of a site under its cap.

Scenario parameters (all optional except the presence of the `wave` key):

    params["wave"] = {
        "cost_scenario": "P2",           # P1 ... P6
        "max_mw_per_site": 3800,         # one number for every site, or {site: MW}
        "lifetime": 20,                  # years
        "discount_rate": 0.07,
        "availability": 0.95,            # applied to the 400 kW device curves
        "array_loss": 0.95,
        "cable_usd_per_mw_km": 0,        # 0: cabling is inside the CapEx projections
        "landfall_usd_per_mw": 0,
        "cable_lifetime": 40,
        "cable_efficiency": 0.98,
        "sites": None,                   # list of site names, or None for all
    }
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

DATA = Path(__file__).resolve().parents[1] / "data" / "wave"
RATED_KW = 400  # nameplate behind the power curves
SCENARIOS = ["P1", "P2", "P3", "P4", "P5", "P6"]

DEFAULTS = {
    "cost_scenario": "P2",
    "max_mw_per_site": 3800,
    "lifetime": 20,
    "discount_rate": 0.07,
    "availability": 0.95,
    "array_loss": 0.95,
    "cable_usd_per_mw_km": 0,
    "landfall_usd_per_mw": 0,
    "cable_lifetime": 40,
    "cable_efficiency": 0.98,
    "sites": None,
}


def wave_settings(params: dict) -> dict:
    """Wave settings with defaults filled in, or {} when the scenario has no wave."""
    w = params.get("wave")
    if not w:
        return {}
    return {**DEFAULTS, **(w if isinstance(w, dict) else {})}


def site_cap(s: dict, site: str) -> float:
    """Cap (MW) for one site: max_mw_per_site is a number for all sites or a {site: MW} mapping."""
    cap = s["max_mw_per_site"]
    return float(cap[site]) if isinstance(cap, dict) else float(cap)


def caps_from_bounds(fraction: float = 0.5, column: str = "Capacity Upper Bound (MW)") -> dict:
    """{site: MW} = fraction x the site's theoretical bound in data/wave/site_capacity_bounds.csv."""
    b = pd.read_csv(DATA / "site_capacity_bounds.csv").set_index("Name")[column]
    return {site: round(float(v) * fraction, 1) for site, v in b.items()}


def annuity(r: float, n: float) -> float:
    return r / (1 - (1 + r) ** -n)


def wave_costs(year: int, scenario: str) -> pd.Series:
    """CapEx ($M/MW) and OpEx ($M/MW-yr), linearly interpolated between the table's years."""
    t = pd.read_csv(DATA / "wave_costs.csv")
    t = t[t.scenario.str.lower() == scenario.lower()].set_index("year").sort_index()
    if t.empty:
        raise ValueError(f"unknown wave cost scenario {scenario!r}")
    if not t.index.min() <= year <= t.index.max():
        raise ValueError(f"year {year} outside the wave cost table ({t.index.min()}-{t.index.max()})")
    return pd.Series({c: float(np.interp(year, t.index, t[c])) for c in ["capex_musd_per_mw", "opex_musd_per_mw_yr"]})


def wave_profiles(snapshots: pd.Index, availability: float, array_loss: float) -> pd.DataFrame:
    """Capacity factor per site on the network's snapshots (one 3-hourly year, repeated for every period)."""
    raw = pd.read_csv(DATA / "generation_profiles.csv")
    kw = raw.filter(like="_power(kW)").rename(columns=lambda c: c.replace("_power(kW)", ""))
    if len(snapshots) % len(kw):
        raise ValueError(f"{len(kw)} wave steps vs {len(snapshots)} snapshots: resample the curves first")
    assert (kw.to_numpy() >= 0).all() and (kw.max() <= RATED_KW * 1.001).all(), "power above the 400 kW rating"
    cf = (kw / RATED_KW).clip(0, 1) * availability * array_loss
    cf = pd.concat([cf] * (len(snapshots) // len(kw)), ignore_index=True)
    cf.index = snapshots
    return cf


def site_bus(n: pypsa.Network, site: pd.Series) -> str:
    """Coastal node of the 25-node network, or the ReEDS zone in the 4-zone network."""
    for bus in (site.node_hybrid25, site.zone_zones4):
        if bus in n.buses.index:
            return bus
    raise KeyError(f"no bus for wave site {site.name} ({site.node_hybrid25} / {site.zone_zones4})")


def periods(n: pypsa.Network) -> list[int]:
    return [int(p) for p in n.investment_periods] if len(n.investment_periods) else [int(n.snapshots[0].year)]


def add_wave(n: pypsa.Network, params: dict) -> pd.DataFrame:
    """Add wave hubs, generators (one per investment period) and export links. Returns the site table used."""
    s = wave_settings(params)
    if not s:
        return pd.DataFrame()

    sites = pd.read_csv(DATA / "wave_sites.csv", index_col="site")
    if s["sites"]:
        sites = sites.loc[list(s["sites"])]
    cf = wave_profiles(n.snapshots, s["availability"], s["array_loss"])
    years = periods(n)
    multi = len(n.investment_periods) > 1

    for carrier, nice_name, color in [("wave", "Wave", "#ff00ff"), ("wave_export", "Wave export cable", "#d98cd9")]:
        if carrier not in n.carriers.index:
            n.add("Carrier", carrier, nice_name=nice_name, color=color, co2_emissions=0.0)

    cost = {y: wave_costs(y, s["cost_scenario"]) for y in years}
    free_cable = s["cable_usd_per_mw_km"] == 0 and s["landfall_usd_per_mw"] == 0
    rows = []
    for name, site in sites.iterrows():
        bus = site_bus(n, site)
        hub = f"{name} wave hub"
        node = n.buses.loc[bus]
        # Same region tags as the landing node, so CA accounting and the reserve margin include the hub;
        # the bus carrier keeps hubs out of the node maps and price tables.
        tags = {c: node[c] for c in ["country", "reeds_zone", "reeds_ba", "reeds_state", "interconnect",
                                     "nerc_reg", "trans_reg", "trans_grp", "rec_trading_zone"] if c in n.buses}
        n.add("Bus", hub, x=site.lon, y=site.lat, carrier="wave_hub", v_nom=node.get("v_nom", 230), **tags)
        for y in years:
            capex, opex = cost[y].capex_musd_per_mw * 1e6, cost[y].opex_musd_per_mw_yr * 1e6
            n.add("Generator", f"{name} wave {y}" if multi else f"{name} wave", bus=hub, carrier="wave",
                  p_nom_extendable=True, p_nom_max=site_cap(s, name), p_max_pu=cf[name],
                  marginal_cost=0.0, capital_cost=annuity(s["discount_rate"], s["lifetime"]) * capex + opex,
                  wave_capex_usd_per_mw=capex, wave_opex_usd_per_mw_yr=opex, wave_site=name,
                  lifetime=float(s["lifetime"]), build_year=y)
        if free_cable:
            # Cabling is in the device CapEx: a fixed, cost-free link rated at the site cap (losses only).
            n.add("Link", f"{name} wave export", bus0=hub, bus1=bus, carrier="wave_export",
                  p_nom=site_cap(s, name), efficiency=s["cable_efficiency"], capital_cost=0.0,
                  wave_site=name)
        else:
            km = float(site.get("cable_km", np.nan))
            cable_cc = annuity(s["discount_rate"], s["cable_lifetime"]) * (s["cable_usd_per_mw_km"] * km
                                                                          + s["landfall_usd_per_mw"])
            for y in years:
                n.add("Link", f"{name} wave export {y}" if multi else f"{name} wave export", bus0=hub, bus1=bus,
                      carrier="wave_export", p_nom_extendable=True, efficiency=s["cable_efficiency"],
                      capital_cost=cable_cc, lifetime=float(s["cable_lifetime"]), build_year=y, wave_site=name)
        rows.append({"site": name, "bus": bus, "annual_cf": cf[name].iloc[:len(cf) // len(years)].mean()})

    cap = s["max_mw_per_site"]
    cap_txt = f"{min(cap.values()):,.0f}-{max(cap.values()):,.0f}" if isinstance(cap, dict) else f"{cap:,.0f}"
    for y in years:
        c = cost[y]
        print(f"wave: {len(rows)} sites, {s['cost_scenario']} {y} capex {c.capex_musd_per_mw:.2f} $M/MW, "
              f"opex {c.opex_musd_per_mw_yr:.4f} $M/MW-yr -> "
              f"{(annuity(s['discount_rate'], s['lifetime']) * c.capex_musd_per_mw + c.opex_musd_per_mw_yr) * 1e3:,.0f}"
              f" k$/MW-yr, max {cap_txt} MW/site, cable {'in capex' if free_cable else 'costed'}")
    return pd.DataFrame(rows).set_index("site")


def shore_bus(n: pypsa.Network) -> pd.Series:
    """Map each bus to itself, except wave hubs, which map to the coastal node their export cable lands on.

    Used by the maps so wave shows up in the pie of the node it feeds instead of as its own offshore pie.
    """
    m = pd.Series(n.buses.index, index=n.buses.index)
    cables = n.links[n.links.carrier == "wave_export"]
    m.update(cables.drop_duplicates("bus0").set_index("bus0").bus1)
    return m


def add_site_cap_constraint(n: pypsa.Network, snapshots, max_mw) -> None:
    """All vintages of a site in service in this period stay under the site cap (multi-year networks)."""
    g = n.generators[n.generators.carrier == "wave"]
    if g.empty or g.wave_site.nunique() == len(g):
        return  # one generator per site: p_nom_max already caps it
    m = n.model
    period = int(snapshots.get_level_values(0)[0])
    active = g[(g.build_year <= period) & (g.build_year + g.lifetime > period)]
    for site, gs in active.groupby("wave_site"):
        ext = gs.index[gs.p_nom_extendable]
        fixed = float(gs.p_nom[~gs.p_nom_extendable].sum())
        if len(ext):
            cap = float(max_mw[site]) if isinstance(max_mw, dict) else float(max_mw)
            m.add_constraints(m["Generator-p_nom"].sel(name=list(ext)).sum() <= cap - fixed,
                              name=f"wave_site_cap_{site}")


def wave_table(n: pypsa.Network) -> pd.DataFrame:
    """Capacity in service, energy, capacity factor and curtailment per site (all vintages together)."""
    g = n.generators[n.generators.carrier == "wave"]
    if g.empty:
        return pd.DataFrame()
    w = n.snapshot_weightings.generators
    site = g.wave_site if "wave_site" in g else pd.Series(g.index.str.replace(r" wave( \d{4})?$", "", regex=True),
                                                          index=g.index)
    p_nom = g.p_nom_opt.groupby(site).sum()
    avail = n.get_switchable_as_dense("Generator", "p_max_pu")[g.index].mul(w, axis=0).sum().mul(g.p_nom_opt)
    avail = avail.groupby(site).sum()
    energy = n.generators_t.p[g.index].mul(w, axis=0).sum().groupby(site).sum()
    hours = w.sum()
    t = pd.DataFrame({
        "built_MW": p_nom,
        "energy_TWh": energy / 1e6,
        "capacity_factor": np.where(p_nom > 1, energy / (p_nom * hours), np.nan),
        "curtailed_%": np.where(avail > 1, 100 * (1 - energy / avail), np.nan),
    })
    t.loc["TOTAL"] = [t.built_MW.sum(), t.energy_TWh.sum(),
                      t.energy_TWh.sum() * 1e6 / (t.built_MW.sum() * hours) if t.built_MW.sum() > 1 else np.nan,
                      np.nan]
    return t.round(3)
