"""Unit tests for portfolio_human/portfolio_human.py (in-memory DB, fake prices, no network)."""
import pandas as pd
import pytest

import portfolio_human as ph


def bars(closes, start="2026-11-02"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c})


PRICES = {
    "AAA": bars([100, 102, 104, 103, 110]),          # 2026-11-02 .. 2026-11-06
    "BBB": bars([50, 49, 48, 47, 46]),
    ph.SPX: bars([1000, 1001, 1002, 1003, 1010]),
}


def fake_fetch(tickers, start):
    return {t: PRICES[t] for t in set(tickers) | {ph.SPX} if t in PRICES}


def db():
    conn = ph.open_db(":memory:")
    conn.execute(f"""CREATE TABLE {ph.SOURCE_TABLE} (scan_date TEXT, ticker TEXT, selection_group TEXT,
        strategy_type TEXT, sector TEXT, final_verdict TEXT, entry REAL, stop REAL, target REAL,
        expected_close_date TEXT, sp500_entry_close REAL, outcome TEXT, exit_date TEXT,
        exit_price REAL, gain_pct REAL)""")
    return conn


def add(conn, day, ticker, verdict="BUY — REDUCED (50%)", entry=100.0, outcome=None, gain=None):
    conn.execute(f"INSERT INTO {ph.SOURCE_TABLE} VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (day, ticker, "HIGH", "SWING", "Tech", verdict, entry, 90.0, 120.0, "2026-11-20",
                  1000.0, outcome, None, None, gain))


def test_copies_only_buys_all_open_and_only_once():
    conn = db()
    add(conn, "2026-11-02", "AAA", outcome="TARGET_HIT", gain=7.0)   # closed by the system ...
    add(conn, "2026-11-02", "BBB", verdict="WAIT")
    add(conn, "2026-11-02", "CCC", verdict="PASS")
    assert ph.copy_new_buys(conn) == [("2026-11-02", "AAA", "OPEN")]  # ... but OPEN here
    assert ph.copy_new_buys(conn) == []                                # idempotent


def test_second_buy_of_a_held_ticker_is_skipped():
    conn = db()
    add(conn, "2026-11-02", "AAA")
    add(conn, "2026-11-04", "AAA")
    assert [a[2] for a in ph.copy_new_buys(conn)] == ["OPEN", "SKIPPED_ALREADY_OPEN"]


def test_sync_marks_open_rows_and_copies_the_system_result():
    conn = db()
    add(conn, "2026-11-02", "AAA", outcome="TARGET_HIT", gain=7.0)
    ph.sync(conn, fetch=fake_fetch)
    r = conn.execute(f"SELECT * FROM {ph.TABLE}").fetchone()
    assert r["status"] == "OPEN" and r["last_price"] == 110.0 and r["pct"] == 10.0
    assert r["sp500_pct"] == 1.0 and r["vs_sp500_pts"] == 9.0
    assert r["best_price"] == 111.1 and r["worst_price"] == 100.98      # after the entry day only
    assert r["system_outcome"] == "TARGET_HIT" and r["system_pct"] == 7.0


def test_close_with_price_and_with_that_days_close():
    conn = db()
    add(conn, "2026-11-02", "AAA")
    add(conn, "2026-11-02", "BBB", entry=50.0)
    ph.sync(conn, fetch=fake_fetch)
    r = ph.close_position(conn, "AAA", 105.0, "2026-11-04", "took profit", fetch=fake_fetch)
    assert (r["status"], r["exit_price"], r["pct"], r["sp500_pct"]) == ("CLOSED", 105.0, 5.0, 0.2)
    r = ph.close_position(conn, "bbb", None, "2026-11-05", fetch=fake_fetch)   # no price -> close
    assert r["exit_price"] == 47.0 and r["pct"] == -6.0
    ph.sync(conn, fetch=fake_fetch)                    # a later sync keeps the realised result
    r = conn.execute(f"SELECT * FROM {ph.TABLE} WHERE ticker='AAA'").fetchone()
    assert r["pct"] == 5.0 and r["last_price"] == 105.0


def test_close_rejects_a_date_before_entry_and_unknown_tickers():
    conn = db()
    add(conn, "2026-11-04", "AAA")
    ph.copy_new_buys(conn)
    with pytest.raises(SystemExit):
        ph.close_position(conn, "AAA", 105.0, "2026-11-03", fetch=fake_fetch)
    with pytest.raises(SystemExit):
        ph.close_position(conn, "ZZZ", 105.0, fetch=fake_fetch)


