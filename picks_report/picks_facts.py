#!/usr/bin/env python3
"""
Facts for the daily picks report (one block per position in portfolio_human).

Covers every OPEN row, plus rows CLOSED on the report day (their last report).
Everything the picks-report analyst needs is computed here, with the same rules
as the A/B tests, so the analyst only words it and never recomputes numbers:

  * the buy snapshot (tracker row: setup, rating, reasons, risk-manager flags)
  * run-up label at the buy and now (scan/stretch_label.py: extended_flag / stretch_type)
  * macro tailwind / headwind at the buy and now (daily macro report, Macro Bias box),
    early vs late tailwind (sector ETF > 4 pts ahead of the S&P over 20 days = late)
  * best high since entry (the give-back exit is NOT used: removed 2026-12-05, user decision,
    it had not beaten holding out-of-sample; A/B Test 1 was closed and removed 2026-12-08)
  * breakout facts: level, clearance, volume STRONG/MEDIUM/WEAK, day-1 test, retests
  * technicals now, system levels, days left, EUR values
  * sector trend 1/5/20/50 days vs the S&P (rule sector ETF, closest industry ETF, Europe-listed ETF
    for EU stocks) and the "stock and sector today" check, colours fixed here (added 2026-12-05)
  * rule colours and a rule-based action (HOLD / SELL) -- see `decide()`

Usage (from the repo root):
    python picks_report/picks_facts.py                 # today
    python picks_report/picks_facts.py --date 2026-12-04
Writes data/picks daily report/<date>/facts.json and prints a short summary.
"""
import argparse
import json
import re
import sqlite3
import sys
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "scan")):
    if p not in sys.path:
        sys.path.insert(0, p)

from stretch_label import (EXT_OWN20, EXT_SECTOR_RS,  # noqa: E402
                           SECTOR_ETF, extended_flag, stretch_type)

warnings.filterwarnings("ignore")


def download(tickers, start):
    """Daily OHLC per ticker as {ticker: DataFrame}, dividend-adjusted; missing tickers are absent.
    (Was ab_exit_giveback.download until 2026-12-08, when that script was removed; same code.)"""
    raw = yf.download(sorted(set(tickers)), start=start, progress=False,
                      auto_adjust=True, group_by="ticker", threads=True)
    out = {}
    for t in set(tickers):
        try:
            df = raw[t].dropna(how="all")
        except KeyError:
            continue
        if not df.empty:
            out[t] = df
    return out

DB = ROOT / "data" / "scan_tracking.db"
MACRO_DIR = ROOT / "data" / "daily_macro_report"
OUT_ROOT = ROOT / "data" / "picks daily report"
EARNINGS = ROOT / "data" / "earnings_calendar.json"

LATE_TAILWIND_PTS = 4.0      # sector ETF more than this ahead of the S&P (20d) = late tailwind
RETEST_PCT = 1.0             # intraday low within 1% above the level (or below) = retest
DEEP_BREAK_PCT = 2.0         # close 2%+ below the level = deep break (none recovered that week)

# ---- sector trend + "stock and sector today" (added 2026-12-05, user decision: in every report)
# 1-day rule from rules_ideas/stock_sector_down_warning_2026-12-05.pdf (16 reported trades, 209 days)
SS_STOCK_DOWN = -1.0         # stock close-to-close below this = "stock down"
SS_SECTOR_DOWN = -0.3        # sector ETF below this = "sector down"
SS_STRONG_STOCK, SS_STRONG_SECTOR, SS_STRONG_CLV = -3.0, -1.0, 0.25   # strongest version
TREND_DAYS = (1, 5, 20, 50)
# Exit map (2026-12-11, user decision), from the literature on stock vs industry moves:
# a stock-only drop with no news tends to reverse (Hameed & Mian 2015; Da, Liu & Schaumburg 2014),
# a drop on bad news tends to drift on, and industry trends persist for about a month
# (Moskowitz & Grinblatt 1999). Our universe check (2026-12-11): stock+sector-down days were
# followed by a bounce over 3 days (US +0.48% vs +0.11%), so a 1-2 day joint drop is not a signal.
# "Sector trend turning" = rule sector ETF closes below its MA20 AND trails the S&P over 5 days.
SS_EVIDENCE = {
    "both_turning": "sector trend turning (ETF below its 20-day average and behind the S&P over 5 days): "
                    "industry trends tend to persist for about a month - caution / exit candidate",
    "both":    "stock and sector down for a day, sector trend not turning: short drops tend to bounce "
               "(our universe: +0.48% over the next 3 days) - not a signal on its own",
    "sector":  "only the sector down - watch, no action",
    "stock":   "stock down alone, sector fine: with no news, a short-term reversal is likely - hold, keep the stop; "
               "if the drop came on company news (guidance cut, downgrade, lost contract), it tends to drift on - exit candidate",
    "neither": "stock not down - no warning",
}
TREND_KEY = ("1 day: RED = stock and sector down with the sector trend turning (ETF below its MA20, behind the S&P over 5 days); "
             "YELLOW = sector down; GREEN = sector not down. "
             "20 days: YELLOW = over 4 pts ahead of the S&P; RED = over 4 pts behind. "
             "5 / 50 days (context, untested): GREEN = ahead of the S&P, YELLOW = behind, RED = over 3 / 5 pts behind.")
