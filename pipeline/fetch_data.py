#!/usr/bin/env python3
"""
pipeline/fetch_data.py — Pre-scan market data fetcher
Reads watchlist.txt, pulls 60 days of OHLCV data from Yahoo Finance,
computes key technical metrics, and writes data/market_data.json
for Claude to read before running /scan.
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401


# ═════════════════════════════════════════════════════════════════════════════
#  SCORING REVIEW — functions tagged "REVIEW(scoring)" below define how setups
#  are classified and how conviction points are assigned. Thresholds and
#  weights are hand-picked and need a second opinion.
#  Search for: REVIEW(scoring)
# ═════════════════════════════════════════════════════════════════════════════

import json
import os
import sys
import time
import math
from datetime import datetime, timedelta, date
import logging
log = logging.getLogger("fetch_data")

# ── Install yfinance if missing ──────────────────────────────────────────────
try:
    import yfinance as yf
except ImportError:
    print("Installing yfinance...")
    os.system(f"{sys.executable} -m pip install yfinance --quiet")
    import yfinance as yf

import pandas as pd

try:
    import numpy as np
except ImportError:
    os.system(f"{sys.executable} -m pip install numpy --quiet")
    import numpy as np

# ── Schema contract (schemas.py) ─────────────────────────────────────────────
from pydantic import ValidationError
from schemas import TickerSignal

# ── Config ───────────────────────────────────────────────────────────────────
from config import (
    EU_SUFFIXES, JP_SUFFIXES, CA_SUFFIXES, BR_SUFFIXES,
    MIN_PRICE, MIN_AVG_VOLUME, EU_MIN_AVG_VOLUME, JP_MIN_AVG_VOLUME,
    CA_MIN_AVG_VOLUME, BR_MIN_AVG_VOLUME,
    MIN_ATR_PCT, EU_MIN_ATR_PCT, JP_MIN_ATR_PCT, CA_MIN_ATR_PCT, BR_MIN_ATR_PCT,
    SR_WINDOW, RR_RATIO, ATR_STOP_MULT, MAX_TICKERS,
    LOOKBACK_DAYS, BATCH_SIZE, BATCH_PAUSE, EU_BATCH_SIZE, EU_BATCH_PAUSE,
    JP_BATCH_SIZE, JP_BATCH_PAUSE, CA_BATCH_SIZE, CA_BATCH_PAUSE,
    BR_BATCH_SIZE, BR_BATCH_PAUSE,
    WATCHLIST_PATH, MARKET_DATA_PATH, MARKET_DATA_HISTORY_DIR,
    GAP_ATR_MULT, GAP_VOL_MULT, GAP_HOLD_SESSIONS, GAP_EARNINGS_WINDOW_DAYS,
)
from common_utils import save_daily_copy

OUTPUT_PATH = MARKET_DATA_PATH

# ── Helpers ──────────────────────────────────────────────────────────────────

# Region helpers — detect the exchange from the ticker suffix (".PA", ".T", ".TO"…).
# Only used to pick region-specific volume/ATR filter thresholds in process_ticker().
def is_european(ticker):
    dot = ticker.rfind(".")
    return dot != -1 and ticker[dot:].upper() in EU_SUFFIXES


# Ticker suffix check — Japanese exchanges.
def is_japanese(ticker):
    dot = ticker.rfind(".")
    return dot != -1 and ticker[dot:].upper() in JP_SUFFIXES


# Ticker suffix check — Canadian exchanges.
def is_canadian(ticker):
    dot = ticker.rfind(".")
    return dot != -1 and ticker[dot:].upper() in CA_SUFFIXES


# Ticker suffix check — Brazilian exchanges.
def is_brazilian(ticker):
    dot = ticker.rfind(".")
    return dot != -1 and ticker[dot:].upper() in BR_SUFFIXES


# Loads tickers from watchlist.txt (skips blanks and '#' comment lines), capped at MAX_TICKERS.
def load_watchlist(path):
    if not os.path.exists(path):
        log.error(f"watchlist not found at {path} — aborting")
        sys.exit(1)
    with open(path) as f:
        tickers = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    log.info(f"loaded {len(tickers)} tickers from {path}")
    if len(tickers) > MAX_TICKERS:
        log.warning(f"watchlist has {len(tickers)} tickers — capping at MAX_TICKERS={MAX_TICKERS}")
    return tickers[:MAX_TICKERS]

# Volatility: Average True Range over `period` days. Used twice — the ATR%
# tradability filter in process_ticker(), and stop placement (price ± ATR_STOP_MULT x ATR).
# Target is NOT ATR-based — see process_ticker()'s target/short_target block.
def atr(highs, lows, closes, period=14):
    """Average True Range over `period` days."""
    if len(closes) < period + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i]  - closes[i - 1]),
        )
        trs.append(tr)
    return float(np.mean(trs[-period:]))


# Trend over the last 20 closes: splits them into 5-day blocks and compares
# highs/lows across blocks. Feeds setup_type() and both conviction functions.
def trend_direction(closes):
    """Returns 'up', 'down', or 'sideways' based on last 20 closes."""
    if len(closes) < 20:
        return "unknown"
    recent = closes[-20:]
    highs = [max(recent[i:i+5]) for i in range(0, 15, 5)]
    lows  = [min(recent[i:i+5]) for i in range(0, 15, 5)]
    higher_highs = highs[-1] > highs[0]
    higher_lows  = lows[-1]  > lows[0]
    lower_highs  = highs[-1] < highs[0]
    lower_lows   = lows[-1]  < lows[0]
    if higher_highs and higher_lows:
        return "up"
    if lower_highs and lower_lows:
        return "down"
    return "sideways"


# 20-day average daily volume, excluding today. Liquidity-filter input.
def avg_volume(volumes):
    """20-day average volume. Drops missing (NaN) days first, then requires
    21 valid observations — otherwise np.mean over a slice containing NaN
    returns NaN and crashes round(avg_vol) downstream (see GATO, 2026-07)."""
    volumes = np.asarray(volumes, dtype=float)  # tests pass lists; live data is already numpy
    volumes = volumes[~np.isnan(volumes)]   # drop missing days on a local copy
    if len(volumes) < 21:
        return None
    return float(np.mean(volumes[-21:-1]))


# Relative volume — today's volume vs the 20-day average. Key scoring input:
# ">1.3" counts as strong volume in setup classification, ">1.2/1.5" earn conviction points.
def volume_vs_avg(volumes):
    """Returns ratio of last close volume vs 20-day average."""
    avg = avg_volume(volumes)
    if avg is None or avg == 0:
        return None
    return round(float(volumes[-1]) / avg, 2)


# Simple S/R: lowest low / highest high over the last SR_WINDOW days.
def support_resistance(highs, lows, window=SR_WINDOW):
    """Pivot-based S/R using a short-term window."""
    if len(highs) < window:
        return None, None
    recent_highs = highs[-window:]
    recent_lows  = lows[-window:]
    resistance   = round(float(max(recent_highs)), 4)
    support      = round(float(min(recent_lows)), 4)
    return support, resistance


# Percent distance of the current price from support (below) and resistance (above).
def distance_from_sr(price, support, resistance):
    """How far current price is from support and resistance, in %."""
    if support is None or resistance is None or price is None:
        return None, None
    dist_support    = round((price - support) / support * 100, 2)   if support    > 0 else None
    dist_resistance = round((resistance - price) / price * 100, 2)  if resistance > 0 else None
    return dist_support, dist_resistance


# REVIEW(scoring): classifies the long setup — breakout / pullback / reversal /
# consolidation / neutral. Hardcoded choices to review: "near S/R" = within 2%,
# "strong volume" = ratio > 1.3. This label is the biggest input to conviction().
def setup_type(closes, volumes, support, resistance):
    """Classify the current setup based on price action."""
    if len(closes) < SR_WINDOW or support is None:
        return "unknown"
    price     = closes[-1]
    prev      = closes[-2]
    vol_ratio = volume_vs_avg(volumes)

    near_resistance = resistance and (resistance - price) / price < 0.02
    near_support    = support    and (price - support) / price    < 0.02
    strong_volume   = vol_ratio and vol_ratio > 1.3

    if near_resistance and strong_volume and price > prev:
        return "breakout"
    if trend_direction(closes) == "up" and near_support:
        return "pullback"
    if trend_direction(closes) == "down" and near_support and strong_volume:
        return "reversal"
    if near_resistance and not strong_volume:
        return "consolidation"
    return "neutral"


# REVIEW(scoring): short-side twin of setup_type — breakdown / distribution /
# dead_cat / none. Uses the same hardcoded 2% proximity and 1.3 volume thresholds.
def short_setup_type(closes, volumes, support, resistance):
    """Classify short setup based on price action."""
    if len(closes) < SR_WINDOW or resistance is None:
        return "none"
    price     = closes[-1]
    prev      = closes[-2]
    vol_ratio = volume_vs_avg(volumes)
    trend     = trend_direction(closes)

    near_resistance = resistance and (resistance - price) / price < 0.02
    near_support    = support    and (price - support) / price    < 0.02
    strong_volume   = vol_ratio and vol_ratio > 1.3

    # Breakdown: price breaks below support on volume in a downtrend
    if trend == "down" and near_support and strong_volume and price < prev:
        return "breakdown"
    # Distribution: near resistance, failing to break up, trend already down
    if trend == "down" and near_resistance and not strong_volume:
        return "distribution"
    # Dead cat: short-term bounce in a downtrend (price above recent lows but trend down)
    if trend == "down" and not near_support and not near_resistance:
        if len(closes) >= 5 and price > closes[-5]:
            return "dead_cat"
    return "none"


# REVIEW(scoring): short conviction via additive points — setup 2–3 pts,
# volume ratio 1–2 pts, distance-to-resistance 1–2 pts. Cutoffs: ≥6 High,
# ≥3 Medium, else Low. Review both the point weights and the cutoffs.
def short_conviction(short_setup, vol_ratio, dist_resistance, trend):
    """Assign short conviction: High / Medium / Low / None."""
    if short_setup == "none" or trend != "down":
        return "None"

    score = 0
    if short_setup == "breakdown":
        score += 3
    elif short_setup in ("distribution", "dead_cat"):
        score += 2

    if vol_ratio and vol_ratio > 1.5:
        score += 2
    elif vol_ratio and vol_ratio > 1.2:
        score += 1

    # Near resistance is ideal for shorts
    if dist_resistance is not None and dist_resistance < 2:
        score += 2
    elif dist_resistance is not None and dist_resistance < 5:
        score += 1

    # earnings_gap: 0 setup points (not matched above), capped at Medium
    if score >= 6 and short_setup != "earnings_gap":
        return "High"
    if score >= 3:
        return "Medium"
    return "Low"


# REVIEW(scoring): long conviction via additive points — setup 1–3 pts, volume
# ratio 1–2 pts, distance-to-resistance 1–2 pts, trend agreement +1. Cutoffs:
# ≥6 High, ≥3 Medium, else Low. NOTE: this label gates everything downstream —
# only High/Medium tickers reach pipeline/fundamental_agent.py and the ranker.
def conviction(setup, vol_ratio, dist_resistance, dist_support, trend, support_bounce=False):
    """Assign conviction: High / Medium / Low."""
    score = 0
    if setup in ("breakout", "reversal"):
        score += 3
    elif setup == "pullback":
        score += 2
    elif setup == "consolidation":
        score += 1

    if vol_ratio and vol_ratio > 1.5:
        score += 2
    elif vol_ratio and vol_ratio > 1.2:
        score += 1

    if dist_resistance is not None and dist_resistance < 2:
        score += 2
    elif dist_resistance is not None and dist_resistance < 5:
        score += 1

    # Upside-room bonus: pullback/reversal setups sit near SUPPORT by
    # construction (see setup_type), so they structurally never get the
    # near-resistance bonus above even when the setup quality is identical
    # to a breakout. A large dist_resistance here means lots of room to run
    # before hitting a ceiling -- reward that instead of ignoring it.
    if setup in ("pullback", "reversal") and dist_resistance is not None:
        if dist_resistance > 12:
            score += 2
        elif dist_resistance > 6:
            score += 1

    # Confirmed support bounce: not just proximity to support (which says
    # nothing about direction -- a breakdown-in-progress is also "near
    # support"), but proximity PLUS the most recent session already moving
    # away from it upward. Computed by the caller from today's vs prior
    # close, gated on price still being above support (not already broken).
    if support_bounce:
        score += 2

    if trend == "up" and setup in ("breakout", "pullback"):
        score += 1
    if trend == "down" and setup == "reversal":
        score += 1

    # Earnings gap (2026-10-30): earns 0 setup points (not in any list above)
    # and is capped at Medium -- the gap distorts S/R and volume for ~10 sessions.
    if score >= 6 and setup != "earnings_gap":
        return "High"
    if score >= 3:
        return "Medium"
    return "Low"

# ═══════════════════════════════════════════════════════════════════════════
#  TREND / MOMENTUM INDICATORS  —  MA50, MA200, 52-WEEK HIGH, RSI   [search: INDICATORS]
#  its score_technical() reads the keys
#  REQUIRES the 1-year fetch window (period="1y") so MA200 / 52w-high have enough bars.
# ═══════════════════════════════════════════════════════════════════════════

# Simple moving average — becomes ma50/ma200 in the output JSON,
# consumed by watchlist_ranker.score_technical().
def sma(closes, period):
    """Simple moving average of the last `period` closes. None if not enough history."""
    if len(closes) < period:
        return None
    return round(float(np.mean(closes[-period:])), 4)


# Slope of an SMA in % over `lookback` sessions: today's SMA vs the SMA
# `lookback` closes ago (added 2026-11-19). Positive = the average is rising.
# ma20_slope (5d) = swing trend; ma200_slope (20d) = long-term regime.
# None if there is not enough history for both averages.
def sma_slope(closes, period, lookback):
    now  = sma(closes, period)
    then = sma(closes[:-lookback], period) if len(closes) > lookback else None
    if now is None or then is None or then == 0:
        return None
    return round((now - then) / then * 100, 2)


# Momentum oscillator (0–100), consumed by watchlist_ranker.score_technical().
def rsi(closes, period=14):
    """RSI (0-100) over `period` days. Simple-average variant (SMA of gains/losses) —
    consistent with the SMA-style atr() above, NOT Wilder's smoothing. None if short."""
    if len(closes) < period + 1:
        return None
    deltas = np.diff(closes)
    gains  = np.where(deltas > 0,  deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[-period:]))
    avg_loss = float(np.mean(losses[-period:]))
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


