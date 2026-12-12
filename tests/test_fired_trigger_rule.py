"""Unit tests for "tests/running tests/fired trigger rule/fired_trigger_rule.py" (running test, 2026-12-08).
The rule buys at the trigger price (a buy order resting at the level), changed by the user on 2026-12-08."""
import importlib.util
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
_path = ROOT / "tests" / "running tests" / "fired trigger rule" / "fired_trigger_rule.py"   # folder names have spaces
_spec = importlib.util.spec_from_file_location("fired_trigger_rule", _path)
ftr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ftr)

TODAY = "2027-03-01"          # far enough that every window is over


def bars(closes, start="2026-12-01", high=None, low=None, opn=None):
    idx = pd.bdate_range(start, periods=len(closes))
    col = lambda v: pd.Series(v if v is not None else closes, index=idx, dtype=float)   # noqa: E731
    return pd.DataFrame({"Open": col(opn), "High": col(high), "Low": col(low), "Close": col(closes)})


def day(df, i):
    return df.index[i].strftime("%Y-%m-%d")


def wait(d, level, price=100.0, stop=90.0, target=120.0, verdict="WAIT", strategy="SWING", stretch="CALM"):
    return {"date": d, "ticker": "XYZ", "verdict": verdict, "price": price, "level": level, "stop": stop,
            "target": target, "strategy": strategy, "sector": "Industrials", "rating": "Fair", "stretch": stretch}


def buy(d, entry, outcome=None, exit_date=None, exit_price=None):
    return {"date": d, "ticker": "XYZ", "entry": entry, "outcome": outcome, "exit_date": exit_date,
            "exit_price": exit_price}


# ---------------------------------------------------------------- parsing
def test_parse_trigger_formats():
    p = ftr.parse_trigger
    assert p("Calm setup, R:R 1.6. WAIT, trigger: close above $70.76 (5d high)") == 70.76
    assert p("trigger: close above MA50 $85.66") == 85.66
    assert p("trigger: close above GBp 2,970") == 2970.0
    assert p("trigger: close above EUR 27.33 on volume") == 27.33
    assert p("trigger: close back above 113.38") == 113.38
    assert p("old trigger: close above $60 ... new trigger: close above $65") == 65.0   # the last clause wins
    # mid-November format: the level is the named price, not the 1% (Test 3 reads it the same way)
    assert p("trigger: close >= 1% above $247.40 (>= $249.87 / EUR 226.4) on >= 1.5x volume") == 247.40
    assert p("trigger: close >=1% above $87.56 on >=1.2x vol") == 87.56
    assert p("trigger: close >= 1% above 20d high $92.43 (>= $93.35 / EUR 84.6)") == 92.43
    assert p("trigger: close >= 1% above 52w high $31.65 (>= $31.97 / EUR 29.0)") == 31.65
    assert p("trigger: close >= 1% above MA200 $322.72 (>= $325.95)") == 322.72
    assert p("trigger: close >= 1% above EUR 84.76 (>= EUR 85.61) on >= 1.5x volume") == 84.76


def test_parse_trigger_skips_other_kinds():
    p = ftr.parse_trigger
    assert p("trigger: pullback to $64 (MA20)") is None
    assert p("trigger: after the report on 12 Dec, close above $70") is None
    assert p("WAIT for the report") is None
    assert p(None) is None


def test_usable():
    assert ftr.usable(wait("2026-12-01", 101))
    assert not ftr.usable(wait("2026-12-01", None))
    assert not ftr.usable(wait("2026-12-01", 125))                    # > 20% from the scan price: misread
    assert not ftr.usable(wait("2026-12-01", 101, verdict="PASS"))
    assert not ftr.usable(wait("2026-12-01", float("nan")))


