#!/usr/bin/env python3
"""Kinsa for the Virginia dashboard (--va-only). LICENSED DATA -- see README; private build only.

Same API, credentials and weekly averaging as pull_kinsa.py, but it requests Virginia only, so a VA
update takes seconds instead of the national 50-region pull. History comes from the team's Kinsa store
(data/raw/kinsa/_store, linked with `pull_kinsa.py --link-store`) when it is there.

Today Kinsa gives us Virginia as a whole (region_type "state"), which the dashboard shows on the VA
location. Districts and regions need a sub-state Kinsa geography. To see what the API offers, run
(needs Kinsa credentials):

    python pull/pull_kinsa_va.py --probe

It tries a list of region types (county, msa, dma, zip3, ...) for Virginia and prints which ones
return data and their region ids. Mapping is ready for counties (FIPS -> health district ->
region via fludash/assets/va/localities.csv, population-weighted); see docs/VIRGINIA.md.

    python pull/pull_kinsa_va.py --check
    python pull/pull_kinsa_va.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import RAW, log  # noqa: E402
from pull.pull_kinsa import SIGNAL_TYPES, Kinsa, KinsaClient, credentials  # noqa: E402

PROBE_TYPES = ["county", "counties", "msa", "cbsa", "metro", "dma", "zip3", "zip", "zipcode", "city", "hsa",
               "hrr", "region", "subregion"]


class KinsaVA(Kinsa):
    key = "kinsa_va"
    label = "Kinsa (Virginia)"
    description = ("Kinsa smart-thermometer network, Virginia: % of users reporting illness, age-weighted, "
                   "daily -> weekly mean over complete Sun-Sat weeks. Statewide only for now. Licensed data.")

    def files(self):
        """Team store (history; read only) first, then this source's own snapshots."""
        out = []
        store = RAW / "kinsa" / "_store"
        if store.exists():
            import datetime as dt
            for f in store.glob("*.csv"):
                out.append((dt.datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d"), f))
        for s in self.snapshots():
            for f in s.path.glob("*.csv"):
                out.append((s.name, f))
        return sorted(out, key=lambda t: (t[0], t[1].name))

    def fetch(self, snap_dir, remote):
        today = pd.Timestamp.today()
        start = self.opt("start")
        if not start:
            last = self.last_local_day()
            s0 = (pd.Timestamp(last) - pd.Timedelta(days=int(self.opt("overlap", 28)))) if last \
                else pd.Timestamp("2025-07-01")
            start = s0.strftime("%Y%m%d")
        end = today.strftime("%Y%m%d")
        api = KinsaClient()
        api.login(*credentials())
        df = api.signal("state", region_id="VA", start=start, end=end)
        df["date"] = pd.to_datetime(df["yyyymmdd"])
        df.to_csv(snap_dir / f"kinsa_va_{start}_{end}.csv", index=False)
        log(f"[kinsa_va] {len(df):,} rows {df['date'].min():%Y-%m-%d} .. {df['date'].max():%Y-%m-%d}")
        return {"window": [start, end], "rows": len(df), "data_end": df["date"].max().strftime("%Y-%m-%d")}

    def harmonize(self, snapshots):
        g = super().harmonize(snapshots)
        g = g[g["location"] == "51"].copy()                     # FluSight code for Virginia
        g["location"] = "VA"
        return g

    def add_arguments(self, ap):
        super().add_arguments(ap)
        ap.add_argument("--probe", action="store_true",
                        help="try sub-state region types for Virginia and report what the API returns")

    def probe(self):
        api = KinsaClient()
        api.login(*credentials())
        end = pd.Timestamp.today()
        start, end = (end - pd.Timedelta(days=14)).strftime("%Y%m%d"), end.strftime("%Y%m%d")
        for rt in PROBE_TYPES:
            for rid in (None, "VA", "Virginia"):
                try:
                    p = {"signal_type": SIGNAL_TYPES[:1], "region_type": [rt], "start_date": start, "end_date": end}
                    if rid:
                        p["region_id"] = rid
                    d = pd.DataFrame(api._post("signal", p, timeout=120).get("data", []))
                except Exception as e:                          # noqa: BLE001 -- report and go on
                    print(f"{rt:10s} region_id={rid!s:9s} ERROR {str(e).splitlines()[0][:90]}")
                    continue
                if d.empty:
                    print(f"{rt:10s} region_id={rid!s:9s} no rows")
                    continue
                va = d[d.astype(str).apply(lambda c: c.str.contains("VA|Virginia|^51", regex=True)).any(axis=1)]
                ids = sorted(map(str, (va if len(va) else d)["region_id"].unique()))[:12]
                print(f"{rt:10s} region_id={rid!s:9s} {len(d):6d} rows, {d['region_id'].nunique()} regions; "
                      f"Virginia-looking: {len(va)}; e.g. {ids}")
                break

    def cli(self, argv=None):
        import argparse
        pre = argparse.ArgumentParser(add_help=False)
        pre.add_argument("--probe", action="store_true")
        a, _ = pre.parse_known_args(argv)
        if a.probe:
            self.probe()
            return 0
        return super().cli(argv)


SOURCE = KinsaVA

if __name__ == "__main__":
    sys.exit(KinsaVA().cli())
