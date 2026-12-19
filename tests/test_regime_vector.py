"""Regime vector (2026-12-17): pipeline/regime_vector.py and monitors/portfolio_beta.py.
Offline: synthetic prices and temporary databases, no Yahoo calls."""
import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

import config
import portfolio_beta as pb
import regime_vector as rv

def prices(tech_legs, spy_legs=None, seed=3):
    """Closes of the four ETFs. A leg is (sessions, daily drift in %). Small fixed noise keeps
    the volatility above zero."""
    def path(legs, noise):
        drift = np.concatenate([np.full(n, d / 100) for n, d in legs])
        return 100 * np.exp(np.cumsum(drift + noise[: len(drift)]))
    rng = np.random.default_rng(seed)
    n = sum(k for k, _ in tech_legs)
    tech = path(tech_legs, rng.normal(0, 0.004, n))
    flat = [path([(n, 0.0)], rng.normal(0, 0.002, n)) for _ in range(2)]
    spy = path(spy_legs or [(n, 0.05)], np.zeros(n))
    idx = pd.bdate_range(end="2026-12-16", periods=n)
    return pd.DataFrame({"XLK": tech, "XLV": flat[0], "XLP": flat[1], "SPY": spy}, index=idx)


# ---------------------------------------------------------------- the vector
def test_unknown_until_there_is_enough_history():
    h = rv.history(prices([(300, 0.1)]))
    assert h.on.iloc[:rv.RV_MACRO_SESSIONS - 1].isna().all()
    assert h.on.iloc[rv.RV_MACRO_SESSIONS + 1:].notna().all()
    assert rv.history(pd.DataFrame()).empty


def test_crash_turns_it_off_and_restart_turns_it_on():
    up, crash, restart = (260, 0.25), (60, -0.9), (25, 1.0)
    assert rv.classify(prices([up]), "2026-12-17")["state"] == "ON"
    assert rv.classify(prices([up, crash]), "2026-12-17")["state"] == "OFF"
    out = rv.classify(prices([up, crash, restart]), "2026-12-17")
    assert out["state"] == "ON"
    assert out["sessions_in_state"] < 25                 # it noticed during the restart


def test_weak_bounce_against_the_trend_is_not_enough():
    h = rv.history(prices([(200, 0.0), (150, -0.5)]))
    assert h.macro.iloc[-1] < 0 and h.on.iloc[-1] == 0
    weak = prices([(200, 0.0), (150, -0.5), (6, 0.5)])
    h = rv.history(weak)
    assert h.macro.iloc[-1] < 0 and h.micro.iloc[-1] < rv.RV_MICRO_THRESHOLD and h.on.iloc[-1] == 0


def test_the_past_never_changes_when_new_days_arrive():
    c = prices([(200, 0.2), (80, -0.8), (60, 0.7)])
    full, cut = rv.history(c), rv.history(c.iloc[:290])
    pd.testing.assert_frame_equal(full.iloc[:290], cut)


def test_steps_hold_until_a_new_high():
    n = 400
    spy = [(200, 0.05), (30, -0.4), (30, 0.2), (20, -0.6), (120, 0.4)]
    c = prices([(n, 0.0)], spy)
    h = rv.history(c)
    assert h.step.iloc[199] == 0
    assert h.step.iloc[229] == 1                        # about -11%
    assert h.drawdown_pct.iloc[259] < 10 and h.step.iloc[259] == 1      # bounced, step held
    assert h.step.iloc[279] == 2                        # below -15%
    assert h.drawdown_pct.iloc[-1] == 0 and h.step.iloc[-1] == 0        # new high: reset


def test_old_or_missing_prices_give_unknown():
    c = prices([(300, 0.25)])
    assert rv.classify(c, "2026-12-17")["state"] == "ON"
    assert rv.classify(c, "2027-01-05")["state"] == "UNKNOWN"
    assert rv.classify(c.tail(100), "2026-12-17")["state"] == "UNKNOWN"
    assert rv.classify(pd.DataFrame())["state"] == "UNKNOWN"


def test_todays_bar_is_dropped_until_the_us_close():
    c = prices([(10, 0.1)])
    c.index = pd.bdate_range(end="2026-12-17", periods=10)
    during = pd.Timestamp("2026-12-17 11:00", tz="America/New_York")    # the 16:00 run in Dublin
    after = pd.Timestamp("2026-12-17 17:45", tz="America/New_York")     # the 22:45 run
    assert rv.completed_only(c, during).index[-1] == pd.Timestamp("2026-12-16")
    assert rv.completed_only(c, after).index[-1] == pd.Timestamp("2026-12-17")


def test_points_and_targets():
    assert rv.points_for("ON", "Technology", "AAA") == 5
    assert rv.points_for("ON", "Healthcare", "AAA") == 0
    assert rv.points_for("OFF", "Technology", "AAA") == -5
    assert rv.points_for("OFF", "Consumer Defensive", "AAA") == 5
    assert rv.points_for("OFF", "Energy", "AAA") == 0
    assert rv.points_for("OFF", "Technology", "AAA.DE") == 0            # US evidence, US stocks
    assert rv.points_for("UNKNOWN", "Technology", "AAA") == 0
    assert rv.points_for(None, None, None) == 0
    assert [rv.target_mix(s, k)["beta"] for s, k in (("ON", 2), ("OFF", 0), ("OFF", 1), ("OFF", 2))] \
        == [1.0, 0.6, 0.73, 0.87]
    assert rv.target_mix("UNKNOWN", 0) is None