# closest US industry ETF, by the yfinance industry name (first match wins)
INDUSTRY_ETF = [("semiconductor", "SMH", "Semiconductors"), ("software", "IGV", "Software"),
                ("advertising", "IGV", "Software"),
                ("aerospace", "ITA", "US defence"), ("biotech", "XBI", "Biotech"),
                ("banks - regional", "KRE", "Regional banks"), ("insurance", "KIE", "Insurance"),
                ("entertainment", "PEJ", "Leisure & Entertainment"), ("leisure", "PEJ", "Leisure & Entertainment"),
                ("resorts", "PEJ", "Leisure & Entertainment"), ("travel", "PEJ", "Leisure & Entertainment"),
                ("medical devices", "IHI", "Medical devices"), ("medical instruments", "IHI", "Medical devices"),
                ("diagnostics", "IHI", "Medical devices"), ("drug manufacturers", "PPH", "Pharma"),
                ("oil & gas e&p", "XOP", "Oil & gas producers"), ("oil & gas refining", "CRAK", "Refiners"),
                ("homebuild", "XHB", "Homebuilders"), ("retail", "XRT", "Retail")]
# European-listed ETF for EU stocks (closes with the stock's market): industry first, then sector
EU_INDUSTRY_ETF = [("aerospace", "ASWC.DE", "European defence"), ("auto", "EXV5.DE", "EU autos"),
                   ("insurance", "EXH5.DE", "EU insurance"), ("bank", "EXV1.DE", "EU banks"),
                   ("telecom", "EXV2.DE", "EU telecom")]
EU_SECTOR_ETF = {"Industrials": ("EXH4.DE", "EU industrials"), "Healthcare": ("EXV4.DE", "EU healthcare"),
                 "Technology": ("EXV3.DE", "EU technology"), "Energy": ("EXH1.DE", "EU oil & gas"),
                 "Basic Materials": ("EXV6.DE", "EU basic resources"), "Consumer Defensive": ("EXH3.DE", "EU food & bev"),
                 "Communication Services": ("EXV2.DE", "EU telecom"), "Financial Services": ("EXV1.DE", "EU banks")}
SECTOR_NAME = {"XLK": "Technology", "XLE": "Energy", "XLF": "Financials", "XLV": "Healthcare", "XLP": "Staples",
               "XLY": "Consumer Discretionary", "XLI": "Industrials", "XLU": "Utilities", "XLB": "Materials",
               "XLRE": "Real Estate", "XLC": "Communication Services"}

STRETCH_WORDS = {"CALM": "No big run-up", "STOCK": "Stock ran up",
                 "SECTOR": "Sector ran up", "BOTH": "Stock and sector ran up"}
EUR_SUFFIX = (".MI", ".DE", ".PA", ".AS", ".MC", ".BR", ".LS", ".HE", ".VI", ".IR")

# tracker sector -> words that name it in the Macro Bias box (same as the 2026-12-04 study)
MACRO_KEYS = {
    "Healthcare": ["health"], "Consumer Defensive": ["staples"], "Utilities": ["utilit"],
    "Energy": ["energy", "oil", "o&g"],
    "Financial Services": ["fin.", "financ", "bank", "insur"],
    "Consumer Cyclical": ["cons. disc", "discretion", "consumer disc"],
    "Real Estate": ["real estate", "reit"],
    "Communication Services": ["comm.", "comm svcs", "communication", "telecom"],
    "Industrials": ["industrial", "aerospace", "defence"],
    "Basic Materials": ["material", "metals", "miners", "gold", "commodit"],
    "Technology": ["tech", "semis", "ai hardware", "software"],
}


# ---------------------------------------------------------------- small helpers
def r2(v, n=2):
    return None if v is None or pd.isna(v) else round(float(v), n)


def currency(ticker):
    if ticker.endswith(".L"):
        return "GBp"
    return "EUR" if ticker.endswith(EUR_SUFFIX) else "USD"


def market_closed(cur, day):
    """True once today's session is over (Irish time); past days are always closed."""
    now = datetime.now()
    if day < now.strftime("%Y-%m-%d"):
        return True
    close = {"EUR": (16, 40), "GBp": (16, 35)}.get(cur, (21, 5))
    return (now.hour, now.minute) >= close


def strip_tz(df):
    if df is not None and getattr(df.index, "tz", None) is not None:
        df = df.copy()
        df.index = df.index.tz_localize(None)
    return df


def repair_empty_bars(ticker, df):
    """Yahoo sometimes returns a daily bar with volume but no prices (seen on LDO.MI).
    Fill it from that day's 5-minute bars; drop it if those are missing too."""
    bad = df.index[df["Close"].isna()]
    if not len(bad):
        return df
    df = df.copy()
    try:
        intra = strip_tz(yf.Ticker(ticker).history(period="5d", interval="5m"))
    except Exception:
        intra = None
    for d in bad:
        bars = intra[intra.index.normalize() == d.normalize()] if intra is not None else None
        if bars is None or bars.empty:
            df = df.drop(d)
            continue
        df.loc[d, ["Open", "High", "Low", "Close"]] = [bars["Open"].iloc[0], bars["High"].max(),
                                                       bars["Low"].min(), bars["Close"].iloc[-1]]
        # The last 5-minute bar is before the closing auction (Milan: 17:25 vs the 17:35 auction).
        # Use the quote's official close when it is for that same day (LDO.MI 7 Dec: 55.47 bar vs 55.60 close).
        official = official_close(ticker, d)
        if official is not None:
            df.loc[d, "Close"] = official
            df.loc[d, "High"] = max(df.loc[d, "High"], official)
            df.loc[d, "Low"] = min(df.loc[d, "Low"], official)
    return df


