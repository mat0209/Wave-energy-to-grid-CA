"""Helpers for the California scenario notebook (2035 or 2040).

Loads the prepared PyPSA-USA network, applies scenario parameters, solves it
with PyPSA-USA's own `solve_network.py` (same constraints as Snakemake), and
builds result tables and figures.
"""

import contextlib
import logging
import os
import re
import resource
import sys
import time
import warnings
from pathlib import Path
from types import SimpleNamespace

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pypsa
import xarray as xr
import yaml

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", message="Coordinates across variables not equal")

ROOT = Path(__file__).resolve().parents[1]  # repo root
REPO = Path(os.environ.get("PYPSA_USA_DIR", ROOT / "pypsa-usa"))  # PyPSA-USA submodule
WORKFLOW = REPO / "workflow"
OUTPUTS = ROOT / "outputs"

# base/ holds the Snakemake-built networks (refresh with scripts/update_base.py)
BASE = ROOT / "base"
YEARS = [2035, 2040]  # model years with a prepared single-year network in base/
DEFAULT_YEAR = 2035   # runs saved before the year option existed are 2035

# Multi-period networks: 25 nodes, 2030 / 2040 / 2045 investment periods, solved myopically (notebooks/ca_pathway.py)
PATHWAY_NETWORKS = {
    "pathway25": (BASE / "network_pathway_hybrid25.nc", BASE / "config_pathway_hybrid25.yaml"),
    # same, with transmission expansion up to 1.25x today's line volume (ll: v1.25)
    "pathway25_lv125": (BASE / "network_pathway_hybrid25_lv1.25.nc", BASE / "config_pathway_hybrid25_lv1.25.yaml"),
}


def network_files(network: str, year: int = DEFAULT_YEAR) -> tuple[Path, Path]:
    """Prepared network and merged Snakemake config.

    Single-year: "zones4" (4 ReEDS zones) or "hybrid25" (25 nodes, the base), one file per year in YEARS.
    Pathway networks hold all their years in one file, so `year` is ignored for them.
    """
    if network in PATHWAY_NETWORKS:
        return PATHWAY_NETWORKS[network]
    suffix = "" if network == "zones4" else f"_{network}"
    return BASE / f"network_{year}{suffix}.nc", BASE / f"config_{year}{suffix}.yaml"


# Prepared networks a scenario can start from (single-year ones at DEFAULT_YEAR): name -> (network, config)
NETWORKS = {name: network_files(name) for name in ("zones4", "hybrid25", *PATHWAY_NETWORKS)}
SOLVE_TIME = {"zones4": "2-4 min", "hybrid25": "~15 min, close other heavy apps", "pathway25": "~45 min (3 years)",
              "pathway25_lv125": "~1-2 h (3 years)"}
BUSES = {"zones4": 4, "hybrid25": 25, "pathway25": 25, "pathway25_lv125": 25}  # California buses, for scenario names
GEO = BASE / "geo"

sys.path.insert(0, str(WORKFLOW / "scripts"))
import solve_network as sn  # noqa: E402

import wave_power  # noqa: E402  (notebooks/wave_power.py)

# Solver override without touching the configs: CA_SOLVER=highs uses the config's `highs-default` options
# (no Gurobi license needed, but much slower). Unset = the config's solver (Gurobi).
# For HiGHS, crossover is switched on: without it the IPM solution can fail to map back through presolve
# on zones4 (HiGHS model status "Unknown", junk dispatch). CA_SOLVER_THREADS sets the thread count.
SOLVER_OVERRIDE = os.environ.get("CA_SOLVER")
SOLVER_THREADS = os.environ.get("CA_SOLVER_THREADS")
SOLVER_OPTIONS = os.environ.get("CA_SOLVER_OPTIONS")

with open(network_files("zones4")[1]) as f:
    CONFIG = yaml.safe_load(f)

OPTS = [o for o in CONFIG["wildcards"]["opts"].split("-") if o]
if CONFIG["wildcards"]["sector"] != "E":
    OPTS.append("sector")

# Values the Snakemake base network was built with; the notebook overrides them per scenario.
BASE_PARAMS = {
    "export_price": CONFIG["electricity"]["exports"]["costs"],
    "import_price": CONFIG["electricity"]["imports"]["costs"],
    "erm_margin": CONFIG["electricity"]["erm"]["all"],
}

plt.rcParams.update({
    "figure.dpi": 110,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.color": "#e6e6e6",
    "grid.linewidth": 0.6,
    "axes.axisbelow": True,
    "font.size": 10,
})


@contextlib.contextmanager
def quiet():
    """Silence PyPSA/linopy warnings while loading/solving (the solver log still goes to solver.log)."""
    logging.disable(logging.WARNING)
    try:
        yield
    finally:
        logging.disable(logging.NOTSET)


def load(path) -> pypsa.Network:
    with quiet():
        return pypsa.Network(path)


# ---------------------------------------------------------------------------
# Scenario: parameters -> network -> solve
# ---------------------------------------------------------------------------


# Renewable policy. Eligible carriers count toward the "annual"/"hourly" targets and stay on in "strict" mode,
# in California and as out-of-state contracted resources on the import buses. Add "wave" here once it exists
# under another carrier name.
RENEWABLE_CARRIERS = ["solar", "onwind", "offwind_floating", "geothermal", "biomass", "hydro", "wave"]
FOSSIL_CARRIERS = ["CCGT", "CCGT-95CCS", "OCGT", "coal", "oil", "waste", "unspecified_imports"]
RENEWABLE_DEFAULTS = {"renewables": None, "renewable_share": 1.0, "nuclear_counts": False}


def normalize_params(params: dict) -> dict:
    """Fill the renewable-policy defaults and drop the keys that have no effect.

    With renewables=None the result has the same keys as before the option existed, so cached
    results and the Snakemake reproduction check stay valid.
    """
    p = normalize_nuclear(params)
    if p.get("wave"):
        p["wave"] = wave_power.wave_settings(p)  # store every wave setting, so a change re-solves
    else:
        p.pop("wave", None)
    p = {**p, **{k: v for k, v in RENEWABLE_DEFAULTS.items() if k not in p}}
    mode = p["renewables"]
    if mode is None:
        return {k: v for k, v in p.items() if k not in RENEWABLE_DEFAULTS}
    if mode not in ("annual", "hourly", "strict"):
        raise ValueError(f"renewables must be None, 'annual', 'hourly' or 'strict', got {mode!r}")
    if mode == "strict":
        p.pop("renewable_share")
    return p


