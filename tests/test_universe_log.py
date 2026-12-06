"""Unit tests for universe_log/universe_log.py (whole-universe daily log, added 2026-12-06)."""
import os
import sys
from datetime import datetime

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "universe_log"))
import universe_log as ul  # noqa: E402


def bars(closes, start="2026-11-02", adj=None):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    a = pd.Series(adj if adj is not None else closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Adj Close": a})


def test_forward_returns_and_excess():
    stock = bars([100] + [100 + i for i in range(1, 25)])      # +1 per day
    spx = bars([1000] * 25)
    sec = bars([50] * 25)
    out = ul.outcome(stock, spx, sec, "2026-11-02", (None, None, 99.0))
    assert out["d0_date"] == "2026-11-02" and out["bars_after"] == 24
    assert out["ret_1d"] == 1.0 and out["ret_5d"] == 5.0 and out["ret_20d"] == 20.0
    assert out["spx_20d"] == 0.0 and out["ex_spx_20d"] == 20.0 and out["ex_sec_20d"] == 20.0
    assert out["day0_from_ref_pct"] == round((100 / 99 - 1) * 100, 3)
    assert out["complete"] == 1


def test_returns_use_adjusted_closes():
    stock = bars([100, 100, 100, 100, 100, 100], adj=[98, 100, 100, 100, 100, 100])
    out = ul.outcome(stock, None, None, "2026-11-02", (None, None, None))
    assert round(out["ret_1d"], 3) == round((100 / 98 - 1) * 100, 3)    # dividend counted
    assert out["complete"] == 0 and "ret_10d" not in out


def test_stop_or_target_first_touch():
    stock = bars([100, 101, 95, 120, 100])                      # day-2 low 94.05 <= stop 95
    out = ul.outcome(stock, None, None, "2026-11-02", (95.0, 110.0, 100.0))
    assert out["hit_20d"] == "STOP" and out["hit_day"] == 2
    up = bars([100, 105, 112])
    out = ul.outcome(up, None, None, "2026-11-02", (90.0, 110.0, 100.0))
    assert out["hit_20d"] == "TARGET" and out["hit_day"] == 2


def test_levels_ignored_when_price_not_between_them():
    stock = bars([100, 101, 102])
    out = ul.outcome(stock, None, None, "2026-11-02", (90.0, 95.0, 100.0))   # target below price
    assert "hit_20d" not in out


def test_holiday_snapshot_uses_last_close_before():
    stock = bars([100, 101, 102], start="2026-11-25")          # Wed, Thu, Fri
    stock = stock.drop(pd.Timestamp("2026-11-26"))             # Thanksgiving: no bar
    out = ul.outcome(stock, None, None, "2026-11-26", (None, None, None))
    assert out["d0_date"] == "2026-11-25" and out["ret_1d"] == 2.0


def test_today_bar_dropped_before_22h():
    df = bars([100, 101], start="2026-12-03")
    assert len(ul.completed(df, datetime(2026, 12, 4, 21, 0))) == 1
    assert len(ul.completed(df, datetime(2026, 12, 4, 22, 45))) == 2


def test_runup_label_and_macro_tag():
    assert ul.runup_label(9.0, 5.0) == "BOTH" and ul.runup_label(9.0, 1.0) == "STOCK"
    assert ul.runup_label(1.0, 5.0) == "SECTOR" and ul.runup_label(1.0, None) == "CALM"
    report = ("│  Macro Bias     : Tailwind — Healthcare, Staples, Utilities │\n"
              "│                   Headwind — Semis/AI hardware, Regional    │\n"
              "│                   banks, biotech                            │\n"
              "│                   Neutral — Software, Energy                │\n"
              "├────────────────────────────────────────────────────────────┤\n")
    parsed = ul.macro_sectors(report)
    assert ul.macro_tag("Healthcare", parsed) == "tailwind"
    assert ul.macro_tag("Technology", parsed) == "headwind"        # semis; "biotech" is not "tech"
    assert ul.macro_tag("Energy", parsed) == "neutral"             # Neutral text ignored
    assert ul.macro_tag("Energy", None) == "no report"
