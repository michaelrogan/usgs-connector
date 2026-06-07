"""
USGS Minerals MCP Connector (SRC-USGS-MIN, free)
=================================================

A Model Context Protocol server that gives Claude the supply-side commodities
lens from the USGS Mineral Commodity Summaries (MCS): country production
concentration (HHI), reserves, U.S. net import reliance, and the byproduct map.
It complements SRC-COMMODPX (which is price-side) and powers two frameworks:

  * Structural Growth -> supply-risk / concentration lens on a company's key inputs
  * CSR (Commodity Signal Reflexivity) -> Gate 1b supply elasticity (a concentrated,
    byproduct-constrained, high-import-reliance input = a supply base that
    structurally cannot chase price)

Tools:
  * mineral_profile      -> one mineral: production shares + HHI + concentration
                            band, reserves + reserves HHI, U.S. net import
                            reliance, byproduct parents (supply-inelasticity flag)
  * concentration_ranking-> HHI / net-import-reliance leaderboard across the set
                            (scan the universe for the most supply-fragile inputs)
  * byproduct_map        -> which minerals ride on which host metals (and why that
                            makes their supply price-inelastic)

WHY HHI + BYPRODUCT + NIR ARE THE HIGH-VALUE ADD:
  * HHI (Herfindahl-Hirschman Index, sum of squared country % shares, 0-10000) is
    the formal measure of how concentrated supply is in a few countries.
  * A BYPRODUCT mineral (e.g. gallium from alumina, cobalt from copper/nickel,
    tellurium from copper) cannot have its supply respond to its own price — the
    host metal's economics govern output. That is the cleanest "supply can't chase
    price" signal CSR Gate 1b looks for.
  * NET IMPORT RELIANCE (NIR) is the U.S. exposure: 100% reliant + one dominant
    supplier = a policy/CFIUS/export-control fault line (cf. China's 2023-24
    controls on gallium, germanium, antimony).

DATA: bundled from the USGS Mineral Commodity Summaries 2025 (2024 production
data), DOI 10.3133/mcs2025; data release DOI 10.5066/P13XCP3R (CC0 1.0, public
domain). Country shares are rounded from the USGS "World Mine Production and
Reserves" tables; some minor-producer shares are approximate. The COMPUTATION is
exact; the underlying figures are an annual snapshot. To refresh, pull the latest
per-commodity sheets at pubs.usgs.gov/periodicals/mcs<YEAR>/ and update DATA.

PIT: MCS is annual and stable within a year (treat as PIT_FULL by edition); record
the MCS edition with any backtest.

Self-contained: NO external network calls, no API key. Instant and unblockable.

Transports: stdio (default) or streamable-http (MCP_TRANSPORT=http -> /mcp).
"""

from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

MCS_EDITION = "USGS MCS 2025 (2024 production data)"

# ----------------------------------------------------------------------------
# Bundled dataset — USGS MCS 2025. Shares in % of world mine production /
# world reserves. nir = U.S. net import reliance (% of apparent consumption);
# None where USGS withholds or the U.S. is a net exporter (see note).
# byproduct_of = host metal(s) whose economics govern this mineral's supply.
# ----------------------------------------------------------------------------

