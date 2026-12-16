"""One run at a time.

Anything that writes to data/, dashboard/ or .pages/ takes the same lock (data/.run.lock), whoever
starts it and on whichever node: weekly.py, publish_pages.sh, pipeline.py update|harmonize|dashboard|run
and the pull scripts. The operating system drops the lock when its owner exits, even if it was killed,
so there is never a stale lock to delete.

    with run_lock("weekly.py"):  ...                  # raises Locked if somebody else is running
    python -m fludash.lock -- bash publish_pages.sh   # run a command while holding the lock

Commands started while the lock is held see FLUDASH_LOCKED and do not take it again.
Standard library only, so it works (and can be reported on) even when pandas does not.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import getpass
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK_FILE = Path(os.environ.get("FLUDASH_DATA", ROOT / "data")) / ".run.lock"
HELD = "FLUDASH_LOCKED"


class Locked(RuntimeError):
    """Somebody else is running."""


@contextlib.contextmanager
def run_lock(what: str, wait: float = 0):
    """Hold the lock for the `with` block. wait: seconds to keep trying before raising Locked."""
    if os.environ.get(HELD):
        yield
        return
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "a+") as f:
        give_up = time.monotonic() + wait
        while True:
            try:
                fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)   # POSIX lock: holds across nodes on GPFS
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() >= give_up:
                    f.seek(0)
                    who = f.read().strip() or "unknown"
                    raise Locked(f"another run is in progress ({who})") from None
                time.sleep(min(10, max(0.1, give_up - time.monotonic())))
        f.seek(0)
        f.truncate()
        f.write(f"{what}, user {getpass.getuser()}, host {socket.gethostname()}, pid {os.getpid()}, "
                f"since {dt.datetime.now():%Y-%m-%d %H:%M}")
        f.flush()
        os.environ[HELD] = str(os.getpid())
        try:
            yield
        finally:
            os.environ.pop(HELD, None)
            f.seek(0)
            f.truncate()


def main(argv=None) -> int:
    cmd = list(sys.argv[1:] if argv is None else argv)
    if cmd[:1] == ["--"]:
        cmd = cmd[1:]
    if not cmd:
        print("usage: python -m fludash.lock -- command [args]", file=sys.stderr)
        return 2
    try:
        with run_lock(" ".join(Path(c).name if "/" in c else c for c in cmd)):
            return subprocess.call(cmd)
    except Locked as e:
        print(f"{e}; try again when it has finished", file=sys.stderr)
        return 75


if __name__ == "__main__":
    sys.exit(main())
