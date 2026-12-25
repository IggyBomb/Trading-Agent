#!/usr/bin/env python3
"""
UI/dashboard/server.py — local dashboard for scans, certs, the old test portfolio and market context.

Reads test_portfolio.json, scan_tracking.db (scan_test_group, portfolio_human) and the
pipeline's data/*.json; it never edits a
data file directly. Read only: nothing here touches trades/trade_logger.py, logs/trades.jsonl
or the publishing track. (Test_PTF removed from the dashboard 2026-12-06.)

Jobs it can start in the background:
  - run_pipeline.sh       refused while NYSE or Xetra/Euronext is open (volume_ratio
                          would read the in-progress bar)
  - pipeline/institutional_data.py Smart Money Score for the given tickers

Usage (from the repo root):
    python3 UI/dashboard/server.py            # http://localhost:8000
    python3 UI/dashboard/server.py --port 8050

Listens on 127.0.0.1 only. POSTs must carry the X-Trading-Agent header and come from the
dashboard's own origin, so other websites open in the browser can't trigger actions.
"""

import argparse
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # UI/dashboard/ -> repo root
os.chdir(ROOT)  # the modules below use ./data paths
sys.path.insert(0, ROOT)
import repo_paths  # noqa: E402,F401  (adds pipeline/, scan/, monitors/, trades/, tools/ - 2026-12-06)

import yfinance as yf

from cert_barrier_monitor import CERTS
from macro_public import public_regime, public_report
from test_portfolio import ticker_currency

DB_PATH = "data/scan_tracking.db"
OLD_PTF_PATH = "data/test_portfolio.json"
LIVE_CACHE = "data/dashboard_live.json"
INDEX = os.path.join(ROOT, "UI", "dashboard", "index.html")
FX_CCYS = ("USD", "JPY", "GBP", "CNY")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-=^]{0,14}$")
PY = sys.executable


def read_json(path, default=None):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


# ── market hours ────────────────────────────────────────────────────────────

MARKETS = [  # (name, tz, open, close) — weekdays only, exchange holidays not modelled
    ("NYSE", "America/New_York", time(9, 30), time(16, 0)),
    ("Xetra/Euronext", "Europe/Berlin", time(9, 0), time(17, 30)),
]


def market_status():
    out = []
    for name, tz, o, c in MARKETS:
        now = datetime.now(ZoneInfo(tz))
        out.append({"market": name, "open": now.weekday() < 5 and o <= now.time() < c,
                    "local_time": now.strftime("%H:%M")})
    return {"markets": out, "any_open": any(m["open"] for m in out)}


# ── scans ───────────────────────────────────────────────────────────────────

def scan_payload(scan_date=None):
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    dates = [r[0] for r in con.execute(
        "SELECT scan_date FROM scan_test_group GROUP BY scan_date ORDER BY scan_date DESC")]
    d = scan_date if scan_date in dates else (dates[0] if dates else None)
    rows = [dict(r) for r in con.execute("SELECT * FROM scan_test_group WHERE scan_date = ?", (d,))]
    con.close()
    return {"dates": dates, "date": d, "rows": rows}


def scan_history():
    """Every candidate of every scan, slimmed down — for the verdict scorecard."""
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT scan_date, ticker, conviction, setup, entry, stop, target, rr_planned, f_score, "
        "sector, final_verdict, risk_manager_verdict FROM scan_test_group ORDER BY scan_date")]
    con.close()
    return rows


# ── human portfolio ─────────────────────────────────────────────────────────

FX_CACHE = {"at": None, "data": {}}
FX_LOCK = threading.Lock()
FX_PAIR = {"USD": "EURUSD=X", "GBp": "EURGBP=X", "GBP": "EURGBP=X", "JPY": "EURJPY=X", "CNY": "EURCNY=X"}


def eur_rate_history():
    """{pair: [(date iso, units of the currency per 1 EUR)]} daily, last ~14 months, cached 10 min.
    The newest value is today's (live during the day)."""
    now = datetime.now()
    if FX_CACHE["at"] and (now - FX_CACHE["at"]).total_seconds() < 600:
        return FX_CACHE["data"]
    out = {}
    with FX_LOCK:  # own lock: perf_payload calls portfolio_payload while holding YF_LOCK
        for pair in sorted(set(FX_PAIR.values())):
            try:
                h = yf.Ticker(pair).history(period="14mo")["Close"].dropna()
                out[pair] = [(d.strftime("%Y-%m-%d"), float(v)) for d, v in h.items()]
            except Exception:
                out[pair] = FX_CACHE["data"].get(pair, [])
    FX_CACHE.update(at=now, data=out)
    return out


def add_eur_rates(rows):
    """Dashboard shows prices in EUR (user decision 2026-12-11). One rate per trade, so the EUR
    prices give the same P&L % as the stored ones: open trades at today's rate, closed trades at
    the rate of the sale day. r["eur_per_unit"] multiplies a price in r["ccy"] into EUR."""
    hist = eur_rate_history() if any(r["ccy"] != "EUR" for r in rows) else {}
    for r in rows:
        if r["ccy"] == "EUR":
            r.update(eur_per_unit=1.0, fx_rate=None, fx_date=None)
            continue
        series = hist.get(FX_PAIR.get(r["ccy"], ""), [])
        day = r["exit_date"] if r["status"] == "CLOSED" and r["exit_date"] else "9999"
        pt = next((p for p in reversed(series) if p[0] <= day), None)
        if not pt:
            r.update(eur_per_unit=None, fx_rate=None, fx_date=None)
            continue
        r.update(eur_per_unit=(1 / pt[1]) / (100 if r["ccy"] == "GBp" else 1), fx_rate=pt[1], fx_date=pt[0])


