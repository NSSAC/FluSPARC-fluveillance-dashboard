"""Bring every source's latest raw snapshot(s) into one long weekly table.

Outputs in data/harmonized/:
  surveillance_weekly.csv(.parquet)  one row per (source, signal, location, week)
      date           week-ending Saturday (MMWR week)       mmwr_year, mmwr_week, season
      location       FluSight code ('US', '01', ... '72')    abbr, location_name
      source, signal, value, unit                            snapshot = raw folder it came from
  forecasts.csv(.parquet)  quantile forecasts from sources with kind == "forecast" (FluX), one row per
      (source, signal = model, reference_date, target_end_date, horizon, location, quantile)
  signals.csv        catalog: source, signal, label, unit, description, default, kind, target
  manifest.json      per source: snapshot used, remote update time, rows, weeks, locations
"""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd

from .common import HARMONIZED, locations, log, mmwr_week, season_of

COLUMNS = ["date", "mmwr_year", "mmwr_week", "season", "location", "abbr", "location_name",
           "source", "signal", "value", "unit", "snapshot"]


def _one(src) -> pd.DataFrame | None:
    snaps = src.snapshots()
    has_files = bool(snaps) or (src.key == "kinsa" and any(True for _ in src.files()))
    if not has_files:
        log(f"[{src.key}] no local data yet -- run: python pull/pull_{src.key}.py")
        return None
    df = src.harmonize(snaps)
    n0 = len(df)
    df = df.dropna(subset=["location", "value", "date"]).copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    bad = df["date"].dt.dayofweek != 5
    if bad.any():
        raise ValueError(f"[{src.key}] {bad.sum()} rows are not week-ending Saturdays")
    known = {s.key for s in src.signals}
    extra = set(df["signal"]) - known
    if extra:
        raise ValueError(f"[{src.key}] signals not declared in the source: {sorted(extra)}")
    dup = df.duplicated(["signal", "location", "date"], keep="last")
    if dup.any():
        log(f"[{src.key}] dropping {dup.sum()} duplicate rows (kept the last)")
        df = df[~dup]
    df["source"] = src.key
    log(f"[{src.key}] {len(df):,} rows ({n0 - len(df):,} dropped: unmapped location / missing value), "
        f"{df['date'].min():%Y-%m-%d} .. {df['date'].max():%Y-%m-%d}, "
        f"{df['location'].nunique()} locations")
    return df


FC_COLUMNS = ["source", "signal", "reference_date", "target_end_date", "horizon", "location", "abbr",
              "quantile", "value", "snapshot"]


def _one_forecast(src) -> pd.DataFrame | None:
    snaps = src.snapshots()
    if not snaps:
        log(f"[{src.key}] no local data yet -- run: python pull/pull_{src.key}.py")
        return None
    df = src.harmonize(snaps).dropna(subset=["location", "value"]).copy()
    for c in ["reference_date", "target_end_date"]:
        df[c] = pd.to_datetime(df[c]).dt.normalize()
        if (df[c].dt.dayofweek != 5).any():
            raise ValueError(f"[{src.key}] {c} has dates that are not Saturdays")
    extra = set(df["signal"]) - {s.key for s in src.signals}
    if extra:
        raise ValueError(f"[{src.key}] signals not declared in the source: {sorted(extra)}")
    df = df.drop_duplicates(["signal", "reference_date", "location", "horizon", "quantile"], keep="last")
    df["source"] = src.key
    log(f"[{src.key}] {len(df):,} forecast rows, {df['reference_date'].nunique()} reference dates "
        f"{df['reference_date'].min():%Y-%m-%d} .. {df['reference_date'].max():%Y-%m-%d}, "
        f"{df['location'].nunique()} locations")
    return df


