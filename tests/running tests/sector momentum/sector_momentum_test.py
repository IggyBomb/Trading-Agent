#!/usr/bin/env python3
"""
sector_momentum_test.py -- RUNNING TEST "sector momentum". Started 2026-12-15.

Question: would the composite score pick better stocks if it gave +5 points to stocks whose
sector ETF is among the strongest over the last 21 sessions, and -5 to those in the weakest?
It is a SHADOW test: the real composite (pipeline/watchlist_ranker.py) is never changed. If the
test passes, adding the points needs the user's OK.
Full description, start date, pass rule and purpose: tests/running tests/sector momentum/README.txt

Commands (from the repo root C:\\Users\\marti\\trading_agent; quote the path, it has spaces):
  python "tests/running tests/sector momentum/sector_momentum_test.py" nightly     rebuild + short report
  python "tests/running tests/sector momentum/sector_momentum_test.py" report [--horizon 10]

Every night (22:45 task \\Trading\\scan_daily_update, action 3, launcher scan_shadow_breakout.py,
after universe_log) the table is REBUILT from scratch:
  1. every stock the universe log scored on each day, with that day's composite (version A);
  2. its sector ETF (US names -> US sector ETF, European names -> European sector ETF, same map
     as the "stock move vs etf" test) and the ETF's 21-session return up to the last close
     BEFORE that day (what the 16:45 scan could have known);
  3. the ETFs are ranked that day, US and European separately: top third -> +5 points (TOP),
     bottom third -> -5 (BOTTOM), the rest 0 (MIDDLE); stocks without an ETF get 0 (NONE);
  4. version B = composite + those points; version C = B's points only while TOP sectors have
     recently beaten BOTTOM sectors (results already known that day), else A; all ranked;
  5. forward results come from the universe log (ret_5d / ret_10d / ret_20d from the day's close),
     also measured against the average of all logged stocks that day (market-neutral).

Reads only: data/universe_log.db (and sector-ETF prices from Yahoo).
Writes only: data/running_tests.db, table sector_momentum.
Log: logs/sector_momentum_test.log
"""
import argparse
import logging
import os
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "repo_paths.py").exists())
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_PATH = ROOT / "data" / "running_tests.db"
UNIVERSE_DB = ROOT / "data" / "universe_log.db"
LOG_FILE = ROOT / "logs" / "sector_momentum_test.log"
TABLE = "sector_momentum"

# ---------------------------------------------------------------- fixed on 2026-12-15, do not tune
START_DATE = "2026-12-16"       # first out-of-sample scan day; earlier universe-log days = BACKFILL
MOM_SESSIONS = 21               # sector ETF return over the last 21 sessions (~1 month)
POINTS = 5.0                    # +5 for TOP-third sectors, -5 for BOTTOM-third
TOP_N = 50                      # compare the 50 best-ranked stocks of version A and version B
HORIZONS = (5, 10, 20)
DECISION_HORIZON = 10
MIN_DAYS = 40                   # test days with 10-day results (~end of February 2027)
MIN_EDGE_PTS = 0.25             # B's top 50 minus A's top 50, market-neutral, averaged per day
MIN_DAY_SHARE = 55.0            # % of days (with a difference) on which B's top 50 did better
# plus: TOP-sector stocks beat BOTTOM-sector stocks on average, and B's edge is positive in BOTH
# halves of the test days (stock momentum faded in 2026; one good stretch is not enough).

# Version C (added 2026-12-15, same day, before any test day): the DYNAMIC version. It uses B's
# points only while sector momentum has recently been working, otherwise A's composite:
#   look at the last C_WINDOW earlier days whose 10-day result was already known that morning
#   (at least C_KNOWN_AFTER business days before the day), take each day's TOP-minus-BOTTOM
#   spread (market-neutral, 10 days); average > 0 -> ON (C = B), else OFF (C = A).
#   Fewer than C_MIN_KNOWN known days -> OFF (not enough history yet).
C_HORIZON = 10
C_WINDOW = 20
C_MIN_KNOWN = 10
C_KNOWN_AFTER = 12              # weekdays: a 10-session result is known 11 sessions later; +2 for holidays

# Same sector -> ETF map as tests/running tests/stock move vs etf/stock_vs_etf_test.py
US_ETF = {
    "Technology": "XLK", "Energy": "XLE", "Financial Services": "XLF",
    "Healthcare": "XLV", "Consumer Defensive": "XLP", "Consumer Cyclical": "XLY",
    "Industrials": "XLI", "Utilities": "XLU", "Basic Materials": "XLB",
    "Real Estate": "XLRE", "Communication Services": "XLC",
}
EU_ETF = {
    "Industrials": "EXH4.DE", "Healthcare": "EXV4.DE", "Technology": "EXV3.DE", "Energy": "EXH1.DE",
    "Basic Materials": "EXV6.DE", "Consumer Defensive": "EXH3.DE",
    "Communication Services": "EXV2.DE", "Financial Services": "EXV1.DE",
}
EU_SUFFIX = (".MI", ".DE", ".PA", ".AS", ".MC", ".BR", ".LS", ".HE", ".VI", ".IR", ".L",
             ".SW", ".CO", ".ST", ".OL")

