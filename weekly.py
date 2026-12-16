#!/usr/bin/env python3
"""The regular job: update and publish both dashboards, and email if something needs attention.

    python weekly.py                  # what the schedule runs; fine to run by hand too
    python weekly.py --no-push        # everything except putting the pages on GitHub
    python weekly.py --only va        # one dashboard
    python weekly.py --skip-kinsa     # leave Kinsa for another time
    python weekly.py --email always   # also email when all went well (default: only problems)
    python weekly.py --test-email     # check that email works, and do nothing else

1. Public sources, for the national dashboard and then Virginia: pull, rebuild, publish.
2. Kinsa, which is only on the private pages: pull, rebuild the private pages. It comes last, with a time limit,
   so a slow day at Kinsa cannot hold up the public pages. What it already got is kept for the next run.

A dashboard whose build fails is not published; the other one still is. The email goes to everyone in
alert_emails.txt when a source could not be updated, a build or publish failed, a source has had no new release
for a while (once per source), or another run was still going. Output: data/logs/weekly-<time>.log.

Exit code 1 if a page could not be built or published, the run was cut short, or the email could not be sent;
0 otherwise. Optional config.json settings (these are the defaults):
    "weekly": {"email": "problems", "kinsa_minutes": 150, "lock_wait_minutes": 30, "max_minutes": 225}
max_minutes is for the whole run. Keep it below the scheduler's limit: Slurm ends a job without warning,
and then no email goes out.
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
LOGS, STATE = DATA / "logs", DATA / "weekly_state.json"
KEEP_LOGS = 60
NAMES = {"national": "National", "va": "Virginia"}
MINUTES = {"update": 60, "harmonize": 30, "dashboard": 15, "publish": 20}


class Stopped(BaseException):
    """Cancelled (SIGTERM), or past max_minutes (SIGALRM)."""


class Run:
    def __init__(self, args, log_path: Path):
        self.args, self.log_path = args, log_path
        self.log_file = open(log_path, "a", buffering=1)
        self.problems, self.done, self.tails = [], [], []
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

    def update(self, profile, keys, minutes) -> bool:
        """Pull these sources. True if any of them has new data."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "report.json"
            rc, tail = self.pipeline(profile, "update", minutes, "-s", ",".join(keys), "--report", str(f))
            report = json.loads(f.read_text()) if f.exists() else {}
        for r in report.values():
            if r["result"] == "failed":
                self.problem(f"{NAMES[profile]}: {r['label']} could not be updated; the page keeps its last data. "
                             f"{r['error'].splitlines()[0][:300]}")
            elif r["result"] == "new":
                self.done.append(f"{NAMES[profile]}: new data from {r['label']}")
        if rc is None:
            self.problem(f"{NAMES[profile]}: the update of {', '.join(keys)} was stopped after {minutes:.0f} minutes", tail)
        elif not report:
            self.problem(f"{NAMES[profile]}: the update crashed (exit code {rc})", tail, serious=True)
        return any(r["result"] == "new" for r in report.values())

    def build(self, profile) -> bool:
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
        elif rc == 4:
            self.problem(f"{NAMES[profile]}: the public page was not published, because it would be incomplete", serious=True)
        return rc == 0 and rc2 == 0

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

    # -- the job --------------------------------------------------------------------------------
    def job(self, kinsa_minutes: float) -> None:
        from pull import sources
        profiles = [self.args.only] if self.args.only else ["national", "va"]
        srcs = {p: [s for s in sources(p) if not s.shares_raw_with] for p in profiles}
        for p in profiles:
            self.update(p, [s.key for s in srcs[p] if not s.key.startswith("kinsa")], MINUTES["update"])
            if self.build(p):
                self.publish(p)
        if not self.args.skip_kinsa:
            end = time.monotonic() + kinsa_minutes * 60
            for p in profiles:
                keys = [s.key for s in srcs[p] if s.key.startswith("kinsa")]
                left = (end - time.monotonic()) / 60
                if left < 1:
                    self.problem(f"{NAMES[p]}: Kinsa was not updated, the {kinsa_minutes:.0f} minutes for Kinsa were used up")
                elif keys and self.update(p, keys, left):
                    self.build(p)
        self.stale(srcs)

    def stale(self, srcs) -> None:
        """Sources with no new release for longer than usual: reported once, until they move again."""
        told = load_state()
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

    def report(self, mode: str) -> bool:
        """Send the email if one is due. False if it could not be sent."""
        self.say("\n== summary")
        for x in self.done + [f"PROBLEM: {x}" for x in self.problems]:
            self.say(f"  {x}")
        sent = True
        if mode == "always" or (mode == "problems" and self.problems):
            n = len(self.problems)
            first = self.problems[0].split(". ")[0] if n else ""
            subject = f"[Fluveillance] {'Problem' if n == 1 else f'{n} problems'}: {first[:90]}" if n \
                else "[Fluveillance] Dashboards updated"
            body = []
            if n:
                body += ["Needs attention:", ""] + [f"  * {x}" for x in self.problems] + [""]
            if self.done:
                body += ["Done:", ""] + [f"  * {x}" for x in self.done] + [""]
            for msg, tail in self.tails:
                body += ["-" * 70, f"Last lines of: {msg[:100]}", ""] + tail + [""]
            body += ["-" * 70, f"Full log: {self.log_path}", f"Project:  {ROOT}",
                     f"Run by {getpass.getuser()} on {socket.gethostname()}. Recipients are listed in {notify.RECIPIENTS}."]
            try:
                self.say(f"emailed {', '.join(notify.send(subject, chr(10).join(body)))}")
            except RuntimeError as e:
                self.say(f"EMAIL NOT SENT: {e}")
                sent = False
        if sent and mode != "never" and hasattr(self, "stale_now"):      # remember only what was really reported
            tmp = STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"stale": self.stale_now}, indent=2))
            os.replace(tmp, STATE)
        return sent


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text())["stale"]
    except (OSError, ValueError, KeyError):
        return {}


