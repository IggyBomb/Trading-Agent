#!/usr/bin/env python3
"""
stretch_label.py -- the run-up ("stretch") risk label.

How far the stock and its sector had already run before the scan:

  STOCK   the stock is up more than EXT_OWN20 % over the last 20 sessions
  SECTOR  its US sector ETF beat the S&P 500 by more than EXT_SECTOR_RS points over the same 20 sessions
  BOTH    both
  CALM    neither

Measured on closes strictly BEFORE the scan date (no look-ahead). EU names use the US SPDR
sector ETF too, so every label is on the same scale.

A label only (user decision 2026-12-04): it never changes a verdict or a size.

Used by scan/scan_logger.py (stretch_* columns of the tracker), picks_report/picks_facts.py,
"tests/running tests/early entry on wait/ab_early_entry_wait.py" (Test 3) and the final analyst
(.trading/agents/final-analyst.md).

Moved here unchanged on 2026-12-08 from ab_tests/ab_exit_giveback.py (Test 1, closed and
removed that day). The thresholds are the 2026-11-13 / 2026-11-17 ones; changing them would
make new labels disagree with every label already stored.
"""

import pandas as pd

EXT_OWN20 = 8.0       # STOCK: stock up more than this % in 20 sessions
EXT_SECTOR_RS = 4.0   # SECTOR: sector ETF beat the S&P by more than this many points in 20 sessions

SECTOR_ETF = {
    "Technology": "XLK", "Energy": "XLE", "Financial Services": "XLF",
    "Healthcare": "XLV", "Consumer Defensive": "XLP", "Consumer Cyclical": "XLY",
    "Industrials": "XLI", "Utilities": "XLU", "Basic Materials": "XLB",
    "Real Estate": "XLRE", "Communication Services": "XLC",
}


def extended_flag(px, ticker, sector, scan_date):
    """(own_20d_pct, sector_rs20_pts, extended) from closes strictly before scan_date.

    px: {symbol: DataFrame with a "Close" column}; needs the ticker, "^GSPC" and the
    sector ETF. extended = 1 if the stock or its sector is past its threshold."""
    def before(t):
        s = px.get(t)
        if s is None:
            return None
        s = s["Close"].dropna()
        s = s[s.index < pd.Timestamp(scan_date)]
        return s if len(s) >= 21 else None

    own, spx = before(ticker), before("^GSPC")
    etf = SECTOR_ETF.get(sector or "")
    sec = before(etf) if etf else None
    own20 = (own.iloc[-1] / own.iloc[-21] - 1) * 100 if own is not None else None
    rs = None
    if sec is not None and spx is not None:
        rs = ((sec.iloc[-1] / sec.iloc[-21]) - (spx.iloc[-1] / spx.iloc[-21])) * 100
    ext = (own20 is not None and own20 > EXT_OWN20) or (rs is not None and rs > EXT_SECTOR_RS)
    r2 = lambda v: round(float(v), 2) if v is not None else None
    return r2(own20), r2(rs), int(ext)


def stretch_type(own20, sector_rs):
    """CALM / STOCK (stock ran) / SECTOR (sector hot) / BOTH -- the 2026-11-17 split."""
    s = own20 is not None and own20 > EXT_OWN20
    k = sector_rs is not None and sector_rs > EXT_SECTOR_RS
    return "BOTH" if s and k else "STOCK" if s else "SECTOR" if k else "CALM"