# ---------------------------------------------------------------- runs
def test_fills_at_the_trigger_price_on_the_first_high_after_the_scan_day():
    df = bars([100, 100, 100.5, 100.8, 103], high=[102, 100.5, 100.9, 101.5, 103],
              opn=[100, 100, 100.2, 100.5, 102])                      # scan-day high above the level does not count
    r = ftr.build_runs("XYZ", [wait(day(df, 0), 101)], [], df, TODAY)[0]
    assert r["status"] == "FIRED" and r["fire_date"] == day(df, 3)
    assert r["fill_price"] == 101 and r["gap_fill"] == 0
    assert r["fire_close"] == 100.8 and r["closed_below_on_fire"] == 1   # an intraday fake
    assert r["conf_date"] == day(df, 4) and r["conf_close"] == 103       # first close above it
    assert r["fill_close_vs_level_pct"] == -0.2 and r["fill_vol20"] is None   # 100.8 vs 101; no volume, few bars


def test_fill_day_volume_vs_the_20_days_before():
    closes = [100] * 22 + [103]
    df = bars(closes, opn=[100] * 22 + [101])
    df["Volume"] = [1000] * 22 + [2500]
    assert ftr.vol_ratio20(df, 22) == 2.5 and ftr.vol_ratio20(df, 19) is None
    r = ftr.build_runs("XYZ", [wait(day(df, 21), 102)], [], df, TODAY)[0]
    assert r["fire_date"] == day(df, 22) and r["fill_vol20"] == 2.5 and r["fill_close_vs_level_pct"] == 0.98
    assert ftr.vol_ratio20(df.drop(columns="Volume"), 22) is None


def test_gap_open_fills_at_the_open():
    df = bars([100, 100, 104], opn=[100, 100, 103.5])
    r = ftr.build_runs("XYZ", [wait(day(df, 0), 101)], [], df, TODAY)[0]
    assert r["fire_date"] == day(df, 2) and r["fill_price"] == 103.5 and r["gap_fill"] == 1
    assert r["closed_below_on_fire"] == 0 and r["conf_date"] == day(df, 2)


def test_rewait_before_the_fill_moves_the_order():
    df = bars([100, 100, 102, 104, 106, 106], opn=[100, 100, 101, 103, 104.5, 106])
    obs = [wait(day(df, 0), 101), wait(day(df, 1), 105)]  # day-1 WAIT moves the order from day 2
    r = ftr.build_runs("XYZ", obs, [], df, TODAY)[0]
    assert r["status"] == "FIRED" and r["fire_date"] == day(df, 4) and r["fill_price"] == 105
    assert r["level"] == 105 and r["wait_date"] == day(df, 1) and r["n_waits_before_fire"] == 2


def test_session_of_the_rewait_day_still_uses_the_old_order():
    df = bars([100, 102, 102, 102], opn=[100, 100.5, 102, 102])
    obs = [wait(day(df, 0), 101), wait(day(df, 1), 105)]
    r = ftr.build_runs("XYZ", obs, [], df, TODAY)[0]
    assert r["status"] == "FIRED" and r["fire_date"] == day(df, 1) and r["level"] == 101 and r["fill_price"] == 101


def test_buy_before_the_fire_and_pass_before_the_fire():
    df = bars([100, 100, 100, 102, 103])
    r = ftr.build_runs("XYZ", [wait(day(df, 0), 101)], [buy(day(df, 2), 100.2)], df, TODAY)[0]
    assert r["status"] == "BOUGHT_BEFORE_FIRE" and r["real_buy_date"] == day(df, 2)
    obs = [wait(day(df, 0), 101), wait(day(df, 1), None, verdict="PASS")]
    r = ftr.build_runs("XYZ", obs, [], df, TODAY)[0]
    assert r["status"] == "TRIGGER_DROPPED"


def test_not_fired_after_14_days_and_a_new_run_after_it():
    closes = [100] * 15 + [100, 103, 103, 103]           # 15 flat sessions (3 weeks), then a new WAIT fires
    df = bars(closes)
    obs = [wait(day(df, 0), 101), wait(day(df, 15), 102)]
    runs = ftr.build_runs("XYZ", obs, [], df, TODAY)
    assert [r["status"] for r in runs] == ["NOT_FIRED", "FIRED"]
    assert runs[1]["fire_date"] == day(df, 16)


