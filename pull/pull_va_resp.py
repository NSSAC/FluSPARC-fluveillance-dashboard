#!/usr/bin/env python3
"""VDH respiratory emergency department and urgent care visits (Virginia, NSSP-based), by health
district and health region, weekly since 2020. Part of the Virginia dashboard (--va-only).

Remote : data.virginia.gov dataset "detailed-emergency-department-visits-public-use-dataset"
         (Detailed Respiratory Emergency Department Visits Public Use Dataset), one CSV:
         Week Ending Date, Health Region, Health District, Facility Type (Emergency Department |
         Urgent Care), Percent of ED Visits {Covid, Influenza, RSV, Combined}, Diagnosed {..} Count.
         A row whose district equals its region is the region total. "Out of State" is dropped.
         Small counts are suppressed ("*"); the percentages are still given.
Version: the CSV resource's last_modified time on the portal (updated weekly, Tuesday/Wednesday).
Local  : data/raw/vdh_resp/<date>/va_resp_weekly.csv.gz

Four dashboard sources (cards), one per disease, come out of the one download:
    va_flu    influenza
    va_covid  COVID-19
    va_rsv    RSV
    va_resp   COVID-19, influenza or RSV (VDH's "combined")
each with % of visits and visits per week for ED + urgent care (computed, see below), emergency
departments and urgent care (as VDH publishes them). The statewide "VA" location is computed from
the five regions. va_flu does the download; the others read it.

Combining: the file has no visit totals, but each (count, percent) pair gives one:
total visits = count / percent x 100. The pair with the largest percent is used (smallest rounding
error; the pairs agree within ~0.7%). Weeks where every pair is zero or suppressed borrow the
total from neighbouring weeks. A suppressed count is filled in as percent x total / 100. Then
ED+UC % = (ED count + UC count) / (ED total + UC total) x 100, and the statewide values are the
same sums over the five regions.

    python pull/pull_va_resp.py --check
    python pull/pull_va_resp.py
"""
from __future__ import annotations

import functools
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from fludash.common import RAW, USER_AGENT, Remote, Signal, Source, http_json, log  # noqa: E402
from fludash.geo import va_code  # noqa: E402

PORTAL = "https://data.virginia.gov"
DATASET = "detailed-emergency-department-visits-public-use-dataset"
FILE = "va_resp_weekly.csv.gz"
PATHOGENS = {"flu": ("Influenza", "Diagnosed Influenza Count"), "covid": ("Covid", "Diagnosed Covid Count"),
             "rsv": ("RSV", "Diagnosed RSV Count"), "resp": ("Combined", "Combined Respiratory Viruses Count")}
FACILITY = {"Emergency Department": "ed", "Urgent Care": "uc"}
PCT = "% of visits"


FAC = [("all", "ED+UC", "emergency department and urgent care"), ("ed", "ED", "emergency department"),
       ("uc", "UC", "urgent care")]


def _signals(short: str, long: str):
    pct = [Signal(f"{f}_pct", f"{short} {lab} %", PCT,
                  f"Percent of {where} visits with {long} diagnosed." +
                  (" Combined from VDH's ED and UC counts." if f == "all" else ""))
           for f, lab, where in FAC]
    vis = [Signal(f"{f}_visits", f"{short} {lab} visits", "Visits per week",
                  f"{where.capitalize()} visits with {long} diagnosed (suppressed small counts estimated from the percent)."
                  + (" What the VA FluX forecasts predict." if f == "all" and short == "Flu" else ""), default=(f == "all"))
           for f, lab, where in FAC]
    return vis + pct                    # visits first: the default (and the forecasts' target) gets the solid line


class VAFlu(Source):
    """Influenza; does the download for all four."""
    key = "va_flu"
    pathogen = "flu"
    label = "Influenza · VDH visits"
    description = ("Virginia Department of Health: % of emergency department (ED) and urgent care (UC) visits diagnosed "
                   "with influenza, by patient health district and region (NSSP-based, data.virginia.gov). "
                   "ED+UC is computed from VDH's counts.")
    homepage = f"{PORTAL}/dataset/{DATASET}"
    cadence = "weekly (Tuesday)"
    signals = _signals("Flu", "influenza")

    @property
    def raw_dir(self) -> Path:
        return RAW / "vdh_resp"

    def remote(self) -> Remote:
        pkg = http_json(f"{PORTAL}/api/3/action/package_show", params={"id": DATASET}, timeout=60)["result"]
        res = [r for r in pkg["resources"] if r.get("format", "").upper() == "CSV"][0]
        when = (res.get("last_modified") or pkg["metadata_modified"])[:19] + "+00:00"
        self._url = res["url"]
        return Remote(version=when, updated=when, detail=f"data.virginia.gov {res['name']}")

    def fetch(self, snap_dir, remote):
        url = getattr(self, "_url", None) or (self.remote() and self._url)
        data = download_signed(url)
        with gzip.open(snap_dir / FILE, "wb", compresslevel=6) as fh:
            fh.write(data)
        n = data.count(b"\n") - 1
        log(f"[{self.key}] {n:,} rows, {len(data) / 1e6:.1f} MB")
        return {"url": url, "rows": n}

    def harmonize(self, snapshots):
        t = va_table(str(snapshots[-1].path / FILE))
        part = t["signal"].str.split("_", n=1, expand=True)        # flu_pct -> flu, pct
        mine = part[0] == self.pathogen
        t = t[mine].assign(signal=t.loc[mine, "facility"] + "_" + part.loc[mine, 1])   # all_pct, ed_visits, ...
        return t.drop(columns="facility").assign(snapshot=snapshots[-1].name)