def fx_at_us_close(symbol, day, px):
    """FX rate at the US close (21:00 UTC) of `day`, from hourly bars. Yahoo's daily FX 'Close' is the
    rate at the start of that day (7 Dec 2026: daily 1.0822 vs 1.0874 at 21:00 UTC), so use it only as a fallback."""
    try:
        d0 = pd.Timestamp(day)
        h = yf.Ticker(symbol).history(start=d0.strftime("%Y-%m-%d"),
                                      end=(d0 + timedelta(days=2)).strftime("%Y-%m-%d"), interval="1h")
        h = h["Close"].dropna()
        h = h[h.index <= pd.Timestamp(d0.strftime("%Y-%m-%d") + " 21:00", tz="UTC")]
        if len(h):
            return float(h.iloc[-1])
    except Exception:
        pass
    return float(px[symbol]["Close"].iloc[-1]) if symbol in px else None


def official_close(ticker, day):
    """regularMarketPrice from the quote, if its regularMarketTime falls on `day` and the market is closed."""
    try:
        info = yf.Ticker(ticker).info
        ts, price = info.get("regularMarketTime"), info.get("regularMarketPrice")
        if not ts or price is None or info.get("marketState") == "REGULAR":
            return None
        tz = info.get("exchangeTimezoneName") or "UTC"
        when = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(tz)
        return float(price) if when.normalize().tz_localize(None) == pd.Timestamp(day).normalize() else None
    except Exception:
        return None


# ---------------------------------------------------------------- macro report
def _bias_box(text):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "Macro Bias" in line:
            out = []
            for m in lines[i:i + 12]:
                if m.strip().startswith("├") and out:
                    break
                out.append(m.strip("│ ").replace("Macro Bias", "").strip(" :"))
            return " ".join(out)
    return None


def macro_tags(path):
    """(tailwind sectors, headwind sectors, bias text) from one macro report."""
    box = _bias_box(path.read_text(encoding="utf-8", errors="ignore"))
    if box is None:
        return None
    tail = head = ""
    for kind, seg in re.findall(r"(Tailwind|Headwind|Neutral)(.*?)(?=Tailwind|Headwind|Neutral|$)", box, flags=re.S):
        seg = seg.lower().replace("clean energy", "")
        if kind == "Tailwind":
            tail += " " + seg
        elif kind == "Headwind":
            head += " " + seg

    def secs(s):
        return sorted(k for k, ws in MACRO_KEYS.items()
                      if any(re.search(r"(?<![a-z])" + re.escape(w), s) for w in ws))
    return secs(tail), secs(head), re.sub(r"\s+", " ", box).strip()


def macro_report_on(day):
    """Latest macro report dated on or before `day` -> (date, path) or (None, None)."""
    best = None
    for f in MACRO_DIR.glob("macro_report_*.md"):
        d = f.stem.replace("macro_report_", "")
        if d <= day and (best is None or d > best[0]):
            best = (d, f)
    return best or (None, None)


def macro_read(sector, day, sector_rs20):
    d, f = macro_report_on(day)
    if f is None:
        return {"report_date": None, "tag": "no report"}
    parsed = macro_tags(f)
    if parsed is None:
        return {"report_date": d, "tag": "no Macro Bias box"}
    tail, head, text = parsed
    tag = ("MIXED" if sector in tail and sector in head else "TAILWIND" if sector in tail
           else "HEADWIND" if sector in head else "NEUTRAL")
    phase = None
    if tag == "TAILWIND" and sector_rs20 is not None:
        phase = "LATE" if sector_rs20 > LATE_TAILWIND_PTS else "EARLY"
    return {"report_date": d, "tag": tag, "tailwind_phase": phase,
            "tailwind_sectors": tail, "headwind_sectors": head, "macro_bias_text": text}


# ---------------------------------------------------------------- price facts
def rsi14(close):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def technicals(df):
    c = df["Close"]
    last = float(c.iloc[-1])
    out = {"close": r2(last), "date": df.index[-1].strftime("%Y-%m-%d"), "rsi14": r2(rsi14(c).iloc[-1], 1)}
    for n in (20, 50, 200):
        if len(c) >= n:
            ma = float(c.iloc[-n:].mean())
            out[f"ma{n}"] = r2(ma)
            out[f"pct_vs_ma{n}"] = r2((last / ma - 1) * 100)
    out["high_20d"] = r2(df["High"].iloc[-20:].max())
    out["high_52w"] = r2(df["High"].iloc[-252:].max())
    out["pct_from_52w_high"] = r2((last / out["high_52w"] - 1) * 100)
    return out


def best_since_entry(after, entry):
    """Best intraday high after the entry day (information only, no exit rule)."""
    if after.empty:
        return {"best_high": None, "best_date": None, "best_gain_pct": None}
    ix = after["High"].idxmax()
    hi = float(after.loc[ix, "High"])
    return {"best_high": r2(hi), "best_date": ix.strftime("%Y-%m-%d"),
            "best_gain_pct": r2((hi / entry - 1) * 100)}


TRIGGER_SRC = "WAIT trigger level"
SCAN_HISTORY = ROOT / "data" / "scan_test_group_history"     # dated scan copies, every row (since 2026-12-04)
WAIT_TRIGGER_RE = re.compile(
    r"trigger:\s*close\s+(?:back\s+)?(?:>=?|above|over)\s*(?:the\s+)?(?:MA(?:20|50|200)\s+)?"
    r"(?:EUR|€|\$|USD|GBp)?\s?([\d,]+(?:\.\d+)?)", re.I)