def test_after_the_fire_rewaits_pass_and_the_real_buy():
    df = bars([100, 102, 103, 104, 105, 106, 107], opn=[100, 100.5, 102, 103, 104, 105, 106])
    obs = [wait(day(df, 0), 101), wait(day(df, 2), 104, price=103), wait(day(df, 3), None, verdict="PASS")]
    b = [buy(day(df, 5), 106.0)]
    r = ftr.build_runs("XYZ", obs, b, df, TODAY)[0]
    assert r["status"] == "FIRED" and r["fire_date"] == day(df, 1) and r["trig_outcome"] is None   # still open
    assert r["rewaits_after_fire"] == 1 and r["raised_after_fire"] == 1 and r["passed_after_fire"] == 1
    assert r["real_buy_date"] == day(df, 5) and r["real_entry"] == 106.0


def test_a_new_run_starts_once_the_rule_trade_has_closed():
    df = bars([100, 101, 99, 100, 102.5, 102.5], high=[100, 101.5, 100, 100, 102.5, 102.5],
              low=[100, 100.5, 98.5, 100, 101, 102], opn=[100, 100.5, 100, 100, 101, 102.5])
    obs = [wait(day(df, 0), 101, stop=99, target=103), wait(day(df, 3), 102, stop=97)]
    runs = ftr.build_runs("XYZ", obs, [], df, TODAY)
    assert [r["status"] for r in runs] == ["FIRED", "FIRED"]
    assert runs[0]["trig_outcome"] == "STOP_HIT" and runs[0]["trig_exit_date"] == day(df, 2)
    assert runs[0]["follow_end"] == day(df, 3)           # the next run's WAIT ends the watch for a real BUY
    assert runs[1]["fire_date"] == day(df, 4) and runs[1]["fill_price"] == 102


def test_waiting_uses_the_scans_after_the_last_bar():
    df = bars([100, 100, 100])
    obs = [wait(day(df, 0), 101), wait("2026-12-04", 101.5)]     # today's scan, no completed bar yet
    r = ftr.build_runs("XYZ", obs, [], df, "2026-12-04")[0]
    assert r["status"] == "WAITING" and r["level"] == 101.5 and r["n_waits_before_fire"] == 2


# ---------------------------------------------------------------- exits
def test_rule_arm_target_stop_and_floor():
    df = bars([100, 100, 101, 100], high=[100, 100, 130, 100], low=[100, 100, 85, 100])
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 105.0, "SWING")
    assert a["target"] == 112.0                            # 1.2R floor beats the WAIT's 105
    assert a["outcome"] == "TARGET_HIT" and a["pct"] == 12.0  # target wins when both are touched
    df = bars([100, 100, 95], low=[100, 100, 89])
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "SWING")
    assert a["outcome"] == "STOP_HIT" and a["pct"] == -10.0 and a["exit_date"] == day(df, 2)


def test_rule_arm_fill_day_counts_for_an_intraday_fill():
    df = bars([101, 101], high=[115, 101], low=[95, 101])
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 110.0, "SWING", intraday=True)
    assert a["outcome"] == "TARGET_HIT" and a["exit_date"] == day(df, 0)    # high after the fill
    df = bars([95, 95], high=[101, 95], low=[85, 95])
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "SWING", intraday=True)
    assert a["outcome"] is None                            # low below the stop, close above it: no stop
    df = bars([89, 89], high=[101, 89], low=[88, 89])
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "SWING", intraday=True)
    assert a["outcome"] == "STOP_HIT" and a["exit_date"] == day(df, 0) and a["pct"] == -10.0
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "SWING")            # bought at the close: day ignored
    assert a["outcome"] == "STOP_HIT" and a["exit_date"] == day(df, 1)


