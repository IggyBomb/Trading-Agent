"""Unit tests for "tests/running tests/pullback trigger/pullback_trigger_test.py" (Test 6, 2026-12-15).
Offline: synthetic bars and temporary databases, no Yahoo calls."""
import importlib.util
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
_path = ROOT / "tests" / "running tests" / "pullback trigger" / "pullback_trigger_test.py"
_spec = importlib.util.spec_from_file_location("pullback_trigger_test", _path)
ptt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ptt)


def test_parse_pullback_levels():
    assert ptt.parse_pullback("x; trigger: pullback holding $83.97") == 83.97
    assert ptt.parse_pullback("trigger: pullback holding MA20 $403.49 (EUR 374.04)") == 403.49
    assert ptt.parse_pullback("trigger: pullback holding MA200 EUR 92.24") == 92.24
    assert ptt.parse_pullback("trigger: pullback holding 2,920p (EUR 33.5)") == 2920.0
    assert ptt.parse_pullback("trigger: pullback holding 2,920p") == 2920.0
    assert ptt.parse_pullback("trigger: close above $30.00") is None
    assert ptt.parse_pullback("no trigger here") is None
    assert ptt.parse_pullback(None) is None


def _bars(rows, start="2026-12-01"):
    idx = pd.bdate_range(start, periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


def test_first_touch_fills_at_level_or_open():
    win = _bars([(105, 106, 101, 104), (103, 104, 99.5, 101), (98, 99, 97, 98)])
    d, fill = ptt.first_touch(win, 100.0)
    assert d == win.index[1] and fill == 100.0            # low reached 100 -> limit fill at 100
    d, fill = ptt.first_touch(win, 98.5)
    assert d == win.index[2] and fill == 98.0             # opened below the level -> filled at the open
    assert ptt.first_touch(win, 90.0) == (None, None)


def test_first_hold_needs_close_at_or_above():
    win = _bars([(103, 104, 99, 99.5), (100, 102, 99.8, 101)])
    d, close = ptt.first_hold(win, 100.0)
    assert d == win.index[1] and close == 101               # day 1 closed below, day 2 held


def _tracker(path):
    rows = [
        # scan_date, ticker, verdict, reason, entry, group
        ("2026-12-01", "AAA", "WAIT", "trigger: pullback holding $100.00", 102.0, None),
        ("2026-12-05", "AAA", "WAIT", "trigger: pullback holding $101.00", 103.0, None),   # same live event
        ("2026-12-20", "AAA", "WAIT", "trigger: pullback holding $99.00", 101.0, None),    # new event
        ("2026-12-01", "BBB", "WAIT", "trigger: close above $50.00", 48.0, None),          # breakout: no
        ("2026-12-01", "CCC", "WAIT", "trigger: pullback holding $10.00", 50.0, None),     # mis-read: no
        ("2026-12-01", "DDD", "WAIT", "trigger: pullback holding $20.00", 21.0, "BUBBLE_RESCUED"),
        ("2026-12-03", "AAA", "BUY", "", 100.5, None),
    ]
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE scan_tracking_bubble_watch (scan_date TEXT, ticker TEXT, final_verdict TEXT,"
                  " final_verdict_reason TEXT, entry REAL, selection_group TEXT, gain_pct REAL,"
                  " sp500_gain_pct REAL, outcome TEXT)")
        c.executemany("INSERT INTO scan_tracking_bubble_watch VALUES (?,?,?,?,?,?,NULL,NULL,NULL)", rows)


def test_load_events_dedupes_and_filters(tmp_path):
    db = tmp_path / "t.db"
    _tracker(db)
    events, buys = ptt.load_events(db)
    assert [(e["scan_date"], e["ticker"]) for e in events] == [("2026-12-01", "AAA"), ("2026-12-20", "AAA")]
    assert events[0]["window_end"] == "2026-12-15"
    assert len(buys) == 1


def test_verdict_rules():
    n = ptt.MIN_EVENTS
    t = pd.DataFrame({"scan_date": [f"2027-01-{i + 1:02d}" for i in range(n)], "period": "TEST",
                      "stretch_label": "CALM", "closed": 1, "T_pct": 2.0, "real_pct": 0.0})
    ok, reasons = ptt.verdict(t)
    assert ok is True
    bad = t.copy()
    bad.loc[n // 2:, "T_pct"] = -1.0          # edge only in the first half
    assert ptt.verdict(bad)[0] is False
    assert ptt.verdict(t.head(5))[0] is None