def portfolio_payload():
    """The scan's BUY picks the user tracks by hand (table portfolio_human, filled nightly by
    portfolio_human/portfolio_human.py sync). Read only: closing stays with that script's CLI."""
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT * FROM portfolio_human WHERE status IN ('OPEN', 'CLOSED') ORDER BY entry_date, id")]
    except sqlite3.OperationalError:  # table not created yet
        rows = []
    con.close()
    idx, today = report_index(), date.today().isoformat()
    for r in rows:
        r["ccy"] = ticker_currency(r["ticker"])
    add_eur_rates(rows)
    for r in rows:
        # a report belongs to the trade when it is for the same ticker and dated inside the
        # holding window (a ticker bought twice, like SAN.PA, must not pick up the older trade's)
        base, end = r["ticker"].split(".")[0].upper(), r["exit_date"] or today
        r["reports"] = [x for x in idx if x["base"] == base and r["entry_date"] <= x["date"] <= end]
        # risk level = the colour of section 3 ("handling in the current scenario") of the newest report
        r["risk"] = None
        newest = next((x for x in r["reports"] if x["spec"]), None)
        if r["status"] == "OPEN" and newest:
            try:
                with open(os.path.join(ROOT, os.path.dirname(newest["path"]), f"{base}_spec.json"), encoding="utf-8") as fh:
                    r["risk"] = {"color": json.load(fh)["section3"]["color"], "date": newest["date"], "path": newest["path"]}
            except (OSError, ValueError, KeyError):
                pass
    return rows


# ── ticker reports ──────────────────────────────────────────────────────────

REPORT_SOURCES = [  # (glob under the repo root, label) - top-level files only, not the
    # intraday / superseded / manual subfolders of a picks-report day
    ("data/picks daily report/*/*_trade_report_*.pdf", "Picks report"),
    ("portfolio_human/reports/*.pdf", "Review"),
]
REPORT_RE = re.compile(r"^([A-Z0-9]+)_([a-z_]+)_(\d{4}-\d{2}-\d{2})\.pdf$")


def report_index():
    """Every per-ticker report PDF, newest first: base ticker (no exchange suffix, as the files
    are named), date, kind, and the path relative to the repo root (the key /report serves)."""
    import glob
    out = []
    for pattern, source in REPORT_SOURCES:
        for f in glob.glob(os.path.join(ROOT, pattern)):
            m = REPORT_RE.match(os.path.basename(f))
            if not m:
                continue  # e.g. human_portfolio_weekly_*.pdf: not about one ticker
            kind = m.group(2).replace("_", " ")
            spec = os.path.join(os.path.dirname(f), f"{m.group(1)}_spec.json")  # picks reports: the PDF's source
            out.append({"base": m.group(1), "date": m.group(3), "source": source,
                        "kind": "trade report" if source == "Picks report" else kind,
                        "path": os.path.relpath(f, ROOT).replace(os.sep, "/"),
                        "spec": os.path.isfile(spec)})
    out.sort(key=lambda x: (x["date"], x["source"] == "Picks report"), reverse=True)
    return out


PERF_CACHE = {"at": None, "data": None}
# yfinance shares state between threads: a batched download running next to the live-price
# fetch hung both requests. Every Yahoo fetch goes through this lock, one at a time.
YF_LOCK = threading.Lock()
SPX = "^GSPC"  # the index portfolio_human compares with
MSCI = "URTH"  # MSCI World, via the iShares MSCI World ETF (USD): 2nd benchmark of the Trades chart (2026-12-12)
PTF_SLOT_EUR = 1000      # "Our portfolio" view (2026-12-25): each trade is worth EUR 1,000 at its entry...
PTF_CAPITAL_EUR = 10000  # ...and at most 10 are open at once, so the portfolio is EUR 10,000


def portfolio_eur(rows, trades, days, price_on, slot=PTF_SLOT_EUR, capital=PTF_CAPITAL_EUR):
    """Daily result of the human portfolio on its own, in euros (Trades tab, "Our portfolio", 2026-12-25).
    Every trade is worth `slot` euros at its entry price. On each day the result is the gain or loss
    booked on the trades closed by then (at their exit price) plus the open trades at that day's
    close; `pct` divides it by `capital`, so money waiting in cash counts. Each stock in its own
    currency, like the other lines. `trades` is _portfolio_perf's dict (with _e0/_e1/_end/closed);
    price_on(row, day) gives the trade's close on or before that day (None if none)."""
    rows = [r for r in rows if trades[r["id"]]["_e0"]]
    if not rows:
        return {"slot": slot, "capital": capital, "start": None, "series": [], "peak_n": 0, "open_n": 0, "closed_n": 0}
    s0 = min(r["entry_date"] for r in rows)
    booked, series = set(), []
    for d in [s0] + [x for x in days if x > s0]:
        real = opn = 0.0
        held, opened, closed = [], [], []
        for r in rows:
            t = trades[r["id"]]
            if d < r["entry_date"]:
                continue
            if r["entry_date"] == d:
                opened.append(r["ticker"])
            if t["closed"] and d >= t["_end"]:
                real += slot * (t["_e1"] / t["_e0"] - 1)
                if r["id"] not in booked:
                    booked.add(r["id"])
                    closed.append(r["ticker"])
                continue
            v = price_on(r, d) or t["_e0"]
            opn += slot * (v / t["_e0"] - 1)
            held.append(r["ticker"])
        series.append({"date": d, "eur": round(real + opn, 2), "pct": round((real + opn) / capital * 100, 3),
                       "real": round(real, 2), "open": round(opn, 2), "n": len(held), "closed_n": len(booked),
                       "opened": opened, "closed": closed})
    last = series[-1]
    return {"slot": slot, "capital": capital, "start": s0, "series": series,
            "peak_n": max(p["n"] for p in series), "open_n": last["n"], "closed_n": last["closed_n"]}


def portfolio_perf(force=False):
    """Daily lines of the human portfolio vs the S&P 500, in each stock's own currency: no
    currency conversion (the user's rule, 2026-12-06). Entry and exit prices and the S&P entry
    come from portfolio_human; the days in between from Yahoo closes.
    Two lines, one for the open trades and one for the closed trades, each equal weight: each
    trading day the line's return is the average of that day's EUR return of every trade of the
    group held that day (a trade joins after its entry day's price and leaves on the first day
    on/after its exit, booked at the exit price); days with none return 0 (cash). Compounded
    from the group's first entry; the closed line stops at the last exit. The S&P line is the
    index bought and held over the same dates. Cached 10 minutes; force=True refetches.
    Added 2026-12-12: a third line, "all" (every trade, open and closed, same rule), drawn on the
    Trades tab, and an "msci" value on every point (MSCI World, bought and held like the S&P).
    Added 2026-12-25: "portfolio", the trades on their own in euros (see portfolio_eur)."""
    with YF_LOCK:  # a second caller waits, then gets the cached result
        if not force and PERF_CACHE["data"] and (datetime.now() - PERF_CACHE["at"]).total_seconds() < 600:
            return PERF_CACHE["data"]
        return _portfolio_perf()


