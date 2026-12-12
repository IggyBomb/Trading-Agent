#!/usr/bin/env python3
"""
universe_log.py -- logs the WHOLE scan universe every day (~780 tickers), not only the picks,
and later fills in what each ticker did next. Added 2026-12-06.

Why: the tracker follows ~8 picks a day, chosen by the agents, so every rule idea is tested on
a few dozen trades. With every ticker logged daily (scores, labels, levels) plus its forward
returns, any filter can be tested on thousands of observations within weeks, on the same
inputs the scan saw.

Commands (run from the repo root):
  python universe_log/universe_log.py nightly            snapshot today (only if the pipeline
                                                         files are from today) + update
  python universe_log/universe_log.py snapshot [--date D] [--force]
  python universe_log/universe_log.py update             fill forward returns where bars exist
  python universe_log/universe_log.py report [--horizon 10]
  python universe_log/universe_log.py export [--out FILE.csv]

snapshot  one row per ticker from that day's pipeline files: price, setup, conviction, levels,
          composite score + rank (same function as pipeline/watchlist_ranker.py), f_score / rating,
          alt score, run-up label + HIGH RISK (same rule as the tracker), macro tag from that
          day's macro report. Also archives the day's input files (gzip) so the day can be
          replayed: data/universe_archive/<date>/.
update    forward returns 1/5/10/20 trading days from the day-0 close (dividend-adjusted), for
          the stock, the S&P 500 and the sector ETF; excess returns; best/worst move in 20
          days; whether the scan's stop or target was touched first; the scan verdict if the
          ticker was a pick that day (read from scan_tracking.db, never written).

DB: data/universe_log.db, table universe_daily (one row per snap_date + ticker).
Read-only for everything else: it never writes the pipeline files or scan_tracking.db.
"""
import argparse
import gzip
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import repo_paths  # noqa: E402,F401  (adds pipeline/, scan/, monitors/, trades/, tools/ - 2026-12-06)

DB_PATH = ROOT / "data" / "universe_log.db"
TRACKING_DB = ROOT / "data" / "scan_tracking.db"
ARCHIVE_DIR = ROOT / "data" / "universe_archive"
MACRO_DIR = ROOT / "data" / "daily_macro_report"
LOG_FILE = ROOT / "logs" / "universe_log.log"
TABLE = "universe_daily"

HORIZONS = (1, 5, 10, 20)
PATH_DAYS = 20            # best / worst move and stop-or-target window
GIVE_UP_DAYS = 45         # calendar days after which a row without 20 bars is closed as-is
EXT_OWN20, EXT_SECTOR_RS = 8.0, 4.0     # run-up label thresholds (same as the tracker)
SECTOR_ETF = {
    "Technology": "XLK", "Energy": "XLE", "Financial Services": "XLF",
    "Healthcare": "XLV", "Consumer Defensive": "XLP", "Consumer Cyclical": "XLY",
    "Industrials": "XLI", "Utilities": "XLU", "Basic Materials": "XLB",
    "Real Estate": "XLRE", "Communication Services": "XLC",
}
SPX = "^GSPC"

# files archived each day (paths relative to the repo root). market_data, fundamental_data and
# scan_test_group are not here: since 2026-12-06 the scripts that write them keep their own
# dated copies in data/<name>_history/ (common_utils.save_daily_copy).
ARCHIVE_FILES = [f"data/{n}.json" for n in (
    "alt_data", "sentiment_data", "sector_rotation",
    "macro_regime", "macro_fred", "bubble_watch", "earnings_calendar", "gold_regime",
    "watchlist_ranked", "rescued_bw", "institutional", "institutional_market",
    )] + ["scan_step1_4_output.json", "scan_short_screen_output.json"]
OWN_HISTORY = ["data/market_data_history", "data/fundamental_data_history", "data/scan_test_group_history"]

log = logging.getLogger("universe_log")