def normalize_nuclear(params: dict) -> dict:
    """new_nuclear defaults to False and is only written to parameters.yaml when True.

    The base case builds no new nuclear, so blocking it there changes nothing and its cache stays valid.
    """
    p = dict(params)
    if not p.get("new_nuclear", False):
        p.pop("new_nuclear", None)
    return p


def eligible_carriers(params: dict) -> list:
    return RENEWABLE_CARRIERS + (["nuclear"] if params.get("nuclear_counts") else [])


def apply_params(n: pypsa.Network, params: dict) -> None:
    """Write scenario parameters into a freshly loaded base network."""
    exports = n.links.index[n.links.carrier == "exports"]
    n.links.loc[exports, "marginal_cost"] = -float(params["export_price"])  # negative: exporting earns money

    imports = n.generators.index[n.generators.carrier == "unspecified_imports"]
    n.generators.loc[imports, "marginal_cost"] = float(params["import_price"])

    if not params.get("new_nuclear", False):
        # California bans new nuclear plants (1976 moratorium): keep only existing units (Diablo Canyon, the
        # Palo Verde contract). New-build candidates are the extendable nuclear generators starting at p_nom = 0.
        new = n.generators.index[(n.generators.carrier == "nuclear") & n.generators.p_nom_extendable
                                 & (n.generators.p_nom == 0)]
        n.generators.loc[new, "p_nom_max"] = 0.0

    if params.get("renewables") == "strict":
        # Switch off every non-eligible generator (fossil, unspecified imports, and nuclear unless it counts).
        # Making them extendable with p_nom_max = 0 retires them (p_nom_opt = 0), so they also give no
        # capacity to the reserve margin, and the capacity table still shows them as retired.
        off_carriers = FOSSIL_CARRIERS + ([] if params.get("nuclear_counts") else ["nuclear"])
        off = n.generators.index[n.generators.carrier.isin(off_carriers)]
        n.generators.loc[off, "p_nom_extendable"] = True
        n.generators.loc[off, ["p_nom_min", "p_nom_max"]] = 0.0

    if params.get("wave"):
        wave_power.add_wave(n, params)


def add_annual_renewable_constraint(n: pypsa.Network, params: dict) -> None:
    """Eligible generation minus exports >= share x California load, over the year (energy-weighted).

    Exports are subtracted so that renewable power sold out of state does not count toward California's
    target. With share = 1.0, fossil + unspecified imports can then cover at most the storage and
    transmission losses over the year, but single hours can still run on gas if other hours compensate.
    """
    m = n.model
    sns = m["Generator-p"].indexes["snapshot"]  # only this period's snapshots in a myopic pathway
    w = n.snapshot_weightings.generators.loc[sns]
    w_da = xr.DataArray(w.values, coords={"snapshot": sns}, dims="snapshot")

    gens = n.generators.index[n.generators.carrier.isin(eligible_carriers(params))]
    exports = n.links.index[(n.links.carrier == "exports") & n.links.bus0.isin(ca_buses(n))]
    loads = n.loads.index[ca_mask(n, "loads")]
    load_mwh = float(n.get_switchable_as_dense("Load", "p_set").loc[sns, loads].sum(axis=1).mul(w).sum())

    lhs = (m["Generator-p"].sel(name=gens) * w_da).sum()
    if len(exports):
        lhs = lhs - (m["Link-p"].sel(name=exports) * w_da).sum()
    share = float(params["renewable_share"])
    m.add_constraints(lhs >= share * load_mwh, name="GlobalConstraint-CA_renewable_share")
    logging.getLogger(__name__).info(f"CA renewable target: {share:.0%} of {load_mwh / 1e6:.1f} TWh")


def add_hourly_renewable_constraint(n: pypsa.Network, params: dict) -> None:
    """Hourly matching ("24/7 carbon-free energy"): sum_t min(clean_t, load_t) >= share x annual CA load.

    clean_t = eligible generation + storage discharge - storage charging - exports, in hour t. A surplus in
    one hour does not make up for a deficit in another. Charging counts against the hour it happens in, so
    gas power stored in a battery is not counted as clean when the battery discharges. The min() is a
    variable matched_t <= clean_t and <= load_t; it can go negative, e.g. when batteries charge from gas.
    """
    m = n.model
    sns = m["Generator-p"].indexes["snapshot"]
    w = n.snapshot_weightings.generators.loc[sns]
    w_da = xr.DataArray(w.values, coords={"snapshot": sns}, dims="snapshot")

    gens = n.generators.index[n.generators.carrier.isin(eligible_carriers(params))]
    stores = n.storage_units.index[ca_mask(n, "storage_units")]
    exports = n.links.index[(n.links.carrier == "exports") & n.links.bus0.isin(ca_buses(n))]
    loads = n.loads.index[ca_mask(n, "loads")]
    load_t = n.get_switchable_as_dense("Load", "p_set").loc[sns, loads].sum(axis=1)

    clean = m["Generator-p"].sel(name=gens).sum("name")
    if len(stores):
        clean = clean + m["StorageUnit-p_dispatch"].sel(name=stores).sum("name")
        clean = clean - m["StorageUnit-p_store"].sel(name=stores).sum("name")
    if len(exports):
        clean = clean - m["Link-p"].sel(name=exports).sum("name")

    upper = xr.DataArray(load_t.values, coords={"snapshot": sns}, dims="snapshot")
    matched = m.add_variables(lower=0, upper=upper, name="CA_hourly_matched")  # >= 0: unbounded stalled Gurobi
    m.add_constraints(matched - clean <= 0, name="CA_hourly_matched_le_clean")
    share = float(params["renewable_share"])
    load_mwh = float((load_t * w).sum())
    m.add_constraints((matched * w_da).sum() >= share * load_mwh, name="GlobalConstraint-CA_hourly_renewable_share")
    logging.getLogger(__name__).info(f"CA hourly-matched target: {share:.0%} of {load_mwh / 1e6:.1f} TWh")