def _portfolio_perf():
    import bisect
    from datetime import timedelta
    now = datetime.now()
    rows = [r for r in portfolio_payload() if r["entry_price"] and r["entry_date"]]
    if not rows:
        return {"trades": {}, "lines": {}, "fetched": now.isoformat(timespec="seconds")}
    start = min(r["entry_date"] for r in rows)
    fetch_from = (date.fromisoformat(start) - timedelta(days=10)).isoformat()
    symbols = sorted({r["ticker"] for r in rows}) + [SPX, MSCI]

    closes = {t: {} for t in symbols}
    try:  # one batched request: per-symbol calls took ~60 s
        df = yf.download(symbols, start=fetch_from, progress=False, auto_adjust=True, threads=True, timeout=20)["Close"]
        for t in symbols:
            if t in df:
                col = df[t].dropna()
                closes[t] = {ts.strftime("%Y-%m-%d"): float(c) for ts, c in col.items()}
    except Exception:
        pass
    for r in rows:  # Yahoo gave nothing for a ticker: fall back to the prices portfolio_human stored
        c = closes[r["ticker"]]
        if not c:
            c[r["entry_date"]] = r["entry_price"]
            if r["last_date"] and r["last_price"]:
                c[r["last_date"]] = r["last_price"]
    keys = {t: sorted(v) for t, v in closes.items()}

    def on(t, d):  # last close on or before d (None if none)
        k = keys.get(t, [])
        i = bisect.bisect_right(k, d) - 1
        return closes[t][k[i]] if i >= 0 else None

    def eur(t, ccy, d, local=None):  # name kept from the EUR version: now the plain local price
        return local if local is not None else on(t, d)

    today = date.today().isoformat()
    days = sorted({d for t in symbols for d in closes[t] if start <= d <= today})
    trades = {}
    for r in rows:
        closed = r["status"] == "CLOSED" and r["exit_date"] and r["exit_price"]
        end_d = r["exit_date"] if closed else (keys[r["ticker"]][-1] if keys.get(r["ticker"]) else today)
        e0 = eur(r["ticker"], r["ccy"], r["entry_date"], r["entry_price"])
        e1 = eur(r["ticker"], r["ccy"], end_d, r["exit_price"] if closed else None)
        s0 = eur(SPX, "USD", r["entry_date"], r["sp500_entry"] or None)
        s1 = eur(SPX, "USD", end_d)
        trades[r["id"]] = {
            "ret_eur": round((e1 / e0 - 1) * 100, 2) if e0 and e1 else None,
            "spx_eur": round((s1 / s0 - 1) * 100, 2) if s0 and s1 else None,
            "entry_eur": e0, "end_eur": e1, "end_date": end_d, "closed": bool(closed),
            "_e0": e0, "_e1": e1, "_end": end_d,
        }

    def line(subset, until=None):
        """Equal-weight daily line of `subset`, from its first entry (to `until`, if given)."""
        if not subset:
            return {"start": None, "series": []}
        s0 = min(r["entry_date"] for r in subset)
        nav, prev, done = 1.0, {}, set()
        spx0, msci0 = eur(SPX, "USD", s0), eur(MSCI, "USD", s0)
        series = [{"date": s0, "pf": 0.0, "spx": 0.0, "msci": 0.0 if msci0 else None, "n": 0, "tickers": []}]
        for d in days:
            if d <= s0:
                continue
            if until and d > until:
                break
            rets, held = [], []
            for r in subset:
                t = trades[r["id"]]
                if r["id"] in done or d <= r["entry_date"] or not t["_e0"]:
                    continue
                last = t["closed"] and d >= t["_end"]
                v = t["_e1"] if last else eur(r["ticker"], r["ccy"], d)
                p = prev.get(r["id"], t["_e0"])
                if v:
                    rets.append(v / p - 1)
                    prev[r["id"]] = v
                held.append(r["ticker"])
                if last:
                    done.add(r["id"])
            nav *= 1 + (sum(rets) / len(rets) if rets else 0.0)
            sx, mx = eur(SPX, "USD", d), eur(MSCI, "USD", d)
            series.append({"date": d, "pf": round((nav - 1) * 100, 2),
                           "spx": round((sx / spx0 - 1) * 100, 2) if sx and spx0 else None,
                           "msci": round((mx / msci0 - 1) * 100, 2) if mx and msci0 else None,
                           "n": len(held), "tickers": held})
        return {"start": s0, "series": series}

    open_rows = [r for r in rows if not trades[r["id"]]["closed"]]
    closed_rows = [r for r in rows if trades[r["id"]]["closed"]]
    last_exit = max((trades[r["id"]]["_end"] for r in closed_rows), default=None)
    lines = {"open": line(open_rows), "closed": line(closed_rows, until=last_exit), "all": line(rows)}
    portfolio = portfolio_eur(rows, trades, days, lambda r, d: eur(r["ticker"], r["ccy"], d))
    for t in trades.values():
        for k in ("_e0", "_e1", "_end"):
            t.pop(k)
    data = {"trades": trades, "lines": lines, "portfolio": portfolio, "fetched": now.isoformat(timespec="seconds")}
    PERF_CACHE.update(at=now, data=data)
    return data


# ── My portfolio tab (2026-12-13): ticker search and closing prices for a visitor's own portfolio.
#    Read only, and nothing is stored here: the portfolio itself lives in the visitor's browser. ──
ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
MY_MAX_SYMBOLS = 32                     # 30 holdings + the two benchmarks the page always asks for
MY_BENCH = {SPX, MSCI}                  # allowed although "^GSPC" does not fit TICKER_RE
SEARCH_CACHE, MY_PRICE_CACHE = {}, {}
_UNIVERSE = {"at": None, "rows": []}