log = logging.getLogger("sector_momentum_test")


# ------------------------------------------------------------------------------- the measure
def etf_for(ticker, sector):
    """(ETF, region): US names -> US sector ETF, European names -> European sector ETF."""
    if "." not in ticker:
        return US_ETF.get(sector or ""), "US"
    if ticker.upper().endswith(EU_SUFFIX):
        return EU_ETF.get(sector or ""), "EU"
    return None, "OTHER"


def momentum(closes, snap_date, n=MOM_SESSIONS):
    """% return over the last n sessions, ending at the last close strictly BEFORE snap_date."""
    if closes is None:
        return None
    s = closes[closes.index < pd.Timestamp(snap_date)].dropna()
    if len(s) < n + 1:
        return None
    return round(float(s.iloc[-1] / s.iloc[-1 - n] - 1) * 100, 3)


def sector_groups(mom_by_etf):
    """{etf: (group, points)} for one region on one day. Top third of the ranked ETFs -> TOP (+5),
    bottom third -> BOTTOM (-5), rest MIDDLE (0). Fewer than 3 ETFs -> everything MIDDLE."""
    m = {e: v for e, v in mom_by_etf.items() if v is not None}
    if len(m) < 3:
        return {e: ("MIDDLE", 0.0) for e in m}
    ranked = sorted(m, key=lambda e: m[e], reverse=True)
    k = len(ranked) // 3
    out = {}
    for i, e in enumerate(ranked):
        if i < k:
            out[e] = ("TOP", POINTS)
        elif i >= len(ranked) - k:
            out[e] = ("BOTTOM", -POINTS)
        else:
            out[e] = ("MIDDLE", 0.0)
    return out


# ----------------------------------------------------------------------------------- prices
def download_closes(tickers, start):
    """{ticker: Adj Close series}; today's bar dropped unless every market has closed."""
    import yfinance as yf
    raw = yf.download(sorted(tickers), start=start, auto_adjust=False, group_by="ticker",
                      threads=True, progress=False)
    out = {}
    now = datetime.now()
    for t in tickers:
        try:
            s = raw[t]["Adj Close"].dropna()
        except KeyError:
            continue
        s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
        if now.hour < 22:
            s = s[s.index < pd.Timestamp(now.date())]
        if not s.empty:
            out[t] = s
    return out


# ------------------------------------------------------------------------------------ build
def load_universe():
    if not UNIVERSE_DB.exists():
        log.warning("universe log not found (%s)", UNIVERSE_DB)
        return pd.DataFrame()
    with sqlite3.connect(UNIVERSE_DB) as c:
        return pd.read_sql("SELECT snap_date, ticker, sector, composite, scan_verdict, runup_label, "
                           "ret_5d, ret_10d, ret_20d FROM universe_daily "
                           "WHERE composite IS NOT NULL", c)


def build(u, closes):
    """The full table from universe-log rows `u` and ETF closes `closes` ({etf: series})."""
    if u.empty:
        return u
    u = u.copy()
    er = u.apply(lambda r: etf_for(r.ticker, r.sector), axis=1, result_type="expand")
    u["etf"], u["region"] = er[0], er[1]
    rows = []
    for day, g in u.groupby("snap_date"):
        pts = {}
        for region in ("US", "EU"):
            etfs = sorted(set(g.loc[g.region == region, "etf"].dropna()))
            mom = {e: momentum(closes.get(e), day) for e in etfs}
            for e, gp in sector_groups(mom).items():
                pts[e] = (mom[e],) + gp
        g = g.copy()
        g["sec_mom21"] = g.etf.map(lambda e: pts.get(e, (None,))[0])
        g["sec_group"] = g.etf.map(lambda e: pts[e][1] if e in pts else "NONE")
        g["points"] = g.etf.map(lambda e: pts[e][2] if e in pts else 0.0)
        g["composite_b"] = g.composite + g.points
        g["rank_a"] = g.composite.rank(ascending=False, method="first").astype(int)
        g["rank_b"] = g.composite_b.rank(ascending=False, method="first").astype(int)
        for n in HORIZONS:
            col = f"ret_{n}d"
            g[f"exm_{n}d"] = g[col] - g[col].mean() if g[col].notna().sum() else np.nan
        rows.append(g)
    out = pd.concat(rows, ignore_index=True)
    out = add_version_c(out)
    out["period"] = np.where(out.snap_date >= START_DATE, "TEST", "BACKFILL")
    out["built_at"] = datetime.now().isoformat(timespec="seconds")
    return out


