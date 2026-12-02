"""Forecast scores: weighted interval score (WIS), absolute error and interval coverage of every
quantile forecast whose target week has been observed, against the latest (fully revised) data.

WIS (Bracher et al. 2021, the FluSight/COVID hub definition) for a forecast with median m and K
central prediction intervals [l_k, u_k] at levels 1 - alpha_k, observed value y:

    WIS = ( |y - m| / 2  +  sum_k (alpha_k / 2) * IS_k ) / (K + 1/2)
    IS_k = (u_k - l_k) + (2 / alpha_k) * (l_k - y) * [y < l_k] + (2 / alpha_k) * (y - u_k) * [y > u_k]

which equals sum over all 2K+1 quantile levels tau of the quantile ("pinball") loss
(1[y < q_tau] - tau) * (q_tau - y), divided by (K + 1/2). With the hub's 23 quantiles, K = 11
(98%, 95%, 90%, 80%, ..., 10% intervals). Lower is better; the unit is the data's (admissions).

Output columns: source, signal, reference_date, horizon, target_end_date, location, abbr,
observed, median, wis, ae, cov50, cov95, n_quantiles.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

HORIZONS = [0, 1, 2, 3]
COLUMNS = ["source", "signal", "reference_date", "horizon", "target_end_date", "location", "abbr",
           "observed", "median", "wis", "ae", "cov50", "cov95", "n_quantiles"]


def score(fc: pd.DataFrame, obs: pd.DataFrame) -> pd.DataFrame:
    """fc: harmonized forecasts (one row per quantile); obs: [location, date, value] of the target."""
    key = ["source", "signal", "reference_date", "horizon", "location"]
    f = fc[fc["horizon"].isin(HORIZONS)].copy()
    f["target_end_date"] = pd.to_datetime(f["target_end_date"])
    o = obs.rename(columns={"date": "target_end_date", "value": "observed"})[
        ["location", "target_end_date", "observed"]].copy()
    o["target_end_date"] = pd.to_datetime(o["target_end_date"])
    f = f.merge(o, on=["location", "target_end_date"], how="inner")
    if f.empty:
        return pd.DataFrame(columns=COLUMNS)
    tau, q, y = f["quantile"].to_numpy(), f["value"].to_numpy(), f["observed"].to_numpy()
    f["pl"] = ((y < q).astype(float) - tau) * (q - y)
    g = f.groupby(key, sort=False)
    out = g.agg(target_end_date=("target_end_date", "first"), abbr=("abbr", "first"),
                observed=("observed", "first"), pl=("pl", "sum"), n_quantiles=("quantile", "size")).reset_index()

    def at(level):
        s = f[np.isclose(f["quantile"], level)].set_index(key)["value"]
        return out.set_index(key).index.map(s)

    med, q25, q75, q025, q975 = (np.asarray(at(t), float) for t in (0.5, 0.25, 0.75, 0.025, 0.975))
    K = (out["n_quantiles"] - 1) / 2
    out["wis"] = out["pl"] / (K + 0.5)
    out["median"] = med
    out["ae"] = np.abs(med - out["observed"])
    yv = out["observed"].to_numpy()
    out["cov50"] = np.where(np.isnan(q25) | np.isnan(q75), np.nan, (q25 <= yv) & (yv <= q75))
    out["cov95"] = np.where(np.isnan(q025) | np.isnan(q975), np.nan, (q025 <= yv) & (yv <= q975))
    # a valid WIS needs the median and symmetric intervals: an odd number of quantiles including 0.5
    out = out[(out["n_quantiles"] % 2 == 1) & ~np.isnan(med)]
    return out[COLUMNS].sort_values(["source", "signal", "location", "reference_date", "horizon"]) \
                       .reset_index(drop=True)
