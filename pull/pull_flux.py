#!/usr/bin/env python3
"""FluX forecasts (UVA): quantile forecasts of weekly NHSN influenza admissions. The forecasts are
published weekly, so they are part of the public dashboard too; the repository itself is private.

Remote : git@github.com:NSSAC/FluX-forecasting.git (private; needs an SSH key with access),
         files output/<model>/format_quant/<model>_<reference_date>.csv, FluSight hub quantile
         format: reference_date, target_end_date, horizon (-1..3), location, output_type_id
         (quantile level), value. Target "wk inc flu hosp" = NHSN weekly flu admissions.
Local  : data/raw/flux/_repo is a small "blobless" clone (history depth 1, file contents fetched
         only when needed). Each snapshot stores ONLY the forecast files that are new or changed
         since the previous snapshot, gzipped, as <model>/<file>.csv.gz; _meta.json lists the git
         blob id of every file so later pulls can tell what changed. Harmonize reads all snapshots;
         for a file stored more than once, the newest copy wins.
Version: the git tree id(s) of the selected models' format_quant/ folders, so commits elsewhere in
         the repository do not trigger a pull.

Models : config.json {"flux": {"models": ["mean-ensemble", "median-ensemble"]}}, or --models.
         Default: mean-ensemble.

    python pull/pull_flux.py --check
    python pull/pull_flux.py
    python pull/pull_flux.py --models mean-ensemble,median-ensemble
"""
from __future__ import annotations

import gzip
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import Remote, Signal, Source, log, to_location  # noqa: E402

REPO = "git@github.com:NSSAC/FluX-forecasting.git"
BRANCH = "master"
TARGET = "wk inc flu hosp"
# FluX output folder -> signal key. Add a line here to make another FluX model available.
MODELS = {
    "mean-ensemble": "mean_ensemble",
    "median-ensemble": "median_ensemble",
    "OptimWISE(Vincent)": "optimwise_local",
    "UVAFluX-FluSight-OptimWISE": "optimwise_flusight",
}
FILE_RE = re.compile(r"^(?P<model>.+)_(?P<ref>\d{4}-\d{2}-\d{2})\.csv$")
UNIT = "Admissions per week"


def git(*args, cwd=None, binary=False, timeout=600):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=timeout,
                       env={"GIT_TERMINAL_PROMPT": "0", **__import__("os").environ})
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout if binary else r.stdout.decode()


