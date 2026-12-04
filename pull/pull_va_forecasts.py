#!/usr/bin/env python3
"""Virginia regional / district forecasts for the Virginia dashboard (--va-only).

NOT CONFIGURED until the forecasts have a home. Point it at a folder (a local path or a git clone)
in config.json and it is picked up by `pipeline.py run --va-only`; until then it is skipped quietly.

    "va_forecasts": {
        "path": "/project/.../va-forecasts/output",   # folder searched recursively
        "pattern": "*.csv",                            # file name pattern
        "target": "va_all.flu_pct",                    # the observed signal the forecasts predict
        "target_name": null,                           # keep only rows whose `target` column equals this
        "models": null,                                # model folder/file prefixes to keep (null = all)
        "label": "VA forecasts"
    }

Expected format: FluSight hub quantile CSVs (reference_date, target_end_date and/or horizon,
location, output_type = quantile, output_type_id = level, value), one model per sub-folder or file
prefix. `location` can be a dashboard code (VA, CEN, FFX, ...), a VDH district / region name in any
known spelling, or "Virginia". The model is the file's parent folder name. Adjust harmonize() once
the real files exist.

Each snapshot stores only new or changed files (by sha256), gzipped.

    python pull/pull_va_forecasts.py --check
    python pull/pull_va_forecasts.py
"""
from __future__ import annotations

import gzip
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd  # noqa: E402

from fludash.common import NotConfigured, Remote, Signal, Source, config, log  # noqa: E402
from fludash.geo import va_code, va_locations  # noqa: E402

CODES = set(va_locations()["location"])


def _cfg():
    return config("va_forecasts")


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


class VAForecasts(Source):
    key = "va_forecasts"
    label = _cfg().get("label", "VA forecasts")
    description = "Virginia forecasts by health district / region (quantiles); configure in config.json."
    homepage = ""
    cadence = "weekly"
    kind = "forecast"
    target = _cfg().get("target", "va_all.flu_pct")
    signals = [Signal(_slug(m), m, "", f"model {m}") for m in (_cfg().get("models") or [])] or \
        [Signal("model", "VA forecast", "", "forecast model")]

    def root(self) -> Path:
        p = self.opt("path")
        if not p:
            raise NotConfigured("set va_forecasts.path in config.json (see pull/pull_va_forecasts.py)")
        p = Path(p)
        if not p.exists():
            raise NotConfigured(f"va_forecasts.path {p} does not exist")
        return p

    def listing(self) -> dict:
        root, pat = self.root(), self.opt("pattern", "*.csv")
        out = {}
        for f in sorted(root.rglob(pat)):
            if f.is_file():
                out[str(f.relative_to(root))] = hashlib.sha256(f.read_bytes()).hexdigest()
        return out

    def remote(self) -> Remote:
        lst = self.listing()
        ver = hashlib.sha256("".join(f"{k}{v}" for k, v in lst.items()).encode()).hexdigest()[:16]
        newest = max((self.root() / k).stat().st_mtime for k in lst) if lst else 0
        return Remote(version=ver, updated=pd.Timestamp(newest, unit="s", tz="UTC").isoformat(),
                      detail=f"{self.root()} ({len(lst)} files)")

    def fetch(self, snap_dir, remote):
        now, prev = self.listing(), {}
        for s in self.snapshots():
            prev.update(s.meta.get("hashes", {}))
        new = [k for k, h in now.items() if prev.get(k) != h]
        for k in new:
            dest = snap_dir / (k + ".gz")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(dest, "wb") as fh:
                fh.write((self.root() / k).read_bytes())
        log(f"[va_forecasts] {len(new)} new or changed file(s) of {len(now)}")
        return {"hashes": {**prev, **now}, "stored": new}

    def harmonize(self, snapshots):
        files = {}
        for s in snapshots:
            for f in s.path.rglob("*.gz"):
                files[str(f.relative_to(s.path))] = (s.name, f)
        keep_models = self.opt("models")
        tname = self.opt("target_name")
        parts = []
        for rel, (snap, f) in sorted(files.items()):
            model = Path(rel).parent.name or Path(rel).stem.split("_")[0]
            if keep_models and model not in keep_models:
                continue
            d = pd.read_csv(f, dtype={"location": str})
            if "output_type" in d:
                d = d[d["output_type"] == "quantile"]
            if tname and "target" in d:
                d = d[d["target"] == tname]
            loc = d["location"].map(lambda x: x if x in CODES else va_code(x))
            q = d["output_type_id"] if "output_type_id" in d else d["quantile"]
            ref = pd.to_datetime(d["reference_date"])
            ted = pd.to_datetime(d["target_end_date"]) if "target_end_date" in d else \
                ref + pd.to_timedelta(7 * d["horizon"].astype(int), unit="D")
            hor = d["horizon"].astype(int) if "horizon" in d else ((ted - ref).dt.days // 7)
            parts.append(pd.DataFrame({"signal": _slug(model) if keep_models else "model",
                                       "reference_date": ref, "target_end_date": ted, "horizon": hor,
                                       "location": loc, "quantile": pd.to_numeric(q).round(4),
                                       "value": d["value"].astype(float), "snapshot": snap}))
        cols = ["signal", "reference_date", "target_end_date", "horizon", "location", "quantile", "value", "snapshot"]
        return pd.concat(parts, ignore_index=True)[cols] if parts else pd.DataFrame(columns=cols)


SOURCE = VAForecasts

if __name__ == "__main__":
    sys.exit(VAForecasts().cli())
