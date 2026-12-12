#!/usr/bin/env python3
"""
stock_vs_etf_test.py -- RUNNING TEST "stock move vs ETF". Started 2026-12-08.

Question: does a stock that moves on its own (low correlation of its daily moves with its sector
ETF) do better afterwards than a stock that simply follows its ETF? If it does, the scan gets a
LABEL ("moves on its own" / "follows its sector") shown next to every verdict, never a filter.
Full description, start date, pass rule and purpose: tests/running tests/stock move vs etf/README.txt

Commands (from the repo root C:\\Users\\marti\\trading_agent; quote the path, it has spaces):
  python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" nightly    log new days + fill results
  python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" log        only log new days
  python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" update     only fill forward results
  python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" report [--horizon 10]

Every night (22:45 task \\Trading\\scan_daily_update, action 3, launcher scan_shadow_breakout.py,
right after universe_log):
  1. log   every ticker the universe log scored on a day not logged here yet: its sector ETF and the
           20- and 60-day correlation of daily moves with that ETF, using ONLY closes before that
           day (so it is what the scan could have known). Group by the 60-day figure, cut points
           fixed on 2026-12-08: LOOSE < 0.47, MIDDLE 0.47-0.72, CLOSE > 0.72.
  2. update forward results 1 / 5 / 10 / 20 sessions after the day's close: the stock, its ETF,
           the S&P 500, stock minus ETF, stock minus S&P; plus the scan's verdict that day.

Reads only: data/universe_log.db (which tickers were scored each day), the scan's verdicts from
data/scan_test_group_history/ (every verdict of each day) with data/scan_tracking.db as fallback.
Writes only: data/running_tests.db, table stock_vs_etf.
Log: logs/stock_vs_etf_test.log
"""
import argparse
import json
import logging
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "repo_paths.py").exists())   # repo root (folder moved into tests/ 2026-12-08)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_PATH = ROOT / "data" / "running_tests.db"
UNIVERSE_DB = ROOT / "data" / "universe_log.db"
TRACKING_DB = ROOT / "data" / "scan_tracking.db"
SCAN_HISTORY_DIR = ROOT / "data" / "scan_test_group_history"   # every verdict of each day, since 2026-12-04
LOG_FILE = ROOT / "logs" / "stock_vs_etf_test.log"
TABLE = "stock_vs_etf"

# ---------------------------------------------------------------- fixed on 2026-12-08, do not tune
START_DATE = "2026-12-08"       # designed this day: rows from here on are the real (out-of-sample) test
BACKFILL_FROM = "2026-12-04"    # first universe-log day; 12-04 and 12-07 are logged as BACKFILL
LOOSE_BELOW, CLOSE_ABOVE = 0.47, 0.72     # terciles of the 21 Sep - 7 Dec study (440 BUY/WAIT rows)
CORR_DAYS = (20, 60)            # the group uses the 60-day figure; 20-day is kept for a later look
HORIZONS = (1, 5, 10, 20)
GIVE_UP_DAYS = 45               # a row without 20 sessions after this many days is closed as it is
# pass rule (README): read at the 10-day horizon, test-period days only
DECISION_HORIZON = 10
MIN_DAYS = 20                   # days with 10-day results needed before deciding (~20 Jan 2027)
MIN_GAP_PTS = 0.5               # LOOSE minus CLOSE, stock vs its ETF, averaged per day
MIN_DAY_SHARE = 60.0            # % of days on which LOOSE beat CLOSE
MIN_BUYWAIT_DAYS = 10           # BUY/WAIT check only counts with at least this many days

