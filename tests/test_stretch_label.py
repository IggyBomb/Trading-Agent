"""Unit tests for scan/stretch_label.py (the run-up label used by the scan logger,
the picks report, the final analyst and Test 3)."""
import pandas as pd

from stretch_label import SECTOR_ETF, extended_flag, stretch_type


def test_stretch_type_labels():
    assert stretch_type(2.0, 1.0) == "CALM"
    assert stretch_type(9.0, 1.0) == "STOCK"
    assert stretch_type(2.0, 5.0) == "SECTOR"
    assert stretch_type(9.0, 5.0) == "BOTH"
    assert stretch_type(None, None) == "CALM"
    assert stretch_type(8.0, 4.0) == "CALM"            # thresholds are strict (> 8 / > 4)


def _px(closes, start="2026-10-01"):
    idx = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"Close": pd.Series(closes, index=idx, dtype=float)})


def test_extended_flag_uses_closes_before_the_scan_date():
    # 30 sessions; the scan is on session 26, so the label uses sessions 5..25 (21 closes)
    stock = [100.0] * 5 + [100.0 + i for i in range(21)] + [200.0] * 4   # +20% over 20 sessions
    sector = [50.0] * 5 + [50.0 + 0.15 * i for i in range(21)] + [50.0] * 4   # +6%
    spx = [4000.0] * 30                                                    # flat
    px = {"AAA": _px(stock), SECTOR_ETF["Industrials"]: _px(sector), "^GSPC": _px(spx)}
    scan_date = px["AAA"].index[26].strftime("%Y-%m-%d")
    own20, rs, ext = extended_flag(px, "AAA", "Industrials", scan_date)
    assert (own20, rs, ext) == (20.0, 6.0, 1)           # the 200.0 jump on/after the scan is ignored
    assert stretch_type(own20, rs) == "BOTH"


def test_extended_flag_short_history_or_unknown_sector():
    px = {"AAA": _px([100.0] * 10), "^GSPC": _px([4000.0] * 30)}
    assert extended_flag(px, "AAA", "Industrials", "2026-12-31") == (None, None, 0)
    px = {"AAA": _px([100.0] * 30), "^GSPC": _px([4000.0] * 30)}
    assert extended_flag(px, "AAA", "Not a sector", "2026-12-31") == (0.0, None, 0)
