"""
common_utils.py — small helpers shared by many scripts.

Usage from another script:
    from common_utils import load_watchlist, keep_awake
    keep_awake()                 # first thing in a long scheduled script
    tickers = load_watchlist()
"""
import os
import sys
from config import WATCHLIST_PATH
import logging
log = logging.getLogger("common_utils")

# load_watchlist reads the watchlist file and returns a list of tickers.
def load_watchlist(path=WATCHLIST_PATH):
    # Stop with a clear message if the file isn't there
    if not os.path.exists(path):
        log.error("Watchlist file not found: %s", path)
        raise FileNotFoundError(path)
    tickers = []
    with open(path, encoding="utf-8") as list_file:
        for line in list_file:
            line = line.strip()
            if line:
                tickers.append(line)
    return tickers


# save_daily_copy keeps a dated copy of a file that gets overwritten every run
# (market_data.json, fundamental_data.json, scan_test_group.json), so past days
# can be read again. It never overwrites a copy and never stops the caller:
# any problem is logged as a warning and the run carries on.
#   first run of the day  -> <folder>/<name>_<day>.json
#   later runs, same day  -> <folder>/<name>_<day>_<HHMM>.json
#   identical content already saved for that day -> nothing new is written
def save_daily_copy(src_path, folder, day=None):
    import filecmp
    import shutil
    from datetime import datetime
    from pathlib import Path
    try:
        src = Path(src_path)
        folder = Path(folder)
        if not src.exists():
            log.warning("daily copy skipped: %s does not exist", src)
            return None
        day = day or datetime.now().strftime("%Y-%m-%d")
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob(f"{src.stem}_{day}*{src.suffix}"):
            if filecmp.cmp(src, old, shallow=False):
                log.info("daily copy: %s already saved as %s", src.name, old.name)
                return old
        dest = folder / f"{src.stem}_{day}{src.suffix}"
        if dest.exists():
            dest = folder / f"{src.stem}_{day}_{datetime.now():%H%M}{src.suffix}"
        n = 2
        while dest.exists():                     # two runs in the same minute
            dest = folder / f"{src.stem}_{day}_{datetime.now():%H%M}_{n}{src.suffix}"
            n += 1
        shutil.copy2(src, dest)
        log.info("daily copy saved: %s", dest)
        return dest
    except Exception as e:
        log.warning("daily copy of %s failed (%s) - run continues", src_path, e)
        return None


# keep_awake tells Windows not to sleep while the calling script runs.
# A PC woken by Task Scheduler goes back to sleep after ~2 minutes unless a
# running program asks it not to. Released automatically when the script ends.
def keep_awake():
    if sys.platform != "win32":
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


