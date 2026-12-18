"""Geographies and dashboard profiles.

A *profile* is one self-contained dashboard: its own list of sources, harmonized folder, dashboard
folder and geography (locations + hex-map layout). Raw snapshots stay in data/raw/<source key>.

    national  the original dashboard: US + states (FluSight location codes), data/harmonized/,
              dashboard/index.html
    va        Virginia: the state, 5 VDH health regions and 35 health districts, data/va/harmonized/,
              dashboard/va/index.html  (pipeline.py ... --va-only)

Updating, harmonizing, building or publishing one profile never touches the other's outputs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .common import DATA, ROOT, locations

HERE = Path(__file__).resolve().parent

# ----------------------------------------------------------------------------- national hex map
# [row, col]; odd rows are shifted half a hex to the right
US_HEX = {
    "AK": [0, 0], "US": [0, 5], "ME": [0, 11],
    "VT": [1, 9], "NH": [1, 10],
    "WA": [2, 0], "ID": [2, 1], "MT": [2, 2], "ND": [2, 3], "MN": [2, 4], "WI": [2, 5], "MI": [2, 7], "NY": [2, 9],
    "MA": [2, 10],
    "OR": [3, 0], "NV": [3, 1], "WY": [3, 2], "SD": [3, 3], "IA": [3, 4], "IL": [3, 5], "IN": [3, 6], "OH": [3, 7],
    "PA": [3, 8], "NJ": [3, 9], "CT": [3, 10], "RI": [3, 11],
    "CA": [4, 0], "UT": [4, 1], "CO": [4, 2], "NE": [4, 3], "MO": [4, 4], "KY": [4, 5], "WV": [4, 6], "VA": [4, 7],
    "MD": [4, 8], "DE": [4, 9],
    "AZ": [5, 1], "NM": [5, 2], "KS": [5, 3], "AR": [5, 4], "TN": [5, 5], "NC": [5, 6], "SC": [5, 7], "DC": [5, 8],
    "OK": [6, 3], "LA": [6, 4], "MS": [6, 5], "AL": [6, 6], "GA": [6, 7],
    "HI": [7, 0], "TX": [7, 3], "FL": [7, 7], "PR": [7, 10],
}

# longitude of the middle of each state. Rows are offset by half a hex, so above and below a hex there are two;
# Shift+up/down takes the one that is closer to straight north or south (VA: up to OH, down to NC).
US_LON = {
    "AK": -152, "AL": -86.8, "AR": -92.4, "AZ": -111.7, "CA": -119.5, "CO": -105.5, "CT": -72.7, "DC": -77.0,
    "DE": -75.5, "FL": -82.5, "GA": -83.4, "HI": -157, "IA": -93.5, "ID": -114.6, "IL": -89.2, "IN": -86.3, "KS": -98.4,
    "KY": -85.3, "LA": -92.0, "MA": -71.8, "MD": -76.8, "ME": -69.2, "MI": -85.4, "MN": -94.3, "MO": -92.5, "MS": -89.7,
    "MT": -109.6, "NC": -79.4, "ND": -100.5, "NE": -99.8, "NH": -71.6, "NJ": -74.7, "NM": -106.1, "NV": -116.7,
    "NY": -75.5, "OH": -82.8, "OK": -97.5, "OR": -120.6, "PA": -77.8, "PR": -66.4, "RI": -71.5, "SC": -80.9, "SD": -100.2,
    "TN": -86.3, "TX": -99.3, "US": -89.7, "UT": -111.7, "VA": -78.8, "VT": -72.7, "WA": -120.4, "WI": -89.7, "WV": -80.6,
    "WY": -107.6,
}

# ----------------------------------------------------------------------------- Virginia
# VDH health regions (code, name as VDH publishes it, map label)
VA_REGIONS = [
    ("CEN", "Central Region", "Central"),
    ("EAS", "Eastern Region", "Eastern"),
    ("NOR", "Northern Region", "Northern"),
    ("NW", "Northwest Region", "Northwest"),
    ("SW", "Southwest Region", "Southwest"),
]
# VDH health districts: code, name (as in the VDH ED dataset), region code
VA_DISTRICTS = [
    ("CHF", "Chesterfield", "CEN"), ("CHK", "Chickahominy", "CEN"), ("CRA", "Crater", "CEN"),
    ("HEN", "Henrico", "CEN"), ("PIE", "Piedmont", "CEN"), ("RIC", "Richmond", "CEN"), ("SSD", "Southside", "CEN"),
    ("CHS", "Chesapeake", "EAS"), ("ESH", "Eastern Shore", "EAS"), ("HAM", "Hampton", "EAS"), ("NFK", "Norfolk", "EAS"),
    ("PEN", "Peninsula", "EAS"), ("PTS", "Portsmouth", "EAS"), ("TRV", "Three Rivers", "EAS"),
    ("VB", "Virginia Beach", "EAS"), ("WTW", "Western Tidewater", "EAS"),
    ("ALX", "Alexandria", "NOR"), ("ARL", "Arlington", "NOR"), ("FFX", "Fairfax", "NOR"), ("LDN", "Loudoun", "NOR"),
    ("PW", "Prince William", "NOR"),
    ("BR", "Blue Ridge", "NW"), ("CSH", "Central Shenandoah", "NW"), ("LF", "Lord Fairfax", "NW"),
    ("RAP", "Rappahannock", "NW"), ("RR", "Rappahannock Rapidan", "NW"),
    ("ALG", "Alleghany", "SW"), ("CVA", "Central Virginia", "SW"), ("CP", "Cumberland Plateau", "SW"),
    ("LNW", "Lenowisco", "SW"), ("MR", "Mount Rogers", "SW"), ("NRV", "New River", "SW"),
    ("PD", "Pittsylvania-Danville", "SW"), ("ROA", "Roanoke", "SW"), ("WP", "West Piedmont", "SW"),
]
# other spellings seen in VDH files (older district names, slashes) -> the names above
VA_ALIASES = {"Thomas Jefferson": "Blue Ridge", "Rappahannock Area": "Rappahannock",
              "Pittsylvania/Danville": "Pittsylvania-Danville", "Rappahannock/Rapidan": "Rappahannock Rapidan",
              "Roanoke City": "Roanoke", "Northern Shenandoah Valley": "Lord Fairfax"}
VA_LOCALITIES = HERE / "assets" / "va" / "localities.csv"     # FIPS -> district, region, population (2024)
# hex map: ~150 cells in the shape of the state, each owned by the district with most land in it
# (built by fludash/assets/va/make_hexgrid.py from Census county boundaries)
VA_HEXGRID = HERE / "assets" / "va" / "hexgrid.json"


def va_code(name: str) -> str | None:
    """VDH district or region name (any known spelling), or 'Virginia' -> location code."""
    n = VA_ALIASES.get(str(name).strip(), str(name).strip())
    for c, nm, *_ in VA_DISTRICTS:
        if nm.lower() == n.lower():
            return c
    for c, nm, lab in VA_REGIONS:
        if n.lower() in (nm.lower(), lab.lower(), lab.lower() + " region"):
            return c
    if n.lower() in ("virginia", "va", "statewide"):
        return "VA"
    return None


def va_localities() -> pd.DataFrame:
    """fips, locality, district, region, pop2024, district_code, region_code (133 localities)."""
    d = pd.read_csv(VA_LOCALITIES, dtype={"fips": str})
    d["district_code"] = d["district"].map(va_code)
    d["region_code"] = d["region"].map(va_code)
    return d


def va_locations() -> pd.DataFrame:
    rows = [{"location": "VA", "abbr": "VA", "location_name": "Virginia", "full": "Virginia (statewide)",
             "kind": "state", "parent": None}]
    rows += [{"location": c, "abbr": c, "location_name": nm, "full": f"{lab} Health Region", "kind": "region",
              "parent": "VA"} for c, nm, lab in VA_REGIONS]
    rows += [{"location": c, "abbr": c, "location_name": nm + " HD", "full": f"{nm} Health District", "kind": "district",
              "parent": r} for c, nm, r in VA_DISTRICTS]
    return pd.DataFrame(rows)


def _va_hexgrid() -> dict:
    """cells [[row, col, code], ...] (several per district; "VA" = the statewide patch),
    labels {district: [row, col]}, region_labels {region: [row, col]}."""
    import json
    g = json.loads(VA_HEXGRID.read_text())
    return {"cells": g["cells"], "labels": g["labels"], "region_cells": g["region_labels"], "map_width": 600,
            "names": {"VA": "Virginia"}}


# ----------------------------------------------------------------------------- profiles
@dataclass
class Profile:
    key: str
    modules: list[str]                      # pull/<module>.py, in card / colour order
    harmonized: Path
    dashboard_dir: Path
    title: str
    defaults: list[str]                     # signals selected on a first visit
    geo: dict = field(default_factory=dict)  # sent to the page as D.geo

    def locations(self) -> pd.DataFrame:
        """location, abbr, location_name (+ kind, parent) for harmonize / the page."""
        if self.key == "va":
            return va_locations()
        loc = locations()
        return loc.assign(abbr=loc["abbreviation"],
                          kind=["nation" if a == "US" else "state" for a in loc["abbreviation"]], parent=None)


NATIONAL = Profile(
    key="national",
    modules=["pull_flusight", "pull_nhsn_hrd", "pull_nssp", "pull_ilinet", "pull_flusurv", "pull_kinsa", "pull_flux",
             "pull_flusight_models", "pull_flux_preview"],
    harmonized=DATA / "harmonized", dashboard_dir=ROOT / "dashboard",
    title="Fluveillance Dashboard",
    defaults=["flusight.nhsn_flu_admissions", "nssp.flu_ed_pct", "ilinet.ili_pct", "flux.mean_ensemble"],
    geo={"name": "United States", "default": "US", "hex": US_HEX, "lon": US_LON, "store": "flu-surveillance-dashboard",
         "search": "state, e.g. VA or Virginia", "hint": "Click a state (or US) · Shift+arrow keys move on the map.",
         "unit": "state"},
)

VA = Profile(
    key="va",
    modules=["pull_va_resp", "pull_kinsa_va", "pull_va_flux"],
    harmonized=DATA / "va" / "harmonized", dashboard_dir=ROOT / "dashboard" / "va",
    title="Fluveillance Dashboard · Virginia",
    defaults=["va_flu.all_visits", "va_flux.mean_ensemble"],   # the map follows the last observed signal
    geo={"name": "Virginia", "default": "VA",
         **_va_hexgrid(),
         "modes": [["district", "Health districts"], ["region", "Health regions"]],
         "region_label": {c: lab for c, _, lab in VA_REGIONS},
         "store": "fluveillance-va", "search": "district or region, e.g. Fairfax",
         "hint": "Click the map (Virginia = statewide) · Shift+arrow keys move on the map.", "unit": "district"},
)

PROFILES = {"national": NATIONAL, "va": VA}


def profile(key: str | None) -> Profile:
    return PROFILES[key or "national"]