SPX = "^GSPC"
US_ETF = {
    "Technology": "XLK", "Energy": "XLE", "Financial Services": "XLF",
    "Healthcare": "XLV", "Consumer Defensive": "XLP", "Consumer Cyclical": "XLY",
    "Industrials": "XLI", "Utilities": "XLU", "Basic Materials": "XLB",
    "Real Estate": "XLRE", "Communication Services": "XLC",
}
# European stocks are compared with a European sector ETF: a US ETF closes 4.5 hours later, which
# would make every European stock look "loose". Same 8 ETFs as the study (and picks_report).
# European sectors not listed here (Consumer Cyclical, Utilities, Real Estate) are not logged.
EU_ETF = {
    "Industrials": "EXH4.DE", "Healthcare": "EXV4.DE", "Technology": "EXV3.DE", "Energy": "EXH1.DE",
    "Basic Materials": "EXV6.DE", "Consumer Defensive": "EXH3.DE",
    "Communication Services": "EXV2.DE", "Financial Services": "EXV1.DE",
}
EU_SUFFIX = (".MI", ".DE", ".PA", ".AS", ".MC", ".BR", ".LS", ".HE", ".VI", ".IR", ".L",
             ".SW", ".CO", ".ST", ".OL")
GROUPS = ["LOOSE", "MIDDLE", "CLOSE"]

log = logging.getLogger("stock_vs_etf_test")

# ------------------------------------------------------------------------------------ schema
COLS = [("snap_date", "TEXT"), ("ticker", "TEXT"), ("region", "TEXT"), ("sector", "TEXT"),
        ("etf", "TEXT"), ("corr20", "REAL"), ("corr60", "REAL"), ("corr_group", "TEXT"),
        ("period", "TEXT"), ("scan_verdict", "TEXT"), ("d0_date", "TEXT"), ("bars_after", "INTEGER")]
for _n in HORIZONS:
    COLS += [(f"ret_{_n}d", "REAL"), (f"etf_{_n}d", "REAL"), (f"ex_etf_{_n}d", "REAL"),
             (f"spx_{_n}d", "REAL"), (f"ex_spx_{_n}d", "REAL")]
COLS += [("complete", "INTEGER"), ("logged_at", "TEXT"), ("updated_at", "TEXT")]


def open_db(path=DB_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    cols = ", ".join(f"{c} {t}" for c, t in COLS)
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} ({cols}, PRIMARY KEY (snap_date, ticker))")
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")}
    for c, t in COLS:                           # columns added later are appended
        if c not in have:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {c} {t}")
    return conn


# ------------------------------------------------------------------------------- the measure
def etf_for(ticker, sector):
    """(ETF, region). US names -> US sector ETF, European names -> European sector ETF,
    anything else (e.g. .SA, .TO, .T) -> (None, 'OTHER')."""
    if "." not in ticker:
        return US_ETF.get(sector or ""), "US"
    if ticker.upper().endswith(EU_SUFFIX):
        return EU_ETF.get(sector or ""), "EU"
    return None, "OTHER"


def etf_corr(stock_adj, etf_adj, snap_date, n):
    """Correlation of daily % moves, stock vs ETF, over the last n common sessions strictly BEFORE
    snap_date (the scan runs at 16:45, before that day's close). None if fewer than n sessions."""
    if stock_adj is None or etf_adj is None:
        return None
    cut = pd.Timestamp(snap_date)
    both = pd.concat([stock_adj[stock_adj.index < cut], etf_adj[etf_adj.index < cut]],
                     axis=1, join="inner").dropna()
    moves = both.pct_change().dropna().tail(n)
    if len(moves) < n:
        return None
    c = moves.iloc[:, 0].corr(moves.iloc[:, 1])
    return None if pd.isna(c) else round(float(c), 3)


def corr_group(c):
    if c is None or pd.isna(c):
        return None
    return "LOOSE" if c < LOOSE_BELOW else "CLOSE" if c > CLOSE_ABOVE else "MIDDLE"


# ----------------------------------------------------------------------------------- prices
def download(tickers, start):
    """{ticker: DataFrame[Open, High, Low, Close, Adj Close]} from start; missing ones absent."""
    import yfinance as yf
    tickers = sorted(set(t for t in tickers if t))
    out = {}
    for i in range(0, len(tickers), 200):                     # chunks: fewer rate-limit failures
        chunk = tickers[i:i + 200]
        raw = yf.download(chunk, start=start, auto_adjust=False, group_by="ticker",
                          threads=True, progress=False)
        for t in chunk:
            try:
                df = raw[t] if len(chunk) > 1 else raw
                if isinstance(df.columns, pd.MultiIndex):
                    df = df.droplevel(0, axis=1)
                df = df.dropna(subset=["Adj Close"])
            except KeyError:
                continue
            if not df.empty:
                df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
                out[t] = df
    return out


