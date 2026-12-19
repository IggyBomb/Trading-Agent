#!/usr/bin/env python3
"""
monitors/portfolio_beta.py -- how much market are we really holding? (added 2026-12-17)

Measures the beta of the open positions (table portfolio_human) and compares it with the
target of the regime vector (pipeline/regime_vector.py). It only prints: it never changes a
position, a size, a score or a table.

TWO BETAS, do not mix them up
  stocks   average beta of the names you hold, as if they were all your money
  capital  the same names at their real size, with the uninvested cash at beta 0
  Seven names of beta 0.6 at 1% each are 0.6 on the stocks and 0.04 on the capital.

TARGET, for the capital that is not in single stocks
  vector ON                      all in an S&P 500 ETF                        beta 1.00
  vector OFF                     all in defensive ETFs (healthcare, staples)  beta 0.60
  OFF, S&P 10% below its high    1/3 S&P, 2/3 defensive                       beta 0.73
  OFF, S&P 15% below its high    2/3 S&P, 1/3 defensive                       beta 0.87
  While the vector is OFF the gap is filled with DEFENSIVE ETFs, not with the S&P: moving only
  the share of index and cash gained nothing in the 1964-2025 test.

SIZES
  portfolio_human has no sizes: every position counts BETA_DEFAULT_WEIGHT_PCT (config) unless
  you pass them. Weights are % of the whole account.
  --capital is the % of the account given to this system (default 100 = the whole account).

Usage (from the repo root):
  python3 monitors/portfolio_beta.py
  python3 monitors/portfolio_beta.py --weight 2
  python3 monitors/portfolio_beta.py --weights AAA=2.5,BBB=1 --capital 20
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401

import argparse
import sqlite3
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

import regime_vector as rv
from config import (  # noqa: E402
    BETA_DEFAULT_WEIGHT_PCT, DATA_DIR, REGIME_VECTOR_PATH, RV_MAX_AGE_HOURS,
)
from watchlist_ranker import load_gold_regime as load_fresh_json  # same freshness rule

DB_PATH = DATA_DIR / "scan_tracking.db"
INDEX = rv.INDEX
BETA_SESSIONS = 250
MIN_SESSIONS = 120
ASSUMED_BETA = 1.0              # a name without enough prices, flagged in the output


# ── inputs ──────────────────────────────────────────────────────────────────
def open_positions(db_path=DB_PATH) -> list[str]:
    """Tickers with an OPEN row in portfolio_human. The database is opened read-only."""
    if not Path(db_path).exists():
        return []
    with sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True) as c:
        rows = c.execute("SELECT DISTINCT ticker FROM portfolio_human WHERE status = 'OPEN' "
                         "ORDER BY ticker").fetchall()
    return [r[0] for r in rows]


def parse_weights(text: str | None) -> dict[str, float]:
    """'AAA=2.5,BBB=1' -> {'AAA': 2.5, 'BBB': 1.0}"""
    out = {}
    for part in (text or "").split(","):
        if not part.strip():
            continue
        name, _, value = part.partition("=")
        try:
            weight = float(value)
        except ValueError:
            raise SystemExit(f"--weights: '{part.strip()}' is not TICKER=percent")
        if not 0 <= weight <= 100:
            raise SystemExit(f"--weights: {part.strip()} must be between 0 and 100")
        out[name.strip().upper()] = weight
    return out


def fetch_closes(tickers: list[str]) -> dict[str, pd.Series]:
    import yfinance as yf
    start = (datetime.today() - timedelta(days=420)).strftime("%Y-%m-%d")
    names = sorted(set(tickers) | {INDEX})
    raw = yf.download(names, start=start, progress=False, auto_adjust=True, group_by="ticker",
                      threads=True)
    out = {}
    for t in names:
        try:
            s = raw[t]["Close"].dropna()
        except KeyError:
            continue
        s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
        if len(s):
            out[t] = s
    return out


# ── pure calculations (unit-tested) ─────────────────────────────────────────
def beta(stock: pd.Series | None, index: pd.Series | None, foreign: bool = False) -> float | None:
    """Slope of daily returns on the S&P 500 over the last BETA_SESSIONS. Markets that close
    before New York react to part of the US day on the next morning, so for them the slope on
    the previous US session is added (Dimson)."""
    if stock is None or index is None:
        return None
    both = np.log(pd.DataFrame({"y": stock, "x": index}).dropna())     # days both markets traded
    d = both.diff()
    d["lag"] = d["x"].shift(1)
    d = d.dropna().tail(BETA_SESSIONS)
    if len(d) < MIN_SESSIONS:
        return None
    cols = ["x", "lag"] if foreign else ["x"]
    design = np.column_stack([np.ones(len(d))] + [d[c] for c in cols])
    coef, *_ = np.linalg.lstsq(design, d["y"].to_numpy(), rcond=None)
    return float(coef[1:].sum())


def assess(betas: dict[str, float], weights: dict[str, float], capital: float = 100.0,
           vector: dict | None = None) -> dict:
    """`weights` in % of the account, `capital` = % of the account given to this system.
    Everything returned is in % of that capital."""
    w = {t: weights[t] / capital * 100 for t in betas}
    invested = sum(w.values())
    contribution = sum(w[t] / 100 * betas[t] for t in betas)
    free = max(0.0, 100.0 - invested)
    out = {"invested_pct": invested, "free_pct": free, "beta_capital": contribution,
           "beta_stocks": contribution / (invested / 100) if invested else None,
           "target_beta": None, "index_pct": None, "defensive_pct": None, "beta_after": None}
    mix = rv.target_mix((vector or {}).get("state"), (vector or {}).get("step") or 0)
    if mix:
        out.update(target_beta=mix["beta"], index_pct=free * mix["index"],
                   defensive_pct=free * mix["defensive"],
                   beta_after=contribution + free / 100 * mix["beta"])
    return out


def report(betas, weights, assumed, capital, vector):
    a = assess(betas, weights, capital, vector)
    print(f"\n  PORTFOLIO BETA  |  {len(betas)} open positions  |  capital = {capital:g}% of the account")
    print(f"  {'-' * 62}")
    for t in sorted(betas, key=lambda k: -betas[k]):
        print(f"    {t:<10} beta {betas[t]:5.2f}   {weights[t]:5.2f}% of the account"
              + ("   ! too few prices, beta 1 assumed" if t in assumed else ""))
    print(f"  {'-' * 62}")
    if a["beta_stocks"] is not None:
        print(f"    beta of the stocks     {a['beta_stocks']:.2f}")
    print(f"    beta of the capital    {a['beta_capital']:.2f}   "
          f"({a['invested_pct']:.1f}% invested, {a['free_pct']:.1f}% not in stocks)")
    if a["invested_pct"] > 100:
        print("    ! the sizes add up to more than the capital: check --capital and --weights")
    if a["target_beta"] is None:
        print("    regime vector unknown: no target today\n")
        return a
    print(f"\n    vector {vector['state']}"
          + (f", step {vector['step']}" if vector["state"] == "OFF" and vector.get("step") else "")
          + f" (close of {vector.get('last_bar')})")
    print(f"    target beta            {a['target_beta']:.2f}")
    print(f"    to get there           {a['index_pct']:.0f}% S&P 500 ETF, {a['defensive_pct']:.0f}% defensive ETFs"
          f"  -> beta {a['beta_after']:.2f}")
    print("    Advice only. Size and timing are your decision.\n")
    return a


def current_vector() -> dict:
    """The file written by the pipeline if it is fresh, else a live reading (not saved)."""
    return load_fresh_json(REGIME_VECTOR_PATH, RV_MAX_AGE_HOURS) or rv.classify(rv.fetch_closes())


def main(argv=None):
    ap = argparse.ArgumentParser(description="Beta of the open positions against the regime target")
    ap.add_argument("--weight", type=float, default=BETA_DEFAULT_WEIGHT_PCT,
                    help="size of every position, %% of the account (default %(default)s)")
    ap.add_argument("--weights", help="sizes by name, e.g. AAA=2.5,BBB=1 (the rest use --weight)")
    ap.add_argument("--capital", type=float, default=100.0,
                    help="%% of the account given to this system (default 100)")
    args = ap.parse_args(argv)
    if not 0 < args.capital <= 100:
        ap.error("--capital must be above 0 and at most 100")
    if not 0 <= args.weight <= 100:
        ap.error("--weight must be between 0 and 100")

    tickers = open_positions()
    given = parse_weights(args.weights)
    unknown = sorted(set(given) - {t.upper() for t in tickers})
    if unknown:
        print(f"  ! not open in portfolio_human, ignored: {', '.join(unknown)}")
    closes = fetch_closes(tickers) if tickers else {}
    betas, assumed = {}, set()
    for t in tickers:
        b = beta(closes.get(t), closes.get(INDEX), foreign="." in t)
        if b is None:
            assumed.add(t)
        betas[t] = ASSUMED_BETA if b is None else b
    weights = {t: given.get(t.upper(), args.weight) for t in tickers}
    report(betas, weights, assumed, args.capital, current_vector())
    return 0


if __name__ == "__main__":
    sys.exit(main())