def last_wait_trigger(ticker, scan_date, lookback_days=10):
    """The "close above X" trigger of this ticker's latest WAIT before the buy, from the dated scan
    copies: (level, wait scan date), or None. Only the latest WAIT counts: if it names no
    close-above trigger (e.g. "pullback holding ..."), there is no level from this source."""
    lo, sd = pd.Timestamp(scan_date) - timedelta(days=lookback_days), pd.Timestamp(scan_date)
    for f in sorted(SCAN_HISTORY.glob("scan_test_group_*.json"), reverse=True):
        day = f.stem.rsplit("_", 1)[-1]
        try:
            if not lo <= pd.Timestamp(day) < sd:
                continue
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for r in data.get("candidates", []) + data.get("rescued_candidates", []):
            if r.get("ticker") == ticker and (r.get("final_verdict") or "").upper().startswith("WAIT"):
                m = WAIT_TRIGGER_RE.search(r.get("final_verdict_reason") or "")
                return (float(m.group(1).replace(",", "")), day) if m else None
    return None


def find_level(conn, row, df):
    """Breakout level, first source that applies:
    1. the trigger of the latest WAIT before the buy (dated scan copies), when a close above it came
       after that WAIT, up to the buy day (today's live bar counts). Added 2026-12-08 (user): FOXA
       was bought on crossing Monday's WAIT level $70.76, but the report used an older trigger
       ($65.95, fired 30 Nov), because the tracker does not log a repeat WAIT of a ticker;
    2. a WAIT trigger that fired near the buy, from Test 3's table ab_early_entry_wait
       (FIRED + trigger_date). Until 2026-12-08 it came from Test 2's table ab_breakout_confirmation
       (CROSSED + cross_date), which was closed and dropped that day; both held the same 266 events
       with the same levels and dates;
    3. the price named in the final reason ("through the EUR 53.80", "above $123.37");
    4. the 20-day high."""
    t, sd = row["ticker"], row["scan_date"]
    w = last_wait_trigger(t, sd)
    if w:
        lvl, wait_day = w
        after = df[(df.index > pd.Timestamp(wait_day)) & (df.index <= pd.Timestamp(sd))]
        crossed = after[after["Close"] > lvl]
        if len(crossed):
            return lvl, crossed.index[0].strftime("%Y-%m-%d"), TRIGGER_SRC
    lo = (pd.Timestamp(sd) - timedelta(days=10)).strftime("%Y-%m-%d")
    try:
        x = conn.execute("""SELECT level, trigger_date FROM ab_early_entry_wait
                            WHERE ticker=? AND trigger_status='FIRED' AND trigger_date BETWEEN ? AND ?
                            ORDER BY trigger_date DESC LIMIT 1""", (t, lo, sd)).fetchone()
    except sqlite3.OperationalError:          # table not there
        x = None
    if x:
        return float(x[0]), x[1], TRIGGER_SRC
    reason = row["final_verdict_reason"] or ""
    m = re.search(r"(?:through|above|over|clears?|cleared|>|closing high|20d high)\s*(?:the\s+)?(?:EUR|€|\$|USD|GBp)?\s?([\d,]+\.\d+|[\d,]{2,})",
                  reason, flags=re.I)
    if m:
        lvl = float(m.group(1).replace(",", ""))
        px = float(df["Close"][df.index <= pd.Timestamp(sd)].iloc[-1])
        if abs(px / lvl - 1) < 0.15:
            return lvl, sd, "price named in the final reason"
    prior = df[df.index < pd.Timestamp(sd)].iloc[-20:]
    return float(prior["High"].max()), sd, "20-day high before the buy"


def level_info(conn, row, df, bo):
    """The level to compare closes with. breakout = exit rules use it; trigger = a price the scan
    named (shown for comparison only); none = no level (e.g. a pullback entry)."""
    if bo:
        return {"kind": "breakout", "level": bo["level"], "source": bo["level_source"],
                "deep_break_price": bo["deep_break_price"]}
    lvl, _, src = find_level(conn, row, df)
    if src == "20-day high before the buy":
        return {"kind": "none", "level": None, "source": None, "deep_break_price": None}
    return {"kind": "trigger", "level": r2(lvl), "source": src,
            "deep_break_price": r2(lvl * (1 - DEEP_BREAK_PCT / 100))}


def vol_label(v20):
    if v20 is None:
        return None
    return "STRONG" if v20 >= 1.5 else "MEDIUM" if v20 >= 0.8 else "WEAK"


