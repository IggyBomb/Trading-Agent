#!/usr/bin/env python3
"""
portfolio_human -- the BUY portfolio, closed by YOU instead of by the system's rules.

Every BUY / BUY -- REDUCED verdict of the daily scan is copied into the table
`portfolio_human` (data/scan_tracking.db). Nothing in this table is ever closed
automatically: no stop, no target, no closing date. A row stays OPEN until you close it.
The nightly run only adds new BUYs and refreshes the prices.

Commands (run from the repo root, read portfolio_human/README.txt for more):
    python portfolio_human/portfolio_human.py show
    python portfolio_human/portfolio_human.py close DECK 81.20 --note "broke support"
    python portfolio_human/portfolio_human.py set-entry KDP 35.02 --date 2026-11-18
    python portfolio_human/portfolio_human.py reopen 12
    python portfolio_human/portfolio_human.py sync        (what the nightly task runs)
"""
import argparse
import logging
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "scan_tracking.db"
LOG_DIR = ROOT / "logs"

TABLE = "portfolio_human"
SOURCE_TABLE = "scan_tracking_bubble_watch"      # the system tracker the BUYs come from
SPX = "^GSPC"
FX = "EURUSD=X"

log = logging.getLogger("portfolio_human")

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    -- the scan's BUY (copied, never changed)
    scan_date          TEXT NOT NULL,
    ticker             TEXT NOT NULL,
    selection_group    TEXT,
    strategy_type      TEXT,
    sector             TEXT,
    final_verdict      TEXT,
    stretch_label      TEXT,     -- CALM / STOCK / SECTOR / BOTH (copied from the tracker)
    stretch_risk       INTEGER,  -- 1 = BOTH + Undervalued (HIGH STRETCH RISK)
    stretch_own20_pct  REAL,     -- stock return over the 20 sessions before the scan, %
    stretch_sector_rs20_pts REAL, -- sector ETF minus S&P over the same 20 sessions, pts
    system_entry       REAL,     -- the scan's entry price
    stop               REAL,     -- the system's stop (for reference only, never applied here)
    target             REAL,     -- the system's target (reference only)
    system_close_date  TEXT,     -- the system's closing date (reference only)
    -- your position
    entry_date         TEXT,     -- starts as scan_date; change it with set-entry
    entry_price        REAL,     -- starts as system_entry; change it with set-entry
    entry_source       TEXT,     -- SYSTEM (scan price) or MANUAL (your own fill)
    sp500_entry        REAL,     -- S&P 500 close on entry_date
    status             TEXT NOT NULL DEFAULT 'OPEN',   -- OPEN / CLOSED / SKIPPED_ALREADY_OPEN
    exit_date          TEXT,     -- set only by the close command
    exit_price         REAL,
    exit_note          TEXT,     -- your reason for closing
    -- refreshed by every sync
    last_date          TEXT,     -- last price used (exit day once CLOSED)
    last_price         REAL,
    pct                REAL,     -- your return: open = marked to last price, closed = realised
    sp500_pct          REAL,     -- S&P 500 over the same days
    vs_sp500_pts       REAL,     -- pct - sp500_pct
    best_price         REAL,     -- highest high after entry (up to exit / today)
    best_date          TEXT,
    worst_price        REAL,     -- lowest low after entry
    worst_date         TEXT,
    -- what the system's own rules did with the same pick (copied from the tracker)
    system_outcome     TEXT,     -- TARGET_HIT / STOP_HIT / CLOSE_DATE_HIT / NULL while open
    system_exit_date   TEXT,
    system_exit_price  REAL,
    system_pct         REAL,
    added_at           TEXT,
    updated_at         TEXT,
    UNIQUE(scan_date, ticker)
)"""


def now():
    return datetime.now().isoformat(timespec="seconds")


# stretch risk label of the pick (2026-12-04), copied from the tracker by sync
STRETCH_COLUMNS = [("stretch_label", "TEXT"), ("stretch_risk", "INTEGER"),
                   ("stretch_own20_pct", "REAL"), ("stretch_sector_rs20_pts", "REAL")]
# plain words for `show` (the table keeps the short codes)
STRETCH_WORDS = {"CALM": "no big run-up", "STOCK": "stock ran up",
                 "SECTOR": "sector ran up", "BOTH": "stock+sector ran up"}


def open_db(path=DB_PATH):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")}
    for col, typ in STRETCH_COLUMNS:          # older tables: add the columns at the end
        if col not in have:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {col} {typ}")
    return conn


def r2(x):
    return None if x is None or pd.isna(x) else round(float(x), 2)


# ---------------------------------------------------------------- prices
def download(tickers, start):
    """Unadjusted daily OHLC per ticker as {ticker: DataFrame} (what Trade Republic shows)."""
    import yfinance as yf
    tickers = sorted(set(tickers) | {SPX})          # always >= 2 tickers -> stable layout
    raw = yf.download(tickers, start=start, progress=False, auto_adjust=False,
                      group_by="ticker", threads=True)
    frames = {}
    for t in tickers:
        try:
            frames[t] = raw[t][["Open", "High", "Low", "Close"]]
        except KeyError:
            continue
    need = [t for t, df in frames.items() if not df.empty and pd.isna(df["Close"].iloc[-1])]
    sessions = last_sessions(need, yf) if need else {}
    out = {}
    for t, df in frames.items():
        df = fill_empty_last_bar(t, df, yf, sessions.get(t)).dropna(subset=["Close"])
        if not df.empty:
            df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
            out[t] = df
    return out


def last_sessions(tickers, yf):
    """{ticker: 'YYYY-MM-DD'} of the last day each ticker traded, from Yahoo's 5-minute bars (one
    batched call). This dates Yahoo's quote: before the US open Yahoo already lists an empty bar
    for today, while the quote's price is still yesterday's close."""
    try:
        raw = yf.download(sorted(tickers) + ([SPX] if len(tickers) == 1 else []), period="5d",
                          interval="5m", progress=False, auto_adjust=False, group_by="ticker", threads=True)
    except Exception:
        return {}
    out = {}
    for t in tickers:
        try:
            s = raw[t]["Close"].dropna()
        except KeyError:
            continue
        if not s.empty:
            ts = pd.Timestamp(s.index[-1])
            out[t] = (ts.tz_convert("UTC") if ts.tzinfo else ts).strftime("%Y-%m-%d")
    return out


def fill_empty_last_bar(ticker, df, yf, session):
    """Yahoo sometimes lists a day with no prices at all (seen for every US stock and the S&P on
    2026-12-15, and for European closes after the auction). Dropping that bar showed the day
    before's close. Fill it from Yahoo's quote instead: lastPrice is the official close once the
    market has shut (live during the session), with that day's open, high and low.
    `session` is the day the quote belongs to (last_sessions). Empty bars after it (today's, listed
    before the market opens) are dropped; the session's bar is filled, or added if Yahoo has none.
    Without a session date, or with a session that already has a close, nothing changes."""
    if df.empty or pd.notna(df["Close"].iloc[-1]) or not session:
        return df
    day = pd.Timestamp(session)
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize(None) if idx.tz is not None else idx
    norm = idx.normalize()
    if df["Close"][norm > day].notna().any():        # real prices after the session: not our case
        return df
    df = df[norm <= day]
    norm = norm[norm <= day]
    if (norm == day).any() and pd.notna(df["Close"][norm == day].iloc[-1]):
        return df                                    # the session already has its close
    try:
        q = yf.Ticker(ticker).fast_info
        px = float(q["lastPrice"])
    except Exception:
        return df
    if not px == px or px <= 0:                     # NaN or nonsense: keep the old behaviour
        return df
    def get(k):
        try:
            v = float(q[k])
            return v if v == v and v > 0 else px
        except Exception:
            return px
    bar = [get("open"), max(get("dayHigh"), px), min(get("dayLow"), px), px]
    df = df.copy()
    if len(norm) and norm[-1] == day:
        df.iloc[-1] = bar
    else:                                            # Yahoo has no row at all for the session
        tz = getattr(df.index, "tz", None)
        df.loc[day.tz_localize(tz) if tz is not None else day] = bar
    log.info("%s: empty Yahoo bar for %s filled from the quote (close %.4f)", ticker, session, px)
    return df


def close_on(df, day):
    """Close of the last bar on or before `day` (None if there is none)."""
    if df is None:
        return None, None
    s = df["Close"][df.index <= pd.Timestamp(day)]
    if s.empty:
        return None, None
    return float(s.iloc[-1]), s.index[-1].strftime("%Y-%m-%d")


def is_complete(day):
    """True if the daily bar of `day` is final (an earlier day, or today after 22:00 Irish)."""
    today = date.today().isoformat()
    return day < today or (day == today and datetime.now().hour >= 22)


def mark(row, df, spx):
    """Return / S&P / best-worst facts for one row. Pure: no DB, no network."""
    entry, entry_date = row["entry_price"], row["entry_date"]
    closed = row["status"] == "CLOSED"
    out = {}
    if df is None or df.empty or not entry:
        return out
    if closed:
        price, day = row["exit_price"], row["exit_date"]
    else:
        price, day = float(df["Close"].iloc[-1]), df.index[-1].strftime("%Y-%m-%d")
    out.update(last_price=r2(price), last_date=day, pct=r2((price / entry - 1) * 100))
    sp_entry = row["sp500_entry"]
    if sp_entry is None:
        sp_entry, bar_day = close_on(spx, entry_date)
        if bar_day and is_complete(bar_day):        # never store a half-day S&P value
            out["sp500_entry"] = sp_entry
    sp_end, _ = close_on(spx, day)
    if sp_entry and sp_end:
        out["sp500_pct"] = r2((sp_end / sp_entry - 1) * 100)
        out["vs_sp500_pts"] = r2(out["pct"] - out["sp500_pct"])
    held = df[(df.index > pd.Timestamp(entry_date)) & (df.index <= pd.Timestamp(day))]
    if not held.empty:
        hi, lo = held["High"].idxmax(), held["Low"].idxmin()
        out.update(best_price=r2(held["High"].max()), best_date=hi.strftime("%Y-%m-%d"),
                   worst_price=r2(held["Low"].min()), worst_date=lo.strftime("%Y-%m-%d"))
    return out


def save(conn, row_id, fields):
    if not fields:
        return
    fields = dict(fields, updated_at=now())
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE {TABLE} SET {cols} WHERE id = ?", (*fields.values(), row_id))


# ---------------------------------------------------------------- sync (nightly)
def copy_new_buys(conn):
    """Copy every BUY of the tracker that the table doesn't hold yet. A BUY of a ticker
    you already hold OPEN is recorded as SKIPPED_ALREADY_OPEN (never a second position)."""
    src = conn.execute(f"""
        SELECT scan_date, ticker, selection_group, strategy_type, sector, final_verdict,
               entry, stop, target, expected_close_date, sp500_entry_close
        FROM {SOURCE_TABLE}
        WHERE final_verdict LIKE 'BUY%' AND entry IS NOT NULL
        ORDER BY scan_date, ticker""").fetchall()
    added = []
    for s in src:
        if conn.execute(f"SELECT 1 FROM {TABLE} WHERE scan_date = ? AND ticker = ?",
                        (s["scan_date"], s["ticker"])).fetchone():
            continue
        already_open = conn.execute(f"SELECT 1 FROM {TABLE} WHERE ticker = ? AND status = 'OPEN'",
                                    (s["ticker"],)).fetchone()
        status = "SKIPPED_ALREADY_OPEN" if already_open else "OPEN"
        conn.execute(f"""
            INSERT INTO {TABLE} (scan_date, ticker, selection_group, strategy_type, sector,
                final_verdict, system_entry, stop, target, system_close_date, entry_date,
                entry_price, entry_source, sp500_entry, status, added_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'SYSTEM', ?,?,?,?)""",
            (s["scan_date"], s["ticker"], s["selection_group"], s["strategy_type"], s["sector"],
             s["final_verdict"], s["entry"], s["stop"], s["target"], s["expected_close_date"],
             s["scan_date"], s["entry"], s["sp500_entry_close"], status, now(), now()))
        added.append((s["scan_date"], s["ticker"], status))
    conn.commit()
    return added


def copy_stretch(conn):
    """Fill the stretch columns from the tracker for rows that don't have them yet.
    Does nothing if the tracker has no stretch columns."""
    names = [c for c, _ in STRETCH_COLUMNS]
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({SOURCE_TABLE})")}
    if not set(names) <= have:
        return
    sets = ", ".join(f"{c} = (SELECT t.{c} FROM {SOURCE_TABLE} t "
                     f"WHERE t.scan_date = {TABLE}.scan_date AND t.ticker = {TABLE}.ticker)"
                     for c in names)
    conn.execute(f"UPDATE {TABLE} SET {sets} WHERE stretch_label IS NULL")
    conn.commit()


def copy_system_results(conn):
    """Copy the system's own outcome for the same pick, so the two can be compared."""
    rows = conn.execute(f"""
        SELECT p.id, t.outcome, t.exit_date, t.exit_price, t.gain_pct
        FROM {TABLE} p JOIN {SOURCE_TABLE} t ON t.scan_date = p.scan_date AND t.ticker = p.ticker
        WHERE t.outcome IS NOT NULL""").fetchall()
    for r in rows:
        save(conn, r["id"], {"system_outcome": r["outcome"], "system_exit_date": r["exit_date"],
                             "system_exit_price": r["exit_price"], "system_pct": r["gain_pct"]})
    conn.commit()