def completed(df, now=None):
    """Drop today's bar unless every market has closed (same rule as universe_log / A/B tests)."""
    now = now or datetime.now()
    if now.hour < 22:
        df = df[df.index < pd.Timestamp(now.date())]
    return df


def _at_or_before(df, day):
    if df is None:
        return None
    s = df.loc[df.index <= day, "Adj Close"].dropna()
    return float(s.iloc[-1]) if len(s) else None


def outcome(stock, etf, spx, snap_date):
    """Forward results from the close of the snapshot day (or the last close before it)."""
    d = pd.Timestamp(snap_date)
    upto = stock[stock.index <= d]
    if upto.empty or (d - upto.index[-1]).days > 5:
        return None
    d0 = upto.index[-1]
    after = stock[stock.index > d0]
    a0 = float(upto["Adj Close"].iloc[-1])
    e0, b0 = _at_or_before(etf, d0), _at_or_before(spx, d0)
    out = {"d0_date": d0.date().isoformat(), "bars_after": int(len(after))}
    for n in HORIZONS:
        if len(after) < n:
            continue
        dn = after.index[n - 1]
        r = (float(after["Adj Close"].iloc[n - 1]) / a0 - 1) * 100
        out[f"ret_{n}d"] = round(r, 3)
        en = _at_or_before(etf, dn)
        if e0 and en:
            e = (en / e0 - 1) * 100
            out[f"etf_{n}d"], out[f"ex_etf_{n}d"] = round(e, 3), round(r - e, 3)
        bn = _at_or_before(spx, dn)
        if b0 and bn:
            b = (bn / b0 - 1) * 100
            out[f"spx_{n}d"], out[f"ex_spx_{n}d"] = round(b, 3), round(r - b, 3)
    out["complete"] = int(len(after) >= HORIZONS[-1])
    return out


# ------------------------------------------------------------------------------- the inputs
def new_universe_rows(conn):
    """Universe-log rows (snap_date, ticker, sector) for days not logged here yet."""
    if not UNIVERSE_DB.exists():
        log.warning("universe log not found (%s) - nothing to log", UNIVERSE_DB)
        return pd.DataFrame(columns=["snap_date", "ticker", "sector"])
    u = sqlite3.connect(f"file:{UNIVERSE_DB}?mode=ro", uri=True)
    try:
        uni = pd.read_sql("SELECT snap_date, ticker, sector FROM universe_daily WHERE snap_date >= ?",
                          u, params=(BACKFILL_FROM,))
    finally:
        u.close()
    have = {r[0] for r in conn.execute(f"SELECT DISTINCT snap_date FROM {TABLE}")}
    return uni[~uni.snap_date.isin(have)].reset_index(drop=True)


def _first_word(v):
    return v.split()[0].upper() if v else None


def scan_verdicts():
    """{(scan_date, ticker): 'BUY' / 'WAIT' / 'PASS'}, read-only.
    Main source: the dated copies data/scan_test_group_history/scan_test_group_<date>.json, which
    hold EVERY verdict of that day. The tracker table only gets a row when a name is new (a WAIT
    repeated while its earlier row is still open is skipped there), so it is the fallback only."""
    out = {}
    if TRACKING_DB.exists():
        c = sqlite3.connect(f"file:{TRACKING_DB}?mode=ro", uri=True)
        try:
            out = {(d, t): _first_word(v) for d, t, v in c.execute(
                "SELECT scan_date, ticker, final_verdict FROM scan_tracking_bubble_watch")}
        finally:
            c.close()
    for f in sorted(SCAN_HISTORY_DIR.glob("scan_test_group_*.json")) if SCAN_HISTORY_DIR.exists() else []:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            log.warning("could not read %s", f.name)
            continue
        day = data.get("scan_date") or f.stem.rsplit("_", 1)[-1]
        for row in (data.get("candidates") or []) + (data.get("rescued_candidates") or []):
            if row.get("ticker"):
                out[(day, row["ticker"])] = _first_word(row.get("final_verdict"))
    return out


