#!/usr/bin/env python3
"""Influenza surveillance pipeline: pull -> harmonize -> dashboard.

    python pipeline.py status                 # what's new remotely vs. what we have (no downloads)
    python pipeline.py update                 # pull every source whose remote has a newer release
    python pipeline.py update -s nssp,ilinet  # only some sources
    python pipeline.py update --force -s nssp # re-download even if unchanged
    python pipeline.py harmonize              # rebuild data/harmonized/ from the raw snapshots
    python pipeline.py dashboard [--public]   # rebuild dashboard/index.html (--public drops Kinsa)
    python pipeline.py run                    # update + harmonize + dashboard (the weekly job)

    python pipeline.py run --va-only          # the Virginia dashboard instead (same commands; its own
                                              # sources, data/va/harmonized/ and dashboard/va/)

National sources: flusight nhsn_hrd nssp ilinet flusurv kinsa flux flusight_models
Virginia sources: va_flu va_covid va_rsv va_resp (one download) kinsa_va va_flux
Each also runs alone: pull/pull_<name>.py. A failing source (network, credentials) is reported and
skipped; the rest still run. A source that is not configured yet is skipped quietly.

Exit codes: 0 fine; 3 a source could not be updated (the rest was, and the pages are built); 4 a public
source's downloaded data could not be read, so the pages would be incomplete: do not publish; 75 another
run is in progress; anything else is a crash.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fludash.common import NotConfigured, log  # noqa: E402
from fludash.lock import Locked, run_lock  # noqa: E402
from pull import sources as all_sources  # noqa: E402

NOT_UPDATED, UNREADABLE, BUSY = 3, 4, 75          # exit codes, see above


def prof(args):
    return "va" if getattr(args, "va_only", False) else (getattr(args, "profile", None) or "national")


def pick(names: str | None, profile: str = "national", pulling: bool = False):
    """Sources of the profile (or the named subset). pulling: drop sources that only read another
    source's download (va_covid, va_rsv, va_resp read va_flu's), keeping one puller per download."""
    srcs = all_sources(profile)
    if pulling:
        lead = {s.key: s for s in srcs}
        out = []
        for s in srcs if not names else [s for s in srcs if s.key in names.split(",")]:
            s = lead.get(s.shares_raw_with, s) if s.shares_raw_with else s
            if s not in out:
                out.append(s)
        if names:
            unknown = set(n.strip() for n in names.split(",")) - set(lead)
            if unknown:
                raise SystemExit(f"unknown source(s) {sorted(unknown)}; choose from {sorted(lead)}")
        return out
    if not names:
        return srcs
    want = [n.strip() for n in names.split(",") if n.strip()]
    keys = {s.key for s in srcs}
    unknown = set(want) - keys
    if unknown:
        raise SystemExit(f"unknown source(s) {sorted(unknown)}; choose from {sorted(keys)}")
    return [s for s in srcs if s.key in want]


def _ago(iso: str) -> str:
    if not iso:
        return ""
    import pandas as pd
    t = pd.Timestamp(iso)
    t = t.tz_localize("UTC") if t.tzinfo is None else t
    days = (pd.Timestamp.now(tz="UTC") - t).total_seconds() / 86400
    return f"{t:%Y-%m-%d %H:%M}Z ({days:.0f}d ago)" if days >= 1 else f"{t:%Y-%m-%d %H:%M}Z (today)"


def cmd_status(args) -> int:
    from concurrent.futures import ThreadPoolExecutor
    srcs = pick(args.sources, prof(args), pulling=True)
    with ThreadPoolExecutor(len(srcs)) as ex:        # data.cdc.gov metadata calls take 5-20 s each
        checks = list(ex.map(lambda s: s.check(), srcs))
    rows, bad = [], 0
    for s, st in zip(srcs, checks):
        if st["error"].startswith("NotConfigured"):
            state = "not configured"
        elif st["error"]:
            state, bad = "ERROR", bad + 1
        elif not st["local_snapshot"]:
            state = "NEW (never pulled)"
        elif st["up_to_date"]:
            state = "up to date"
        else:
            state = "UPDATE AVAILABLE"
        if s.key.startswith("kinsa") and not st["error"] and st["local_snapshot"] and not st["up_to_date"]:
            state = "NEW DAY(S)"
        rows.append((s.key, state, _ago(st["remote_updated"]) if not s.key.startswith("kinsa") else "-",
                     st["local_snapshot"] or "-", str(st["n_snapshots"]),
                     st["error"] or st["remote_detail"]))
    hdr = ("source", "status", "remote updated", "local snapshot", "#snap", "detail")
    w = [max(len(r[i]) for r in rows + [hdr]) for i in range(5)]
    print("  ".join(h.ljust(w[i]) for i, h in enumerate(hdr[:5])) + "  " + hdr[5])
    for r in rows:
        print("  ".join(c.ljust(w[i]) for i, c in enumerate(r[:5])) + "  " + r[5][:90])
    return 1 if bad else 0


def cmd_update(args) -> int:
    failed, report = [], {}
    for s in pick(args.sources, prof(args), pulling=True):
        try:
            new = s.update(force=args.force)
            report[s.key] = {"label": s.label, "result": "new" if new else "current"}
        except NotConfigured as e:
            log(f"[{s.key}] skipped: not configured ({e})")
            report[s.key] = {"label": s.label, "result": "not configured"}
        except Exception as e:
            log(f"[{s.key}] update FAILED: {type(e).__name__}: {e}")
            failed.append(s.key)
            report[s.key] = {"label": s.label, "result": "failed", "error": f"{type(e).__name__}: {e}"}
    if failed:
        log(f"failed: {', '.join(failed)}")
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2))
    return NOT_UPDATED if failed else 0


def cmd_harmonize(args) -> int:
    from fludash.harmonize import harmonize
    from fludash.geo import profile
    harmonize(all_sources(prof(args)), profile=prof(args))   # every source of the profile, so the table stays complete
    manifest = json.loads((profile(prof(args)).harmonized / "manifest.json").read_text())["sources"]
    bad = [k for k, s in manifest.items() if s.get("error") and not s.get("restricted")]
    if bad:
        log(f"could not be read: {', '.join(bad)}")
    return UNREADABLE if bad else 0


def cmd_dashboard(args) -> int:
    from fludash.dashboard import build
    build(public=args.public, out=args.out, profile=prof(args))
    return 0


def cmd_run(args) -> int:
    rc = cmd_update(args)
    unreadable = cmd_harmonize(args)
    cmd_dashboard(args)
    return unreadable or rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, hlp in [("status", cmd_status, "compare remote releases with local snapshots"),
                          ("update", cmd_update, "pull sources with a newer remote release"),
                          ("harmonize", cmd_harmonize, "rebuild data/harmonized/"),
                          ("dashboard", cmd_dashboard, "rebuild the HTML dashboard"),
                          ("run", cmd_run, "update + harmonize + dashboard")]:
        p = sub.add_parser(name, help=hlp)
        p.set_defaults(fn=fn)
        g = p.add_mutually_exclusive_group()
        g.add_argument("--va-only", action="store_true",
                       help="the Virginia dashboard: only its sources, data/va/harmonized/, dashboard/va/")
        g.add_argument("--profile", choices=["national", "va"], help="which dashboard (default national)")
        if name in ("status", "update", "run"):
            p.add_argument("-s", "--sources", help="comma-separated subset, e.g. nssp,ilinet")
        if name in ("update", "run"):
            p.add_argument("--force", action="store_true", help="download even if unchanged")
            p.add_argument("--report", help="write what happened to each source to this JSON file")
        if name in ("dashboard", "run"):
            p.add_argument("--public", action="store_true",
                           help="leave out licensed sources (Kinsa) for sharing outside the team")
            p.add_argument("--out", help="output HTML path (default dashboard/[va/]index.html, "
                                         "or index-public.html with --public)")
    args = ap.parse_args(argv)
    if args.cmd == "status":
        return args.fn(args)
    try:
        with run_lock(f"pipeline.py {args.cmd}"):
            return args.fn(args)
    except Locked as e:
        log(f"{e}; try again when it has finished")
        return BUSY


if __name__ == "__main__":
    sys.exit(main())
