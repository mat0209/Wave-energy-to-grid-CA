"""2045 system cost by component, stacked bars: no clean target, clean target without wave, clean target with wave P1, P2, P3.

California: <run>/2045/costs.csv (annualized capex + opex by carrier, G$/yr), run set
pathway_lv1.25_halfcap_max3.8. Writes outputs/pathway_lv1.25_halfcap_max3.8/fig_cost_stack_ca_2045.png/.pdf
Oʻahu: rebuilt from the saved networks (results/oahu/networks/<policy>_<wave>_<year>.nc): capacity built in
2030 and 2040 and still in service in 2045 (annualized at its build-year cost) + 2045 new builds + 2045
operating cost. This matches system_cost_musd in pathways.csv. Writes oahu/results/oahu/fig_cost_stack_oahu_2045.png/.pdf
"""
import logging
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[1]
CA_DIR = ROOT / "outputs" / "pathway_lv1.25_halfcap_max3.8"
OAHU = Path.home() / "Documents" / "oahu-wave" / "oahu"

# group: (colour, black edge); stacked bottom to top in this order
STYLE = {
    "Transmission": ("#ffa07a", False),
    "Other": ("#8e44ad", False),
    "Land-based wind": ("#5bbdf8", False),
    "Battery storage": ("#ccffc4", True),
    "Offshore wind": ("#0000ff", False),
    "Solar": ("#ecce4c", True),
    "Wave": ("#ee33f5", False),
}
# Oʻahu: land-based wind stays in Other; biodiesel (the RPS's clean firm fuel) gets its own group
STYLE_OAHU = {g: v for g, v in STYLE.items() if g != "Land-based wind"}
STYLE_OAHU = dict(list(STYLE_OAHU.items())[:2] + [("Oil", ("#000000", False)), ("Biodiesel", ("#3b7d23", False))] + list(STYLE_OAHU.items())[2:])
CA_ROWS = {
    "Transmission": ["Ac", "Dc", "Wave export cable"],
    "Land-based wind": ["Onshore Wind"],
    "Battery storage": ["4Hr_Battery_Storage", "8Hr_Battery_Storage", "Battery Storage"],
    "Offshore wind": ["Floating Offshore Wind"],
    "Solar": ["Solar"],
    "Wave": ["Wave"],
}
OAHU_CARRIERS = {
    "Transmission": [],                 # wave cables are free (in wave CapEx); the offshore wind cable is in its CapEx
    "Oil": ["lsfo", "diesel"],
    "Biodiesel": ["biodiesel"],
    "Battery storage": ["battery"],
    "Offshore wind": ["offwind"],
    "Solar": ["solar", "rooftop_solar"],
    "Wave": ["wave", "wave_export"],
}


def ca_case(policy, wave):
    folder = f"25bus_{policy}_2030-2045_{'nowave' if wave == 'none' else 'wave-' + wave}_careful2045"
    c = pd.read_csv(CA_DIR / folder / "2045" / "costs.csv", index_col="carrier")["total_G$"].drop("TOTAL")
    out = {g: c.reindex(r).fillna(0).sum() for g, r in CA_ROWS.items()}
    named = {r for rows in CA_ROWS.values() for r in rows}
    out["Other"] = c[[r for r in c.index if r not in named]].sum()      # includes export revenue (negative)
    return pd.Series(out)[list(STYLE)]