def local_universe():
    """The watchlist with each ticker's sector (no company names are kept locally). Cached 10 minutes."""
    now = datetime.now()
    if _UNIVERSE["at"] and (now - _UNIVERSE["at"]).total_seconds() < 600:
        return _UNIVERSE["rows"]
    fund = (read_json("data/fundamental_data.json", {}) or {}).get("fundamentals") or {}
    try:
        with open("data/watchlist.txt", encoding="utf-8") as fh:
            syms = [s.strip().upper() for s in fh if s.strip() and not s.startswith("#")]
    except OSError:
        syms = sorted(fund)
    rows = [{"symbol": s, "name": "", "exch": "", "sector": (fund.get(s) or {}).get("sector") or "", "source": "watchlist"}
            for s in syms if TICKER_RE.match(s)]
    _UNIVERSE.update(at=now, rows=rows)
    return rows


def search_symbols(q):
    """Ticker, ISIN or company name -> [{symbol, name, exch, sector}]: watchlist tickers that start with the
    query, then Yahoo's search (yfinance >= 0.2.44), which also takes names and ISINs. Equities and ETFs only."""
    q = (q or "").strip()[:40]
    key = q.upper()
    if not q:
        return {"results": []}
    if key in SEARCH_CACHE:
        return SEARCH_CACHE[key]
    out, seen = [], set()
    if not ISIN_RE.match(key):
        for r in local_universe():
            if r["symbol"].startswith(key):
                out.append(dict(r))
                seen.add(r["symbol"])
                if len(out) >= 6:
                    break
    remote_error = None
    try:
        try:
            quotes = yf.Search(q, max_results=10, news_count=0).quotes
        except TypeError:                                   # older Search() without those arguments
            quotes = yf.Search(q).quotes
        for x in quotes:
            sym = str(x.get("symbol") or "").upper()
            if not TICKER_RE.match(sym) or x.get("quoteType") not in ("EQUITY", "ETF"):
                continue
            hit = {"symbol": sym, "name": x.get("longname") or x.get("shortname") or "",
                   "exch": x.get("exchDisp") or x.get("exchange") or "", "sector": x.get("sectorDisp") or x.get("sector") or "",
                   "source": "yahoo"}
            if sym in seen:                                 # a watchlist hit: take Yahoo's name for it
                for r in out:
                    if r["symbol"] == sym:
                        r.update(name=hit["name"], exch=hit["exch"], sector=r["sector"] or hit["sector"])
                continue
            seen.add(sym)
            out.append(hit)
    except AttributeError:
        remote_error = "this yfinance has no search: run  pip install -U yfinance"
    except Exception as e:
        remote_error = str(e)[:200]
    res = {"results": out[:12], "remote_error": remote_error}
    if not remote_error:
        SEARCH_CACHE[key] = res
    return res


def my_prices(symbols, start):
    """Daily closes (adjusted) from `start` for up to MY_MAX_SYMBOLS tickers, with each one's currency.
    The page computes the portfolio line itself, so weights can change without a new download. Cached 10 min."""
    from datetime import timedelta
    syms = []
    for s in str(symbols or "").upper().split(","):
        s = s.strip()
        if s and (TICKER_RE.match(s) or s in MY_BENCH) and s not in syms:
            syms.append(s)
    if not syms:
        raise BadRequest("no valid symbols")
    if len(syms) > MY_MAX_SYMBOLS:
        raise BadRequest(f"at most {MY_MAX_SYMBOLS} symbols")
    try:
        d0 = date.fromisoformat(str(start))
    except ValueError:
        raise BadRequest("start must be a date (YYYY-MM-DD)")
    today = date.today()
    if d0 > today or (today - d0).days > 3 * 366:
        raise BadRequest("start must be within the last 3 years")
    key = (tuple(sorted(syms)), d0.isoformat())
    with YF_LOCK:
        hit = MY_PRICE_CACHE.get(key)
        if hit and (datetime.now() - hit["at"]).total_seconds() < 600:
            return hit["data"]
        closes = {s: {} for s in syms}
        try:
            df = yf.download(syms, start=(d0 - timedelta(days=10)).isoformat(), progress=False,
                             auto_adjust=True, threads=True, timeout=20)["Close"]
            if hasattr(df, "columns"):
                for s in syms:
                    if s in df:
                        closes[s] = {ts.strftime("%Y-%m-%d"): float(c) for ts, c in df[s].dropna().items()}
            else:                                           # one symbol on an older yfinance: a Series
                closes[syms[0]] = {ts.strftime("%Y-%m-%d"): float(c) for ts, c in df.dropna().items()}
        except Exception:
            pass
        data = {"closes": closes, "ccy": {s: ticker_currency(s) for s in syms},
                "missing": [s for s in syms if not closes[s]], "fetched": datetime.now().isoformat(timespec="seconds")}
        MY_PRICE_CACHE[key] = {"at": datetime.now(), "data": data}
        return data


def open_portfolio_tickers():
    return {r["ticker"] for r in portfolio_payload() if r["status"] == "OPEN"}


# ── market context ──────────────────────────────────────────────────────────

def market_payload():
    regime = read_json("data/macro_regime.json", {})
    sent = read_json("data/sentiment_data.json", {})
    rot = read_json("data/sector_rotation.json", {})
    return {
        "regime": {k: regime.get(k) for k in ("generated_at", "regime", "confidence", "growth", "inflation",
                                              "favored_sectors", "dalio_cycle", "minsky_score")},
        "sentiment": {"generated_at": sent.get("generated_at"), "composite_score": sent.get("composite_score"),
                      "composite_label": sent.get("composite_label"), "fear_greed": sent.get("cnn_fear_greed"),
                      "vix": sent.get("vix")},
        "rotation": rot,
    }


# ── live prices ─────────────────────────────────────────────────────────────

def all_tickers():
    old = read_json(OLD_PTF_PATH, {"positions": []})
    t = {p["ticker"] for p in old["positions"]} | open_portfolio_tickers()
    t |= {u["ticker"] for c in CERTS for u in c["underlyings"]}
    t |= {r["ticker"] for r in scan_history()}
    return sorted(t)


