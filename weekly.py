#!/usr/bin/env python3
"""The scheduled jobs: update and publish both dashboards, and email if something needs attention.

    python weekly.py                  # everything that is new, once
    python weekly.py hospital         # Wednesday: wait for the hospital data, publish as soon as it is out
    python weekly.py preview          # Wednesday: wait for the push to NSSAC/FluX-forecasting, build the preview
    python weekly.py forecasts        # Thursday: wait for the submitted FluX and the FluSight ensemble, publish

    --no-push        do everything except putting the pages on GitHub
    --only va        one dashboard
    --skip-kinsa     leave Kinsa for another time
    --email always   also email when all went well (default: only problems, and "the preview is ready")
    --until 18:00    stop waiting at this time today (defaults: see JOBS)
    --every 5        minutes between looks while waiting
    --test-email     check that email works, and do nothing else

Without a job name:
1. Public sources, for the national dashboard and then Virginia: pull, rebuild, publish.
2. Kinsa, which is only on the private pages: pull, rebuild the private pages. It comes last, with a time limit,
   so a slow day at Kinsa cannot hold up the public pages. What it already got is kept for the next run.

hospital and forecasts start with step 1, then look every few minutes whether a source they wait for has a new
release, and update and publish each one as it arrives. When all are in (or at --until) they do step 2.

preview looks at the FluX repository every few minutes. After a push it rebuilds the PRIVATE page and emails that
the preview is ready; it never publishes. It keeps looking until --until, since forecasts are sometimes
pushed again after review, and then rebuilds and emails again. While waiting, no job blocks the others.

A dashboard whose build fails is not published; the other one still is. The email goes to everyone in
alert_emails.txt when a source could not be updated, a build or publish failed, something waited for did not
come, a source has had no new release for a while (once per source), or another run was still going.
Output: data/logs/weekly-<job>-<time>.log.

Exit code 1 if a page could not be built or published, the run was cut short, or the email could not be sent;
0 otherwise. Optional config.json settings (these are the defaults):
    "weekly": {"email": "problems", "kinsa_minutes": 150, "lock_wait_minutes": 30, "max_minutes": 225}
max_minutes is for the whole run without a job name; the waiting jobs may take until 2 hours after --until. Keep
the scheduler's limit above that: Slurm ends a job without warning, and then no email goes out.
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# only standard-library modules up here, so that a broken Python environment is still reported by email
from fludash import notify  # noqa: E402
from fludash.lock import Locked, run_lock  # noqa: E402

DATA = Path(os.environ.get("FLUDASH_DATA", ROOT / "data"))
LOGS = DATA / "logs"
STATE = {"stale": DATA / "weekly_state.json", "preview": DATA / "preview_state.json"}    # what people were told
KEEP_LOGS = 60
NAMES = {"national": "National", "va": "Virginia"}
HOSPITAL = ["flusight", "nhsn_hrd", "nssp"]
JOBS = {                                               # job: sources it waits for, and until when (Eastern)
    "hospital": (HOSPITAL, "17:00"),
    "preview": (["flux_preview"], "23:30"),
    "forecasts": (["flux", "flusight_models"], "12:00"),
}
AFTER_MINUTES = 120                                    # a waiting job may run this long past its --until
KINSA_MINUTES_WAITING = 45                             # Kinsa's limit in the waiting jobs: others may need the lock
MINUTES = {"update": 60, "harmonize": 30, "dashboard": 15, "publish": 20}


class Stopped(BaseException):
    """Cancelled (SIGTERM), or past max_minutes (SIGALRM)."""


class Run:
    def __init__(self, args, log_path: Path):
        self.args, self.log_path = args, log_path
        self.log_file = open(log_path, "a", buffering=1)
        self.problems, self.done, self.tails = [], [], []
        self.notices = []                              # (subject, text) to email although nothing is wrong
        self.failing = {}                              # source -> message; reported unless a later try works
        self.state = load_state()
        self.serious = False

    def say(self, msg: str) -> None:
        print(msg, flush=True)
        self.log_file.write(msg + "\n")

    def problem(self, msg: str, tail=None, serious=False) -> None:
        self.say(f"PROBLEM: {msg}")
        self.problems.append(msg)
        self.serious |= serious
        if tail:
            self.tails.append((msg, list(tail)))

    def step(self, title: str, cmd: list[str], minutes: float):
        """Run a command, copying its output to the log. Returns (exit code, last lines); None = timed out."""
        self.say(f"\n== {title} ({dt.datetime.now():%H:%M:%S})")
        tail = deque(maxlen=25)
        env = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes", **os.environ,
               "PYTHON": sys.executable, "PYTHONUNBUFFERED": "1"}
        p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)

        def copy():
            for line in p.stdout:
                tail.append(line.rstrip("\n"))
                self.say(line.rstrip("\n"))
        t = threading.Thread(target=copy, daemon=True)
        t.start()
        try:
            rc = p.wait(timeout=max(1, minutes * 60))
        except subprocess.TimeoutExpired:
            rc = None
        finally:                                       # also on SIGTERM / Ctrl-C: leave nothing running
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
            t.join(timeout=10)
        return rc, tail

    # -- steps ----------------------------------------------------------------------------------
    def pipeline(self, profile, what, minutes, *extra):
        return self.step(f"{NAMES[profile]}: {what}", [sys.executable, "pipeline.py", what, "--profile", profile, *extra],
                         minutes)

    def update(self, profile, keys, minutes) -> dict:
        """Pull these sources. Returns {source: "new" | "current" | "failed" | "not configured"}."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "report.json"
            rc, tail = self.pipeline(profile, "update", minutes, "-s", ",".join(keys), "--report", str(f))
            report = json.loads(f.read_text()) if f.exists() else {}
        for key, r in report.items():
            self.failing.pop(key, None)
            if r["result"] == "failed":
                self.failing[key] = (f"{NAMES[profile]}: {r['label']} could not be updated; the page keeps its last data. "
                                     f"{(r['error'].splitlines() or [''])[0][:300]}")
            elif r["result"] == "new":
                self.done.append(f"{NAMES[profile]}: new data from {r['label']}")
        if rc is None:
            self.problem(f"{NAMES[profile]}: the update of {', '.join(keys)} was stopped after {minutes:.0f} minutes", tail)
        elif not report:
            self.problem(f"{NAMES[profile]}: the update crashed (exit code {rc})", tail, serious=True)
        return {k: r["result"] for k, r in report.items()}

    def build(self, profile, public=True) -> bool:
        """Harmonize and build the private page. True if it is safe to publish."""
        rc, tail = self.pipeline(profile, "harmonize", MINUTES["harmonize"])
        if rc not in (0, 4):
            self.problem(f"{NAMES[profile]}: combining the data failed ({self.why(rc)}); the pages were not rebuilt "
                         "or published", tail, serious=True)
            return False
        for s in manifest(profile).values():
            if s.get("error"):
                self.problem(f"{NAMES[profile]}: the downloaded data of {s['label']} could not be read. {s['error'][:300]}",
                             serious=not s["restricted"])
        rc2, tail = self.pipeline(profile, "dashboard", MINUTES["dashboard"])
        if rc2 != 0:
            self.problem(f"{NAMES[profile]}: building the page failed ({self.why(rc2)}); not published", tail, serious=True)
        elif rc == 4 and public:
            self.problem(f"{NAMES[profile]}: the public page was not published, because it would be incomplete", serious=True)
        return rc2 == 0 and (rc == 0 or not public)

    def publish(self, profile) -> None:
        cmd = ["bash", "publish_pages.sh"] + (["--va"] if profile == "va" else []) + \
              (["--no-push"] if self.args.no_push else [])
        rc, tail = self.step(f"{NAMES[profile]}: publish", cmd, MINUTES["publish"])
        if rc != 0:
            self.problem(f"{NAMES[profile]}: the public page was not published ({self.why(rc)})", tail, serious=True)
            return
        new = any("publish: committed" in x for x in tail)
        self.done.append(f"{NAMES[profile]}: public page " + ("updated" if new else "unchanged")
                         + (" (not pushed: --no-push)" if self.args.no_push else ""))

    @staticmethod
    def why(rc) -> str:
        return "it took too long" if rc is None else f"exit code {rc}"

    # -- the jobs -------------------------------------------------------------------------------
    def sources(self) -> dict:
        from pull import sources
        return {p: [s for s in sources(p) if not s.shares_raw_with]
                for p in ([self.args.only] if self.args.only else ["national", "va"])}

    def public_part(self, srcs) -> None:
        for p in srcs:
            self.update(p, [s.key for s in srcs[p] if not s.key.startswith("kinsa")], MINUTES["update"])
            if self.build(p):
                self.publish(p)

    def kinsa_part(self, srcs, kinsa_minutes: float) -> None:
        if self.args.skip_kinsa:
            return
        end = time.monotonic() + kinsa_minutes * 60
        for p in srcs:
            keys = [s.key for s in srcs[p] if s.key.startswith("kinsa")]
            left = (end - time.monotonic()) / 60
            if left < 1:
                self.problem(f"{NAMES[p]}: Kinsa was not updated, the {kinsa_minutes:.0f} minutes for Kinsa were used up")
            elif keys and "new" in self.update(p, keys, left).values():
                self.build(p)

    def job(self, cfg: dict) -> None:
        """Everything that is new, once."""
        with run_lock("weekly.py", wait=60 * cfg.get("lock_wait_minutes", 30)):
            srcs = self.sources()
            self.public_part(srcs)
            self.kinsa_part(srcs, cfg.get("kinsa_minutes", 150))
            self.stale(srcs)

    def waiting_job(self, name: str, cfg: dict, until: dt.datetime) -> None:
        """Look every few minutes until everything the job waits for has arrived, or until the given time."""
        srcs = self.sources()
        by_key = {s.key: s for s in srcs["national"]}
        wait_for = {k: by_key[k] for k in JOBS[name][0]}
        seen, misses = {}, dict.fromkeys(wait_for, 0)  # what the remotes said when last pulled; failed looks in a row
        first, waiting = True, ""
        while True:
            now, look = dt.datetime.now(), {}
            for k, s in wait_for.items():
                try:
                    look[k] = s.poll()
                    misses[k] = 0
                except Exception as e:                 # network trouble: look again next time
                    misses[k] += 1
                    why = f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:200]}"
                    self.say(f"{now:%H:%M} could not look at {s.label}: {why}")
                    if misses[k] == 6:
                        self.problem(f"{s.label} could not be reached 6 times in a row (still trying until {until:%H:%M}). {why}")
            changed = [k for k in look if look[k] != seen.get(k)]
            if first or changed:
                try:
                    with run_lock(f"weekly.py {name}", wait=60 * cfg.get("lock_wait_minutes", 30)):
                        got = self.arrived(name, srcs, changed, first)
                    self.failing.pop("lock", None)
                    first = False
                    seen.update({k: look[k] for k in changed if got.get(k) in ("new", "current")})   # others: try again
                except Locked as e:
                    self.failing["lock"] = f"Could not update: {e}"
                    self.say(f"{now:%H:%M} {e}; trying again later")
            missing = [s.label for s in wait_for.values() if not self.is_in(s)]
            if self.problems or self.notices:          # tell people now, not when the waiting is over
                self.report(final=False)
            if not missing and name != "preview":
                self.say(f"\n{dt.datetime.now():%H:%M} everything is in")
                break
            if dt.datetime.now() >= until:
                break
            text = f"waiting for {', '.join(missing)}" if missing else "the preview is built; watching for another push"
            if text != waiting:
                waiting = text
                self.say(f"\n{dt.datetime.now():%H:%M} {text} (every {self.args.every:g} min, until {until:%H:%M})")
            time.sleep(max(1, min(self.args.every * 60, (until - dt.datetime.now()).total_seconds())))
        if missing:
            self.problem(f"Not released by {until:%H:%M}: {', '.join(missing)}. The next scheduled run will pick it up."
                         if name != "preview" else
                         f"No FluX forecasts for {saturday():%b %-d} were pushed to NSSAC/FluX-forecasting by {until:%H:%M}, "
                         "so there is no preview")
        if name != "preview":
            try:
                with run_lock(f"weekly.py {name}", wait=60 * cfg.get("lock_wait_minutes", 30)):
                    self.kinsa_part(srcs, min(KINSA_MINUTES_WAITING, cfg.get("kinsa_minutes", 150)))
            except Locked as e:
                self.problem(f"Kinsa was not updated: {e}")

    def arrived(self, name, srcs, changed, first) -> dict:
        """Something is new (or the job has just started): update, build, and publish or announce."""
        if name == "preview":
            got = self.update("national", HOSPITAL + ["flux_preview"], MINUTES["update"])
            s = next(x for x in srcs["national"] if x.key == "flux_preview")
            note = self.preview_note(s)
            if (first or note or "new" in got.values()) and self.build("national", public=False) and note:
                self.notices.append(note)
                self.state["preview"] = {"ref": f"{saturday()}", "files": s.files_for(saturday())}
                self.done.append(note[0])
            return got
        if first:
            self.public_part(srcs)
            return {k: "failed" if k in self.failing else "current" for k in changed}
        got = self.update("national", changed, MINUTES["update"])
        if "new" in got.values() and self.build("national"):
            self.publish("national")
        return got

    def preview_note(self, s):
        """(subject, text) if this week's preview is new or has changed since the last email; else None."""
        ref = saturday()
        now, before = s.files_for(ref), s.files_for(ref - dt.timedelta(days=7))
        told = self.state.get("preview", {})
        told = told.get("files", {}) if told.get("ref") == f"{ref}" else {}
        if not now or now == told:
            return None
        names = lambda folders: ", ".join(s.names.get(f, f) for f in s.names if f in folders)   # noqa: E731
        text = [f"{'Updated' if told else 'New'} forecasts for reference date {ref:%a %b %-d, %Y} were pushed to "
                "NSSAC/FluX-forecasting,", "and the private page has been rebuilt:", "", f"  {ROOT / 'dashboard/index.html'}",
                "", "On the FluX forecast preview card, press C to cycle through the methods.", ""]
        if told:
            text.append(f"Changed since the last email: {names({f for f in now if now[f] != told.get(f)}) or 'nothing'}")
        text.append(f"In the preview ({len(now)}): {names(now)}")
        gone = set(before) - set(now)
        if gone:
            text.append(f"NOT there, but present last week: {names(gone)}")
        return (f"FluX preview {'updated' if told else 'ready'} for {ref:%b %-d}" +
                (f" ({len(gone)} missing)" if gone else ""), "\n".join(text))

    @staticmethod
    def is_in(s) -> bool:
        """Has this week's release of the source been pulled?"""
        if s.kind == "forecast":
            return bool(s.files_for(saturday()))
        snap = s.latest()
        if snap is None:
            return False
        day = dt.datetime.fromisoformat(snap.meta["remote_updated"].replace("Z", "+00:00"))
        day = (day if day.tzinfo else day.replace(tzinfo=dt.timezone.utc)).astimezone().date()
        return day >= dt.date.today() - dt.timedelta(days=2)     # a day or two early around holidays

    def stale(self, srcs) -> None:
        """Sources with no new release for longer than usual: reported once, until they move again."""
        told = self.state.get("stale", {})
        self.stale_now = {}
        for p, ss in srcs.items():
            for s in ss:
                snap = s.latest()
                if snap is None or (self.args.skip_kinsa and s.key.startswith("kinsa")):
                    if s.key in told:
                        self.stale_now[s.key] = told[s.key]
                    continue
                newest = str(snap.meta.get("data_end") or snap.meta.get("remote_updated", ""))[:10]
                days = (dt.date.today() - dt.date.fromisoformat(newest)).days
                if days <= s.stale_days:
                    continue
                self.stale_now[s.key] = newest
                msg = f"{NAMES[p]}: {s.label} has had nothing new since {newest} ({days} days)"
                if told.get(s.key) == newest:
                    self.say(f"note: {msg}; already reported")
                else:
                    self.problem(msg + ". You will not be told again until it changes.")
        self.stale_now = {**{k: v for k, v in told.items() if self.args.only and k not in
                             {s.key for ss in srcs.values() for s in ss}}, **self.stale_now}
        self.state["stale"] = self.stale_now

    def report(self, final=True) -> bool:
        """Send the email if one is due. False if it could not be sent. final: the run is over."""
        mode = self.mode
        if final:
            for msg in self.failing.values():
                self.problem(msg)
            self.failing = {}
        self.say("\n== summary" if final else "\n== so far")
        for x in self.done + [f"PROBLEM: {x}" for x in self.problems]:
            self.say(f"  {x}")
        n = len(self.problems)
        if mode == "never" or not (n or self.notices or (final and mode == "always")):
            return mode == "never" or self.save_state()
        first = self.problems[0].split(". ")[0] if n else ""
        subject = self.notices[-1][0] if self.notices else \
            f"{'Problem' if n == 1 else f'{n} problems'}: {first[:90]}" if n else "Dashboards updated"
        if self.notices and n:
            subject += f", with {n} problem{'s' if n > 1 else ''}"
        body = []
        for _, text in self.notices:
            body += [text, ""]
        if n:
            body += ["Needs attention:", ""] + [f"  * {x}" for x in self.problems] + [""]
        if self.done and (n or not self.notices):
            body += ["Done:", ""] + [f"  * {x}" for x in self.done] + [""]
        for msg, tail in self.tails:
            body += ["-" * 70, f"Last lines of: {msg[:100]}", ""] + tail + [""]
        body += ["-" * 70, f"Full log: {self.log_path}", f"Project:  {ROOT}",
                 f"Run by {getpass.getuser()} on {socket.gethostname()}. Recipients are listed in {notify.RECIPIENTS}."]
        try:
            self.say(f"emailed {', '.join(notify.send('[Fluveillance] ' + subject, chr(10).join(body)))}")
        except RuntimeError as e:
            self.say(f"EMAIL NOT SENT: {e}")           # kept, and tried again with the next report
            return False
        self.problems, self.tails, self.notices = [], [], []
        return self.save_state()                       # remember only what was really reported

    def save_state(self) -> bool:
        """Keep what people were told: the preview job its part, the others theirs."""
        for part, f in STATE.items():
            if part in self.state and (part == "preview") == (self.args.job == "preview"):
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps({part: self.state[part]}, indent=2))
                os.replace(tmp, f)
        return True