# 52-week high over the fetched 1-year window; downstream ranker scores % distance from it.
def week52_high(highs):
    """Highest intraday high over the available window (~1 year). None if empty."""
    if len(highs) == 0:
        return None
    return round(float(np.max(highs)), 4)

# Fetches the current live price of a ticker, at the time and date of when pipeline/fetch_data.py is run
def live_price(ticker):
    TARGET_DATE = date.today()   # day to look at
    TARGET_TIME = date.strftime(date.today(), "%H:%M")
    PRINT_FULL_HISTORY = False   # True → also dump the whole 1-year daily table
    try:
        price_raw = yf.download(
            ticker,
            period="1d",
            interval="1m",
            prepost=True,
            group_by="ticker",
            auto_adjust=True,
            progress=False,
            threads=True,
        )
    except Exception as e:
        log.error(f"{ticker}: live price download failed — {e}")
        return None
    
    if price_raw.empty:
        log.warning(f"{ticker}: no intraday bars returned")
        return None
    closes = price_raw[ticker]["Close"].dropna()
    if closes.empty:
        return None
    return round(float(closes.iloc[-1]), 4)
            

# FUUUCK didnt have time to write this so it's all CLAUDE code...to review absolutely.

# Yahoo's DAILY feed for some exchanges (Euronext, XETRA, Borsa Italiana, BME,
# Nasdaq Stockholm, B3) lags 1-2 sessions behind: the latest rows come back with
# NaN Close (or are absent entirely) even though the INTRADAY feed already has
# those sessions. process_ticker drops the NaN rows, so without this the whole
# metric stack (prev_close, ATR, S/R, trend, RSI) silently runs 1-2 days stale.
# Rebuild each missing session from its intraday bars and splice it into hist.
# Only rows that are missing are added — rows Yahoo did return are never touched.
def backfill_daily(ticker, hist, daily_volume=None):
    """Fill missing recent daily rows of `hist` from 5d of hourly bars. Returns hist (patched or unchanged).

    daily_volume: the Volume column of the UN-dropped daily frame. Yahoo usually
    still reports the official volume on the NaN-Close rows, and intraday bars
    for EU exchanges undercount consolidated volume ~4x, so the official figure
    is preferred whenever it exists.
    """
    try:
        raw = yf.download(
            ticker,
            period="5d",
            interval="1h",
            prepost=False,        # regular session only, so rebuilt OHLCV matches official daily bars
            group_by="ticker",
            auto_adjust=True,     # NOTE: recent bars are effectively unadjusted; only wrong if a
            progress=False,       # split/dividend falls inside the 5-day window
            threads=True,
        )
    except Exception as e:
        log.warning(f"{ticker}: backfill download failed — {e}")
        return hist

    if raw.empty:
        log.warning(f"{ticker}: backfill — no intraday bars returned")
        return hist
    if isinstance(raw.columns, pd.MultiIndex):
        raw = raw[ticker]
    raw = raw.dropna(subset=["Close"])
    if raw.empty:
        return hist

    # Collapse intraday bars to one row per session date. Bars arrive in
    # exchange-local time, so .date gives the correct session for every region.
    daily = raw.groupby(raw.index.date).agg(
        Open=("Open", "first"), High=("High", "max"), Low=("Low", "min"),
        Close=("Close", "last"), Volume=("Volume", "sum"),
    )
    daily.index = pd.to_datetime(daily.index)
    if hist.index.tz is not None:
        daily.index = daily.index.tz_localize(hist.index.tz)
    daily = daily.reindex(columns=hist.columns)

    missing = daily.index.difference(hist.index)
    if len(missing) == 0:
        return hist

    rows = daily.loc[missing].copy()
    intraday_vol = []
    for d in missing:
        official = daily_volume.get(d) if daily_volume is not None else None
        if official is not None and not pd.isna(official) and official > 0:
            rows.loc[d, "Volume"] = official
        else:
            intraday_vol.append(d.strftime("%Y-%m-%d"))

    hist = pd.concat([hist, rows]).sort_index()
    log.info(f"{ticker}: backfilled {len(missing)} daily row(s) from intraday: "
             f"{', '.join(d.strftime('%Y-%m-%d') for d in missing)}")
    if intraday_vol:
        log.warning(f"{ticker}: no official volume for {', '.join(intraday_vol)} — "
                    f"using intraday sum (EU/BR feeds undercount ~4x)")
    return hist


