#!/usr/bin/env python3
"""Kinsa below the state level: media markets (DMAs) or counties, for Virginia.  LICENSED DATA.

A stand-alone tool (not a dashboard source yet): it pulls Kinsa's "dma" or "county" region type
for a date range, keeps the regions that cover Virginia, and writes one CSV. It is the data for
mapping Kinsa onto VDH health districts and regions (docs/VIRGINIA.md).

    python pull/pull_kinsa_regions.py                          # VA DMAs, last 365 days, cough/cold/flu
    python pull/pull_kinsa_regions.py --region-type county     # VA counties and cities, last 365 days
    python pull/pull_kinsa_regions.py --start 20250101 --end 20251010 --signals COUGH_COLD_FLU,FEVER
    python pull/pull_kinsa_regions.py --all                    # keep every region in the US, not just VA

Output : data/raw/kinsa_regions/kinsa_<va|us>_<dma|county>_<start>_<end>.csv (Kinsa's columns:
         region_id, region_name, yyyymmdd, signal_type, cohort, percent_ill, ...), plus a list of the
         regions kept, printed at the end.
Requests: 31-day pieces for counties (the API's limit), up to 365 days for DMAs; never past Kinsa's
         latest available day; a short pause between requests. Every reply is cached in
         data/raw/kinsa/_cache/<type>/, so running it again, or for a longer range, only requests what
         is missing or still being revised.
Virginia: counties = FIPS 51xxx (or a region name ending in VA / Virginia). DMAs = the Nielsen
         markets that include Virginia localities, matched by name (VA_DMA below); check the printed
         list. Kinsa's DMA ids are kept as they come.
Credentials: as pull_kinsa.py (env KINSA_EMAIL + KINSA_PASSWORD, ~/.config/fludash/kinsa.json, or a
         prompt).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import RAW, log  # noqa: E402
from fludash.lock import run_lock  # noqa: E402
from pull.pull_kinsa import KinsaClient  # noqa: E402

OUT = RAW / "kinsa_regions"
# Nielsen DMAs with Virginia localities (name fragments, matched case-insensitively). The
# Washington DC market covers Northern Virginia; Tri-Cities and Bluefield the far southwest;
# Salisbury the northern Eastern Shore; Greensboro and Raleigh-Durham a few Southside localities.
VA_DMA = [r"washington,?\s*\(?d\.?c", "richmond", "norfolk", "roanoke", "lynchburg", "charlottesville", "harrisonburg",
          "tri-cities", "bristol", "kingsport", "bluefield", "salisbury", "greensboro", "raleigh",
          "charleston-huntington"]


def is_va(d: pd.DataFrame, region_type: str) -> pd.Series:
    rid = d["region_id"].astype(str)
    name = d.get("region_name", pd.Series("", index=d.index)).astype(str)
    if region_type == "county":
        fips = rid.str.extract(r"(\d+)")[0].fillna("").str.zfill(5)
        return fips.str.startswith("51") | name.str.contains(r"(?:,\s*|\b)(?:VA|Virginia)\s*$", regex=True)
    pat = "|".join(VA_DMA)                       # regular expressions
    return name.str.lower().str.contains(pat, regex=True) | name.str.contains(r"\bVA\b", regex=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pull Kinsa DMA or county data for Virginia.")
    ap.add_argument("--region-type", choices=["dma", "county"], default="dma")
    ap.add_argument("--start", help="YYYYMMDD (default: 365 days before --end)")
    ap.add_argument("--end", help="YYYYMMDD (default: Kinsa's latest available day)")
    ap.add_argument("--signals", default="COUGH_COLD_FLU",
                    help="comma-separated Kinsa signal types (default COUGH_COLD_FLU; also FEVER, COUGH, "
                         "SORE_THROAT, NASAL, COVID, ...)")
    ap.add_argument("--all", action="store_true", help="keep every region, not only Virginia's")
    ap.add_argument("--overlap", type=int, default=28, help="days a month stays open to revision (default 28)")
    a = ap.parse_args(argv)

    api = KinsaClient(overlap=a.overlap)
    end = pd.Timestamp(a.end) if a.end else pd.Timestamp(api.latest)
    end = min(end, pd.Timestamp(api.latest))
    start = pd.Timestamp(a.start) if a.start else end - pd.Timedelta(days=364)
    sigs = [s.strip().upper() for s in a.signals.split(",") if s.strip()]
    log(f"[kinsa_regions] {a.region_type}, {start:%Y-%m-%d} .. {end:%Y-%m-%d} (Kinsa has data through "
        f"{api.latest}), signals {', '.join(sigs)}")

    with run_lock("pull_kinsa_regions"):          # the cache is shared with the other Kinsa pulls
        d = api.cached(a.region_type, None, f"{start:%Y%m%d}", f"{end:%Y%m%d}", sigs)
    log(f"[kinsa_regions] {api.summary()}; {len(d):,} rows, "
        f"{d['region_id'].nunique() if len(d) else 0} regions in the US")
    if d.empty:
        log("[kinsa_regions] Kinsa returned no rows")
        return 1
    if not a.all:
        d = d[is_va(d, a.region_type)]
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"kinsa_{'us' if a.all else 'va'}_{a.region_type}_{start:%Y%m%d}_{end:%Y%m%d}.csv"
    d.to_csv(f, index=False)
    cols = [c for c in ("region_id", "region_name") if c in d]
    regions = d.groupby(cols).agg(days=("yyyymmdd", "nunique"), first=("yyyymmdd", "min"),
                                  last=("yyyymmdd", "max")).reset_index()
    print(regions.to_string(index=False))
    log(f"[kinsa_regions] {len(d):,} rows, {len(regions)} {a.region_type} regions -> {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