# ------------------------------------------------------------------------------------ schema
SNAP_COLS = [
    ("snap_date", "TEXT"), ("ticker", "TEXT"), ("is_eu", "INTEGER"),
    ("sector", "TEXT"), ("industry", "TEXT"), ("sector_etf", "TEXT"),
    ("ref_price", "REAL"), ("change_pct", "REAL"), ("trend", "TEXT"), ("setup", "TEXT"),
    ("conviction", "TEXT"), ("entry", "REAL"), ("stop", "REAL"), ("target", "REAL"),
    ("rr", "REAL"), ("target_atr", "REAL"), ("rsi", "REAL"), ("atr_pct", "REAL"),
    ("volume_ratio", "REAL"), ("vs_ma20_pct", "REAL"), ("vs_ma50_pct", "REAL"),
    ("vs_ma200_pct", "REAL"), ("ma20_slope", "REAL"), ("ma200_slope", "REAL"),
    ("vs_52w_high_pct", "REAL"), ("dist_support_pct", "REAL"), ("dist_resist_pct", "REAL"),
    ("short_setup", "TEXT"), ("short_conviction", "TEXT"), ("gap_event", "TEXT"),
    ("gap_direction", "TEXT"),
    ("composite", "REAL"), ("comp_rank", "INTEGER"), ("tech_score", "REAL"),
    ("fund_score", "REAL"), ("alt_score", "REAL"), ("regime_flags", "TEXT"),
    ("earnings_sessions", "INTEGER"),
    ("f_score", "REAL"), ("value_score", "REAL"), ("quality_score", "REAL"),
    ("growth_score", "REAL"), ("rating", "TEXT"), ("pe", "REAL"), ("fwd_pe", "REAL"),
    ("revenue_growth", "REAL"), ("earnings_growth", "REAL"), ("market_cap", "REAL"),
    ("alt_data_score", "REAL"), ("alt_data_signal", "TEXT"),
    ("own20_pct", "REAL"), ("sector_rs20_pts", "REAL"), ("runup_label", "TEXT"),
    ("high_risk", "INTEGER"), ("macro_tag", "TEXT"),
    ("mkt_sentiment", "REAL"), ("mkt_sentiment_label", "TEXT"),
    ("pipeline_generated_at", "TEXT"), ("snapped_at", "TEXT"),
]
OUT_COLS = [("d0_date", "TEXT"), ("d0_close", "REAL"), ("day0_from_ref_pct", "REAL"),
            # full-day volume and move on day 0 (added 2026-12-07). The snapshot's volume_ratio is
            # taken at 16:00, when US names have done only ~25% of the day's volume.
            ("d0_volume", "REAL"), ("d0_vol_ratio20", "REAL"), ("d0_vol_ratio50", "REAL"),
            ("d0_ret_pct", "REAL"), ("sec_d0_pct", "REAL")]
for _n in HORIZONS:
    OUT_COLS += [(f"ret_{_n}d", "REAL"), (f"spx_{_n}d", "REAL"), (f"sec_{_n}d", "REAL"),
                 (f"ex_spx_{_n}d", "REAL"), (f"ex_sec_{_n}d", "REAL")]
OUT_COLS += [("mfe_20d", "REAL"), ("mae_20d", "REAL"), ("hit_20d", "TEXT"), ("hit_day", "INTEGER"),
             ("bars_after", "INTEGER"), ("complete", "INTEGER"),
             ("scan_verdict", "TEXT"), ("scan_group", "TEXT"), ("updated_at", "TEXT")]
ALL_COLS = SNAP_COLS + OUT_COLS