def harmonize(sources, write: bool = True) -> pd.DataFrame:
    frames, fcs, manifest, catalog = [], [], {}, []
    for src in sources:
        for s in src.signals:
            catalog.append({"source": src.key, "source_label": src.label, "signal": s.key,
                            "label": s.label, "unit": s.unit, "default": s.default,
                            "description": s.description, "kind": src.kind, "target": src.target})
        if src.kind == "forecast":
            try:
                fc = _one_forecast(src)
            except Exception as e:
                log(f"[{src.key}] harmonize FAILED: {type(e).__name__}: {e}")
                manifest[src.key] = {**src.info(), "error": f"{type(e).__name__}: {e}"}
                continue
            latest = src.latest()
            manifest[src.key] = {**src.info(), "snapshot": latest.name if latest else None,
                                 "remote_updated": latest.meta.get("remote_updated") if latest else None,
                                 "fetched_at": latest.meta.get("fetched_at") if latest else None}
            if fc is not None and not fc.empty:
                manifest[src.key].update({
                    "rows": int(len(fc)), "first_reference": f"{fc['reference_date'].min():%Y-%m-%d}",
                    "last_reference": f"{fc['reference_date'].max():%Y-%m-%d}",
                    "locations": int(fc["location"].nunique()),
                    "last_reference_by_signal": {k: f"{v:%Y-%m-%d}" for k, v in
                                                 fc.groupby("signal")["reference_date"].max().items()}})
                fcs.append(fc)
            continue
        try:
            df = _one(src)
        except Exception as e:
            log(f"[{src.key}] harmonize FAILED: {type(e).__name__}: {e}")
            manifest[src.key] = {**src.info(), "error": f"{type(e).__name__}: {e}"}
            continue
        latest = src.latest()
        manifest[src.key] = {**src.info(),
                             "snapshot": latest.name if latest else None,
                             "remote_updated": latest.meta.get("remote_updated") if latest else None,
                             "fetched_at": latest.meta.get("fetched_at") if latest else None}
        if df is None or df.empty:
            continue
        manifest[src.key].update({
            "rows": int(len(df)), "first_week": f"{df['date'].min():%Y-%m-%d}",
            "last_week": f"{df['date'].max():%Y-%m-%d}", "locations": int(df["location"].nunique()),
            "last_week_by_signal": {k: f"{v:%Y-%m-%d}" for k, v in
                                    df.groupby("signal")["date"].max().items()}})
        frames.append(df)

    cat = pd.DataFrame(catalog)
    if not frames:
        raise SystemExit("nothing to harmonize: no source has local data")
    df = pd.concat(frames, ignore_index=True)
    df = df.join(mmwr_week(df["date"]))
    df["season"] = season_of(df["date"])
    loc = locations().rename(columns={"abbreviation": "abbr"})
    df = df.merge(loc[["location", "abbr", "location_name"]], on="location", how="left")
    df = df.merge(cat[["source", "signal", "unit"]], on=["source", "signal"], how="left")
    df = df[COLUMNS].sort_values(["source", "signal", "location", "date"]).reset_index(drop=True)

    if write:
        HARMONIZED.mkdir(parents=True, exist_ok=True)
        out = df.assign(date=df["date"].dt.strftime("%Y-%m-%d"))
        out.to_csv(HARMONIZED / "surveillance_weekly.csv", index=False)
        try:
            df.to_parquet(HARMONIZED / "surveillance_weekly.parquet", index=False)
        except ImportError:
            log("pyarrow not installed: wrote CSV only")
        cat.to_csv(HARMONIZED / "signals.csv", index=False)
        fcp, fcc = HARMONIZED / "forecasts.parquet", HARMONIZED / "forecasts.csv"
        if fcs:
            fc = pd.concat(fcs, ignore_index=True)
            loc = locations().rename(columns={"abbreviation": "abbr"})
            fc = fc.merge(loc[["location", "abbr"]], on="location", how="left")[FC_COLUMNS]
            fc = fc.sort_values(["source", "signal", "location", "reference_date", "horizon", "quantile"])
            fc.assign(reference_date=fc["reference_date"].dt.strftime("%Y-%m-%d"),
                      target_end_date=fc["target_end_date"].dt.strftime("%Y-%m-%d")).to_csv(fcc, index=False)
            try:
                fc.to_parquet(fcp, index=False)
            except ImportError:
                pass
            log(f"harmonized forecasts: {len(fc):,} rows -> {fcc.name}")
        else:
            for f in (fcp, fcc):
                f.unlink(missing_ok=True)
        (HARMONIZED / "manifest.json").write_text(json.dumps(
            {"built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
             "rows": int(len(df)), "sources": manifest}, indent=2))
        log(f"harmonized: {len(df):,} rows -> {HARMONIZED}")
    return df
