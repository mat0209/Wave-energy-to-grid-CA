"""Copy the Snakemake-built 2030/2040/2045 25-node network into base/ (see ASSUMPTIONS.md, "Pathway").

    pypsa-usa/.venv/bin/python scripts/update_base_pathway.py
    LL=v1.25 pypsa-usa/.venv/bin/python scripts/update_base_pathway.py   # -> *_lv1.25.nc / .yaml

base/network_pathway_hybrid25.nc   prepared (unsolved) network with investment periods 2030, 2040, 2045
base/config_pathway_hybrid25.yaml  its merged config, read from the network (API keys removed)
"""

import logging
import os
from pathlib import Path

import pypsa
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = Path(os.environ.get("PYPSA_USA_DIR", ROOT / "pypsa-usa")) / "workflow"
LL = os.environ.get("LL", "v1.0")  # line-volume limit wildcard the network was built with
SOURCE = WORKFLOW / f"resources/california-pathway-county/networks/western/elec_scounty_c25_ec_l{LL}_REM-ERM-3h_E.nc"
SUFFIX = "" if LL == "v1.0" else f"_l{LL}"
BASE = ROOT / "base"

logging.disable(logging.WARNING)
n = pypsa.Network(SOURCE)
meta = dict(n.meta)
meta["api"] = dict.fromkeys(meta.get("api", {}))  # API keys stay out of git
meta["wildcards"]["sector"] = "E"
assert meta["foresight"] == "myopic", meta["foresight"]
n.meta = meta
print("investment periods:", list(n.investment_periods), "| snapshots:", len(n.snapshots))
n.export_to_netcdf(BASE / f"network_pathway_hybrid25{SUFFIX}.nc")
(BASE / f"config_pathway_hybrid25{SUFFIX}.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
print(f"Updated {BASE}")
