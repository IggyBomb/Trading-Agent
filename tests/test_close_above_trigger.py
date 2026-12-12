"""Unit tests for "tests/running tests/close above trigger/close_above_trigger.py" (running test, 2026-12-09).
The rule buys at the close of the first session that closes above the WAIT's trigger; the run engine is
Test 4's build_runs(fill="close")."""
import importlib.util
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
_path = ROOT / "tests" / "running tests" / "close above trigger" / "close_above_trigger.py"   # folder names have spaces
_spec = importlib.util.spec_from_file_location("close_above_trigger", _path)
cat = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cat)
eng = cat.eng                    # Test 4's fired_trigger_rule.py, the shared engine

TODAY = "2027-03-01"             # far enough that every window is over


def bars(closes, start="2026-12-01", high=None, low=None, opn=None):
    idx = pd.bdate_range(start, periods=len(closes))
    col = lambda v: pd.Series(v if v is not None else closes, index=idx, dtype=float)   # noqa: E731
    return pd.DataFrame({"Open": col(opn), "High": col(high), "Low": col(low), "Close": col(closes)})


def day(df, i):
    return df.index[i].strftime("%Y-%m-%d")


def wait(d, level, price=100.0, stop=90.0, target=120.0, verdict="WAIT", strategy="SWING", stretch="CALM"):
    return {"date": d, "ticker": "XYZ", "verdict": verdict, "price": price, "level": level, "stop": stop,
            "target": target, "strategy": strategy, "sector": "Industrials", "rating": "Fair", "stretch": stretch}


def test_a_touch_without_a_close_above_does_not_buy():
    df = bars([100, 100.5, 102, 103], high=[100, 101.5, 102.5, 103], opn=[100, 100, 101, 102.5])
    r = eng.build_runs("XYZ", [wait(day(df, 0), 101)], [], df, TODAY, fill="close")[0]
    assert r["status"] == "FIRED" and r["fire_date"] == day(df, 2)          # day 1 only touched 101
    assert r["fill_price"] == 102 and r["fill_close_vs_level_pct"] == 0.99
    assert r["next_date"] == day(df, 3) and r["next_open"] == 102.5
    t = eng.build_runs("XYZ", [wait(day(df, 0), 101)], [], df, TODAY)[0]   # Test 4 (touch) is unchanged
    assert t["fire_date"] == day(df, 1) and t["fill_price"] == 101


def test_a_close_at_the_trigger_is_not_above_it():
    df = bars([100, 101, 101.0000001, 101], high=[100, 101.8, 101.5, 101.2])   # Yahoo float noise is not above
    r = eng.build_runs("XYZ", [wait(day(df, 0), 101)], [], df, TODAY, fill="close")[0]
    assert r["status"] == "NOT_FIRED"


def test_a_rewait_after_a_touch_moves_the_trigger():
    df = bars([100, 100.5, 104, 106, 106.5], high=[100, 101.5, 104, 106, 107])
    obs = [wait(day(df, 0), 101), wait(day(df, 1), 105)]       # day 1: touched 101, closed below; WAIT 105
    r = eng.build_runs("XYZ", obs, [], df, TODAY, fill="close")[0]
    assert r["status"] == "FIRED" and r["fire_date"] == day(df, 3) and r["fill_price"] == 106
    assert r["level"] == 105 and r["n_waits_before_fire"] == 2


def test_close_arm_and_next_open_arm():
    # bought at the 102 close of day 1 (that day's low 88 came before the buy: ignored);
    # day 2 opens at 100 and drops to 89: both arms stopped at 90 that day
    df = bars([100, 102, 95, 96], high=[100, 102.5, 100.5, 97], low=[100, 88, 89, 95], opn=[100, 100, 100, 95])
    run = eng.build_runs("XYZ", [wait(day(df, 0), 101)], [], df, TODAY, fill="close")[0]
    r = cat.score(run, df, TODAY)
    assert r["close_entry"] == 102 and r["close_outcome"] == "STOP_HIT" and r["close_exit_date"] == day(df, 2)
    assert r["close_pct"] == round((90 / 102 - 1) * 100, 2)
    assert r["open_entry"] == 100 and r["open_outcome"] == "STOP_HIT" and r["open_exit_date"] == day(df, 2)
    assert r["open_pct"] == -10.0
    assert r["real_pct"] == 0.0 and r["resolved"] == 1 and r["out_of_sample"] == 0
    assert "trig_pct" not in r and "real_vs_close_entry_pct" in r