DATA: dict[str, dict[str, Any]] = {
    "rare_earths": {
        "name": "Rare earths (REO)",
        "production": {"China": 69, "United States": 12, "Myanmar": 8, "Australia": 3,
                       "Thailand": 3, "Nigeria": 3, "India": 1, "Russia": 1},
        "reserves": {"China": 49, "Brazil": 23, "India": 8, "Australia": 6,
                     "Russia": 4, "Vietnam": 4, "United States": 2, "Greenland": 2},
        "nir": 80, "byproduct_of": [],
        "note": "China ~69% mined and ~85-90% of separation/refining. Co-mined with "
                "iron at Bayan Obo. Heavy REEs (Dy, Tb) even more China/Myanmar-concentrated.",
    },
    "cobalt": {
        "name": "Cobalt",
        "production": {"DR Congo": 76, "Indonesia": 10, "Russia": 2, "Australia": 2,
                       "Canada": 2, "Philippines": 2, "Cuba": 1, "Madagascar": 1},
        "reserves": {"DR Congo": 55, "Australia": 16, "Cuba": 7, "Indonesia": 6,
                     "Russia": 3, "Philippines": 3, "Canada": 3},
        "nir": 76, "byproduct_of": ["copper", "nickel"],
        "note": "DRC ~76% of mine output; China leads refining. Byproduct of "
                "copper/nickel -> output set by those metals' economics, not cobalt price.",
    },
    "lithium": {
        "name": "Lithium",
        "production": {"Australia": 37, "Chile": 20, "China": 17, "Zimbabwe": 9,
                       "Argentina": 8, "Brazil": 4},
        "reserves": {"Chile": 33, "Australia": 21, "China": 14, "Argentina": 13},
        "nir": None, "byproduct_of": [],
        "note": "More diversified than other battery minerals. U.S. NIR >25% (much "
                "data withheld). China dominates downstream chemical conversion.",
    },
    "graphite": {
        "name": "Graphite (natural)",
        "production": {"China": 79, "Madagascar": 6, "Mozambique": 4, "Brazil": 3},
        "reserves": {"Turkey": 27, "Brazil": 22, "China": 16, "Madagascar": 8,
                     "Mozambique": 8},
        "nir": 100, "byproduct_of": [],
        "note": "U.S. 100% net import-reliant for natural graphite; China dominates "
                "mining AND spherical/coated anode processing.",
    },
    "gallium": {
        "name": "Gallium",
        "production": {"China": 98, "Japan": 1, "South Korea": 1},
        "reserves": {},  # not separately defined — contained in bauxite/zinc ores
        "nir": 100, "byproduct_of": ["aluminum", "zinc"],
        "note": "China ~98% of primary low-purity gallium. China export controls to "
                "the U.S. since 2023. Byproduct of alumina/zinc -> supply price-inelastic.",
    },
    "germanium": {
        "name": "Germanium",
        "production": {"China": 60, "Russia": 5, "Other": 35},
        "reserves": {}, "nir": 50, "byproduct_of": ["zinc", "coal"],
        "note": "China-dominated refining; export controls since 2023. Byproduct of "
                "zinc residues and coal fly ash -> inelastic. Shares approximate.",
    },
    "antimony": {
        "name": "Antimony",
        "production": {"China": 48, "Tajikistan": 17, "Russia": 5, "Myanmar": 5,
                       "Turkey": 4, "Bolivia": 3, "Australia": 2},
        "reserves": {"China": 29, "Russia": 18, "Bolivia": 14, "Tajikistan": 6},
        "nir": 85, "byproduct_of": [],
        "note": "China placed export controls on antimony (Dec 2024). No U.S. mine "
                "output; partly recovered from antimonial lead (batteries).",
    },
    "nickel": {
        "name": "Nickel",
        "production": {"Indonesia": 51, "Philippines": 11, "Russia": 5, "New Caledonia": 5,
                       "Australia": 5, "Canada": 5, "China": 4},
        "reserves": {"Indonesia": 42, "Australia": 21, "Brazil": 8, "Russia": 7},
        "nir": 48, "byproduct_of": [],
        "note": "Indonesia surged past 50% of mine production. Carries cobalt as a byproduct.",
    },
    "niobium": {
        "name": "Niobium",
        "production": {"Brazil": 88, "Canada": 9},
        "reserves": {"Brazil": 90, "Canada": 5}, "nir": 100, "byproduct_of": [],
        "note": "Brazil ~88% (one company dominant). U.S. 100% net import-reliant.",
    },
    "tantalum": {
        "name": "Tantalum",
        "production": {"DR Congo": 41, "Rwanda": 18, "Brazil": 9, "Nigeria": 8},
        "reserves": {"Brazil": 33, "Australia": 22}, "nir": 100, "byproduct_of": ["tin"],
        "note": "Central-Africa concentrated; often co-product of tin/lithium pegmatites.",
    },
    "tungsten": {
        "name": "Tungsten",
        "production": {"China": 80, "Vietnam": 5, "Russia": 3},
        "reserves": {"China": 53, "Australia": 11, "Russia": 9}, "nir": 100,
        "byproduct_of": [], "note": "China ~80% of mine output and reserves.",
    },
    "manganese": {
        "name": "Manganese",
        "production": {"South Africa": 36, "Gabon": 22, "Australia": 13, "China": 6},
        "reserves": {"South Africa": 37, "Australia": 16, "Brazil": 8}, "nir": 100,
        "byproduct_of": [], "note": "U.S. 100% net import-reliant for manganese ore.",
    },
    "platinum": {
        "name": "Platinum (PGM)",
        "production": {"South Africa": 67, "Russia": 11, "Zimbabwe": 8, "Canada": 4,
                       "United States": 3},
        "reserves": {"South Africa": 90, "Russia": 6}, "nir": 64,
        "byproduct_of": [], "note": "South Africa-dominant; palladium is co-produced.",
    },
    "palladium": {
        "name": "Palladium (PGM)",
        "production": {"Russia": 40, "South Africa": 36, "Canada": 9, "Zimbabwe": 7,
                       "United States": 6},
        "reserves": {"South Africa": 90, "Russia": 6}, "nir": 40,
        "byproduct_of": ["platinum", "nickel"],
        "note": "Russia + South Africa ~76%. Co-product of PGM/nickel mining.",
    },
    "copper": {
        "name": "Copper",
        "production": {"Chile": 23, "DR Congo": 13, "Peru": 10, "China": 8,
                       "United States": 6, "Indonesia": 4},
        "reserves": {"Chile": 19, "Peru": 10, "Australia": 10, "DR Congo": 8}, "nir": 36,
        "byproduct_of": [],
        "note": "Base metal, fairly diversified. HOST for cobalt, tellurium, "
                "molybdenum, rhenium, selenium byproducts.",
    },
    "tellurium": {
        "name": "Tellurium",
        "production": {"China": 60, "Japan": 10, "Russia": 8, "Sweden": 7},
        "reserves": {}, "nir": 25, "byproduct_of": ["copper"],
        "note": "Recovered from copper anode slimes -> supply tied to copper, not Te price.",
    },
    "vanadium": {
        "name": "Vanadium",
        "production": {"China": 70, "Russia": 16, "South Africa": 8, "Brazil": 6},
        "reserves": {"China": 39, "Australia": 24, "Russia": 16}, "nir": 100,
        "byproduct_of": ["iron", "titanium"],
        "note": "From titaniferous-magnetite/steel slag -> co/byproduct. China ~70%.",
    },
    "tin": {
        "name": "Tin",
        "production": {"China": 23, "Indonesia": 20, "Myanmar": 14, "Peru": 8,
                       "DR Congo": 8, "Bolivia": 7},
        "reserves": {"China": 23, "Indonesia": 17, "Myanmar": 12}, "nir": 75,
        "byproduct_of": [], "note": "Southeast-Asia weighted; Myanmar supply is a swing factor.",
    },
}