def test_early_warning_only_when_off_and_close():
    assert rv.early_warning("OFF", 0.62, -0.67)             # trend against: switches on at +1
    assert not rv.early_warning("OFF", 0.45, -0.67)
    assert rv.early_warning("OFF", -0.40, 0.3)              # trend in favour: switches on at 0
    assert not rv.early_warning("OFF", -0.60, 0.3)
    assert not rv.early_warning("ON", 0.80, -0.67)          # already on
    assert rv.classify(pd.DataFrame())["early_warning"] is False
    json.dumps(rv.classify(prices([(200, 0.0), (150, -0.5)]), "2026-12-17"))     # can be saved
    # it changes no points
    assert rv.points_for("OFF", "Technology", "AAA") == -5


def test_tech_waits_uses_the_latest_verdict(tmp_path):
    db = tmp_path / "t.db"
    with sqlite3.connect(db) as c:
        c.execute(f"CREATE TABLE {config.SCAN_TRACKING_TABLE} (id INTEGER PRIMARY KEY, scan_date TEXT, "
                  "ticker TEXT, sector TEXT, final_verdict TEXT)")
        c.executemany(f"INSERT INTO {config.SCAN_TRACKING_TABLE} (scan_date, ticker, sector, final_verdict) "
                      "VALUES (?,?,?,?)", [
                          ("2026-12-01", "OLD", "Technology", "WAIT"),
                          ("2026-12-10", "AAA", "Technology", "WAIT -- close above $10"),
                          ("2026-12-10", "BBB", "Technology", "WAIT"), ("2026-12-11", "BBB", "Technology", "BUY"),
                          ("2026-12-10", "CCC", "Healthcare", "WAIT"), ("2026-12-10", "DDD", "Technology", None)])
    assert rv.tech_waits(db, "2026-12-05") == [("AAA", "2026-12-10")]
    assert rv.tech_waits(tmp_path / "missing.db", "2026-12-05") == []


def test_message_only_on_the_days_that_matter():
    day = {"state": "OFF", "sessions_in_state": 8, "early_warning": True, "tech_waits": [["AAA", "2026-12-10"]]}
    assert "EARLY WARNING" in rv.message(day) and "AAA (2026-12-10)" in rv.message(day)
    assert rv.message({**day, "early_warning": False}) is None
    assert "switched ON" in rv.message({**day, "state": "ON", "sessions_in_state": 2, "early_warning": False})
    assert rv.message({**day, "state": "ON", "sessions_in_state": 60, "early_warning": False}) is None
    assert rv.message(rv.classify(pd.DataFrame())) is None


# ---------------------------------------------------------------- portfolio beta
def test_beta_recovers_the_true_slope():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range(end="2026-12-16", periods=260)
    m = rng.normal(0, 0.01, 260)
    spy = pd.Series(100 * np.exp(np.cumsum(m)), idx)
    us = pd.Series(50 * np.exp(np.cumsum(1.5 * m + rng.normal(0, 0.002, 260))), idx)
    late = pd.Series(50 * np.exp(np.cumsum(0.5 * m + 0.4 * np.r_[0, m[:-1]])), idx)   # reacts a day late
    assert pb.beta(us, spy) == pytest.approx(1.5, abs=0.05)
    assert pb.beta(late, spy, foreign=True) == pytest.approx(0.9, abs=0.02)
    assert pb.beta(us.tail(50), spy) is None and pb.beta(None, spy) is None


def test_stock_beta_and_capital_beta_are_different_things():
    betas = {t: 0.6 for t in "ABCDEFG"}
    a = pb.assess(betas, {t: 1.0 for t in betas}, vector={"state": "OFF", "step": 1})
    assert a["beta_stocks"] == pytest.approx(0.6) and a["beta_capital"] == pytest.approx(0.042)
    assert a["index_pct"] == pytest.approx(31, abs=0.1) and a["defensive_pct"] == pytest.approx(62, abs=0.1)
    assert a["beta_after"] == pytest.approx(0.042 + 0.93 * 0.73)
    swing = pb.assess(betas, {t: 1.0 for t in betas}, capital=20, vector={"state": "ON", "step": 0})
    assert swing["invested_pct"] == pytest.approx(35) and swing["index_pct"] == pytest.approx(65)
    assert pb.assess(betas, {t: 1.0 for t in betas})["target_beta"] is None        # vector unknown
    assert pb.assess({}, {})["beta_stocks"] is None


def test_open_positions_and_weights(tmp_path):
    db = tmp_path / "p.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE portfolio_human (ticker TEXT, status TEXT)")
        c.executemany("INSERT INTO portfolio_human VALUES (?,?)", [("BBB", "OPEN"), ("AAA", "OPEN"), ("CCC", "CLOSED")])
    assert pb.open_positions(db) == ["AAA", "BBB"]
    assert pb.open_positions(tmp_path / "missing.db") == []
    assert pb.parse_weights("aaa=2.5, BBB=1") == {"AAA": 2.5, "BBB": 1.0}
    with pytest.raises(SystemExit):
        pb.parse_weights("AAA")