# REVIEW(scoring): the per-ticker pipeline. Applies the hard filters that decide
# which tickers survive at all (MIN_PRICE, region min avg volume, region min ATR% —
# values in config.py), then computes every metric plus long/short setup and
# conviction, and assembles the JSON record.
# ═══════════════════════════════════════════════════════════════════════════
#  GAP / NEWS-SHOCK DETECTOR  (added 2026-10-30)   [search: GAP]
# ═══════════════════════════════════════════════════════════════════════════

def detect_gap(opens, highs, lows, closes, volumes, lookback=GAP_HOLD_SESSIONS):
    """Most recent price shock in the last `lookback` bars (newest first):
    |open - prev close| > GAP_ATR_MULT x ATR14 AND volume > GAP_VOL_MULT x 20d
    average. Both yardsticks use only the bars BEFORE the gap, so the shock
    can't inflate its own threshold. Returns None or a dict."""
    opens, highs, lows, closes = (np.asarray(a, dtype=float) for a in (opens, highs, lows, closes))
    volumes = np.asarray(volumes, dtype=float)
    n = len(closes)
    for j in range(n - 1, max(n - 1 - lookback, 20), -1):
        pre_atr = atr(highs[:j], lows[:j], closes[:j], 14)
        pre_vol = avg_volume(volumes[:j + 1])          # the 20 days before bar j
        if not pre_atr or not pre_vol or np.isnan(opens[j]) or np.isnan(volumes[j]):
            continue
        gap = opens[j] - closes[j - 1]
        if abs(gap) > GAP_ATR_MULT * pre_atr and volumes[j] > GAP_VOL_MULT * pre_vol:
            return {"index": j, "days_ago": n - 1 - j,
                    "direction": "up" if gap > 0 else "down",
                    "size_atr": round(float(abs(gap) / pre_atr), 2),
                    "vol_mult": round(float(volumes[j] / pre_vol), 2)}
    return None