def refresh_prices(conn, fetch=download, only_open=False):
    """Re-mark rows from today's prices. only_open: skip CLOSED rows, whose numbers are fixed
    at the exit (the 15-minute intraday refresh uses it to keep its Yahoo requests small)."""
    statuses = "('OPEN')" if only_open else "('OPEN', 'CLOSED')"
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE status IN {statuses}").fetchall()
    if not rows:
        return 0
    start = (pd.Timestamp(min(r["entry_date"] for r in rows)) - pd.Timedelta(days=7)).strftime("%Y-%m-%d")
    px = fetch([r["ticker"] for r in rows], start)
    n = 0
    for r in rows:
        df = px.get(r["ticker"])
        if df is None:
            log.warning("no prices for %s -- left unchanged", r["ticker"])
            continue
        save(conn, r["id"], mark(r, df, px.get(SPX)))
        n += 1
    conn.commit()
    return n


def sync(conn, fetch=download):
    added = copy_new_buys(conn)
    for d, t, status in added:
        log.info("added %s %s (%s)", d, t, status)
    copy_stretch(conn)
    copy_system_results(conn)
    n = refresh_prices(conn, fetch)
    log.info("sync done: %d new BUY(s), %d row(s) re-priced", len(added), n)


# ---------------------------------------------------------------- your commands
def find_row(conn, ident, status=None):
    """`ident` is the row id (a number) or a ticker. A ticker must match exactly one row."""
    where, args = ("id = ?", (int(ident),)) if str(ident).isdigit() else ("UPPER(ticker) = ?", (ident.upper(),))
    if status:
        where += " AND status = ?"
        args += (status,)
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE {where} ORDER BY scan_date", args).fetchall()
    if not rows:
        raise SystemExit(f"No {status or ''} row for '{ident}'. Run `show` to see the ids.".replace("  ", " "))
    if len(rows) > 1:
        ids = ", ".join(f"id {r['id']} ({r['scan_date']})" for r in rows)
        raise SystemExit(f"'{ident}' matches several rows: {ids}. Use the id instead.")
    return rows[0]


