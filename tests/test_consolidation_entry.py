"""Unit tests for "tests/running tests/consolidation entry/consolidation_entry_test.py" (Test 7, 2026-12-15).
Offline: synthetic bars and temporary databases, no Yahoo calls."""
import importlib.util
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
_path = ROOT / "tests" / "running tests" / "consolidation entry" / "consolidation_entry_test.py"
_spec = importlib.util.spec_from_file_location("consolidation_entry_test", _path)
cet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cet)


def _bars(closes, start="2026-11-02", high_pad=0.5):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c + high_pad, "Low": c - high_pad, "Close": c, "Volume": 1e6})


def test_verdict_kind():
    assert cet.verdict_kind("BUY — REDUCED (50%)") == "BUY"
    assert cet.verdict_kind("WAIT") == "WAIT"
    assert cet.verdict_kind("PASS") == "PASS"
    assert cet.verdict_kind(None) == "OTHER"


def test_range_top_uses_sessions_before_scan():
    df = _bars([10] * 19 + [12] + [20])            # 20 sessions before, then the scan day at 20
    scan = df.index[-1].strftime("%Y-%m-%d")
    assert cet.range_top(df, scan) == 12.5          # the scan day's own high is excluded
    assert cet.range_top(df.head(5), df.index[5].strftime("%Y-%m-%d") if len(df) > 5 else scan) is None


def test_first_close_above():
    win = _bars([10, 11, 12.6, 13])
    d, close = cet.first_close_above(win, 12.5)
    assert close == 12.6 and d == win.index[2]
    assert cet.first_close_above(win, 50) == (None, None)


def _tracker(path, rows):
    cols = ["scan_date", "ticker", "setup", "selection_group", "final_verdict", "entry", "stop", "target",
            "gain_pct", "sp500_gain_pct", "outcome", "stretch_label"]
    pd.DataFrame(rows, columns=cols).to_sql("scan_tracking_bubble_watch", sqlite3.connect(path), index=False)


def test_load_events_dedupe_and_filters(tmp_path):
    db = tmp_path / "t.db"
    _tracker(db, [
        ("2026-12-01", "AAA", "consolidation", None, "WAIT", 10, 9, 12, 1.0, 0.5, None, "CALM"),
        ("2026-12-03", "AAA", "consolidation", None, "WAIT", 10, 9, 12, 1.0, 0.5, None, "CALM"),   # inside window
        ("2026-12-20", "AAA", "consolidation", None, "PASS", 10, 9, 12, 1.0, 0.5, None, "CALM"),   # new event
        ("2026-12-01", "BBB", "breakout", None, "WAIT", 10, 9, 12, 1.0, 0.5, None, "CALM"),        # other setup
        ("2026-12-01", "CCC", "consolidation", "BUBBLE_RESCUED", "BUY", 10, 9, 12, 1.0, 0.5, None, "CALM"),
        ("2026-12-02", "AAA", "consolidation", None, "BUY — REDUCED (50%)", 10, 9, 12, 3.0, 0.5, "TARGET_HIT", "CALM"),
    ])
    events, buys = cet.load_events(db)
    assert [(e["ticker"], e["scan_date"]) for e in events] == [("AAA", "2026-12-01"), ("AAA", "2026-12-20")]
    assert events[0]["window_end"] == "2026-12-15"
    assert len(buys) == 2                                     # rescue BUYs are still real BUYs


def test_verdict_rule():
    def table(diffs, win=True):
        n = len(diffs)
        return pd.DataFrame({"period": "TEST", "stretch_label": "CALM", "closed": 1,
                             "scan_date": pd.bdate_range("2027-01-04", periods=n).strftime("%Y-%m-%d"),
                             "B_pct": [d if win else -abs(d) for d in diffs], "real_pct": 0.0})
    assert cet.verdict(table([2.0] * 10))[0] is None
    assert cet.verdict(table([2.0] * 30))[0] is True
    assert cet.verdict(table([2.0] * 15 + [-1.0] * 15))[0] is False      # second half negative