def manifest(profile) -> dict:
    from fludash.geo import profile as get
    return json.loads((get(profile).harmonized / "manifest.json").read_text())["sources"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-push", action="store_true", help="build and commit the public pages, but do not push them")
    ap.add_argument("--only", choices=["national", "va"], help="one dashboard (default both)")
    ap.add_argument("--skip-kinsa", action="store_true", help="do not pull Kinsa")
    ap.add_argument("--email", choices=["problems", "always", "never"], help="when to email (default problems)")
    ap.add_argument("--test-email", action="store_true", help="send a test message to alert_emails.txt and stop")
    args = ap.parse_args(argv)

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
    run = Run(args, LOGS / f"weekly-{dt.datetime.now():%Y-%m-%d_%H%M%S}.log")
    run.say(f"weekly.py on {socket.gethostname()}, {dt.datetime.now():%Y-%m-%d %H:%M}")
    cfg, limit, stopped = {}, 225, False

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
            limit = cfg.get("max_minutes", 225)
            signal.alarm(int(limit * 60))
            with run_lock("weekly.py", wait=60 * cfg.get("lock_wait_minutes", 30)):
                run.job(cfg.get("kinsa_minutes", 150))
        except Locked as e:
            run.problem(f"This run did not start: {e}", serious=True)
        except (Stopped, KeyboardInterrupt):
            stopped = True
            run.problem(f"The run was stopped before it finished (cancelled, or over its limit of {limit:.0f} minutes)", serious=True)
        except Exception as e:
            run.problem(f"The run crashed: {type(e).__name__}: {e}", traceback.format_exc().splitlines()[-25:], serious=True)
        signal.alarm(0)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)     # let the email go out
        sent = run.report(args.email or cfg.get("email", "problems"))
        for old in sorted(LOGS.glob("weekly-*.log"))[:-KEEP_LOGS]:
            old.unlink(missing_ok=True)
    finally:
        run.log_file.close()
    return 1 if run.serious or stopped or not sent else 0


if __name__ == "__main__":
    sys.exit(main())