def spread_by_day(t, horizon=C_HORIZON):
    """{snap_date: TOP minus BOTTOM sector stocks, market-neutral, at `horizon`} for days that have it."""
    col = f"exm_{horizon}d"
    out = {}
    for day, g in t[t[col].notna()].groupby("snap_date"):
        top = g.loc[g.sec_group == "TOP", col].mean()
        bot = g.loc[g.sec_group == "BOTTOM", col].mean()
        if not (pd.isna(top) or pd.isna(bot)):
            out[day] = float(top - bot)
    return out


def c_switch(day, spreads):
    """(on, n_known, avg) for version C on `day`: uses only spreads of days at least
    C_KNOWN_AFTER+1 business days earlier (their 10-day result was known that morning)."""
    known = sorted(d for d in spreads if np.busday_count(d, day) > C_KNOWN_AFTER)[-C_WINDOW:]
    if len(known) < C_MIN_KNOWN:
        return False, len(known), None
    avg = float(np.mean([spreads[d] for d in known]))
    return avg > 0, len(known), round(avg, 3)


def add_version_c(t):
    spreads = spread_by_day(t)
    t = t.copy()
    sw = {day: c_switch(day, spreads) for day in t.snap_date.unique()}
    t["c_on"] = t.snap_date.map(lambda d: int(sw[d][0]))
    t["c_known_days"] = t.snap_date.map(lambda d: sw[d][1])
    t["c_signal"] = t.snap_date.map(lambda d: sw[d][2])
    t["composite_c"] = np.where(t.c_on == 1, t.composite_b, t.composite)
    t["rank_c"] = t.groupby("snap_date").composite_c.rank(ascending=False, method="first").astype(int)
    return t


def rebuild(db_path=DB_PATH, closes=None):
    u = load_universe()
    if u.empty:
        log.info("no universe-log rows - nothing to build")
        return pd.DataFrame()
    if closes is None:
        start = (pd.Timestamp(u.snap_date.min()) - timedelta(days=60)).strftime("%Y-%m-%d")
        closes = download_closes(set(US_ETF.values()) | set(EU_ETF.values()), start)
        missing = (set(US_ETF.values()) | set(EU_ETF.values())) - set(closes)
        if missing:
            log.warning("no prices for %s", ", ".join(sorted(missing)))
    t = build(u, closes)
    with sqlite3.connect(db_path) as c:
        t.to_sql(TABLE, c, if_exists="replace", index=False)
    log.info("rebuilt %s: %d rows, %d days (%d test days)", TABLE, len(t), t.snap_date.nunique(),
             t.loc[t.period == "TEST", "snap_date"].nunique())
    return t


# ----------------------------------------------------------------------------------- report
def daily_stats(t, horizon):
    """One row per day with results: B top-N minus A top-N, TOP minus BOTTOM sectors."""
    col = f"exm_{horizon}d"
    out = []
    for day, g in t[t[col].notna()].groupby("snap_date"):
        a = g.nsmallest(TOP_N, "rank_a")[col].mean()
        b = g.nsmallest(TOP_N, "rank_b")[col].mean()
        c_ = g.nsmallest(TOP_N, "rank_c")[col].mean()
        top = g.loc[g.sec_group == "TOP", col].mean()
        bot = g.loc[g.sec_group == "BOTTOM", col].mean()
        changed = len(set(g.nsmallest(TOP_N, "rank_b").ticker) - set(g.nsmallest(TOP_N, "rank_a").ticker))
        out.append({"snap_date": day, "period": g.period.iloc[0], "a_top": a, "b_top": b,
                    "b_minus_a": b - a, "c_top": c_, "c_minus_a": c_ - a, "c_on": int(g.c_on.iloc[0]),
                    "top_minus_bottom": top - bot, "changed": changed})
    return pd.DataFrame(out)