def test_rule_arm_time_stop_open_and_invalid():
    df = bars([100] + [101] * 20)
    a = ftr.rule_arm(df, day(df, 0), 100.0, 90.0, 130.0, "MOMENTUM")
    expect = ftr.add_trading_days(date.fromisoformat(day(df, 0)), ftr.STRATEGY_TIME_STOP["MOMENTUM"]).isoformat()
    assert a["outcome"] == "CLOSE_DATE_HIT" and a["exit_date"] == expect and a["pct"] == 1.0
    a = ftr.rule_arm(bars([100, 102]), "2026-12-01", 100.0, 90.0, 130.0, "SWING")
    assert a["outcome"] is None and a["pct"] == 2.0         # still open: marked to the last close
    assert ftr.rule_arm(df, day(df, 0), 100.0, 101.0, 130.0, "SWING")["outcome"] == "INVALID"
    assert ftr.rule_arm(df, day(df, 0), 100.0, float("nan"), 130.0, "SWING")["outcome"] == "INVALID"


def test_score_run_real_arm():
    df = bars([100, 102, 103, 104, 105, 106, 107], opn=[100, 100.5, 102, 103, 104, 105, 106])
    obs = [wait(day(df, 0), 101)]
    r = ftr.score_run(ftr.build_runs("XYZ", obs, [buy(day(df, 4), 105.0)], df, TODAY)[0], df, TODAY)
    assert r["trig_entry"] == 101 and r["conf_entry"] == 102
    assert r["real_pct"] == round((107 / 105 - 1) * 100, 2)        # open buy: marked to the last close
    assert r["real_vs_trig_entry_pct"] == round((105 / 101 - 1) * 100, 2)
    assert r["trig_same_exit_pct"] == round((107 / 101 - 1) * 100, 2)
    assert r["resolved"] == 0 and r["out_of_sample"] == 0
    r = ftr.score_run(ftr.build_runs("XYZ", obs, [], df, TODAY)[0], df, TODAY)
    assert r["real_pct"] == 0.0                             # no buy and the 30 days are over
    r = ftr.score_run(ftr.build_runs("XYZ", obs, [], df, "2026-12-10")[0], df, "2026-12-10")
    assert r["real_pct"] is None and r["resolved"] == 0     # still watching for a buy


def test_rebuild_and_report_end_to_end(tmp_path, capsys):
    df = bars([100, 100, 102, 103] + [103.5] * 30, start="2026-12-08", opn=[100, 100, 100.5, 102] + [103.5] * 30)
    obs = pd.DataFrame([wait("2026-12-08", 101)])
    buys = pd.DataFrame(columns=["date", "ticker", "entry", "outcome", "exit_date", "exit_price"])
    conn = sqlite3.connect(tmp_path / "rt.db")
    macro = {"2026-12-09": (18.5, "Tailwind — Industrials, Staples Headwind — Semis")}
    out = ftr.rebuild(conn, obs=obs, buys=buys, px={"XYZ": df}, today=TODAY, now=datetime(2027, 3, 1, 23), macro=macro)
    assert len(out) == 1 and out.status.iloc[0] == "FIRED"
    assert out.fill_vix.iloc[0] == 18.5 and out.fill_sector_wind.iloc[0] == "tailwind"   # 12-09 report used for the 12-10 fill
    assert out.fire_date.iloc[0] == "2026-12-10" and out.fill_price.iloc[0] == 101 and out.out_of_sample.iloc[0] == 1
    assert out.trig_outcome.iloc[0] == "CLOSE_DATE_HIT" and out.resolved.iloc[0] == 1 and out.real_pct.iloc[0] == 0.0
    assert ftr.report(conn) == 0
    text = capsys.readouterr().out
    oos = text.split("==== OUT-OF-SAMPLE (fire from 2026-12-09) ====")[1]
    assert "-- ALL: 1 fired runs (1 fully closed)" in oos
    assert "-- CALM (neither the stock nor its sector had run up): 1 fired runs" in oos
    assert "-- STRETCHED (STOCK / SECTOR / BOTH ran up): 0 fired runs" in oos
    assert "DECISION  CALM: 1/30" in text and "NOT YET" in text
    assert "info      ALL: 1/30" in text
    assert "-- by market conditions on the fill day" in oos
    assert f"{'VIX < 20':24s} n   1  RULE" in oos and f"{'sector tailwind':24s} n   1  RULE" in oos
    assert "-- by breakout strength on the fill day" in oos
    assert f"{'closed 0-1% above':24s} n   1  RULE" in oos          # fill day closed 102 vs the 101 trigger: +0.99%
    assert f"{'volume unknown':24s} n   1  RULE" in oos             # test bars have no volume
    conn.close()


