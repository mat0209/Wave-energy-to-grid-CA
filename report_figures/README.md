# Figures from the wave-energy study results

`make_wave_figures.py` rebuilds the study figures from the results in this repository: the California
runs in `outputs/pathway_lv1.25_halfcap_max3.8/` and the O'ahu runs in `oahu/results/oahu/`. Run it
from this folder (`report_figures/`).

Two more figures have their own script, each writing its PNG (and PDF, SVG) next to it:

- `wave_cost_figure.py`: wave cost projections P1–P6, CapEx and fixed OpEx, from `data/wave/cost_projections/`.
- `wave_pathway_figure.py`: overview of the 28 runs (2045 saving and wave capacity per model, policy and cost
  projection). Its numbers are typed into the script from `outputs/pathway_lv1.25_halfcap_max3.8/pathways_careful2045.csv`
  and `oahu/results/oahu/pathways.csv`; `scripts/make_run_matrix.py` draws a similar chart straight from those files.

```bash
python make_wave_figures.py
```

Everything lands in `figures/` at 300 DPI.

## What it draws

| Folder | Files | Contents |
| --- | --- | --- |
| `figures/hourly/` | 28 | Stacked dispatch for 10–17 January 2045, one per case |
| `figures/sankey/` | 12 | 2045 annual system cost, three bars joined by Sankey ribbons, one per region and wave cost case |
| `figures/maps/` | 28 | 2045 installed capacity as a pie at each bus, over existing and new transmission |
| `figures/legend_energy_types.png` | 1 | The shared colour key |

The 28 cases are 2 regions × 2 policies × 7 wave cases:

- California: `base` (least cost, no clean target) and `sb100` (California RPS), labelled
  **RPS** rather than SB 100 throughout
- O'ahu: `least_cost` and `rps` (Hawai'i RPS)
- wave: `none` plus the six cost trajectories `P1`–`P6`

Each Sankey compares three runs for one wave cost case: least cost without wave, RPS without wave,
and RPS with wave. The two arrows above the bars give the cost of the clean target and the saving
from wave.

## Options

```bash
python make_wave_figures.py --region oahu      # one model only (ca | oahu | all)
python make_wave_figures.py --kind maps        # one family (hourly | sankey | maps | legend | all)
python make_wave_figures.py --no-titles        # drop the titles, as in the published figures
python make_wave_figures.py --dpi 600 --out /tmp/figs
```

Titles are on by default so the 28 near-identical figures can be told apart on screen; use
`--no-titles` for anything going into a document.

## Requirements

`pypsa`, `cartopy`, `geopandas`, `matplotlib`, `pandas`, `numpy`. The first map run downloads the
Natural Earth coastline, state and county shapefiles and caches them under
`~/.local/share/cartopy`, so that one run needs an internet connection.

## Input data

| Figure | Reads |
| --- | --- |
| O'ahu hourly, maps | `oahu/results/oahu/networks/{least_cost,rps}_{none,P1..P6}_2045.nc` |
| O'ahu cost Sankey | all three pathway years of the same networks (see below) |
| California hourly, maps | `outputs/<pathway>/<run>/2045/network.nc` |
| California cost Sankey | `outputs/<pathway>/<run>/2045/costs.csv` |

**The California `network.nc` files are not in git** (too large). Until they are added, the California
hourly plots and maps are skipped and the script prints the exact path it expected for each case;
the California Sankeys still build from the CSVs. Drop a solved network at
`outputs/<pathway>/<run>/2045/network.nc` and re-run — no code change is needed. (`network_2045.nc` in
the run directory, or `networks/2045.nc`, also work.)

## How the cost bars are built

The two models carry capital cost differently, so the Sankey reads them differently:

- **O'ahu** solves the pathway myopically and zeroes the capital cost of capacity built in an
  earlier step. The 2045 system cost is therefore the capital cost newly committed in 2030, 2040
  and 2045, plus 2045 operating cost. This reproduces `oahu/pathways.csv` → `system_cost_musd`
  exactly ($774M / $1,202M / $696M for least cost, RPS and RPS + wave P2).
- **California** solves each year carrying the full capital cost of the standing fleet, so
  `costs.csv` for 2045 already is the annual system cost ($25.4B / $33.0B / $30.1B for the same
  three runs with wave P2).

Categories below 5 % of the tallest bar in every bar are pooled into **Other**, which is what keeps
the zero-cost O'ahu wave export cables, onshore wind and waste out of the legend. Import cost and
export revenue nearly cancel and are always pooled there too, so each bar still totals the true
system cost.

## Colours

Every figure takes its colours from the single `ENERGY_COLOR` table at the top of the script, so a
technology looks the same everywhere. A PyPSA carrier with no entry in `CARRIER_ENERGY` (or a CSV
nice name with no entry in `NICE_NAME_ENERGY`) raises rather than being silently mis-coloured — add
new technologies to those two tables.