class FluX(Source):
    key = "flux"
    label = "FluX forecasts"
    description = ("UVA FluX ensemble forecasts of weekly NHSN influenza hospital admissions: median, "
                   "50% and 95% intervals for the week before the reference date through 3 weeks after.")
    homepage = "https://github.com/NSSAC/FluX-forecasting"
    cadence = "weekly (Wednesday)"
    kind = "forecast"
    target = "flusight.nhsn_flu_admissions"     # the observed signal these forecasts predict
    # where the forecasts live (pull_va_flux.py reuses this class with its own repository)
    repo_url, branch, model_map, target_name, default_models = REPO, BRANCH, MODELS, TARGET, "mean-ensemble"
    signals = [
        Signal("mean_ensemble", "FluX mean ensemble", UNIT,
               "output/mean-ensemble: mean of the FluX component models' quantiles.", default=True),
        Signal("median_ensemble", "FluX median ensemble", UNIT,
               "output/median-ensemble: median of the FluX component models' quantiles."),
        Signal("optimwise_local", "FluX OptimWISE (local)", UNIT,
               "output/OptimWISE(Vincent): weighted ensemble of the local component models."),
        Signal("optimwise_flusight", "FluX OptimWISE (FluSight)", UNIT,
               "output/UVAFluX-FluSight-OptimWISE: weighted ensemble of FluSight component models."),
    ]

    def add_arguments(self, ap):
        ap.add_argument("--models", help="comma-separated FluX output folders "
                        f"(default {self.default_models}; known: {', '.join(self.model_map)})")

    # -- local clone ------------------------------------------------------------------------
    @property
    def repo(self) -> Path:
        return self.raw_dir / "_repo"

    def models(self):
        m = self.opt("models", self.default_models)
        m = m.split(",") if isinstance(m, str) else list(m)
        bad = [x for x in m if x not in self.model_map]
        if bad:
            raise ValueError(f"unknown FluX model(s) {bad}; known: {list(self.model_map)}")
        return m

    def sync(self):
        """Clone once (no file contents), then fetch the latest commit of the branch."""
        url, br = self.opt("repo", self.repo_url), self.branch
        if not (self.repo / "HEAD").exists():
            self.repo.parent.mkdir(parents=True, exist_ok=True)
            log(f"[{self.key}] cloning {url} (blobless, depth 1) into {self.repo}")
            git("clone", "--bare", "--filter=blob:none", "--depth", "1", "--single-branch",
                "--branch", br, url, str(self.repo))
            git("config", "gc.auto", "0", cwd=self.repo)
        else:
            git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", url,
                f"+{br}:{br}", cwd=self.repo)
        sha, when = git("log", "-1", "--format=%H %cI", br, cwd=self.repo).split()
        return sha, when

    def listing(self) -> dict:
        """{'<model>/<file>.csv': blob id} for the selected models at the fetched commit."""
        out = {}
        for m in self.models():
            txt = git("ls-tree", "-r", self.branch, "--", f"output/{m}/format_quant/", cwd=self.repo)
            for line in txt.splitlines():
                meta, path = line.split("\t", 1)
                name = path.rsplit("/", 1)[-1]
                f = FILE_RE.match(name)
                if "checkpoint" in path or not f or f["model"] != m:
                    continue
                out[f"{m}/{name}"] = meta.split()[2]
        return out

    # -- Source interface --------------------------------------------------------------------
    def remote(self) -> Remote:
        sha, when = self.sync()
        trees = []
        for m in self.models():
            t = git("rev-parse", f"{self.branch}:output/{m}/format_quant", cwd=self.repo).strip()
            trees.append(f"{m}@{t[:12]}")
        name = self.repo_url.split(":")[-1].removesuffix(".git")
        return Remote(version=" ".join(trees), updated=when,
                      detail=f"{name}@{sha[:8]} ({', '.join(self.models())})")

    def fetch(self, snap_dir, remote):
        now = self.listing()
        prev = {}
        for s in self.snapshots():                 # blob ids we already hold
            prev.update(s.meta.get("blobs", {}))
        new = {p: b for p, b in now.items() if prev.get(p) != b}
        for p, b in sorted(new.items()):
            dest = snap_dir / (p + ".gz")
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = git("cat-file", "blob", b, cwd=self.repo, binary=True)
            with gzip.open(dest, "wb", compresslevel=6) as fh:
                fh.write(data)
        log(f"[{self.key}] {len(new)} new or changed forecast file(s) of {len(now)}")
        return {"blobs": {**prev, **now}, "stored": sorted(new), "models": self.models()}

    def forecast_files(self, snapshots):
        """{'<model>/<file>': (snapshot name, path)}; the newest snapshot wins per file."""
        files = {}
        for s in snapshots:
            for f in s.path.glob("*/*.csv.gz"):
                files[f"{f.parent.name}/{f.name}"] = (s.name, f)
        return files

    def locate(self, loc: pd.Series) -> pd.Series:
        return to_location(loc)

    def harmonize(self, snapshots):
        parts = []
        for rel, (snap, f) in sorted(self.forecast_files(snapshots).items()):
            model = f.parent.name
            if model not in self.model_map:
                continue
            d = pd.read_csv(f, dtype={"location": str})
            d = d[(d["target"] == self.target_name) & (d["output_type"] == "quantile")]
            parts.append(pd.DataFrame({
                "signal": self.model_map[model], "reference_date": d["reference_date"],
                "target_end_date": d["target_end_date"], "horizon": d["horizon"].astype(int),
                "location": self.locate(d["location"]),
                "quantile": d["output_type_id"].astype(float).round(4),
                "value": d["value"].astype(float), "snapshot": snap}))
        if not parts:
            return pd.DataFrame(columns=["signal", "reference_date", "target_end_date", "horizon",
                                         "location", "quantile", "value", "snapshot"])
        return pd.concat(parts, ignore_index=True)


SOURCE = FluX

if __name__ == "__main__":
    sys.exit(FluX().cli())