def check_day(day):
    try:
        return date.fromisoformat(day).isoformat()
    except ValueError:
        raise SystemExit(f"Date must be YYYY-MM-DD, got '{day}'.")


def close_position(conn, ident, price=None, day=None, note=None, fetch=download):
    row = find_row(conn, ident, "OPEN")
    day = check_day(day) if day else date.today().isoformat()
    if day < row["entry_date"]:
        raise SystemExit(f"Exit date {day} is before the entry date {row['entry_date']}.")
    px = fetch([row["ticker"]], (pd.Timestamp(row["entry_date"]) - pd.Timedelta(days=7)).strftime("%Y-%m-%d"))
    if price is None:                                # no price given -> that day's close
        price, used = close_on(px.get(row["ticker"]), day)
        if price is None:
            raise SystemExit(f"No price found for {row['ticker']} on {day}; give the price explicitly.")
        log.info("no price given -- using the %s close %.4f", used, price)
    if price <= 0:
        raise SystemExit("Price must be positive.")
    save(conn, row["id"], {"status": "CLOSED", "exit_date": day, "exit_price": float(price), "exit_note": note})
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE id = ?", (row["id"],)).fetchone()
    save(conn, row["id"], mark(row, px.get(row["ticker"]), px.get(SPX)))
    conn.commit()
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE id = ?", (row["id"],)).fetchone()
    log.info("CLOSED id %d %s at %s on %s: %+.2f%% (S&P %+.2f%%)", row["id"], row["ticker"],
             row["exit_price"], day, row["pct"] or 0, row["sp500_pct"] or 0)
    return row