def test_set_entry_uses_your_fill_and_reopen_undoes_a_close():
    conn = db()
    add(conn, "2026-11-02", "AAA")
    ph.sync(conn, fetch=fake_fetch)
    ph.set_entry(conn, "AAA", 102.0, "2026-11-03", fetch=fake_fetch)
    r = conn.execute(f"SELECT * FROM {ph.TABLE}").fetchone()
    assert (r["entry_source"], r["entry_price"], r["entry_date"]) == ("MANUAL", 102.0, "2026-11-03")
    assert r["sp500_entry"] == 1001.0 and r["pct"] == round((110 / 102 - 1) * 100, 2)
    ph.close_position(conn, r["id"], 104.0, "2026-11-05", fetch=fake_fetch)
    ph.reopen(conn, "AAA")
    r = conn.execute(f"SELECT * FROM {ph.TABLE}").fetchone()
    assert r["status"] == "OPEN" and r["exit_price"] is None


def test_ambiguous_ticker_asks_for_the_id():
    conn = db()
    add(conn, "2026-11-02", "AAA")
    ph.copy_new_buys(conn)
    ph.close_position(conn, "AAA", 104.0, "2026-11-05", fetch=fake_fetch)
    add(conn, "2026-11-05", "AAA")
    ph.copy_new_buys(conn)                              # a new BUY after you closed -> new row
    with pytest.raises(SystemExit):
        ph.set_entry(conn, "AAA", 101.0, fetch=fake_fetch)   # CLOSED + OPEN row -> use the id


# ---- Yahoo's empty bars (2026-12-15: every US stock and the S&P had no prices that day) ----
class _FakeYF:
    def __init__(self, quote):
        self.quote = quote

    def Ticker(self, t):
        q = self.quote
        return type("T", (), {"fast_info": q})()


Q = {"lastPrice": 47.80, "open": 48.40, "dayHigh": 48.60, "dayLow": 47.70}
NAN = float("nan")


def test_empty_session_bar_is_filled_from_the_quote():
    df = bars([48.0, 48.5, NAN])                                    # 11-02, 11-03, 11-04 empty
    out = ph.fill_empty_last_bar("VZ", df, _FakeYF(Q), "2026-11-04")
    assert out["Close"].iloc[-1] == 47.80
    assert (out["Open"].iloc[-1], out["High"].iloc[-1], out["Low"].iloc[-1]) == (48.40, 48.60, 47.70)
    assert out["Close"].iloc[:2].tolist() == [48.0, 48.5]          # earlier bars untouched
    assert pd.isna(df["Close"].iloc[-1])                            # the input is not modified


def test_empty_bar_for_today_before_the_open_is_dropped():
    # 16 Dec 10:00 Irish: Yahoo lists empty 15 Dec and 16 Dec bars; the quote is the 15 Dec close
    df = bars([48.0, 48.5, NAN, NAN])                               # 11-02 .. 11-05
    out = ph.fill_empty_last_bar("VZ", df, _FakeYF(Q), "2026-11-04")
    assert out.index[-1] == pd.Timestamp("2026-11-04") and out["Close"].iloc[-1] == 47.80
    assert len(out) == 3


def test_missing_session_row_is_added():
    df = bars([48.0, 48.5, NAN])                                    # empty 11-04, quote for 11-05
    out = ph.fill_empty_last_bar("VZ", df, _FakeYF(Q), "2026-11-05")
    assert out.index[-1] == pd.Timestamp("2026-11-05") and out["Close"].iloc[-1] == 47.80
    assert pd.isna(out["Close"].iloc[-2])                           # dropped later, as before


def test_left_alone_without_a_reason_to_fill():
    full = bars([48.0, 48.5])
    assert ph.fill_empty_last_bar("VZ", full, _FakeYF(Q), "2026-11-03") is full
    empty_last = bars([48.0, NAN])
    assert ph.fill_empty_last_bar("VZ", empty_last, _FakeYF(Q), None) is empty_last
    for q in ({}, {"lastPrice": NAN}, {"lastPrice": 0}):
        out = ph.fill_empty_last_bar("VZ", empty_last, _FakeYF(q), "2026-11-03")
        assert pd.isna(out["Close"].iloc[-1])
