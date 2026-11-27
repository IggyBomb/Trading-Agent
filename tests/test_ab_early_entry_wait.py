"""Unit tests for TEST 3 (ab_tests/ab_early_entry_wait.py) and the shared trigger-event finder."""
import sqlite3

import pandas as pd

import ab_breakout_confirmation as t2
from ab_early_entry_wait import arm_result
from ab_exit_giveback import stretch_type


def bars(closes, start="2026-11-02"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c,
                         "Volume": 1_000_000.0})


ROW = {"stop": 90.0, "target": 120.0, "strategy_type": "SWING"}


# ---------------------------------------------------------------- arm_result
def test_open_trade_is_marked_to_last_close():
    df = bars([100, 101, 103])
    out = arm_result("early", df, None, "2026-11-02", 100.0, ROW)
    assert out["early_entry"] == 100.0 and out["early_pct"] == 3.0
    assert "early_outcome" not in out                      # still open -> outcome stays NULL


def test_target_hit_closes_the_arm():
    df = bars([100, 105, 121])                            # high 121.6 >= target 120
    out = arm_result("wait", df, None, "2026-11-02", 100.0, ROW)
    assert out["wait_outcome"] == "TARGET_HIT" and out["wait_pct"] == 20.0 and out["wait_r"] == 2.0


def test_fill_outside_stop_target_is_invalid():
    df = bars([100, 101])
    out = arm_result("wait", df, None, "2026-11-02", 125.0, ROW)   # entry above the target
    assert out["wait_outcome"] == "INVALID" and "wait_pct" not in out


# ---------------------------------------------------------------- stretch labels
def test_stretch_type_labels():
    assert stretch_type(2.0, 1.0) == "CALM"
    assert stretch_type(9.0, 1.0) == "STOCK"
    assert stretch_type(2.0, 5.0) == "SECTOR"
    assert stretch_type(9.0, 5.0) == "BOTH"
    assert stretch_type(None, None) == "CALM"


# ---------------------------------------------------------------- shared event finder
def _db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(f"""CREATE TABLE {t2.SOURCE_TABLE} (scan_date TEXT, ticker TEXT, strategy_type TEXT,
                     sector TEXT, selection_group TEXT, entry REAL, stop REAL, target REAL,
                     final_verdict TEXT, final_verdict_reason TEXT)""")
    conn.execute("CREATE TABLE events (scan_date TEXT, ticker TEXT, level REAL, window_end TEXT)")
    return conn


def _add(conn, day, ticker, reason, verdict="WAIT", entry=95.0):
    conn.execute(f"INSERT INTO {t2.SOURCE_TABLE} VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (day, ticker, "SWING", "Industrials", "HIGH", entry, 90.0, 110.0, verdict, reason))


def test_events_parse_and_skip_non_wait():
    conn = _db()
    _add(conn, "2026-11-03", "AAA", "trigger: close above $100.00 on volume")
    _add(conn, "2026-11-03", "BBB", "trigger: close above $100.00", verdict="PASS")
    _add(conn, "2026-11-03", "CCC", "no trigger given")
    ev = t2.find_trigger_events(conn, "events")
    assert [(e["ticker"], e["level"], e["window_end"]) for e in ev] == [("AAA", 100.0, "2026-11-17")]


def test_same_level_repeat_is_one_event_until_the_window_ends():
    conn = _db()
    _add(conn, "2026-11-03", "AAA", "trigger: close above $100.00")
    _add(conn, "2026-11-05", "AAA", "trigger: close above $100.50")    # within 1% while live
    _add(conn, "2026-11-20", "AAA", "trigger: close above $100.00")    # after the first window
    ev = t2.find_trigger_events(conn, "events")
    assert [e["scan_date"] for e in ev] == ["2026-11-03", "2026-11-20"]


def test_level_too_far_from_price_is_skipped():
    conn = _db()
    _add(conn, "2026-11-03", "AAA", "trigger: close above $150.00")    # +58% from 95
    assert t2.find_trigger_events(conn, "events") == []