def open_rows(conn):
    return pd.read_sql(f"SELECT snap_date, ticker, etf FROM {TABLE} WHERE complete IS NULL OR complete = 0",
                       conn)


# -------------------------------------------------------------------------------- log / update
def log_new_days(conn, px=None, now=None, new=None):
    """Write one row per (new day, ticker) with its ETF, corr20 / corr60 and group."""
    new = new_universe_rows(conn) if new is None else new
    if new.empty:
        log.info("log: no new universe-log days")
        return 0
    pairs = [etf_for(t, s) for t, s in zip(new.ticker, new.sector)]
    new = new.assign(etf=[p[0] for p in pairs], region=[p[1] for p in pairs])
    no_etf = new[new.etf.isna()]
    new = new[new.etf.notna()]
    if px is None:
        start = (pd.Timestamp(new.snap_date.min()) - timedelta(days=130)).date().isoformat()
        px = download(set(new.ticker) | set(new.etf), start)
    adj = {t: df["Adj Close"] for t, df in px.items()}
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    rows = []
    for r in new.itertuples(index=False):
        s, e = adj.get(r.ticker), adj.get(r.etf)
        c20, c60 = (etf_corr(s, e, r.snap_date, n) for n in CORR_DAYS)
        rows.append({"snap_date": r.snap_date, "ticker": r.ticker, "region": r.region, "sector": r.sector,
                     "etf": r.etf, "corr20": c20, "corr60": c60, "corr_group": corr_group(c60),
                     "period": "TEST" if r.snap_date >= START_DATE else "BACKFILL", "logged_at": stamp})
    cols = list(rows[0]) if rows else []
    if rows:
        conn.executemany(f"INSERT OR REPLACE INTO {TABLE} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                         [[row[c] for c in cols] for row in rows])
        conn.commit()
    df = pd.DataFrame(rows)
    for d, g in (df.groupby("snap_date") if len(df) else []):
        cnt = g.corr_group.value_counts()
        log.info("log %s (%s): %d tickers - LOOSE %d, MIDDLE %d, CLOSE %d, no 60-day history %d; "
                 "%d skipped (no sector ETF)", d, g.period.iloc[0], len(g), cnt.get("LOOSE", 0),
                 cnt.get("MIDDLE", 0), cnt.get("CLOSE", 0), int(g.corr_group.isna().sum()),
                 int((no_etf.snap_date == d).sum()))
    return len(rows)


def update(conn, px=None, now=None):
    """Fill forward results + the scan verdict for every row without its 20-day result."""
    now = now or datetime.now()
    rows = open_rows(conn)
    if rows.empty:
        log.info("update: nothing open")
        return 0
    if px is None:
        start = (pd.Timestamp(rows.snap_date.min()) - timedelta(days=10)).date().isoformat()
        px = download(set(rows.ticker) | set(rows.etf.dropna()) | {SPX}, start)
    px = {k: completed(v, now) for k, v in px.items()}
    verdicts = scan_verdicts()
    stamp = now.isoformat(timespec="seconds")
    done = gave_up = 0
    for r in rows.itertuples(index=False):
        res = (outcome(px[r.ticker], px.get(r.etf), px.get(SPX), r.snap_date)
               if r.ticker in px else None) or {}
        if not res.get("complete") and (now.date() - date.fromisoformat(r.snap_date)).days > GIVE_UP_DAYS:
            res["complete"] = -1
            gave_up += 1
        res.update({"scan_verdict": verdicts.get((r.snap_date, r.ticker)), "updated_at": stamp})
        done += res.get("complete") == 1
        cols = list(res)
        conn.execute(f"UPDATE {TABLE} SET {', '.join(c + '=?' for c in cols)} WHERE snap_date=? AND ticker=?",
                     [res[c] for c in cols] + [r.snap_date, r.ticker])
    conn.commit()
    log.info("update: %d open rows checked, %d now complete (20 sessions), %d given up, %d price series",
             len(rows), done, gave_up, len(px))
    return len(rows)


def nightly(conn, now=None):
    """log + update with ONE price download (the universe is ~780 tickers)."""
    now = now or datetime.now()
    new = new_universe_rows(conn)
    if not new.empty:
        pairs = [etf_for(t, s) for t, s in zip(new.ticker, new.sector)]
        etfs = {p[0] for p in pairs if p[0]}
    else:
        etfs = set()
    open_ = open_rows(conn)
    tickers = set(new.ticker) | etfs | set(open_.ticker) | set(open_.etf.dropna()) | {SPX}
    starts = []
    if not new.empty:
        starts.append(pd.Timestamp(new.snap_date.min()) - timedelta(days=130))
    if not open_.empty:
        starts.append(pd.Timestamp(open_.snap_date.min()) - timedelta(days=10))
    if not starts:
        log.info("nightly: no new days and nothing open")
        return
    px = download(tickers, min(starts).date().isoformat())
    log.info("nightly: %d price series downloaded", len(px))
    try:
        log_new_days(conn, px={k: completed(v, now) for k, v in px.items()}, now=now, new=new)
    except Exception:
        log.exception("log failed - update still runs")
    update(conn, px=px, now=now)
    status(conn)


# ----------------------------------------------------------------------------------- report
def status(conn):
    df = pd.read_sql(f"SELECT snap_date, period, corr_group, ex_etf_{DECISION_HORIZON}d AS r FROM {TABLE}", conn)
    if df.empty:
        log.info("status: table empty")
        return
    t = df[df.period == "TEST"]
    days_res = t[t.r.notna()].snap_date.nunique()
    log.info("status: %d rows on %d days (%d test days since %s); %d test days have %d-day results "
             "(decision needs %d)", len(df), df.snap_date.nunique(), t.snap_date.nunique(), START_DATE,
             days_res, DECISION_HORIZON, MIN_DAYS)


def _section(sub, col, title):
    """Print one block. Returns (days with both groups, mean per-day LOOSE-CLOSE gap, % days LOOSE won)."""
    print(f"\n-- {title}: {len(sub)} rows on {sub.snap_date.nunique()} days")
    if sub.empty:
        return 0, None, None
    g = sub.groupby("corr_group").agg(
        rows=(col, "size"), days=("snap_date", "nunique"),
        vs_etf_avg=(col, "mean"), vs_etf_median=(col, "median"),
        beat_etf_pct=(col, lambda v: (v > 0).mean() * 100),
        vs_day_avg=("ret_vs_day", "mean")).reindex(GROUPS)
    print(g.round(2).to_string())
    piv = sub.groupby(["snap_date", "corr_group"])[col].mean().unstack()
    if not {"LOOSE", "CLOSE"} <= set(piv.columns):
        print("   per day: not enough rows in both LOOSE and CLOSE yet")
        return 0, None, None
    both = piv.dropna(subset=["LOOSE", "CLOSE"])
    gap = both.LOOSE - both.CLOSE
    if gap.empty:
        print("   per day: no day with both LOOSE and CLOSE results yet")
        return 0, None, None
    share = (gap > 0).mean() * 100
    print(f"   per day: LOOSE minus CLOSE = {gap.mean():+.2f} pts on average over {len(gap)} days; "
          f"LOOSE ahead on {share:.0f}% of days")
    return len(gap), float(gap.mean()), float(share)


def report(conn, horizon=DECISION_HORIZON):
    df = pd.read_sql(f"SELECT * FROM {TABLE}", conn)
    print(f"##### RUNNING TEST: stock move vs ETF (started {START_DATE}) #####")
    if df.empty:
        print("table empty - run the nightly first")
        return
    print(f"{len(df)} rows on {df.snap_date.nunique()} days ({df.snap_date.min()} .. {df.snap_date.max()}); "
          f"groups by 60-day correlation with the sector ETF: LOOSE < {LOOSE_BELOW}, "
          f"MIDDLE {LOOSE_BELOW}-{CLOSE_ABOVE}, CLOSE > {CLOSE_ABOVE}")
    print(df.groupby(["period", "corr_group"]).size().unstack().reindex(columns=GROUPS).to_string())
    col, ret = f"ex_etf_{horizon}d", f"ret_{horizon}d"
    d = df[df[col].notna() & df.corr_group.notna()].copy()
    if d.empty:
        print(f"\nNo {horizon}-day results yet.")
        return
    d["ret_vs_day"] = d[ret] - d.groupby("snap_date")[ret].transform("mean")   # vs that day's average
    print(f"\n=== {horizon}-day results: stock minus its sector ETF (pts); vs_day_avg = stock minus the "
          f"average of all logged stocks that day. Count DAYS, not rows. ===")
    test = d[d.period == "TEST"]
    n_all, gap_all, share_all = _section(test, col, f"TEST period (from {START_DATE}), whole universe")
    bw = test[test.scan_verdict.isin(["BUY", "WAIT"])]
    n_bw, gap_bw, _ = _section(bw, col, "TEST period, BUY + WAIT names only")
    _section(test[test.region == "US"], col, "TEST period, US names")
    _section(test[test.region == "EU"], col, "TEST period, European names")
    bf = d[d.period == "BACKFILL"]
    if len(bf):
        _section(bf, col, "BACKFILL days (before the start date - context only, not counted)")

    print(f"\n=== Verdict (pass rule in tests/running tests/stock move vs etf/README.txt) ===")
    if horizon != DECISION_HORIZON:
        print(f"The verdict uses the {DECISION_HORIZON}-day horizon: run report --horizon {DECISION_HORIZON}.")
        return
    if n_all < MIN_DAYS:
        print(f"NOT YET: {n_all} of {MIN_DAYS} test days have {horizon}-day results.")
        return
    ok_universe = gap_all is not None and gap_all >= MIN_GAP_PTS and share_all >= MIN_DAY_SHARE
    if n_bw >= MIN_BUYWAIT_DAYS:
        ok_bw, bw_txt = gap_bw is not None and gap_bw > 0, f"BUY/WAIT gap {gap_bw:+.2f} pts over {n_bw} days"
    else:
        ok_bw, bw_txt = True, f"BUY/WAIT: only {n_bw} days with both groups - not counted"
    print(f"Universe gap {gap_all:+.2f} pts (needs >= {MIN_GAP_PTS}), LOOSE ahead on {share_all:.0f}% of days "
          f"(needs >= {MIN_DAY_SHARE:.0f}%); {bw_txt}.")
    if ok_universe and ok_bw:
        print("PASS -> propose the label for the final analyst: 'Moves on its own (corr x.xx)' / "
              "'Follows its sector (corr x.xx)'. A label only, never a filter. Needs the user's OK.")
    else:
        print("FAIL -> drop the idea (keep the data).")


# ------------------------------------------------------------------------------------- main
def setup_logging():
    # own handlers: the nightly launcher runs other scripts in the same process first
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
    ap = argparse.ArgumentParser(description="Running test: stock move vs ETF (tests/running tests/stock move vs etf/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    sub.add_parser("log")
    sub.add_parser("update")
    r = sub.add_parser("report")
    r.add_argument("--horizon", type=int, default=DECISION_HORIZON, choices=HORIZONS)
    ap.add_argument("--db", default=str(DB_PATH), help=argparse.SUPPRESS)   # tests only
    args = ap.parse_args(argv)

    os.chdir(ROOT)
    setup_logging()
    conn = open_db(args.db)
    try:
        if args.cmd == "nightly":
            nightly(conn)
        elif args.cmd == "log":
            log_new_days(conn)
        elif args.cmd == "update":
            update(conn)
        elif args.cmd == "report":
            report(conn, args.horizon)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    try:
        from common_utils import keep_awake
        keep_awake()
    except Exception:
        pass
    sys.exit(main())