def breakout(conn, row, df, entry_day):
    setup = (row["setup"] or "").lower()
    lvl, bo_day, src = find_level(conn, row, df)
    if "breakout" not in setup and src != TRIGGER_SRC:
        return None
    idx = df.index
    day = pd.Timestamp(bo_day)
    if day not in idx:
        later = idx[idx >= day]
        if not len(later):
            return None
        day = later[0]
    i = idx.get_loc(day)
    c, lo, v = df["Close"], df["Low"], df["Volume"]
    v20 = float(v.iloc[i] / v.iloc[max(0, i - 20):i].mean()) if i >= 5 else None
    v50 = float(v.iloc[i] / v.iloc[max(0, i - 50):i].mean()) if i >= 5 else None
    days = []
    for k in range(1, min(11, len(df) - i)):
        cl, l_ = float(c.iloc[i + k]), float(lo.iloc[i + k])
        days.append({"day": k, "date": idx[i + k].strftime("%Y-%m-%d"),
                     "close": r2(cl), "low": r2(l_),
                     "close_vs_level_pct": r2((cl / lvl - 1) * 100),
                     "low_vs_level_pct": r2((l_ / lvl - 1) * 100),
                     "retest": l_ <= lvl * (1 + RETEST_PCT / 100),
                     "closed_below": cl < lvl,
                     "deep_break": cl <= lvl * (1 - DEEP_BREAK_PCT / 100)})
    first_retest = next((d["day"] for d in days if d["retest"]), None)
    d1 = days[0] if days else None
    last = days[-1] if days else None
    return {
        "level": r2(lvl), "level_source": src, "breakout_date": idx[i].strftime("%Y-%m-%d"),
        "day0_close": r2(c.iloc[i]), "day0_high": r2(df["High"].iloc[i]),
        "clearance_pct": r2((float(c.iloc[i]) / lvl - 1) * 100),
        "vol_ratio_20d": r2(v20), "vol_ratio_50d": r2(v50), "vol_label": vol_label(v20),
        "deep_break_price": r2(lvl * (1 - DEEP_BREAK_PCT / 100)),
        "day1_test": None if d1 is None else ("PASS" if not d1["closed_below"] else "FAIL"),
        "first_retest_day": first_retest,
        "any_close_below": any(d["closed_below"] for d in days),
        "any_deep_break": any(d["deep_break"] for d in days),
        "latest_close_below": bool(last and last["closed_below"]),
        "days_after": days,
    }


# ---------------------------------------------------------------- rules -> colours / action
def decide(f):
    """Rule colours and the rule-based action. Colours: GREEN = rule supports holding /
    calm; YELLOW = manage tightly; RED = high risk or an exit rule fired."""
    buy, now, bo = f["at_buy"], f["now"], f["breakout"]
    profile = "HIGH_RISK" if buy["stretch_risk"] else "STRETCHED" if buy["stretch_label"] != "CALM" else "CALM"
    late_buy = buy["macro"].get("tailwind_phase") == "LATE"
    colour_buy = "RED" if profile == "HIGH_RISK" else "YELLOW" if profile == "STRETCHED" or late_buy else "GREEN"

    exits = []   # rule exits that have fired (most recent state)
    if bo:
        last = bo["days_after"][-1] if bo["days_after"] else None
        if bo["any_deep_break"]:
            d = next(x for x in bo["days_after"] if x["deep_break"])
            exits.append(f"breakout failed: close {d['close']} is 2%+ below the level {bo['level']} on {d['date']}")
        elif last and last["closed_below"]:
            exits.append(f"breakout failed: latest close {last['close']} below the level {bo['level']}")
    p = f["position"]
    price = now["price"]
    if price is not None and p["stop"] and price <= p["stop"]:
        exits.append(f"system stop {p['stop']} reached")
    if price is not None and p["target"] and price >= p["target"]:
        exits.append(f"system target {p['target']} reached")
    if p["system_close_date"] and f["report_date"] >= p["system_close_date"]:
        exits.append(f"planned close date {p['system_close_date']} reached")

    action = "SELL" if exits else "HOLD"
    late_now = now["macro"].get("tailwind_phase") == "LATE"
    if action == "SELL":
        colour_now = "RED"
    elif profile == "HIGH_RISK" or now["stretch_label"] != "CALM" or late_now or (price and price < p["entry_price"]):
        colour_now = "YELLOW"
    else:
        colour_now = "GREEN"

    # Same exits for every profile: no give-back exit (removed 2026-12-05).
    if bo:
        main_exit = (f"exit on a daily close back below the breakout level {bo['level']} (certainly 2%+ below, "
                     f"{bo['deep_break_price']}); otherwise system stop / target / planned close")
    else:
        main_exit = "system stop / target / planned close"
    if profile == "HIGH_RISK":
        main_exit += "; strict: never average down"
    return {"profile": profile, "colour_at_buy": colour_buy, "colour_now": colour_now,
            "action_now": action, "exit_signals": exits, "main_exit_rule": main_exit,
            "late_tailwind_at_buy": late_buy, "late_tailwind_now": late_now}


# ---------------------------------------------------------------- main build
def load_rows(conn, day, ticker=None):
    conn.row_factory = sqlite3.Row
    if ticker:   # one position, open or closed (a report on a past trade)
        where, args = "p.ticker = ? AND p.entry_date <= ?", (ticker, day)
    else:
        where, args = "p.status = 'OPEN' OR (p.status = 'CLOSED' AND p.exit_date = ?)", (day,)
    return conn.execute(f"""
        SELECT p.*, t.setup, t.conviction, t.rating, t.f_score, t.rr_planned, t.alt_data_score,
               t.institutional_score, t.institutional_alignment, t.risk_manager_verdict,
               t.risk_manager_reason, t.final_verdict_reason, t.research_summary,
               t.selection_group AS t_group, t.bubble_etf, t.bubble_stage
        FROM portfolio_human p
        LEFT JOIN scan_tracking_bubble_watch t ON t.scan_date = p.scan_date AND t.ticker = p.ticker
        WHERE {where}
        ORDER BY p.id""", args).fetchall()


def next_earnings(ticker):
    try:
        d = json.loads(EARNINGS.read_text(encoding="utf-8"))
        for x in d.get("tickers", []):
            if x.get("ticker") == ticker:
                return {"date": x.get("earnings_date"), "days_away": x.get("days_away")}
    except Exception:
        pass
    return None


def info_of(ticker):
    """(industry, short company name) from yfinance; empty strings when unavailable."""
    try:
        i = yf.Ticker(ticker).info or {}
    except Exception:
        i = {}
    name = (i.get("shortName") or i.get("longName") or ticker).split(",")[0]
    return i.get("industry") or "", name