ALIASES = {
    "ree": "rare_earths", "rare_earth": "rare_earths", "rare-earths": "rare_earths",
    "rees": "rare_earths", "natural_graphite": "graphite", "pgm": "platinum",
    "platinum_group": "platinum", "pt": "platinum", "pd": "palladium",
    "co": "cobalt", "li": "lithium", "ni": "nickel", "cu": "copper", "sn": "tin",
    "ga": "gallium", "ge": "germanium", "sb": "antimony", "te": "tellurium",
    "v": "vanadium", "w": "tungsten", "nb": "niobium", "ta": "tantalum", "mn": "manganese",
}

_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
mcp = FastMCP("usgs-minerals", transport_security=_security)


# ----------------------------------------------------------------------------
# Computation
# ----------------------------------------------------------------------------

def _resolve(mineral: str) -> str | None:
    k = mineral.strip().lower().replace(" ", "_").replace("-", "_")
    if k in DATA:
        return k
    return ALIASES.get(k)


def _hhi(shares: dict[str, float]) -> float | None:
    """HHI over named countries (excludes the fragmented 'Other' bucket)."""
    named = {c: s for c, s in shares.items() if c.lower() != "other"}
    if not named:
        return None
    return round(sum(s * s for s in named.values()), 0)


def _band(hhi: float | None) -> str:
    if hhi is None:
        return "n/a"
    if hhi > 5000:
        return "EXTREME — effectively single-source"
    if hhi > 2500:
        return "highly concentrated"
    if hhi >= 1500:
        return "moderately concentrated"
    return "competitive / diversified"


def _top(shares: dict[str, float]) -> dict | None:
    named = {c: s for c, s in shares.items() if c.lower() != "other"}
    if not named:
        return None
    c = max(named, key=named.get)
    return {"country": c, "share_pct": named[c]}


def _concentration(shares: dict[str, float]) -> dict:
    hhi = _hhi(shares)
    return {"shares_pct": shares, "hhi": hhi, "band": _band(hhi),
            "top_producer": _top(shares)}


# ----------------------------------------------------------------------------
# Tools
# ----------------------------------------------------------------------------

