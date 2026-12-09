"""Poster version of an Oʻahu network map: zoomed on the island, census tract lines, fonts doubled, only the
transmission and undeveloped-wave-site legends, and labels only on the wave sites that were built.

Usage: python make_poster_map.py [case ...]      (default: oahu_rps_P2_2045)
Writes results/oahu/pypsa_plots/<case>_capacity_map_poster.png and .pdf
Census tracts: data/raw/census/tracts_hi_2023/cb_2023_15_tract_500k.shp (Census cartographic boundary, Hawaii); skipped if absent.
"""
import logging
import sys

import cartopy.crs as ccrs
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pypsa
from cartopy.mpl.ticker import LatitudeFormatter, LongitudeFormatter
from matplotlib.collections import PatchCollection
from matplotlib.patches import Circle
from pypsa.plot import add_legend_lines

import make_pypsa_plots as mp

FS = 2.0                                     # font scale vs. the standard maps
EXTENT = (-158.36, -157.55, 21.23, 21.79)    # island plus all six wave sites, little open ocean
TRACTS = mp.RAW / "census" / "tracts_hi_2023" / "cb_2023_15_tract_500k.shp"


def frame(ax, extent):
    ax.axis("on")
    ax.set_facecolor(mp.OCEAN)
    ax.set_xticks(np.round(np.linspace(extent[0], extent[1], 5)[1:-1], 2), crs=ccrs.PlateCarree())
    ax.set_yticks(np.round(np.linspace(extent[2], extent[3], 4)[1:-1], 2), crs=ccrs.PlateCarree())
    ax.xaxis.set_major_formatter(LongitudeFormatter(number_format=".2f"))
    ax.yaxis.set_major_formatter(LatitudeFormatter(number_format=".2f"))
    ax.tick_params(labelsize=8.5 * FS, direction="in", length=6, top=True, right=True)
    ax.set_xlabel("Longitude", fontsize=9.5 * FS)
    ax.set_ylabel("Latitude", fontsize=9.5 * FS)
    ax.set_extent(extent, crs=ccrs.PlateCarree())


def sites(n, ax):
    for label, x, y, mw in mp.wave_sites(n):
        if mw < 1.0:                         # undeveloped: dashed ring, no label
            ax.add_patch(Circle((x, y), mp.UNDEVELOPED_R, transform=ccrs.PlateCarree(), facecolor="none",
                                edgecolor=mp.CAT_COLOR["Wave"], linewidth=2.4, linestyle=(0, (3, 2)), zorder=6))
        else:
            right = x + 0.17 < EXTENT[1]     # label beside the circle if it fits, otherwise below it
            ax.text(x + 0.045 if right else x, y if right else y - 0.05, f"{label}\n{mw:,.0f} MW",
                    ha="left" if right else "center", va="center" if right else "top", fontsize=8.5 * FS,
                    color="#222222", fontweight="bold", zorder=7, transform=ccrs.PlateCarree(), linespacing=1.1)


def draw(name):
    path, title, _, rmax, states, e_ex, e_new, tx_unit, tx_per = mp.CASES[name]
    n = pypsa.Network(path)
    mp.sanitize(n)
    s = mp.by_bus(n, "optimal_capacity", 1)
    area_per_unit = rmax ** 2 / s.groupby(level="bus").sum().max()

    w_exist = [2 * (1.2 + 1.5 * i) for i in range(len(e_ex) - 1)]
    w_new = [2 * (2.5 + 1.6 * i) for i in range(len(e_new) - 1)]
    links = n.links[~n.links.carrier.isin(["imports", "exports", "unspecified_imports"])]
    lk_e, lk_n, *_ = mp.corridor_widths(links, "p_nom", "p_nom_opt", "p_nom_extendable", e_ex, e_new, tx_per,
                                        w_exist, w_new)
    link_e, link_n = lk_e.reindex(n.links.index).fillna(0.0), lk_n.reindex(n.links.index).fillna(0.0)

    fig, ax = plt.subplots(figsize=(14, 11.5), subplot_kw={"projection": ccrs.PlateCarree()})
    mp.draw_land(ax, EXTENT, states)
    if TRACTS.exists():
        tr = gpd.read_file(TRACTS).to_crs(4326)
        tr = tr[tr.COUNTYFP == "003"]        # Honolulu County = Oʻahu
        ax.add_geometries(tr.geometry, crs=ccrs.PlateCarree(), facecolor="none", edgecolor="#b8b8b8",
                          linewidth=0.45, zorder=0.6)
    else:
        print(f"no census tracts at {TRACTS}: drawn without them")
    common = dict(ax=ax, geomap=False, boundaries=EXTENT, auto_scale_branches=True)
    n.plot.map(bus_size=0, bus_alpha=0, line_width=0, link_width=link_e, line_color=mp.EXIST_TX,
               link_color=mp.EXIST_TX, **common)
    n.plot.map(bus_size=s * area_per_unit, bus_color=mp.CAT_COLOR, line_width=0, link_width=link_n,
               line_color=mp.NEW_TX, link_color=mp.NEW_TX, link_alpha=mp.NEW_TX_ALPHA, **common)
    for coll in ax.collections:
        if isinstance(coll, PatchCollection) and coll.get_zorder() == 5:
            coll.set_edgecolor(mp.PIE_EDGE)
            coll.set_linewidth(0.7)
    frame(ax, EXTENT)
    ax.set_title(title.replace("O'ahu", "Oʻahu"), fontsize=10 * FS)
    sites(n, ax)

    bins = lambda e: [f"{a:g} - {b:g}" for a, b in zip(e[:-1], e[1:])]
    y0 = -0.09
    add_legend_lines(ax, w_exist, bins(e_ex), patch_kw=dict(color=mp.EXIST_TX),
                     legend_kw=dict(loc="upper left", bbox_to_anchor=(0.0, y0), frameon=False, fontsize=8.5 * FS,
                                    title=f"Existing Tx ({tx_unit})", title_fontsize=9 * FS, handlelength=1.6))
    add_legend_lines(ax, w_new, bins(e_new), patch_kw=dict(color=mp.NEW_TX, alpha=mp.NEW_TX_ALPHA),
                     legend_kw=dict(loc="upper left", bbox_to_anchor=(0.33, y0), frameon=False, fontsize=8.5 * FS,
                                    title=f"New Tx ({tx_unit})", title_fontsize=9 * FS, handlelength=1.6))
    if any(mw < 1.0 for *_, mw in mp.wave_sites(n)):
        leg = ax.legend([Circle((0, 0), 1)], ["Wave site,\nnot developed"], handler_map={Circle: mp._DashedRing()},
                        loc="upper left", bbox_to_anchor=(0.64, y0 - 0.03), frameon=False, fontsize=8.5 * FS,
                        handlelength=1.6, handleheight=1.6)
        ax.add_artist(leg)

    out = mp.OUT / f"{name}_capacity_map_poster"
    for ext in ("png", "pdf"):
        fig.savefig(out.with_suffix(f".{ext}"), dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", out.with_suffix(".png"))


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for case in sys.argv[1:] or ["oahu_rps_P2_2045"]:
        draw(case)
