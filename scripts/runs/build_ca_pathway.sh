#!/bin/bash
# Build the 2030/2040/2045 California 25-node network with PyPSA-USA (Snakemake), then copy it into base/.
#   LL=v1.25 scripts/runs/build_ca_pathway.sh     # transmission up to 1.25x today's volume (the final runs)
# Needs workflow/config/config.api.yaml in pypsa-usa (EIA API key, not in git).
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LL="${LL:-v1.0}"
cd "$REPO/pypsa-usa/workflow" || exit 1
../.venv/bin/python -m snakemake \
  "resources/california-pathway-county/networks/western/elec_scounty_c25_ec_l${LL}_REM-ERM-3h_E.nc" \
  "$@" -j3 -T 3 --keep-going --rerun-triggers mtime \
  --configfile repo_data/config/config.california.yaml ../../configs/config.california.atlite.yaml \
  ../../configs/config.california.light.yaml ../../configs/config.california.county.yaml \
  ../../configs/config.california.hybrid25.yaml ../../configs/config.california.pathway.yaml || exit 1
cd "$REPO" && LL="$LL" pypsa-usa/.venv/bin/python scripts/update_base_pathway.py
