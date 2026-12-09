"""First-MW breakeven wave capex per site from solved networks (value = landing LMP x CF x cable eff + renewable-target credit).
Usage: pypsa-usa/.venv/bin/python notebooks/wave_breakeven.py outputs/*wave-aggressive_gurobi/network.nc
"""
import sys, logging, pypsa, pandas as pd
logging.disable(logging.WARNING)
ANN = 0.07 / (1 - 1.07 ** -20)
rows = []
for path in sys.argv[1:]:
    n = pypsa.Network(path)
    w = n.snapshot_weightings.generators
    gc = n.global_constraints
    re_mu = gc.mu.get("CA_renewable_share", 0.0) if len(gc) else 0.0
    cf_all = n.get_switchable_as_dense("Generator", "p_max_pu")
    for gen, g in n.generators[n.generators.carrier == "wave"].iterrows():
        link = n.links.loc[f"{gen} export"]
        mwh = (cf_all[gen] * w).sum()
        energy = (n.buses_t.marginal_price[link.bus1] * cf_all[gen] * link.efficiency * w).sum()
        credit = re_mu * mwh
        opex = g.wave_opex_usd_per_mw_yr
        be_capex = (energy + credit - link.capital_cost - opex) / ANN
        rows.append({"run": path.split("/")[-2].replace("_2035", "").replace("_gurobi", ""), "site": gen.split()[0],
                     "CF": mwh / w.sum(), "energy k$/MW-yr": energy / 1e3, "RE credit k$/MW-yr": credit / 1e3,
                     "cable k$/MW-yr": link.capital_cost / 1e3, "breakeven capex $/kW": be_capex / 1e3,
                     "aggressive 2035 capex $/kW": g.wave_capex_usd_per_mw / 1e3})
df = pd.DataFrame(rows).round(2)
print(df.to_string(index=False))
df.to_csv("outputs/wave_breakeven_gurobi.csv", index=False)
