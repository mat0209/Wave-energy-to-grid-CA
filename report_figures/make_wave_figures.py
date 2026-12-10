# @author: ryandavies19, Claude (Claude Opus 5)
"""Figures for the wave-energy capacity-expansion study, rebuilt from the data in this folder.

This script is self-contained: it reads only files under its own directory (``Results/``), so the
whole folder can be moved anywhere and the script will still run. The only external requirements
are Python packages (pypsa, cartopy, geopandas, matplotlib, pandas, numpy) and, the first time the
maps are drawn, an internet connection so cartopy can download and cache its Natural Earth
coastline / state / county shapefiles.

Four figure families are produced, covering all 28 cases (2 regions x 2 policies x 7 wave cases):

1. ``hourly/``   One stacked dispatch plot per case: supply by energy type above zero, storage
                 charging and exports below zero, load as a dashed black line, for 10-17 January.
2. ``sankey/``   One annual-system-cost chart per wave cost scenario and region: three bars
                 (least cost / RPS without wave / RPS with wave Pn) joined by Sankey-style
                 ribbons, with the two headline deltas annotated above.
3. ``maps/``     One capacity map per case: a pie of installed capacity by energy type at every
                 bus, existing transmission in salmon and newly built transmission in translucent
                 lavender, undeveloped wave sites as dashed magenta circles.
4. ``legend_energy_types.png``  The shared colour key used by all of the above.

Data this script expects under ``Results/``
-------------------------------------------
O'ahu
    ``oahu/networks/{least_cost,rps}_{none,P1..P6}_{2030,2040,2045}.nc``   solved PyPSA networks
California
    ``CA/<pathway>/25bus_{base,sb100}_<years>_{nowave,wave-P1..P6}_<tag>/<year>/``
        ``costs.csv``     annual capex / opex by carrier, used for the cost Sankey
        ``network.nc``    solved PyPSA network, used for the hourly plots and the maps

The California ``network.nc`` files are not in this folder at the time of writing, so the hourly
plots and maps for California are skipped with a message naming the path each one is expected at.
Drop the networks in next to the per-year CSVs and re-run; no code change is needed. Everything
else runs from what is already here.

Usage
-----
    python make_wave_figures.py                       # everything, into Results/figures/
    python make_wave_figures.py --kind maps           # just the maps
    python make_wave_figures.py --region oahu         # just O'ahu
    python make_wave_figures.py --no-titles           # drop figure titles (the published look)
    python make_wave_figures.py --dpi 600 --out /tmp/figs
"""
import argparse
import logging
import re
import sys
from pathlib import Path

import cartopy.crs as ccrs
import cartopy.io.shapereader as shpreader
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pypsa
from cartopy.mpl.ticker import LatitudeFormatter, LongitudeFormatter
from matplotlib.collections import PatchCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Patch, Polygon
from pypsa.plot import add_legend_circles, add_legend_lines

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
CA_RESULTS = REPO / "outputs"                       # <pathway>/25bus_*/<year>/
OAHU_RESULTS = REPO / "oahu" / "results" / "oahu"   # networks/, pathways.csv
DEFAULT_OUT = ROOT / "figures"
DEFAULT_DPI = 300

# ======================================================================================
# Colours and energy types
# ======================================================================================
# One colour per energy type, exactly as in the project colour key. Everything -- dispatch stacks,
# cost bars, map pies and the standalone legend -- reads its colours from here, so a technology
# always looks the same across the whole figure set.
ENERGY_COLOR = {
    "Wave": "#ff00ff",
    "Offshore Wind": "#0000ff",
    "Storage": "#c1ffc1",
    "Wind": "#00bfff",
    "Solar": "#ffd700",
    "Biomass": "#008000",
    "Hydro": "#b0c4de",
    "Geo": "#ff0000",
    "Natural Gas": "#808080",
    "Oil": "#000000",
    "Waste": "#ffa500",
    # Not in the published colour key, but needed by some cases; kept distinct from the above.
    "Nuclear": "#8a2be2",
    "Coal": "#8b4513",
    "Load shedding": "#e34948",
    "Transmission": "#ffa07a",
    "Other": "#9370db",
}
UNDEVELOPED_WAVE = ENERGY_COLOR["Wave"]       # drawn as a dashed, unfilled circle

# Imports and exports are not generation: they are drawn as hatched white patches so they read as
# "from / to outside the region" rather than as another technology.
TRADE_STYLE = {
    "Imports": dict(facecolor="#ffffff", edgecolor="#555555", hatch="///"),
    "Exports": dict(facecolor="#ffffff", edgecolor="#555555", hatch="///"),
}
CHARGING_HATCH = "..."                        # storage charging, below zero

# PyPSA carrier -> energy type. Covers both models: the O'ahu single-bus model and the PyPSA-USA
# California 25-node model. An unmapped carrier raises, so a new technology cannot slip in
# silently and end up mis-coloured.
CARRIER_ENERGY = {
    # --- renewables -----------------------------------------------------------------------
    "solar": "Solar", "rooftop_solar": "Solar",
    "onwind": "Wind", "wind": "Wind",
    "offwind": "Offshore Wind", "offwind_floating": "Offshore Wind",
    "wave": "Wave",
    "hydro": "Hydro", "ror": "Hydro",
    "geothermal": "Geo",
    "biomass": "Biomass", "biodiesel": "Biomass",
    "msw": "Waste", "waste": "Waste",
    "nuclear": "Nuclear",
    # --- storage --------------------------------------------------------------------------
    "battery": "Storage", "4hr_battery_storage": "Storage", "8hr_battery_storage": "Storage",
    "PHS": "Storage", "phs": "Storage",
    # --- thermal --------------------------------------------------------------------------
    "CCGT": "Natural Gas", "CCGT-95CCS": "Natural Gas", "OCGT": "Natural Gas",
    "gas_cc": "Natural Gas", "gas_ct": "Natural Gas",
    "oil": "Oil", "lsfo": "Oil", "diesel": "Oil",
    "coal": "Coal",
    # --- not generation ---------------------------------------------------------------------
    "imports": "Imports", "unspecified_imports": "Imports", "exports": "Exports",
    "AC": "Transmission", "DC": "Transmission", "transmission": "Transmission",
    "wave_export": "Transmission", "wave_hub": "Transmission",
    "shed": "Load shedding", "load_shedding": "Load shedding",
}