def set_entry(conn, ident, price, day=None, fetch=download):
    row = find_row(conn, ident)
    if row["status"] == "SKIPPED_ALREADY_OPEN":
        raise SystemExit("That row was skipped (you already held the ticker); change the open one.")
    if price <= 0:
        raise SystemExit("Price must be positive.")
    day = check_day(day) if day else row["entry_date"]
    if row["exit_date"] and day > row["exit_date"]:
        raise SystemExit(f"Entry date {day} is after the exit date {row['exit_date']}.")
    px = fetch([row["ticker"]], (pd.Timestamp(day) - pd.Timedelta(days=7)).strftime("%Y-%m-%d"))
    sp_entry, bar_day = close_on(px.get(SPX), day)
    if not (bar_day and is_complete(bar_day)):
        sp_entry = None                              # filled in by a later sync
    save(conn, row["id"], {"entry_price": float(price), "entry_date": day, "entry_source": "MANUAL",
                           "sp500_entry": sp_entry})
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE id = ?", (row["id"],)).fetchone()
    save(conn, row["id"], mark(row, px.get(row["ticker"]), px.get(SPX)))
    conn.commit()
    log.info("entry of id %d %s set to %s on %s (your own fill)", row["id"], row["ticker"], price, day)


def reopen(conn, ident):
    row = find_row(conn, ident, "CLOSED")
    save(conn, row["id"], {"status": "OPEN", "exit_date": None, "exit_price": None, "exit_note": None})
    conn.commit()
    log.info("re-opened id %d %s -- prices refresh on the next sync/show", row["id"], row["ticker"])


