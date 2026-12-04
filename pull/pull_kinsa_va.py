#!/usr/bin/env python3
"""Kinsa for the Virginia dashboard (--va-only). LICENSED DATA -- see README; private build only.

Same API, credentials, cache and weekly averaging as pull_kinsa.py, but Virginia only:

  Virginia   region_type "state", all five symptom signals; history back to 2017 from the team's
             Kinsa store (data/raw/kinsa/_store, read only) -> the VA location.
  districts  region_type "county" (all 133 Virginia counties and cities, FIPS 51xxx), cough/cold/flu
  regions    by default (config.json {"kinsa_va": {"county_signals": ["COUGH_COLD_FLU", "FEVER"]}} for
             more). Each county's daily values -> weekly mean over complete Sun-Sat weeks -> the
             population-weighted mean of the counties in each health district and region
             (fludash/assets/va/localities.csv, 2024 populations).

Kinsa gives 17 small localities (mostly independent cities, 3.5% of Virginians) their media
market's (DMA) value instead of their own; they are averaged in like the rest. The county-based
Virginia average runs ~5% below Kinsa's own statewide series (correlation 0.97), which is why the VA
location keeps the statewide series.

Every request goes through the shared cache (data/raw/kinsa/_cache): after the national pull, the
state data needs no request; the county data needs one request per new Kinsa day (all US counties,
<= 31 days). County history starts 365 days before Kinsa's latest day on the first pull
(config.json {"kinsa_va": {"county_start": "20250701"}} to go further back).

    python pull/pull_kinsa_va.py --check
    python pull/pull_kinsa_va.py
    python pull/pull_kinsa_va.py --probe     # which other region types the API serves
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import RAW, log, week_ending  # noqa: E402
from fludash.geo import va_localities  # noqa: E402
from pull.pull_kinsa import COHORT, HARMONIZE, SIGNAL_TYPES, Kinsa, KinsaClient  # noqa: E402

PROBE_TYPES = ["county", "counties", "msa", "cbsa", "metro", "dma", "zip3", "zip", "zipcode", "city", "hsa",
               "hrr", "region", "subregion"]


class KinsaVA(Kinsa):
    key = "kinsa_va"
    label = "Kinsa (Virginia)"
    description = ("Kinsa smart-thermometer network, Virginia: % of users reporting illness, age-weighted, "
                   "daily -> weekly mean over complete Sun-Sat weeks. Virginia: Kinsa's statewide series. Health "
                   "districts and regions: population-weighted mean of Kinsa's county values (cough/cold/flu). "
                   "Licensed data.")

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
                if not f.name.startswith("county_"):
                    out.append((s.name, f))
        return sorted(out, key=lambda t: (t[0], t[1].name))

    def county_signals(self):
        v = self.opt("county_signals", ["COUGH_COLD_FLU"])
        return v.split(",") if isinstance(v, str) else list(v)

    def county_window(self, latest: str):
        start = self.opt("county_start")
        if not start:
            last = max((s.meta.get("county_data_end") or "" for s in self.snapshots()), default="")
            s0 = (pd.Timestamp(last) - pd.Timedelta(days=int(self.opt("overlap", 28)))) if last \
                else pd.Timestamp(latest) - pd.Timedelta(days=364)
            start = s0.strftime("%Y%m%d")
        return start, pd.Timestamp.today().strftime("%Y%m%d")

    def fetch(self, snap_dir, remote):
        """Statewide: usually straight from the cache filled by the national pull (no login).
        Counties: all US counties from the API (cached), Virginia's kept."""
        start, end = self.window()
        api = KinsaClient(overlap=int(self.opt("overlap", 28)))
        meta = self.write(snap_dir, [api.cached("state", region_id="VA", start=start, end=end)], start, end, api)
        cs, ce = self.county_window(api.latest)
        c = api.cached("county", None, cs, ce, self.county_signals())
        if len(c):
            c = c[c["region_id"].astype(str).str.zfill(5).str.startswith("51")]
            c.to_csv(snap_dir / f"county_{cs}_{ce}.csv", index=False)
            day = pd.to_datetime(c["yyyymmdd"].astype(str))
            meta.update(county_window=[cs, ce], county_rows=len(c), county_data_end=f"{day.max():%Y-%m-%d}")
            log(f"[kinsa_va] counties: {c['region_id'].nunique()} Virginia localities, {len(c):,} rows "
                f"{day.min():%Y-%m-%d} .. {day.max():%Y-%m-%d}; {api.summary()}")
        meta["api_requests"] = api.requests
        return meta

    def harmonize(self, snapshots):
        g = super().harmonize(snapshots)
        g = g[g["location"] == "51"].copy()                     # FluSight code for Virginia
        g["location"] = "VA"
        return pd.concat([g, self.districts(snapshots)], ignore_index=True)

    def districts(self, snapshots) -> pd.DataFrame:
        """County daily values -> weekly county means -> population-weighted district / region means."""
        cols = ["date", "location", "signal", "value", "snapshot"]
        parts = []
        for k, s in enumerate(snapshots):
            for f in s.path.glob("county_*.csv"):
                d = pd.read_csv(f, dtype={"region_id": str},
                                usecols=["region_id", "signal_type", "cohort", "yyyymmdd", "percent_ill"])
                parts.append(d.assign(order=k, snapshot=s.name))
        if not parts:
            return pd.DataFrame(columns=cols)
        d = pd.concat(parts, ignore_index=True)
        d = d[(d["cohort"] == COHORT) & d["signal_type"].isin(HARMONIZE.values())]
        d["day"] = pd.to_datetime(d["yyyymmdd"].astype(str))
        d = d.sort_values("order").drop_duplicates(["region_id", "signal_type", "day"], keep="last")
        d["date"] = week_ending(d["day"])
        wk = d.groupby(["region_id", "signal_type", "date"]).agg(
            value=("percent_ill", "mean"), days=("percent_ill", "count"), snapshot=("snapshot", "last")).reset_index()
        wk = wk[wk["days"] == 7]                               # complete weeks only
        loc = va_localities()[["fips", "district_code", "region_code", "pop2024"]]
        wk = wk.assign(fips=wk["region_id"].str.zfill(5)).merge(loc, on="fips")
        wk["vw"] = wk["value"] * wk["pop2024"]
        out = []
        for col in ("district_code", "region_code"):
            a = wk.groupby([col, "signal_type", "date"]).agg(vw=("vw", "sum"), pop=("pop2024", "sum"),
                                                             snapshot=("snapshot", "last")).reset_index()
            out.append(pd.DataFrame({"date": a["date"], "location": a[col], "value": a["vw"] / a["pop"],
                                     "signal": a["signal_type"].map({v: k for k, v in HARMONIZE.items()}),
                                     "snapshot": a["snapshot"]}))
        return pd.concat(out, ignore_index=True)[cols]

    def add_arguments(self, ap):
        super().add_arguments(ap)
        ap.add_argument("--county-start", help="first day of county data, YYYYMMDD (default: 365 days back)")
        ap.add_argument("--probe", action="store_true",
                        help="try sub-state region types for Virginia and report what the API returns")

    def probe(self):
        api = KinsaClient()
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
