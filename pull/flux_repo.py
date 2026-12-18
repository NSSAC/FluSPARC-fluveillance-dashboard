"""Shared by pull_flux_preview.py and pull_va_flux.py: quantile forecasts kept in a private UVA GitHub repository.
(The public FluX card does not use this: pull_flux.py reads what was submitted to CDC.)

Remote : files output/<model>/format_quant/<model>_<reference_date>.csv, FluSight hub quantile format:
         reference_date, target_end_date, horizon (-1..3), location, output_type_id (quantile level), value.
         Needs an SSH key with access.
Local  : data/raw/<key>/_repo is a small "blobless" clone (history depth 1, file contents fetched
         only when needed). Each snapshot stores ONLY the forecast files that are new or changed
         since the previous snapshot, gzipped, as <model>/<file>.csv.gz; _meta.json lists the git
         blob id of every file so later pulls can tell what changed. Harmonize reads all snapshots;
         for a file stored more than once, the newest copy wins.
Version: the git tree id(s) of the selected models' format_quant/ folders, so commits elsewhere in
         the repository do not trigger a pull.
"""
from __future__ import annotations

import gzip
import re
import subprocess
from pathlib import Path

import pandas as pd

from fludash.common import Remote, Source, log, to_location

FILE_RE = re.compile(r"^(?P<model>.+)_(?P<ref>\d{4}-\d{2}-\d{2})\.csv$")
UNIT = "Admissions per week"


def git(*args, cwd=None, binary=False, timeout=600):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=timeout,
                       env={"GIT_TERMINAL_PROMPT": "0", **__import__("os").environ})
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout if binary else r.stdout.decode()


class FluXRepo(Source):
    """Subclasses set repo_url, branch, model_map (output folder -> signal key), target_name, default_models."""
    kind = "forecast"
    folders_may_go = False      # True: a model folder that is missing from the repository is not an error
    repo_url, branch, model_map, target_name, default_models = "", "main", {}, "wk inc flu hosp", ""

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

    def poll(self) -> str:
        """The branch's latest commit, asked without touching the local clone."""
        return git("ls-remote", self.opt("repo", self.repo_url), f"refs/heads/{self.branch}", timeout=90).split()[0]

    # -- Source interface --------------------------------------------------------------------
    def remote(self) -> Remote:
        sha, when = self.sync()
        trees = []
        for m in self.models():
            t = git("ls-tree", self.branch, "--", f"output/{m}/format_quant", cwd=self.repo).split()
            if t:
                trees.append(f"{m}@{t[2][:12]}")
            elif not self.folders_may_go:
                raise RuntimeError(f"no folder output/{m}/format_quant in {self.repo_url}")
        if not trees:
            raise RuntimeError(f"none of the folders output/<model>/format_quant is in {self.repo_url}")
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