def atr_excluding(highs, lows, closes, skip, period=14):
    """ATR over the last `period` true ranges, leaving out the bar at index `skip`."""
    trs = []
    for i in range(1, len(closes)):
        if i == skip:
            continue
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    return float(np.mean(trs[-period:])) if len(trs) >= period else None


def volume_ratio_excluding(volumes, skip):
    """Today's volume vs the 20-day average of the days before today,
    leaving out the bar at index `skip` (the gap day)."""
    v = np.asarray(volumes, dtype=float)
    n = len(v)
    prior = [v[i] for i in range(n - 1) if i != skip and not np.isnan(v[i])][-20:]
    if len(prior) < 20 or np.mean(prior) == 0 or np.isnan(v[-1]):
        return None
    return round(float(v[-1] / np.mean(prior)), 2)


def earnings_near(ticker, gap_date):
    """True if an earnings report fell on gap_date or up to
    GAP_EARNINGS_WINDOW_DAYS sessions before it (after-close reports gap the
    next morning); False if earnings dates are known and none matches; None if
    yfinance has no earnings dates for this ticker (common for EU names).
    Called only for tickers where detect_gap() found something."""
    try:
        df = yf.Ticker(ticker).get_earnings_dates(limit=12)
        if df is None or df.empty:
            return None
        lo = np.busday_offset(np.datetime64(gap_date), -GAP_EARNINGS_WINDOW_DAYS, roll="backward")
        hi = np.datetime64(gap_date)
        return any(lo <= np.datetime64(ts.date()) <= hi for ts in df.index)
    except Exception as e:
        log.debug(f"{ticker}: earnings dates unavailable — {e}")
        return None