# The California per-year CSVs are written with PyPSA nice names rather than carrier ids, so the
# cost Sankey needs its own lookup.
NICE_NAME_ENERGY = {
    "Solar": "Solar", "Rooftop Solar": "Solar",
    "Onshore Wind": "Wind",
    "Floating Offshore Wind": "Offshore Wind", "Offshore Wind": "Offshore Wind",
    "Wave": "Wave",
    "Reservoir & Dam": "Hydro", "Run of River": "Hydro",
    "Geothermal": "Geo",
    "Biomass": "Biomass",
    "Nuclear": "Nuclear",
    "Coal": "Coal",
    "Oil": "Oil",
    "Ccgt-95Ccs": "Natural Gas", "Combined-Cycle Gas": "Natural Gas",
    "Open-Cycle Gas": "Natural Gas",
    "Battery Storage": "Storage", "4Hr_Battery_Storage": "Storage",
    "8Hr_Battery_Storage": "Storage", "Pumped Hydro Storage": "Storage",
    "Unspecified Imports": "Imports", "Imports": "Imports", "Exports": "Exports",
    "Ac": "Transmission", "Dc": "Transmission", "Wave export cable": "Transmission",
    "Load Shedding": "Load shedding",
}

# Stacking order, bottom to top, for the hourly dispatch plots. Firm and dispatchable resources
# sit at the bottom, variable renewables above them, storage and trade on top.
DISPATCH_ORDER = [
    "Nuclear", "Coal", "Oil", "Natural Gas", "Waste", "Biomass", "Geo", "Hydro",
    "Wave", "Wind", "Offshore Wind", "Solar", "Storage", "Imports", "Load shedding",
]
# Stacking order, bottom to top, for the cost bars.
COST_ORDER = [
    "Transmission", "Other", "Coal", "Oil", "Natural Gas", "Waste", "Biomass", "Nuclear",
    "Geo", "Hydro", "Storage", "Wind", "Offshore Wind", "Solar", "Wave",
]
# Cost labels written in white rather than black, because their segment is dark.
COST_DARK_FILL = {"Oil", "Biomass", "Offshore Wind", "Nuclear", "Coal"}
# Order of the standalone colour key, read left to right then top to bottom (4 columns).
LEGEND_ORDER = [
    "Wave", "Offshore Wind", "Storage", "Undeveloped Wave",
    "Wind", "Solar", "Biomass", "Hydro",
    "Geo", "Natural Gas", "Oil", "Waste",
]

# ======================================================================================
# Region configuration
# ======================================================================================
# Everything that differs between the two models lives here, so the plotting functions stay
# region-agnostic.
#   tz / tz_label   snapshots are stored in UTC; figures are drawn in the region's standard time.
#   power_div       MW -> the unit the dispatch stacks are drawn in.
#   cost_unit       the per-year cost tables are already in these units ($M for O'ahu, $B for CA).
#   cap_div         MW -> the unit the map pies are measured in.
#   extent          map window (lon0, lon1, lat0, lat1).
#   states          Natural Earth states drawn as land; counties are drawn for `county_state`.
#   tx_bins         transmission legend bin edges, in `tx_unit`, for existing and new capacity.
REGIONS = {
    "ca": dict(
        name="California 25-node", load_label="California load",
        policies={"base": "Least cost (no target)", "sb100": "California RPS"},
        tz="Etc/GMT+8", tz_label="Pacific Standard Time (UTC−8)",
        power_div=1e3, power_unit="GW",
        cost_unit="B", cost_fmt="{:,.1f}",
        cap_div=1e3, cap_unit="GW",
        extent=(-125.8, -113.8, 32.1, 42.4),
        states=["CA", "NV", "AZ", "OR", "UT", "ID"], county_state="CA",
        figsize=(8.8, 10.2), pie_rmax=0.52,
        tx_bins=([0, 10, 20, 30], [0, 5, 10, 20, 30, 50]), tx_unit="GW", tx_per=1e3,
        legend_anchor=(0.56, 0.985), size_anchor=(0.02, 0.04),
    ),
    "oahu": dict(
        name="O'ahu single bus", load_label="O'ahu load",
        policies={"least_cost": "Least cost (no target)", "rps": "Hawai'i RPS"},
        tz="Etc/GMT+10", tz_label="Hawai'i Standard Time (UTC−10)",
        power_div=1.0, power_unit="MW",
        cost_unit="M", cost_fmt="{:,.0f}",
        cap_div=1.0, cap_unit="MW",
        extent=(-158.45, -157.45, 21.15, 21.85),
        states=["HI"], county_state=None,
        figsize=(10.4, 7.4), pie_rmax=0.055,
        tx_bins=([0, 250, 500, 750], [0, 100, 200, 300, 400]), tx_unit="MW", tx_per=1.0,
        legend_anchor=(0.56, 0.975), size_anchor=(0.02, 0.04),
    ),
}

WAVE_KEYS = ["none", "P1", "P2", "P3", "P4", "P5", "P6"]
WAVE_LABEL = {"none": "no wave", **{p: f"wave {p}" for p in WAVE_KEYS[1:]}}
PATHWAY_YEARS = [2030, 2040, 2045]
PLOT_YEAR = 2045                     # the year every figure is drawn for

# The dispatch window, as (month, day) and a length in days. 10-17 January inclusive is eight days.
WINDOW_START = (1, 10)
WINDOW_DAYS = 8
# Blank margin left at each end of the dispatch window, as a share of its length, so the stack is
# inset from the frame rather than running into it. 0.05 is matplotlib's own default margin, and is
# what the published California dispatch figure uses.
WINDOW_PAD = 0.05

# Map styling, after Gonzalez et al. (2024), Nat. Commun. 15:6826, Fig. 6.
OCEAN, LAND, BORDER = "#add8e6", "#ffffff", "#9a9a9a"
COUNTY_BORDER = "#d0d0d0"
EXISTING_TX = "#ffa07a"                                  # light salmon
NEW_TX, NEW_TX_ALPHA = "#9370db", 0.32                   # translucent lavender
PIE_EDGE, SIZE_CIRCLE = "#333333", "#cdcdcd"

