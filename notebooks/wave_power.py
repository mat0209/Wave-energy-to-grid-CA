"""Wave power for the California 2035 scenarios: add_wave() and its result table.

Each site in data/wave/wave_sites.csv gets an offshore hub bus with an extendable `wave` generator
(hourly profile from data/wave/generation_profiles.csv) and an extendable export cable to its coastal
node, so the solver sizes devices and cable separately. Costs come from data/wave/wave_costs.csv,
interpolated to the network's planning year.

Scenario parameters (all optional except the presence of the `wave` key):

    params["wave"] = {
        "cost_scenario": "moderate",     # aggressive / moderate / conservative
        "max_mw_per_site": 3800,
        "lifetime": 20,                  # years
        "discount_rate": 0.07,
        "availability": 0.95,            # applied to the 400 kW device curves
        "array_loss": 0.95,
        "cable_usd_per_mw_km": 4000,     # set both cable costs to 0 if the device capex already covers export
        "landfall_usd_per_mw": 150000,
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

DEFAULTS = {
    "cost_scenario": "moderate",
    "max_mw_per_site": 3800,
    "lifetime": 20,
    "discount_rate": 0.07,
    "availability": 0.95,
    "array_loss": 0.95,
    "cable_usd_per_mw_km": 4000,
    "landfall_usd_per_mw": 150_000,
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


def annuity(r: float, n: float) -> float:
    return r / (1 - (1 + r) ** -n)


def wave_costs(year: int, scenario: str) -> pd.Series:
    """CapEx ($M/MW) and OpEx ($M/MW-yr), linearly interpolated between the table's years."""
    t = pd.read_csv(DATA / "wave_costs.csv")
    t = t[t.scenario == scenario.lower()].set_index("year").sort_index()
    if t.empty:
        raise ValueError(f"unknown wave cost scenario {scenario!r}")
    if not t.index.min() <= year <= t.index.max():
        raise ValueError(f"year {year} outside the wave cost table ({t.index.min()}-{t.index.max()})")
    return pd.Series({c: float(np.interp(year, t.index, t[c])) for c in ["capex_musd_per_mw", "opex_musd_per_mw_yr"]})


def wave_profiles(snapshots: pd.Index, availability: float, array_loss: float) -> pd.DataFrame:
    """Capacity factor per site on the network's snapshots (curves are 3-hourly, year-agnostic, UTC)."""
    raw = pd.read_csv(DATA / "generation_profiles.csv")
    kw = raw.filter(like="_power(kW)").rename(columns=lambda c: c.replace("_power(kW)", ""))
    if len(kw) != len(snapshots):
        raise ValueError(f"{len(kw)} wave steps vs {len(snapshots)} snapshots: resample the curves first")
    assert (kw.to_numpy() >= 0).all() and (kw.max() <= RATED_KW * 1.001).all(), "power above the 400 kW rating"
    cf = (kw / RATED_KW).clip(0, 1) * availability * array_loss
    cf.index = snapshots
    return cf


def site_bus(n: pypsa.Network, site: pd.Series) -> str:
    """Coastal node of the 25-node network, or the ReEDS zone in the 4-zone network."""
    for bus in (site.node_hybrid25, site.zone_zones4):
        if bus in n.buses.index:
            return bus
    raise KeyError(f"no bus for wave site {site.name} ({site.node_hybrid25} / {site.zone_zones4})")


def add_wave(n: pypsa.Network, params: dict) -> pd.DataFrame:
    """Add wave hubs, generators and export cables to a prepared network. Returns the site table used."""
    s = wave_settings(params)
    if not s:
        return pd.DataFrame()

    year = int(n.investment_periods[0]) if len(n.investment_periods) else int(n.snapshots[0].year)
    cost = wave_costs(year, s["cost_scenario"])
    capex, opex = cost.capex_musd_per_mw * 1e6, cost.opex_musd_per_mw_yr * 1e6
    wave_capital_cost = annuity(s["discount_rate"], s["lifetime"]) * capex + opex  # $/MW/yr

    sites = pd.read_csv(DATA / "wave_sites.csv", index_col="site")
    if s["sites"]:
        sites = sites.loc[list(s["sites"])]
    cf = wave_profiles(n.snapshots, s["availability"], s["array_loss"])

    for carrier, nice_name, color in [("wave", "Wave", "#2a78d6"), ("wave_export", "Wave export cable", "#7fa9df")]:
        if carrier not in n.carriers.index:
            n.add("Carrier", carrier, nice_name=nice_name, color=color, co2_emissions=0.0)

    cable_annuity = annuity(s["discount_rate"], s["cable_lifetime"])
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
        n.add("Generator", f"{name} wave", bus=hub, carrier="wave", p_nom_extendable=True,
              p_nom_max=float(s["max_mw_per_site"]), p_max_pu=cf[name], marginal_cost=0.0,
              capital_cost=wave_capital_cost, wave_capex_usd_per_mw=capex, wave_opex_usd_per_mw_yr=opex,
              lifetime=float(s["lifetime"]), build_year=year)
        cable_per_mw = s["cable_usd_per_mw_km"] * site.cable_km + s["landfall_usd_per_mw"]
        n.add("Link", f"{name} wave export", bus0=hub, bus1=bus, carrier="wave_export", p_nom_extendable=True,
              efficiency=s["cable_efficiency"], capital_cost=cable_annuity * cable_per_mw,
              lifetime=float(s["cable_lifetime"]), build_year=year)
        rows.append({"site": name, "bus": bus, "cable_km": site.cable_km, "annual_cf": cf[name].mean()})

    print(f"wave: {len(rows)} sites, {s['cost_scenario']} {year} capex {cost.capex_musd_per_mw:.2f} $M/MW, "
          f"opex {cost.opex_musd_per_mw_yr:.4f} $M/MW-yr -> {wave_capital_cost / 1e3:,.0f} k$/MW-yr, "
          f"max {s['max_mw_per_site']:,.0f} MW/site")
    return pd.DataFrame(rows).set_index("site")


def wave_table(n: pypsa.Network) -> pd.DataFrame:
    """Built capacity, energy, capacity factor, curtailment and export cable size per site."""
    gens = n.generators.index[n.generators.carrier == "wave"]
    if gens.empty:
        return pd.DataFrame()
    w = n.snapshot_weightings.generators
    p_nom = n.generators.p_nom_opt[gens]
    avail = n.get_switchable_as_dense("Generator", "p_max_pu")[gens].mul(w, axis=0).sum() * p_nom
    energy = n.generators_t.p[gens].mul(w, axis=0).sum()
    cables = n.links.index[n.links.carrier == "wave_export"]
    cable = pd.Series(n.links.p_nom_opt[cables].values, index=[c.removesuffix(" wave export") for c in cables])
    hours = w.sum()
    t = pd.DataFrame({
        "built_MW": p_nom.values,
        "energy_TWh": energy.values / 1e6,
        "capacity_factor": np.where(p_nom.values > 1, energy.values / (p_nom.values * hours), np.nan),
        "curtailed_%": np.where(avail.values > 1, 100 * (1 - energy.values / avail.values), np.nan),
    }, index=[g.removesuffix(" wave") for g in gens])
    t["cable_MW"] = cable.reindex(t.index).values
    t.loc["TOTAL"] = [t.built_MW.sum(), t.energy_TWh.sum(),
                      t.energy_TWh.sum() * 1e6 / (t.built_MW.sum() * hours) if t.built_MW.sum() > 1 else np.nan,
                      np.nan, t.cable_MW.sum()]
    return t.round(3)