def process_ticker(ticker, hist):
    """Extract all metrics for one ticker."""
    # Yahoo sometimes returns a trailing row for the most recent session with
    # real volume but NaN OHLC (not yet backfilled at fetch time) — drop any
    # such trailing rows so price/ATR/etc. come from the last fully-populated
    # session instead of NaN-ing out every downstream metric.
    daily_volume = None
    if hist is not None and not hist.empty:
        daily_volume = hist["Volume"]           # official volumes survive on NaN-Close rows — keep for backfill
        hist = hist.dropna(subset=["Close"])

    # this fix is there because yfinance sometimes doesnt return the latest (today) close for the EU market, but it takes sometime to upload the data
    # The risk is than that we use the close price of not today but 1 - 2 days ago and we fuck up all the calculations downstream
    if hist is not None and not hist.empty and hist.index[-1].date() < date.today():   # last valid daily bar is not today
        hist = backfill_daily(ticker, hist, daily_volume)   # does its own 5d download

    if hist is None or hist.empty or len(hist) < SR_WINDOW + 5:
        bars = 0 if hist is None else len(hist)
        log.debug(f"{ticker}: dropped — insufficient history ({bars} bars < {SR_WINDOW + 5})")
        return None

    closes  = hist["Close"].values
    highs   = hist["High"].values
    lows    = hist["Low"].values
    volumes = hist["Volume"].values
    
    live  = live_price(ticker)
    # If there is no live price, use today's last close price (should be a close value)
    price = live if live is not None else round(float(closes[-1]), 4)
    # NOTE: a NaN price is deliberately NOT dropped here — round(nan, 4) returns
    # nan without crashing, so the record builds and the schema (price has
    # allow_inf_nan=False) rejects it into schema_rejected_details, keeping it
    # visible/auditable. Contrast avg_volume, which MUST clean at source because
    # round(nan) there crashes before any record exists.
    if price < MIN_PRICE:
        log.debug(f"{ticker}: dropped — price {price} < MIN_PRICE {MIN_PRICE}")
        return None

    if is_japanese(ticker):
        min_vol = JP_MIN_AVG_VOLUME
        min_atr = JP_MIN_ATR_PCT
    elif is_canadian(ticker):
        min_vol = CA_MIN_AVG_VOLUME
        min_atr = CA_MIN_ATR_PCT
    elif is_brazilian(ticker):
        min_vol = BR_MIN_AVG_VOLUME
        min_atr = BR_MIN_ATR_PCT
    elif is_european(ticker):
        min_vol = EU_MIN_AVG_VOLUME
        min_atr = EU_MIN_ATR_PCT
    else:
        min_vol = MIN_AVG_VOLUME
        min_atr = MIN_ATR_PCT

    # Liquidity filter
    avg_vol = avg_volume(volumes)
    if avg_vol is None or avg_vol < min_vol:
        log.debug(f"{ticker}: dropped — avg_volume {avg_vol} < min {min_vol}")
        return None

    # ATR filter — skip names without enough daily range
    atr14 = atr(highs, lows, closes, period=14)
    if atr14 is None:
        log.debug(f"{ticker}: dropped — ATR unavailable (need {14 + 1} bars)")
        return None
    atr_pct = round(atr14 / price * 100, 3)
    if atr_pct < min_atr:
        log.debug(f"{ticker}: dropped — ATR% {atr_pct} < min {min_atr}")
        return None

    prev_close  = round(float(closes[-2]), 4) if len(closes) > 1 else price
    change_pct  = round((price - prev_close) / prev_close * 100, 2) if prev_close else 0

    trend        = trend_direction(closes)
    vol_ratio    = volume_vs_avg(volumes)
    support, resistance = support_resistance(highs, lows)
    dist_sup, dist_res  = distance_from_sr(price, support, resistance)
    setup        = setup_type(closes, volumes, support, resistance)
    # Support held (price still above it, within 2% -- same band setup_type's
    # own near_support test uses) AND the latest session already moved away
    # from it upward. Proximity alone isn't a bounce; this requires both.
    support_bounce = (
        dist_sup is not None and 0 <= dist_sup < 2
        and price > prev_close
    )

    # Gap / news shock (2026-10-30). Only an EARNINGS gap changes scoring;
    # news/M&A gaps and unknown-date gaps are scored normally, labelled only.
    gap, gap_kind = None, None
    if "Open" in hist.columns:
        gap = detect_gap(hist["Open"].values, highs, lows, closes, volumes)
    if gap:
        is_earn  = earnings_near(ticker, hist.index[gap["index"]].date())
        gap_kind = "earnings" if is_earn else ("news" if is_earn is False else "unverified")
        if is_earn:
            atr14     = atr_excluding(highs, lows, closes, skip=gap["index"]) or atr14
            vol_ratio = volume_ratio_excluding(volumes, skip=gap["index"])
            setup     = "earnings_gap"     # not breakout -> no measured-move target below
    conv         = conviction(setup, vol_ratio, dist_res, dist_sup, trend, support_bounce)

    # Long: ATR-based stop below entry. Target is a REAL chart level, not a
    # mechanical RR_RATIO multiple of risk — RR_RATIO is RISK.md's MINIMUM bar
    # to clear, not a target-generator. Using it as the latter made `rr` a
    # tautology: target = price + risk*RR_RATIO algebraically forces
    # (target-price)/risk == RR_RATIO for every single ticker, always, so the
    # "rr" field never actually measured anything about the setup (fixed
    # 2026-08-25 — every prior scan showed rr=1.5 across the board).
    # "breakout" sits AT/NEAR resistance by construction (setup_type's own
    # near_resistance test), so resistance itself isn't a usable forward
    # target — project a measured move instead (pattern height added above
    # the breakout, Bulkowski's measure rule, same one strategy-analyst.md
    # already references). Every other long setup (pullback/reversal/
    # consolidation/neutral) sits near SUPPORT, not the ceiling, so window
    # resistance itself is a real, not-yet-reached target for those.
    stop        = round(price - ATR_STOP_MULT * atr14, 4)
    risk        = price - stop
    base_height = resistance - support
    long_target_level = (resistance + base_height) if setup == "breakout" else resistance
    target      = round(long_target_level, 4)

    # Short: ATR-based stop above entry, same real-target logic mirrored
    # below support — "breakdown" sits AT/NEAR support by construction, so it
    # gets the measured-move projection; other short setups target the
    # window support directly.
    s_setup = short_setup_type(closes, volumes, support, resistance)
    if gap_kind == "earnings":
        s_setup = "earnings_gap"           # not breakdown -> no measured-move short target
    s_conv  = short_conviction(s_setup, vol_ratio, dist_res, trend)
    short_stop  = round(price + ATR_STOP_MULT * atr14, 4)
    short_risk  = short_stop - price
    short_target_level = (support - base_height) if s_setup == "breakdown" else support
    short_target = round(short_target_level, 4)
    
    
    result = {
        "ticker":           ticker,
        "price":            price,
        "change_pct":       change_pct,
        "trend":            trend,
        "volume_ratio":     vol_ratio,
        "avg_volume":       round(avg_vol),
        "atr":              round(atr14, 4),
        "atr_pct":          atr_pct,
        "support":          support,
        "resistance":       resistance,
        "dist_support_pct": dist_sup,
        "dist_resist_pct":  dist_res,
        "setup":            setup,
        "conviction":       conv,
        "entry":            price,
        "stop":             stop,
        "target":           target,
        "ma20":             sma(closes, 20),
        "ma20_slope":       sma_slope(closes, 20, 5),
        "ma50":             sma(closes, 50),
        "ma200":            sma(closes, 200),
        "ma200_slope":      sma_slope(closes, 200, 20),
        "52w_high":         week52_high(highs),
        "rsi":              rsi(closes, 14),
        "rr":               round((target - price) / (price - stop), 2) if price > stop else None,
        # Target distance in ATRs — independent of ATR_STOP_MULT. This is what
        # scan.md's Steps 5-9 gate reads (>= 1.5): with the old 1-ATR stop,
        # rr >= 1.5 was algebraically the same test, so the funnel is unchanged
        # by the stop widening; rr itself now reports the true R:R at the wider stop.
        "target_atr":       round((target - price) / atr14, 2),
        # Short-side fields
        "short_setup":      s_setup,
        "short_conviction": s_conv,
        # Gap / news shock (2026-10-30): "earnings" | "news" | "unverified" | None
        "gap_event":        gap_kind,
        "gap_days_ago":     gap["days_ago"]  if gap else None,
        "gap_direction":    gap["direction"] if gap else None,
        "gap_size_atr":     gap["size_atr"]  if gap else None,
    }

    if s_conv in ("High", "Medium"):
        result["short_entry"]  = price
        result["short_stop"]   = short_stop
        result["short_target"] = short_target
        result["short_rr"]     = round((price - short_target) / short_risk, 2) if short_risk > 0 else None
        result["short_target_atr"] = round((price - short_target) / atr14, 2)

    return result