def verdict(d, col="b_minus_a"):
    """Pass rule on the TEST days of daily_stats() output for version B (col b_minus_a) or
    C (col c_minus_a): (passed, reasons)."""
    d = d[d.period == "TEST"].sort_values("snap_date")
    n = len(d)
    if n < MIN_DAYS:
        return None, [f"{n} of {MIN_DAYS} test days with results - too early"]
    diff = d[col]
    v = col[0].upper()
    nz = diff[diff.abs() > 1e-9]
    share = 100.0 * (nz > 0).mean() if len(nz) else 0.0
    half = n // 2
    h1, h2 = diff.iloc[:half].mean(), diff.iloc[half:].mean()
    checks = [
        (diff.mean() >= MIN_EDGE_PTS, f"{v} minus A {diff.mean():+.2f} pts per day (need >= +{MIN_EDGE_PTS})"),
        (share >= MIN_DAY_SHARE, f"{v} ahead on {share:.0f}% of days with a difference (need >= {MIN_DAY_SHARE:.0f}%)"),
        (d.top_minus_bottom.mean() > 0, f"TOP minus BOTTOM sectors {d.top_minus_bottom.mean():+.2f} pts (need > 0)"),
        (h1 > 0 and h2 > 0, f"edge in both halves: {h1:+.2f} / {h2:+.2f} (need both > 0)"),
    ]
    return all(ok for ok, _ in checks), [("OK   " if ok else "FAIL ") + txt for ok, txt in checks]


def report(db_path=DB_PATH, horizon=DECISION_HORIZON):
    with sqlite3.connect(db_path) as c:
        try:
            t = pd.read_sql(f"SELECT * FROM {TABLE}", c)
        except Exception:
            print("no table yet - run nightly first")
            return
    print(f"\nSECTOR MOMENTUM SHADOW TEST  |  horizon {horizon} sessions  |  "
          f"+/-{POINTS:g} pts, top {TOP_N}, market-neutral %  |  test from {START_DATE}")
    d = daily_stats(t, horizon)
    if d.empty:
        print(f"  no {horizon}-day results yet ({t.snap_date.nunique()} days logged)")
    for per in (("BACKFILL", "TEST") if not d.empty else ()):
        p = d[d.period == per]
        if p.empty:
            print(f"  {per:8}: no days with {horizon}-day results yet")
            continue
        print(f"  {per:8}: {len(p):3} days | A top{TOP_N} {p.a_top.mean():+.2f} | B top{TOP_N} "
              f"{p.b_top.mean():+.2f} | B-A {p.b_minus_a.mean():+.2f} (B ahead {100*(p.b_minus_a>0).mean():.0f}%) "
              f"| TOP-BOTTOM sectors {p.top_minus_bottom.mean():+.2f} | names changed/day {p.changed.mean():.1f}")
        print(f"  {'':8}  C top{TOP_N} {p.c_top.mean():+.2f} | C-A {p.c_minus_a.mean():+.2f} | "
              f"C switched ON on {int(p.c_on.sum())} of {len(p)} days")
    if horizon == DECISION_HORIZON:
        res = {}
        for name, col in (("B (always +/-5)", "b_minus_a"), ("C (dynamic)", "c_minus_a")):
            ok, reasons = verdict(d, col) if not d.empty else (None, ["no results yet"])
            res[col] = ok
            state = "PASS" if ok else ("FAIL" if ok is False else "RUNNING")
            print(f"  DECISION {name} ({state}):")
            for r in reasons:
                print("    " + r)
        if res.get("b_minus_a") and res.get("c_minus_a"):
            t_d = d[d.period == "TEST"]
            win = "C" if t_d.c_minus_a.mean() > t_d.b_minus_a.mean() else "B"
            print(f"  BOTH PASS -> the one with the larger edge wins: {win}")
    sw = t.groupby("snap_date").agg(on=("c_on", "first"), n=("c_known_days", "first"),
                                    sig=("c_signal", "first")).tail(1)
    for day, r in sw.iterrows():
        state = "ON" if r.on else ("OFF (not enough history)" if r.n < C_MIN_KNOWN else "OFF")
        sig = "" if r.sig is None or pd.isna(r.sig) else f", recent TOP-BOTTOM {r.sig:+.2f}"
        print(f"  version C on {day}: {state} ({int(r.n)} known days{sig})")
    last = t.snap_date.max()
    g = t[t.snap_date == last]
    for region in ("US", "EU"):
        s = g[g.region == region].groupby("etf").agg(mom=("sec_mom21", "first"), grp=("sec_group", "first"))
        if not s.empty:
            s = s.sort_values("mom", ascending=False)
            print(f"  {last} {region}: " + "  ".join(f"{e} {m:+.1f}% {gr}" for e, (m, gr) in s.iterrows()
                                                   if m is not None and not pd.isna(m)))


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
    ap = argparse.ArgumentParser(description="Running test: sector momentum (tests/running tests/sector momentum/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    r = sub.add_parser("report")
    r.add_argument("--horizon", type=int, default=DECISION_HORIZON, choices=HORIZONS)
    ap.add_argument("--db", default=str(DB_PATH), help=argparse.SUPPRESS)   # tests only
    args = ap.parse_args(argv)

    os.chdir(ROOT)
    setup_logging()
    if args.cmd == "nightly":
        rebuild(args.db)
        report(args.db)
    else:
        report(args.db, args.horizon)
    return 0


if __name__ == "__main__":
    sys.exit(main())
