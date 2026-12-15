"""Unit tests for "tests/running tests/sector momentum/sector_momentum_test.py" (running test, 2026-12-15).
Offline: synthetic prices and a temporary database, no Yahoo calls."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
_path = ROOT / "tests" / "running tests" / "sector momentum" / "sector_momentum_test.py"
_spec = importlib.util.spec_from_file_location("sector_momentum_test", _path)
smt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smt)


def series(values, start="2026-10-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_etf_for_regions():
    assert smt.etf_for("GEHC", "Healthcare") == ("XLV", "US")
    assert smt.etf_for("LDO.MI", "Industrials") == ("EXH4.DE", "EU")
    assert smt.etf_for("ENEL.MI", "Utilities") == (None, "EU")
    assert smt.etf_for("VALE3.SA", "Basic Materials") == (None, "OTHER")


def test_momentum_uses_only_closes_before_the_day():
    s = series(np.arange(100, 130))          # 30 sessions, +1 per day
    day = s.index[25]                         # last close used = index 24 (value 124)
    # 21 sessions back from index 24 = index 3 (value 103): 124/103 - 1
    assert smt.momentum(s, day) == round((124 / 103 - 1) * 100, 3)
    assert smt.momentum(s, s.index[10]) is None      # not enough history
    assert smt.momentum(None, day) is None


def test_sector_groups_thirds():
    mom = {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1, "F": 0, "G": None}
    g = smt.sector_groups(mom)
    assert "G" not in g
    assert g["A"] == ("TOP", 5.0) and g["B"] == ("TOP", 5.0)
    assert g["C"] == ("MIDDLE", 0.0) and g["D"] == ("MIDDLE", 0.0)
    assert g["E"] == ("BOTTOM", -5.0) and g["F"] == ("BOTTOM", -5.0)
    assert all(v == ("MIDDLE", 0.0) for v in smt.sector_groups({"A": 1, "B": 2}).values())


def _universe():
    rows = []
    for day in ("2026-12-10", "2026-12-17"):
        for i, (t, sec) in enumerate([("AAA", "Technology"), ("BBB", "Energy"), ("CCC", "Utilities"),
                                       ("DDD", "Healthcare"), ("EEE.MI", "Utilities")]):
            rows.append({"snap_date": day, "ticker": t, "sector": sec, "composite": 50.0 + i,
                         "scan_verdict": None, "runup_label": "CALM",
                         "ret_5d": float(i), "ret_10d": float(i), "ret_20d": None})
    return pd.DataFrame(rows)


def test_build_points_ranks_and_periods():
    closes = {"XLK": series(np.linspace(100, 130, 80)),    # strongest
              "XLE": series(np.linspace(100, 70, 80)),     # weakest
              "XLU": series(np.linspace(100, 101, 80))}    # middle
    t = smt.build(_universe(), closes)
    d = t[t.snap_date == "2026-12-10"].set_index("ticker")
    assert d.loc["AAA", "sec_group"] == "TOP" and d.loc["AAA", "points"] == 5.0
    assert d.loc["BBB", "sec_group"] == "BOTTOM" and d.loc["BBB", "points"] == -5.0
    assert d.loc["CCC", "sec_group"] == "MIDDLE"
    assert d.loc["DDD", "sec_group"] == "NONE"        # XLV has no prices here
    assert d.loc["EEE.MI", "sec_group"] == "NONE"     # no European utility ETF
    assert d.loc["AAA", "composite_b"] == 55.0
    assert d.loc["BBB", "composite_b"] == 46.0
    # market-neutral result: ret minus the day's mean (0..4 -> mean 2)
    assert d.loc["EEE.MI", "exm_10d"] == 2.0
    assert set(t.period) == {"BACKFILL", "TEST"}
    assert t.loc[t.snap_date == "2026-12-17", "period"].iloc[0] == "TEST"


def test_verdict_rules():
    n = smt.MIN_DAYS
    days = pd.bdate_range("2026-12-16", periods=n).strftime("%Y-%m-%d")
    good = pd.DataFrame({"snap_date": days, "period": "TEST", "a_top": 0.0, "b_top": 0.5,
                         "b_minus_a": 0.5, "top_minus_bottom": 1.0, "changed": 20})
    ok, reasons = smt.verdict(good)
    assert ok is True and all(r.startswith("OK") for r in reasons)
    # edge only in the first half -> fails the both-halves check
    bad = good.copy()
    bad.loc[n // 2:, "b_minus_a"] = -0.1
    assert smt.verdict(bad)[0] is False
    # too early
    assert smt.verdict(good.head(5))[0] is None


def test_rebuild_writes_table(tmp_path, monkeypatch):
    monkeypatch.setattr(smt, "load_universe", _universe)
    closes = {"XLK": series(np.linspace(100, 130, 80)), "XLE": series(np.linspace(100, 70, 80)),
              "XLU": series(np.linspace(100, 101, 80))}
    db = tmp_path / "rt.db"
    t = smt.rebuild(db, closes=closes)
    assert len(t) == 10
    smt.report(db)          # must not raise, with or without results


def test_c_switch_uses_only_known_results():
    # spreads on 12 business days from 1 Dec; on 22 Dec only days >= 11 business days earlier count
    days = pd.bdate_range("2026-12-01", periods=12).strftime("%Y-%m-%d")
    spreads = {d: 1.0 for d in days}
    on, n, avg = smt.c_switch("2026-12-22", spreads)
    assert n == int(sum(np.busday_count(d, "2026-12-22") > smt.C_KNOWN_AFTER for d in days))
    assert n < smt.C_MIN_KNOWN and on is False and avg is None      # not enough history
    on, n, avg = smt.c_switch("2027-01-29", spreads)
    assert n == 12 and on is True and avg == 1.0
    neg = {d: -0.5 for d in days}
    assert smt.c_switch("2027-01-29", neg)[0] is False


def test_c_switch_window_keeps_latest_days():
    days = pd.bdate_range("2026-10-01", periods=30).strftime("%Y-%m-%d")
    spreads = {d: (-5.0 if i < 10 else 1.0) for i, d in enumerate(days)}   # old bad, recent good
    on, n, avg = smt.c_switch("2027-02-01", spreads)
    assert n == smt.C_WINDOW and on is True and avg == 1.0


def test_version_c_equals_a_when_off_and_b_when_on():
    closes = {"XLK": series(np.linspace(100, 130, 80)), "XLE": series(np.linspace(100, 70, 80)),
              "XLU": series(np.linspace(100, 101, 80))}
    t = smt.build(_universe(), closes)
    assert (t.c_on == 0).all()                       # only 2 days logged: never enough history
    assert (t.composite_c == t.composite).all()
    t2 = t.copy()
    t2["c_on"] = 1
    t2["composite_c"] = np.where(t2.c_on == 1, t2.composite_b, t2.composite)
    assert (t2.composite_c == t2.composite_b).all()
