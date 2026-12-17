#!/usr/bin/env python3
"""FluSight hub forecasts: the CDC FluSight ensemble (and optionally the FluSight baseline model),
quantile forecasts of weekly NHSN influenza admissions. The ensemble is the reference the dashboard
scores other forecasts against (relative WIS = model WIS / ensemble WIS).

Remote : github.com/cdcepi/FluSight-forecast-hub, model-output/<model>/<reference_date>-<model>.csv
         (hubverse format: reference_date, target, horizon, target_end_date, location, output_type,
         output_type_id, value). Only target "wk inc flu hosp", output_type "quantile" is used.
Local  : each snapshot stores ONLY the files that are new or changed since the previous snapshot,
         gzipped, as <model>/<file>.csv.gz; _meta.json keeps the git blob id of every file so later
         pulls can tell what changed. Harmonize reads all snapshots; the newest copy of a file wins.
Version: the latest commit touching each selected model's folder.

Models : config.json {"flusight_models": {"models": ["FluSight-ensemble", "FluSight-baseline"]}},
         or --models. Default: FluSight-ensemble.
GitHub API: two or three unauthenticated calls per run (limit 60/hour); set GITHUB_TOKEN to raise it.

    python pull/pull_flusight_models.py --check
    python pull/pull_flusight_models.py
"""
from __future__ import annotations

import gzip
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import Remote, Signal, Source, http_get, http_json, log, to_location  # noqa: E402

REPO = "cdcepi/FluSight-forecast-hub"
TARGET = "wk inc flu hosp"
MODELS = {"FluSight-ensemble": "ensemble", "FluSight-baseline": "baseline"}   # hub folder -> signal key
FILE_RE = re.compile(r"^(?P<ref>\d{4}-\d{2}-\d{2})-(?P<model>.+)\.csv$")
UNIT = "Admissions per week"


def _headers():
    tok = os.environ.get("GITHUB_TOKEN")
    return {"Authorization": f"Bearer {tok}"} if tok else {}


class FluSightModels(Source):
    key = "flusight_models"
    label = "FluSight forecasts"
    description = ("CDC FluSight hub forecasts of weekly NHSN influenza hospital admissions: the "
                   "FluSight ensemble (combination of all submitted models), used as the baseline "
                   "for forecast scores, and optionally the FluSight baseline model.")
    homepage = f"https://github.com/{REPO}/tree/main/model-output"
    cadence = "weekly (Wednesday)"
    kind = "forecast"
    target = "flusight.nhsn_flu_admissions"
    hub_models = MODELS                           # hub folder -> signal key (pull_flux.py reads another one)
    baseline = "ensemble"                         # the signal other forecasts are scored against
    signals = [
        Signal("ensemble", "FluSight ensemble", UNIT,
               "model-output/FluSight-ensemble: CDC's ensemble of the FluSight hub submissions."),
        Signal("baseline", "FluSight baseline", UNIT,
               "model-output/FluSight-baseline: flat forecast at the last observed value."),
    ]

    def add_arguments(self, ap):
        ap.add_argument("--models", help=f"comma-separated hub model folders (default FluSight-ensemble; "
                                         f"known: {', '.join(MODELS)})")

    def models(self):
        m = self.opt("models", "FluSight-ensemble")
        m = m.split(",") if isinstance(m, str) else list(m)
        bad = [x for x in m if x not in MODELS]
        if bad:
            raise ValueError(f"unknown FluSight model(s) {bad}; known: {list(MODELS)}")
        return m

    def remote(self) -> Remote:
        vers, when, det = [], "", []
        for m in self.models():
            c = http_json(f"https://api.github.com/repos/{REPO}/commits", headers=_headers(),
                          params={"path": f"model-output/{m}", "per_page": 1}, timeout=60)[0]
            d = c["commit"]["committer"]["date"]
            vers.append(f"{m}@{c['sha'][:12]}")
            when = max(when, d)
            det.append(f"{m}@{c['sha'][:8]}")
        return Remote(version=" ".join(vers), updated=when, detail=f"GitHub {REPO}: {', '.join(det)}")

    def listing(self) -> dict:
        """{'<model>/<file>.csv': (blob sha, download url)}"""
        out = {}
        for m in self.models():
            for f in http_json(f"https://api.github.com/repos/{REPO}/contents/model-output/{m}",
                               headers=_headers(), timeout=60):
                g = FILE_RE.match(f["name"])
                if f["type"] == "file" and g and g["model"] == m:
                    out[f"{m}/{f['name']}"] = (f["sha"], f["download_url"])
        return out

    def fetch(self, snap_dir, remote):
        now = self.listing()
        prev = {}
        for s in self.snapshots():
            prev.update(s.meta.get("blobs", {}))
        new = {p: v for p, v in now.items() if prev.get(p) != v[0]}
        for k, (p, (sha, url)) in enumerate(sorted(new.items()), 1):
            dest = snap_dir / (p + ".gz")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(dest, "wb", compresslevel=6) as fh:
                fh.write(http_get(url, timeout=120))
            if k % 20 == 0:
                log(f"[{self.key}]   {k}/{len(new)}")
        log(f"[{self.key}] {len(new)} new or changed forecast file(s) of {len(now)}")
        return {"blobs": {**prev, **{p: v[0] for p, v in now.items()}}, "stored": sorted(new),
                "models": self.models()}

    def harmonize(self, snapshots):
        files = {}
        for s in snapshots:
            for f in s.path.glob("*/*.csv.gz"):
                files[f"{f.parent.name}/{f.name}"] = (s.name, f)
        parts = []
        for rel, (snap, f) in sorted(files.items()):
            model = f.parent.name
            if model not in self.hub_models:
                continue
            d = pd.read_csv(f, dtype={"location": str, "output_type_id": str})
            d = d[(d["target"] == TARGET) & (d["output_type"] == "quantile")]
            if d.empty:
                continue
            parts.append(pd.DataFrame({
                "signal": self.hub_models[model], "reference_date": d["reference_date"],
                "target_end_date": d["target_end_date"], "horizon": d["horizon"].astype(int),
                "location": to_location(d["location"]),
                "quantile": d["output_type_id"].astype(float).round(4),
                "value": d["value"].astype(float), "snapshot": snap}))
        if not parts:
            return pd.DataFrame(columns=["signal", "reference_date", "target_end_date", "horizon",
                                         "location", "quantile", "value", "snapshot"])
        return pd.concat(parts, ignore_index=True)


SOURCE = FluSightModels

if __name__ == "__main__":
    sys.exit(FluSightModels().cli())
