#!/usr/bin/env python3
"""
pipeline/regime_vector.py -- is tech leading the defensives again? (added 2026-12-17)

WHY
  After a sell-off the system stays in healthcare and staples while tech restarts, and loses
  points to the benchmark. This script measures the restart directly, instead of waiting for
  the index to climb back over its averages.

THE VECTOR
  ratio    = XLK against the average of XLV and XLP (daily returns, dividends included)
  strength = move of the ratio over n sessions / (its 60-session daily volatility x sqrt(n))
  micro    = average of the 10- and 20-session strengths      (the short trend)
  macro    = the 120-session strength                         (the wider trend)

  macro > 0 (tech leads the wider trend): ON, unless micro < -1; back ON when micro > 0
  macro < 0 (defensives lead)           : OFF, unless micro > +1; back OFF when micro < 0

  So a short move against the wider trend has to be strong to count, and one in its favour
  does not. Between the thresholds the state stays what it was.

STEPS (only matter while the vector is OFF)
  S&P 500 10% below its high -> 1/3 of the free capital in the index, 15% -> 2/3. A step stays
  until a new high. They are there because the first days of a rebound come before any signal.

WHAT USES IT
  - pipeline/rank_compare.py: a second ranking with +/-5 points on US tech / defensive stocks,
    printed next to the classic one. watchlist_ranker.py does not read this file.
  - monitors/portfolio_beta.py: how much market to hold. Advice only.

EVIDENCE (US, 1964-2025, acting one day after the signal, 0.05% cost per trade)
  Tested on sector baskets, NOT on single stocks and NOT on the +/-5 points. Free capital split
  as in STEPS, defensives = healthcare + staples:
    yearly return 13.1% against 11.9% for a copy of today's regime rule and 11.1% for the
    market; gain beyond beta 2.2 points (t 4.0) against 1.8 (t 2.5). The advantage over today's
    rule, about 1 point a year, is not proven (t 1.4).
  Using the vector only to raise and lower beta (index + cash) gained nothing (-0.1). That is
  why it decides WHAT to hold, and beta is only measured.
  The state changes 8-9 times a year and the steps make a long bear market worse (2007-09:
  -47% against -37%, market -54%).

Missing or old data never produces points: the state is then UNKNOWN.

Usage: python3 pipeline/regime_vector.py          -> data/regime_vector.json
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from config import (  # noqa: E402
    DATA_DIR, REGIME_VECTOR_PATH, RV_ALERT_DISTANCE, RV_DEFENSIVE_BETA,
    RV_DEFENSIVE_SECTORS, RV_MACRO_SESSIONS, RV_MICRO_SESSIONS, RV_MICRO_THRESHOLD, RV_POINTS,
    RV_STEPS, RV_TECH_SECTORS, RV_VOL_SESSIONS, SCAN_TRACKING_TABLE,
)

TECH, DEFENSIVES, INDEX = "XLK", ("XLV", "XLP"), "SPY"
TICKERS = (TECH,) + DEFENSIVES + (INDEX,)
# Long on purpose. The state depends on the one before it, and a step on the last S&P high,
# which can be years old (2000 -> 2007 -> 2013).
FETCH_YEARS = 15
MAX_BAR_AGE_DAYS = 6            # last close older than this (long weekend included) -> UNKNOWN
RESTART_SESSIONS = 10           # "just switched ON": list the tech WAITs to look at again
WAIT_LOOKBACK_DAYS = 21


# ── fetch ───────────────────────────────────────────────────────────────────
def completed_only(closes: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Drops today's bar until the US close. At the 16:00 run it is a half-day price, and the
    rule was tested on closes only."""
    now = now if now is not None else pd.Timestamp.now(tz="America/New_York")
    today = now.tz_localize(None).normalize()
    if now.hour * 60 + now.minute < 16 * 60 + 15:
        return closes[closes.index < today]
    return closes[closes.index <= today]


def fetch_closes() -> pd.DataFrame:
    """Dividend-adjusted closes of TICKERS, completed sessions only. Empty on any failure."""
    try:
        import yfinance as yf
        start = (datetime.today() - timedelta(days=365 * FETCH_YEARS)).strftime("%Y-%m-%d")
        raw = yf.download(list(TICKERS), start=start, progress=False, auto_adjust=True,
                          group_by="ticker", threads=True)
        out = pd.DataFrame({t: raw[t]["Close"] for t in TICKERS})
        out.index = pd.to_datetime(out.index).tz_localize(None).normalize()
        return completed_only(out.dropna())
    except Exception as e:
        print(f"  ! regime vector prices unavailable: {e}")
        return pd.DataFrame(columns=list(TICKERS), dtype=float)