RENEWABLE_CONSTRAINTS = {"annual": add_annual_renewable_constraint, "hourly": add_hourly_renewable_constraint}


def solve(n: pypsa.Network, params: dict, log_path: Path, network: str = "zones4", year: int = DEFAULT_YEAR,
          extra_fn=None) -> pypsa.Network:
    """Solve exactly like the Snakemake solve_network rule, with scenario overrides in the config.

    extra_fn(n, snapshots), if given, replaces the renewable-target constraint (used by the myopic pathway,
    whose target changes by year). The config's `foresight` decides perfect vs myopic.
    """
    config = yaml.safe_load(network_files(network, year)[1].read_text())
    config["electricity"]["erm"] = {"all": float(params["erm_margin"])}
    solving = config["solving"]
    if SOLVER_OPTIONS:  # e.g. CA_SOLVER_OPTIONS=gurobi-numeric-focus (a set in the config's solver_options)
        solving["solver"]["options"] = SOLVER_OPTIONS
        solving["solver_options"][SOLVER_OPTIONS].pop("name", None)  # a label, not a Gurobi parameter
    if SOLVER_OVERRIDE:
        solving["solver"] = {"name": SOLVER_OVERRIDE, "options": f"{SOLVER_OVERRIDE}-default"}
        opts = solving["solver_options"][f"{SOLVER_OVERRIDE}-default"]
        if SOLVER_OVERRIDE == "highs":
            opts["run_crossover"] = "on"
        if SOLVER_THREADS:
            opts["threads"] = int(SOLVER_THREADS)
    # solve_network.py reads a global `snakemake` object; give it the fields it uses.
    sn.snakemake = SimpleNamespace(
        params=SimpleNamespace(solving=solving, foresight=config["foresight"]),
        input=SimpleNamespace(interface_limits=config["electricity"]["transmission_interface_limits"]),
        config=config,
    )
    np.random.seed(solving["options"].get("seed", 123))

    # solve_network() passes the module-level extra_functionality to PyPSA; wrap it to add our constraint.
    original_extra = sn.extra_functionality
    add_target = RENEWABLE_CONSTRAINTS.get(params.get("renewables"))
    if extra_fn:
        def extra(n, snapshots):
            original_extra(n, snapshots)
            extra_fn(n, snapshots)
        sn.extra_functionality = extra
    elif add_target:
        def extra(n, snapshots):
            original_extra(n, snapshots)
            add_target(n, params)
        sn.extra_functionality = extra
    try:
        with contextlib.chdir(WORKFLOW), quiet():  # config paths are relative to workflow/
            n = sn.prepare_network(n, solving["options"])
            sn.solve_network(
                n, config=config, solving=solving, opts=OPTS, log_fn=str(log_path), log_to_console=False, progress=False
            )
            if "ERM" in OPTS:
                sn.store_ERM_duals(n)
    finally:
        sn.extra_functionality = original_extra
    # quiet() hides solve_network's warning for a non-optimal solve. Check the termination condition too:
    # linopy can report status "ok" when HiGHS ends with model status "Unknown".
    status = str(getattr(n.model, "status", "ok"))
    condition = str(getattr(n.model, "termination_condition", "optimal"))
    if hasattr(n, "status_by_period"):  # myopic: solve_network checked every year (near-optimal allowed)
        condition = "optimal"
    if status != "ok" or condition != "optimal":
        raise RuntimeError(f"Solve finished with status '{status}' / '{condition}'; see {log_path}")
    return n


