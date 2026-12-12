"""Unit tests for TEST 3 ("tests/running tests/early entry on wait/ab_early_entry_wait.py"): trigger parser, event finder,
trigger crossing, exit engine and per-arm result.

The parser, crossing and exit tests came from the Test 1 / Test 2 test files, removed with those
tests on 2026-12-08 when their code moved into Test 3 unchanged."""
import sqlite3

import pandas as pd

import ab_early_entry_wait as t3
from ab_early_entry_wait import arm_result, find_cross, parse_trigger, replay, run_trade


def bars(closes, start="2026-11-02"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c * 1.005, "Low": c * 0.995, "Close": c,
                         "Volume": 1_000_000.0})


def ohlc(rows, start="2026-11-05"):
    idx = pd.bdate_range(start, periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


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


# ---------------------------------------------------------------- exit engine
def test_replay_open_when_nothing_hit():
    b = ohlc([(177.0, 181.90, 177.15, 179.60), (176.0, 176.00, 173.10, 174.55)])
    assert replay(b, 176.35, 161.58, 197.45, "2026-11-13") is None


def test_replay_target_wins_same_bar_as_stop():
    b = ohlc([(100, 121, 89, 100)])
    assert replay(b, 100, 90, 120, "2026-12-31") == {"outcome": "TARGET_HIT", "date": "2026-11-05", "price": 120.0}


def test_replay_stop_fills_at_the_level():
    b = ohlc([(100, 105, 89, 95)])
    assert replay(b, 100, 90, 120, "2026-12-31") == {"outcome": "STOP_HIT", "date": "2026-11-05", "price": 90.0}


def test_replay_close_date():
    b = ohlc([(100, 101, 99, 100.5), (100, 101, 99, 100.8)])
    assert replay(b, 100, 90, 120, "2026-11-06") == {"outcome": "CLOSE_DATE_HIT", "date": "2026-11-06", "price": 100.8}


def test_run_trade_invalid_when_fill_above_target():
    df = bars([98.0] * 5 + [101.5])
    assert run_trade(df, df.index[-1].strftime("%Y-%m-%d"), 101.5, 95, 101, "SWING")["outcome"] == "INVALID"


# ---------------------------------------------------------------- trigger crossing
BASE = [98.0] * 25                 # 25 quiet sessions under the 100 level


def scan_and_window(df, n_base=25):
    scan = df.index[n_base - 1].strftime("%Y-%m-%d")
    return scan, (df.index[n_base - 1] + pd.Timedelta(days=14)).strftime("%Y-%m-%d")


def test_first_close_above_is_the_cross():
    df = bars(BASE + [99.5, 100.4, 102.0], start="2026-10-01")
    scan, we = scan_and_window(df)
    f = find_cross(df, scan, 100.0, we)
    assert f == {"status": "CROSSED", "cross_date": df.index[26].strftime("%Y-%m-%d"), "cross_close": 100.4}


def test_no_cross_while_window_open_is_pending():
    df = bars(BASE + [99.0] * 3, start="2026-10-01")
    scan, we = scan_and_window(df)
    assert find_cross(df, scan, 100.0, we) == {"status": "PENDING"}


def test_no_cross_after_window():
    df = bars(BASE + [99.0] * 12, start="2026-10-01")
    scan, we = scan_and_window(df)
    assert find_cross(df, scan, 100.0, we) == {"status": "NO_CROSS"}


def test_cross_after_window_does_not_count():
    df = bars(BASE + [99.0] * 10 + [101.0] * 2, start="2026-10-01")   # crosses on session 11-12
    scan, we = scan_and_window(df)
    assert find_cross(df, scan, 100.0, we)["status"] == "NO_CROSS"


# ---------------------------------------------------------------- parser (real reasons)
def test_new_format_trigger():
    r = ("Fair, defensive leader ... under resistance $247.40; trigger: close >= 1% above $247.40 "
         "(>= $249.87 / EUR 226.4) on >= 1.5x volume, or two consecutive closes above")
    assert parse_trigger(r, "WM")[:3] == (247.40, "PRICE", "TEXT")


def test_ma200_with_number():
    r = "below MA200 $26.08 with R:R to MA200 0.62; trigger: close above MA200 $26.08 (EUR 23.6)"
    assert parse_trigger(r, "VICI")[:3] == (26.08, "MA200", "TEXT")


def test_ma_without_number_needs_prices():
    assert parse_trigger("enter on a close > MA200", "SGO.PA")[:3] == (None, "MA200", "NEEDS_MA")


def test_eur_conversion_of_usd_level_ignored():
    r = "close > MA50 (EUR 121.8) with Brent >= $95"
    assert parse_trigger(r, "COP")[:3] == (None, "MA50", "NEEDS_MA")


def test_other_tickers_trigger_skipped():
    r = "wait for SMH close >= MA20 $599.6 (EUR 537) and NVDA close > MA20 $227.5"
    assert parse_trigger(r, "NVDA")[:2] == (227.5, "MA20")
    assert parse_trigger("bubble invalidation pending - wait for SMH close >= MA20 $599.6", "AMAT")[1] is None


def test_bracketed_stale_trigger_skipped():
    r = ("Oct 30 trigger (close > $254.13) met on price but not on volume; "
         "buy a close above $258.82 on >= 1.2x vol")
    assert parse_trigger(r, "STLD")[0] == 258.82


def test_pence_and_eur_formats():
    assert parse_trigger("buy a close above 4,110p", "SHEL.L")[0] == 4110.0
    assert parse_trigger("buy a close > EUR82.35 on >=1.2x volume", "G24.DE")[0] == 82.35
    assert parse_trigger("buy a post-Q3 close > MA20 (~$233) on >=1.2x volume", "IEX")[0] == 233.0


def test_no_number_volume_not_taken():
    r = "trigger: reversal day at $166.70 support, then close >= 1% above that day's high on >= 1.5x volume"
    assert parse_trigger(r, "FSLR")[1] is None


# ---------------------------------------------------------------- event finder
def _db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(f"""CREATE TABLE {t3.SOURCE_TABLE} (scan_date TEXT, ticker TEXT, strategy_type TEXT,
                     sector TEXT, selection_group TEXT, entry REAL, stop REAL, target REAL,
                     final_verdict TEXT, final_verdict_reason TEXT)""")
    conn.execute("CREATE TABLE events (scan_date TEXT, ticker TEXT, level REAL, window_end TEXT)")
    return conn


def _add(conn, day, ticker, reason, verdict="WAIT", entry=95.0):
    conn.execute(f"INSERT INTO {t3.SOURCE_TABLE} VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (day, ticker, "SWING", "Industrials", "HIGH", entry, 90.0, 110.0, verdict, reason))


def test_events_parse_and_skip_non_wait():
    conn = _db()
    _add(conn, "2026-11-03", "AAA", "trigger: close above $100.00 on volume")
    _add(conn, "2026-11-03", "BBB", "trigger: close above $100.00", verdict="PASS")
    _add(conn, "2026-11-03", "CCC", "no trigger given")
    ev = t3.find_trigger_events(conn, "events")
    assert [(e["ticker"], e["level"], e["window_end"]) for e in ev] == [("AAA", 100.0, "2026-11-17")]


def test_same_level_repeat_is_one_event_until_the_window_ends():
    conn = _db()
    _add(conn, "2026-11-03", "AAA", "trigger: close above $100.00")
    _add(conn, "2026-11-05", "AAA", "trigger: close above $100.50")    # within 1% while live
    _add(conn, "2026-11-20", "AAA", "trigger: close above $100.00")    # after the first window
    ev = t3.find_trigger_events(conn, "events")
    assert [e["scan_date"] for e in ev] == ["2026-11-03", "2026-11-20"]


def test_level_too_far_from_price_is_skipped():
    conn = _db()
    _add(conn, "2026-11-03", "AAA", "trigger: close above $150.00")    # +58% from 95
    assert t3.find_trigger_events(conn, "events") == []


def test_conditional_triggers_have_no_level():
    # fixed 2026-12-12: CCL's after-the-report trigger was read as a plain $30.00 close-above trigger
    r = "Fair, report 18 Dec; trigger: after the report on 2026-12-18, then close above $30.00 (EUR 27.77)"
    assert parse_trigger(r, "CCL") == (None, None, None, None)
    r = "orderly pullback; trigger: pullback holding MA20 $295.81 (EUR 273.80)"
    assert parse_trigger(r, "TRGP") == (None, None, None, None)
    r = "breakout pending; trigger: close above $157.27 (EUR 145.79)"
    assert parse_trigger(r, "SHOP")[:2] == (157.27, "PRICE")