def saturday() -> dt.date:
    """The reference date of this week's forecasts."""
    d = dt.date.today()
    return d + dt.timedelta(days=(5 - d.weekday()) % 7)


def load_state() -> dict:
    out = {}
    for f in STATE.values():
        try:
            out.update(json.loads(f.read_text()))
        except (OSError, ValueError, TypeError):
            pass
    return out


def manifest(profile) -> dict:
    from fludash.geo import profile as get
    return json.loads((get(profile).harmonized / "manifest.json").read_text())["sources"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job", nargs="?", choices=list(JOBS), help="a job that waits for new data (default: everything, once)")
    ap.add_argument("--until", metavar="HH:MM", help="waiting jobs: stop waiting at this time today")
    ap.add_argument("--every", type=float, default=5, metavar="MIN", help="waiting jobs: minutes between looks (default 5)")
    ap.add_argument("--no-push", action="store_true", help="build and commit the public pages, but do not push them")
    ap.add_argument("--only", choices=["national", "va"], help="one dashboard (default both)")
    ap.add_argument("--skip-kinsa", action="store_true", help="do not pull Kinsa")
    ap.add_argument("--email", choices=["problems", "always", "never"], help="when to email (default problems)")
    ap.add_argument("--test-email", action="store_true", help="send a test message to alert_emails.txt and stop")
    args = ap.parse_args(argv)
    if args.job and args.only == "va":
        ap.error(f"{args.job} waits for national sources; --only va does not go with it")
    if args.until and not args.job:
        ap.error("--until goes with hospital, preview or forecasts")
    try:
        until = dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(args.until or JOBS.get(args.job, ("", "00:00"))[1]))
    except ValueError:
        ap.error("--until must look like 18:00")

    if args.test_email:
        try:
            to = notify.send("[Fluveillance] Test message", "Email alerts from the Fluveillance dashboards work.\n\n"
                             f"Sent by {getpass.getuser()} on {socket.gethostname()} from {ROOT}.\n"
                             f"Recipients are listed in {notify.RECIPIENTS}.")
        except RuntimeError as e:
            print(f"EMAIL NOT SENT: {e}", file=sys.stderr)
            return 1
        print(f"sent to {', '.join(to)}")
        return 0

    LOGS.mkdir(parents=True, exist_ok=True)
    run = Run(args, LOGS / f"weekly-{args.job or 'all'}-{dt.datetime.now():%Y-%m-%d_%H%M%S}.log")
    run.say(f"weekly.py{' ' + args.job if args.job else ''} on {socket.gethostname()}, {dt.datetime.now():%Y-%m-%d %H:%M}")
    cfg, limit, stopped = {}, 225, False
    run.mode = args.email or "problems"
    for k, v in {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=30"}.items():
        os.environ.setdefault(k, v)                    # never wait for a password

    def stop(*_):
        raise Stopped
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    try:
        try:
            f = ROOT / "config.json"
            if f.exists():
                try:
                    cfg = json.loads(f.read_text()).get("weekly", {})
                except ValueError as e:
                    raise ValueError(f"config.json is not valid JSON ({e})") from None
            else:
                run.say("note: no config.json; using the default settings")
            run.mode = args.email or cfg.get("email", "problems")
            limit = cfg.get("max_minutes", 225)
            if args.job:
                limit = max(0, (until - dt.datetime.now()).total_seconds() / 60) + AFTER_MINUTES
            signal.alarm(int(limit * 60))
            if args.job:
                run.waiting_job(args.job, cfg, until)
            else:
                run.job(cfg)
        except Locked as e:
            run.problem(f"This run did not start: {e}", serious=True)
        except (Stopped, KeyboardInterrupt):
            stopped = True
            run.problem(f"The run was stopped before it finished (cancelled, or over its limit of {limit:.0f} minutes)", serious=True)
        except Exception as e:
            run.problem(f"The run crashed: {type(e).__name__}: {e}", traceback.format_exc().splitlines()[-25:], serious=True)
        signal.alarm(0)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)     # let the email go out
        sent = run.report()
        for old in sorted(LOGS.glob("weekly-*.log"), key=lambda f: f.stat().st_mtime)[:-KEEP_LOGS]:
            old.unlink(missing_ok=True)
    finally:
        run.log_file.close()
    return 1 if run.serious or stopped or not sent else 0


if __name__ == "__main__":
    sys.exit(main())
