"""2045 California winter-week dispatch, grouped by technology, in the project's legend colours.

Usage: python scripts/make_dispatch_week.py [--policy sb100] [--wave P2] [--variant lv1.25_halfcap_max3.8]
Writes <run>/2045/dispatch_winter_week_grouped.png
"""
import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "notebooks"))
import ca_helpers as ca  # noqa: E402
import ca_pathway  # noqa: E402

OUT = ROOT / "outputs"
FOLDERS = {"lv1.25_halfcap_max3.8": "pathway_lv1.25_halfcap_max3.8",
           "lv1.25_halfcap": "pathway_lv1.25_halfcap", "default": "pathway"}

# group: (carriers in ca_balance, colour, black edge)
GROUPS = {
    "Natural Gas": (["CCGT", "OCGT", "CCGT-95CCS"], "#808080", False),
    "Oil": (["oil"], "#000000", False),
    "Geo": (["geothermal"], "#ee3524", False),
    "Biomass": (["biomass"], "#3b7d23", False),
    "Waste": (["waste"], "#f2a93b", False),
    "Other": (["nuclear", "coal"], "#8e44ad", False),   # + any ungrouped carrier and any group too small to see
    "Hydro": (["hydro", "ror"], "#b4c3de", False),
    "Wave": (["wave"], "#ee33f5", False),
    "Wind": (["onwind"], "#5bbdf8", False),
    "Offshore Wind": (["offwind_floating"], "#0000ff", False),
    "Solar": (["solar"], "#ecce4c", True),
    "Storage": ([], "#ccffc4", True),          # every storage unit's discharge
}
IMPORT_COLOUR = "#ffffff"   # imports / exports: white with grey hatching (not in the legend palette)


def grouped(bal, storage_carriers):
    pos, neg = {}, {}
    used = set()
    for name, (carriers, *_) in GROUPS.items():
        cs = storage_carriers if name == "Storage" else [c for c in carriers if c in bal]
        used.update(cs)
        pos[name] = bal[cs].sum(axis=1) if cs else 0.0 * bal.iloc[:, 0]
    pos["Imports"] = bal["imports"]
    neg["Storage (charging)"] = bal[[f"{c} charging" for c in storage_carriers if f"{c} charging" in bal]].sum(axis=1)
    neg["Exports"] = bal["exports"]
    used.update({"imports", "exports", "losses"} | {f"{c} charging" for c in storage_carriers})
    left = [c for c in bal if c not in used]
    if left:
        print("added to Other:", left)
        pos["Other"] = pos["Other"] + bal[left].clip(lower=0).sum(axis=1)
    pos = pd.DataFrame(pos)
    small = [c for c in pos if c not in ("Other", "Imports") and not (pos[c] > 0.05).any()]
    if small:
        print("too small to see, added to Other:", small)
        pos["Other"] += pos[small].sum(axis=1)
        pos = pos.drop(columns=small)
    return pos, pd.DataFrame(neg)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--policy", default="sb100")
    p.add_argument("--wave", default="P2")
    p.add_argument("--variant", default="lv1.25_halfcap_max3.8")
    a = p.parse_args()
    wave = "nowave" if a.wave == "none" else f"wave-{a.wave}"
    folder = OUT / FOLDERS[a.variant] / f"25bus_{a.policy}_2030-2045_{wave}_careful2045"
    run = folder / "2045"
    n = ca_pathway.period_view(ca.load(folder / "network.nc"), 2045)

    bal, load = ca.ca_balance(n)
    storage = list(n.storage_units.carrier.unique())
    ts = load.index.get_level_values("timestep")
    idx = ca._week(load.index, pd.Timestamp(f"{ts[0].year}-01-15"))
    pos, neg = grouped(bal.loc[idx] / 1e3, storage)
    pos = pos.loc[:, (pos > 0.05).any()]
    neg = neg.loc[:, (neg < -0.05).any()]
    x = ca.local_time(idx).tz_localize(None)

    style = {k: (v[1], v[2]) for k, v in GROUPS.items()}
    style["Imports"] = (IMPORT_COLOUR, False)

    fig, ax = plt.subplots(figsize=(11, 4.8))
    polys = ax.stackplot(x, [pos[c].clip(lower=0) for c in pos], colors=[style[c][0] for c in pos],
                         linewidth=0)
    for poly, c in zip(polys, pos):
        if c == "Imports":
            poly.set_hatch("////")
            poly.set_edgecolor("#9a9a9a")
        elif style[c][1]:
            poly.set_edgecolor("#000000")
            poly.set_linewidth(0.6)
    npolys = ax.stackplot(x, [neg[c].clip(upper=0) for c in neg],
                          colors=["#ccffc4" if c.startswith("Storage") else IMPORT_COLOUR for c in neg],
                          linewidth=0, alpha=0.9)
    for poly, c in zip(npolys, neg):
        poly.set_edgecolor("#000000" if c.startswith("Storage") else "#9a9a9a")
        poly.set_linewidth(0.6)
        poly.set_hatch("...." if c.startswith("Storage") else "\\\\\\\\")
    ax.plot(x, load.loc[idx] / 1e3, color="#111111", linewidth=2.2, linestyle="--")
    ax.axhline(0, color="#444444", linewidth=0.8)

    handles = []
    for c in reversed(list(pos)):
        fc, edge = style[c]
        h = Patch(facecolor=fc, edgecolor="#000000" if edge else ("#9a9a9a" if c == "Imports" else fc),
                  hatch="////" if c == "Imports" else None, label=c)
        handles.append(h)
    for c in neg:
        st = c.startswith("Storage")
        handles.append(Patch(facecolor="#ccffc4" if st else IMPORT_COLOUR, edgecolor="#000000" if st else "#9a9a9a",
                             hatch="...." if st else "\\\\\\\\", label=c))
    handles.append(plt.Line2D([], [], color="#111111", linewidth=2.2, linestyle="--", label="California load"))
    ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False, fontsize=10)

    pol = {"sb100": "SB 100", "base": "Base"}[a.policy]
    ax.set_title(f"California 2045 dispatch, winter week (mid-January): {pol}, wave {a.wave}",
                 loc="left", fontweight="bold")
    ax.set_ylabel("GW  (below zero: charging and exports)")
    ax.set_xlabel("Pacific Standard Time (UTC−8)")
    ax.xaxis.set_major_formatter(plt.matplotlib.dates.DateFormatter("%b %d"))
    ax.grid(axis="y", color="#e6e6e6")
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    f = run / "dispatch_winter_week_grouped.png"
    fig.savefig(f, dpi=200)
    print("wrote", f)
    print("week totals (TWh):", (pos.sum() * 3 / 1e3).round(2).to_dict())


if __name__ == "__main__":
    main()
