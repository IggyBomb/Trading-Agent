#!/usr/bin/env python3
"""
UI/exit_trade/apply_exits.py - close the trades that editors asked to close on the dashboard.

PART 2 of EXIT TRADE (read UI/exit_trade/README.txt). An editor pressing EXIT TRADE only leaves
a PENDING request in AWS (table PK "PORTFOLIO#<name>", SK "TRADE#<id>"). This script, which runs
on your laptop, turns each request into a real close in portfolio_human:

    1. read the requests that are PENDING
    2. find the trade; it must still be OPEN in your database
    3. price the EXACT MINUTE of the click with yfinance (1-minute bars; 5-minute bars for a
       request older than a week)
    4. claim the request (PENDING -> APPLYING, so a click on Cancel exit cannot race it)
    5. close_position(): the same function as `portfolio_human.py close`, with that price/day
    6. mark the request APPLIED, or REJECTED with the reason

It never decides to close a trade by itself and never touches a trade nobody asked to close.
A request it cannot price YET (the data has not caught up with the click) stays PENDING and is
tried again at the next run; one that can never be priced (a market holiday, a gap) is REJECTED
and the trade stays open, with the reason shown on the dashboard.

Run it (from the repo root):
    python UI/exit_trade/apply_exits.py --list       what is in the exits table (read only)
    python UI/exit_trade/apply_exits.py --dry-run    prices each request, changes nothing
    python UI/exit_trade/apply_exits.py              apply them

It runs by itself at the start of the 15-minute refresh (UI/refresh_price/refresh_live.py) and as
the first step of the 22:45 nightly launcher.
"""

import argparse
import json
import logging
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "UI" / "aws_loaders"))     # aws_common: config + the CLI check
sys.path.insert(0, str(ROOT / "portfolio_human"))
import portfolio_human as ph  # noqa: E402
from aws_common import LoaderError, load_config, require_cli  # noqa: E402

log = logging.getLogger("apply_exits")

WAIT = pd.Timedelta(hours=3)     # how long a request may wait for the price data to catch up
SETTLE = pd.Timedelta(minutes=30)  # after this, "no newer bar" means the session ended, not Yahoo lag
ONE_MIN_DAYS = 7                 # Yahoo keeps 1-minute bars for about 8 days
FIVE_MIN_DAYS = 58               # and 5-minute bars for 60


# ------------------------------------------------------------------ the price at the click

def fetch_bars(ticker, minutes):
    """Intraday bars of one ticker as a DataFrame (index = bar START, in the exchange's own
    time zone; columns Open/Close), or None if Yahoo gave nothing."""
    import yfinance as yf
    period = "7d" if minutes == 1 else "58d"
    try:
        df = yf.Ticker(ticker).history(period=period, interval=f"{minutes}m", auto_adjust=False)
    except Exception as e:                      # rate limit, no network
        log.warning("yfinance failed for %s (%sm): %s", ticker, minutes, e)
        return None
    if df is None or df.empty:
        return None
    return df[["Open", "Close"]].dropna()


def price_at(bars, click, minutes, now):
    """The first price at or after `click` - never one from before it, so nobody can exit at
    a price the market had already left behind.

    Returns (state, price, price_time):
      ("ok", price, time)   the Close of the bar that holds the click (its last trade, at the
                            end of that bar); if nothing traded in that bar, the Open of the
                            next bar, as long as it starts soon after the click
      ("wait", ...)         Yahoo has not got past the click yet: try again later
      ("none", ...)         there never was a price there (holiday, trading halt, a long gap)
      ("error", ...)        Yahoo returned nothing: try again later
    """
    if bars is None or bars.empty:
        return "error", None, None
    step = pd.Timedelta(minutes=minutes)
    tol = pd.Timedelta(minutes=10 if minutes == 1 else 20)
    click = click.tz_convert(bars.index.tz)           # the exchange's own clock and date
    bucket = click.floor(f"{minutes}min")            # start of the bar that holds the click
    later = bars[bars.index > bucket]                # bars that start after that one

    if bucket in bars.index:
        # Yahoo also returns the bar that is still forming, whose Close is not final yet.
        # It is final once a newer bar exists, or long after the click (the session ended).
        if later.empty and now - click < SETTLE:
            return "wait", None, None
        return "ok", float(bars.loc[bucket, "Close"]), bucket + step

    if later.empty:                                  # Yahoo has not reached the click yet
        return ("wait" if now - click < WAIT else "none"), None, None
    first = later.index[0]
    if first - click > tol:                          # no trading soon after the click
        return "none", None, None
    return "ok", float(later.iloc[0]["Open"]), first


