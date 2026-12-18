#!/usr/bin/env python3
"""FluX forecast preview (UVA): this week's forecasts from every FluX method, for review before they are submitted
to CDC. INTERNAL: never on the public dashboard.

Remote : git@github.com:NSSAC/FluX-forecasting.git (private; needs an SSH key with access), all methods:
         output/<model>/format_quant/*_<reference_date>.csv (FluSight hub quantile format). Usually pushed
         on Wednesday afternoon; a file can be pushed again after review, and both versions are kept.
Local  : data/raw/flux_preview/<snapshot>/<model>/<file>.csv.gz, only new or changed files per snapshot (see
         flux_repo.py). The whole history is archived; harmonize reads the current season only.
Version: the git tree ids of the models' format_quant/ folders.
Models : all in MODELS; fewer with --models or config.json {"flux_preview": {"models": [...]}}. Some forecast fewer
         horizons (ARIMAX-kinsa only h=0; VAR_kinsa, OptimWISE, TimesFM and Moirai h=0..3), and the two Kinsa
         methods leave out 3 locations.

    python pull/pull_flux_preview.py --check
    python pull/pull_flux_preview.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from fludash.common import Signal  # noqa: E402
from pull.flux_repo import UNIT, FluXRepo, git  # noqa: E402

# output folder -> (signal key, label, description); ensembles first, then the single methods
MODELS = {
    "mean-ensemble": ("mean_ensemble", "Mean ensemble", "mean of the component methods' quantiles"),
    "median-ensemble": ("median_ensemble", "Median ensemble", "median of the component methods' quantiles"),
    "OptimWISE(Vincent)": ("optimwise_local", "OptimWISE", "weighted ensemble of the local methods"),
    "UVAFluX-FluSight-OptimWISE": ("optimwise_flusight", "OptimWISE (FluSight)",
                                   "weighted ensemble of FluSight hub models"),
    "ARIMA_LO": ("arima", "ARIMA", "AutoARIMA"),
    "ES_LO": ("es", "Exp. smoothing", "exponential smoothing (AutoCES)"),
    "EnKf": ("enkf", "EnKF", "ensemble Kalman filter"),
    "lstm": ("lstm", "LSTM", "long short-term memory neural network"),
    "phase-model": ("phase", "Phase model", "piecewise-linear trend projection"),
    "VAR_kinsa": ("var_kinsa", "VAR + Kinsa", "joint vector autoregression of admissions and Kinsa illness data"),
    "ARIMAX-kinsa": ("arimax_kinsa", "ARIMAX + Kinsa", "ARIMAX with Kinsa as a predictor; horizon 0 only"),
    "timesfm": ("timesfm", "TimesFM", "TimesFM time-series foundation model"),
    "moirai": ("moirai", "Moirai", "Moirai time-series foundation model"),
}
FILE_RE = re.compile(r"_(\d{4}-\d{2}-\d{2})\.csv$")


class FluXPreview(FluXRepo):
    key = "flux_preview"
    label = "FluX forecast preview"
    description = ("UVA FluX forecasts of weekly NHSN influenza hospital admissions from every method and ensemble, for "
                   "review before submission.")
    homepage = "https://github.com/NSSAC/FluX-forecasting"
    cadence = "weekly (Wednesday)"
    target = "flusight.nhsn_flu_admissions"
    repo_url, branch = "git@github.com:NSSAC/FluX-forecasting.git", "master"
    folders_may_go = True       # a method that was retired must not stop the others
    restricted = True
    restricted_reason = "internal"
    model_map = {folder: m[0] for folder, m in MODELS.items()}
    default_models = ",".join(MODELS)
    names = {folder: m[1] for folder, m in MODELS.items()}
    signals = [Signal(k, label, UNIT, f"output/{folder}: {desc}.", default=k == "mean_ensemble",
                      group="Ensembles" if "ensemble" in folder or "OptimWISE" in folder else "Methods")
               for folder, (k, label, desc) in MODELS.items()]

    def listing(self) -> dict:
        """{'<model>/<file>.csv': blob id}. Methods name their files differently, so any *_<date>.csv counts."""
        out = {}
        for m in self.models():
            folder = f"output/{m}/format_quant/"
            for line in git("ls-tree", self.branch, "--", folder, cwd=self.repo).splitlines():
                meta, path = line.split("\t", 1)
                _, kind, blob = meta.split()
                if kind == "blob" and FILE_RE.search(path):
                    out[f"{m}/{path.rsplit('/', 1)[-1]}"] = blob
        return out

    def fetch(self, snap_dir, remote):
        self.download_blobs(set(self.listing().values()) - {b for s in self.snapshots()
                                                            for b in s.meta.get("blobs", {}).values()})
        return super().fetch(snap_dir, remote)

    def forecast_files(self, snapshots):
        """This season's files only (reference dates from Aug 1), with a Saturday reference date."""
        files = super().forecast_files(snapshots)
        day = {k: pd.Timestamp(FILE_RE.search(k.removesuffix(".gz"))[1]) for k in files}
        if not day:
            return files
        last = max(day.values())
        start = pd.Timestamp(last.year if last.month >= 8 else last.year - 1, 8, 1)
        return {k: f for k, f in files.items() if day[k] >= start and day[k].dayofweek == 5}

    def harmonize(self, snapshots):
        return super().harmonize(snapshots).dropna(subset=["value"])   # repeated rows are dropped later

    def download_blobs(self, blobs) -> None:
        """Get many file contents in one request; git would otherwise make one connection per file."""
        import os
        import subprocess
        if not blobs:
            return
        r = subprocess.run(["git", "-c", "fetch.negotiationAlgorithm=noop", "fetch", "--quiet", "--no-tags",
                            "--no-write-fetch-head", "--recurse-submodules=no", "--filter=blob:none", "--stdin", "origin"],
                           cwd=self.repo, input="\n".join(sorted(blobs)) + "\n", text=True, capture_output=True,
                           timeout=1800, env={"GIT_TERMINAL_PROMPT": "0", **os.environ})
        if r.returncode:
            raise RuntimeError(f"git fetch of {len(blobs)} files: {r.stderr.strip()[:300]}")


SOURCE = FluXPreview

if __name__ == "__main__":
    sys.exit(FluXPreview().cli())