# ── Main ─────────────────────────────────────────────────────────────────────

# Orchestration: batch-downloads 1y of history per region (US/EU/JP/CA/BR),
# runs process_ticker() on each, sorts by conviction, writes data/market_data.json.
def main():
    # Logging setup — INFO to console + a fresh logfile each run. Flip to
    # logging.DEBUG to see the per-ticker drop reasons from process_ticker().
    os.makedirs("logs", exist_ok=True)
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # so em-dashes render on any Windows console
    except Exception:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s  %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler("logs/fetch_data.log", mode="w", encoding="utf-8"),
        ],
    )
    log.info("=" * 60)
    log.info(f"Market Data Fetcher — {datetime.now():%Y-%m-%d %H:%M}")
    log.info("=" * 60)

    all_tickers = load_watchlist(WATCHLIST_PATH)
    results = []
    errors  = []

    standard_tickers = [t for t in all_tickers if not is_european(t) and not is_japanese(t) and not is_canadian(t) and not is_brazilian(t)]
    eu_tickers       = [t for t in all_tickers if is_european(t)]
    jp_tickers       = [t for t in all_tickers if is_japanese(t)]
    ca_tickers       = [t for t in all_tickers if is_canadian(t)]
    br_tickers       = [t for t in all_tickers if is_brazilian(t)]

    log.info(f"regions — US:{len(standard_tickers)} EU:{len(eu_tickers)} "
             f"JP:{len(jp_tickers)} CA:{len(ca_tickers)} BR:{len(br_tickers)}")

    # ── Standard tickers — batch download ────────────────────────────────────
    batches = [standard_tickers[i:i+BATCH_SIZE] for i in range(0, len(standard_tickers), BATCH_SIZE)]
    total   = len(batches)

    for idx, batch in enumerate(batches, 1):
        log.info(f"US batch {idx}/{total} ({len(batch)} tickers) — downloading...")

        try:
            raw = yf.download(
                batch,
                period="1y",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                progress=False,
                threads=True,
            )
        except Exception as e:
            log.error(f"US batch {idx}/{total} download failed "
                      f"({len(batch)} tickers, first={batch[0]}): {e}", exc_info=True)
            errors.extend(batch)
            continue

        for ticker in batch:
            try:
                if len(batch) == 1:
                    hist = raw
                elif ticker in raw.columns.get_level_values(0):
                    hist = raw[ticker]
                else:
                    log.warning(f"{ticker}: absent from download response — skipped")
                    errors.append(ticker)
                    continue

                result = process_ticker(ticker, hist)
                if result:
                    results.append(result)
            except Exception as e:
                log.warning(f"{ticker}: processing failed: {e}", exc_info=True)
                errors.append(ticker)

        log.info(f"US batch {idx}/{total} done — {len(results)} records so far")

        if idx < total:
            time.sleep(BATCH_PAUSE)

    # ── European tickers — batched download ─────────────────────────────────────
    if eu_tickers:
        eu_batches = [eu_tickers[i:i+EU_BATCH_SIZE] for i in range(0, len(eu_tickers), EU_BATCH_SIZE)]
        eu_total   = len(eu_batches)
        log.info(f"EU: {len(eu_tickers)} tickers in {eu_total} batches of {EU_BATCH_SIZE}")

        for idx, batch in enumerate(eu_batches, 1):
            log.info(f"EU batch {idx}/{eu_total} ({len(batch)} tickers) — downloading...")
            try:
                raw = yf.download(
                    batch,
                    period="1y",
                    interval="1d",
                    group_by="ticker",
                    auto_adjust=True,
                    progress=False,
                    threads=True,
                )
            except Exception as e:
                log.error(f"batch download failed ({len(batch)} tickers, "
                          f"first={batch[0]}): {e}", exc_info=True)
                errors.extend(batch)
                continue

            for ticker in batch:
                try:
                    if len(batch) == 1:
                        hist = raw
                    elif ticker in raw.columns.get_level_values(0):
                        hist = raw[ticker]
                    else:
                        log.warning(f"{ticker}: absent from download response — skipped")
                        errors.append(ticker)
                        continue
                    result = process_ticker(ticker, hist)
                    if result:
                        results.append(result)
                except Exception as e:
                    log.warning(f"{ticker}: processing failed: {e}", exc_info=True)
                    errors.append(ticker)

            log.info(f"batch done — {len(results)} records so far")
            if idx < eu_total:
                time.sleep(EU_BATCH_PAUSE)

    # ── Japanese tickers — batched download ──────────────────────────────────
    if jp_tickers:
        jp_batches = [jp_tickers[i:i+JP_BATCH_SIZE] for i in range(0, len(jp_tickers), JP_BATCH_SIZE)]
        jp_total   = len(jp_batches)
        log.info(f"JP: {len(jp_tickers)} tickers in {jp_total} batches of {JP_BATCH_SIZE}")

        for idx, batch in enumerate(jp_batches, 1):
            log.info(f"JP batch {idx}/{jp_total} ({len(batch)} tickers) — downloading...")
            try:
                raw = yf.download(
                    batch,
                    period="1y",
                    interval="1d",
                    group_by="ticker",
                    auto_adjust=True,
                    progress=False,
                    threads=True,
                )
            except Exception as e:
                log.error(f"batch download failed ({len(batch)} tickers, "
                          f"first={batch[0]}): {e}", exc_info=True)
                errors.extend(batch)
                continue

            for ticker in batch:
                try:
                    if len(batch) == 1:
                        hist = raw
                    elif ticker in raw.columns.get_level_values(0):
                        hist = raw[ticker]
                    else:
                        log.warning(f"{ticker}: absent from download response — skipped")
                        errors.append(ticker)
                        continue
                    result = process_ticker(ticker, hist)
                    if result:
                        results.append(result)
                except Exception as e:
                    log.warning(f"{ticker}: processing failed: {e}", exc_info=True)
                    errors.append(ticker)

            log.info(f"batch done — {len(results)} records so far")
            if idx < jp_total:
                time.sleep(JP_BATCH_PAUSE)

    # ── Canadian tickers — batched download ──────────────────────────────────
    if ca_tickers:
        ca_batches = [ca_tickers[i:i+CA_BATCH_SIZE] for i in range(0, len(ca_tickers), CA_BATCH_SIZE)]
        ca_total   = len(ca_batches)
        log.info(f"CA: {len(ca_tickers)} tickers in {ca_total} batches of {CA_BATCH_SIZE}")

        for idx, batch in enumerate(ca_batches, 1):
            log.info(f"CA batch {idx}/{ca_total} ({len(batch)} tickers) — downloading...")
            try:
                raw = yf.download(
                    batch,
                    period="1y",
                    interval="1d",
                    group_by="ticker",
                    auto_adjust=True,
                    progress=False,
                    threads=True,
                )
            except Exception as e:
                log.error(f"batch download failed ({len(batch)} tickers, "
                          f"first={batch[0]}): {e}", exc_info=True)
                errors.extend(batch)
                continue

            for ticker in batch:
                try:
                    if len(batch) == 1:
                        hist = raw
                    elif ticker in raw.columns.get_level_values(0):
                        hist = raw[ticker]
                    else:
                        log.warning(f"{ticker}: absent from download response — skipped")
                        errors.append(ticker)
                        continue
                    result = process_ticker(ticker, hist)
                    if result:
                        results.append(result)
                except Exception as e:
                    log.warning(f"{ticker}: processing failed: {e}", exc_info=True)
                    errors.append(ticker)

            log.info(f"batch done — {len(results)} records so far")
            if idx < ca_total:
                time.sleep(CA_BATCH_PAUSE)

    # ── Brazilian tickers — batched download ─────────────────────────────────
    if br_tickers:
        br_batches = [br_tickers[i:i+BR_BATCH_SIZE] for i in range(0, len(br_tickers), BR_BATCH_SIZE)]
        br_total   = len(br_batches)
        log.info(f"BR: {len(br_tickers)} tickers in {br_total} batches of {BR_BATCH_SIZE}")

        for idx, batch in enumerate(br_batches, 1):
            log.info(f"BR batch {idx}/{br_total} ({len(batch)} tickers) — downloading...")
            try:
                raw = yf.download(
                    batch,
                    period="1y",
                    interval="1d",
                    group_by="ticker",
                    auto_adjust=True,
                    progress=False,
                    threads=True,
                )
            except Exception as e:
                log.error(f"batch download failed ({len(batch)} tickers, "
                          f"first={batch[0]}): {e}", exc_info=True)
                errors.extend(batch)
                continue

            for ticker in batch:
                try:
                    if len(batch) == 1:
                        hist = raw
                    elif ticker in raw.columns.get_level_values(0):
                        hist = raw[ticker]
                    else:
                        log.warning(f"{ticker}: absent from download response — skipped")
                        errors.append(ticker)
                        continue
                    result = process_ticker(ticker, hist)
                    if result:
                        results.append(result)
                except Exception as e:
                    log.warning(f"{ticker}: processing failed: {e}", exc_info=True)
                    errors.append(ticker)

            log.info(f"batch done — {len(results)} records so far")
            if idx < br_total:
                time.sleep(BR_BATCH_PAUSE)

    # ── Schema validation — every record must match schemas.TickerSignal ─────
    # Valid records continue down the pipeline; invalid ones are quarantined
    # with the ticker name and which field(s) failed, and never reach the JSON.
    validated = []
    rejected  = []   # each entry: {"ticker": ..., "error": "field: reason; ..."}
    for record in results:
        try:
            TickerSignal.model_validate(record)
            validated.append(record)
        except ValidationError as e:
            msg = "; ".join(
                f"{err['loc'][0] if err['loc'] else 'record'}: {err['msg']}"
                for err in e.errors()
            )
            rejected.append({"ticker": record.get("ticker", "?"), "error": msg})
            log.warning(f"{record.get('ticker', '?')}: schema rejected — {msg}")
    results = validated
    log.info(f"schema validation — {len(validated)} passed, {len(rejected)} rejected")

    conviction_order = {"High": 0, "Medium": 1, "Low": 2}
    results.sort(key=lambda x: (conviction_order.get(x["conviction"], 3), x["ticker"]))

    high_conv        = [r for r in results if r["conviction"] == "High"]
    medium_conv      = [r for r in results if r["conviction"] == "Medium"]
    short_high_conv  = [r for r in results if r.get("short_conviction") == "High"]
    short_medium_conv= [r for r in results if r.get("short_conviction") == "Medium"]

    summary = {
        "generated_at":             datetime.now().isoformat(),
        "total_processed":          len(results),
        "total_errors":             len(errors),
        "high_conviction":          len(high_conv),
        "medium_conviction":        len(medium_conv),
        "short_high_conviction":    len(short_high_conv),
        "short_medium_conviction":  len(short_medium_conv),
        "filters": {
            "us_min_avg_volume":  MIN_AVG_VOLUME,
            "us_min_atr_pct":     MIN_ATR_PCT,
            "eu_min_avg_volume":  EU_MIN_AVG_VOLUME,
            "eu_min_atr_pct":     EU_MIN_ATR_PCT,
            "sr_window_days":     SR_WINDOW,
            "rr_ratio":           RR_RATIO,
        },
        "tickers_with_errors": errors[:50],
        "schema_rejected":     len(rejected),
        "schema_rejected_details": rejected[:50],
    }

    output = {"summary": summary, "signals": results}

    os.makedirs("./data", exist_ok=True)
    with open(OUTPUT_PATH, "w") as f:
        json.dump(output, f, indent=2)
    # dated copy, never overwritten: data/market_data_history/market_data_<date>.json
    save_daily_copy(OUTPUT_PATH, MARKET_DATA_HISTORY_DIR)

    log.info("=" * 60)
    log.info(f"DONE — output saved to {OUTPUT_PATH}")
    log.info(f"  processed: {len(results)} records  (after vol/ATR filters + schema)")
    log.info(f"  LONG  — High: {len(high_conv)}  Medium: {len(medium_conv)}")
    log.info(f"  SHORT — High: {len(short_high_conv)}  Medium: {len(short_medium_conv)}")
    log.info(f"  errors: {len(errors)}  |  schema-rejected: {len(rejected)}")
    log.info("=" * 60)

    # ── Report (for the human reader — stays print, not telemetry) ──────────
    print(f"\nTop LONG high-conviction setups:")
    print(f"{'─'*60}")
    for r in high_conv[:10]:
        print(f"  {r['ticker']:<12} {r['setup']:<14} {r['trend']:<10} "
              f"ATR%: {r['atr_pct']}  vol_ratio: {r['volume_ratio']}")

    print(f"\nTop SHORT high-conviction candidates:")
    print(f"{'─'*60}")
    for r in short_high_conv[:10]:
        print(f"  {r['ticker']:<12} {r['short_setup']:<14} {r['trend']:<10} "
              f"ATR%: {r['atr_pct']}  short_stop: {r.get('short_stop','n/a')}  "
              f"short_target: {r.get('short_target','n/a')}")

    print(f"\nNote: short candidates require squeeze pre-check before entry (see RISK.md).")
    print(f"Now run /scan in Claude Code to get full signals.\n")


if __name__ == "__main__":
    main()