def trend_etfs(ticker, sector, industry):
    """[(etf, name, role)] shown in the sector trend table, rule ETF first."""
    out = []
    rule = SECTOR_ETF.get(sector or "")
    if rule:
        out.append((rule, f"{SECTOR_NAME.get(rule, sector)} - {rule}", "sector ETF in our rules"))
    ind = industry.lower()
    for key, etf, name in INDUSTRY_ETF:
        if key in ind and etf != rule:
            out.append((etf, f"{name} - {etf}", "closest industry ETF"))
            break
    if ticker.endswith(EUR_SUFFIX):
        eu = next(((e, n) for k, e, n in EU_INDUSTRY_ETF if k in ind), None) or EU_SECTOR_ETF.get(sector or "")
        if eu:
            out.append((eu[0], f"{eu[1]} - {eu[0].split('.')[0]}", "Europe-listed, closes with the stock"))
    return out


def trend_colour(n, ret, rel, stock1):
    if n == 1:
        return "YELLOW" if ret < SS_SECTOR_DOWN else "GREEN"   # RED only via the exit map (turning), set below
    if n == 5:
        return "RED" if rel < -3 else "YELLOW" if rel < 0 else "GREEN"
    if n == 20:
        return "YELLOW" if rel > LATE_TAILWIND_PTS else "RED" if rel < -LATE_TAILWIND_PTS else "GREEN"
    return "RED" if rel < -5 else "YELLOW" if rel < 0 else "GREEN"


def sector_trend(px, ticker, name, etfs, day):
    """Sector trend table (1/5/20/50 days, vs the S&P) and the 'stock and sector today' check.
    Colours are fixed here; the analyst copies them. Stock and S&P rows are reference (GREY)."""
    end = pd.Timestamp(day) + timedelta(days=1)

    def closes(t):
        df = px.get(t)
        return None if df is None or df.empty else df["Close"][df.index < end].dropna()

    def rets(c):
        return {n: ((c.iloc[-1] / c.iloc[-1 - n]) - 1) * 100 if len(c) > n else None for n in TREND_DAYS}

    sc, spc = closes(ticker), closes("^GSPC")
    if sc is None or spc is None or len(sc) < 2:
        return None
    sp, st = rets(spc), rets(sc)
    stock1 = st[1]
    rows = [{"name": f"{name} (the stock)", "ticker": ticker, "role": "reference", "cells": [
        {"days": n, "pct": r2(st[n]), "vs_sp500_pts": r2(st[n] - sp[n]) if st[n] is not None else None, "colour": "GREY"}
        for n in TREND_DAYS]}]
    for etf, label, role in etfs:
        c = closes(etf)
        if c is None or len(c) < 51:
            continue
        r = rets(c)
        rows.append({"name": label, "ticker": etf, "role": role, "cells": [
            {"days": n, "pct": r2(r[n]), "vs_sp500_pts": r2(r[n] - sp[n]),
             "colour": trend_colour(n, r[n], r[n] - sp[n], stock1)} for n in TREND_DAYS]})
    rows.append({"name": "S&P 500", "ticker": "^GSPC", "role": "reference", "cells": [
        {"days": n, "pct": r2(sp[n]), "vs_sp500_pts": None, "colour": "GREY"} for n in TREND_DAYS]})

    # stock and sector today, against the rule sector ETF (as in the study)
    rule = next((r for r in rows if r["role"] == "sector ETF in our rules"), None)
    ss = None
    if rule:
        sec1 = rule["cells"][0]["pct"]
        df = px[ticker][px[ticker].index < end]
        hi, lo, cl = float(df["High"].iloc[-1]), float(df["Low"].iloc[-1]), float(df["Close"].iloc[-1])
        clv = (cl - lo) / (hi - lo) if hi > lo else 0.5
        s_dn, x_dn = stock1 < SS_STOCK_DOWN, sec1 < SS_SECTOR_DOWN
        rc = closes(rule["ticker"])
        ma20 = float(rc.tail(20).mean())
        rel5 = rule["cells"][1]["vs_sp500_pts"]
        turning = bool(rc.iloc[-1] < ma20 and rel5 is not None and rel5 < 0)
        kind = ("both_turning" if s_dn and x_dn and turning else "both" if s_dn and x_dn
                else "sector" if x_dn else "stock" if s_dn else "neither")
        strong = stock1 <= SS_STRONG_STOCK and sec1 <= SS_STRONG_SECTOR and clv <= SS_STRONG_CLV
        if kind == "both_turning":
            rule["cells"][0]["colour"] = "RED"
        ss = {"date": sc.index[-1].strftime("%Y-%m-%d"), "stock_pct": r2(stock1), "sector_etf": rule["ticker"],
              "sector_pct": r2(sec1), "close_in_day_range": r2(clv),
              "sector_below_ma20": bool(rc.iloc[-1] < ma20), "sector_ma20": r2(ma20), "sector_vs_sp500_5d_pts": rel5,
              "sector_trend_turning": turning,
              "colour": {"both_turning": "RED", "both": "YELLOW", "sector": "YELLOW"}.get(kind, "GREEN"),
              "kind": kind,
              "label": {"both_turning": "Stock and sector down, sector trend turning - caution / exit candidate",
                        "both": "Stock and sector down, sector trend intact - not a signal on its own",
                        "sector": "Only the sector down - watch, no action",
                        "stock": "Stock down alone, sector fine - hold, keep the stop (unless the drop came on bad news)",
                        "neither": "Stock not down - no warning"}[kind],
              "news_check_needed": bool(s_dn),
              "strong": bool(strong),
              "evidence": SS_EVIDENCE[kind],
              "other_etfs": {r["ticker"]: r["cells"][0]["pct"] for r in rows[1:-1] if r is not rule}}
    tested = [c["colour"] for r in rows if r["role"] != "reference" for c in r["cells"] if c["days"] in (1, 20)]
    sec_colour = "RED" if (ss and ss["colour"] == "RED") else "YELLOW" if any(c != "GREEN" for c in tested) else "GREEN"
    return {"as_of": sc.index[-1].strftime("%Y-%m-%d"), "section_colour": sec_colour, "rows": rows,
            "colour_key": TREND_KEY, "stock_and_sector_today": ss}


