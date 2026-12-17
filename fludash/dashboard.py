"""Build the single-file HTML dashboard from data/harmonized/.

The page is self-contained (plotly.js-basic is inlined from fludash/vendor/), so it opens from the
file system, Open OnDemand, or JupyterLab ("Trust HTML") with no network access.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import math
from pathlib import Path

import pandas as pd

from .common import HARMONIZED, AtomicFiles, log
from .geo import profile as get_profile

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "dashboard_template.html"
PLOTLY = HERE / "vendor" / "plotly-basic-2.35.2.min.js"
ASSETS = HERE / "assets" / "web"          # small copies made by fludash/assets/make_web_assets.py
DEFAULT_SINCE = "2010-08-01"
FC_QUANTILES = [0.025, 0.25, 0.5, 0.75, 0.975]     # 95% band, 50% band (IQR), median
VINTAGE_WEEKS = 20          # each release is drawn over its last 20 weeks (later revisions are small)


def _round(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if v == 0:
        return 0
    if abs(v) >= 1000:                  # counts: keep every digit (4 significant digits turned 42,517 into 42,500)
        return int(round(v))
    r = float(f"{v:.4g}")
    return int(r) if r.is_integer() else r


def load_harmonized() -> pd.DataFrame:
    pq = HARMONIZED / "surveillance_weekly.parquet"
    if pq.exists():
        try:
            return pd.read_parquet(pq)
        except ImportError:
            pass
    return pd.read_csv(HARMONIZED / "surveillance_weekly.csv", dtype={"location": str},
                       parse_dates=["date"])


def load_forecasts() -> pd.DataFrame | None:
    pq, csv = HARMONIZED / "forecasts.parquet", HARMONIZED / "forecasts.csv"
    if pq.exists():
        try:
            return pd.read_parquet(pq)
        except ImportError:
            pass
    if csv.exists():
        return pd.read_csv(csv, dtype={"location": str}, parse_dates=["reference_date", "target_end_date"])
    return None


def forecast_payload(fc: pd.DataFrame, keep: set) -> tuple[dict, dict]:
    """{sid: {q, data: {abbr: {reference_date: [first horizon, [[q values] per horizon]]}}}},
    and {sid: latest reference date}."""
    fc = fc[fc["source"].isin(keep) & fc["quantile"].round(4).isin(FC_QUANTILES)].copy()
    fc["sid"] = fc["source"] + "." + fc["signal"]
    fc["ref"] = pd.to_datetime(fc["reference_date"]).dt.strftime("%Y-%m-%d")
    wide = fc.pivot_table(index=["sid", "abbr", "ref", "horizon"], columns="quantile", values="value")
    wide = wide[[q for q in FC_QUANTILES if q in wide.columns]].dropna()
    out, last = {}, {}
    for (sid, abbr, ref), g in wide.groupby(level=[0, 1, 2], sort=True):
        hs = g.index.get_level_values("horizon").tolist()
        if hs != list(range(hs[0], hs[0] + len(hs))):          # need consecutive horizons
            continue
        rows = [[_round(float(v)) for v in r] for r in g.to_numpy()]
        out.setdefault(sid, {"q": FC_QUANTILES, "data": {}})["data"].setdefault(abbr, {})[ref] = [hs[0], rows]
        last[sid] = max(last.get(sid, ""), ref)
    return out, last


def _read(name: str) -> pd.DataFrame | None:
    for f in (HARMONIZED / f"{name}.parquet", HARMONIZED / f"{name}.csv.gz", HARMONIZED / f"{name}.csv"):
        if f.exists():
            try:
                return pd.read_parquet(f) if f.suffix == ".parquet" else pd.read_csv(f, dtype={"location": str})
            except ImportError:
                continue
    return None


def vintage_payload(keep: set, t0: pd.Timestamp) -> dict | None:
    """Revisions of a signal (FluSight NHSN admissions):
    {sid, k, through: [data-through date of each release], asof: [release dates],
     data: {abbr: {lo: [i0, mins], hi: [i0, maxes], v: [last k values of each release, or 0]}}}
    lo/hi = lowest/highest value ever reported for each week; i0 = week index from t0."""
    v = _read("vintages")
    if v is None or v.empty:
        return None
    v = v[v["source"].isin(keep)].copy()
    if v.empty:
        return None
    v["sid"] = v["source"] + "." + v["signal"]
    sid = v["sid"].iloc[0]                       # one revised signal for now
    v = v[v["sid"] == sid]
    v["as_of"], v["date"] = pd.to_datetime(v["as_of"]), pd.to_datetime(v["date"])
    v = v[v["date"] >= t0]
    thr = v.groupby("as_of")["date"].max().sort_index()
    thr = thr[~thr.duplicated(keep="first")]                # the first release with data through a week
    v = v[v["as_of"].isin(thr.index)]
    v["i"] = ((v["date"] - t0).dt.days // 7).astype(int)
    k = VINTAGE_WEEKS
    data = {}
    for abbr, g in v.groupby("abbr", sort=True):
        rng = g.groupby("i")["value"].agg(["min", "max"])
        i0 = int(rng.index.min())
        lo = [None] * (int(rng.index.max()) - i0 + 1)
        hi = list(lo)
        for i, r in rng.iterrows():
            lo[i - i0], hi[i - i0] = _round(float(r["min"])), _round(float(r["max"]))
        rel = []
        by = {a: dict(zip(gg["i"].tolist(), gg["value"].tolist())) for a, gg in g.groupby("as_of")}
        for a, d in thr.items():
            last = int((d - t0).days // 7)
            s = by.get(a, {})
            vals = [_round(float(s[i])) if i in s else None for i in range(last - k + 1, last + 1)]
            rel.append(vals if any(x is not None for x in vals) else 0)
        data[abbr] = {"lo": [i0, lo], "hi": [i0, hi], "v": rel}
    return {"sid": sid, "k": k, "through": [f"{d:%Y-%m-%d}" for d in thr],
            "asof": [f"{a:%Y-%m-%d}" for a in thr.index], "data": data}


def scores_payload(keep: set, baseline: str | None) -> dict | None:
    """{h: [0..3], baseline: sid, data: {abbr: {sid: {reference_date: [[WIS by horizon],
    [coverage by horizon: 2 = inside the 50% interval, 1 = inside the 95% only, 0 = outside]]}}}}"""
    sc = _read("forecast_scores")
    if sc is None or sc.empty:
        return None
    sc = sc[sc["source"].isin(keep)].copy()
    sc["sid"] = sc["source"] + "." + sc["signal"]
    sc["ref"] = pd.to_datetime(sc["reference_date"]).dt.strftime("%Y-%m-%d")
    hs = [0, 1, 2, 3]
    sc = sc[sc["horizon"].isin(hs)]
    sc["cov"] = (sc["cov95"].astype(float) + (sc["cov50"].astype(float) * sc["cov95"].astype(float)))
    w = sc.pivot_table(index=["abbr", "sid", "ref"], columns="horizon", values="wis").reindex(columns=hs)
    c = sc.pivot_table(index=["abbr", "sid", "ref"], columns="horizon", values="cov").reindex(columns=hs).reindex(w.index)
    data = {}
    for (abbr, sid, ref), wr, cr in zip(w.index, w.to_numpy().tolist(), c.to_numpy().tolist()):
        data.setdefault(abbr, {}).setdefault(sid, {})[ref] = [
            [None if x != x else _round(x) for x in wr], [None if x != x else int(x) for x in cr]]
    return {"h": hs, "baseline": baseline, "data": data}


def payload(public: bool = False, since: str = DEFAULT_SINCE, profile=None) -> dict:
    global HARMONIZED                         # the loaders above read the profile's harmonized folder
    prof = get_profile(profile) if not hasattr(profile, "harmonized") else profile
    HARMONIZED = prof.harmonized
    df = load_harmonized()
    manifest = json.loads((HARMONIZED / "manifest.json").read_text())
    cat = pd.read_csv(HARMONIZED / "signals.csv")
    srcs = [s for s in manifest["sources"].values() if not (public and s.get("restricted"))]
    keep = {s["key"] for s in srcs}
    df = df[df["source"].isin(keep) & (df["date"] >= pd.Timestamp(since))].copy()
    df["date"] = pd.to_datetime(df["date"])

    t0 = df["date"].min()
    t1 = df["date"].max()
    df["i"] = ((df["date"] - t0).dt.days // 7).astype(int)
    df["sid"] = df["source"] + "." + df["signal"]

    series, last = {}, {}
    for (abbr, sid), g in df.groupby(["abbr", "sid"], sort=True):
        g = g.sort_values("i")
        i0, i1 = int(g["i"].iloc[0]), int(g["i"].iloc[-1])
        vals = [None] * (i1 - i0 + 1)
        for i, v in zip(g["i"], g["value"]):
            vals[int(i) - i0] = _round(float(v))
        series.setdefault(abbr, {})[sid] = [i0, vals]
        last[sid] = max(last.get(sid, ""), f"{g['date'].iloc[-1]:%Y-%m-%d}")

    fc = load_forecasts()
    forecasts, fc_last = forecast_payload(fc, keep) if fc is not None else ({}, {})
    last.update(fc_last)
    base = next((f"{s['key']}.{s['baseline']}" for s in srcs if s.get("baseline")), None)
    vintages = vintage_payload(keep, t0)
    scores = scores_payload(keep, base)

    loc = prof.locations()
    present = set(df["abbr"].dropna())
    default = prof.geo["default"]
    locs = [{"code": r.abbr, "name": "United States" if r.abbr == "US" else r.location_name,
             "kind": r.kind, "parent": r.parent if isinstance(r.parent, str) else None,
             "full": r.full if isinstance(getattr(r, "full", None), str) else None}
            for r in loc.itertuples() if r.abbr in present]
    if prof.key == "national":
        locs = sorted(locs, key=lambda d: (d["code"] != default, d["code"]))

    sources = []
    for slot, s in enumerate(srcs):
        sigs = cat[cat["source"] == s["key"]]
        sources.append({
            "key": s["key"], "label": s["label"], "description": s["description"],
            "homepage": s["homepage"], "cadence": s["cadence"], "restricted": s["restricted"],
            "snapshot": s.get("snapshot"), "remote_updated": s.get("remote_updated"),
            "fetched_at": s.get("fetched_at"), "error": s.get("error"), "slot": slot,
            "restricted_reason": s.get("restricted_reason"), "kind": s.get("kind", "series"),
            "target": s.get("target"), "baseline": s.get("baseline"),
            "signals": [{"key": r.signal, "label": r.label, "unit": r.unit,
                         "description": r.description, "default": bool(r.default),
                         "group": r.group if isinstance(getattr(r, "group", None), str) else "",
                         "last_week": last.get(f"{s['key']}.{r.signal}")}
                        for r in sigs.itertuples() if f"{s['key']}.{r.signal}" in last]})
        if not sources[-1]["signals"]:            # configured but no data yet (e.g. VA forecasts)
            sources.pop()
    for k, src in enumerate(sources):           # colour slots follow the cards actually shown
        src["slot"] = k
    return {"profile": prof.key, "title": prof.title, "geo": prof.geo, "defaults": prof.defaults,
            "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "harmonized_at": manifest.get("built_at"), "public": public,
            "t0": f"{t0:%Y-%m-%d}", "nweeks": int((t1 - t0).days // 7 + 1),
            "data_through": f"{t1:%Y-%m-%d}", "locations": locs, "sources": sources,
            "series": series, "forecasts": forecasts, "vintages": vintages, "scores": scores}


def _img(name: str, tag: str) -> str:
    """Inline a small PNG from fludash/assets/web as a data: URI (empty if the file is missing)."""
    f = ASSETS / name
    if not f.exists():
        return ""
    return tag.format("data:image/png;base64," + base64.b64encode(f.read_bytes()).decode())


def build(public: bool = False, out: str | None = None, since: str = DEFAULT_SINCE, profile=None) -> Path:
    prof = get_profile(profile) if not hasattr(profile, "harmonized") else profile
    data = payload(public=public, since=since, profile=prof)
    out = Path(out) if out else prof.dashboard_dir / ("index-public.html" if public else "index.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    html = TEMPLATE.read_text()
    js = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    plotly = PLOTLY.read_text().replace("</script", "<\\/script")
    t = data["title"].replace("&", "&amp;").replace("<", "&lt;")
    html = html.replace("<title>Fluveillance Dashboard</title>", f"<title>{t}</title>", 1)
    html = html.replace("<span>Fluveillance Dashboard</span>", f"<span>{t}</span>", 1)
    html = html.replace("/*__PLOTLY__*/", plotly, 1).replace("/*__DATA__*/null", js, 1)
    html = html.replace("<!--__LOGO__-->", _img("logo-header.png", '<img class="logo" src="{}" alt="FluSPARC" height="32">'), 1)
    html = html.replace("<!--__ICON__-->", _img("favicon.png", '<link rel="icon" type="image/png" href="{}">'), 1)
    with AtomicFiles() as files:
        files.path(out).write_text(html)
    log(f"dashboard: {out} ({out.stat().st_size / 1e6:.1f} MB, {len(data['locations'])} locations, "
        f"{sum(len(s['signals']) for s in data['sources'])} signals"
        f"{', public (licensed sources removed)' if public else ''})")
    return out