def peak_ram_gb() -> float:
    """Peak memory of this Python process since it started (restart the kernel for a clean reading)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1e9 if sys.platform == "darwin" else peak / 1e6  # bytes on macOS, kB on Linux


def _number(x) -> str:
    return f"{x:g}" if isinstance(x, (int, float)) else re.sub(r"[^a-z0-9]+", "-", str(x).lower()).strip("-")


def scenario_name(params: dict, network: str, tag: str | None = None, year: int = DEFAULT_YEAR) -> str:
    """Output folder name: {buses}bus_{policy}_{year}, then one tag per setting that differs from the default.

    policy: "base" (no renewable target) or e.g. "re100-annual", "re95-hourly", "re100-strict".
    Tags: "nuc" (nuclear counts as clean), "newnuc" (new nuclear allowed), "exp50" / "imp70" (export /
    import price in $/MWh), "erm10" (reserve margin in %), then the free `tag` (e.g. "wave").
    """
    p = normalize_params(params)
    mode = p.get("renewables")
    if mode is None:
        policy = "base"
    else:
        share = 1.0 if mode == "strict" else p["renewable_share"]
        policy = f"re{share * 100:g}-{mode}"
    parts = [f"{BUSES[network]}bus", policy, str(year)]
    if p.get("nuclear_counts"):
        parts.append("nuc")
    if p.get("new_nuclear"):
        parts.append("newnuc")
    if p["export_price"] != BASE_PARAMS["export_price"]:
        parts.append("exp" + _number(p["export_price"]))
    if p["import_price"] != BASE_PARAMS["import_price"]:
        parts.append("imp" + _number(p["import_price"]))
    if p["erm_margin"] != BASE_PARAMS["erm_margin"]:
        parts.append("erm" + _number(round(p["erm_margin"] * 100, 1)))
    if p.get("wave"):
        parts.append("wave-" + _number(p["wave"]["cost_scenario"]))
    if tag:
        parts.append(_number(tag))
    return "_".join(parts)


def run_scenario(name: str, params: dict, force: bool = False, network: str = "zones4", year: int = DEFAULT_YEAR) -> pypsa.Network:
    """Solve a scenario (or load it from outputs/<name>/ if it was solved with the same parameters)."""
    out = OUTPUTS / name
    out.mkdir(parents=True, exist_ok=True)
    path, params_path = out / "network.nc", out / "parameters.yaml"
    params = normalize_params(params)
    if network != "zones4":
        params = {**params, "network": network}
    if year != DEFAULT_YEAR:  # 2035 runs keep their saved parameters (and cache)
        params = {**params, "year": year}

    if path.exists() and not force and params_path.exists():
        saved = yaml.safe_load(params_path.read_text())
        if saved == params:
            print(f"[{name}] loading cached result (same parameters)")
            return load(path)
        print(f"[{name}] parameters changed since the last run -> re-solving")

    print(f"[{name}] solving ({SOLVE_TIME[network]})...")
    start = time.time()
    n = load(network_files(network, year)[0])
    apply_params(n, params)
    n = solve(n, params, out / "solver.log", network, year)
    stats = {"network": network, "year": year, "solve_minutes": round((time.time() - start) / 60, 1), "peak_ram_GB": round(peak_ram_gb(), 1)}
    with quiet():
        n.export_to_netcdf(path)
    params_path.write_text(yaml.safe_dump(params, sort_keys=False))
    (out / "run_stats.yaml").write_text(yaml.safe_dump(stats, sort_keys=False))
    print(f"[{name}] solved in {stats['solve_minutes']} min, peak RAM {stats['peak_ram_GB']} GB, objective {n.objective:,.0f} $")
    return n


def check_against_snakemake(n: pypsa.Network, params: dict, network: str = "zones4", year: int = DEFAULT_YEAR) -> None:
    """With the base parameters, the notebook must reproduce the Snakemake solve (4-zone 2035 network only)."""
    if network != "zones4" or year != DEFAULT_YEAR:
        print(f"No Snakemake reference for network '{network}' in {year}: skipping the reproduction check.")
        return
    if normalize_params(params) != BASE_PARAMS:
        print(f"Parameters differ from the Snakemake base ({BASE_PARAMS}): skipping the reproduction check.")
        return
    ref = yaml.safe_load((BASE / "snakemake_reference.yaml").read_text())
    rel = abs(n.objective - ref["objective"]) / abs(ref["objective"])
    snk_cap = pd.Series(ref["capacity_GW"])
    diff = _capacity_by_carrier(n).sub(snk_cap, fill_value=0).abs().max()
    print(f"objective  notebook: {n.objective:,.0f} $   snakemake: {ref['objective']:,.0f} $   rel. diff: {rel:.2e}")
    print(f"max capacity difference: {diff:.2f} GW")
    assert rel < 1e-4 and diff < 0.1, "Notebook does not reproduce the Snakemake solve"
    print("OK: notebook reproduces the Snakemake result")


def _capacity_by_carrier(n):
    return pd.concat([
        n.generators.groupby("carrier").p_nom_opt.sum(),
        n.storage_units.groupby("carrier").p_nom_opt.sum(),
    ]).div(1e3)


# ---------------------------------------------------------------------------
# Labels, colors, scope
# ---------------------------------------------------------------------------

NICE_FALLBACK = {"unspecified_imports": "Unspecified Imports", "imports": "Imports", "exports": "Exports"}
COLOR_FALLBACK = {"unspecified_imports": "#c48be3", "imports": "#9f2ad5", "exports": "#B79B48"}
COLOR_OVERRIDE = {"PHS": "#6ec6d9"}  # PyPSA-USA gives PHS the same teal as hydro
TZ = "Etc/GMT+8"  # snapshots are UTC; figures use Pacific Standard Time (UTC-8, no DST so 3h blocks stay aligned)

STACK_ORDER = [
    "nuclear", "geothermal", "biomass", "hydro", "coal", "oil", "CCGT-95CCS", "CCGT", "OCGT",
    "wave", "onwind", "offwind_floating", "solar", "imports",
    "battery", "4hr_battery_storage", "8hr_battery_storage", "PHS",
]


def nice(n, carrier):
    name = n.carriers.nice_name.get(carrier, "")
    return name if isinstance(name, str) and name else NICE_FALLBACK.get(carrier, carrier)


def color(n, carrier):
    if carrier in COLOR_OVERRIDE:
        return COLOR_OVERRIDE[carrier]
    c = n.carriers.color.get(carrier, "")
    return c if isinstance(c, str) and c else COLOR_FALLBACK.get(carrier, "#999999")


def local_time(index):
    return pd.DatetimeIndex(index.get_level_values("timestep")).tz_localize("UTC").tz_convert(TZ)


def ca_buses(n):
    return n.buses.index[n.buses.reeds_state == "CA"]


def ca_nodes(n):
    """California grid nodes for maps and price tables: CA buses without the offshore wave hubs."""
    return n.buses.index[(n.buses.reeds_state == "CA") & (n.buses.carrier != "wave_hub")]


def ca_mask(n, component):
    return getattr(n, component).bus.isin(ca_buses(n))


def weights(n):
    return n.snapshot_weightings.generators


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def capacity_table(n):
    """Existing = p_nom before the solve, optimal = p_nom_opt; built/retired are computed per asset."""
    df = pd.concat([
        n.generators[["carrier", "p_nom", "p_nom_opt"]],
        n.storage_units[["carrier", "p_nom", "p_nom_opt"]],
    ])
    df["built"] = (df.p_nom_opt - df.p_nom).clip(lower=0)
    df["retired"] = (df.p_nom - df.p_nom_opt).clip(lower=0)
    t = df.groupby("carrier")[["p_nom", "p_nom_opt", "built", "retired"]].sum() / 1e3
    t.columns = ["existing_GW", "optimal_GW", "built_GW", "retired_GW"]
    t.index = [nice(n, c) for c in t.index]
    return t[t.abs().sum(axis=1) > 0.01].sort_values("optimal_GW", ascending=False).round(2)


def production_table(n):
    w = weights(n)
    gen = n.generators_t.p.mul(w, axis=0).sum().groupby(n.generators.carrier).sum()
    dis = n.storage_units_t.p.clip(lower=0).mul(w, axis=0).sum().groupby(n.storage_units.carrier).sum()
    t = pd.concat([gen, dis]).div(1e6).rename("TWh").to_frame()
    t.index = [nice(n, c) for c in t.index]
    t = t[t.TWh.abs() > 0.01].sort_values("TWh", ascending=False)
    t["share_%"] = (100 * t.TWh / t.TWh.sum()).round(1)
    return t.round(2)


def cost_table(n):
    capex = n.statistics.capex(groupby="carrier").sum(axis=1)
    opex = n.statistics.opex(groupby="carrier").sum(axis=1)
    t = pd.DataFrame({"capex_G$": capex, "opex_G$": opex}).fillna(0).groupby(level="carrier").sum() / 1e9
    t["total_G$"] = t.sum(axis=1)
    t = t[t.abs().sum(axis=1) > 1e-3].sort_values("total_G$", ascending=False)
    t.loc["TOTAL"] = t.sum()
    return t.round(3)


def emissions_table(n):
    w = weights(n)
    g = n.generators
    ef = g.carrier.map(n.carriers.co2_emissions).fillna(0) / g.efficiency
    mt = n.generators_t.p.mul(w, axis=0).sum().mul(ef).div(1e6)
    where = np.where(ca_mask(n, "generators"), "in-state", "out-of-state / imports")
    t = mt.groupby([where, g.carrier.map(lambda c: nice(n, c))]).sum()
    return t[t.abs() > 1e-3].rename("MtCO2").to_frame().round(2)


def co2_summary(n):
    e = emissions_table(n).MtCO2
    with contextlib.chdir(WORKFLOW):
        lims = pd.read_csv(CONFIG["electricity"]["regional_Co2_limits"])
    period = int(n.investment_periods[0])
    lim = lims[(lims.name == "CA_AB32") & (lims.planning_horizon == period)].limit
    mu = n.global_constraints.mu[n.global_constraints.index.str.contains("co2_limit")]
    return pd.Series({
        "in-state MtCO2 (counted by the cap)": e.xs("in-state").sum(),
        "out-of-state + imports MtCO2 (not counted)": e.drop("in-state", level=0).sum(),
        "AB 32 cap MtCO2": lim.iloc[0] / 1e6 if len(lim) else np.nan,
        "CO2 shadow price $/t": abs(mu.iloc[0]) if len(mu) else np.nan,
    }).round(2)


def ca_balance(n):
    """Hourly California supply/demand by carrier (MW). Positive = supply, negative = charging / exports."""
    buses = ca_buses(n)
    g = n.generators[ca_mask(n, "generators")]
    su = n.storage_units[ca_mask(n, "storage_units")]
    L = n.links
    inbound = L[L.bus1.isin(buses) & ~L.bus0.isin(buses)]
    outbound = L[L.bus0.isin(buses) & ~L.bus1.isin(buses)]

    gen = n.generators_t.p[g.index].T.groupby(g.carrier).sum().T
    p_su = n.storage_units_t.p[su.index]
    dis = p_su.clip(lower=0).T.groupby(su.carrier).sum().T
    chg = p_su.clip(upper=0).T.groupby(su.carrier).sum().T.add_suffix(" charging")
    bal = pd.concat([gen, dis, chg], axis=1)
    bal["imports"] = -n.links_t.p1[inbound.index].sum(axis=1)
    bal["exports"] = -n.links_t.p0[outbound.index].sum(axis=1)
    load = n.loads_t.p[n.loads.index[ca_mask(n, "loads")]].sum(axis=1)
    bal["losses"] = load - bal.sum(axis=1)  # internal AC link losses (efficiency < 1)
    return bal, load


def price_table(n):
    buses = ca_nodes(n)
    lmp = n.buses_t.marginal_price[buses]
    load = n.loads_t.p.T.groupby(n.loads.bus).sum().T.reindex(columns=buses)
    return pd.DataFrame({
        "mean_$/MWh": lmp.mean(),
        "load_weighted_$/MWh": (lmp * load).sum() / load.sum(),
        "max_$/MWh": lmp.max(),
    }).round(1)


def curtailment_table(n):
    w = weights(n)
    g = n.generators[ca_mask(n, "generators") & n.generators.carrier.isin(["solar", "onwind", "offwind_floating", "wave"])]
    pmax = n.get_switchable_as_dense("Generator", "p_max_pu")[g.index]
    avail = pmax.mul(g.p_nom_opt).mul(w, axis=0).sum().groupby(g.carrier).sum()
    used = n.generators_t.p[g.index].mul(w, axis=0).sum().groupby(g.carrier).sum()
    t = pd.DataFrame({"available_TWh": avail / 1e6, "dispatched_TWh": used / 1e6})
    t["curtailed_TWh"] = t.available_TWh - t.dispatched_TWh
    t["curtailed_%"] = 100 * t.curtailed_TWh / t.available_TWh
    t.index = [nice(n, c) for c in t.index]
    return t[t.available_TWh > 0.05].round(2)


def interchange_table(n):
    w = weights(n)
    bal, load = ca_balance(n)
    buses = ca_buses(n)
    out_i = n.links.index[n.links.bus0.isin(buses) & ~n.links.bus1.isin(buses)]
    mc = n.get_switchable_as_dense("Link", "marginal_cost")
    flow_out = n.links_t.p0[out_i].mul(w, axis=0)
    revenue = -(flow_out * mc[out_i]).sum().sum()
    lmp = n.buses_t.marginal_price[buses.difference(n.buses.index[n.buses.carrier == "wave_hub"])].mean(axis=1)
    return pd.Series({
        "imports_TWh": (bal["imports"] * w).sum() / 1e6,
        "exports_TWh": -(bal["exports"] * w).sum() / 1e6,
        "CA_load_TWh": (load * w).sum() / 1e6,
        "export_revenue_G$": revenue / 1e9,
        "avg_export_price_$/MWh": revenue / flow_out.sum().sum() if flow_out.sum().sum() else np.nan,
        "avg_CA_price_$/MWh": float((lmp * load).sum() / load.sum()),
    }).round(2)


def hourly_matched_share(n, carriers):
    """Share of CA load matched hour by hour by clean supply (same accounting as the "hourly" constraint)."""
    w = weights(n)
    g = n.generators.index[n.generators.carrier.isin(carriers)]
    su = n.storage_units.index[ca_mask(n, "storage_units")]
    ex = n.links.index[(n.links.carrier == "exports") & n.links.bus0.isin(ca_buses(n))]
    clean = n.generators_t.p[g].sum(axis=1) + n.storage_units_t.p[su].sum(axis=1) - n.links_t.p0[ex].sum(axis=1)
    load = n.loads_t.p[n.loads.index[ca_mask(n, "loads")]].sum(axis=1)
    return 100 * float((np.minimum(clean, load) * w).sum() / (load * w).sum())


def renewable_summary(n):
    """California's yearly energy mix against its load: eligible renewables (in state + contracted out of state)."""
    w = weights(n)
    gen = n.generators_t.p.mul(w, axis=0).sum().groupby(n.generators.carrier).sum() / 1e6
    ren = gen.reindex(RENEWABLE_CARRIERS).fillna(0).sum()
    nuc = gen.get("nuclear", 0.0)
    fossil = gen.reindex(FOSSIL_CARRIERS).fillna(0).sum()
    ic = interchange_table(n)
    load = ic["CA_load_TWh"]
    return pd.Series({
        "renewable TWh": ren,
        "nuclear TWh": nuc,
        "fossil + unspecified imports TWh": fossil,
        "exports TWh": ic["exports_TWh"],
        "CA load TWh": load,
        "renewable share of load % (net of exports)": 100 * (ren - ic["exports_TWh"]) / load,
        "renewable + nuclear share % (net of exports)": 100 * (ren + nuc - ic["exports_TWh"]) / load,
        "renewable share % matched hourly": hourly_matched_share(n, RENEWABLE_CARRIERS),
        "renewable + nuclear share % matched hourly": hourly_matched_share(n, RENEWABLE_CARRIERS + ["nuclear"]),
    }).round(2)