def build(day, ticker=None):
    conn = sqlite3.connect(DB)
    rows = load_rows(conn, day, ticker)
    if not rows:
        return {"report_date": day, "generated_at": datetime.now().isoformat(timespec="seconds"), "positions": []}
    start = (pd.Timestamp(min(r["scan_date"] for r in rows)) - timedelta(days=420)).strftime("%Y-%m-%d")
    tickers = {r["ticker"] for r in rows} | {"^GSPC", "EURUSD=X", "EURGBP=X"} | set(SECTOR_ETF.values())
    px = {k: strip_tz(v) for k, v in download(tickers, start).items()}
    end = pd.Timestamp(day) + timedelta(days=1)
    px = {k: v[v.index < end] for k, v in px.items()}
    px = {k: repair_empty_bars(k, v) if k in {r["ticker"] for r in rows} else v.dropna(subset=["Close"])
          for k, v in px.items()}

    # sector trend: rule sector ETF + closest industry ETF (+ a Europe-listed ETF for EU stocks)
    infos = {t: info_of(t) for t in {r["ticker"] for r in rows}}
    trend_map = {r["ticker"]: trend_etfs(r["ticker"], r["sector"], infos[r["ticker"]][0]) for r in rows}
    extra = {e for v in trend_map.values() for e, _, _ in v} - set(px)
    if extra:
        more = {k: strip_tz(v) for k, v in download(extra, start).items()}
        px.update({k: v[v.index < end].dropna(subset=["Close"]) for k, v in more.items()})

    fx_usd = fx_at_us_close("EURUSD=X", day, px)
    fx_gbp = fx_at_us_close("EURGBP=X", day, px)

    def to_eur(v, cur):
        if v is None:
            return None
        if cur == "EUR":
            return r2(v)
        if cur == "GBp":
            return r2(v / 100 / fx_gbp) if fx_gbp else None
        return r2(v / fx_usd) if fx_usd else None

    spx = px.get("^GSPC")
    out = []
    for row in rows:
        t = row["ticker"]
        df = px.get(t)
        if df is None or df.empty:
            out.append({"ticker": t, "error": "no price data"})
            continue
        cur = currency(t)
        entry = float(row["entry_price"])
        entry_day = row["entry_date"] or row["scan_date"]
        price = float(df["Close"].iloc[-1])
        price_date = df.index[-1].strftime("%Y-%m-%d")
        if row["status"] == "CLOSED":
            price, price_date = float(row["exit_price"]), row["exit_date"]
        after = df[df.index > pd.Timestamp(entry_day)]
        if row["status"] == "CLOSED":
            after = after[after.index <= pd.Timestamp(row["exit_date"])]

        # run-up at the buy (stored) and now (closes up to the report day)
        own_b, rs_b = row["stretch_own20_pct"], row["stretch_sector_rs20_pts"]
        if own_b is None and rs_b is None:
            own_b, rs_b, _ = extended_flag(px, t, row["sector"], row["scan_date"])
        lab_b = row["stretch_label"] or stretch_type(own_b, rs_b)
        risk_b = bool(row["stretch_risk"]) if row["stretch_risk"] is not None else (
            lab_b == "BOTH" and (row["rating"] or "") == "Undervalued")
        next_day = (pd.Timestamp(day) + timedelta(days=1)).strftime("%Y-%m-%d")
        own_n, rs_n, _ = extended_flag(px, t, row["sector"], next_day)
        lab_n = stretch_type(own_n, rs_n)

        sp_now = None
        if spx is not None and row["sp500_entry"]:
            sp_now = r2((float(spx["Close"].iloc[-1]) / row["sp500_entry"] - 1) * 100)
        pct = (price / entry - 1) * 100
        tech = technicals(df)
        best = best_since_entry(after, entry)
        bo = breakout(conn, row, df, entry_day)
        lv_info = level_info(conn, row, df, bo)
        vs_lvl = (lambda v: r2((v / lv_info["level"] - 1) * 100)) if lv_info["level"] else (lambda v: None)
        days_left = None
        if row["system_close_date"]:
            days_left = max(0, len(pd.bdate_range(pd.Timestamp(day) + timedelta(days=1),
                                                  row["system_close_date"])))
        f = {
            "ticker": t, "currency": cur, "report_date": day,
            "position": {
                "id": row["id"], "status": row["status"], "scan_date": row["scan_date"],
                "entry_date": entry_day, "entry_price": r2(entry, 4), "entry_source": row["entry_source"],
                "system_entry": r2(row["system_entry"], 4), "stop": r2(row["stop"], 4),
                "target": r2(row["target"], 4), "system_close_date": row["system_close_date"],
                "trading_days_left": days_left, "final_verdict": row["final_verdict"],
                "strategy_type": row["strategy_type"], "selection_group": row["selection_group"],
                "sector": row["sector"], "setup": row["setup"], "conviction": row["conviction"],
                "rating": row["rating"], "f_score": r2(row["f_score"], 1), "rr_planned": r2(row["rr_planned"]),
                "alt_data_score": row["alt_data_score"], "institutional_score": row["institutional_score"],
                "institutional_alignment": row["institutional_alignment"],
                "risk_manager_verdict": row["risk_manager_verdict"], "risk_manager_reason": row["risk_manager_reason"],
                "final_verdict_reason": row["final_verdict_reason"], "research_summary": row["research_summary"],
                "exit_date": row["exit_date"], "exit_price": row["exit_price"], "exit_note": row["exit_note"],
                "best_price": row["best_price"], "best_date": row["best_date"],
                "worst_price": row["worst_price"], "worst_date": row["worst_date"],
            },
            "at_buy": {
                "stretch_label": lab_b, "stretch_words": STRETCH_WORDS.get(lab_b),
                "stretch_own20_pct": r2(own_b), "stretch_sector_rs20_pts": r2(rs_b),
                "stretch_risk": risk_b, "sector_etf": SECTOR_ETF.get(row["sector"] or ""),
                "macro": macro_read(row["sector"], row["scan_date"], rs_b),
            },
            "now": {
                "price": r2(price, 4), "price_date": price_date, "pct_vs_entry": r2(pct),
                "price_is_live": row["status"] == "OPEN" and price_date == day and not market_closed(cur, day),
                "sp500_pct_same_days": sp_now, "vs_sp500_pts": r2(pct - sp_now) if sp_now is not None else None,
                "stretch_label": lab_n, "stretch_words": STRETCH_WORDS.get(lab_n),
                "stretch_own20_pct": own_n, "stretch_sector_rs20_pts": rs_n,
                "macro": macro_read(row["sector"], day, rs_n),
                "technicals": tech, "next_earnings": next_earnings(t),
            },
            "path_since_entry": [{"date": ix.strftime("%Y-%m-%d"), "open": r2(b["Open"]), "high": r2(b["High"]),
                                  "low": r2(b["Low"]), "close": r2(b["Close"]),
                                  "pct_vs_entry": r2((float(b["Close"]) / entry - 1) * 100),
                                  "close_vs_level_pct": vs_lvl(float(b["Close"]))}
                                 for ix, b in after.iterrows()],
            "best_since_entry": best,
            "breakout": bo,
            "level": dict(lv_info, close_vs_level_pct_now=vs_lvl(price)),
            "sector_trend": sector_trend(px, t, infos[t][1], trend_map[t], day),
        }
        f["rules"] = decide(f)
        lv = {"entry": entry, "price": price, "stop": row["stop"], "target": row["target"],
              "best_high": best["best_high"],
              "breakout_level": bo["level"] if bo else None, "level": lv_info["level"],
              "level_deep_break": lv_info["deep_break_price"],
              "breakout_deep_break": bo["deep_break_price"] if bo else None}
        f["eur"] = {k: to_eur(v, cur) for k, v in lv.items()}
        out.append(f)
    conn.close()
    return {"report_date": day, "generated_at": datetime.now().isoformat(timespec="seconds"),
            "eurusd": r2(fx_usd, 4), "eurgbp": r2(fx_gbp, 4),
            "rules_version": {"giveback_exit": "not used (removed 2026-12-05)", "ext_own20": EXT_OWN20,
                              "ext_sector_rs": EXT_SECTOR_RS, "late_tailwind_pts": LATE_TAILWIND_PTS,
                              "retest_pct": RETEST_PCT, "deep_break_pct": DEEP_BREAK_PCT},
            "positions": out}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--ticker", help="one position only (open or closed), e.g. a past trade; "
                                     "use its exit date as --date. Writes facts_<TICKER>.json")
    a = ap.parse_args(argv)
    facts = build(a.date, a.ticker)
    folder = OUT_ROOT / a.date
    folder.mkdir(parents=True, exist_ok=True)
    name = f"facts_{a.ticker.split('.')[0]}.json" if a.ticker else "facts.json"
    (folder / name).write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    print(f"Facts for {len(facts['positions'])} position(s) -> {folder / name}")
    print(f"EURUSD {facts.get('eurusd')}")
    for f in facts["positions"]:
        if "error" in f:
            print(f"  {f['ticker']:8} ERROR {f['error']}")
            continue
        r, n = f["rules"], f["now"]
        live = " (LIVE - today's bar not closed)" if n["price_is_live"] else ""
        print(f"  {f['ticker']:8}{live} {f['position']['status']:6} buy {r['colour_at_buy']:6} now {r['colour_now']:6} "
              f"{r['action_now']:4} {n['pct_vs_entry']:+.2f}%  run-up {f['at_buy']['stretch_label']}->{n['stretch_label']}"
              f"  {'; '.join(r['exit_signals'])}")
        st = f.get("sector_trend") or {}
        ss = st.get("stock_and_sector_today")
        if ss:
            print(f"           stock+sector {ss['colour']:6} {ss['date']}: stock {ss['stock_pct']:+.2f}%, "
                  f"{ss['sector_etf']} {ss['sector_pct']:+.2f}%  | trend section {st['section_colour']} "
                  f"({', '.join(r['ticker'] for r in st['rows'][1:-1])})")
        else:
            print("           stock+sector: not available (no sector ETF data)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