MACRO_TEXT = """# MACRO RESEARCH REPORT
| VIX | 17.20 (+0.58%) | Low |
## 11. Macro Verdict
┌──────────────┐
│  MACRO VERDICT — 2026-11-20                                 │
├─────────────────────────────────────────────────────────────┤
│  Risk Posture   : Risk-Off — liquidation (equities: down)   │
│  Macro Bias     : Tailwind — Staples, Utilities, Healthcare,│
│                   long Treasuries                           │
│                   Neutral→Headwind — AI hardware / semis    │
│                   Headwind — Software, Materials/metals,    │
│                   Regional banks                            │
│                   Neutral — Financials ex-banks, Energy     │
├─────────────────────────────────────────────────────────────┤
│  Directional    : SHORT BIAS                                │
└─────────────────────────────────────────────────────────────┘
"""


def test_parse_macro_report_and_sector_wind():
    vix, bias = ftr.parse_macro_report(MACRO_TEXT)
    assert vix == 17.2
    assert bias.startswith("Tailwind — Staples") and "Regional banks" in bias and "SHORT BIAS" not in bias
    w = ftr.sector_wind
    assert w(bias, "Consumer Defensive") == "tailwind" and w(bias, "Healthcare") == "tailwind"
    assert w(bias, "Technology") == "headwind"            # "Neutral→Headwind — semis" and "Headwind — Software"
    assert w(bias, "Basic Materials") == "headwind"
    assert w(bias, "Financial Services") == "neutral"     # banks a headwind, financials ex-banks neutral: both sides
    assert w(bias, "Energy") == "neutral" and w(bias, "Industrials") == "neutral"     # named neutral / not named
    assert w(None, "Energy") is None
    assert ftr.parse_macro_report("no box here") == (None, None)
    assert ftr.parse_macro_report("VIX9D 30.89 > VIX 30.37")[0] == 30.37


def test_fill_context_uses_the_latest_report_not_too_old():
    macro = {"2026-11-20": (30.0, "Tailwind — Utilities"), "2026-11-24": (28.9, "Headwind — Utilities")}
    assert ftr.fill_context(macro, "2026-11-23", "Utilities") == (30.0, "tailwind")    # Monday: Friday's report
    assert ftr.fill_context(macro, "2026-11-24", "Utilities") == (28.9, "headwind")
    assert ftr.fill_context(macro, "2026-11-30", "Utilities") == (None, None)          # 6 days old: no report
    assert ftr.fill_context(macro, "2026-11-19", "Utilities") == (None, None)


def fired_row(stretch, trig_pct, real_pct=0.0, oos=1):
    r = dict.fromkeys(ftr.COLUMNS)
    r.update(ticker="XYZ", status="FIRED", out_of_sample=oos, resolved=1, stretch=stretch, trig_entry=100.0,
             trig_outcome="TARGET_HIT" if trig_pct > 0 else "STOP_HIT", trig_pct=trig_pct, real_pct=real_pct,
             closed_below_on_fire=0, gap_fill=0, rewaits_after_fire=0, raised_after_fire=0, passed_after_fire=0)
    return r