def oahu_case(policy, wave):
    import pypsa
    logging.disable(logging.WARNING)
    net = lambda y: pypsa.Network(OAHU / "results" / "oahu" / "networks" / f"{policy}_{wave}_{y}.nc")
    by = {}

    def add_builds(n, year):
        for df in (n.generators, n.storage_units, n.links):
            d = df[df.p_nom_extendable & (df.p_nom_opt > 0.1)]
            d = d[year + d.lifetime > 2045]           # still in service in 2045
            for car, v in (d.p_nom_opt * d.capital_cost).groupby(d.carrier).sum().items():
                by[car] = by.get(car, 0.0) + v

    for y in (2030, 2040):
        add_builds(net(y), y)
    n = net(2045)
    add_builds(n, 2045)
    op = n.statistics.opex(groupby="carrier")
    op = op.iloc[:, 0] if isinstance(op, pd.DataFrame) else op
    for car, v in op.groupby(level="carrier").sum().items():
        by[car] = by.get(car, 0.0) + v
    s = pd.Series(by) / 1e6                           # M$/yr
    out = {g: s.reindex(cs).fillna(0).sum() for g, cs in OAHU_CARRIERS.items()}
    named = {c for cs in OAHU_CARRIERS.values() for c in cs}
    other = [c for c in s.index if c not in named]
    out["Other"] = s[other].sum()
    print(f"Oʻahu {policy} {wave}: total {s.sum():.1f} M$/yr; Other = {sorted(other)}")
    return pd.Series(out)[list(STYLE_OAHU)]


def flow(ax, x0, x1, b0, t0, b1, t1, colour):
    """Translucent band from one bar segment (right edge x0) to the next bar's segment (left edge x1)."""
    from matplotlib.path import Path as MPath
    from matplotlib.patches import PathPatch
    m = (x0 + x1) / 2
    verts = [(x0, b0), (m, b0), (m, b1), (x1, b1), (x1, t1), (m, t1), (m, t0), (x0, t0), (x0, b0)]
    codes = [MPath.MOVETO, MPath.CURVE4, MPath.CURVE4, MPath.CURVE4, MPath.LINETO,
             MPath.CURVE4, MPath.CURVE4, MPath.CURVE4, MPath.CLOSEPOLY]
    ax.add_patch(PathPatch(MPath(verts, codes), facecolor=colour, edgecolor="none", alpha=0.28, zorder=1))


