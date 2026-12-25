"""portfolio_eur: the Trades tab's "Our portfolio" view (2026-12-25).
Each trade is worth EUR 1,000 at entry; the result is booked gains plus open trades at the day's
close, and the % is that result over EUR 10,000."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI" / "dashboard"))
import server  # noqa: E402


def _setup():
    rows = [
        {"id": 1, "ticker": "AAA", "entry_date": "2026-11-02", "status": "CLOSED", "ccy": "USD"},
        {"id": 2, "ticker": "BBB", "entry_date": "2026-11-03", "status": "OPEN", "ccy": "EUR"},
        {"id": 3, "ticker": "CCC", "entry_date": "2026-11-05", "status": "OPEN", "ccy": "USD"},  # no price at all
    ]
    trades = {
        1: {"_e0": 100.0, "_e1": 110.0, "_end": "2026-11-04", "closed": True},
        2: {"_e0": 50.0, "_e1": 55.0, "_end": "2026-11-05", "closed": False},
        3: {"_e0": None, "_e1": None, "_end": "2026-11-05", "closed": False},
    }
    closes = {
        "AAA": {"2026-11-02": 101.0, "2026-11-03": 104.0, "2026-11-04": 108.0, "2026-11-05": 90.0},
        "BBB": {"2026-11-03": 49.0, "2026-11-04": 52.5, "2026-11-05": 55.0},
    }
    days = ["2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]

    def price_on(r, d):
        c = closes.get(r["ticker"], {})
        k = [x for x in sorted(c) if x <= d]
        return c[k[-1]] if k else None
    return rows, trades, days, price_on


def test_daily_euro_result_books_closed_trades_and_marks_open_ones():
    rows, trades, days, price_on = _setup()
    p = server.portfolio_eur(rows, trades, days, price_on)
    assert p["slot"] == 1000 and p["capital"] == 10000 and p["start"] == "2026-11-02"
    by = {x["date"]: x for x in p["series"]}
    assert "2026-10-30" not in by                                   # nothing before the first entry
    assert by["2026-11-02"]["eur"] == 10.0 and by["2026-11-02"]["n"] == 1      # AAA 101/100
    assert by["2026-11-03"]["eur"] == 40.0 - 20.0                   # AAA +40, BBB 49/50 -20
    d4 = by["2026-11-04"]                                           # AAA closed at its exit price 110
    assert d4["real"] == 100.0 and d4["open"] == 50.0 and d4["eur"] == 150.0
    assert d4["closed"] == ["AAA"] and d4["closed_n"] == 1 and d4["n"] == 1
    d5 = by["2026-11-05"]                                           # AAA stays at +100, not the later 90
    assert d5["real"] == 100.0 and d5["open"] == 100.0 and d5["closed"] == []
    assert d5["pct"] == 2.0                                         # EUR 200 of EUR 10,000
    assert p["peak_n"] == 2 and p["open_n"] == 1 and p["closed_n"] == 1


def test_trade_without_entry_price_is_left_out_and_empty_input():
    rows, trades, days, price_on = _setup()
    p = server.portfolio_eur(rows, trades, days, price_on)
    assert all("CCC" not in x["opened"] for x in p["series"])
    e = server.portfolio_eur([], {}, days, price_on)
    assert e["series"] == [] and e["start"] is None and e["peak_n"] == 0


def test_missing_close_counts_the_open_trade_at_cost():
    rows, trades, days, _ = _setup()
    p = server.portfolio_eur(rows[1:2], trades, days, lambda r, d: None)
    assert all(x["eur"] == 0.0 for x in p["series"])
