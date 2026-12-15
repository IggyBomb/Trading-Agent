#!/usr/bin/env python3
"""
pipeline/fundamental_agent.py — Fundamental analysis layer
Reads High/Medium conviction tickers from market_data.json,
fetches fundamental data via yfinance, scores each on value/quality/growth,
and writes data/fundamental_data.json.

Run after pipeline/fetch_data.py:
  python3 pipeline/fetch_data.py
  python3 pipeline/fundamental_agent.py
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401


# ═════════════════════════════════════════════════════════════════════════════
#  SCORING REVIEW — functions tagged "REVIEW(scoring)" define the fundamental
#  score bands, the 33/34/33 composite weights, and the rating thresholds.
#  All hand-picked and sector-blind — they need a second opinion.
#
#  RAW(yfinance) — every ratio below is now calculated by us from raw .info
#  primitives (price, EPS, book value, EBITDA, debt, cash, shares...) instead
#  of trusting Yahoo's own pre-baked trailingPE/priceToBook/etc. The field
#  names used in _raw() match yfinance's typical schema but have NOT been
#  confirmed against a live call in this environment (network blocked here).
#  If a value comes back None where you'd expect a number, check the exact
#  key with:
#    python3 -c "import yfinance as yf; print(yf.Ticker('AAPL').info.get('KEY'))"
#  Exception: revenue/earnings growth still come straight from Yahoo
#  (revenueGrowth/earningsGrowth) — a true YoY calc needs financial-statement
#  history, a separate heavier call, not a field inside .info. Same for PEG's
#  growth input — see compute_ratios() below.
#
#  Search for: REVIEW(scoring), RAW(yfinance)
# ═════════════════════════════════════════════════════════════════════════════

import json
import os
import sys
import time
from datetime import datetime
from schemas import FundamentalRecord
from pydantic import ValidationError
import logging
log = logging.getLogger("fundamental_agent")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "No financial Advice"))  # repo root/No financial Advice
from disclaimer import OPINION_PREFIX, DISCLAIMER_SUFFIX


try:
    import yfinance as yf
except ImportError:
    print("Installing yfinance...")
    os.system(f"{sys.executable} -m pip install yfinance --quiet")
    import yfinance as yf


# RAW(yfinance): Yahoo's unofficial `.info` endpoint is known to occasionally
# return a transiently incomplete payload — confirmed live on a real ticker:
# freeCashflow came back non-positive/None on one call and a stable positive
# value on five back-to-back calls right after, with every other field
# identical. That one flaky field flowed straight into fcf_positive and the
# composite score with no way to tell it apart from a real negative FCF.
# This retries the whole .info call once if freeCashflow looks suspicious
# (missing/non-positive) while operatingCashflow — which should move with it
# — is present and positive. Adds at most one extra call, only when triggered.
def _fetch_info(ticker: str) -> dict | None:
    info = yf.Ticker(ticker).info
    if not info or len(info) < 5:
        return info

    fcf_yahoo = _safe(info, "freeCashflow")
    op_cf     = _safe(info, "operatingCashflow")
    suspicious = (fcf_yahoo is None or fcf_yahoo <= 0) and op_cf is not None and op_cf > 0
    if suspicious:
        log.debug(f"{ticker}: freeCashflow looks suspicious ({fcf_yahoo}) vs "
                  f"positive operatingCashflow ({op_cf}) — retrying .info once")
        time.sleep(1.0)
        retry_info = yf.Ticker(ticker).info
        retry_fcf  = _safe(retry_info, "freeCashflow") if retry_info else None
        if retry_info and retry_fcf is not None and retry_fcf > 0:
            info = retry_info

    return info


# RAW(yfinance): .info has no interest expense, so coverage needs the annual
# income statement -- a second call per ticker (cached with the rest of the
# record for FUNDAMENTAL_MAX_AGE_DAYS). EBIT is always the latest fiscal year;
# interest expense/income come from the latest year that reports interest
# expense, up to INTEREST_LOOKBACK_YEARS back (AAPL stopped disclosing it in
# FY2024). Any failure returns Nones: coverage then simply isn't scored, the
# ticker isn't dropped.
def _fetch_interest(ticker: str) -> dict:
    empty = {"ebit": None, "interest_expense": None, "interest_income": None,
             "interest_fy": None}
    try:
        inc = yf.Ticker(ticker).income_stmt
        if inc is None or inc.empty:
            return empty
        def row(name, col):
            if name not in inc.index:
                return None
            v = inc.at[name, col]
            return None if v is None or v != v else float(v)   # NaN -> None
        out = dict(empty, ebit=row("EBIT", inc.columns[0]))   # most recent fiscal year
        for col in inc.columns[:INTEREST_LOOKBACK_YEARS + 1]:
            ie = row("Interest Expense", col)
            if ie is not None:
                out.update(interest_expense=ie,
                           interest_income=row("Interest Income", col),
                           interest_fy=str(col.date()) if hasattr(col, "date") else str(col))
                break
        return out
    except Exception as e:
        log.debug(f"{ticker}: income_stmt failed ({e})")
        return empty

# ── Config ───────────────────────────────────────────────────────────────────
from config import MARKET_DATA_PATH, FUNDAMENTAL_PATH, FUNDAMENTAL_MAX_AGE_DAYS, FUNDAMENTAL_MAX_NEW_PER_RUN
from config import FUNDAMENTAL_HISTORY_DIR
from common_utils import save_daily_copy
from config import (SECTOR_DE_MEDIAN, DE_FALLBACK_MEDIAN, DE_NO_SCORE_SECTORS,
                    COVERAGE_HEDGE, COVERAGE_COMFORT, COVERAGE_SPECULATIVE, DEBT_FREE_DE,
                    INTEREST_LOOKBACK_YEARS, NET_INTEREST_OFFSET_PCT, NET_LENDER_COVERAGE)

REQUEST_PAUSE = 0.3   # seconds between yfinance .info calls

# ── Scoring weights ───────────────────────────────────────────────────────────
# Each dimension scored 0–10, combined into 0–100 total.
# Value 33% | Quality 34% | Growth 33%


# Helper — dict lookup that also treats NaN as a missing value.
def _safe(d, key, default=None):
    v = d.get(key, default)
    if v is None or (isinstance(v, float) and (v != v)):  # NaN check
        return default
    return v


# RAW(yfinance): primitive fields pulled straight from `.info` — no derived
# ratios here, just the numbers Yahoo reports about the business itself.
# Equity is derived (bookValue × sharesOutstanding) when yfinance doesn't
# expose totalStockholderEquity directly; enterpriseValue is derived the same
# way (marketCap + debt − cash) if missing, so a gap in one field doesn't
# silently drop every ratio built on top of it.
# Currency fix (2026-12-15): Yahoo quotes London prices in pence ("GBp")
# while trailingEps/forwardEps/bookValue come in the MAJOR unit (pounds).
# price/EPS therefore mixed pence with pounds: UK P/E came out ~100x too high
# (median 1,686), value_score ~1.0 and 76% of UK names rated Overvalued.
# _to_major() divides the minor unit out before any per-share ratio.
# No FX step on purpose: checked live, Yahoo's EPS/book are already in the
# trading currency even when financialCurrency differs (DGE.L, TEN.MI, and
# ADRs like PDD/TSM: price/EPS matches marketCap/netIncome only WITHOUT FX).
# Yahoo's ADR book values / EBITDA are themselves inconsistent (TSM P/B 62,
# SAP EV/EBITDA 259) -- known, not fixed here. marketCap/enterpriseValue are
# already in the major unit (DGE.L: 19.665 GBP x 2.22bn shares = 43.7bn).
_MINOR_UNITS = {"GBp": 100.0, "GBX": 100.0, "ZAc": 100.0, "ILA": 100.0}


def _to_major(amount, currency):
    """Trading-currency amount in its major unit (pence -> pounds)."""
    if amount is None:
        return None
    return amount / _MINOR_UNITS.get(currency, 1.0)


def _raw(info: dict) -> dict:
    price       = _safe(info, "currentPrice") or _safe(info, "regularMarketPrice")
    currency    = _safe(info, "currency")
    market_cap  = _safe(info, "marketCap")
    total_debt  = _safe(info, "totalDebt")
    total_cash  = _safe(info, "totalCash")
    book_value  = _safe(info, "bookValue")
    shares      = _safe(info, "sharesOutstanding")

    equity = _safe(info, "totalStockholderEquity")
    if equity is None and book_value is not None and shares is not None:
        equity = book_value * shares

    enterprise_value = _safe(info, "enterpriseValue")
    if enterprise_value is None and market_cap is not None and total_debt is not None and total_cash is not None:
        enterprise_value = market_cap + total_debt - total_cash

    return {
        "price":                price,
        "currency":             currency,
        "financial_currency":   _safe(info, "financialCurrency"),
        # price in the major unit (pence -> pounds), for the per-share ratios
        "price_major":          _to_major(price, currency),
        "trailing_eps":         _safe(info, "trailingEps"),
        "forward_eps":          _safe(info, "forwardEps"),
        "book_value":           book_value,
        "shares_outstanding":   shares,
        "market_cap":           market_cap,
        "total_debt":           total_debt,
        "total_cash":           total_cash,
        "ebitda":               _safe(info, "ebitda"),
        "enterprise_value":     enterprise_value,
        "total_revenue":        _safe(info, "totalRevenue"),
        "net_income":           _safe(info, "netIncomeToCommon"),
        "operating_cashflow":   _safe(info, "operatingCashflow"),
        "capital_expenditures": _safe(info, "capitalExpenditures"),
        "equity":               equity,
        # Not rebuildable from a single .info call (see header note) — kept as
        # Yahoo's own pre-computed growth figures for now.
        "revenue_growth_yahoo":  _safe(info, "revenueGrowth"),
        "earnings_growth_yahoo": _safe(info, "earningsGrowth"),
        # FALLBACK — confirmed via live test that yfinance's .info frequently
        # omits capitalExpenditures even when operatingCashflow is present, so
        # operating_cashflow - capex silently goes to None more often than
        # expected. Yahoo's own pre-computed freeCashflow is kept as a backup
        # so the FCF signal isn't lost when capex is missing.
        "free_cashflow_yahoo": _safe(info, "freeCashflow"),
        "sector":   _safe(info, "sector", "Unknown"),
        "industry": _safe(info, "industry", "Unknown"),
    }


# REVIEW(scoring): every ratio here is OUR math on the raw primitives from
# _raw(), not Yahoo's pre-baked number — same formulas as before (PE =
# price/EPS, EV/EBITDA, ROE = net income/equity, etc.), just built ourselves
# so the exact inputs are visible and testable. Missing/zero inputs return
# None rather than guessing. PEG is the one exception that stays partly
# black-box: a "real" PEG needs an analyst growth estimate, not a company
# financial, so it's approximated here from Yahoo's own earnings growth.
def compute_ratios(raw: dict) -> dict:
    # price in the major unit (pence -> pounds, see the currency fix note
    # above _raw); falls back to the raw price for older callers.
    price = raw.get("price_major") or raw["price"]
    eps, fwd_eps = raw["trailing_eps"], raw["forward_eps"]
    ev = raw["enterprise_value"]

    pe     = round(price / eps, 2)      if price and eps and eps != 0 else None
    fwd_pe = round(price / fwd_eps, 2)  if price and fwd_eps and fwd_eps != 0 else None
    pb     = round(price / raw["book_value"], 2) \
             if price and raw["book_value"] and raw["book_value"] > 0 else None

    ev_ebitda = round(ev / raw["ebitda"], 2) \
                if ev and raw["ebitda"] and raw["ebitda"] > 0 else None

    roe = round(raw["net_income"] / raw["equity"], 4) \
          if raw["net_income"] is not None and raw["equity"] and raw["equity"] > 0 else None

    margin = round(raw["net_income"] / raw["total_revenue"], 4) \
             if raw["net_income"] is not None and raw["total_revenue"] else None

    de = round(raw["total_debt"] / raw["equity"], 4) \
         if raw["total_debt"] is not None and raw["equity"] and raw["equity"] > 0 else None

    # RAW(yfinance): capitalExpenditures is unreliable in .info — confirmed via
    # a live AAPL pull where operating_cashflow was present but capex came back
    # null. Rather than build FCF ourselves and silently lose the signal
    # whenever capex is missing, take Yahoo's own freeCashflow directly.
    # operating_cashflow/capital_expenditures are still kept in _raw()/the
    # output "raw" block for transparency, just not used in this calculation.
    fcf = raw["free_cashflow_yahoo"]

    growth_for_peg = raw["earnings_growth_yahoo"]
    peg = round(pe / (growth_for_peg * 100), 2) \
          if pe and pe > 0 and growth_for_peg and growth_for_peg > 0 else None

    # Interest coverage = EBIT / |interest expense|. Yahoo's sign convention
    # for interest expense varies, hence abs(). None if either is missing or
    # interest is zero (debt-free handling is in score_quality).
    # When interest income offsets > NET_INTEREST_OFFSET_PCT of the gross
    # figure, the gross line is mostly IFRS finance-cost noise (FX/derivatives)
    # and NET interest is used. Net lenders (income >= expense) with positive
    # EBIT get NET_LENDER_COVERAGE -- no interest burden at all. Netting only
    # applies when EBIT > 0: a loss-maker's interest income comes from a cash
    # pile it is burning (RIVN), so it keeps gross coverage and the Ponzi flag.
    ebit, ie = raw.get("ebit"), raw.get("interest_expense")
    ii = abs(raw.get("interest_income") or 0)
    coverage = None
    if ebit is not None and ie:
        cost = abs(ie)
        if ebit > 0 and ii > NET_INTEREST_OFFSET_PCT * cost:
            cost -= ii
            if cost <= 0:
                cost, coverage = None, NET_LENDER_COVERAGE
        if cost:
            coverage = round(ebit / cost, 2)

    return {
        "pe": pe, "forward_pe": fwd_pe, "pb": pb, "ev_ebitda": ev_ebitda,
        "roe": roe, "profit_margin": margin, "debt_equity": de,
        "fcf": fcf, "peg": peg, "interest_coverage": coverage,
    }


# REVIEW(scoring): value/cheapness 0–10. Points: P/E up to +3 (bands 18/25/34,
# negative P/E −1), P/B up to +3 (bands 0.75/1.5/3.0), EV/EBITDA up to +2
# (bands 8/15), PEG up to +2 (bands 1.0/1.5). Max raw = 10. Bands unchanged
# from before — still hand-picked and sector-blind, applied to every sector
# alike (a bank and a SaaS company get the same bands). Only the SOURCE of
# pe/pb/ev_ebitda/peg changed (see compute_ratios), not the thresholds.
def score_value(ratios: dict) -> float:
    """Score cheapness: P/E, P/B, EV/EBITDA, PEG. Returns 0-10."""
    score = 0.0

    pe = ratios["pe"]
    if pe is not None:
        if pe < 0:
            score -= 1
        elif pe < 18:
            score += 3
        elif pe < 25:
            score += 2
        elif pe < 34:
            score += 1

    pb = ratios["pb"]
    if pb is not None and pb > 0:
        if pb < 0.75:
            score += 2.5
        elif pb < 1.5:
            score += 1.5
        elif pb < 3.0:
            score += 0.5

    ev_ebitda = ratios["ev_ebitda"]
    if ev_ebitda is not None and ev_ebitda > 0:
        if ev_ebitda < 8:
            score += 2
        elif ev_ebitda < 15:
            score += 1

    peg = ratios["peg"]
    if peg is not None and peg > 0:
        if peg < 1.0:
            score += 2
        elif peg < 1.5:
            score += 1

    return round(min(max(score, 0), 10), 2)


# NOTE: debt/equity here is a plain ratio (total debt / equity), not a
# percentage — no /100 conversion needed since we compute it ourselves now
# instead of reading yfinance's debtToEquity (which comes back as a percent).
# Leverage block, 2.5 pts max (same as the old D/E-only block, so the 0-10
# scale is unchanged): D/E relative to its SECTOR median up to 1.0, interest
# coverage up to 1.5. Both skipped for DE_NO_SCORE_SECTORS (Financial Services).
def _de_points(de, sector: str) -> float:
    if de is None or sector in DE_NO_SCORE_SECTORS:
        return 0.0
    rel = de / SECTOR_DE_MEDIAN.get(sector, DE_FALLBACK_MEDIAN)   # 1.0 = in line with sector
    if rel < 0.5:
        return 1.0
    elif rel < 1.0:
        return 0.6
    elif rel < 2.0:
        return 0.2
    return -0.5                       # more than double the sector's typical leverage


def _coverage_points(cov, de, sector: str) -> float:
    if sector in DE_NO_SCORE_SECTORS:
        return 0.0
    if cov is None:
        # no interest line: full marks only if the balance sheet confirms it
        return 1.5 if de is not None and de < DEBT_FREE_DE else 0.0
    if cov > COVERAGE_HEDGE:
        return 1.5                    # hedge finance
    elif cov > COVERAGE_COMFORT:
        return 1.0
    elif cov > COVERAGE_SPECULATIVE:
        return 0.3                    # speculative
    elif cov < 1:
        return -1.5                   # Ponzi: EBIT doesn't cover interest
    return 0.0


def score_quality(ratios: dict, sector: str = "Unknown") -> float:
    """Score business quality: ROE, margins, leverage, FCF. Returns 0-10."""
    score = 0.0

    roe = ratios["roe"]
    if roe is not None:
        if roe > 0.3:
            score += 3
        elif roe > 0.15:
            score += 2
        elif roe > 0.075:
            score += 1

    margin = ratios["profit_margin"]
    if margin is not None:
        if margin > 0.25:
            score += 3
        elif margin > 0.125:
            score += 2
        elif margin > 0.075:
            score += 1

    de_ratio = ratios["debt_equity"]
    score += _de_points(de_ratio, sector)
    score += _coverage_points(ratios.get("interest_coverage"), de_ratio, sector)

    fcf = ratios["fcf"]
    if fcf is not None:
        if fcf > 0:
            score += 2
        else:
            score -= 0.5

    return round(min(max(score, 0), 10), 2)


# REVIEW(scoring): growth 0–10. Points: revenue growth up to +3 (bands
# 40%/20%/15%/5%), earnings growth up to +3 (bands 15%/10%/5%), forward P/E
# below trailing +2 (if >10% lower) or +1 (any lower) — a proxy for "earnings
# expected to improve". revenue_growth/earnings_growth still come straight
# from Yahoo (raw["..._yahoo"]) — see header note on why these two can't be
# rebuilt from a single .info call. forward_pe/pe now use OUR computed values.
def score_growth(raw: dict, ratios: dict) -> float:
    """Score momentum: revenue growth, earnings growth, forward vs trailing PE. Returns 0-10."""
    score = 0.0

    rev_growth = raw["revenue_growth_yahoo"]
    if rev_growth is not None:
        if rev_growth > 0.40:
            score += 3
        elif rev_growth > 0.20:
            score += 2
        elif rev_growth > 0.15:
            score += 1
        elif rev_growth > 0.05:
            score += 0.2

    earn_growth = raw["earnings_growth_yahoo"]
    if earn_growth is not None:
        if earn_growth > 0.15:
            score += 3
        elif earn_growth > 0.1:
            score += 2
        elif earn_growth > 0.05:
            score += 1

    # Improving earnings: forward P/E lower than trailing P/E
    fwd_pe, tr_pe = ratios["forward_pe"], ratios["pe"]
    if fwd_pe and tr_pe and fwd_pe > 0 and tr_pe > 0:
        if fwd_pe < tr_pe * 0.90:
            score += 2
        elif fwd_pe < tr_pe:
            score += 1

    return round(min(max(score, 0), 10), 2)


# REVIEW(scoring): maps the 0–100 composite to a label — ≥62 "Undervalued",
# 40–61 "Fair", <40 "Overvalued". The 62/40 cutoffs are arbitrary; review whether
# they produce a sensible distribution across a real run.
def fundamental_rating(total_score):
    if total_score >= 62:
        return "Undervalued"
    if total_score >= 40:
        return "Fair"
    return "Overvalued"


# REVIEW(scoring): pulls yfinance .info for one ticker, extracts raw
# primitives (_raw), calculates every ratio ourselves (compute_ratios), then
# combines the three sub-scores into the 0–100 composite: value×3.3 +
# quality×3.4 + growth×3.3 (33/34/33 weighting). Also note the blanket
# `except: return None` — it hides whether a failure was a fetch error or a
# scoring bug (known issue, unchanged).
def fetch_fundamentals(ticker):
    """Returns a dict of scored fundamental data for one ticker."""
    try:
        info = _fetch_info(ticker)
        if not info or len(info) < 5:
            return None

        raw    = _raw(info)
        raw.update(_fetch_interest(ticker))
        time.sleep(REQUEST_PAUSE)
        ratios = compute_ratios(raw)

        value   = score_value(ratios)
        quality = score_quality(ratios, raw["sector"])
        growth  = score_growth(raw, ratios)
        log.debug(f"{ticker}: value={value} quality={quality} growth={growth}")

        # Weighted composite: value 33%, quality 34%, growth 33%
        total = round((value * 3.3) + (quality * 3.4) + (growth * 3.3), 1)  # max = 100

        return {
            "ticker":          ticker,
            "f_score":         total,
            "value_score":     value,
            "quality_score":   quality,
            "growth_score":    growth,
            "rating":          fundamental_rating(total),
            # Ratios — now calculated by us from raw primitives, not read pre-made
            "pe":              ratios["pe"],
            "fwd_pe":          ratios["forward_pe"],
            "pb":              ratios["pb"],
            "ev_ebitda":       ratios["ev_ebitda"],
            "peg":             ratios["peg"],
            "roe":             round(ratios["roe"] * 100, 1) if ratios["roe"] is not None else None,
            "profit_margin":   round(ratios["profit_margin"] * 100, 1) if ratios["profit_margin"] is not None else None,
            "debt_equity":     ratios["debt_equity"],
            "interest_coverage": ratios["interest_coverage"],
            # Still Yahoo's own pre-computed growth figures — see header note
            "revenue_growth":  round((raw["revenue_growth_yahoo"] or 0) * 100, 1),
            "earnings_growth": round((raw["earnings_growth_yahoo"] or 0) * 100, 1),
            # None means "unknown", not "negative" — don't collapse a missing
            # FCF into a misleading False (this is what caused fcf_positive to
            # read false on a live AAPL pull where the underlying fcf was None).
            "fcf_positive":    (ratios["fcf"] > 0) if ratios["fcf"] is not None else None,
            "market_cap":      raw["market_cap"],
            "sector":          raw["sector"],
            "industry":        raw["industry"],
            # Raw primitives kept for transparency/debugging — lets you check
            # exactly which input produced a given ratio without re-fetching.
            "raw": {
                "price": raw["price"], "trailing_eps": raw["trailing_eps"],
                "forward_eps": raw["forward_eps"], "book_value": raw["book_value"],
                "shares_outstanding": raw["shares_outstanding"],
                "total_debt": raw["total_debt"], "total_cash": raw["total_cash"],
                "ebitda": raw["ebitda"], "enterprise_value": raw["enterprise_value"],
                "total_revenue": raw["total_revenue"], "net_income": raw["net_income"],
                "operating_cashflow": raw["operating_cashflow"],
                "capital_expenditures": raw["capital_expenditures"],
                "equity": raw["equity"],
                "ebit": raw.get("ebit"), "interest_expense": raw.get("interest_expense"),
                "interest_income": raw.get("interest_income"), "interest_fy": raw.get("interest_fy"),
                # Was missing before — this is the field that actually drives
                # fcf/fcf_positive. Kept here so a run-to-run score jump is
                # visible without patching in debug code.
                "free_cashflow_yahoo": raw["free_cashflow_yahoo"],
                # Currency fix 2026-12-15: what the per-share ratios actually used
                "currency": raw["currency"], "financial_currency": raw["financial_currency"],
                "price_major": raw["price_major"],
            },
        }
    except Exception:
        return None


# ── Main ─────────────────────────────────────────────────────────────────────

# Orchestration: loads market_data.json, scores every ticker whose conviction is
# in CONVICTION_FILTER (High/Medium), writes data/fundamental_data.json sorted by f_score.
def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s  %(message)s",
        datefmt="%H:%M:%S",)
    log.info("run started")

    if not os.path.exists(MARKET_DATA_PATH):
        log.error(f"{MARKET_DATA_PATH} not found — run pipeline/fetch_data.py first")
        sys.exit(1)

    with open(MARKET_DATA_PATH) as f:
        market_data = json.load(f)

    # Full valid universe, not just High/Medium conviction -- conviction is a
    # TECHNICAL read and says nothing about fundamental merit. A ticker still
    # basing (no clean breakout/pullback yet) deserves a fundamental score
    # too, or strong fundamentals on it stay invisible to the ranker forever.
    all_tickers = [s["ticker"] for s in market_data["signals"]]
    log.info(f"{len(all_tickers)} tickers in the valid universe")

    # -- Cache: reuse any still-fresh score, only re-fetch stale/missing ones --
    # Fundamentals don't change daily, so re-fetching everyone every run is
    # both wasteful and the thing that made CONVICTION_FILTER tempting in the
    # first place. This reuses data/fundamental_data.json from the previous
    # run for anything scored within FUNDAMENTAL_MAX_AGE_DAYS, and caps fresh
    # fetches per run at FUNDAMENTAL_MAX_NEW_PER_RUN so the first run against
    # the full universe ramps up instead of bursting every ticker at once.
    previous: dict = {}
    if os.path.exists(FUNDAMENTAL_PATH):
        try:
            with open(FUNDAMENTAL_PATH) as f:
                previous = (json.load(f).get("fundamentals") or {})
        except Exception:
            log.warning("could not read previous fundamental_data.json -- treating cache as empty")

    now = datetime.now()
    reused: dict = {}
    never_scored: list = []
    stale: list = []
    for ticker in all_tickers:
        prev = previous.get(ticker)
        scored_at = prev.get("scored_at") if prev else None
        age_days = None
        if scored_at:
            try:
                age_days = (now - datetime.fromisoformat(scored_at)).days
            except Exception:
                age_days = None

        if prev and age_days is not None and age_days < FUNDAMENTAL_MAX_AGE_DAYS:
            reused[ticker] = prev
        elif prev:
            stale.append((age_days if age_days is not None else 9999, ticker))
        else:
            never_scored.append(ticker)

    # Priority: never-scored tickers first, then oldest-cached first.
    stale.sort(key=lambda x: -x[0])
    stale_tickers      = [t for _, t in stale]
    candidates_ordered = never_scored + stale_tickers
    to_fetch           = candidates_ordered[:FUNDAMENTAL_MAX_NEW_PER_RUN]
    deferred_candidates = candidates_ordered[FUNDAMENTAL_MAX_NEW_PER_RUN:]

    # A deferred ticker that already has a (stale) cached score keeps showing
    # that stale score this run instead of vanishing from the output -- a few
    # days old still beats the old behaviour, where every Low-conviction
    # ticker had NO fundamental score, ever, by design. Only a deferred
    # NEVER-scored ticker has nothing to carry and is genuinely absent this
    # run (falls back to watchlist_ranker's neutral default, same as today).
    deferred_stale_set = set(deferred_candidates) & set(stale_tickers)
    carried_stale       = {t: previous[t] for t in deferred_stale_set}
    deferred_no_data    = [t for t in deferred_candidates if t not in deferred_stale_set]

    log.info(f"{len(reused)} reused from cache (< {FUNDAMENTAL_MAX_AGE_DAYS}d old), "
             f"{len(to_fetch)} to fetch this run, {len(carried_stale)} deferred-but-carried "
             f"(stale score kept), {len(deferred_no_data)} deferred with no data yet")

    results  = dict(reused)
    results.update(carried_stale)
    errors   = []
    total    = len(to_fetch)

    for i, ticker in enumerate(to_fetch, 1):
        data = fetch_fundamentals(ticker)
        if data:
            data["scored_at"] = now.isoformat()
            results[ticker] = data
            log.debug(f"[{i}/{total}] {ticker} f_score={data['f_score']} {data['rating']}")
        else:
            errors.append(ticker)
            log.warning(f"[{i}/{total}] {ticker}: no data")
        time.sleep(REQUEST_PAUSE)

    # Sort by f_score descending
    sorted_results = dict(
        sorted(results.items(), key=lambda x: x[1]["f_score"], reverse=True)
    )
    
    # validation of the schema of the fundamental ticker data
    validated_tickers = dict()
    erroneous_tickers = dict()
    for ticker, data in sorted_results.items():
        try:
            FundamentalRecord.model_validate(data)   # checkpoint: raises if data is bad
            validated_tickers[ticker] = data          # passed → keep the JSON-ready dict
        except ValidationError as e:
            erroneous_tickers[ticker] = str(e)
            log.error(f"Validation error for {ticker}: {e}")

    undervalued = [t for t, d in validated_tickers.items() if d["rating"] == "Undervalued"]
    fair        = [t for t, d in validated_tickers.items() if d["rating"] == "Fair"]
    overvalued  = [t for t, d in validated_tickers.items() if d["rating"] == "Overvalued"]
    
 


    
    

    output = {
        "summary": {
            "generated_at":  datetime.now().isoformat(),
            "total_scored":  len(results),
            "reused_from_cache": len(reused),
            "fetched_this_run":  len(to_fetch),
            "deferred_stale_carried": len(carried_stale),
            "deferred_no_data_yet":   len(deferred_no_data),
            "total_errors":  len(errors),
            "schema_rejected": len(erroneous_tickers),
            "undervalued":   len(undervalued),
            "fair":          len(fair),
            "overvalued":    len(overvalued),
            "scoring": {
                "value_weight":   "33%",
                "quality_weight": "34%",
                "growth_weight":  "33%",
                "undervalued_threshold": "≥ 62",
                "fair_threshold":        "40–61",
                "overvalued_threshold":  "< 40",
            },
        },
        "fundamentals": validated_tickers,
        "validation_errors": erroneous_tickers,
    }

    os.makedirs("./data", exist_ok=True)
    with open(FUNDAMENTAL_PATH, "w") as f:
        json.dump(output, f, indent=2)
    # dated copy, never overwritten: data/fundamental_data_history/fundamental_data_<date>.json
    save_daily_copy(FUNDAMENTAL_PATH, FUNDAMENTAL_HISTORY_DIR)

    log.info(f"run finished: scored={len(results)} errors={len(errors)} | "
             f"undervalued={len(undervalued)} fair={len(fair)} overvalued={len(overvalued)} | "
             f"saved to {FUNDAMENTAL_PATH}")

    # ── Report (for the human reader — stays print, not telemetry) ──────────
    print(f"\n{OPINION_PREFIX}\n")
    print(f"\nTop Undervalued with high f_score:")
    print(f"{'─'*60}")
    for ticker in list(undervalued)[:10]:
        d = validated_tickers[ticker]
        print(f"  {ticker:<10} f={d['f_score']:>5.1f}  "
              f"V={d['value_score']} Q={d['quality_score']} G={d['growth_score']}  "
              f"{d['sector']}")
    print(f"\nNow run /scan in Claude Code to see fundamentals alongside technicals.")
    print(f"\n{DISCLAIMER_SUFFIX}\n")


if __name__ == "__main__":
    main()