def erm_summary(n):
    if "erm_price" not in n.buses_t or n.buses_t.erm_price.empty:
        return pd.Series({"ERM active": False})
    p = n.buses_t.erm_price.astype(float).abs().max(axis=1)  # highest zonal ERM price per snapshot
    return pd.Series({
        "ERM active": True,
        "binding snapshots": int((p > 0.01).sum()),  # barrier without crossover leaves ~1e-9 noise
        "max ERM price $/MW": round(float(p.max()), 1),
        "of total snapshots": len(p),
    })


TABLES = {
    "capacity": capacity_table,
    "production": production_table,
    "costs": cost_table,
    "emissions": emissions_table,
    "co2_summary": co2_summary,
    "prices": price_table,
    "curtailment": curtailment_table,
    "interchange": interchange_table,
    "erm": erm_summary,
    "renewables": renewable_summary,
    "wave": wave_power.wave_table,
}


def show_tables(n):
    from IPython.display import display

    for name, f in TABLES.items():
        print(name.replace("_", " ").capitalize())
        display(f(n))


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def model_year(n) -> int:
    """The year a (single-period) network represents: its investment period, or its snapshot year."""
    if len(n.investment_periods):
        return int(n.investment_periods[0])
    return int(pd.DatetimeIndex(n.snapshots.get_level_values(-1))[0].year)


