"""California pathway 2030 -> 2040 -> 2045 on the 25-node network, solved myopically like the O'ahu model.

PyPSA-USA's myopic foresight solves each year in turn and freezes what it built before moving on; new-build
candidates for each year carry that year's technology costs, demand is the CPUC SERVM forecast for that year.
This script adds the scenario layer on top:

  policies   "base"  : no clean-energy target (AB 32 CO2 cap and the 15% reserve margin still apply)
             "sb100" : 2030 60% renewable (annual, RPS), 2040 95% clean (annual, SB 1020),
                       2045 95% clean, hourly-matched. Existing nuclear counts as clean from 2040; no new nuclear.
  wave       none, or cost Projection P1-P6 (data/wave/wave_costs.csv), one vintage per year, cable in CapEx.

Usage (from the repo root):
    pypsa-usa/.venv/bin/python notebooks/ca_pathway.py sb100:P2          # one pathway
    pypsa-usa/.venv/bin/python notebooks/ca_pathway.py --all --list      # print every pathway name
    pypsa-usa/.venv/bin/python notebooks/ca_pathway.py --summary         # rebuild outputs/pathway/pathways.csv
    ... ca_pathway.py --variant lv1.25_halfcap sb100:P2   # a variant (VARIANTS): other network/caps/folder

Writes outputs/pathway/<name>/network.nc (all three years), and per year outputs/pathway/<name>/<year>/ with the
same tables and figures as a single-year scenario, plus outputs/pathway/<name>/metrics_by_year.csv.
"""

import argparse
import os
import time

import numpy as np
import pandas as pd
import yaml

import ca_helpers as ca
import wave_power

NETWORK = "pathway25"
OUT = ca.OUTPUTS / "pathway"
POLICIES = {
    "base": {},
    "sb100": {
        2030: dict(renewables="annual", renewable_share=0.60, nuclear_counts=False),
        2040: dict(renewables="annual", renewable_share=0.95, nuclear_counts=True),
        2045: dict(renewables="hourly", renewable_share=0.95, nuclear_counts=True),
    },
}
WAVE_CASES = ["none"] + wave_power.SCENARIOS
# Variants of the whole set of pathways: base network, output folder, wave setting overrides.
VARIANTS = {
    "default": dict(network="pathway25", out=OUT, wave={}),
    # Transmission may grow to 1.25x today's line volume over the pathway (lv1.25, cumulative), and each
    # wave site is capped at half its theoretical upper bound (data/wave/site_capacity_bounds.csv).
    "lv1.25_halfcap": dict(network="pathway25_lv125", out=ca.OUTPUTS / "pathway_lv1.25_halfcap",
                           wave={"max_mw_per_site": wave_power.caps_from_bounds(0.5)}),
    # same, but no site above 3,800 MW: min(half the upper bound, 3,800 MW)
    "lv1.25_halfcap_max3.8": dict(network="pathway25_lv125", out=ca.OUTPUTS / "pathway_lv1.25_halfcap_max3.8",
                                  wave={"max_mw_per_site": {k: min(v, 3800.0) for k, v in
                                                            wave_power.caps_from_bounds(0.5).items()}}),
}
VARIANT = VARIANTS["default"]


def set_variant(name: str) -> None:
    global NETWORK, OUT, VARIANT
    VARIANT = VARIANTS[name]
    NETWORK, OUT = VARIANT["network"], VARIANT["out"]
COMPONENTS = ["Generator", "StorageUnit", "Link", "Store", "Line"]


def pathway_name(policy: str, wave: str) -> str:
    suffix = "_careful2045" if os.environ.get("CAREFUL_YEARS") else ""  # 2045 solved with NumericFocus
    return f"25bus_{policy}_2030-2045_{'nowave' if wave == 'none' else 'wave-' + wave}{suffix}"


def params_for(wave: str) -> dict:
    params = dict(ca.BASE_PARAMS)
    if wave != "none":
        params["wave"] = {"cost_scenario": wave, **VARIANT["wave"]}
    return params


def make_extra(policy: str, params: dict):
    targets = POLICIES[policy]
    max_mw = wave_power.wave_settings(params).get("max_mw_per_site")

    def extra(n, snapshots):
        period = int(snapshots.get_level_values(0)[0])
        target = targets.get(period)
        if target:
            ca.RENEWABLE_CONSTRAINTS[target["renewables"]](n, {**params, **target})
        if max_mw:
            wave_power.add_site_cap_constraint(n, snapshots, max_mw)

    return extra


def period_view(n, period: int):
    """A single-year network: this period's snapshots and only the assets in service that year."""
    v = n.copy(snapshots=n.snapshots[n.snapshots.get_level_values(0) == period], investment_periods=[period])
    for c in COMPONENTS:
        df = v.components[c].static
        if df.empty or "build_year" not in df:
            continue
        inactive = df.index[(df.build_year > period) | (df.build_year + df.lifetime <= period)]
        if len(inactive):
            v.remove(c, inactive)
    return v