def open_db(path=DB_PATH):
    conn = sqlite3.connect(path)
    cols = ", ".join(f"{c} {t}" for c, t in ALL_COLS)
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} ({cols}, PRIMARY KEY (snap_date, ticker))")
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({TABLE})")}
    for c, t in ALL_COLS:                       # new columns added later are appended
        if c not in have:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {c} {t}")
    conn.execute(f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_complete ON {TABLE}(complete)")
    return conn


# ------------------------------------------------------------------------------- macro tag
MACRO_KEYS = {   # tracker sector -> words that name it in the macro report's Macro Bias box
    "Healthcare": ["health"],
    "Consumer Defensive": ["staples"],
    "Utilities": ["utilit"],
    "Energy": ["energy", "oil", "o&g"],
    "Financial Services": ["fin.", "financ", "bank", "insur"],
    "Consumer Cyclical": ["cons. disc", "discretion", "consumer disc"],
    "Real Estate": ["real estate", "reit"],
    "Communication Services": ["comm.", "comm svcs", "communication", "telecom"],
    "Industrials": ["industrial", "aerospace", "defence"],
    "Basic Materials": ["material", "metals", "miners", "gold", "commodit"],
    "Technology": ["tech", "semis", "ai hardware", "software"],
}


def macro_sectors(text):
    """(tailwind sectors, headwind sectors) from the 'Macro Bias' box, or None if absent.
    Same parser as the 2026-12-04 tailwind study; 'Neutral' text is ignored."""
    lines = text.splitlines()
    box = None
    for i, line in enumerate(lines):
        if "Macro Bias" in line:
            out = []
            for m in lines[i:i + 12]:
                if m.strip().startswith("├") and out:
                    break
                out.append(m.strip("│ ").replace("Macro Bias", "").strip(" :"))
            box = " ".join(out)
            break
    if box is None:
        return None
    tail = head = ""
    for kind, seg in re.findall(r"(Tailwind|Headwind|Neutral)(.*?)(?=Tailwind|Headwind|Neutral|$)",
                                box, flags=re.S):
        seg = seg.lower().replace("clean energy", "")
        if kind == "Tailwind":
            tail += " " + seg
        elif kind == "Headwind":
            head += " " + seg

    def secs(s):   # a keyword must start a word, so "biotech" is not "tech"
        return {k for k, ws in MACRO_KEYS.items()
                if any(re.search(r"(?<![a-z])" + re.escape(w), s) for w in ws)}
    return secs(tail), secs(head)


def macro_tag(sector, parsed):
    if parsed is None:
        return "no report"
    t, h = parsed
    if sector in t and sector in h:
        return "mixed"
    return "tailwind" if sector in t else "headwind" if sector in h else "neutral"


# ----------------------------------------------------------------------------------- prices
def download(tickers, start):
    """{ticker: DataFrame[Open, High, Low, Close, Adj Close]} from start; missing ones absent."""
    import yfinance as yf
    tickers = sorted(set(tickers))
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
                df = df.dropna(subset=["Close"])
            except KeyError:
                continue
            if not df.empty:
                df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
                out[t] = df
    return out


def completed(df, now=None):
    """Drop today's bar unless every market has closed (same rule as the A/B tests)."""
    now = now or datetime.now()
    if now.hour < 22:
        df = df[df.index < pd.Timestamp(now.date())]
    return df


def stretch(px, ticker, sector, snap_date):
    """(stock 20-day %, sector ETF 20-day lead over the S&P in pts), closes before snap_date."""
    def before(t):
        df = px.get(t)
        if df is None:
            return None
        s = df["Adj Close"].dropna()          # dividend-adjusted, like the tracker's labels
        s = s[s.index < pd.Timestamp(snap_date)]
        return s if len(s) >= 21 else None
    own, spx = before(ticker), before(SPX)
    etf = SECTOR_ETF.get(sector or "")
    sec = before(etf) if etf else None
    own20 = round(float((own.iloc[-1] / own.iloc[-21] - 1) * 100), 2) if own is not None else None
    rs = None
    if sec is not None and spx is not None:
        rs = round(float(((sec.iloc[-1] / sec.iloc[-21]) - (spx.iloc[-1] / spx.iloc[-21])) * 100), 2)
    return own20, rs


def runup_label(own20, rs):
    s = own20 is not None and own20 > EXT_OWN20
    k = rs is not None and rs > EXT_SECTOR_RS
    return "BOTH" if s and k else "STOCK" if s else "SECTOR" if k else "CALM"


# --------------------------------------------------------------------------------- snapshot
def _pct(a, b):
    try:
        return round((float(a) / float(b) - 1) * 100, 2) if a and b else None
    except (TypeError, ValueError):
        return None


def _date_of(ts):
    return str(ts)[:10] if ts else None


def scored_universe(snap_date):
    """watchlist_ranker's own composite for every ticker. For a past date the ranker's clock
    and freshness windows are moved to that date, so it scores the day as it was."""
    import watchlist_ranker as wr
    if snap_date != date.today().isoformat():
        d = date.fromisoformat(snap_date)

        class _Day(date):
            @classmethod
            def today(cls):
                return d
        wr.date = _Day
        wr.BUBBLE_WATCH_MAX_AGE_HOURS = wr.GOLD_REGIME_MAX_AGE_HOURS = 24 * 365
    res = wr.build_scored_universe(SimpleNamespace(eu=False, us=False))
    if res is None:
        raise RuntimeError("market_data.json missing")
    scored = sorted(res[0], key=lambda x: -x["score"])
    for i, s in enumerate(scored, 1):
        s["rank"] = i
    return {s["ticker"]: s for s in scored}


def load(path):
    with open(ROOT / path, encoding="utf-8") as f:
        return json.load(f)


def archive_inputs(snap_date, force=False):
    dest = ARCHIVE_DIR / snap_date
    if dest.exists() and not force:
        return dest, 0
    dest.mkdir(parents=True, exist_ok=True)
    manifest, n = [], 0
    for rel in ARCHIVE_FILES:
        src = ROOT / rel
        if not src.exists():
            continue
        with open(src, "rb") as fi, gzip.open(dest / (src.name + ".gz"), "wb") as fo:
            shutil.copyfileobj(fi, fo)
        manifest.append({"file": rel, "bytes": src.stat().st_size,
                         "modified": datetime.fromtimestamp(src.stat().st_mtime).isoformat(timespec="seconds")})
        n += 1
    macro = MACRO_DIR / f"macro_report_{snap_date}.md"
    if macro.exists():
        manifest.append({"file": str(macro.relative_to(ROOT)), "note": "already dated, not copied"})
    for h in OWN_HISTORY:
        manifest.append({"file": h, "note": "dated copies kept by the script that writes the file, not copied"})
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return dest, n


def snapshot(conn, snap_date=None, force=False, px=None):
    """Write one row per ticker for snap_date. Returns the number of rows written (0 = skipped)."""
    snap_date = snap_date or date.today().isoformat()
    market = load("data/market_data.json")
    gen = market.get("summary", {}).get("generated_at")
    if _date_of(gen) != snap_date:
        log.info("snapshot %s skipped: market_data.json is from %s (weekend, holiday or no pipeline run)",
                 snap_date, _date_of(gen))
        return 0
    have = conn.execute(f"SELECT COUNT(*) FROM {TABLE} WHERE snap_date=?", (snap_date,)).fetchone()[0]
    if have and not force:
        log.info("snapshot %s already logged (%d rows); use --force to redo", snap_date, have)
        return 0
    fund = load("data/fundamental_data.json").get("fundamentals", {})
    alt = load("data/alt_data.json")
    for name, ts in (("fundamental_data", max((v.get("scored_at") or "" for v in fund.values()), default="")),
                     ("alt_data", alt.get("generated_at"))):
        if _date_of(ts) != snap_date:
            log.warning("%s.json is from %s, not %s - logged anyway", name, _date_of(ts), snap_date)
    alt = alt.get("tickers", {})
    try:
        sent = load("data/sentiment_data.json")
    except Exception:
        sent = {}
    mpath = MACRO_DIR / f"macro_report_{snap_date}.md"
    parsed = macro_sectors(mpath.read_text(encoding="utf-8", errors="ignore")) if mpath.exists() else None
    ranked = scored_universe(snap_date)
    signals = {s["ticker"]: s for s in market.get("signals", []) if s.get("ticker")}

    if px is None:
        start = (date.fromisoformat(snap_date) - timedelta(days=50)).isoformat()
        px = download(list(signals) + list(SECTOR_ETF.values()) + [SPX], start)

    now = datetime.now().isoformat(timespec="seconds")
    rows = []
    for t, s in signals.items():
        f = fund.get(t) or {}
        a = alt.get(t) or {}
        r = ranked.get(t) or {}
        sector = f.get("sector") or r.get("sector")
        own20, rs = stretch(px, t, sector, snap_date)
        label = runup_label(own20, rs) if own20 is not None else None   # no stock prices: no label
        price = s.get("price")
        rows.append({
            "snap_date": snap_date, "ticker": t, "is_eu": int(bool(r.get("is_eu"))),
            "sector": sector, "industry": f.get("industry") or r.get("industry"),
            "sector_etf": SECTOR_ETF.get(sector or ""),
            "ref_price": price, "change_pct": s.get("change_pct"), "trend": s.get("trend"),
            "setup": s.get("setup"), "conviction": s.get("conviction"),
            "entry": s.get("entry"), "stop": s.get("stop"), "target": s.get("target"),
            "rr": s.get("rr"), "target_atr": s.get("target_atr"), "rsi": s.get("rsi"),
            "atr_pct": s.get("atr_pct"), "volume_ratio": s.get("volume_ratio"),
            "vs_ma20_pct": _pct(price, s.get("ma20")), "vs_ma50_pct": _pct(price, s.get("ma50")),
            "vs_ma200_pct": _pct(price, s.get("ma200")), "ma20_slope": s.get("ma20_slope"),
            "ma200_slope": s.get("ma200_slope"), "vs_52w_high_pct": _pct(price, s.get("52w_high")),
            "dist_support_pct": s.get("dist_support_pct"), "dist_resist_pct": s.get("dist_resist_pct"),
            "short_setup": s.get("short_setup"), "short_conviction": s.get("short_conviction"),
            "gap_event": s.get("gap_event"), "gap_direction": s.get("gap_direction"),
            "composite": r.get("score"), "comp_rank": r.get("rank"), "tech_score": r.get("tech_score"),
            "fund_score": r.get("fund_score"), "alt_score": r.get("alt_score"),
            "regime_flags": "; ".join(r.get("regime_flags") or []) or None,
            "earnings_sessions": r.get("earnings_sessions"),
            "f_score": f.get("f_score"), "value_score": f.get("value_score"),
            "quality_score": f.get("quality_score"), "growth_score": f.get("growth_score"),
            "rating": f.get("rating"), "pe": f.get("pe"), "fwd_pe": f.get("fwd_pe"),
            "revenue_growth": f.get("revenue_growth"), "earnings_growth": f.get("earnings_growth"),
            "market_cap": f.get("market_cap"),
            "alt_data_score": a.get("alt_data_score"), "alt_data_signal": a.get("alt_data_signal"),
            "own20_pct": own20, "sector_rs20_pts": rs, "runup_label": label,
            "high_risk": None if label is None else int(label == "BOTH" and f.get("rating") == "Undervalued"),
            "macro_tag": macro_tag(sector, parsed) if sector else None,
            "mkt_sentiment": sent.get("composite_score"), "mkt_sentiment_label": sent.get("composite_label"),
            "pipeline_generated_at": gen, "snapped_at": now,
        })
    if force:
        conn.execute(f"DELETE FROM {TABLE} WHERE snap_date=?", (snap_date,))
    cols = [c for c, _ in SNAP_COLS]
    conn.executemany(f"INSERT OR REPLACE INTO {TABLE} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     [[row[c] for c in cols] for row in rows])
    conn.commit()
    dest, n = archive_inputs(snap_date, force)
    log.info("snapshot %s: %d tickers logged (%d with composite, %d with run-up label, macro report %s); "
             "%d input files archived to %s", snap_date, len(rows), sum(r["composite"] is not None for r in rows),
             sum(r["runup_label"] is not None for r in rows), "found" if parsed else "MISSING",
             n, dest.relative_to(ROOT))
    return len(rows)


# ----------------------------------------------------------------------------------- update
def _at_or_before(df, day):
    s = df.loc[df.index <= day, "Adj Close"].dropna()
    return float(s.iloc[-1]) if len(s) else None


def day0_volume_and_move(upto, sec, d0):
    """Day-0 full-day volume vs the 20 / 50 sessions before it, the day-0 move (dividend-adjusted)
    and the sector ETF's move on the same date. upto = completed bars up to and including d0.
    Recomputed on every update until the row is complete, so a late Yahoo revision of the
    last bar's volume is picked up."""
    out = {}
    if "Volume" in upto:
        v = upto["Volume"].dropna()
        v = v[v > 0]
        if len(v) and v.index[-1] == d0:
            prior = v.iloc[:-1]
            out["d0_volume"] = float(v.iloc[-1])
            for n in (20, 50):
                if len(prior) >= n:
                    out[f"d0_vol_ratio{n}"] = round(float(v.iloc[-1] / prior.iloc[-n:].mean()), 3)
    a = upto["Adj Close"].dropna()
    if len(a) >= 2 and a.index[-1] == d0:
        out["d0_ret_pct"] = round(float((a.iloc[-1] / a.iloc[-2] - 1) * 100), 3)
    if sec is not None:
        s = sec.loc[sec.index <= d0, "Adj Close"].dropna()
        if len(s) >= 2 and s.index[-1] == d0:            # no ETF bar that day (US holiday): leave empty
            out["sec_d0_pct"] = round(float((s.iloc[-1] / s.iloc[-2] - 1) * 100), 3)
    return out


def outcome(stock, spx, sec, snap_date, levels):
    """Forward results for one row. stock/spx/sec: DataFrames of completed daily bars."""
    d = pd.Timestamp(snap_date)
    upto = stock[stock.index <= d]
    if upto.empty or (d - upto.index[-1]).days > 5:
        return None
    d0 = upto.index[-1]
    after = stock[stock.index > d0]
    out = {"d0_date": d0.date().isoformat(), "d0_close": round(float(upto["Close"].iloc[-1]), 4),
           "bars_after": int(len(after))}
    a0 = float(upto["Adj Close"].iloc[-1])
    b0 = _at_or_before(spx, d0) if spx is not None else None
    e0 = _at_or_before(sec, d0) if sec is not None else None
    out.update(day0_volume_and_move(upto, sec, d0))
    for n in HORIZONS:
        if len(after) < n:
            continue
        dn = after.index[n - 1]
        r = (float(after["Adj Close"].iloc[n - 1]) / a0 - 1) * 100
        out[f"ret_{n}d"] = round(r, 3)
        if b0:
            b = (_at_or_before(spx, dn) / b0 - 1) * 100
            out[f"spx_{n}d"], out[f"ex_spx_{n}d"] = round(b, 3), round(r - b, 3)
        if e0:
            e = (_at_or_before(sec, dn) / e0 - 1) * 100
            out[f"sec_{n}d"], out[f"ex_sec_{n}d"] = round(e, 3), round(r - e, 3)
    win = after.iloc[:PATH_DAYS]
    c0 = float(upto["Close"].iloc[-1])
    if len(win):
        out["mfe_20d"] = round((float(win["High"].max()) / c0 - 1) * 100, 3)
        out["mae_20d"] = round((float(win["Low"].min()) / c0 - 1) * 100, 3)
    stop, target, ref = (float(v) if v is not None and pd.notna(v) else None for v in levels)
    if ref:   # the pipeline price is intraday for US names (16:00 Irish = 11:00 New York)
        out["day0_from_ref_pct"] = round((c0 / float(ref) - 1) * 100, 3)
    p0 = float(ref) if ref else c0
    # only meaningful when the price sits between the scan's stop and target
    if stop and target and stop < p0 < target and len(win):
        hit, day = ("NONE" if len(win) >= PATH_DAYS else None), None
        for i, (_, b) in enumerate(win.iterrows(), 1):
            hs, ht = b["Low"] <= stop, b["High"] >= target
            if hs or ht:
                hit, day = ("BOTH" if hs and ht else "STOP" if hs else "TARGET"), i
                break
        out["hit_20d"], out["hit_day"] = hit, day
    out["complete"] = int(len(after) >= max(HORIZONS[-1], PATH_DAYS))
    return out


def scan_picks():
    """{(scan_date, ticker): (final_verdict, selection_group)} from the tracker, read-only."""
    if not TRACKING_DB.exists():
        return {}
    c = sqlite3.connect(f"file:{TRACKING_DB}?mode=ro", uri=True)
    try:
        return {(d, t): (v, g) for d, t, v, g in c.execute(
            "SELECT scan_date, ticker, final_verdict, selection_group FROM scan_tracking_bubble_watch")}
    finally:
        c.close()


def update(conn, px=None, now=None):
    now = now or datetime.now()
    rows = pd.read_sql(f"SELECT snap_date, ticker, sector_etf, stop, target, ref_price FROM {TABLE} "
                       f"WHERE complete IS NULL OR complete = 0", conn)
    picks = scan_picks()
    if rows.empty:
        log.info("update: nothing open")
        return 0
    if px is None:
        # 100 calendar days back: room for the 50 sessions of the day-0 volume average
        start = (pd.Timestamp(rows.snap_date.min()) - timedelta(days=100)).date().isoformat()
        px = download(set(rows.ticker) | set(rows.sector_etf.dropna()) | {SPX}, start)
    px = {k: completed(v, now) for k, v in px.items()}
    spx = px.get(SPX)
    stamp = now.isoformat(timespec="seconds")
    sets, closed, gave_up = [], 0, 0
    for r in rows.itertuples(index=False):
        v, g = picks.get((r.snap_date, r.ticker), (None, None))
        res = None
        if r.ticker in px:
            res = outcome(px[r.ticker], spx, px.get(r.sector_etf) if r.sector_etf else None,
                          r.snap_date, (r.stop, r.target, r.ref_price))
        res = res or {}
        if not res.get("complete") and (now.date() - date.fromisoformat(r.snap_date)).days > GIVE_UP_DAYS:
            res["complete"] = -1                      # no full 20 bars after 45 days: stop trying
            gave_up += 1
        res.update({"scan_verdict": v, "scan_group": g, "updated_at": stamp})
        closed += res.get("complete") == 1
        sets.append((res, r.snap_date, r.ticker))
    for res, d, t in sets:
        cols = list(res)
        conn.execute(f"UPDATE {TABLE} SET {', '.join(c + '=?' for c in cols)} WHERE snap_date=? AND ticker=?",
                     [res[c] for c in cols] + [d, t])
    conn.commit()
    log.info("update: %d open rows checked, %d now complete (20 days), %d given up, %d price series",
             len(rows), closed, gave_up, len(px))
    return len(rows)


# ----------------------------------------------------------------------------------- report
def report(conn, horizon=10):
    df = pd.read_sql(f"SELECT * FROM {TABLE}", conn)
    if df.empty:
        print("universe_daily is empty")
        return
    print(f"universe_daily: {len(df)} rows, {df.snap_date.nunique()} days "
          f"({df.snap_date.min()} .. {df.snap_date.max()}), {df.ticker.nunique()} tickers")
    print(df.groupby("snap_date").agg(rows=("ticker", "size"), with_1d=("ret_1d", "count"),
                                      with_20d=("ret_20d", "count")).tail(10).to_string())
    col, ex = f"ret_{horizon}d", f"ex_spx_{horizon}d"
    d = df[df[col].notna()].copy()
    if d.empty:
        print(f"\nNo {horizon}-day results yet.")
        return
    d["composite_quintile"] = d.groupby("snap_date").composite.transform(
        lambda s: pd.qcut(s.rank(method="first"), 5, labels=["Q1 low", "Q2", "Q3", "Q4", "Q5 high"]))
    d["picked"] = d.scan_verdict.fillna("not picked").str.split().str[0]
    # full-day volume on day 0 (2026-12-07 question: is a heavy-volume selloff a warning?)
    vol = pd.cut(d.d0_vol_ratio20, [0, 0.8, 1.5, np.inf], labels=["WEAK <0.8x", "MEDIUM", "STRONG >=1.5x"])
    move = pd.cut(d.d0_ret_pct, [-np.inf, -1, 1, np.inf], labels=["down >1%", "flat", "up >1%"])
    d["day0_volume"] = vol
    d["day0_move_x_volume"] = move.astype(str) + " / " + vol.astype(str)
    d.loc[vol.isna() | move.isna(), "day0_move_x_volume"] = None

    def agg(g):
        return pd.Series({"n": len(g), "days": g.snap_date.nunique(), "avg_%": g[col].mean(),
                          "median_%": g[col].median(), "win_%": (g[col] > 0).mean() * 100,
                          "vs_S&P": g[ex].mean()}).round(2)
    print(f"\n=== {horizon}-day results, {len(d)} rows on {d.snap_date.nunique()} days "
          f"(days = independent samples; few days = weak evidence) ===")
    for k in ["conviction", "setup", "rating", "runup_label", "high_risk", "macro_tag",
              "composite_quintile", "picked", "day0_volume", "day0_move_x_volume"]:
        print(f"\n-- by {k}")
        print(d.groupby(k, observed=True).apply(agg).to_string())


def export(conn, out):
    df = pd.read_sql(f"SELECT * FROM {TABLE} ORDER BY snap_date, comp_rank", conn)
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"{len(df)} rows -> {out}")


# ------------------------------------------------------------------------------------- main
def setup_logging():
    # own handlers, not the root logger: the nightly launcher runs portfolio_human first in
    # the same process, and its logging setup must not swallow these lines (or vice versa)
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
    ap = argparse.ArgumentParser(description="Log the whole scan universe daily (universe_log/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    s = sub.add_parser("snapshot")
    s.add_argument("--date")
    s.add_argument("--force", action="store_true")
    sub.add_parser("update")
    r = sub.add_parser("report")
    r.add_argument("--horizon", type=int, default=10, choices=HORIZONS)
    e = sub.add_parser("export")
    e.add_argument("--out", default=str(ROOT / "data" / "universe_log_export.csv"))
    ap.add_argument("--db", default=str(DB_PATH), help=argparse.SUPPRESS)   # tests only
    args = ap.parse_args(argv)

    os.chdir(ROOT)                    # the ranker and config use paths from the repo root
    setup_logging()
    conn = open_db(args.db)
    try:
        if args.cmd == "nightly":
            try:
                snapshot(conn)
            except Exception:
                log.exception("snapshot failed - update still runs")
            update(conn)
        elif args.cmd == "snapshot":
            snapshot(conn, args.date, args.force)
        elif args.cmd == "update":
            update(conn)
        elif args.cmd == "report":
            report(conn, args.horizon)
        elif args.cmd == "export":
            export(conn, args.out)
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