def fig_capacity(n):
    t = capacity_table(n).sort_values("optimal_GW")
    fig, ax = plt.subplots(figsize=(7, 0.32 * len(t) + 1.2))
    y = np.arange(len(t))
    ax.barh(y + 0.2, t.existing_GW, height=0.38, color="#b9b9b9", label="Existing")
    ax.barh(y - 0.2, t.optimal_GW, height=0.38, color="#2a6fdb", label=f"Optimal {model_year(n)}")
    ax.set_yticks(y, t.index)
    ax.set_xlabel("GW")
    ax.set_title("Installed capacity", loc="left", fontweight="bold")
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout()
    return fig


def fig_production(n):
    w = weights(n)
    gen = n.generators_t.p.mul(w, axis=0).sum().groupby(n.generators.carrier).sum()
    dis = n.storage_units_t.p.clip(lower=0).mul(w, axis=0).sum().groupby(n.storage_units.carrier).sum()
    s = pd.concat([gen, dis]).div(1e6)
    s = s[s > 0.05].sort_values()
    fig, ax = plt.subplots(figsize=(7, 0.32 * len(s) + 1.2))
    ax.barh([nice(n, c) for c in s.index], s.values, color=[color(n, c) for c in s.index], height=0.6)
    for i, v in enumerate(s.values):
        ax.text(v, i, f" {v:.0f}", va="center", fontsize=9, color="#444444")
    ax.set_xlabel("TWh")
    ax.set_title("Annual production", loc="left", fontweight="bold")
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    return fig


def _week(index, center):
    ts = index.get_level_values("timestep")
    start = center - pd.Timedelta(days=3)
    return index[(ts >= start) & (ts < start + pd.Timedelta(days=7))]


def fig_dispatch(n, which="peak"):
    bal, load = ca_balance(n)
    ts = load.index.get_level_values("timestep")
    if which == "peak":
        center = ts[load.values.argmax()]
        title = f"Dispatch — peak-load week (around {center:%b %d})"
    else:
        center = pd.Timestamp(f"{ts[0].year}-01-15")
        title = "Dispatch — winter week (mid-January)"
    idx = _week(load.index, center)
    b = bal.loc[idx].drop(columns="losses") / 1e3
    x = local_time(idx).tz_localize(None)

    def key(col):
        base = col.replace(" charging", "")
        return STACK_ORDER.index(base) if base in STACK_ORDER else len(STACK_ORDER)

    pos = sorted([c for c in b.columns if (b[c] > 1e-3).any() and "charging" not in c and c != "exports"], key=key)
    neg = sorted([c for c in b.columns if (b[c] < -1e-3).any() and ("charging" in c or c == "exports")], key=key)

    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.stackplot(x, [b[c].clip(lower=0) for c in pos],
                 colors=[color(n, c) for c in pos], labels=[nice(n, c) for c in pos], linewidth=0)
    ax.stackplot(x, [b[c].clip(upper=0) for c in neg],
                 colors=[color(n, c.replace(" charging", "")) for c in neg],
                 labels=[nice(n, c.replace(" charging", "")) + (" (charging)" if "charging" in c else "") for c in neg],
                 linewidth=0, alpha=0.55)
    ax.plot(x, load.loc[idx] / 1e3, color="#111111", linewidth=2, label="California load")
    ax.axhline(0, color="#666666", linewidth=0.8)
    ax.set_ylabel("GW")
    ax.set_xlabel("Pacific Standard Time (UTC−8)")
    ax.set_title(title, loc="left", fontweight="bold")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False, fontsize=8)
    fig.tight_layout()
    return fig