def find_price(item, fetch, now, cache):
    """(state, price, price_time, method) for one request, trying the right bar size."""
    click = pd.Timestamp(item["requested_at"])
    if click.tzinfo is None:
        click = click.tz_localize("UTC")
    age = now - click
    if age <= pd.Timedelta(days=ONE_MIN_DAYS):
        minutes, method = 1, "1-minute bar"
    elif age <= pd.Timedelta(days=FIVE_MIN_DAYS):
        minutes, method = 5, "5-minute bar"
    else:
        return "none", None, None, "request older than the intraday data Yahoo keeps"
    key = (item["ticker"], minutes)
    if key not in cache:
        cache[key] = fetch(item["ticker"], minutes)
    state, price, bar = price_at(cache[key], click, minutes, now)
    return state, price, bar, method


# ------------------------------------------------------------------------ AWS (via the CLI)

def _av(v):
    """A python value as a DynamoDB attribute."""
    if v is None:
        return {"NULL": True}
    if isinstance(v, bool):
        return {"BOOL": v}
    if isinstance(v, (int, float)):
        return {"N": str(v)}
    if isinstance(v, str):
        return {"S": v}
    if isinstance(v, list):
        return {"L": [_av(x) for x in v]}
    return {"M": {k: _av(x) for k, x in v.items()}}


def _py(a):
    """A DynamoDB attribute as a python value."""
    if "S" in a:
        return a["S"]
    if "N" in a:
        n = float(a["N"])
        return int(n) if n.is_integer() and "." not in a["N"] else n
    if "BOOL" in a:
        return a["BOOL"]
    if "NULL" in a:
        return None
    if "L" in a:
        return [_py(x) for x in a["L"]]
    if "M" in a:
        return {k: _py(x) for k, x in a["M"].items()}
    return None


class AwsError(Exception):
    pass


class AwsStore:
    """The exits table, through the AWS CLI (the keys are the same profile the loaders use)."""

    def __init__(self, cfg, table, portfolio):
        self.cfg, self.table, self.pk = cfg, table, f"PORTFOLIO#{portfolio}"

    def _call(self, op, request):
        # The request goes in a file: `file://` avoids every quoting problem with JSON on Windows.
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(request, f)
        try:
            cmd = ["aws", "dynamodb", op, "--cli-input-json", "file://" + Path(f.name).as_posix(),
                   "--output", "json"]
            if self.cfg.get("profile"):
                cmd += ["--profile", self.cfg["profile"]]
            if self.cfg.get("region"):
                cmd += ["--region", self.cfg["region"]]
            r = subprocess.run(cmd, capture_output=True, text=True)
        finally:
            Path(f.name).unlink(missing_ok=True)
        if r.returncode:
            raise AwsError(r.stderr.strip() or f"aws dynamodb {op} failed")
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def items(self):
        out = self._call("query", {"TableName": self.table, "KeyConditionExpression": "PK = :pk",
                                   "ExpressionAttributeValues": {":pk": {"S": self.pk}}})
        return sorted(({k: _py(a) for k, a in i.items()} for i in out.get("Items", [])),
                      key=lambda x: x.get("requested_at") or "")

    def _update(self, item, expr, values, names, cond):
        self._call("update-item", {
            "TableName": self.table, "Key": {"PK": {"S": self.pk}, "SK": {"S": f"TRADE#{item['trade_id']}"}},
            "UpdateExpression": expr, "ConditionExpression": cond,
            "ExpressionAttributeNames": names, "ExpressionAttributeValues": {k: _av(v) for k, v in values.items()}})

    def move(self, item, from_status, to_status, extra=None, event=None):
        """Change the status only if it is still `from_status`. False if someone else got there
        first (the editor cancelled, say): the caller then leaves the request alone."""
        extra = extra or {}
        sets = ["#s = :to", "history = list_append(if_not_exists(history, :none), :ev)"]
        values = {":to": to_status, ":from": from_status, ":none": [],
                  ":ev": [{"at": pd.Timestamp.now(tz="UTC").isoformat(), "action": event or to_status, "by": "laptop"}]}
        for i, (k, v) in enumerate(extra.items()):
            sets.append(f"{k} = :x{i}")
            values[f":x{i}"] = v
        try:
            self._update(item, "SET " + ", ".join(sets), values, {"#s": "status"}, "#s = :from")
        except AwsError as e:
            if "ConditionalCheckFailed" in str(e):
                return False
            raise
        return True


# ------------------------------------------------------------------------------ the work

def _daily(tickers, start):
    return ph.download(tickers, start)


