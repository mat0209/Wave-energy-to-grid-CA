"""Copy the Snakemake-built 2030/2040/2045 25-node network into base/ (see ASSUMPTIONS.md, "Pathway").

    pypsa-usa/.venv/bin/python scripts/update_base_pathway.py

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
SOURCE = WORKFLOW / "resources/california-pathway-county/networks/western/elec_scounty_c25_ec_lv1.0_REM-ERM-3h_E.nc"
BASE = ROOT / "base"

logging.disable(logging.WARNING)
n = pypsa.Network(SOURCE)
meta = dict(n.meta)
meta["api"] = dict.fromkeys(meta.get("api", {}))  # API keys stay out of git
meta["wildcards"]["sector"] = "E"
assert meta["foresight"] == "myopic", meta["foresight"]
n.meta = meta
print("investment periods:", list(n.investment_periods), "| snapshots:", len(n.snapshots))
n.export_to_netcdf(BASE / "network_pathway_hybrid25.nc")
(BASE / "config_pathway_hybrid25.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
print(f"Updated {BASE}")