def fig_prices(n):
    lmp = n.buses_t.marginal_price[ca_nodes(n)]
    prof = lmp.groupby(local_time(lmp.index).hour).mean()
    fig, ax = plt.subplots(figsize=(7, 3.6))
    for bus in prof.columns:
        ax.plot(prof.index, prof[bus], linewidth=2, marker="o", markersize=5, label=bus)
    ax.set_xticks(prof.index, [f"{h:02d}:00" for h in prof.index])
    ax.set_ylabel("$/MWh")
    ax.set_xlabel("Hour of day, PST (UTC−8), start of 3-hour block")
    ax.set_title("Average electricity price by hour of day (per zone)", loc="left", fontweight="bold")
    ax.legend(frameon=False, loc="center left", bbox_to_anchor=(1.01, 0.5), title="Zone")
    fig.tight_layout()
    return fig


PIE_SCALE = 0.25  # pie diameter in degrees of longitude per sqrt(GW)


def _pie(ax, x, y, values, colors, diameter):
    """Draw a pie at data coordinates (x, y); an inset axes keeps it circular on a lon/lat map."""
    inset = ax.inset_axes([x - diameter / 2, y - diameter / 2, diameter, diameter], transform=ax.transData)
    inset.pie(values, colors=colors, startangle=90, counterclock=False,
              wedgeprops={"linewidth": 0.6, "edgecolor": "white"})
    inset.set_aspect("equal")
    inset.axis("off")


def node_shapes(buses):
    """Polygons of the California nodes: ReEDS zones, or counties dissolved into their county groups."""
    import geopandas as gpd

    reeds = gpd.read_file(GEO / "reeds_shapes.geojson").set_index("name")
    if buses.isin(reeds.index).all():
        return reeds.loc[list(buses)]
    counties = gpd.read_file(BASE / "spatial" / "counties.geojson").set_index("bus")
    groups = pd.read_csv(ROOT / "configs" / "county_groups_25.csv", comment="#", index_col="bus")
    return counties.join(groups.node).dissolve("node").loc[list(buses)]


def fig_network(n):
    """Map: optimal capacity per California node (pies), inter-node transmission, interties.

    Interties are only drawn for ReEDS-zone networks: with county nodes the neighbours are counties.
    """
    import geopandas as gpd

    buses = ca_nodes(n)
    reeds = gpd.read_file(GEO / "reeds_shapes.geojson").set_index("name")
    states = gpd.read_file(GEO / "state_boundaries.geojson")
    shapes = node_shapes(buses)
    many = len(buses) > 8  # smaller pies and no per-corridor labels when there are many nodes

    links = n.links
    internal = links[links.bus0.isin(buses) & links.bus1.isin(buses)]
    imp = links[(links.carrier == "imports") & links.bus1.isin(buses)]
    exp = links[(links.carrier == "exports") & links.bus0.isin(buses)]
    neighbors = sorted({b.split("_")[0] for b in imp.bus0} | {b.split("_")[0] for b in exp.bus1})

    fig, ax = plt.subplots(figsize=(9, 9))
    known = [z for z in neighbors if z in reeds.index]
    if known:
        reeds.loc[known].plot(ax=ax, color="#f3f3f3", edgecolor="white", linewidth=1)
    shapes.plot(ax=ax, color="#e2e2e2", edgecolor="white", linewidth=1.5)
    states.boundary.plot(ax=ax, color="#bdbdbd", linewidth=0.5)
    xy = n.buses.loc[buses, ["x", "y"]]

    # Interties to neighboring zones (import/export capacity, GW). Each neighbor is drawn just across
    # the border (nearest point of its zone to California, pushed outward) so the map stays on California.
    from shapely.geometry import Point
    from shapely.ops import nearest_points

    ca_shape = shapes.union_all()
    ca_center = ca_shape.centroid
    for z in neighbors:
        if z not in reeds.index:
            continue
        edge = nearest_points(reeds.loc[z].geometry, ca_shape)[0]
        dx, dy = edge.x - ca_center.x, edge.y - ca_center.y
        norm = np.hypot(dx, dy) or 1.0
        anchor = Point(edge.x + 1.2 * dx / norm, edge.y + 1.2 * dy / norm)
        gi_tot = imp.loc[imp.bus0 == f"{z}_imports", "p_nom_opt"].sum() / 1e3
        ge_tot = exp.loc[exp.bus1 == f"{z}_exports", "p_nom_opt"].sum() / 1e3
        if gi_tot + ge_tot < 0.1:  # negligible intertie (e.g. p7, ~20 MW): skip so labels don't overlap
            continue
        for bus in buses:
            gi = imp.loc[(imp.bus0 == f"{z}_imports") & (imp.bus1 == bus), "p_nom_opt"].sum() / 1e3
            ge = exp.loc[(exp.bus1 == f"{z}_exports") & (exp.bus0 == bus), "p_nom_opt"].sum() / 1e3
            if gi + ge < 0.05:
                continue
            ax.plot([xy.at[bus, "x"], anchor.x], [xy.at[bus, "y"], anchor.y], color="#9f2ad5", linestyle="--",
                    linewidth=0.8 + 0.35 * max(gi, ge), alpha=0.6, zorder=2)
        ax.text(anchor.x, anchor.y, f"{z} · {reeds.at[z, 'reeds_ba']}\nin {gi_tot:.1f} / out {ge_tot:.1f} GW",
                fontsize=7.5, color="#5a1a7a", ha="center", va="center", zorder=4,
                bbox={"facecolor": "white", "edgecolor": "#d9c2e6", "alpha": 0.9, "pad": 2,
                      "boxstyle": "round,pad=0.3"})

    # Inter-zone transmission inside California (max of the two directions, GW)
    pairs = internal.assign(pair=[tuple(sorted(p)) for p in zip(internal.bus0, internal.bus1)])
    for (b0, b1), cap in (pairs.groupby("pair").p_nom_opt.max() / 1e3).items():
        ax.plot(xy.loc[[b0, b1], "x"], xy.loc[[b0, b1], "y"], color="#444444", linewidth=1 + 0.6 * cap, zorder=3,
                solid_capstyle="round")
        if not many:
            ax.text(xy.loc[[b0, b1], "x"].mean() + 0.25, xy.loc[[b0, b1], "y"].mean(), f"{cap:.1f} GW", fontsize=8,
                    color="#222222", zorder=4, bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.8, "pad": 1})

    # Pies: optimal capacity by carrier at each California zone
    # wave farms sit on offshore hub buses: count them in the pie of the coastal node they connect to
    shore = wave_power.shore_bus(n)
    gens = n.generators[ca_mask(n, "generators")].assign(bus=lambda g: g.bus.map(shore))
    cap = pd.concat([
        gens.groupby(["bus", "carrier"]).p_nom_opt.sum(),
        n.storage_units[ca_mask(n, "storage_units")].groupby(["bus", "carrier"]).p_nom_opt.sum(),
    ]).div(1e3)
    cap = cap[cap > 0.05]
    order = lambda c: STACK_ORDER.index(c) if c in STACK_ORDER else len(STACK_ORDER)  # noqa: E731
    pie_scale = PIE_SCALE / 2 if many else PIE_SCALE
    for bus in buses.intersection(cap.index.get_level_values("bus")):  # a small node can have no pie (Del Norte)
        s = cap.xs(bus, level="bus")
        s = s.loc[sorted(s.index, key=order)]
        _pie(ax, xy.at[bus, "x"], xy.at[bus, "y"], s.values, [color(n, c) for c in s.index],
             pie_scale * np.sqrt(s.sum()))
        total = s.sum()
        ax.text(xy.at[bus, "x"] - pie_scale * np.sqrt(total) / 2 - 0.05, xy.at[bus, "y"],
                f"{bus}\n{total:.0f} GW" if total >= 10 else f"{bus}\n{total:.1f} GW",
                fontsize=6.5 if many else 9, ha="right", va="center", fontweight="bold", zorder=5)

    lat0 = xy.y.mean()
    ax.set_aspect(1 / np.cos(np.radians(lat0)))
    x0, y0, x1, y1 = ca_shape.bounds
    ax.set_xlim(x0 - 1.0, x1 + 2.5)
    ax.set_ylim(y0 - 0.5, y1 + 1.8)
    ax.set_axis_off()
    yr = model_year(n)
    title = f"Network — optimal {yr} capacity by node and transmission" if many else (
        f"Network — optimal {yr} capacity by zone, transmission and interties")
    ax.set_title(title, loc="left", fontweight="bold")

    carriers = sorted(cap.index.get_level_values("carrier").unique(), key=order)
    handles = [plt.Rectangle((0, 0), 1, 1, color=color(n, c)) for c in carriers]
    labels = [nice(n, c) for c in carriers]
    handles.append(plt.Line2D([], [], color="#444444", linewidth=3))
    labels.append("Transmission between nodes" if many else "Transmission between zones")
    if not many:
        handles.append(plt.Line2D([], [], color="#9f2ad5", linestyle="--", linewidth=1.5))
        labels.append("Interties (import / export capacity)")
    ax.legend(handles, labels, loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False, fontsize=8,
              title="Pie size ∝ √(total GW), same scale on every map\nWave counted at its landing node", title_fontsize=8)
    fig.tight_layout()
    return fig


