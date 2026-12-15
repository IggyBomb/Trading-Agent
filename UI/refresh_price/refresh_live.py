#!/usr/bin/env python3
"""
UI/refresh_price/refresh_live.py - re-price the open trades and upload them, every 15 minutes.

What the scheduled task \\Trading\\refresh_live runs during the trading day:
    0. close the trades editors asked to close (UI/exit_trade/apply_exits.py)
    1. re-price the OPEN rows of portfolio_human from yfinance (today's bar, still forming)
    2. rebuild build/dashboard/            (publishing/publish_dashboard.py, as the nightly does)
    3. upload api/data.json only           (UI/aws_loaders/load_prices.py)

The whole process, with a diagram: UI/refresh_price/README.txt

No CloudFront invalidation: with the 60-second cache it gains at most a minute, so it is not
worth spending part of the 1,000 free invalidations a month on. At night the 22:45 sync writes the
final close-of-day prices and the 23:00 task (after the picks reports) does the full upload
with an invalidation.

It does nothing outside its window, so the task may fire more often than needed:
    Mon-Fri, 08:00-21:30 laptop (Irish) time: the 09:00 CET European open to 30 minutes
    after the 16:00 New York close, so the last run catches the US closing bar,
    except 16:00-16:30, while the pre-session pipeline is already downloading from Yahoo.

Usage (from the repo root):
    python UI/refresh_price/refresh_live.py                      what the task runs
    python UI/refresh_price/refresh_live.py --force              run now, ignore the window
    python UI/refresh_price/refresh_live.py --force --dry-run    re-price and build, upload nothing
"""

import argparse
import logging
import subprocess
import sys
from datetime import datetime, time
from pathlib import Path

# The upload code stays in UI/aws_loaders/, shared with the nightly run: this folder only holds
# what belongs to the intraday refresh, so the loaders are imported from their own folder.
LOADERS = Path(__file__).resolve().parents[1] / "aws_loaders"
sys.path.insert(0, str(LOADERS))
from aws_common import ROOT, main  # noqa: E402
import load_prices  # noqa: E402

sys.path.insert(0, str(ROOT / "portfolio_human"))
import portfolio_human as ph  # noqa: E402

sys.path.insert(0, str(ROOT / "UI" / "exit_trade"))
import apply_exits  # noqa: E402

# Irish time = CET - 1h; New York closes at 21:00 here. The end is 21:40, not 21:30, so the
# task's 21:30 run (which starts a few seconds after the minute) is the last one, not skipped.
WINDOW = (time(8, 0), time(21, 40))
QUIET = (time(16, 0), time(16, 30))     # the 16:00 pre-session pipeline (~20-27 min)
PUBLISH = ROOT / "publishing" / "publish_dashboard.py"

log = logging.getLogger("refresh_live")


def why_skip(now):
    """None if a refresh should run now, else the reason it should not."""
    t = now.time()
    if now.weekday() >= 5:
        return "weekend"
    if not WINDOW[0] <= t < WINDOW[1]:
        return "outside 08:00-21:30"
    if QUIET[0] <= t < QUIET[1]:
        return "pre-session pipeline time"
    return None


def refresh(force=False, dry_run=False):
    skip = why_skip(datetime.now())
    if skip and not force:
        log.info("skipped: %s", skip)
        return 0

    # 0. EXIT TRADE requests from the dashboard become real closes. Never fatal: if AWS cannot be
    #    reached the exits simply wait for the next run, and the prices below still refresh.
    closed = 0
    try:
        closed = apply_exits.run(dry_run)
    except Exception as e:
        log.warning("exits not processed: %s", e)

    # 1. prices: the same function the nightly sync uses, open rows only
    conn = ph.open_db()
    try:
        n = ph.refresh_prices(conn, only_open=True)
    finally:
        conn.close()
    if not n and not closed:
        # Yahoo sent nothing (rate limit, network): the bucket keeps the last good file
        log.warning("no open row re-priced - nothing uploaded")
        return 1
    log.info("re-priced %d open row(s)%s", n, f", closed {closed} on request" if closed else "")

    # 2. build: a separate process, exactly as the nightly launcher runs it
    r = subprocess.run([sys.executable, str(PUBLISH)], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        log.error("publish_dashboard.py failed (exit %d):\n%s", r.returncode,
                  (r.stderr or r.stdout)[-2000:])
        return r.returncode

    # 3. upload the one file that changed
    return main(lambda: load_prices.load(dry_run))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="run even outside the trading window")
    ap.add_argument("--dry-run", action="store_true", help="re-price and build, upload nothing")
    a = ap.parse_args()
    # stdout only: the scheduled task appends it to logs\refresh_live_cron.log
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    sys.exit(refresh(a.force, a.dry_run))