@mcp.tool()
async def mineral_profile(mineral: str) -> dict:
    """Full supply profile for one mineral: concentration, reserves, import
    reliance, and byproduct status.

    Args:
        mineral: e.g. "cobalt", "rare_earths", "gallium", "lithium" (aliases like
                 "REE", "PGM", element symbols accepted).
    Returns:
        Production HHI + band + top producer, reserves HHI, U.S. net import
        reliance, and a byproduct (supply-inelasticity) flag.
    """
    key = _resolve(mineral)
    if not key:
        return {"mineral": mineral, "found": False,
                "available": sorted(DATA.keys()),
                "note": "Not in the bundled set. See `available` or refresh DATA "
                        "from the USGS MCS sheet for this commodity."}
    d = DATA[key]
    prod = _concentration(d["production"])
    res = _concentration(d["reserves"]) if d.get("reserves") else {
        "shares_pct": {}, "hhi": None, "band": "n/a",
        "note": "USGS does not separately define reserves (byproduct mineral)."}
    bp = d.get("byproduct_of") or []
    byproduct = {
        "is_byproduct": bool(bp),
        "host_metals": bp,
        "flag": (f"SUPPLY PRICE-INELASTIC: output is governed by the economics of "
                 f"{', '.join(bp)}, not by {d['name'].lower()}'s own price — supply "
                 f"cannot easily chase a price spike (CSR Gate 1b)." if bp else
                 "Primary product — supply can respond to its own price."),
    }
    return {
        "mineral": key, "name": d["name"], "found": True,
        "edition": MCS_EDITION,
        "production_concentration": prod,
        "reserves_concentration": res,
        "us_net_import_reliance_pct": d.get("nir"),
        "byproduct": byproduct,
        "note": d.get("note"),
        "interpretation": "High production HHI + byproduct status + high net import "
                          "reliance = a structurally tight, policy-exposed input.",
    }


@mcp.tool()
async def concentration_ranking(by: str = "production", limit: int = 20) -> dict:
    """Rank the bundled minerals by supply fragility (most fragile first).

    Args:
        by: "production" (production HHI), "reserves" (reserves HHI), or
            "net_import_reliance" (U.S. NIR %).
        limit: Max rows (default 20).
    Returns:
        A leaderboard for scanning the universe for the most supply-concentrated
        / import-dependent inputs.
    """
    metric = by.strip().lower()
    rows = []
    for key, d in DATA.items():
        if metric == "reserves":
            val = _hhi(d["reserves"]) if d.get("reserves") else None
            label = "reserves_hhi"
        elif metric in ("net_import_reliance", "nir", "import_reliance"):
            val = d.get("nir")
            label = "us_net_import_reliance_pct"
        else:
            val = _hhi(d["production"])
            label = "production_hhi"
        if val is None:
            continue
        row = {"mineral": key, "name": d["name"], label: val}
        if metric not in ("net_import_reliance", "nir", "import_reliance"):
            row["band"] = _band(val)
            row["top_producer"] = _top(d["production" if metric != "reserves" else "reserves"])
        row["is_byproduct"] = bool(d.get("byproduct_of"))
        rows.append((val, row))
    rows.sort(key=lambda x: x[0], reverse=True)
    return {"ranked_by": metric, "edition": MCS_EDITION,
            "count": min(len(rows), limit),
            "ranking": [r for _, r in rows[:max(1, limit)]]}


@mcp.tool()
async def byproduct_map(host: str | None = None) -> dict:
    """The byproduct -> host-metal map (and why it implies price-inelastic supply).

    Byproduct minerals can't have supply respond to their own price; the host
    metal's economics set output. This is the cleanest CSR Gate 1b signal.

    Args:
        host: Optional host metal to filter by (e.g. "copper", "zinc"). Omit for
              the full map.
    Returns:
        Byproduct minerals grouped with their host metals.
    """
    h = host.strip().lower() if host else None
    out = []
    for key, d in DATA.items():
        bp = d.get("byproduct_of") or []
        if not bp:
            continue
        if h and h not in [x.lower() for x in bp]:
            continue
        out.append({"mineral": key, "name": d["name"], "host_metals": bp,
                    "production_top": _top(d["production"])})
    hosts: dict[str, list[str]] = {}
    for key, d in DATA.items():
        for hm in (d.get("byproduct_of") or []):
            hosts.setdefault(hm, []).append(key)
    return {
        "host_filter": host, "edition": MCS_EDITION,
        "byproducts": out,
        "hosts_to_byproducts": hosts if not h else {h: hosts.get(h, [])},
        "why_it_matters": "A byproduct's supply is set by its host metal's "
                          "economics, so it cannot chase its own price spike — "
                          "the supply-inelasticity at the heart of CSR Gate 1b.",
    }


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    print(f"[usgs-minerals] build-1 | dns_rebinding_protection="
          f"{_security.enable_dns_rebinding_protection} | "
          f"minerals={len(DATA)} | edition='{MCS_EDITION}' | self_contained | "
          f"transport={os.environ.get('MCP_TRANSPORT', 'stdio')}",
          file=sys.stderr, flush=True)
    transport = os.environ.get("MCP_TRANSPORT", "stdio").lower()
    if transport in ("http", "streamable-http", "streamable_http"):
        mcp.settings.host = os.environ.get("HOST", "0.0.0.0")
        mcp.settings.port = int(os.environ.get("PORT", "8000"))
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")