FIGURES = {
    "network": fig_network,
    "capacity": fig_capacity,
    "production": fig_production,
    "dispatch_peak_week": lambda n: fig_dispatch(n, "peak"),
    "dispatch_winter_week": lambda n: fig_dispatch(n, "winter"),
    "prices_by_hour": fig_prices,
}


def show_figures(n):
    for make in FIGURES.values():
        make(n)
        plt.show()


# ---------------------------------------------------------------------------
# Export and comparison
# ---------------------------------------------------------------------------


def export(n, name):
    out = OUTPUTS / name
    out.mkdir(parents=True, exist_ok=True)
    for tname, f in TABLES.items():
        f(n).to_csv(out / f"{tname}.csv")
    key_metrics(n).to_csv(out / "metrics.csv")  # what compare_scenarios() reads (network.nc is not in git)
    for fname, make in FIGURES.items():
        fig = make(n)
        fig.savefig(out / f"{fname}.png", dpi=150, bbox_inches="tight")
        plt.close(fig)
    print(f"Wrote tables and figures to {out}")


def key_metrics(n):
    cap = capacity_table(n)
    co2 = co2_summary(n)
    ic = interchange_table(n)
    return pd.Series({
        "system cost G$": cost_table(n).loc["TOTAL", "total_G$"],
        "CO2 in-state Mt": co2.iloc[0],
        "CO2 incl. imports Mt": co2.iloc[0] + co2.iloc[1],
        "CO2 price $/t": co2.iloc[3],
        "avg CA price $/MWh": ic["avg_CA_price_$/MWh"],
        "solar GW": cap.optimal_GW.get("Solar", 0.0),
        "new battery GW": cap.loc[cap.index.str.contains("Battery", case=False), "built_GW"].sum(),
        "gas (CCGT+OCGT+CCS) GW": cap.loc[cap.index.str.contains("Gas|Ccs", case=False), "optimal_GW"].sum(),
        "exports TWh": ic["exports_TWh"],
        "wave GW": wt.loc["TOTAL", "built_MW"] / 1e3 if len(wt := wave_power.wave_table(n)) else 0.0,
        "wave TWh": wt.loc["TOTAL", "energy_TWh"] if len(wt) else 0.0,
        "renewable share %": (rs := renewable_summary(n))["renewable share of load % (net of exports)"],
        "renewable share % hourly": rs["renewable share % matched hourly"],
    }).round(2)


def compare_scenarios():
    """One row per scenario folder in outputs/ that has a metrics.csv (written by export), with its parameters."""
    rows, metric_cols = {}, []
    for d in sorted(p for p in OUTPUTS.iterdir() if (p / "metrics.csv").exists()):
        params_path = d / "parameters.yaml"
        params = yaml.safe_load(params_path.read_text()) if params_path.exists() else {}
        params = {"network": params.pop("network", "zones4"), "year": params.pop("year", DEFAULT_YEAR), **params}
        metrics = pd.read_csv(d / "metrics.csv", index_col=0).iloc[:, 0]
        metric_cols += [c for c in metrics.index if c not in metric_cols]
        rows[d.name] = pd.concat([pd.Series(params, dtype=object), metrics])
    table = pd.DataFrame(rows).T
    # Parameters first (in PARAMS order), then metrics in key_metrics order.
    param_cols = ["network", "year", *BASE_PARAMS, *RENEWABLE_DEFAULTS, "new_nuclear", "wave"]
    first = [c for c in param_cols if c in table.columns]
    table = table[first + [c for c in metric_cols if c not in first]]
    table.to_csv(OUTPUTS / "comparison.csv")
    return table