# A cost category is shown on its own only if it reaches this share of the largest bar; smaller
# ones are pooled into "Other" so the bars stay readable. On O'ahu this is what keeps the
# zero-cost wave export cables out of the legend, along with onshore wind and waste.
COST_MIN_SHARE = 0.05
# A segment gets its value written into it only if it is at least this tall, so the numbers never
# crowd each other.
COST_LABEL_MIN_SHARE = 0.035
# Never shown on their own: import cost and export revenue nearly cancel and are a trade balance
# rather than a technology cost, and load shedding is a penalty term, not a resource.
COST_ALWAYS_OTHER = ["Imports", "Exports", "Load shedding"]

plt.rcParams.update({
    "figure.facecolor": "white", "savefig.facecolor": "white",
    "font.size": 10, "axes.titlesize": 11, "axes.labelsize": 10,
    "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False,
})

_SHAPES = {}                                 # Natural Earth layers, read once and kept


# ======================================================================================
# Case discovery
# ======================================================================================
class Case:
    """One model run: a region, a policy and a wave cost scenario, across the pathway years."""

    def __init__(self, region, policy, wave, networks, tables=None):
        self.region = region                  # "ca" or "oahu"
        self.policy = policy                  # e.g. "rps"
        self.wave = wave                      # "none" or "P1".."P6"
        self._networks = networks             # year -> path of the solved network (may not exist)
        self._tables = tables or {}           # year -> directory holding the per-year CSVs

    @property
    def key(self):
        """Short, filename-safe identifier, e.g. ``oahu_rps_P2``."""
        return f"{self.region}_{self.policy}_{self.wave}"

    @property
    def policy_label(self):
        return REGIONS[self.region]["policies"][self.policy]

    @property
    def label(self):
        return f"{self.policy_label}, {WAVE_LABEL[self.wave]}"

    def network_path(self, year):
        return self._networks.get(year)

    def table_dir(self, year):
        return self._tables.get(year)

    def network(self, year):
        """Load the solved network for `year`, or return None if it is not in this folder."""
        path = self.network_path(year)
        if path is None or not path.exists():
            return None
        return pypsa.Network(path)


def find_oahu_cases():
    """O'ahu networks are flat files: ``oahu/networks/<policy>_<wave>_<year>.nc``."""
    pattern = re.compile(r"^(?P<policy>least_cost|rps)_(?P<wave>none|P\d)_(?P<year>\d{4})\.nc$")
    found = {}
    for path in sorted((OAHU_RESULTS / "networks").glob("*.nc")):
        match = pattern.match(path.name)
        if match:
            found.setdefault((match["policy"], match["wave"]), {})[int(match["year"])] = path
    return [Case("oahu", policy, wave, years) for (policy, wave), years in sorted(found.items())]


def find_ca_cases():
    """California runs are directories: ``CA/<pathway>/25bus_<policy>_<years>_<wave>_<tag>/<year>/``.

    Each year directory holds the summary CSVs. The solved network is looked for in the same place
    under any of a few plausible names, so dropping the ``.nc`` files in later needs no code change.
    """
    pattern = re.compile(r"^25bus_(?P<policy>base|sb100)_\d{4}-\d{4}_(?P<wave>nowave|wave-P\d)_")
    cases = []
    for run in sorted((CA_RESULTS).glob("*/25bus_*")):
        match = pattern.match(run.name)
        if not match or not run.is_dir():
            continue
        wave = "none" if match["wave"] == "nowave" else match["wave"].removeprefix("wave-")
        networks, tables = {}, {}
        for year in PATHWAY_YEARS:
            year_dir = run / str(year)
            if not year_dir.is_dir():
                continue
            tables[year] = year_dir
            candidates = [year_dir / "network.nc", run / f"network_{year}.nc",
                          run / "networks" / f"{year}.nc"]
            existing = [c for c in candidates if c.exists()]
            networks[year] = existing[0] if existing else candidates[0]
        cases.append(Case("ca", match["policy"], wave, networks, tables))
    return cases


def find_cases(regions):
    """All cases for the requested regions, in a stable order."""
    cases = []
    if "ca" in regions:
        cases += find_ca_cases()
    if "oahu" in regions:
        cases += find_oahu_cases()
    return cases


def energy_type(carrier):
    """Map a PyPSA carrier id to an energy type, raising on anything unrecognised."""
    if carrier not in CARRIER_ENERGY:
        raise KeyError(f"carrier {carrier!r} has no energy type; add it to CARRIER_ENERGY")
    return CARRIER_ENERGY[carrier]


def energy_type_of_nice_name(name):
    """Same, for the nice names used in the California per-year CSVs."""
    if name not in NICE_NAME_ENERGY:
        raise KeyError(f"nice name {name!r} has no energy type; add it to NICE_NAME_ENERGY")
    return NICE_NAME_ENERGY[name]


def natural_earth(name):
    """A Natural Earth layer as a GeoDataFrame, downloaded and cached by cartopy on first use."""
    if name not in _SHAPES:
        path = shpreader.natural_earth(resolution="10m", category="cultural", name=name)
        _SHAPES[name] = gpd.read_file(path)
    return _SHAPES[name]


# ======================================================================================
# 1. Hourly dispatch
# ======================================================================================
def timesteps(index):
    """Plain DatetimeIndex of snapshots, whether or not the network is multi-period."""
    if isinstance(index, pd.MultiIndex):
        return pd.DatetimeIndex(index.get_level_values("timestep"))
    return pd.DatetimeIndex(index)


def region_buses(n, region):
    """Buses inside the modelled region. PyPSA-USA keeps neighbouring states in the same network."""
    if region == "ca" and "reeds_state" in n.buses:
        inside = n.buses.index[n.buses.reeds_state == "CA"]
        if len(inside):
            return inside
    return n.buses.index