def chart(cases, unit, fmt, title, footnote, path, style=STYLE, groups=None, link_groups=True):
    """cases: {bar label: component Series}.  groups: lists of bar labels; the first bar of each group is its
    no-wave reference, and every other bar in the group is labelled with the wave saving against it.  The first
    bar of the second group is labelled with what the clean target adds over the first group's reference.
    Default: [[no target], [clean target, clean target + wave ...]] with flows linking the two groups."""
    labels = list(cases)
    groups = groups or [labels[:1], labels[1:]]
    gap = 0 if link_groups else 0.9
    xs, x = {}, 0.0
    for gi, g in enumerate(groups):
        for lab in g:
            xs[lab] = x
            x += 1.5
        x += gap
    fig, ax = plt.subplots(figsize=(4.2 + 2.6 * len(labels) + 2 * gap * (len(groups) - 1), 6.8))
    W = 0.55
    big = max(s.sum() for s in cases.values())
    segs = {}                                  # per bar: {group: (bottom, top)}
    for lab in labels:
        s, x = cases[lab], xs[lab]
        bottom, seg = 0.0, {}
        for g, v in s.items():
            fc, edge = style[g]
            ax.bar(x, v, W, bottom=bottom, color=fc, edgecolor="#000000" if edge else "white",
                   linewidth=0.8 if edge else 0.5, zorder=2)
            if abs(v) >= 0.035 * big:
                ax.text(x, bottom + v / 2, fmt(v), ha="center", va="center", fontsize=9.5, fontweight="bold",
                        color="white" if g in ("Offshore wind", "Other", "Wave", "Biodiesel", "Oil") else "black", zorder=3)
            seg[g] = (bottom, bottom + v)
            bottom += v
        segs[lab] = seg
        ax.text(x, bottom + 0.015 * big, fmt(bottom, unit=True), ha="center", va="bottom", fontsize=11,
                fontweight="bold", zorder=3)
    order = [l for g in groups for l in g]
    pairs = [(g[i], g[i + 1]) for g in groups for i in range(len(g) - 1)]
    if link_groups:
        pairs += [(groups[i][-1], groups[i + 1][0]) for i in range(len(groups) - 1)]
    for l0, l1 in pairs:
        for g in style:
            (b0, t0), (b1, t1) = segs[l0][g], segs[l1][g]
            if abs(t0 - b0) + abs(t1 - b1) > 1e-9:
                flow(ax, xs[l0] + W / 2, xs[l1] - W / 2, b0, t0, b1, t1, style[g][0])
    tot = {l: cases[l].sum() for l in labels}
    r0, r1 = groups[0][0], groups[1][0]        # clean target vs. no target, both without wave
    d = tot[r1] - tot[r0]
    if link_groups and order.index(r1) == order.index(r0) + 1:
        y = max(tot[r0], tot[r1]) + 0.11 * big
        ax.annotate("", (xs[r1] - 0.05, y), (xs[r0] + 0.05, y), arrowprops=dict(arrowstyle="-|>", color="#555555", lw=1.4))
        ax.text((xs[r0] + xs[r1]) / 2, y + 0.012 * big, f"clean target adds\n{fmt(abs(d), unit=True)} ({100 * abs(d) / tot[r0]:.1f}%)",
                ha="center", va="bottom", fontsize=10.5, fontweight="bold", color="#333333")
    else:
        ax.text(xs[r1], tot[r1] + 0.075 * big, f"clean target adds\n{fmt(abs(d), unit=True)} ({100 * abs(d) / tot[r0]:.1f}%)\nvs. no target",
                ha="center", va="bottom", fontsize=10.5, fontweight="bold", color="#333333")
    for g in groups:                           # each wave bar vs. its group's no-wave bar
        for lab in g[1:]:
            d = tot[g[0]] - tot[lab]
            ax.text(xs[lab], tot[lab] + 0.075 * big, f"wave saves\n{fmt(d, unit=True)} ({100 * d / tot[g[0]]:.1f}%)",
                    ha="center", va="bottom", fontsize=10.5, fontweight="bold", color="#333333")
    if not link_groups:                        # light divider between groups
        for i in range(len(groups) - 1):
            xd = (xs[groups[i][-1]] + xs[groups[i + 1][0]]) / 2
            ax.axvline(xd, color="#cccccc", lw=1, ls=(0, (4, 3)), zorder=0)
    xs = [xs[l] for l in labels]
    ax.set_xticks(xs, labels, fontsize=10.5)
    ax.set_xlim(-0.55, xs[-1] + 0.55)
    ax.set_ylim(0, big * 1.25)
    ax.set_ylabel(f"2045 annual system cost ({unit})".replace("$", r"\$"))
    ax.set_title(title, loc="left", fontweight="bold", fontsize=12)
    ax.grid(axis="y", color="#e6e6e6")
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    handles = [Patch(facecolor=style[g][0], edgecolor="#000000" if style[g][1] else style[g][0], label=g)
               for g in reversed(list(style))]
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.0, 1.0), frameon=False, fontsize=10)
    fig.text(0.01, -0.01, footnote, fontsize=8.5, color="#555555", va="top")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(path.with_suffix(f".{ext}"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("wrote", path.with_suffix(".png"))


def main():
    ca = {"Base (no target)\nno wave": ca_case("base", "none"),
          "SB 100\nno wave": ca_case("sb100", "none"),
          **{f"SB 100\nwave {w}": ca_case("sb100", w) for w in ("P1", "P2", "P3")}}
    gfmt = lambda v, unit=False: f"${v:.1f}B/yr" if unit else f"{v:.1f}"
    print(pd.DataFrame(ca).round(2).to_string())
    chart(ca, "$B/yr", gfmt, "California 2045 system cost by component: no target, SB 100, and SB 100 with wave P1–P3",
          "Annualized capital + operating cost of every asset in service in 2045, California 25-node model, transmission up "
          "to +25%, wave sites ≤ min(½ upper bound, 3.8 GW).\nTransmission = existing + new AC/DC lines and wave export "
          "cables. Other = hydro, geothermal, gas, nuclear, biomass, oil and imports, minus export revenue.\nBands between bars show how each component changes from one case to the next. Wave savings are vs. the clean-target no-wave bar.",
          CA_DIR / "fig_cost_stack_ca_2045")

    oa = {"Least cost (no target)\nno wave": oahu_case("least_cost", "none"),
          "Hawaiʻi RPS\nno wave": oahu_case("rps", "none"),
          **{f"Hawaiʻi RPS\nwave {w}": oahu_case("rps", w) for w in ("P1", "P2", "P3")}}
    mfmt = lambda v, unit=False: f"${v:,.0f}M/yr" if unit else f"{v:,.0f}"
    print(pd.DataFrame(oa).round(1).to_string())
    chart(oa, "$M/yr", mfmt, "Oʻahu 2045 system cost by component: no target, Hawaiʻi RPS, and RPS with wave P1–P3",
          "Annualized cost of capacity built 2030–2045 and still in service + 2045 operating cost (fuel and O&M), Oʻahu "
          "single-bus model. Existing plants' fixed costs are sunk and not\nincluded. Transmission is $0: wave cables are in "
          "the wave CapEx and the offshore wind cable in its CapEx. Oil = LSFO and diesel. Other = waste (H-POWER) "
          "and land-based wind.\nBands between bars show how each component changes from one case to the next. Wave savings are vs. the clean-target no-wave bar.",
          OAHU / "results" / "oahu" / "fig_cost_stack_oahu_2045", style=STYLE_OAHU)

    # both policies side by side: no wave, wave P2, wave P5
    ws = ("none", "P2", "P5")
    name = lambda pol, w: f"{pol}\n{'no wave' if w == 'none' else 'wave ' + w}"
    ca2 = {name(lab, w): ca_case(pol, w) for pol, lab in (("base", "No target"), ("sb100", "SB 100")) for w in ws}
    print(pd.DataFrame(ca2).round(2).to_string())
    l = list(ca2)
    chart(ca2, "$B/yr", gfmt, "California 2045 system cost by component: no wave, wave P2 and wave P5, without and with SB 100",
          "Annualized capital + operating cost of every asset in service in 2045, California 25-node model, transmission up "
          "to +25%, wave sites ≤ min(½ upper bound, 3.8 GW).\nTransmission = existing + new AC/DC lines and wave export "
          "cables. Other = hydro, geothermal, gas, nuclear, biomass, oil and imports, minus export revenue.\nBands show how "
          "each component changes from one case to the next. Wave savings are vs. the no-wave bar of the same policy.",
          CA_DIR / "fig_cost_stack_ca_2045_P2_P5", groups=[l[:3], l[3:]], link_groups=False)
    oa2 = {name(lab, w): oahu_case(pol, w) for pol, lab in (("least_cost", "No target"), ("rps", "Hawaiʻi RPS")) for w in ws}
    print(pd.DataFrame(oa2).round(1).to_string())
    l = list(oa2)
    chart(oa2, "$M/yr", mfmt, "Oʻahu 2045 system cost by component: no wave, wave P2 and wave P5, without and with the Hawaiʻi RPS",
          "Annualized cost of capacity built 2030–2045 and still in service + 2045 operating cost (fuel and O&M), Oʻahu "
          "single-bus model. Existing plants' fixed costs are sunk and not\nincluded. Transmission is $0: wave cables are in "
          "the wave CapEx and the offshore wind cable in its CapEx. Oil = LSFO and diesel. Other = waste (H-POWER) "
          "and land-based wind.\nBands show how each component changes from one case to the next. Wave savings are vs. "
          "the no-wave bar of the same policy.",
          OAHU / "results" / "oahu" / "fig_cost_stack_oahu_2045_P2_P5", style=STYLE_OAHU,
          groups=[l[:3], l[3:]], link_groups=False)


if __name__ == "__main__":
    main()
