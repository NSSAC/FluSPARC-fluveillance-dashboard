#!/usr/bin/env python3
"""FluX forecasts (UVA) as submitted to CDC: quantile forecasts of weekly NHSN influenza admissions. On the public
dashboard, so it shows exactly what CDC has, and nothing before it was submitted.

Remote : github.com/cdcepi/FluSight-forecast-hub, model-output/UVAFluX-Ensemble/<reference_date>-UVAFluX-Ensemble.csv,
         usually submitted on Wednesday evening (the deadline is midnight). Same machinery as
         pull_flusight_models.py: only new or changed files are stored, the newest copy of a file wins.
The forecasts under review, from every method, are the private preview: pull_flux_preview.py.

Snapshots before 2026-12-17 came from the NSSAC/FluX-forecasting repository (mean-ensemble/). They are kept as an
archive and no longer read.

    python pull/pull_flux.py --check
    python pull/pull_flux.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fludash.common import Signal  # noqa: E402
from pull.pull_flusight_models import REPO, UNIT, FluSightModels  # noqa: E402

MODEL = "UVAFluX-Ensemble"


class FluX(FluSightModels):
    key = "flux"
    label = "FluX forecasts"
    description = ("UVA FluX ensemble forecasts of weekly NHSN influenza hospital admissions, as submitted to CDC FluSight: "
                   "median, 50% and 95% intervals for the week before the reference date through 3 weeks after.")
    homepage = f"https://github.com/{REPO}/tree/main/model-output/{MODEL}"
    cadence = "weekly (Wednesday night)"
    baseline = None
    hub_models = {MODEL: "mean_ensemble"}      # the key predates the switch to the hub; bookmarks use it
    signals = [Signal("mean_ensemble", "FluX ensemble", UNIT,
                      f"model-output/{MODEL}: the ensemble of the FluX methods submitted to CDC.", default=True)]

    def add_arguments(self, ap):
        pass

    def models(self):
        return list(self.hub_models)


SOURCE = FluX

if __name__ == "__main__":
    sys.exit(FluX().cli())