def hourly_balance(n, region):
    """Supply and demand by energy type, in MW, for every snapshot.

    Returns
    -------
    balance : DataFrame
        One column per energy type. Positive columns are supply; ``Storage charging`` and
        ``Exports`` are negative. Indexed by local time.
    load : Series
        Regional demand, on the same index.
    """
    buses = region_buses(n, region)
    gens = n.generators[n.generators.bus.isin(buses)]
    stores = n.storage_units[n.storage_units.bus.isin(buses)]

    balance = n.generators_t.p[gens.index].T.groupby(gens.carrier.map(energy_type)).sum().T

    if len(stores):
        power = n.storage_units_t.p[stores.index]
        balance["Storage"] = power.clip(lower=0).sum(axis=1)
        balance["Storage charging"] = power.clip(upper=0).sum(axis=1)

    # Links that cross the regional boundary are imports (into the region) or exports (out of it).
    if len(n.links):
        inbound = n.links[n.links.bus1.isin(buses) & ~n.links.bus0.isin(buses)]
        outbound = n.links[n.links.bus0.isin(buses) & ~n.links.bus1.isin(buses)]
        if len(inbound):
            balance["Imports"] = -n.links_t.p1[inbound.index].sum(axis=1)
        if len(outbound):
            balance["Exports"] = -n.links_t.p0[outbound.index].sum(axis=1)

    load = n.loads_t.p[n.loads.index[n.loads.bus.isin(buses)]].sum(axis=1)
    local = timesteps(balance.index).tz_localize("UTC").tz_convert(REGIONS[region]["tz"])
    balance.index = local.tz_localize(None)
    load.index = balance.index
    return balance, load