# ---------------------------------------------------------------- show
def money(ticker, x, eurusd):
    """Price in its own currency, plus EUR for US tickers."""
    if x is None:
        return "-"
    if x < 10:                                       # small prices: keep 3 decimals (KPN 4.407)
        return (f"${x:.3f}" + (f" (EUR {x / eurusd:.3f})" if eurusd else "")
                if "." not in ticker else f"EUR {x:.3f}")
    if "." not in ticker and not ticker.startswith("^"):
        return f"${x:,.2f}" + (f" (EUR {x / eurusd:,.2f})" if eurusd else "")
    if ticker.endswith(".L"):
        return f"{x:,.0f}p"
    return f"EUR {x:,.2f}"


def pct(x):
    return "    -" if x is None else f"{x:+6.2f}%"


def show(conn, fetch=download):
    refresh_prices(conn, fetch)
    try:
        eurusd = float(fetch([FX], (date.today() - pd.Timedelta(days=7)).isoformat())[FX]["Close"].iloc[-1])
    except Exception:
        eurusd = None
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE status IN ('OPEN','CLOSED') "
                        f"ORDER BY status DESC, entry_date, ticker").fetchall()
    print(f"\nPORTFOLIO_HUMAN -- {now()}" + (f"   (EURUSD {eurusd:.4f})" if eurusd else ""))
    for status in ("OPEN", "CLOSED"):
        part = [r for r in rows if r["status"] == status]
        print(f"\n{status} ({len(part)})")
        if not part:
            continue
        print(f"  {'id':>3} {'ticker':<8} {'run-up before buy':<32} {'entry day':<10} {'entry':<22} "
              f"{'last' if status == 'OPEN' else 'exit':<22} {'return':>8} {'S&P':>8} {'vs S&P':>8}   system")
        for r in part:
            px = r["last_price"] if status == "OPEN" else r["exit_price"]
            sysres = (f"{r['system_outcome']} {r['system_pct']:+.2f}%" if r["system_outcome"]
                      else "still open")
            entry_mark = "*" if r["entry_source"] == "MANUAL" else " "
            stretch = (STRETCH_WORDS.get(r["stretch_label"], "-")
                       + (" ⚠ HIGH RISK" if r["stretch_risk"] == 1 else ""))
            print(f"  {r['id']:>3} {r['ticker']:<8} {stretch:<32} {r['entry_date']:<10} "
                  f"{money(r['ticker'], r['entry_price'], eurusd) + entry_mark:<22} "
                  f"{money(r['ticker'], px, eurusd):<22} {pct(r['pct'])} {pct(r['sp500_pct'])} "
                  f"{pct(r['vs_sp500_pts'])}   {sysres}")
        got = [r for r in part if r["pct"] is not None]
        if got:
            avg = sum(r["pct"] for r in got) / len(got)
            vs = [r["vs_sp500_pts"] for r in got if r["vs_sp500_pts"] is not None]
            line = f"  average {avg:+.2f}% per position"
            if vs:
                line += f", {sum(vs) / len(vs):+.2f} pts vs the S&P"
            print(line)
        if status == "CLOSED":
            both = [r for r in part if r["pct"] is not None and r["system_pct"] is not None]
            if both:
                h = sum(r["pct"] for r in both) / len(both)
                s = sum(r["system_pct"] for r in both) / len(both)
                print(f"  you vs the system's rules on the same {len(both)} pick(s): "
                      f"{h:+.2f}% vs {s:+.2f}% per position")
    print("\n  * = your own entry price (set-entry). Prices unadjusted; dividends not included.")
    print("  run-up before buy: stock up more than 8% in the 20 days before the scan, and/or its sector")
    print("  more than 4 pts ahead of the S&P. ⚠ HIGH RISK = both ran up and the stock was rated cheap")
    print("  (Undervalued) -- the group that lost most often in the review.")


