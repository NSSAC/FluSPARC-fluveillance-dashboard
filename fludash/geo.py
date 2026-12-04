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

# ----------------------------------------------------------------------------- Virginia
# VDH health regions (code, name as VDH publishes it, map label, anchor district that carries the label)
VA_REGIONS = [
    ("CEN", "Central Region", "Central", "RIC"),
    ("EAS", "Eastern Region", "Eastern", "PEN"),
    ("NOR", "Northern Region", "Northern", "FFX"),
    ("NW", "Northwest Region", "Northwest", "RR"),
    ("SW", "Southwest Region", "Southwest", "NRV"),
]
# VDH health districts: code, name (as in the VDH ED dataset), region code, hex [row, col].
# The layout follows the district centroids, nudged so neighbours stay neighbours.
VA_DISTRICTS = [
    ("CHF", "Chesterfield", "CEN", [3, 6]), ("CHK", "Chickahominy", "CEN", [2, 8]), ("CRA", "Crater", "CEN", [4, 7]),
    ("HEN", "Henrico", "CEN", [3, 8]), ("PIE", "Piedmont", "CEN", [3, 5]), ("RIC", "Richmond", "CEN", [3, 7]),
    ("SSD", "Southside", "CEN", [4, 5]),
    ("CHS", "Chesapeake", "EAS", [5, 9]), ("ESH", "Eastern Shore", "EAS", [2, 11]), ("HAM", "Hampton", "EAS", [3, 10]),
    ("NFK", "Norfolk", "EAS", [4, 10]), ("PEN", "Peninsula", "EAS", [3, 9]), ("PTS", "Portsmouth", "EAS", [4, 9]),
    ("TRV", "Three Rivers", "EAS", [2, 9]), ("VB", "Virginia Beach", "EAS", [4, 11]),
    ("WTW", "Western Tidewater", "EAS", [4, 8]),
    ("ALX", "Alexandria", "NOR", [1, 9]), ("ARL", "Arlington", "NOR", [0, 10]), ("FFX", "Fairfax", "NOR", [0, 9]),
    ("LDN", "Loudoun", "NOR", [0, 8]), ("PW", "Prince William", "NOR", [1, 8]),
    ("BR", "Blue Ridge", "NW", [2, 6]), ("CSH", "Central Shenandoah", "NW", [1, 5]), ("LF", "Lord Fairfax", "NW", [0, 7]),
    ("RAP", "Rappahannock", "NW", [1, 7]), ("RR", "Rappahannock Rapidan", "NW", [1, 6]),
    ("ALG", "Alleghany", "SW", [2, 4]), ("CVA", "Central Virginia", "SW", [2, 5]), ("CP", "Cumberland Plateau", "SW", [3, 1]),
    ("LNW", "Lenowisco", "SW", [3, 0]), ("MR", "Mount Rogers", "SW", [4, 2]), ("NRV", "New River", "SW", [3, 2]),
    ("PD", "Pittsylvania-Danville", "SW", [4, 4]), ("ROA", "Roanoke", "SW", [3, 3]), ("WP", "West Piedmont", "SW", [4, 3]),
]
# other spellings seen in VDH files (older district names, slashes) -> the names above
VA_ALIASES = {"Thomas Jefferson": "Blue Ridge", "Rappahannock Area": "Rappahannock",
              "Pittsylvania/Danville": "Pittsylvania-Danville", "Rappahannock/Rapidan": "Rappahannock Rapidan",
              "Roanoke City": "Roanoke", "Northern Shenandoah Valley": "Lord Fairfax"}
VA_LOCALITIES = HERE / "assets" / "va" / "localities.csv"     # FIPS -> district, region, population (2024)


def va_code(name: str) -> str | None:
    """VDH district or region name (any known spelling), or 'Virginia' -> location code."""
    n = VA_ALIASES.get(str(name).strip(), str(name).strip())
    for c, nm, *_ in VA_DISTRICTS:
        if nm.lower() == n.lower():
            return c
    for c, nm, lab, _ in VA_REGIONS:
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
    rows = [{"location": "VA", "abbr": "VA", "location_name": "Virginia", "kind": "state", "parent": None}]
    rows += [{"location": c, "abbr": c, "location_name": nm, "kind": "region", "parent": "VA"} for c, nm, *_ in VA_REGIONS]
    rows += [{"location": c, "abbr": c, "location_name": nm + " HD", "kind": "district", "parent": r}
             for c, nm, r, _ in VA_DISTRICTS]
    return pd.DataFrame(rows)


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
             "pull_flusight_models"],
    harmonized=DATA / "harmonized", dashboard_dir=ROOT / "dashboard",
    title="Fluveillance Dashboard",
    defaults=["flusight.nhsn_flu_admissions", "nssp.flu_ed_pct", "ilinet.ili_pct", "flux.mean_ensemble"],
    geo={"name": "United States", "default": "US", "hex": US_HEX, "store": "flu-surveillance-dashboard",
         "search": "state, e.g. VA or Virginia", "hint": "Click a state (or US) · Shift+← → steps through.",
         "unit": "state"},
)

VA = Profile(
    key="va",
    modules=["pull_va_resp", "pull_kinsa_va", "pull_va_forecasts"],
    harmonized=DATA / "va" / "harmonized", dashboard_dir=ROOT / "dashboard" / "va",
    title="Fluveillance Dashboard · Virginia",
    defaults=["kinsa_va.ccf_pct_ill", "va_ed.flu_pct", "va_uc.flu_pct", "va_all.flu_pct"],   # the map follows the last
    geo={"name": "Virginia", "default": "VA",
         "hex": {"VA": [0, 0], **{c: rc for c, _, _, rc in VA_DISTRICTS}},
         "modes": [["district", "Health districts"], ["region", "Health regions"]],
         "region_label": {c: lab for c, _, lab, _ in VA_REGIONS},
         "region_anchor": {c: a for c, _, _, a in VA_REGIONS},
         "store": "fluveillance-va", "search": "district or region, e.g. Fairfax",
         "hint": "Click the map (VA = statewide) · Shift+← → steps through.", "unit": "district"},
)

PROFILES = {"national": NATIONAL, "va": VA}


def profile(key: str | None) -> Profile:
    return PROFILES[key or "national"]