def fetch_close(ticker):
    try:
        h = yf.Ticker(ticker).history(period="5d").dropna(subset=["Close"])
        return ticker, (float(h["Close"].iloc[-1]) if not h.empty else None)
    except Exception:
        return ticker, None


def booked_exit(p):
    """Old test portfolio: first day the low touched the stop or the high the target since entry,
    booked at that level (or the open, if it gapped through)."""
    if p.get("kind") == "long_term":
        return p["ticker"], None
    try:
        h = yf.Ticker(p["ticker"]).history(start=p["entry_date"]).dropna(subset=["Close"])
    except Exception:
        return p["ticker"], None
    for ts, r in h.iloc[1:].iterrows():  # entry day itself excluded: entered at that close
        if r["Low"] <= p["stop"]:
            return p["ticker"], {"date": ts.strftime("%Y-%m-%d"), "kind": "STOP", "price": min(float(r["Open"]), p["stop"])}
        if r["High"] >= p["target"]:
            return p["ticker"], {"date": ts.strftime("%Y-%m-%d"), "kind": "TARGET", "price": max(float(r["Open"]), p["target"])}
    return p["ticker"], None


def fetch_live():
    tickers = all_tickers()
    fx_pairs = [f"EUR{c}=X" for c in FX_CCYS]
    old = read_json(OLD_PTF_PATH, {"positions": []})
    with YF_LOCK, ThreadPoolExecutor(max_workers=16) as ex:
        got = dict(ex.map(fetch_close, tickers + fx_pairs))
        exits = dict(ex.map(booked_exit, old["positions"]))
    # EUR value of 1 unit of each quote currency (EURUSD=X is USD per EUR)
    fx = {"EUR": 1.0}
    for c in FX_CCYS:
        r = got.get(f"EUR{c}=X")
        fx[c] = 1 / r if r else None
    fx["GBp"] = fx["GBP"] / 100 if fx.get("GBP") else None
    live = {"fetched": datetime.now().isoformat(timespec="seconds"),
            "prices": {t: got.get(t) for t in tickers}, "fx": fx, "old_exits": exits}
    with open(LIVE_CACHE, "w") as f:
        json.dump(live, f, indent=1)
    return live


def data_payload(scan_date=None):
    old = read_json(OLD_PTF_PATH, {"positions": []})
    for p in old["positions"]:
        p["ccy"] = ticker_currency(p["ticker"])
    return {"portfolio": portfolio_payload(), "scan": scan_payload(scan_date), "scan_history": scan_history(), "old": old,
            "certs": CERTS, "institutional": read_json("data/institutional.json", {"tickers": {}}),
            "market": market_payload(), "hours": market_status(), "jobs": jobs_list(),
            "live": read_json(LIVE_CACHE), "served": datetime.now().isoformat(timespec="seconds")}


# ── daily macro report (data/daily_macro_report/macro_report_<date>.md, saved by /macro) ──
# Read only. Shown in the dashboard's Macro tab (added 2026-12-06).
MACRO_DIR = os.path.join(ROOT, "data", "daily_macro_report")
MACRO_RE = re.compile(r"^macro_report_(\d{4}-\d{2}-\d{2})\.md$")
_PICKS_FACTS = None


def macro_files():
    """{date: path} of every saved macro report."""
    try:
        names = os.listdir(MACRO_DIR)
    except OSError:
        return {}
    return {m.group(1): os.path.join(MACRO_DIR, n) for n in names if (m := MACRO_RE.match(n))}