# ── pure calculations (unit-tested) ─────────────────────────────────────────
def strength(log_ratio: pd.Series, n: int) -> pd.Series:
    """Move over n sessions, in units of what n random sessions would normally do."""
    vol = log_ratio.diff().rolling(RV_VOL_SESSIONS).std()
    return (log_ratio - log_ratio.shift(n)) / (vol * np.sqrt(n))


def history(closes: pd.DataFrame) -> pd.DataFrame:
    """One row per session: micro, macro, on (1 / 0 / NaN = not enough history), drawdown_pct
    and step (how many of RV_STEPS are active)."""
    cols = ["micro", "macro", "on", "drawdown_pct", "step"]
    if closes is None or closes.empty:
        return pd.DataFrame(columns=cols, dtype=float)
    r = closes.pct_change().fillna(0.0)
    defensive = r[list(DEFENSIVES)].mean(axis=1)
    log_ratio = np.log1p(r[TECH]).cumsum() - np.log1p(defensive).cumsum()
    micro = sum(strength(log_ratio, n) for n in RV_MICRO_SESSIONS) / len(RV_MICRO_SESSIONS)
    macro = strength(log_ratio, RV_MACRO_SESSIONS)

    on, current = [], 0.0
    for mi, ma in zip(micro.to_numpy(), macro.to_numpy()):
        if np.isnan(mi) or np.isnan(ma):
            on.append(np.nan)
            continue
        if ma > 0:
            current = 0.0 if mi < -RV_MICRO_THRESHOLD else (1.0 if mi > 0 else current)
        else:
            current = 1.0 if mi > RV_MICRO_THRESHOLD else (0.0 if mi < 0 else current)
        on.append(current)

    spx = closes[INDEX]
    drawdown = (1 - spx / spx.cummax()) * 100
    reached = sum((drawdown >= level).astype(int) for level, _ in RV_STEPS)
    step = reached.groupby((drawdown == 0).cumsum()).cummax()      # held until a new high
    return pd.DataFrame({"micro": micro, "macro": macro, "on": on,
                         "drawdown_pct": drawdown, "step": step}, index=closes.index)[cols]


def state_name(on) -> str:
    return "UNKNOWN" if on is None or pd.isna(on) else ("ON" if on else "OFF")


def state_before(hist: pd.DataFrame, day) -> str:
    """State known on the morning of `day`: last close strictly before it."""
    past = hist[hist.index < pd.Timestamp(day)]
    return state_name(past["on"].iloc[-1]) if len(past) else "UNKNOWN"


def points_for(state: str | None, sector: str | None, ticker: str | None) -> float:
    """Composite points for one stock. US listings only: the evidence is on US sectors."""
    if state not in ("ON", "OFF") or not ticker or "." in ticker:
        return 0.0
    if sector in RV_TECH_SECTORS:
        return RV_POINTS if state == "ON" else -RV_POINTS
    if sector in RV_DEFENSIVE_SECTORS and state == "OFF":
        return RV_POINTS
    return 0.0


def early_warning(state: str, micro: float, macro: float) -> bool:
    """OFF, but within RV_ALERT_DISTANCE of switching on: above +0.5 when the wider trend is
    against tech, above -0.5 when it favours tech. Only prepares the list of tech WAITs."""
    switch_on = 0.0 if macro > 0 else RV_MICRO_THRESHOLD
    return bool(state == "OFF" and micro > switch_on - RV_ALERT_DISTANCE)


def target_mix(state: str, step: int) -> dict | None:
    """Split of the capital that is not in single stocks: index / defensives, and its beta."""
    if state not in ("ON", "OFF"):
        return None
    index = 1.0 if state == "ON" else (RV_STEPS[int(step) - 1][1] if step else 0.0)
    return {"index": round(index, 4), "defensive": round(1 - index, 4),
            "beta": round(index + (1 - index) * RV_DEFENSIVE_BETA, 2)}


