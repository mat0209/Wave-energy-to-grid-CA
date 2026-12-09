#!/bin/bash
# The 14 California pathways of the final run set (base and SB 100 x no wave and P1-P6), two at a time:
# transmission up to +25% (cumulative), wave sites <= min(half upper bound, 3,800 MW), 2045 solved with NumericFocus.
# Results: outputs/pathway_lv1.25_halfcap_max3.8/. Logs: logs/<policy>_<wave>.log
# Network first: LL=v1.25 scripts/runs/build_ca_pathway.sh
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO" || exit 1
mkdir -p logs
export CAREFUL_YEARS=2045
V=lv1.25_halfcap_max3.8
PY=pypsa-usa/.venv/bin/python
$PY notebooks/ca_pathway.py --all --list | \
  xargs -P 2 -I{} sh -c 'f=$(echo {} | tr : _); echo "$(date +%H:%M) {} start"; pypsa-usa/.venv/bin/python notebooks/ca_pathway.py --variant '"$V"' {} > logs/$f.log 2>&1; echo "$(date +%H:%M) {} exit $?"'
$PY notebooks/ca_pathway.py --variant $V --summary
