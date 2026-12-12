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
from datetime import date, datetime, time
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


def portfolio_perf(force=False):
    """Daily lines of the human portfolio vs the S&P 500, in each stock's own currency: no
    currency conversion (the user's rule, 2026-12-06). Entry and exit prices and the S&P entry
    come from portfolio_human; the days in between from Yahoo closes.
    Two lines, one for the open trades and one for the closed trades, each equal weight: each
    trading day the line's return is the average of that day's EUR return of every trade of the
    group held that day (a trade joins after its entry day's price and leaves on the first day
    on/after its exit, booked at the exit price); days with none return 0 (cash). Compounded
    from the group's first entry; the closed line stops at the last exit. The S&P line is the
    index bought and held over the same dates. Cached 10 minutes; force=True refetches."""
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
    symbols = sorted({r["ticker"] for r in rows}) + [SPX]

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
        series = [{"date": s0, "pf": 0.0, "spx": 0.0, "n": 0, "tickers": []}]
        spx0 = eur(SPX, "USD", s0)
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
            sx = eur(SPX, "USD", d)
            series.append({"date": d, "pf": round((nav - 1) * 100, 2),
                           "spx": round((sx / spx0 - 1) * 100, 2) if sx and spx0 else None,
                           "n": len(held), "tickers": held})
        return {"start": s0, "series": series}

    open_rows = [r for r in rows if not trades[r["id"]]["closed"]]
    closed_rows = [r for r in rows if trades[r["id"]]["closed"]]
    last_exit = max((trades[r["id"]]["_end"] for r in closed_rows), default=None)
    lines = {"open": line(open_rows), "closed": line(closed_rows, until=last_exit)}
    for t in trades.values():
        for k in ("_e0", "_e1", "_end"):
            t.pop(k)
    data = {"trades": trades, "lines": lines, "fetched": now.isoformat(timespec="seconds")}
    PERF_CACHE.update(at=now, data=data)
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
    return {"dates": dates, "date": day, "text": text, "verdict": macro_verdict(text),
            "tracker": macro_tracker_tags(files[day])}


# ── market regime: what the pipeline read on its last run (Market regime tab, added 2026-12-07) ──
# Read only. The automated counterpart of the Macro tab: same files the ranker and /scan read.
REGIME_FILES = {"regime": "macro_regime.json", "rotation": "sector_rotation.json", "gold": "gold_regime.json",
                "bubble_watch": "bubble_watch.json", "sentiment": "sentiment_data.json",
                "earnings": "earnings_calendar.json"}


def regime_payload():
    out = {k: read_json(os.path.join(ROOT, "data", f), {}) for k, f in REGIME_FILES.items()}
    analyst = None                       # latest macro report's verdict, for the side-by-side
    files = macro_files()
    if files:
        d = max(files)
        with open(files[d], encoding="utf-8", errors="replace") as f:
            v = {x["label"]: x["value"] for x in macro_verdict(f.read())}
        analyst = {"date": d, **{k: v.get(k) for k in ("Regime", "Fragility", "Risk Posture", "Directional Bias", "Macro Bias")}}
    out["analyst"] = analyst
    return out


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