class VACovid(VAFlu):
    key, pathogen, label = "va_covid", "covid", "COVID-19 · VDH visits"
    description = VAFlu.description.replace("influenza", "COVID-19")
    signals = _signals("COVID", "COVID-19")
    shares_raw_with = "va_flu"          # the download belongs to va_flu


class VARSV(VAFlu):
    key, pathogen, label = "va_rsv", "rsv", "RSV · VDH visits"
    description = VAFlu.description.replace("influenza", "RSV")
    signals = _signals("RSV", "RSV")
    shares_raw_with = "va_flu"


class VAResp(VAFlu):
    key, pathogen, label = "va_resp", "resp", "COVID+flu+RSV · VDH visits"
    description = VAFlu.description.replace("with influenza", "with COVID-19, influenza or RSV (VDH 'combined')")
    signals = _signals("COVID+flu+RSV", "COVID-19, influenza or RSV")
    shares_raw_with = "va_flu"


def download_signed(url: str) -> bytes:
    """The portal redirects to a pre-signed S3 URL written as https://s3.amazonaws.com:443/...;
    urllib then sends "Host: s3.amazonaws.com:443", which does not match the signed host, and S3
    answers 403. Follow the redirect by hand without the explicit default port."""
    import urllib.error
    import urllib.request

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(
                urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as r:
            return r.read()                                     # no redirect after all
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            raise
        loc = e.headers["Location"].replace(":443/", "/", 1)
    with urllib.request.urlopen(urllib.request.Request(loc), timeout=300) as r:
        return r.read()


@functools.lru_cache(maxsize=2)
def va_table(path: str) -> pd.DataFrame:
    """Long table date, location, facility (ed/uc/all), signal, value for districts, regions and VA."""
    d = pd.read_csv(path, dtype=str)
    d = d[d["Health Region"] != "Out of State"].copy()
    d["date"] = pd.to_datetime(d["Week Ending Date"])
    same = d["Health District"] == d["Health Region"]
    d["location"] = np.where(same, d["Health Region"], d["Health District"])
    d["location"] = d["location"].map(va_code)
    if d["location"].isna().any():
        bad = sorted(set(d.loc[d["location"].isna(), "Health District"]))
        raise ValueError(f"unknown VDH district / region names: {bad}")
    d["facility"] = d["Facility Type"].map(FACILITY)
    num = lambda s: pd.to_numeric(s.replace("*", np.nan), errors="coerce")   # noqa: E731
    for p, (pc, cc) in PATHOGENS.items():
        d[f"p_{p}"] = num(d[f"Percent of ED Visits {pc}"])
        d[f"c_{p}"] = num(d[cc])
    # total visits from the (count, percent) pair with the largest percent
    est = pd.DataFrame({p: (d[f"c_{p}"] * 100 / d[f"p_{p}"]).where(d[f"p_{p}"] > 0) for p in PATHOGENS})
    P = np.column_stack([d[f"p_{p}"].where(est[p].notna()).fillna(-1).to_numpy() for p in PATHOGENS])
    E = est.to_numpy()
    k = P.argmax(axis=1)
    d["N"] = np.where(P.max(axis=1) > 0, E[np.arange(len(d)), k], np.nan)
    allzero = (d[[f"c_{p}" for p in PATHOGENS]].fillna(-1) == 0).all(axis=1) & d["p_resp"].isna()
    d.loc[allzero, "N"] = 0.0                                   # no visits that week (VDH shows '*' for %)
    d = d.sort_values(["location", "facility", "date"])
    d["N"] = d.groupby(["location", "facility"])["N"].transform(
        lambda s: s.interpolate(limit_area="inside").ffill().bfill())
    for p in PATHOGENS:                                         # suppressed counts from the percent
        miss = d[f"c_{p}"].isna() & d[f"p_{p}"].notna()
        d.loc[miss, f"c_{p}"] = d.loc[miss, f"p_{p}"] * d.loc[miss, "N"] / 100

    cols = ["N"] + [f"c_{p}" for p in PATHOGENS]
    # statewide = the five regions
    reg = d[d["location"].isin(["CEN", "EAS", "NOR", "NW", "SW"])]
    va = reg.groupby(["date", "facility"])[cols].sum(min_count=5).reset_index().assign(location="VA")
    for p in PATHOGENS:
        va[f"p_{p}"] = 100 * va[f"c_{p}"] / va["N"]
    base = pd.concat([d[["date", "location", "facility"] + cols + [f"p_{p}" for p in PATHOGENS]], va],
                     ignore_index=True)
    # ED + urgent care
    w = base.pivot_table(index=["date", "location"], columns="facility", values=cols, aggfunc="first")
    allf = pd.DataFrame(index=w.index)
    for c in cols:
        allf[c] = w[(c, "ed")] + w[(c, "uc")]
    for p in PATHOGENS:
        allf[f"p_{p}"] = 100 * allf[f"c_{p}"] / allf["N"]
    allf = allf.reset_index().assign(facility="all")
    base = pd.concat([base, allf], ignore_index=True)

    out = []
    for p in PATHOGENS:
        out.append(base[["date", "location", "facility"]].assign(signal=f"{p}_pct", value=base[f"p_{p}"]))
        out.append(base[["date", "location", "facility"]].assign(signal=f"{p}_visits", value=base[f"c_{p}"]))
    t = pd.concat(out, ignore_index=True)
    t = t[np.isfinite(t["value"])]
    t["value"] = t["value"].round(3)
    return t.reset_index(drop=True)


SOURCES = [VAFlu, VACovid, VARSV, VAResp]
SOURCE = VAFlu

if __name__ == "__main__":
    sys.exit(VAFlu().cli())