def year_metrics(v, policy: str, wave: str, period: int, quality: dict) -> pd.Series:
    rs = ca.renewable_summary(v)
    target = POLICIES[policy].get(period, {})
    extra = pd.Series({
        "policy": policy, "wave": wave, "year": period,
        "target": f"{target['renewable_share']:.0%} {target['renewables']}" if target else "none",
        "clean (RE + nuclear) share %": rs["renewable + nuclear share % (net of exports)"],
        "clean share % hourly": rs["renewable + nuclear share % matched hourly"],
        "solve": quality.get("termination", "optimal"),
        "solve gap %": round(float(quality.get("gap_pct", 0.0)), 3),
    })
    if target:  # near-optimal solves may miss the target slightly: flag anything under target - 0.1 pt
        nuc = target.get("nuclear_counts", True)
        key = {("hourly", True): "renewable + nuclear share % matched hourly",
               ("hourly", False): "renewable share % matched hourly",
               ("annual", True): "renewable + nuclear share % (net of exports)",
               ("annual", False): "renewable share of load % (net of exports)"}[(target["renewables"], nuc)]
        share = rs[key]
        extra["target met (within 0.1 pt)"] = bool(share >= 100 * target["renewable_share"] - 0.1)
    wt = wave_power.wave_table(v)
    sites = wt.drop("TOTAL").built_MW.add_prefix("wave MW ") if len(wt) else pd.Series(dtype=float)
    return pd.concat([extra, ca.key_metrics(v), sites])


def run(policy: str, wave: str, force: bool = False):
    name = pathway_name(policy, wave)
    out = OUT / name
    out.mkdir(parents=True, exist_ok=True)
    params = ca.normalize_params(params_for(wave))
    saved = {**params, "network": NETWORK, "policy": policy, "targets": POLICIES[policy]}
    path, params_path = out / "network.nc", out / "parameters.yaml"
    if path.exists() and params_path.exists() and not force and yaml.safe_load(params_path.read_text()) == saved:
        print(f"[{name}] loading cached result")
        n = ca.load(path)
    else:
        print(f"[{name}] solving 2030 -> 2040 -> 2045 ({ca.SOLVE_TIME[NETWORK]})...", flush=True)
        start = time.time()
        n = ca.load(ca.NETWORKS[NETWORK][0])
        ca.apply_params(n, params)
        n = ca.solve(n, params, out / "solver.log", NETWORK, extra_fn=make_extra(policy, params))
        ok = {("ok", "optimal"), ("ok", "near-optimal")}  # near-optimal: barrier stalled within a 1% gap
        bad = {y: sc for y, sc in getattr(n, "status_by_period", {}).items() if sc not in ok}
        if bad:
            raise RuntimeError(f"[{name}] not optimal in {bad}; see {out / 'solver.log'}")
        gc = getattr(n, "global_constraints_by_period", pd.DataFrame())
        gc.to_csv(out / "global_constraints_by_year.csv")
        pd.DataFrame(getattr(n, "quality_by_period", {})).T.rename_axis("year").to_csv(out / "solve_quality.csv")
        stats = {"network": NETWORK, "solve_minutes": round((time.time() - start) / 60, 1),
                 "peak_ram_GB": round(ca.peak_ram_gb(), 1)}
        with ca.quiet():
            n.export_to_netcdf(path)
        params_path.write_text(yaml.safe_dump(saved, sort_keys=False))
        (out / "run_stats.yaml").write_text(yaml.safe_dump(stats, sort_keys=False))
        print(f"[{name}] solved in {stats['solve_minutes']} min, peak RAM {stats['peak_ram_GB']} GB", flush=True)

    if getattr(n, "model", None) is not None:
        n.model.solver_model = None  # n.copy() refuses networks with an attached solver model
    gc_path = out / "global_constraints_by_year.csv"
    gc = pd.read_csv(gc_path, index_col=0) if gc_path.exists() and gc_path.stat().st_size > 2 else pd.DataFrame()
    q_path = out / "solve_quality.csv"
    quality = pd.read_csv(q_path, index_col=0).to_dict("index") if q_path.exists() else {}
    rows = []
    for period in [int(p) for p in n.investment_periods]:
        with ca.quiet():
            v = period_view(n, period)
            # this year's binding-constraint prices (CO2 cap, reserve margin, clean target), for the tables
            for name_gc, r in (gc[gc.period == period].iterrows() if len(gc) else []):
                v.add("GlobalConstraint", name_gc, sense=r.get("sense", "<="), constant=r.get("constant", 0.0),
                      mu=r.get("mu", np.nan))
        ca.export(v, f"{OUT.relative_to(ca.OUTPUTS)}/{name}/{period}")  # per-year tables/figures in this variant's folder
        rows.append(year_metrics(v, policy, wave, period, quality.get(period, {})))
    table = pd.DataFrame(rows)
    table.to_csv(out / "metrics_by_year.csv", index=False)
    print(table.set_index("year")[["system cost G$", "clean share % hourly", "wave GW", "solar GW",
                                   "new battery GW", "gas (CCGT+OCGT+CCS) GW"]].to_string())
    return n


def summary():
    careful = bool(os.environ.get("CAREFUL_YEARS"))  # summarise the runs of this mode only
    tables = [pd.read_csv(p) for p in sorted(OUT.glob("*/metrics_by_year.csv"))
              if ("careful" in p.parent.name) == careful]
    if tables:
        t = pd.concat(tables, ignore_index=True)
        f = OUT / ("pathways_careful2045.csv" if careful else "pathways.csv")
        t.to_csv(f, index=False)
        print(f"{len(t)} rows -> {f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pathways", nargs="*", help="policy:wave, e.g. sb100:P2 base:none")
    ap.add_argument("--all", action="store_true", help="every policy x wave case")
    ap.add_argument("--list", action="store_true", help="only print the pathway specs")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--variant", default="default", choices=list(VARIANTS))
    args = ap.parse_args()
    set_variant(args.variant)
    todo = [(p, w) for p in POLICIES for w in WAVE_CASES] if args.all else [tuple(s.split(":")) for s in args.pathways]
    if args.list:
        print("\n".join(f"{p}:{w}" for p, w in todo))
    else:
        for policy, wave in todo:
            assert policy in POLICIES and wave in WAVE_CASES, (policy, wave)
            run(policy, wave, args.force)
        summary()
