#!/usr/bin/env python3
"""
pipeline/auto_update.py -- keeps the data fresh on a Mac, without anyone starting it (2026-12-19)

The 16:00 automatic run lives on the Windows PC (Task Scheduler) and data/ is not in git, so a second
computer only has what it downloads itself. This script is started by macOS every 30 minutes and does
nothing unless the data is older than the last of these two moments, Monday to Friday:

  16:00 Dublin      same time as the Windows run
  16:30 New York    half an hour after the US close (21:30 Dublin): full-day prices and volumes

So a Mac that was asleep or off at those times catches up within 30 minutes of being used again.
It runs run_pipeline.sh only: the macro report and /scan still need Claude.

    python3 pipeline/auto_update.py --install      switch it on (once, from the Terminal)
    python3 pipeline/auto_update.py --status       is it on, how old is the data
    python3 pipeline/auto_update.py --now          let macOS run it now, even if the data is fresh (a test)
    python3 pipeline/auto_update.py --uninstall    switch it off
    python3 pipeline/auto_update.py                what macOS starts: check, and run if needed

Log: logs/auto_update.log
"""

import argparse
import json
import os
import plistlib
import socket
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from time import sleep
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.tradingagent.dailypipeline"      # same name as the old plist, so installing replaces it
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = ROOT / "logs" / "auto_update.log"
STATE = ROOT / "data" / "auto_update.json"
# first, middle and last files a full run writes: the data is as old as the oldest of them
FILES = [ROOT / "data" / n for n in ("market_data.json", "sector_rotation.json", "watchlist_ranked.json")]
CHECKPOINTS = [(ZoneInfo("Europe/Dublin"), time(16, 0)), (ZoneInfo("America/New_York"), time(16, 30))]
CHECK_EVERY = 30 * 60      # seconds
MAX_TRIES = 3              # per checkpoint, so a broken run is not repeated all day


def last_checkpoint(now: datetime) -> datetime:
    """The most recent weekday checkpoint at or before `now` (aware datetimes)."""
    past = []
    for tz, at in CHECKPOINTS:
        local = now.astimezone(tz)
        for back in range(5):
            day = local.date() - timedelta(days=back)
            t = datetime.combine(day, at, tz)
            if day.weekday() < 5 and t <= local:
                past.append(t)
                break
    return max(past)


def data_time(files=None) -> datetime | None:
    """When the data was last fully rebuilt; None when a file is missing."""
    try:
        return datetime.fromtimestamp(min(os.path.getmtime(f) for f in (files or FILES)), timezone.utc)
    except OSError:
        return None


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def online() -> bool:
    try:
        socket.create_connection(("query1.finance.yahoo.com", 443), timeout=8).close()
        return True
    except OSError:
        return False


def notify(text: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", f'display notification "{text}" with title "Trading-Agent"'],
                       capture_output=True)


def say(text: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M}  {text}", flush=True)


def check_and_run(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    due, have, state = last_checkpoint(now), data_time(), load_state()
    if state.get("run_now"):
        due = now.replace(second=0, microsecond=0)            # --now: treat the data as old, once
        STATE.unlink()
    elif have is not None and have >= due:
        return 0                                              # fresh: stay silent
    tries = state.get("tries", 0) if state.get("checkpoint") == due.isoformat() else 0
    if tries >= MAX_TRIES:
        return 0
    if not online():
        say("data is old but there is no internet: next check in 30 minutes")
        return 0
    say(f"data from {have.astimezone():%a %d %b %H:%M}: updating" if have else "no data yet: updating")
    code = subprocess.run(["bash", "run_pipeline.sh"], cwd=ROOT).returncode
    if code == 3:
        return 0                                              # someone else is running it: not a failed try
    STATE.write_text(json.dumps({"checkpoint": due.isoformat(), "tries": tries + 1}))
    have = data_time()
    if have is not None and have >= due:
        say("data updated")
        notify("Data updated. Macro report and scan still to run.")
        return 0
    say(f"update not complete (try {tries + 1} of {MAX_TRIES}), see above")
    notify("Data update not complete: see logs/auto_update.log")
    return 1


def plist() -> dict:
    """What macOS needs to know. The PATH starts with the python used to install, because macOS does
    not read the Terminal's settings: without it, it would pick a python with no pandas."""
    return {"Label": LABEL,
            "ProgramArguments": [sys.executable, str(Path(__file__).resolve())],
            "WorkingDirectory": str(ROOT),
            "EnvironmentVariables": {"PATH": f"{Path(sys.executable).parent}:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                                     "PYTHONUNBUFFERED": "1"},
            "StartInterval": CHECK_EVERY, "RunAtLoad": True,
            "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG)}


def launchctl(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install() -> int:
    try:
        import pandas, requests, yfinance  # noqa: F401,E401
    except ImportError as e:
        print(f"This python ({sys.executable}) cannot run the pipeline: {e}. Nothing installed.")
        return 1
    LOG.parent.mkdir(exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")        # the old one, if any
    PLIST.write_bytes(plistlib.dumps(plist()))
    for _ in range(5):                                        # macOS needs a moment to drop the old one
        r = launchctl("bootstrap", f"gui/{os.getuid()}", str(PLIST))
        if r.returncode == 0:
            break
        sleep(1)
    if r.returncode:
        print(f"macOS refused it: {r.stderr.strip()}")
        return 1
    print("ON. macOS checks every 30 minutes and updates the data when it is old.")
    return status()


def run_now() -> int:
    STATE.write_text(json.dumps({"run_now": True}))
    r = launchctl("kickstart", f"gui/{os.getuid()}/{LABEL}")
    if r.returncode:
        STATE.unlink()
        print("Not switched on yet: run it with --install first.")
        return 1
    print(f"Started by macOS. It takes about 30 minutes. Follow it with: tail -f {LOG.relative_to(ROOT)}")
    return 0


def uninstall() -> int:
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    PLIST.unlink(missing_ok=True)
    print("OFF. The data is updated only when you run it yourself.")
    return 0


def status() -> int:
    on = launchctl("print", f"gui/{os.getuid()}/{LABEL}").returncode == 0
    have, due = data_time(), last_checkpoint(datetime.now(timezone.utc))
    print(f"  automatic update : {'ON' if on else 'OFF'}")
    print(f"  data from        : {have.astimezone():%a %d %b %H:%M}" if have else "  data from        : missing")
    print(f"  should be after  : {due.astimezone():%a %d %b %H:%M}  -> {'fresh' if have and have >= due else 'OLD'}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Keep the data fresh on a Mac")
    actions = {"install": install, "now": run_now, "status": status, "uninstall": uninstall}
    for name in actions:
        p.add_argument(f"--{name}", action="store_true")
    chosen = [n for n, on in vars(p.parse_args()).items() if on]
    if sys.platform != "darwin":
        print("This is for the Mac. On Windows the 16:00 task is already in Task Scheduler.")
        return 1
    return actions[chosen[0]]() if chosen else check_and_run()


if __name__ == "__main__":
    sys.exit(main())