def classify(closes: pd.DataFrame, today=None) -> dict:
    """Today's reading, ready to be saved."""
    hist = history(closes)
    today = pd.Timestamp(today) if today is not None else pd.Timestamp.today().normalize()
    unknown = {"state": "UNKNOWN", "since": None, "sessions_in_state": None, "micro": None,
               "macro": None, "early_warning": False, "drawdown_pct": None, "step": 0, "target": None,
               "last_bar": None}
    if hist.empty:
        return {**unknown, "notes": ["no prices"]}
    last, last_bar = hist.iloc[-1], hist.index[-1]
    if pd.isna(last["on"]):
        return {**unknown, "last_bar": str(last_bar.date()), "notes": ["not enough history"]}
    if (today - last_bar).days > MAX_BAR_AGE_DAYS:
        return {**unknown, "last_bar": str(last_bar.date()), "notes": ["prices are old"]}

    known = hist["on"].dropna()
    run = known[(known != known.shift()).cumsum() == (known != known.shift()).cumsum().iloc[-1]]
    state, step = state_name(last["on"]), int(last["step"])
    with_trend = (last["macro"] > 0) == (state == "ON")
    if state == "ON":
        flip = f"goes OFF if micro falls below {-RV_MICRO_THRESHOLD if last['macro'] > 0 else 0:+.1f}"
    else:
        flip = f"goes ON if micro rises above {0 if last['macro'] > 0 else RV_MICRO_THRESHOLD:+.1f}"
    notes = [("with" if with_trend else "against") + " the 120-session trend", flip]
    warning = early_warning(state, last["micro"], last["macro"])
    if step and state == "OFF":
        notes.append(f"S&P step {step} of {len(RV_STEPS)} active until a new high")
    return {"state": state, "since": str(run.index[0].date()), "sessions_in_state": len(run),
            "micro": round(float(last["micro"]), 2), "macro": round(float(last["macro"]), 2),
            "early_warning": warning, "drawdown_pct": round(float(last["drawdown_pct"]), 1), "step": step,
            "target": target_mix(state, step), "last_bar": str(last_bar.date()), "notes": notes}


def tech_waits(db_path, since: str) -> list[tuple]:
    """(ticker, last WAIT date) of tech names whose LATEST verdict since `since` is a WAIT."""
    if not Path(db_path).exists():
        return []
    marks = ",".join("?" * len(RV_TECH_SECTORS))
    with sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True) as c:
        rows = c.execute(
            f"SELECT ticker, scan_date, final_verdict FROM {SCAN_TRACKING_TABLE} "
            f"WHERE scan_date >= ? AND sector IN ({marks}) ORDER BY scan_date, id",
            (since, *sorted(RV_TECH_SECTORS))).fetchall()
    latest = {t: (d, v) for t, d, v in rows}
    return sorted((t, d) for t, (d, v) in latest.items() if (v or "").upper().startswith("WAIT"))


def message(out: dict) -> str | None:
    """The line worth reading today: tech just restarted, or is about to. None on other days."""
    restarted = out["state"] == "ON" and (out["sessions_in_state"] or 0) <= RESTART_SESSIONS
    if not (restarted or out["early_warning"]):
        return None
    waits = ", ".join(f"{t} ({d})" for t, d in out.get("tech_waits") or []) or "none in the last 3 weeks"
    head = ("Tech has just restarted: the vector switched ON." if restarted else
            "EARLY WARNING: the vector is close to switching ON. Prepare, do not buy on this alone.")
    return f"{head}\n  Tech WAITs to look at again (the earnings rule still applies): {waits}"


def main():
    print("\n  Fetching regime-vector inputs...")
    out = classify(fetch_closes())
    out["generated_at"] = datetime.now(timezone.utc).isoformat()
    since = (datetime.today() - timedelta(days=WAIT_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    try:
        out["tech_waits"] = tech_waits(DATA_DIR / "scan_tracking.db", since)
    except sqlite3.Error as e:
        out["tech_waits"] = []
        print(f"    ! tracker not read: {e}")
    Path(REGIME_VECTOR_PATH).parent.mkdir(exist_ok=True)
    with open(REGIME_VECTOR_PATH, "w") as f:
        json.dump(out, f, indent=2)

    print(f"\n  REGIME VECTOR: {out['state']}" + (f" since {out['since']}" if out["since"] else ""))
    for k in ("micro", "macro", "drawdown_pct", "step", "last_bar"):
        print(f"    {k:<14} {out[k]}")
    if out["target"]:
        print(f"    {'target beta':<14} {out['target']['beta']}")
    for n in out["notes"]:
        print(f"    - {n}")
    print("    - its points only enter the second ranking (pipeline/rank_compare.py)")
    if message(out):
        print(f"\n  {message(out)}")
    print(f"\n  Saved -> {REGIME_VECTOR_PATH}\n")
    return 0 if out["state"] != "UNKNOWN" else 1


if __name__ == "__main__":
    sys.exit(main())
