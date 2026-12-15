#!/usr/bin/env python3
"""
pullback_trigger_test.py -- RUNNING TEST "pullback trigger" (Test 6). Started 2026-12-15.

Question: when the final analyst says WAIT with a trigger "pullback holding $X", would a LIMIT BUY
at $X (filled when the price touches it) do better than what the system really does (judge the
name again later)? Tests 3-5 only cover "close above $X" (breakout) triggers; pullback triggers
were taken out of them on 2026-12-12. This is a PERMANENT test: it keeps running after the
decision as a champion/challenger monitor (rolling last 20 CALM events in every report).
Full description, start date, pass rule: tests/running tests/pullback trigger/README.txt

Commands (from the repo root C:\\Users\\marti\\trading_agent; quote the path, it has spaces):
  python "tests/running tests/pullback trigger/pullback_trigger_test.py" nightly    rebuild + report
  python "tests/running tests/pullback trigger/pullback_trigger_test.py" report

Every night (22:45 task \\Trading\\scan_daily_update, action 3, launcher scan_shadow_breakout.py)
the table is REBUILT from the tracker (scan_tracking_bubble_watch, bubble rescues excluded):
  one EVENT per WAIT whose trigger reads "pullback holding ... $X" (a repeat WAIT of the same
  ticker while an event's window is still live belongs to that event). Window: 14 calendar days
  (~10 sessions) after the scan. Arms, all with the tracker's stop / target / planned close
  (Test 3's exit engine):
    T  RULE: limit buy at X on the first session whose low reaches X (at the open if it opens below)
    B  context: buy at the scan price
    H  context: buy at the close of the first session that touches X and closes at or above it
    REAL what the system did: its first BUY of the ticker inside the window (tracker gain), else 0

Reads only: data/scan_tracking.db and daily prices from Yahoo.
Writes only: data/running_tests.db, table pullback_trigger.
Log: logs/pullback_trigger_test.log
"""
import argparse
import logging
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "repo_paths.py").exists())
T3_DIR = ROOT / "tests" / "running tests" / "early entry on wait"
for _p in (str(ROOT), str(T3_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DB_PATH = ROOT / "data" / "running_tests.db"
TRACKING_DB = ROOT / "data" / "scan_tracking.db"
LOG_FILE = ROOT / "logs" / "pullback_trigger_test.log"
TABLE = "pullback_trigger"

# ---------------------------------------------------------------- fixed on 2026-12-15, do not tune
START_DATE = "2026-12-16"      # first out-of-sample scan day; earlier events = BACKFILL
WINDOW_DAYS = 14               # same window as Test 3
SANITY_PCT = 20.0              # a level further than this from the scan price is a mis-parse
MIN_EVENTS = 20                # fully closed out-of-sample CALM events before deciding
MIN_EDGE_PTS = 1.0             # T minus REAL per event (no trade = 0), CALM, out-of-sample
MIN_WIN_PCT = 55.0             # win rate of T's filled trades, CALM, out-of-sample
ROLLING_N = 20                 # the permanent monitor: last N closed CALM events

log = logging.getLogger("pullback_trigger_test")


# ------------------------------------------------------------------------------- parsing
def parse_pullback(reason):
    """Level X of a 'trigger: pullback holding ... $X' clause, else None. Skips 'MA20' etc.:
    'MA20 $403.49 (EUR 374.04)' gives 403.49, '2,920p (EUR 33.5)' gives 2920 (pence, like the price)."""
    if not reason:
        return None
    i = reason.lower().rfind("trigger:")
    if i < 0:
        return None
    clause = reason[i + len("trigger:"):].strip()
    if not clause.lower().startswith("pullback"):
        return None
    # order: dollars, then pence (UK names quote pence first, EUR conversion in brackets), then euro
    m = (re.search(r"\$([\d,]+\.?\d*)", clause) or re.search(r"([\d,]+\.?\d*)\s*p\b", clause)
         or re.search(r"(?:€|EUR\s*)([\d,]+\.?\d*)", clause))
    return float(m.group(1).replace(",", "")) if m else None


def load_events(tracking_db=TRACKING_DB):
    """Pullback-trigger WAIT events (one per run) and the system's BUY rows."""
    with sqlite3.connect(tracking_db) as c:
        w = pd.read_sql("SELECT * FROM scan_tracking_bubble_watch WHERE final_verdict LIKE 'WAIT%' "
                        "AND (selection_group IS NULL OR selection_group NOT LIKE '%RESCUE%') "
                        "ORDER BY scan_date, ticker", c)
        buys = pd.read_sql("SELECT scan_date, ticker, entry, gain_pct, sp500_gain_pct, outcome "
                           "FROM scan_tracking_bubble_watch WHERE final_verdict LIKE 'BUY%'", c)
    w["level"] = w.final_verdict_reason.map(parse_pullback)
    w = w[w.level.notna() & w.entry.notna()]
    w = w[(w.level / w.entry - 1).abs() * 100 <= SANITY_PCT]
    events, live = [], {}
    for _, r in w.iterrows():
        end = (date.fromisoformat(r.scan_date) + timedelta(days=WINDOW_DAYS)).isoformat()
        if r.ticker in live and r.scan_date <= live[r.ticker]:
            continue                                   # repeat WAIT inside a live event
        live[r.ticker] = end
        e = r.to_dict()
        e["window_end"] = end
        events.append(e)
    return events, buys


# ----------------------------------------------------------------------------- the arms
def first_touch(win, level):
    """(date, fill) of the first bar whose low reaches level; fill at the open if below."""
    for ix, bar in win.iterrows():
        if bar["Low"] <= level:
            return ix, float(min(level, bar["Open"]))
    return None, None


def first_hold(win, level):
    """(date, close) of the first bar that touches level and closes at or above it."""
    for ix, bar in win.iterrows():
        if bar["Low"] <= level and bar["Close"] >= level:
            return ix, float(bar["Close"])
    return None, None


def score_event(e, df, spx, buys, t3):
    df = t3.completed_bars(df)
    win = df[(df.index > pd.Timestamp(e["scan_date"])) & (df.index <= pd.Timestamp(e["window_end"]))]
    over = len(df) > 0 and df.index[-1] >= pd.Timestamp(e["window_end"])
    o = {k: e.get(k) for k in ("scan_date", "ticker", "sector", "strategy_type", "stretch_label",
                               "level", "stop", "target", "window_end")}
    o["scan_price"] = e["entry"]
    o["dist_pct"] = round((e["level"] / e["entry"] - 1) * 100, 2)
    o["window_over"] = int(over)
    b = t3.arm_result("B", df, spx, e["scan_date"], e["entry"], e)
    o.update(B_pct=b.get("B_pct"), B_outcome=b.get("B_outcome"))
    d, fill = first_touch(win, e["level"])
    if d is not None:
        t = t3.arm_result("T", df, spx, d.strftime("%Y-%m-%d"), fill, e)
        o.update(status="FILLED", T_date=d.strftime("%Y-%m-%d"), T_entry=round(fill, 4),
                 T_pct=t.get("T_pct"), T_outcome=t.get("T_outcome"), T_spx_pct=t.get("T_spx_pct"))
    else:
        o["status"] = "NOT_FILLED" if over else "WAITING"
    d, close = first_hold(win, e["level"])
    if d is not None:
        h = t3.arm_result("H", df, spx, d.strftime("%Y-%m-%d"), close, e)
        o.update(H_pct=h.get("H_pct"), H_outcome=h.get("H_outcome"))
    rb = buys[(buys.ticker == e["ticker"]) & (buys.scan_date > e["scan_date"])
              & (buys.scan_date <= e["window_end"])].sort_values("scan_date")
    o["real_bought"] = int(len(rb) > 0)
    o["real_pct"] = float(rb.gain_pct.iloc[0]) if len(rb) and pd.notna(rb.gain_pct.iloc[0]) else None
    o["real_closed"] = int(len(rb) > 0 and pd.notna(rb.outcome.iloc[0]))
    # fully closed: window over, and T's trade (if any) and the system's buy (if any) have exited
    o["closed"] = int(over and (o["status"] != "FILLED" or bool(o.get("T_outcome")))
                      and (not o["real_bought"] or bool(o["real_closed"])))
    o["period"] = "TEST" if e["scan_date"] >= START_DATE else "BACKFILL"
    return o


def rebuild(db_path=DB_PATH, tracking_db=TRACKING_DB, px=None):
    import ab_early_entry_wait as t3
    events, buys = load_events(tracking_db)
    if not events:
        log.info("no pullback-trigger events yet")
        return pd.DataFrame()
    if px is None:
        start = (date.fromisoformat(min(e["scan_date"] for e in events)) - timedelta(days=10)).isoformat()
        px = t3.download([e["ticker"] for e in events] + ["^GSPC"], start)
    spx = px.get("^GSPC")
    rows = []
    for e in events:
        df = px.get(e["ticker"])
        if df is None or df.empty:
            log.warning("%s: no prices", e["ticker"])
            continue
        rows.append(score_event(e, df, spx, buys, t3))
    t = pd.DataFrame(rows)
    t["built_at"] = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(db_path) as c:
        t.to_sql(TABLE, c, if_exists="replace", index=False)
    log.info("rebuilt %s: %d events (%d out-of-sample)", TABLE, len(t), int((t.period == "TEST").sum()))
    return t


# ----------------------------------------------------------------------------- the report
def per_event(s):
    """Average per event with 'no trade' counted as 0."""
    return float(s.fillna(0).mean()) if len(s) else float("nan")


def block(name, g):
    if g.empty:
        print(f"  {name}: no events")
        return
    filled = g[g.status == "FILLED"]
    print(f"  {name}: {len(g)} events ({int(g.closed.sum())} fully closed) | touched {len(filled)}"
          f" | median level {g.dist_pct.median():+.1f}% from the scan price")
    for arm, lab in (("T_pct", "T  RULE limit buy at the level"), ("B_pct", "B  buy at the scan price"),
                     ("H_pct", "H  buy on the close that holds"), ("real_pct", "REAL what the system did")):
        s = g[arm] if arm in g else pd.Series(dtype=float)
        tr = s.dropna()
        print(f"     {lab:32} per event {per_event(s):+.2f}% | trades {len(tr)} | win "
              f"{(100 * (tr > 0).mean() if len(tr) else 0):.0f}%")


def verdict(t):
    """Pass rule on fully closed out-of-sample CALM events -> (passed or None, reasons)."""
    g = t[(t.period == "TEST") & (t.stretch_label == "CALM") & (t.closed == 1)].sort_values("scan_date")
    n = len(g)
    if n < MIN_EVENTS:
        return None, [f"{n} of {MIN_EVENTS} fully closed out-of-sample CALM events - too early"]
    diff = g.T_pct.fillna(0) - g.real_pct.fillna(0)
    tr = g.T_pct.dropna()
    win = 100 * (tr > 0).mean() if len(tr) else 0
    half = n // 2
    h1, h2 = diff.iloc[:half].mean(), diff.iloc[half:].mean()
    checks = [(diff.mean() >= MIN_EDGE_PTS, f"T minus REAL {diff.mean():+.2f} pts per event (need >= +{MIN_EDGE_PTS})"),
              (win >= MIN_WIN_PCT, f"T win rate {win:.0f}% (need >= {MIN_WIN_PCT:.0f}%)"),
              (h1 > 0 and h2 > 0, f"edge in both halves {h1:+.2f} / {h2:+.2f} (need both > 0)")]
    return all(ok for ok, _ in checks), [("OK   " if ok else "FAIL ") + txt for ok, txt in checks]


def report(db_path=DB_PATH):
    with sqlite3.connect(db_path) as c:
        try:
            t = pd.read_sql(f"SELECT * FROM {TABLE}", c)
        except Exception:
            print("no table yet - run nightly first")
            return
    for col in ("T_pct", "H_pct", "real_pct"):
        if col not in t:
            t[col] = np.nan
    print(f"\n=== RUNNING TEST 6: pullback trigger (limit buy at the level) | out-of-sample from {START_DATE} ===")
    print(f"    status: {t.status.value_counts().to_dict()}  (returns per event, no trade = 0; open trades at the last close)")
    for per in ("BACKFILL", "TEST"):
        p = t[t.period == per]
        print(f"\n-- {per}")
        block("CALM      ", p[p.stretch_label == "CALM"])
        block("STRETCHED ", p[p.stretch_label != "CALM"])
    ok, reasons = verdict(t)
    state = "PASS" if ok else ("FAIL" if ok is False else "RUNNING")
    print(f"\n  DECISION (CALM, out-of-sample) {state}:")
    for r in reasons:
        print("    " + r)
    roll = t[(t.stretch_label == "CALM") & (t.closed == 1)].sort_values("scan_date").tail(ROLLING_N)
    if len(roll):
        d = roll.T_pct.fillna(0) - roll.real_pct.fillna(0)
        print(f"  MONITOR last {len(roll)} closed CALM events (any period): T {per_event(roll.T_pct):+.2f}% "
              f"vs REAL {per_event(roll.real_pct):+.2f}% -> T minus REAL {d.mean():+.2f} pts")


def setup_logging():
    LOG_FILE.parent.mkdir(exist_ok=True)
    if log.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for h in (logging.FileHandler(LOG_FILE, encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


def main(argv=None):
    ap = argparse.ArgumentParser(description="Running test 6: pullback trigger (tests/running tests/pullback trigger/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    sub.add_parser("report")
    ap.add_argument("--db", default=str(DB_PATH), help=argparse.SUPPRESS)   # tests only
    args = ap.parse_args(argv)
    os.chdir(ROOT)
    setup_logging()
    if args.cmd == "nightly":
        rebuild(args.db)
    report(args.db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