def macro_verdict(text):
    """[{label, value}] from the report's MACRO VERDICT box; a label or value that wraps onto
    the next line of the box is joined back (e.g. "Directional" + "Bias")."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if "MACRO VERDICT" in line), None)
    if start is None:
        return []
    rows = []
    for raw in lines[start + 1:]:
        line = raw.strip()
        if line.startswith("└") or line.startswith("```"):
            break
        if not line.startswith("│"):
            continue                                    # ├────┤ separators
        inner = line.strip("│").rstrip()
        body = inner.strip()
        if not body:
            continue
        indent = len(inner) - len(inner.lstrip())
        m = re.match(r"([^:]+?)\s*:\s*(.*)$", body)
        if m and indent < 6:
            rows.append({"label": m.group(1).strip(), "value": m.group(2).strip()})
        elif rows and indent >= 6:
            rows[-1]["value"] = f'{rows[-1]["value"]} {body}'.strip()
        elif rows:  # "Bias      Kindleberger ...": label word, then the value's next line
            parts = re.split(r"\s{2,}", body, maxsplit=1)
            word, more = parts[0], parts[1] if len(parts) > 1 else ""
            rows[-1]["label"] = f'{rows[-1]["label"]} {word}'
            if more.strip():
                rows[-1]["value"] = f'{rows[-1]["value"]} {more.strip()}'
    return rows


def macro_tracker_tags(path):
    """How the tracker reads the report: picks_report/picks_facts.macro_tags() ->
    {tailwind: [...], headwind: [...]} in the tracker's sector names; None if unavailable."""
    global _PICKS_FACTS
    if _PICKS_FACTS is None:
        try:
            spec = importlib.util.spec_from_file_location("picks_facts", os.path.join(ROOT, "picks_report", "picks_facts.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _PICKS_FACTS = mod
        except Exception:
            _PICKS_FACTS = False
    if not _PICKS_FACTS:
        return None
    try:
        tags = _PICKS_FACTS.macro_tags(Path(path))
    except Exception:
        return None
    return {"tailwind": tags[0], "headwind": tags[1]} if tags else None


# ── pipeline inputs for the Macro tab's charts (economic clock, yield curve, inflation, cross-asset;
#    added 2026-12-12). These are the newest pipeline files, not a copy saved with each report: the
#    page says so when their date is not the report's. Read only. ──
FRED_YOY_RE = re.compile(r"(core CPI|CPI|core PCE|PCE) YoY: ([+-]?\d+(?:\.\d+)?)%")


def _fred_score(detail):
    """macro_data_fred.py writes its score only inside the detail text: "score +0.20 (...)"."""
    m = re.search(r"score ([+-]?\d+(?:\.\d+)?)", detail or "")
    return float(m.group(1)) if m else None


def macro_inputs():
    reg = read_json("data/macro_regime.json", {}) or {}
    fred = read_json("data/macro_fred.json", {}) or {}
    sent = read_json("data/sentiment_data.json", {}) or {}
    rot = read_json("data/sector_rotation.json", {}) or {}  # Macro tab sector scoreboard (2026-12-15)
    bubble = read_json("data/bubble_watch.json", {}) or {}  # Macro tab bubble watch in plain words (2026-12-15)
    yoy = {}
    for name, v in FRED_YOY_RE.findall(fred.get("inflation_detail") or ""):
        yoy.setdefault(name, float(v))
    return {
        "regime": {k: reg.get(k) for k in ("generated_at", "regime", "confidence", "growth", "inflation", "inflation_level",
                                            "cpi_yoy", "favored_sectors", "indicators")},
        "fred": {"generated_at": fred.get("generated_at"), "status": fred.get("status"),
                 "growth": fred.get("growth"), "inflation": fred.get("inflation"),
                 "growth_score": _fred_score(fred.get("growth_detail")),
                 "inflation_score": _fred_score(fred.get("inflation_detail")),
                 "growth_detail": fred.get("growth_detail"), "inflation_detail": fred.get("inflation_detail"), "yoy": yoy,
                 "divergence": (fred.get("vs_market_regime") or {}).get("status"),
                 "indicators": {k: (x or {}).get("latest_value") for k, x in (fred.get("indicators") or {}).items()}},
        "sentiment": {"generated_at": sent.get("generated_at"), "fear_greed": sent.get("cnn_fear_greed"),
                      "composite_score": sent.get("composite_score"), "composite_label": sent.get("composite_label")},
        "rotation": {k: rot.get(k) for k in ("generated_at", "benchmarks", "us_sectors", "us_industries", "eu_sectors")},
        "bubble": public_regime({"bubble_watch": bubble})["bubble_watch"],
    }


# ── calendar for the Macro tab (added 2026-12-15): the "Upcoming" lists of the saved macro reports (the
#    newest report's wording wins) and the pipeline's earnings scan. Report dates have no year: an event
#    takes its report's year, or the next one when that would put it more than two months back. ──
CAL_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
CAL_DATE_RE = re.compile(r"^\s*(?:(?:mon|tue|wed|thu|fri|sat|sun)\w*\.?\s+)?(\d{1,2})(?:\s*[–-]\s*(\d{1,2}))?\s+"
                         r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\.?"
                         r"(?:\s+(\d{1,2}:\d{2})(?:\s*(ET|CET|CEST|GMT|BST|UTC|JST))?)?\s*", re.I)
# keyword -> (short label, kind). The first match names the event; events with the same label a day apart are one event.
CAL_KEYS = [(r"\bFOMC\b|\bFed\b", "FOMC", "cb"), (r"\bECB\b", "ECB", "cb"), (r"\bBoJ\b", "BoJ", "cb"), (r"\bBoE\b", "BoE", "cb"),
            (r"\bSNB\b", "SNB", "cb"), (r"\bPBoC\b", "PBoC", "cb"), (r"\bRBA\b", "RBA", "cb"), (r"\bBoC\b", "BoC", "cb"),
            (r"\bcore PCE\b|\bPCE\b", "PCE", "macro"), (r"\bGDP\b", "GDP", "macro"), (r"\bPPI\b", "PPI", "macro"),
            (r"\bHICP\b", "HICP", "macro"), (r"\bCPI\b", "CPI", "macro"), (r"payroll|\bNFP\b|jobs report", "Jobs", "macro"),
            (r"retail sales", "Retail", "macro"), (r"\bISM\b|\bPMI\b", "PMI", "macro"), (r"jobless claims", "Claims", "macro"),
            (r"confidence|sentiment", "Confidence", "macro"),
            (r"witching", "Witching", "macro"), (r"\bearnings\b", "Earnings", "earnings"), (r"hearing|testimony", "Hearing", "macro")]
_CAL_MD = re.compile(r"\*\*|__|`|⚠\s*")


def _cal_plain(s):
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", _CAL_MD.sub("", s or "")).strip(" .;")


def _cal_date(day, month, ref):
    d = date(ref.year, month, day)
    return date(ref.year + 1, month, day) if (ref - d).days > 60 else d


def _cal_event(when, title, note, hot, ref):
    """{start, end, time, title, note, label, kind, hot} or None when `when` holds no date."""
    m = CAL_DATE_RE.match(when or "")
    rel = re.search(r"\b(tonight|today|tomorrow)\b", f"{when} {title}", re.I)
    if m:
        start = _cal_date(int(m.group(1)), CAL_MONTHS[m.group(3).lower()[:3]], ref)
        end = _cal_date(int(m.group(2)), CAL_MONTHS[m.group(3).lower()[:3]], ref) if m.group(2) else start
        time_ = " ".join(x for x in (m.group(4), m.group(5)) if x) or None
        rest = (when or "")[m.end():].strip(" —–-:")
        title = f"{rest} {title}".strip() if rest else title
    elif rel:
        start = end = ref + timedelta(days=1 if rel.group(1).lower() == "tomorrow" else 0)
        time_ = None
    else:
        return None
    title, note = _cal_plain(title), _cal_plain(note)
    if not title:
        return None
    words = [w for w in re.findall(r"[A-Za-z][\w&'.-]*", title) if not re.fullmatch(r"US|EU|EZ|UK|Q\d|final|flash|prelim\w*|the", w, re.I)]
    hits = [(l, k) for pat, l, k in CAL_KEYS if re.search(pat, title, re.I)]
    key, kind = hits[0] if hits else ((words or [title])[0][:12], "macro")
    label = "/".join(dict.fromkeys(l for l, _ in hits[:2])) or key  # "Q3 GDP third estimate; PCE (Nov)" -> "PCE/GDP"
    return {"start": start.isoformat(), "end": max(start, end).isoformat(), "time": time_, "title": title, "note": note,
            "label": label, "key": key, "kind": kind, "hot": bool(hot)}


def _cal_report_events(text, ref):
    out, on = [], False
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r"^\*\*Upcoming", line, re.I):
            on = True
            continue
        if not on:
            continue
        if not line:
            if out:
                on = False
            continue
        hot = "⚠" in line
        if line.startswith(("- ", "* ")):
            body = line[2:].strip()
            m = re.match(r"^(?:⚠\s*)?\*\*(.+?)\*\*\s*(.*)$", body)
            if m:
                head, rest = _cal_plain(m.group(1)), m.group(2).strip()
                parts = re.split(r"\s+[—–]\s+", head, maxsplit=1)
                if len(parts) == 2 and CAL_DATE_RE.match(parts[0]):
                    when, title = parts
                elif CAL_DATE_RE.match(head):  # "**Wed 9 Dec** FOMC decision"
                    when, title, rest = head, re.sub(r"^[—–:-]\s*", "", rest), ""
                else:
                    when, title = "", head
                rest = re.sub(r"^\+\s*", "", rest)
                if rest.startswith("("):
                    rest = rest[1:].replace(")", "", 1)
                ev = _cal_event(when, title, rest, hot, ref)
                out += [ev] if ev else []
            else:
                for part in re.split(r";\s+", _cal_plain(body)):
                    m2 = CAL_DATE_RE.match(part)
                    ev = _cal_event(part[:m2.end()], part[m2.end():], "", hot, ref) if m2 else None
                    out += [ev] if ev else []
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 2 and not re.fullmatch(r"[-: |]*", line) and cells[0].lower() != "date":
                note = cells[2] if len(cells) > 2 and cells[2] not in ("—", "-") else ""
                whens, titles = re.split(r"\s+/\s+", _cal_plain(cells[0])), re.split(r"\s+/\s+", cells[1])
                pairs = zip(whens, titles) if len(whens) > 1 and len(whens) == len(titles) else [(whens[0], cells[1])]  # "6 Jan / 13 Jan" | "HICP / CPI"
                for when, title in pairs:
                    ev = _cal_event(when, title, note, hot, ref)
                    out += [ev] if ev else []
        elif line.startswith("#") or out:
            on = False
    return out


def macro_calendar(files, max_age_days=45):
    """Events from the reports of the last `max_age_days` and the earnings scan, oldest first."""
    dates = sorted(files)
    if not dates:
        return {"events": [], "as_of": None}
    newest = date.fromisoformat(dates[-1])
    events = []  # newest report last, so its wording replaces the older one
    for d in dates:
        ref = date.fromisoformat(d)
        if (newest - ref).days > max_age_days:
            continue
        try:
            with open(files[d], encoding="utf-8", errors="replace") as f:
                found = _cal_report_events(f.read(), ref)
        except OSError:
            continue
        for ev in found:
            ev["source"] = d
            same = lambda o: o["kind"] != "earnings" and o.get("key") == ev["key"] and ev["key"] in {l for _, l, _ in CAL_KEYS} \
                and abs((date.fromisoformat(o["start"]) - date.fromisoformat(ev["start"])).days) <= 1
            events = [o for o in events if not (same(o) or (o["start"] == ev["start"] and o["title"].lower() == ev["title"].lower()))]
            events.append(ev)
    earn = read_json("data/earnings_calendar.json", {}) or {}
    for t in earn.get("tickers") or []:
        if not t.get("ticker") or not t.get("earnings_date"):
            continue
        est, lo, hi = t.get("eps_estimate"), t.get("eps_low"), t.get("eps_high")
        note = f"EPS est. {est:.2f}" + (f" (range {lo:.2f} to {hi:.2f})" if lo is not None and hi is not None else "") if isinstance(est, (int, float)) else ""
        events.append({"start": t["earnings_date"], "end": t["earnings_date"], "time": None, "title": f"{t['ticker']} earnings",
                       "note": note, "label": t["ticker"], "key": t["ticker"], "kind": "earnings", "ticker": t["ticker"],
                       "hot": (t.get("conviction") or "") in ("High", "Medium"), "source": "earnings scan"})
    events.sort(key=lambda e: (e["start"], {"cb": 0, "macro": 1, "earnings": 2}[e["kind"]], e["time"] or ""))
    return {"events": events, "as_of": dates[-1], "earnings_scan": earn.get("scan_date")}


def macro_payload(day=None):
    files = macro_files()
    dates = sorted(files, reverse=True)
    if not dates:
        return {"dates": [], "date": None}
    day = day or dates[0]
    if day not in files:
        raise BadRequest("no macro report for that date")
    with open(files[day], encoding="utf-8", errors="replace") as f:
        text = f.read()
    try:
        inputs = macro_inputs()
    except Exception:  # the charts are extra: never let them break the report
        inputs = None
    try:
        calendar = macro_calendar(files)
    except Exception:  # so is the calendar
        calendar = None
    # text = the report without desk notes (macro_public.py): the raw file never reaches the page
    return {"dates": dates, "date": day, "text": public_report(text), "verdict": macro_verdict(text),
            "tracker": macro_tracker_tags(files[day]), "inputs": inputs, "calendar": calendar}


# ── market regime: the pipeline's last readings (Market regime tab, added 2026-12-07) ──
# Read only. Since 2026-12-20 only what the page shows is sent: macro_public.public_regime().
REGIME_FILES = {"regime": "macro_regime.json", "rotation": "sector_rotation.json", "gold": "gold_regime.json",
                "bubble_watch": "bubble_watch.json", "sentiment": "sentiment_data.json"}


def regime_payload():
    return public_regime({k: read_json(os.path.join(ROOT, "data", f), {}) for k, f in REGIME_FILES.items()})


# ── request validation ──────────────────────────────────────────

class BadRequest(Exception):
    pass


def _ticker(v):
    v = str(v or "").strip().upper()
    if not TICKER_RE.match(v):
        raise BadRequest(f"invalid ticker {v!r}")
    return v


# ── background jobs ─────────────────────────────────────────────────────────

JOBS, JOBS_LOCK = {}, threading.Lock()
JOB_KINDS = {
    "pipeline": {"label": "Data pipeline (run_pipeline.sh)", "market_guard": "block"},
    "institutional": {"label": "Institutional scores", "market_guard": "confirm"},
}


def jobs_list():
    with JOBS_LOCK:
        return [{k: v for k, v in j.items() if k != "proc"} | {"log": j["log"][-400:]}
                for j in sorted(JOBS.values(), key=lambda j: j["started"], reverse=True)[:6]]


def _run_job(job, cmd):
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                             env={**os.environ, "PYTHONUNBUFFERED": "1"})
        job["proc"] = p
        for line in p.stdout:
            job["log"].append(re.sub(r"\x1b\[[0-9;]*m", "", line.rstrip("\n")))  # strip ANSI colours
        p.wait()
        job["status"] = "done" if p.returncode == 0 else f"failed (exit {p.returncode})"
    except Exception as e:
        job["log"].append(f"error: {e}")
        job["status"] = "failed"
    job["finished"] = datetime.now().isoformat(timespec="seconds")


