#!/usr/bin/env python3
"""FluX forecasts for Virginia (UVA, for VDH): quantile forecasts of weekly emergency department +
urgent care visits diagnosed with influenza, by VDH health region and statewide. Virginia dashboard
(--va-only). Machinery: flux_repo.py (blobless clone, only new/changed files stored).

Remote : git@github.com:NSSAC/VDH-FluX-forecasting.git (private; needs an SSH key with access),
         files output/<model>/format_quant/<model>_<reference_date>.csv, FluSight hub quantile
         format (reference_date, target_end_date, horizon -1..3, location, output_type_id, value).
         `location` is a VDH region name ("Central Region", ...) or "Virginia". The files also hold
         older US state forecasts (reference dates before 2025-11); those rows are dropped.
Target : the forecasts' `target` column says "wk inc flu hosp", but the values are VDH ED + urgent
         care influenza visits per week, i.e. the dashboard's `va_flu.all_visits` ...
Scale  : ... counted TWICE. The forecasters' truth series sums every row of the VDH file within a
         region: the district rows plus VDH's region-total row, so each visit is counted twice
         (nowcasts h=-1 vs that doubled series: ratio 0.99 in every region; vs ED+UC visits: 1.97).
         harmonize() therefore checks each reference date: it compares the h=-1 medians (all
         models, all locations) with the observed ED+UC flu visits and divides by 2 when the
         median ratio is nearer 2 than 1; once fixed upstream (ratio ~1) files are left alone. Force a factor with
         config.json {"va_flux": {"scale": 0.5}} (1 = as published).
Public : left out of the public build unless config.json {"va_flux": {"public": true}}.
Models : mean-ensemble (default signal) and median-ensemble; config {"va_flux": {"models": [...]}}.

    python pull/pull_va_flux.py --check
    python pull/pull_va_flux.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import Signal, config, log  # noqa: E402
from fludash.geo import va_code, va_locations  # noqa: E402
from pull.flux_repo import FluXRepo  # noqa: E402

UNIT = "Visits per week"
CODES = set(va_locations()["location"])


class VAFluX(FluXRepo):
    key = "va_flux"
    label = "FluX forecasts (VA)"
    description = ("UVA FluX ensemble forecasts for Virginia, by VDH health region and statewide: weekly emergency "
                   "department + urgent care visits diagnosed with influenza (median, 50% and 95% intervals, the week "
                   "before the reference date through 3 weeks after).")
    homepage = "https://github.com/NSSAC/VDH-FluX-forecasting"
    cadence = "weekly"
    target = "va_flu.all_visits"
    restricted = str(config("va_flux").get("public", False)).lower() not in ("true", "1", "yes")
    restricted_reason = "internal"
    repo_url, branch = "git@github.com:NSSAC/VDH-FluX-forecasting.git", "main"
    model_map = {"mean-ensemble": "mean_ensemble", "median-ensemble": "median_ensemble"}
    target_name = "wk inc flu hosp"
    default_models = "mean-ensemble,median-ensemble"
    signals = [
        Signal("mean_ensemble", "FluX mean ensemble", UNIT,
               "output/mean-ensemble: mean of the FluX component models' quantiles (ED + UC flu visits).", default=True),
        Signal("median_ensemble", "FluX median ensemble", UNIT,
               "output/median-ensemble: median of the FluX component models' quantiles (ED + UC flu visits)."),
    ]

    def locate(self, loc: pd.Series) -> pd.Series:
        out = loc.map(lambda x: x if x in CODES else va_code(x))
        return out.where(out.isin(CODES))                  # US state rows -> NaN -> dropped

    def harmonize(self, snapshots):
        df = super().harmonize(snapshots).dropna(subset=["location"])
        if df.empty:
            return df
        forced = self.opt("scale")
        obs = observed()
        out = []
        for ref, g in df.groupby("reference_date"):          # the truth data (and so the scale) is per date
            k = float(forced) if forced is not None else self.factor(g, obs, ref)
            out.append(g.assign(value=g["value"] * k))
        return pd.concat(out, ignore_index=True)

    @staticmethod
    def factor(g, obs, ref) -> float:
        """1/2 when the reference date's forecasts are on the doubled scale (see module doc), else 1.
        Uses the median, over models and locations, of nowcast (h=-1 median) / observed ED+UC visits;
        an outlying model (the mean ensemble now and then) does not move it."""
        if obs is None:
            log(f"[va_flux] no VDH visit data to check the scale of {ref}; assuming the doubled scale")
            return 0.5
        now = g[(g["horizon"] == -1) & (g["quantile"] == 0.5)][["location", "target_end_date", "value"]]
        now = now.assign(date=pd.to_datetime(now["target_end_date"])).merge(obs, on=["location", "date"])
        now = now[now["obs"] > 0]
        if now.empty:
            return 0.5
        r = (now["value"] / now["obs"]).median()
        if not 0.6 <= r <= 3.3:
            log(f"[va_flux] WARNING {ref}: nowcast / observed ED+UC flu visits = {r:.2f}, neither ~1 nor ~2")
        return 0.5 if r > 2 ** 0.5 else 1.0                 # nearer 2 than 1 (in ratio terms)


def observed() -> pd.DataFrame | None:
    """location, date, obs = ED + UC influenza visits from the latest VDH download."""
    from pull.pull_va_resp import FILE, VAFlu, va_table
    snaps = VAFlu().snapshots()
    if not snaps:
        return None
    t = va_table(str(snaps[-1].path / FILE))
    t = t[(t["facility"] == "all") & (t["signal"] == "flu_visits")]
    return t[["location", "date"]].assign(obs=t["value"].to_numpy())


SOURCE = VAFluX

if __name__ == "__main__":
    sys.exit(VAFluX().cli())