def apply(store, conn, fetch=fetch_bars, daily_fetch=_daily, now=None, dry_run=False):
    """Process every request once. Returns a Counter: applied / rejected / waiting / skipped."""
    now = now or pd.Timestamp.now(tz="UTC")
    done, cache = Counter(), {}
    items = store.items()

    # A request left APPLYING means the laptop stopped between claiming it and finishing (power
    # cut, crash). The note written by close_position carries the request's time, so the
    # database says which half-way it was: closed -> APPLIED, still open -> try again.
    stuck = [i for i in items if i.get("status") == "APPLYING"]
    for it in stuck:
        row = conn.execute(f"SELECT * FROM {ph.TABLE} WHERE id = ?", (it["trade_id"],)).fetchone()
        if row and row["status"] == "CLOSED" and it["requested_at"] in (row["exit_note"] or ""):
            log.info("trade %s: was closed but not marked; marking APPLIED", it["trade_id"])
            if not dry_run:
                store.move(it, "APPLYING", "APPLIED", {"exit_price": row["exit_price"], "exit_day": row["exit_date"]})
            done["applied"] += 1
        else:
            log.info("trade %s: claimed but never closed; back to PENDING", it["trade_id"])
            if not dry_run:
                store.move(it, "APPLYING", "PENDING", event="RELEASED")

    if stuck and not dry_run:
        items = store.items()          # the released ones are PENDING again: handle them now

    for it in [i for i in items if i.get("status") == "PENDING"]:
        tid, tk = it["trade_id"], it["ticker"]

        def reject(why):
            log.warning("trade %s %s: REJECTED - %s", tid, tk, why)
            if not dry_run:
                store.move(it, "PENDING", "REJECTED", {"result_note": why})
            done["rejected"] += 1

        row = conn.execute(f"SELECT * FROM {ph.TABLE} WHERE id = ?", (tid,)).fetchone()
        if row is None:
            reject("that trade is not in the portfolio")
            continue
        if row["status"] != "OPEN":
            reject(f"the trade is already {row['status'].lower()}")
            continue

        state, price, bar, method = find_price(it, fetch, now, cache)
        if state in ("wait", "error"):
            log.info("trade %s %s: price not available yet (%s) - will retry", tid, tk, state)
            done["waiting"] += 1
            continue
        if state == "none":
            reject("no market price at that time (a holiday, or no trading then)")
            continue

        day = bar.strftime("%Y-%m-%d")                         # the exchange's own date
        at = pd.Timestamp(it["requested_at"]).tz_convert(bar.tz).strftime("%H:%M")
        who = it.get("by_name") or it.get("by_email") or "an editor"
        note = f"EXIT TRADE by {who} at {at} ({method}) [exit-req {it['requested_at']}]"
        if dry_run:
            log.info("DRY RUN trade %s %s: would close at %.4f on %s - %s", tid, tk, price, day, note)
            done["skipped"] += 1
            continue

        if not store.move(it, "PENDING", "APPLYING"):          # cancelled while we priced it
            log.info("trade %s %s: no longer pending (cancelled?) - left alone", tid, tk)
            done["skipped"] += 1
            continue
        try:
            closed = ph.close_position(conn, tid, price, day, note, fetch=daily_fetch)
        except SystemExit as e:                                # close_position's own refusals
            conn.rollback()
            store.move(it, "APPLYING", "REJECTED", {"result_note": str(e)})
            log.warning("trade %s %s: REJECTED - %s", tid, tk, e)
            done["rejected"] += 1
            continue
        except Exception:
            conn.rollback()
            log.exception("trade %s %s: close failed, putting the request back", tid, tk)
            store.move(it, "APPLYING", "PENDING", event="RELEASED")
            done["waiting"] += 1
            continue
        if not store.move(it, "APPLYING", "APPLIED", {"exit_price": float(price), "exit_day": day,
                                                      "price_method": method, "bar_time": bar.isoformat(),
                                                      "return_pct": closed["pct"]}):
            # The trade IS closed in the database; only the request's record could not be
            # updated (someone changed it meanwhile). Say so instead of failing silently.
            log.warning("trade %s %s: closed, but the exit request could not be marked APPLIED", tid, tk)
        log.info("trade %s %s: CLOSED at %.4f on %s (%s)", tid, tk, price, day, method)
        done["applied"] += 1
    return done


def run(dry_run=False):
    """What the 15-minute refresh and the launcher call. Returns the number of trades closed.
    Raises LoaderError / AwsError when AWS cannot be reached; the callers log it and carry on."""
    require_cli()
    cfg = load_config()
    ex = cfg.get("exits") or {}
    if not ex.get("table"):
        raise LoaderError('no exits table in secrets/aws.json: add  "exits": {"table": "<name>", "portfolio": "main"}')
    store = AwsStore(cfg, ex["table"], ex.get("portfolio", "main"))
    conn = ph.open_db()
    try:
        done = apply(store, conn, dry_run=dry_run)
    finally:
        conn.close()
    if done:
        log.info("exits: %s", ", ".join(f"{n} {k}" for k, n in sorted(done.items())))
    return done["applied"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="show the requests in the exits table and stop")
    ap.add_argument("--dry-run", action="store_true", help="price each request, change nothing")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, force=True,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        if a.list:
            require_cli()
            cfg = load_config()
            ex = cfg.get("exits") or {}
            for i in AwsStore(cfg, ex["table"], ex.get("portfolio", "main")).items():
                print(f"{i.get('status'):9} trade {i['trade_id']:>4} {i['ticker']:8} {i['requested_at']}  "
                      f"by {i.get('by_name') or i.get('by_email')}  {i.get('result_note') or ''}")
            return 0
        run(a.dry_run)
        return 0
    except (LoaderError, AwsError, KeyError) as e:
        log.error("exits not processed: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
