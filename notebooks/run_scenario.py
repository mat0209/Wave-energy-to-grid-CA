"""Run one scenario from the command line (same steps as california_2035.ipynb), e.g.

    CA_SOLVER=highs pypsa-usa/.venv/bin/python notebooks/run_scenario.py --network zones4 --wave moderate --tag highs

Writes outputs/<scenario>/ (tables, figures, metrics.csv, network.nc) and refreshes outputs/comparison.csv.
"""

import argparse

import ca_helpers as ca

ap = argparse.ArgumentParser()
ap.add_argument("--network", default="zones4", choices=list(ca.NETWORKS))
ap.add_argument("--year", type=int, default=ca.DEFAULT_YEAR, choices=ca.YEARS, help="single-year networks only")
ap.add_argument("--wave", help="wave cost scenario (aggressive / moderate / conservative); omit for no wave")
ap.add_argument("--wave-max-mw", type=float, default=3800)
ap.add_argument("--renewables", choices=["annual", "hourly", "strict"])
ap.add_argument("--renewable-share", type=float, default=1.0)
ap.add_argument("--nuclear-counts", action="store_true")
ap.add_argument("--tag")
ap.add_argument("--force", action="store_true")
args = ap.parse_args()

params = dict(ca.BASE_PARAMS)
if args.renewables:
    params.update(renewables=args.renewables, renewable_share=args.renewable_share,
                  nuclear_counts=args.nuclear_counts)
if args.wave:
    params["wave"] = {"cost_scenario": args.wave, "max_mw_per_site": args.wave_max_mw}

name = ca.scenario_name(params, args.network, args.tag, year=args.year)
n = ca.run_scenario(name, params, force=args.force, network=args.network, year=args.year)
ca.export(n, name)
print(ca.key_metrics(n).to_string())
wt = ca.wave_power.wave_table(n)
if len(wt):
    print(wt.to_string())
ca.compare_scenarios()