# ---------------------------------------------------------------- main
def main(argv=None):
    p = argparse.ArgumentParser(description="BUY portfolio that only YOU close. See portfolio_human/README.txt")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="copy new BUYs + refresh prices (nightly task)")
    sub.add_parser("show", help="refresh prices and print the portfolio")
    c = sub.add_parser("close", help="close a position")
    c.add_argument("ident", help="ticker or row id")
    c.add_argument("price", nargs="?", type=float, help="your sell price (default: that day's close)")
    c.add_argument("--date", help="YYYY-MM-DD, default today")
    c.add_argument("--note", help="why you closed it")
    e = sub.add_parser("set-entry", help="replace the scan's entry with your own fill")
    e.add_argument("ident", help="ticker or row id")
    e.add_argument("price", type=float)
    e.add_argument("--date", help="YYYY-MM-DD, default: keep the current entry date")
    o = sub.add_parser("reopen", help="undo a close")
    o.add_argument("ident", help="ticker or row id")
    a = p.parse_args(argv)

    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout),
                                  logging.FileHandler(LOG_DIR / "portfolio_human.log", encoding="utf-8")],
                        force=True)
    conn = open_db()
    if a.cmd == "sync":
        sync(conn)
    elif a.cmd == "show":
        show(conn)
    elif a.cmd == "close":
        close_position(conn, a.ident, a.price, a.date, a.note)
    elif a.cmd == "set-entry":
        set_entry(conn, a.ident, a.price, a.date)
    elif a.cmd == "reopen":
        reopen(conn, a.ident)
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