def test_rule_arm_at_open_counts_the_whole_entry_day():
    df = bars([95, 95], high=[101, 95], low=[89, 95])
    a = eng.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "SWING", at_open=True)
    assert a["outcome"] == "STOP_HIT" and a["exit_date"] == day(df, 0)
    a = eng.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "SWING", intraday=True)   # Test 4: close 95 > stop
    assert a["outcome"] is None


def test_rebuild_and_report_end_to_end(tmp_path, capsys):
    # WAIT 12-08 at 101; 12-09 touches 101.5 but closes 100.5; 12-10 closes 102: Test 5 buys 12-10,
    # Test 4 bought on the 12-09 touch
    closes = [100, 100.5, 102, 103] + [103.5] * 30
    df = bars(closes, start="2026-12-08", high=[100, 101.5, 102, 103] + [103.5] * 30,
              opn=[100, 100, 100.5, 102] + [103.5] * 30)
    obs = pd.DataFrame([wait("2026-12-08", 101)])
    buys = pd.DataFrame(columns=["date", "ticker", "entry", "outcome", "exit_date", "exit_price"])
    conn = sqlite3.connect(tmp_path / "rt.db")
    now = datetime(2027, 3, 1, 23)
    eng.rebuild(conn, obs=obs, buys=buys, px={"XYZ": df}, today=TODAY, now=now, macro={})
    out = cat.rebuild(conn, obs=obs, buys=buys, px={"XYZ": df}, today=TODAY, now=now)
    assert len(out) == 1 and out.status.iloc[0] == "FIRED"
    assert out.fire_date.iloc[0] == "2026-12-10" and out.close_entry.iloc[0] == 102 and out.out_of_sample.iloc[0] == 1
    assert out.open_entry.iloc[0] == 102 and out.next_date.iloc[0] == "2026-12-11"   # 12-11 opens at 102
    assert out.close_outcome.iloc[0] == "CLOSE_DATE_HIT" and out.resolved.iloc[0] == 1 and out.real_pct.iloc[0] == 0.0
    assert cat.report(conn) == 0
    text = capsys.readouterr().out
    oos = text.split("==== OUT-OF-SAMPLE (close above from 2026-12-10) ====")[1]
    assert "-- CALM (neither the stock nor its sector had run up)  <- THE DECISION GROUP: 1 fired runs (1 fully closed)" in oos
    assert "CLOSE, bought at the close above the trigger : avg per run" in oos
    assert "Test 4, bought on the first TOUCH (same label and period; its own runs): 1 fired runs" in oos
    assert "DECISION  CALM: 1/30" in text and "NOT YET" in text
    conn.close()


def test_decision_counts_calm_runs_only(tmp_path, capsys):
    def row(stretch, close_pct, real_pct=0.0):
        return {"updated_at": "x", "ticker": "XYZ", "status": "FIRED", "out_of_sample": 1, "resolved": 1,
                "stretch": stretch, "close_entry": 100.0, "close_outcome": "CLOSE_DATE_HIT", "close_pct": close_pct,
                "open_entry": 100.0, "open_outcome": "CLOSE_DATE_HIT", "open_pct": close_pct, "real_pct": real_pct,
                "real_entry": None, "fill_close_vs_level_pct": 0.5, "rewaits_after_fire": 0, "raised_after_fire": 0,
                "passed_after_fire": 0, "real_vs_close_entry_pct": None, "close_same_exit_pct": None,
                "days_fire_to_buy": None}
    d = pd.DataFrame([row("CALM", 2.0)] * 30 + [row("SECTOR", -3.0)] * 30)
    conn = sqlite3.connect(tmp_path / "rt.db")
    d.to_sql(cat.TABLE, conn, index=False)
    assert cat.report(conn) == 0
    text = capsys.readouterr().out
    assert "DECISION  CALM: 30 fully closed out-of-sample fired runs, CLOSE - REAL +2.00 pts" in text and "PASS." in text
    assert "info      STRETCHED: 30" in text and "FAIL." in text
    conn.close()