def start_job(body):
    kind = body.get("kind")
    if kind not in JOB_KINDS:
        raise BadRequest(f"unknown job {kind!r}")
    hours = market_status()
    guard = JOB_KINDS[kind]["market_guard"]
    if hours["any_open"]:
        open_names = ", ".join(m["market"] for m in hours["markets"] if m["open"])
        if guard == "block":
            raise BadRequest(f"refused: {open_names} open — the pipeline's volume_ratio would read the "
                             f"in-progress bar. Run it pre-market or after the close.")
        if guard == "confirm" and not body.get("confirm_open"):
            return {"needs_confirm": f"{open_names} open — prices will be intraday marks, not closes. Run anyway?"}
    if kind == "pipeline":
        cmd = ["bash", "run_pipeline.sh"]
    else:
        tickers = [_ticker(t) for t in re.split(r"[\s,]+", str(body.get("tickers", "")).strip()) if t]
        if not tickers:
            raise BadRequest("give at least one ticker")
        cmd = [PY, "pipeline/institutional_data.py", *tickers[:40]]
    with JOBS_LOCK:
        if any(j["kind"] == kind and j["status"] == "running" for j in JOBS.values()):
            raise BadRequest(f"a {JOB_KINDS[kind]['label']} job is already running")
        jid = uuid.uuid4().hex[:8]
        job = JOBS[jid] = {"id": jid, "kind": kind, "label": JOB_KINDS[kind]["label"], "cmd": " ".join(cmd),
                           "status": "running", "started": datetime.now().isoformat(timespec="seconds"),
                           "finished": None, "log": []}
    threading.Thread(target=_run_job, args=(job, cmd), daemon=True).start()
    return {"job": jid}


