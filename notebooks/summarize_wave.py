"""Collect every outputs/*_gurobi run into outputs/wave_summary_gurobi.csv (one row per scenario)."""
from pathlib import Path
import pandas as pd

OUT = Path(__file__).resolve().parents[1] / "outputs"
rows = []
for d in sorted(p for p in OUT.glob("*_gurobi") if (p / "metrics.csv").exists()):
    m = pd.read_csv(d / "metrics.csv", index_col=0).iloc[:, 0]
    name = d.name.removesuffix("_gurobi")
    wave = next((p.removeprefix("wave-") for p in name.split("_") if p.startswith("wave-")), "none")
    policy = "re100" if "_re100" in name else "base"
    row = {"network": name.split("_")[0], "policy": policy, "wave": wave, **m.to_dict()}
    wt = d / "wave.csv"
    if wt.exists() and wave != "none":
        w = pd.read_csv(wt, index_col=0)
        row.update({f"{s} MW": w.loc[s, "built_MW"] for s in w.index if s != "TOTAL"})
        row["wave curtailed %"] = w.loc["TOTAL", "curtailed_%"]
    rows.append(row)
df = pd.DataFrame(rows)
order = {"none": 0, "aggressive": 1, "moderate": 2, "conservative": 3}
df = df.sort_values(["network", "policy", "wave"], key=lambda s: s.map(order) if s.name == "wave" else s)
ref = df[df.wave == "none"].set_index(["network", "policy"])["system cost G$"]
df["saving vs no-wave M$/yr"] = [(ref[(r.network, r.policy)] - r.cost) * 1e3
                                 for r in df.rename(columns={"system cost G$": "cost"}).itertuples()]
df.to_csv(OUT / "wave_summary_gurobi.csv", index=False)
cols = ["network", "policy", "wave", "system cost G$", "saving vs no-wave M$/yr", "wave GW", "wave TWh",
        "CO2 price $/t", "avg CA price $/MWh", "solar GW", "new battery GW", "gas (CCGT+OCGT+CCS) GW"]
print(df[[c for c in cols if c in df]].round(2).to_string(index=False))
site_cols = [c for c in df if c.endswith(" MW")]
if site_cols:
    print(df.loc[df.wave != "none", ["network", "policy", "wave", *site_cols, "wave curtailed %"]].round(0).to_string(index=False))
