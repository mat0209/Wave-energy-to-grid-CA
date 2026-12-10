# Wave energy to grid — California

*Electric System Planning group project (CEE 276D).*

**Goal:** estimate what wave energy would be worth to California's and O'ahu's electricity systems
(capacity mix, system cost, CO₂ emissions, storage and transmission needs) through 2045.

**Approach:**

1. **California:** PyPSA-USA on a 25-node network that keeps each coastal county as its own node
   (see `notebooks/spatial_resolution.ipynb`), with 9 candidate wave sites. The pathway 2030 → 2040 → 2045
   is solved myopically, with and without the SB 100 / SB 1020 targets, for six wave cost projections (P1–P6).
2. **O'ahu:** a single-bus PyPSA model with 6 wave sites, same years, with and without the Hawai'i RPS.
3. Compare each case with a no-wave reference.

**Status:** complete. The report, executive summary and poster are in `deliverables/`. The California runs of the report are the
`lv1.25_halfcap_max3.8` variant of `notebooks/ca_pathway.py` (transmission expansion up to 1.25× today's line
volume, each wave site capped at min(half its upper bound, 3.8 GW)).

## Repository layout

**Deliverables**

- `deliverables/`: the final report (`Final_Report.pdf`), its executive summary (`Executive_Summary.pdf`) and the
  poster (`Poster.pdf`).

**California model**

- `notebooks/ca_pathway.py`: the 2030–2045 pathway runs (policies, wave cost projections, variants). Launch
  scripts are in `scripts/runs/`. Results go to `outputs/pathway_<variant>/<scenario>/`.
- `notebooks/wave_power.py`: adds the wave sites to a network (hub bus, generator, export link, costs, caps).
- `notebooks/california_2035.ipynb` and `notebooks/run_scenario.py`: run one single-year scenario (2035 or 2040).
  The shared logic is in `notebooks/ca_helpers.py`.
- `notebooks/spatial_resolution.ipynb`: compares ways to split California into nodes (4 zones, 58 counties, the
  25-node base). It never solves anything. The logic is in `notebooks/spatial_helpers.py`.
- `scripts/`: figure scripts for the report (`make_*.py`) and scripts that rebuild `base/` (`update_base*.py`).
- `base/`: the networks built by PyPSA-USA, so nothing needs rebuilding: single-year 2035 and 2040 (25 nodes,
  4 zones) and the multi-year pathway networks. `base/spatial/` holds the data behind the spatial-resolution
  notebook.
- `configs/`: PyPSA-USA config overlays used to build `base/`, and the 25-node county grouping.
- `ASSUMPTIONS.md`: model setup, changes vs. the PyPSA-USA reference, known issues, how to rebuild `base/`.
- `pypsa-usa/`: PyPSA-USA v1.0.0 with our changes, as a git submodule pointing to our fork
  ([mat0209/pypsa-usa](https://github.com/mat0209/pypsa-usa), branch `wave-to-grid`).

**Wave data**

- `data/wave/`: the wave inputs the models read: site coordinates and nodes (`wave_sites.csv`), 3-hourly
  generation profiles, site capacity bounds, and cost projections P1–P6 (`wave_costs.csv`, `cost_projections/`).
  `data/wave/archive_2035/` keeps the earlier 2035 inputs.
- `wave_energy/`: the first exploration of the resource (11 WECC sites, densities, three cost tiers) and its
  figures. The models do not read it.

**O'ahu model**

- `oahu/`: the O'ahu model, its inputs, results and figures. See `oahu/README.md`.

**Results**

- `outputs/pathway_lv1.25_halfcap_max3.8/`: the final California runs used in the report (14 pathways: base and
  SB 100 × no wave and P1–P6), with tables and figures per year and the summary `pathways_careful2045.csv`.
- `outputs/<scenario>/`: tables (CSV) and figures (PNG) of each single-year scenario, plus `outputs/comparison.csv`.
- `report_figures/`: the report's hourly, cost Sankey and map figures, the script that rebuilds them from
  `outputs/` and `oahu/results/`, and the wave cost and method figures.
- `outputs/archive_2035/`: the early 2035 runs (4 zones vs 25 nodes, HiGHS vs Gurobi, first wave runs) and their
  comparison table. The report does not use them.
- Solved networks (`network.nc`) are not in git: they are large and can be regenerated.

## Getting started

1. **Clone with the submodule:**

   ```bash
   git clone --recursive https://github.com/mat0209/Wave-energy-to-grid-CA.git
   cd Wave-energy-to-grid-CA
   ```

2. **Python environment** (needs [uv](https://docs.astral.sh/uv/)):

   ```bash
   cd pypsa-usa && uv sync && cd ..
   uv pip install --python pypsa-usa/.venv/bin/python ipykernel nbstripout "gurobipy==13.0.3"
   ```

   On macOS, if `uv sync` fails building `datrie` with a linker error, prefix it with an older SDK, e.g.
   `SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk uv sync`.

3. **Gurobi license:** request a free academic license at [gurobi.com](https://www.gurobi.com/academia/academic-program-and-licenses/),
   download `gurobi.lic` from the WLS Manager and put it in your home folder (`~/gurobi.lic`).

4. **Keep notebook outputs out of git** (once per clone):

   ```bash
   pypsa-usa/.venv/bin/nbstripout --install --attributes .gitattributes
   ```

5. **Run:**
   - One California pathway, from the repo root:
     `pypsa-usa/.venv/bin/python notebooks/ca_pathway.py --variant lv1.25_halfcap_max3.8 sb100:P2`
     (`--all --list` prints every scenario). A pathway takes 1–2 h with Gurobi.
   - One single-year scenario: open `notebooks/california_2035.ipynb`, select the kernel
     `pypsa-usa/.venv/bin/python`, set `SCENARIO` to a new name and run all cells. A solve takes ~15 min and
     over 6 GB of RAM, so close other heavy apps. For quick tests, `NETWORK = "zones4"` takes 2–4 min.
   - O'ahu: see `oahu/README.md`.

## Working together

- Work on a branch and open a pull request. Give each scenario its own name so results don't overwrite each other.
- **Changing PyPSA-USA code** (in `pypsa-usa/`): commit and push inside `pypsa-usa/` on branch `wave-to-grid`
  (to the fork), then commit the updated `pypsa-usa` pointer in this repo.
- After pulling, run `git submodule update` so `pypsa-usa/` matches the version this repo expects.

## License

The code in this repository is under the [MIT License](LICENSE). PyPSA and PyPSA-USA are also MIT-licensed.
Input data (wave hindcast, EIA, NREL and other sources) stay under the terms of their providers, and the
report, executive summary and poster in `deliverables/` are the authors' work, shared for reference.
