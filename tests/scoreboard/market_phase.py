#!/usr/bin/env python3
"""
market_phase.py -- mechanical MARKET PHASE label per day, US and Europe. Added 2026-12-15.

Used by the scoreboard (tests/scoreboard/scoreboard.py) to split every test's results by the
market phase on the day the decision was made. Definitions FIXED on 2026-12-15 (never tuned to
make a rule look good -- read tests/scoreboard/README.txt):

  index: US = S&P 500 (^GSPC), EU = STOXX Europe 600 (^STOXX)
  UPTREND    index > its 50-day average, 50-day > 200-day, 50-day rising over 10 sessions
  DOWNTREND  index < its 50-day average and the 50-day falling over 10 sessions
  CHOPPY     neither of those, OR efficiency ratio < 0.25 (overrides both): |20-day net move|
             divided by the sum of the 20 daily |moves|; low = back and forth, going nowhere
  +DEFENSIVE (overlay) defensive sectors beat cyclical sectors by > 2 points over 21 sessions
             US: XLU XLP XLV vs XLK XLY XLI;  EU: EXV4.DE (health) EXH3.DE (food & drink)
             vs EXV3.DE (tech) EXH4.DE (industrials)
  VIX >= 20  stress flag (US VIX, recorded for both regions)

The label of a day uses closes up to and including that day. A decision made at the 16:45 scan
on day d could only know the label of the previous session: use phase_before(table, region, d).
"""
import numpy as np
import pandas as pd

MA_FAST, MA_SLOW, SLOPE_DAYS = 50, 200, 10
ER_DAYS, ER_CHOPPY = 20, 0.25
ROT_DAYS, ROT_DEFENSIVE_PTS = 21, 2.0
VIX_HIGH = 20.0

REGIONS = {
    "US": {"index": "^GSPC", "defensive": ["XLU", "XLP", "XLV"], "cyclical": ["XLK", "XLY", "XLI"]},
    "EU": {"index": "^STOXX", "defensive": ["EXV4.DE", "EXH3.DE"], "cyclical": ["EXV3.DE", "EXH4.DE"]},
}
VIX = "^VIX"
ALL_TICKERS = sorted({VIX} | {t for r in REGIONS.values() for t in [r["index"], *r["defensive"], *r["cyclical"]]})


def efficiency_ratio(s, n=ER_DAYS):
    return (s - s.shift(n)).abs() / s.diff().abs().rolling(n).sum()


def classify(closes, region):
    """DataFrame indexed by date: phase, defensive, vix_high, label, er, rot_pts, region."""
    cfg = REGIONS[region]
    s = closes[cfg["index"]].dropna()
    ma_f, ma_s = s.rolling(MA_FAST).mean(), s.rolling(MA_SLOW).mean()
    rising = ma_f > ma_f.shift(SLOPE_DAYS)
    up = (s > ma_f) & (ma_f > ma_s) & rising
    down = (s < ma_f) & ~rising
    er = efficiency_ratio(s)
    phase = pd.Series(np.where(up, "UPTREND", np.where(down, "DOWNTREND", "CHOPPY")), index=s.index)
    phase[er < ER_CHOPPY] = "CHOPPY"
    phase[ma_s.isna() | er.isna()] = None
    c = closes.reindex(s.index).ffill(limit=3)
    dfn = [t for t in cfg["defensive"] if t in c]
    cyc = [t for t in cfg["cyclical"] if t in c]
    rot = (c[dfn].pct_change(ROT_DAYS).mean(axis=1) - c[cyc].pct_change(ROT_DAYS).mean(axis=1)) * 100 \
        if dfn and cyc else pd.Series(np.nan, index=s.index)
    vix = c[VIX] if VIX in c else pd.Series(np.nan, index=s.index)
    out = pd.DataFrame({"phase": phase, "defensive": rot > ROT_DEFENSIVE_PTS, "vix_high": vix >= VIX_HIGH,
                        "er": er.round(3), "rot_pts": rot.round(2), "vix": vix.round(2)})
    out["label"] = out.phase.where(out.phase.isna(), out.phase + np.where(out.defensive, " +DEF", ""))
    out["region"] = region
    return out.dropna(subset=["phase"])


def build(closes):
    """Both regions stacked: columns date, region, phase, defensive, vix_high, label, er, rot_pts, vix."""
    parts = []
    for region, cfg in REGIONS.items():
        if cfg["index"] in closes and closes[cfg["index"]].notna().sum() > MA_SLOW:
            p = classify(closes, region)
            p.index.name = "date"
            parts.append(p.reset_index())
    t = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    if not t.empty:
        t["date"] = pd.to_datetime(t["date"]).dt.strftime("%Y-%m-%d")
    return t


def phase_before(table, region, day):
    """Label of the last session strictly BEFORE `day` for `region` (what a 16:45 scan knew)."""
    p = table[(table.region == region) & (table.date < day)]
    return None if p.empty else p.iloc[-1]["label"]


def download_closes(start="2024-06-01"):
    import yfinance as yf
    raw = yf.download(ALL_TICKERS, start=start, auto_adjust=True, progress=False)["Close"]
    raw.index = pd.to_datetime(raw.index).tz_localize(None).normalize()
    from datetime import datetime
    now = datetime.now()
    if now.hour < 22:                       # today's bar is still moving: leave it out
        raw = raw[raw.index < pd.Timestamp(now.date())]
    return raw