def january_window(index):
    """Boolean mask selecting the 10-17 January window from a DatetimeIndex.

    The weather year is taken from the middle of the index rather than its first entry: converting
    UTC snapshots to local time pushes the first few hours into the previous calendar year.
    """
    year = index[len(index) // 2].year
    start = pd.Timestamp(year=year, month=WINDOW_START[0], day=WINDOW_START[1])
    return (index >= start) & (index < start + pd.Timedelta(days=WINDOW_DAYS))


def dispatch_handle(name):
    """Legend swatch for one dispatch series, matching how it is drawn in the stack."""
    if name in TRADE_STYLE:
        return Patch(**TRADE_STYLE[name])
    if "charging" in name:
        return Patch(facecolor=ENERGY_COLOR["Storage"], edgecolor="#2f7d32", hatch=CHARGING_HATCH)
    return Patch(facecolor=ENERGY_COLOR.get(name, "#999999"), edgecolor="none")


def style_trade(poly, name):
    """Hatch an imports or exports band so it does not read as another technology."""
    style = TRADE_STYLE[name]
    poly.set_facecolor(style["facecolor"])
    poly.set_edgecolor(style["edgecolor"])
    poly.set_hatch(style["hatch"])
    poly.set_linewidth(0.0)


def fig_hourly(case, year, show_title=True):
    """Stacked dispatch over the January window: supply above zero, charging and exports below."""
    n = case.network(year)
    if n is None:
        return None
    spec = REGIONS[case.region]
    balance, load = hourly_balance(n, case.region)

    mask = january_window(balance.index)
    if not mask.any():
        print(f"  {case.key}: no snapshots in the {WINDOW_DAYS}-day January window")
        return None
    balance, load = balance[mask] / spec["power_div"], load[mask] / spec["power_div"]
    time = balance.index

    # Split into the positive stack (supply) and the negative stack (charging, exports), each in
    # the canonical order so the colours line up between cases.
    def present(order):
        return [c for c in order if c in balance.columns and balance[c].abs().max() > 1e-4]

    above, below = present(DISPATCH_ORDER), present(["Storage charging", "Exports"])

    fig, ax = plt.subplots(figsize=(10.0, 4.4))
    stacks = ax.stackplot(time, [balance[c].clip(lower=0) for c in above],
                          colors=[ENERGY_COLOR.get(c, "#999999") for c in above], linewidth=0)
    for name, poly in zip(above, stacks):
        if name in TRADE_STYLE:
            style_trade(poly, name)

    if below:
        negatives = ax.stackplot(
            time, [balance[c].clip(upper=0) for c in below],
            colors=[ENERGY_COLOR.get(c.replace(" charging", ""), "#999999") for c in below],
            linewidth=0)
        for name, poly in zip(below, negatives):
            if name in TRADE_STYLE:
                style_trade(poly, name)
            else:
                poly.set_edgecolor("#2f7d32")
                poly.set_hatch(CHARGING_HATCH)
                poly.set_linewidth(0.0)

    ax.plot(time, load, color="#111111", linewidth=1.8, linestyle="--")
    ax.axhline(0, color="#666666", linewidth=0.8)
    pad = (time[-1] - time[0]) * WINDOW_PAD
    ax.set_xlim(time[0] - pad, time[-1] + pad)
    ax.set_ylabel(f"{spec['power_unit']} (below zero: charging and exports)")
    ax.set_xlabel(spec["tz_label"])
    ax.xaxis.set_major_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.grid(True, color="#e4e3df", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(True)
        ax.spines[side].set_color("#cccccc")
    if show_title:
        ax.set_title(f"{spec['name']} {year}: {case.label}", loc="left", fontweight="bold")

    # Legend top-down in the order the bands are stacked bottom-up, then the demand line.
    handles = [dispatch_handle(c) for c in reversed(above)]
    labels = list(reversed(above))
    for name in below:
        handles.append(dispatch_handle(name))
        labels.append("Storage (charging)" if "charging" in name else name)
    handles.append(Line2D([], [], color="#111111", linewidth=1.8, linestyle="--"))
    labels.append(spec["load_label"])
    ax.legend(handles, labels, loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=8.5)
    fig.tight_layout()
    return fig


# ======================================================================================
# 2. Annual system cost Sankey
# ======================================================================================
def flatten_statistic(stat):
    """PyPSA statistics come back per component and, on multi-period networks, per period."""
    if isinstance(stat, pd.DataFrame):
        stat = stat.sum(axis=1)
    return stat.groupby(level=-1).sum()


def oahu_cost_by_energy(case, year):
    """Annual system cost by energy type for one O'ahu pathway run, in $M/yr.

    The pathway is solved myopically: each year's network carries the capacity built in earlier
    steps with its capital cost already committed, i.e. ``capital_cost = 0``. The cost of the
    standing system in `year` is therefore the capital cost newly committed in every step up to
    and including `year`, plus `year`'s own operating cost. This reproduces the
    ``system_cost_musd`` column of ``oahu/pathways.csv`` to the cent.
    """
    total = pd.Series(dtype=float)
    for step in [y for y in PATHWAY_YEARS if y <= year]:
        n = case.network(step)
        if n is None:
            return None
        total = total.add(flatten_statistic(n.statistics.capex(groupby="carrier")), fill_value=0.0)
        if step == year:
            total = total.add(flatten_statistic(n.statistics.opex(groupby="carrier")),
                              fill_value=0.0)
    total.index = [energy_type(c) for c in total.index]
    return total.groupby(level=0).sum() / 1e6


def ca_cost_by_energy(case, year):
    """Annual system cost by energy type for one California run, in $B/yr.

    Unlike the O'ahu pathway, every California year is solved carrying the full capital cost of
    the standing fleet, so that year's ``costs.csv`` already is the annual system cost.
    """
    table_dir = case.table_dir(year)
    if table_dir is None or not (table_dir / "costs.csv").exists():
        return None
    costs = pd.read_csv(table_dir / "costs.csv", index_col=0)
    costs = costs.drop(index="TOTAL", errors="ignore")["total_G$"]
    costs.index = [energy_type_of_nice_name(name) for name in costs.index]
    return costs.groupby(level=0).sum()


def cost_by_energy(case, year):
    """Annual system cost by energy type, in the region's own cost unit."""
    return (oahu_cost_by_energy if case.region == "oahu" else ca_cost_by_energy)(case, year)


def cost_comparison(case_by_key, region, wave):
    """The three bars of one Sankey: least cost, RPS without wave, RPS with wave `wave`."""
    policies = list(REGIONS[region]["policies"])          # [least cost, RPS], in that order
    wanted = [(policies[0], "none"), (policies[1], "none"), (policies[1], wave)]
    bars = []
    for policy, wave_key in wanted:
        case = case_by_key.get(f"{region}_{policy}_{wave_key}")
        if case is None:
            return None
        costs = cost_by_energy(case, PLOT_YEAR)
        if costs is None:
            return None
        bars.append((case, costs))
    return bars


def pool_small_categories(bars):
    """Pool categories that stay small in every bar into "Other", preserving each bar's total.

    Keeping only the categories that are visible somewhere stops the legend filling up with slivers
    -- on O'ahu this is what drops the wave export cables, whose cost is set to zero.
    """
    frame = pd.DataFrame({i: costs for i, (_, costs) in enumerate(bars)}).fillna(0.0)
    cutoff = COST_MIN_SHARE * frame.sum().max()
    keep = [c for c in frame.index
            if c not in COST_ALWAYS_OTHER and c != "Other" and frame.loc[c].max() >= cutoff]
    other = frame.drop(index=keep).sum()
    pooled = frame.loc[keep]
    if other.abs().max() > 0:
        pooled.loc["Other"] = other
    return pooled.reindex([c for c in COST_ORDER if c in pooled.index])


def ribbon(ax, x0, x1, left_low, left_high, right_low, right_high, color):
    """A smooth band joining one bar segment to the matching segment in the next bar."""
    t = np.linspace(0.0, 1.0, 80)
    smooth = 3 * t ** 2 - 2 * t ** 3                       # flat at both ends, as in a Sankey
    ax.fill_between(x0 + (x1 - x0) * t,
                    left_low + (right_low - left_low) * smooth,
                    left_high + (right_high - left_high) * smooth,
                    color=color, alpha=0.22, linewidth=0, zorder=1)


def annotate_delta(ax, x0, x1, left, right, y, spec, up_word, down_word):
    """A horizontal arrow labelled with the change in annual cost between two bars."""
    change = right - left
    text = (f"{up_word if change > 0 else down_word} "
            f"${spec['cost_fmt'].format(abs(change))}{spec['cost_unit']}/yr "
            f"({abs(change) / left * 100:.1f}%)")
    ax.annotate("", xy=(x1, y), xytext=(x0, y),
                arrowprops=dict(arrowstyle="-|>", color="#333333", linewidth=1.2))
    ax.text((x0 + x1) / 2, y + 0.012 * ax.get_ylim()[1], text, ha="center", va="bottom",
            fontsize=9.5)


def fig_cost_sankey(bars, region, wave, show_title=True):
    """Three annual-cost bars joined by Sankey ribbons, with the two headline deltas on top."""
    spec = REGIONS[region]
    pooled = pool_small_categories(bars)
    totals = pooled.sum()
    width, gap = 0.42, 1.0
    centres = np.arange(len(bars)) * gap

    fig, ax = plt.subplots(figsize=(11.0, 6.0))
    ax.set_ylim(0, 1.30 * totals.max())
    ax.set_xlim(centres[0] - 0.62, centres[-1] + 0.62)

    # Bars, bottom to top, with the value written into any segment tall enough to hold it.
    edges = {}
    for i, centre in enumerate(centres):
        bottom = 0.0
        for name in pooled.index:
            value = pooled.loc[name, i]
            edges[(name, i)] = (bottom, max(bottom, bottom + value))
            if value <= 0:
                continue
            ax.bar(centre, value, width, bottom=bottom, color=ENERGY_COLOR.get(name, "#999999"),
                   edgecolor="white", linewidth=0.8, zorder=2)
            if value > COST_LABEL_MIN_SHARE * totals.max():
                ax.text(centre, bottom + value / 2, spec["cost_fmt"].format(value),
                        ha="center", va="center", fontsize=9.5, fontweight="bold", zorder=3,
                        color="white" if name in COST_DARK_FILL else "#111111")
            bottom += value
        ax.text(centre, bottom + 0.02 * totals.max(),
                f"${spec['cost_fmt'].format(bottom)}{spec['cost_unit']}/yr",
                ha="center", va="bottom", fontsize=11, fontweight="bold")

    # Ribbons between neighbouring bars, in the same stacking order as the bars themselves.
    for i in range(len(bars) - 1):
        for name in pooled.index:
            low0, high0 = edges[(name, i)]
            low1, high1 = edges[(name, i + 1)]
            if high0 - low0 <= 0 and high1 - low1 <= 0:
                continue
            ribbon(ax, centres[i] + width / 2, centres[i + 1] - width / 2,
                   low0, high0, low1, high1, ENERGY_COLOR.get(name, "#999999"))

    # The two comparisons the figure exists to make.
    arrow_y = 1.17 * totals.max()
    annotate_delta(ax, centres[0], centres[1], totals[0], totals[1], arrow_y, spec,
                   "clean target adds", "clean target saves")
    annotate_delta(ax, centres[1], centres[2], totals[1], totals[2], arrow_y, spec,
                   "wave adds", "wave saves")

    ax.set_xticks(centres)
    ax.set_xticklabels([f"{case.policy_label}\n{WAVE_LABEL[case.wave]}" for case, _ in bars])
    ax.set_ylabel(f"{PLOT_YEAR} annual system cost (${spec['cost_unit']}/yr)")
    ax.grid(True, axis="y", color="#e4e3df", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", length=0)
    if show_title:
        ax.set_title(f"{spec['name']}: cost of the {PLOT_YEAR} system, {WAVE_LABEL[wave]}",
                     loc="left", fontweight="bold")

    order = list(reversed(pooled.index))
    ax.legend([Patch(facecolor=ENERGY_COLOR.get(c, "#999999")) for c in order], order,
              loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=9)
    fig.tight_layout()
    return fig


# ======================================================================================
# 3. Capacity maps
# ======================================================================================
def capacity_by_bus(n, div):
    """Installed capacity per (bus, energy type), leaving out trade, transmission and shedding."""
    stat = n.statistics.optimal_capacity(components=["Generator", "StorageUnit"],
                                         groupby=["bus", "carrier"], nice_names=False)
    stat = stat.sum(axis=1) if isinstance(stat, pd.DataFrame) else stat
    if "component" in (stat.index.names or []):
        stat = stat.groupby(level=["bus", "carrier"]).sum()
    stat = stat / div

    buses = stat.index.get_level_values("bus")
    energies = pd.Index([energy_type(c) for c in stat.index.get_level_values("carrier")],
                        name="carrier")
    stat = stat.groupby([buses, energies]).sum()
    skip = ["Imports", "Exports", "Load shedding", "Transmission"]
    stat = stat[~stat.index.get_level_values("carrier").isin(skip)]
    return stat[stat > 1e-9]


def corridor_widths(branches, nom, opt, extendable, bins_existing, bins_new, per_unit,
                    widths_existing, widths_new):
    """Existing and new capacity per corridor, binned to a line width.

    Parallel branches between the same pair of buses form one corridor: the whole corridor is drawn
    on its first branch and the others get width zero, so capacity is not counted twice visually.
    """
    if branches.empty:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    corridor = branches.apply(lambda r: tuple(sorted((r.bus0, r.bus1))), axis=1)
    existing = (branches[nom] / per_unit).groupby(corridor).sum()
    new = ((branches[opt] - branches[nom]).clip(lower=0).where(branches[extendable], 0)
           / per_unit).groupby(corridor).sum()
    first = branches.index.to_series().groupby(corridor).first()

    def width_of(value, edges, widths):
        if value <= 0.005 * edges[-1]:
            return 0.0
        return widths[min(np.searchsorted(edges, value, side="left") - 1, len(widths) - 1)]

    w_existing = pd.Series(0.0, index=branches.index)
    w_new = pd.Series(0.0, index=branches.index)
    for key, branch in first.items():
        w_existing[branch] = width_of(existing[key], bins_existing, widths_existing)
        w_new[branch] = width_of(new[key], bins_new, widths_new)
    return w_existing, w_new


def draw_land(ax, spec):
    """White land with grey state (and, for California, county) outlines on a blue ocean."""
    states = natural_earth("admin_1_states_provinces")
    wanted = {f"US-{s}" for s in spec["states"]}
    ax.add_geometries(states[states.iso_3166_2.isin(wanted)].geometry, crs=ccrs.PlateCarree(),
                      facecolor=LAND, edgecolor=BORDER, linewidth=0.6, zorder=0.5)
    if spec["county_state"]:
        counties = natural_earth("admin_2_counties")
        ax.add_geometries(counties[counties.REGION == spec["county_state"]].geometry,
                          crs=ccrs.PlateCarree(), facecolor="none", edgecolor=COUNTY_BORDER,
                          linewidth=0.4, zorder=0.6)
    ax.set_extent(spec["extent"], crs=ccrs.PlateCarree())   # before n.plot.map, so pies scale right


def frame_axes(ax, extent):
    """PyPSA's map turns the axes off; turn them back on with the blue ocean and lat/lon ticks."""
    ax.axis("on")
    ax.set_facecolor(OCEAN)
    span = extent[1] - extent[0]
    ticks = (np.linspace(extent[0], extent[1], 5)[1:-1] if span < 3
             else np.arange(np.ceil(extent[0]), extent[1], 2.0))
    ax.set_xticks(ticks, crs=ccrs.PlateCarree())
    ax.set_yticks(np.linspace(extent[2], extent[3], 4), crs=ccrs.PlateCarree())
    ax.xaxis.set_major_formatter(LongitudeFormatter(number_format=".2f" if span < 3 else ".0f"))
    ax.yaxis.set_major_formatter(LatitudeFormatter(number_format=".2f"))
    ax.tick_params(labelsize=8.5, direction="in", length=4, top=True, right=True)
    ax.set_xlabel("Longitude", fontsize=9.5)
    ax.set_ylabel("Latitude", fontsize=9.5)
    ax.set_extent(extent, crs=ccrs.PlateCarree())


def wave_site_label(bus_name):
    """``hub_OAHU_D`` -> ``Site D``; anything that is not a single letter keeps its own name."""
    tail = bus_name.removeprefix("hub_").split("_")[-1]
    return f"Site {tail}" if len(tail) == 1 else tail


def annotate_wave_sites(ax, n, capacity, spec):
    """Label the wave sites that were built and ring the ones that were not."""
    if "carrier" not in n.buses:
        return
    hubs = n.buses[n.buses.carrier == "wave_hub"]
    if hubs.empty:
        return
    extent = spec["extent"]
    centre = ((extent[0] + extent[1]) / 2, (extent[2] + extent[3]) / 2)
    reach = 0.085 * (extent[1] - extent[0])
    built = capacity.groupby(level="bus").sum()

    for bus, row in hubs.iterrows():
        capacity_here = built.get(bus, 0.0)
        if capacity_here <= 1e-6:
            ax.add_patch(Circle((row.x, row.y), 0.022 * (extent[1] - extent[0]),
                                transform=ccrs.PlateCarree(), facecolor="none",
                                edgecolor=UNDEVELOPED_WAVE, linewidth=1.6,
                                linestyle=(0, (4, 3)), zorder=6))
            continue
        # Push the label radially away from the middle of the map, then fold it back to the other
        # side of the site if that would run it off the edge of the frame.
        offset = np.array([row.x - centre[0], row.y - centre[1]], dtype=float)
        length = np.linalg.norm(offset)
        offset = offset / length * reach if length else np.array([0.0, reach])
        x, y = row.x + offset[0], row.y + offset[1]
        align = "left" if offset[0] > 0 else "right"
        margin = 0.22 * (extent[1] - extent[0])
        if align == "left" and x > extent[1] - margin:
            x, align = row.x - reach, "right"
        elif align == "right" and x < extent[0] + margin:
            x, align = row.x + reach, "left"
        y = min(max(y, extent[2] + 0.06 * (extent[3] - extent[2])),
                extent[3] - 0.06 * (extent[3] - extent[2]))
        ax.text(x, y, f"{wave_site_label(bus)}\n{capacity_here:,.0f} {spec['cap_unit']}",
                ha=align, va="center", fontsize=9.5, fontweight="bold", linespacing=1.2,
                zorder=7, transform=ccrs.PlateCarree())


def bin_labels(edges):
    return [f"{a:g} - {b:g}" for a, b in zip(edges[:-1], edges[1:])]


def add_transmission_legend(ax, widths_existing, bins_existing, widths_new, bins_new, spec):
    """The two-column transmission key, drawn inside the map as in the published figures."""
    x, y = spec["legend_anchor"]
    ax.text(x + 0.21, y, f"Transmission ({spec['tx_unit']})", transform=ax.transAxes,
            ha="center", va="top", fontsize=10.5, zorder=8)
    ax.plot([x - 0.01, x + 0.43], [y - 0.034, y - 0.034], transform=ax.transAxes,
            color="#333333", linewidth=1.0, linestyle=(0, (1, 2)), zorder=8)
    add_legend_lines(ax, widths_existing, bin_labels(bins_existing),
                     patch_kw=dict(color=EXISTING_TX),
                     legend_kw=dict(loc="upper left", bbox_to_anchor=(x, y - 0.05), frameon=False,
                                    fontsize=9, title="Existing", title_fontsize=10,
                                    handlelength=1.8, alignment="left"))
    add_legend_lines(ax, widths_new, bin_labels(bins_new),
                     patch_kw=dict(color=NEW_TX, alpha=NEW_TX_ALPHA),
                     legend_kw=dict(loc="upper left", bbox_to_anchor=(x + 0.22, y - 0.05),
                                    frameon=False, fontsize=9, title="New", title_fontsize=10,
                                    handlelength=1.8, alignment="left"))


def two_significant(value):
    return float(f"{value:.2g}") if value > 0 else 0.0


def add_size_legend(ax, fig, totals, area_per_unit, spec):
    """Three reference circles showing how pie area maps to installed capacity."""
    refs = sorted({two_significant(totals.max() / 50), two_significant(totals.max() / 7),
                   two_significant(totals.max())} - {0.0})
    fig.canvas.draw()
    extent = spec["extent"]
    points_per_degree = ax.get_window_extent().width * 72 / fig.dpi / (extent[1] - extent[0])
    radii = [np.sqrt(v * area_per_unit) * points_per_degree for v in refs]
    font = 8.5
    spacing = (1.2 * max(a + b for a, b in zip(radii[:-1], radii[1:])) + 4) if len(radii) > 1 else 10
    add_legend_circles(ax, [v * area_per_unit for v in refs], [f"{v:,g}" for v in refs],
                       patch_kw=dict(facecolor=SIZE_CIRCLE, edgecolor="#b5b5b5"),
                       legend_kw=dict(loc="lower left", bbox_to_anchor=spec["size_anchor"],
                                      frameon=False, fontsize=font,
                                      labelspacing=max(spacing / font - 0.7, 0.8),
                                      handletextpad=radii[-1] / font, borderpad=0.6,
                                      title=f"Total Installed Capacity ({spec['cap_unit']})",
                                      title_fontsize=9.5, alignment="left"))


def fig_map(case, year, show_title=True):
    """Installed capacity as a pie at every bus, over existing and newly built transmission."""
    n = case.network(year)
    if n is None:
        return None
    spec = REGIONS[case.region]
    capacity = capacity_by_bus(n, spec["cap_div"])
    if capacity.empty:
        print(f"  {case.key}: no capacity to draw")
        return None
    totals = capacity.groupby(level="bus").sum()
    area_per_unit = spec["pie_rmax"] ** 2 / totals.max()      # PyPSA pie radius = sqrt(bus_size)

    bins_existing, bins_new = spec["tx_bins"]
    widths_existing = [1.2 + 1.5 * i for i in range(len(bins_existing) - 1)]
    widths_new = [2.5 + 1.6 * i for i in range(len(bins_new) - 1)]
    links = n.links[~n.links.carrier.isin(["imports", "exports", "unspecified_imports"])]
    link_e, link_n = corridor_widths(links, "p_nom", "p_nom_opt", "p_nom_extendable",
                                     bins_existing, bins_new, spec["tx_per"],
                                     widths_existing, widths_new)
    line_e, line_n = corridor_widths(n.lines, "s_nom", "s_nom_opt", "s_nom_extendable",
                                     bins_existing, bins_new, spec["tx_per"],
                                     widths_existing, widths_new)
    spread = lambda w, index: w.reindex(index).fillna(0.0) if len(index) else 0
    link_e, link_n = spread(link_e, n.links.index), spread(link_n, n.links.index)
    line_e, line_n = spread(line_e, n.lines.index), spread(line_n, n.lines.index)

    fig, ax = plt.subplots(figsize=spec["figsize"], subplot_kw={"projection": ccrs.PlateCarree()})
    draw_land(ax, spec)

    common = dict(ax=ax, geomap=False, boundaries=spec["extent"], auto_scale_branches=True)
    n.plot.map(bus_size=0, bus_alpha=0, line_width=line_e, link_width=link_e,
               line_color=EXISTING_TX, link_color=EXISTING_TX, **common)
    n.plot.map(bus_size=capacity * area_per_unit, bus_color=ENERGY_COLOR,
               line_width=line_n, link_width=link_n, line_color=NEW_TX, link_color=NEW_TX,
               line_alpha=NEW_TX_ALPHA, link_alpha=NEW_TX_ALPHA, **common)
    for collection in ax.collections:       # PyPSA draws every pie in one collection, at zorder 5
        if isinstance(collection, PatchCollection) and collection.get_zorder() == 5:
            collection.set_edgecolor(PIE_EDGE)
            collection.set_linewidth(0.45)

    frame_axes(ax, spec["extent"])
    annotate_wave_sites(ax, n, capacity, spec)
    if len(n.links) or len(n.lines):      # the no-wave O'ahu runs are a single bus with no branches
        add_transmission_legend(ax, widths_existing, bins_existing, widths_new, bins_new, spec)
    add_size_legend(ax, fig, totals, area_per_unit, spec)
    if show_title:
        ax.set_title(f"{spec['name']} {year}: {case.label}", fontsize=10.5)
    return fig


# ======================================================================================
# 4. Shared colour key
# ======================================================================================
def fig_legend():
    """The standalone energy-type colour key, four swatches per row."""
    columns = 4
    rows = int(np.ceil(len(LEGEND_ORDER) / columns))
    fig, ax = plt.subplots(figsize=(11.6, 0.78 * rows + 0.2))
    ax.set_xlim(0, columns)
    ax.set_ylim(rows, 0)
    ax.axis("off")

    for i, name in enumerate(LEGEND_ORDER):
        x, y = i % columns + 0.06, i // columns + 0.2
        # A square with its top-left corner sliced off, as in the published colour key.
        shape = [(x, y + 0.5), (x, y + 0.26), (x + 0.34, y), (x + 0.34, y + 0.5)]
        dashed = name == "Undeveloped Wave"
        ax.add_patch(Polygon(shape, closed=True,
                             facecolor="none" if dashed else ENERGY_COLOR[name],
                             edgecolor=UNDEVELOPED_WAVE if dashed else "#333333",
                             linestyle=(0, (4, 3)) if dashed else "solid",
                             linewidth=1.6 if dashed else 0.6))
        ax.text(x + 0.44, y + 0.26, name, ha="left", va="center", fontsize=12.5)
    fig.tight_layout()
    return fig


# ======================================================================================
# Driver
# ======================================================================================
def save(fig, path, dpi):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"  wrote {path.relative_to(ROOT) if ROOT in path.parents else path}")


def report_missing(missing):
    """Say once, clearly, which networks were not found, rather than failing on each case."""
    if not missing:
        return
    print(f"  skipped {len(missing)} case(s) with no solved network in this folder:")
    for case in missing:
        print(f"    {case.key}: expected {case.network_path(PLOT_YEAR)}")


def make_hourly(cases, out, dpi, show_title):
    print(f"Hourly dispatch, {WINDOW_DAYS} days from {WINDOW_START[1]} January, {PLOT_YEAR}")
    missing = []
    for case in cases:
        if case.network_path(PLOT_YEAR) is None or not case.network_path(PLOT_YEAR).exists():
            missing.append(case)
            continue
        fig = fig_hourly(case, PLOT_YEAR, show_title)
        if fig is not None:
            save(fig, out / "hourly" / f"{case.key}_{PLOT_YEAR}_hourly_january.png", dpi)
    report_missing(missing)


def make_maps(cases, out, dpi, show_title):
    print(f"Capacity maps, {PLOT_YEAR}")
    missing = []
    for case in cases:
        if case.network_path(PLOT_YEAR) is None or not case.network_path(PLOT_YEAR).exists():
            missing.append(case)
            continue
        fig = fig_map(case, PLOT_YEAR, show_title)
        if fig is not None:
            save(fig, out / "maps" / f"{case.key}_{PLOT_YEAR}_capacity_map.png", dpi)
    report_missing(missing)


def make_sankeys(cases, out, dpi, show_title):
    print(f"Annual system cost, {PLOT_YEAR}")
    by_key = {case.key: case for case in cases}
    for region in [r for r in REGIONS if any(c.region == r for c in cases)]:
        for wave in WAVE_KEYS[1:]:
            bars = cost_comparison(by_key, region, wave)
            if bars is None:
                print(f"  {region} {wave}: needs the least-cost, RPS and RPS+{wave} runs; skipped")
                continue
            fig = fig_cost_sankey(bars, region, wave, show_title)
            save(fig, out / "sankey" / f"{region}_cost_sankey_{wave}_{PLOT_YEAR}.png", dpi)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", choices=["ca", "oahu", "all"], default="all",
                        help="which model to plot (default: all)")
    parser.add_argument("--kind", choices=["hourly", "sankey", "maps", "legend", "all"],
                        default="all", help="which figure family to draw (default: all)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help=f"output directory (default: {DEFAULT_OUT.name}/ next to this script)")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI,
                        help=f"resolution of the saved PNGs (default: {DEFAULT_DPI})")
    parser.add_argument("--no-titles", action="store_true",
                        help="leave the titles off, for figures going into a document")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    logging.disable(logging.WARNING)                 # PyPSA is chatty about version mismatches
    regions = list(REGIONS) if args.region == "all" else [args.region]
    cases = find_cases(regions)
    if not cases:
        sys.exit(f"no cases found under {ROOT}; is this the Results folder?")
    print(f"{len(cases)} case(s) found: " + ", ".join(case.key for case in cases))
    show_title = not args.no_titles

    if args.kind in ("hourly", "all"):
        make_hourly(cases, args.out, args.dpi, show_title)
    if args.kind in ("sankey", "all"):
        make_sankeys(cases, args.out, args.dpi, show_title)
    if args.kind in ("maps", "all"):
        make_maps(cases, args.out, args.dpi, show_title)
    if args.kind in ("legend", "all"):
        save(fig_legend(), args.out / "legend_energy_types.png", args.dpi)


if __name__ == "__main__":
    main()
