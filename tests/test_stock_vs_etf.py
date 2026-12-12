"""Unit tests for "tests/running tests/stock move vs etf/stock_vs_etf_test.py" (running test, 2026-12-08)."""
import importlib.util
import sqlite3
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
_path = ROOT / "tests" / "running tests" / "stock move vs etf" / "stock_vs_etf_test.py"   # folder names have spaces
_spec = importlib.util.spec_from_file_location("stock_vs_etf_test", _path)
sve = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sve)


def bars(closes, start="2026-09-01"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Adj Close": c})


def walk(n, seed, start="2026-09-01"):
    rng = np.random.default_rng(seed)
    return bars(100 * np.cumprod(1 + rng.normal(0, 0.01, n)), start)


def test_etf_for_regions():
    assert sve.etf_for("GEHC", "Healthcare") == ("XLV", "US")
    assert sve.etf_for("LDO.MI", "Industrials") == ("EXH4.DE", "EU")
    assert sve.etf_for("IMB.L", "Consumer Defensive") == ("EXH3.DE", "EU")
    assert sve.etf_for("RACE.MI", "Consumer Cyclical") == (None, "EU")       # no EU ETF in the map
    assert sve.etf_for("PETR4.SA", "Energy") == (None, "OTHER")


def test_corr_groups_fixed_cut_points():
    assert sve.corr_group(0.10) == "LOOSE" and sve.corr_group(0.469) == "LOOSE"
    assert sve.corr_group(0.47) == "MIDDLE" and sve.corr_group(0.72) == "MIDDLE"
    assert sve.corr_group(0.721) == "CLOSE"
    assert sve.corr_group(None) is None and sve.corr_group(float("nan")) is None


def test_corr_identical_and_opposite():
    e = walk(80, 1)["Adj Close"]
    snap = e.index[-1] + pd.Timedelta(days=1)
    assert sve.etf_corr(e, e, snap, 60) == 1.0
    assert sve.etf_corr(e, 200 - e, snap, 20) < -0.9


def test_corr_uses_only_closes_before_snap_date():
    s, e = walk(80, 2)["Adj Close"], walk(80, 3)["Adj Close"]
    snap = s.index[70]
    before = sve.etf_corr(s, e, snap, 60)
    s2 = s.copy()
    s2.iloc[70:] = s2.iloc[70:] * 1.5            # a jump on and after the snap day changes nothing
    assert sve.etf_corr(s2, e, snap, 60) == before


def test_corr_needs_enough_history():
    s, e = walk(40, 4)["Adj Close"], walk(40, 5)["Adj Close"]
    snap = s.index[-1] + pd.Timedelta(days=1)
    assert sve.etf_corr(s, e, snap, 60) is None
    assert sve.etf_corr(s, e, snap, 20) is not None
    assert sve.etf_corr(None, e, snap, 20) is None


def test_outcome_forward_and_excess():
    stock = bars([100 + i for i in range(25)], "2026-11-02")      # +1 per day
    etf = bars([50] * 25, "2026-11-02")
    spx = bars([1000 + 10 * i for i in range(25)], "2026-11-02")  # +1% per day
    out = sve.outcome(stock, etf, spx, "2026-11-02")
    assert out["d0_date"] == "2026-11-02" and out["bars_after"] == 24
    assert out["ret_1d"] == 1.0 and out["etf_1d"] == 0.0 and out["ex_etf_1d"] == 1.0
    assert out["ret_10d"] == 10.0 and out["spx_10d"] == 10.0 and out["ex_spx_10d"] == 0.0
    assert out["complete"] == 1


def test_outcome_incomplete_and_holiday():
    stock = bars([100, 101, 102], "2026-11-25").drop(pd.Timestamp("2026-11-26"))   # Thanksgiving
    out = sve.outcome(stock, None, None, "2026-11-26")
    assert out["d0_date"] == "2026-11-25" and out["ret_1d"] == 2.0
    assert out["complete"] == 0 and "ret_5d" not in out


def test_log_update_report_end_to_end(tmp_path, monkeypatch, capsys):
    # fake universe log: two days, a US name that copies its ETF and one that moves on its own
    udb = tmp_path / "universe_log.db"
    u = sqlite3.connect(udb)
    u.execute("CREATE TABLE universe_daily (snap_date TEXT, ticker TEXT, sector TEXT)")
    rows = [(d, t, "Healthcare") for d in ("2026-12-07", "2026-12-08") for t in ("COPY", "OWN")]
    rows += [("2026-12-08", "PETR4.SA", "Energy")]                 # other market: skipped
    u.executemany("INSERT INTO universe_daily VALUES (?,?,?)", rows)
    u.commit(); u.close()
    tdb = tmp_path / "scan_tracking.db"
    t = sqlite3.connect(tdb)
    t.execute("CREATE TABLE scan_tracking_bubble_watch (scan_date TEXT, ticker TEXT, final_verdict TEXT)")
    t.execute("INSERT INTO scan_tracking_bubble_watch VALUES ('2026-12-08','OWN','BUY — REDUCED (50%)')")
    t.commit(); t.close()
    hist = tmp_path / "hist"                      # dated scan copy: holds the repeated WAIT the tracker skips
    hist.mkdir()
    (hist / "scan_test_group_2026-12-08.json").write_text(
        '{"scan_date": "2026-12-08", "candidates": [{"ticker": "COPY", "final_verdict": "WAIT"}],'
        ' "rescued_candidates": []}', encoding="utf-8")
    monkeypatch.setattr(sve, "UNIVERSE_DB", udb)
    monkeypatch.setattr(sve, "TRACKING_DB", tdb)
    monkeypatch.setattr(sve, "SCAN_HISTORY_DIR", hist)

    n = 130                                                          # Aug 2026 .. late Jan 2027
    etf = walk(n, 10, "2026-08-03")
    own = walk(n, 11, "2026-08-03")
    px = {"XLV": etf, "COPY": etf.copy(), "OWN": own, "^GSPC": walk(n, 12, "2026-08-03")}
    conn = sve.open_db(tmp_path / "running_tests.db")
    now = datetime(2026, 12, 31, 23, 0)
    assert sve.log_new_days(conn, px=px, now=now) == 4
    got = dict(conn.execute("SELECT ticker || snap_date, corr_group FROM stock_vs_etf").fetchall())
    assert got["COPY2026-12-08"] == "CLOSE" and got["OWN2026-12-08"] == "LOOSE"
    periods = dict(conn.execute("SELECT snap_date, period FROM stock_vs_etf").fetchall())
    assert periods == {"2026-12-07": "BACKFILL", "2026-12-08": "TEST"}
    assert sve.log_new_days(conn, px=px, now=now) == 0                  # days already logged

    sve.update(conn, px=px, now=now)
    r = conn.execute("SELECT scan_verdict, ex_etf_1d, complete FROM stock_vs_etf "
                     "WHERE ticker='OWN' AND snap_date='2026-12-08'").fetchone()
    assert r[0] == "BUY" and r[1] is not None and r[2] == 1
    c = conn.execute("SELECT ex_etf_10d, scan_verdict FROM stock_vs_etf "
                     "WHERE ticker='COPY' AND snap_date='2026-12-08'").fetchone()
    assert c[0] == 0.0                                                   # a copy of its ETF: no excess
    assert c[1] == "WAIT"                                                # from the dated scan copy

    sve.report(conn, 10)
    out = capsys.readouterr().out
    assert "LOOSE minus CLOSE" in out and "NOT YET: 1 of 20" in out
    conn.close()