# ── HTTP ────────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    # Keep-alive: every reply carries Content-Length. Closing the socket after each reply (HTTP/1.0)
    # made Windows reset the big /api/data reply now and then (net::ERR_CONNECTION_RESET).
    protocol_version = "HTTP/1.1"

    def do_HEAD(self):  # the browser pane probes the page with HEAD
        self.send_response(200 if urlparse(self.path).path in ("/", "/index.html") else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))  # without it some clients reset the ~600 KB /api/data reply
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, default=str).encode(), "application/json")

    def do_GET(self):
        u = urlparse(self.path)
        try:
            if u.path in ("/", "/index.html"):
                self._send(200, open(INDEX, "rb").read(), "text/html; charset=utf-8")
            elif u.path == "/report":
                # only files the report index lists: no path from the URL is opened directly
                f = parse_qs(u.query).get("f", [""])[0]
                if f not in {x["path"] for x in report_index()}:
                    return self._send(404, b"no such report", "text/plain")
                body = open(os.path.join(ROOT, f), "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'inline; filename="{os.path.basename(f)}"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path == "/api/report":
                # the spec JSON a picks-report PDF was rendered from, looked up by the PDF's index path
                f = parse_qs(u.query).get("f", [""])[0]
                hit = next((x for x in report_index() if x["path"] == f and x["spec"]), None)
                if not hit:
                    return self._json({"error": "no such report"}, 404)
                with open(os.path.join(ROOT, os.path.dirname(f), f"{hit['base']}_spec.json"), encoding="utf-8") as fh:
                    self._json(json.load(fh))
            elif u.path == "/api/data":
                self._json(data_payload(parse_qs(u.query).get("scan", [None])[0]))
            elif u.path == "/api/regime":
                self._json(regime_payload())
            elif u.path == "/api/macro":
                try:
                    self._json(macro_payload(parse_qs(u.query).get("date", [None])[0]))
                except BadRequest as e:
                    self._json({"error": str(e)}, 400)
            elif u.path == "/api/perf":
                self._json(portfolio_perf(force=parse_qs(u.query).get("force", ["0"])[0] == "1"))
            elif u.path == "/api/search":
                self._json(search_symbols(parse_qs(u.query).get("q", [""])[0]))
            elif u.path == "/api/prices":
                qs = parse_qs(u.query)
                try:
                    self._json(my_prices(qs.get("symbols", [""])[0], qs.get("start", [""])[0]))
                except BadRequest as e:
                    self._json({"error": str(e)}, 400)
            elif u.path == "/api/live":
                self._json(fetch_live())
            elif u.path == "/api/jobs":
                self._json({"jobs": jobs_list(), "hours": market_status()})
            else:
                self._send(404, b"not found", "text/plain")
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        # CSRF guard: a custom header forces a CORS preflight that this server never answers,
        # and the Origin (when sent) must be this dashboard.
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if self.headers.get("X-Trading-Agent") != "1" or (origin and origin not in (f"http://{host}",)):
            return self._json({"error": "forbidden"}, 403)
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            u = urlparse(self.path)
            if u.path == "/api/jobs":
                self._json(start_job(body))
            else:
                self._send(404, b"not found", "text/plain")
        except BadRequest as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def log_message(self, fmt, *args):
        if "/api/jobs" in (str(args[0]) if args else ""):  # args[0] is an HTTPStatus on error lines
            return  # job polling is noisy
        sys.stderr.write(f"[dashboard] {self.address_string()} {fmt % args}\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)  # localhost only
    print(f"Trading-Agent dashboard → http://localhost:{a.port}   Ctrl+C to stop")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