def test_report_splits_calm_and_stretched(tmp_path, capsys):
    rows = ([fired_row("CALM", 2.0) for _ in range(30)] + [fired_row("SECTOR", -2.0) for _ in range(20)]
            + [fired_row("BOTH", -2.0) for _ in range(10)] + [fired_row(None, 1.0)]
            + [fired_row("STOCK", 5.0, oos=0)])
    d = pd.DataFrame(rows).reindex(columns=ftr.COLUMNS)
    d.insert(0, "updated_at", "2027-03-01T23:00:00")
    conn = sqlite3.connect(tmp_path / "rt.db")
    d.to_sql(ftr.TABLE, conn, index=False)
    assert ftr.report(conn) == 0
    text = capsys.readouterr().out
    back, oos = text.split("==== OUT-OF-SAMPLE (fire from 2026-12-09) ====")
    assert "-- ALL: 1 fired runs" in back and "-- STRETCHED (STOCK / SECTOR / BOTH ran up): 1 fired runs" in back
    assert "stretched by label: STOCK 1 (RULE +5.00% vs REAL +0.00%, n=1)" in back
    assert "-- ALL: 61 fired runs (61 fully closed)" in oos
    assert "-- CALM (neither the stock nor its sector had run up): 30 fired runs (30 fully closed)" in oos
    assert "-- STRETCHED (STOCK / SECTOR / BOTH ran up): 30 fired runs (30 fully closed)" in oos
    assert "stretched by label: SECTOR 20 (RULE -2.00% vs REAL +0.00%, n=20); BOTH 10" in oos
    assert "1 run(s) with no run-up label: in ALL only" in oos
    assert "the pass rule counts CALM runs only" in text
    assert ("DECISION  CALM: 30 fully closed out-of-sample fired runs, RULE - REAL +2.00 pts per run "
            "(need >= 0.5), RULE per trade +2.00% (need > 0): PASS.") in text
    assert ("info      ALL: 61 fully closed out-of-sample fired runs, RULE - REAL +0.02 pts per run") in text  # (60-60+1)/61
    assert "info      STRETCHED: 30 fully closed out-of-sample fired runs, RULE - REAL -2.00 pts per run" in text
    assert text.count("DECISION  ") == 1
    conn.close()


def test_decision_counts_calm_runs_only(tmp_path, capsys):
    """29 closed CALM runs are not enough even with 31 stretched ones: NOT YET, not a PASS on ALL."""
    rows = [fired_row("CALM", 3.0) for _ in range(29)] + [fired_row("STOCK", 3.0) for _ in range(31)]
    d = pd.DataFrame(rows).reindex(columns=ftr.COLUMNS)
    d.insert(0, "updated_at", "2027-03-01T23:00:00")
    conn = sqlite3.connect(tmp_path / "rt.db")
    d.to_sql(ftr.TABLE, conn, index=False)
    ftr.report(conn)
    text = capsys.readouterr().out
    assert "DECISION  CALM: 29/30 fully closed out-of-sample fired runs. NOT YET." in text
    assert "info      ALL: 60 fully closed" in text and "PASS." in text      # ALL would pass, but it is info only
    conn.close()


def test_trigger_level_ignores_test3_level_for_conditional_triggers():
    # fixed 2026-12-12: Test 3 stored 30.0 for CCL's after-the-report trigger and this test bought it
    ccl = "trigger: after the report on 2026-12-18, then close above $30.00 (EUR 27.77)"
    assert ftr.conditional_trigger(ccl)
    assert ftr.trigger_level(30.0, ccl) is None
    assert ftr.trigger_level(295.81, "trigger: pullback holding MA20 $295.81 (EUR 273.80)") is None
    assert ftr.trigger_level(157.27, "trigger: close above $157.27 (EUR 145.79)") == 157.27
    assert ftr.trigger_level(None, "trigger: close above MA50 $282.68 (EUR 262.04)") == 282.68
    assert ftr.trigger_level(282.0, "enter on a close > MA50") == 282.0     # Test 3 fills MA-only triggers
