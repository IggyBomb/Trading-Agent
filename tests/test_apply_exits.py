"""Tests for UI/exit_trade/apply_exits.py: in-memory database, fake prices, fake exits table.
No network, no AWS, and never the real scan_tracking.db."""
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "UI" / "exit_trade"))
sys.path.insert(0, str(ROOT / "UI" / "aws_loaders"))

import apply_exits as ax  # noqa: E402
import portfolio_human as ph  # noqa: E402
from test_portfolio_human import add, db, fake_fetch  # noqa: E402  (same fixtures)

NY = "America/New_York"
CLICK = "2026-11-05T15:42:07+00:00"          # = 10:42:07 in New York (EST)
NOW = pd.Timestamp("2026-11-05T16:30:00", tz="UTC")


def minute_bars(day="2026-11-05", start="09:30", end="16:00", tz=NY, minutes=1, base=100.0):
    """One bar per `minutes`, price rising 0.01 per bar, Open = n, Close = n + 0.005."""
    idx = pd.date_range(f"{day} {start}", f"{day} {end}", freq=f"{minutes}min", tz=tz, inclusive="left")
    open_ = pd.Series([base + 0.01 * i for i in range(len(idx))], index=idx)
    return pd.DataFrame({"Open": open_, "Close": open_ + 0.005})


class FakeStore:
    """Stands in for the exits table: same rules (a move only works from the expected status)."""

    def __init__(self, *items):
        self.rows = {i["trade_id"]: dict(i, history=[]) for i in items}
        self.log = []
        self.cancel_before_claim = set()

    def items(self):
        return [dict(r) for r in sorted(self.rows.values(), key=lambda r: r["requested_at"])]

    def move(self, item, from_status, to_status, extra=None, event=None):
        row = self.rows[item["trade_id"]]
        if item["trade_id"] in self.cancel_before_claim and to_status == "APPLYING":
            row["status"] = "CANCELLED"                      # the editor pressed Cancel meanwhile
        if row["status"] != from_status:
            return False
        row["status"] = to_status
        row.update(extra or {})
        self.log.append((item["trade_id"], from_status, to_status))
        return True


def exit_item(tid=1, ticker="AAA", at=CLICK, status="PENDING", **kw):
    return {"trade_id": tid, "ticker": ticker, "requested_at": at, "status": status,
            "by_name": "Andrea", "by_email": "a@example.com", **kw}


def portfolio():
    conn = db()
    add(conn, "2026-11-02", "AAA")
    ph.copy_new_buys(conn)
    return conn


def intraday(ticker, minutes):
    return minute_bars(minutes=minutes) if ticker == "AAA" else None


def run(store, conn, fetch=intraday, now=NOW, dry_run=False):
    return ax.apply(store, conn, fetch=fetch, daily_fetch=fake_fetch, now=now, dry_run=dry_run)


def trade(conn, tid=1):
    return conn.execute(f"SELECT * FROM {ph.TABLE} WHERE id = ?", (tid,)).fetchone()


# ------------------------------------------------------------------ the price at the click
CLICK_TS = pd.Timestamp(CLICK)


def at(hhmm, day="2026-11-05"):
    return pd.Timestamp(f"{day} {hhmm}", tz=NY)


def test_price_is_the_close_of_the_bar_that_holds_the_click():
    bars = minute_bars()
    state, price, when = ax.price_at(bars, CLICK_TS, 1, NOW)
    assert state == "ok" and price == bars.loc[at("10:42"), "Close"]   # 15:42 UTC = 10:42 New York
    assert when == at("10:43") and when > CLICK_TS                    # the end of that minute: after the click


def test_without_a_bar_in_that_minute_it_uses_the_open_of_the_next_one():
    bars = minute_bars().drop(at("10:42"))
    state, price, when = ax.price_at(bars, CLICK_TS, 1, NOW)
    assert state == "ok" and when == at("10:43") and price == bars.loc[at("10:43"), "Open"]


def test_never_uses_a_price_from_before_the_click():
    """Bug 1: Yahoo is a few minutes behind (newest bar 10:35, click 10:42). The old code took
    the 10:35 price; now it waits for a price from after the click."""
    bars = minute_bars(end="10:36")
    assert ax.price_at(bars, CLICK_TS, 1, CLICK_TS + pd.Timedelta(minutes=3))[0] == "wait"


def test_waits_while_the_clicked_minute_is_still_forming():
    bars = minute_bars(end="10:43")                          # the newest bar IS the click's minute
    assert ax.price_at(bars, CLICK_TS, 1, CLICK_TS + pd.Timedelta(minutes=2))[0] == "wait"


def test_a_click_in_the_last_minute_uses_the_closing_trade():
    click = at("15:59:30")
    state, price, when = ax.price_at(minute_bars(), click, 1, click + pd.Timedelta(minutes=40))
    assert state == "ok" and when == at("16:00") and price == minute_bars().loc[at("15:59"), "Close"]


def test_a_long_gap_after_the_click_has_no_price():
    bars = minute_bars().drop(pd.date_range(at("10:42"), at("10:55"), freq="1min"))
    assert ax.price_at(bars, CLICK_TS, 1, NOW)[0] == "none"   # next trade 13+ minutes later


def test_waits_when_the_data_has_not_reached_the_click():
    bars = minute_bars(end="10:20")                          # newest bar is 22 min before the click
    assert ax.price_at(bars, CLICK_TS, 1, NOW)[0] == "wait"


def test_stops_waiting_after_three_hours():
    bars = minute_bars(end="10:20")
    assert ax.price_at(bars, CLICK_TS, 1, CLICK_TS + pd.Timedelta(hours=4))[0] == "none"


def test_a_day_with_no_trading_has_no_price():
    other_day = minute_bars(day="2026-11-04")                # yesterday only; nothing on the 5th
    later = minute_bars(day="2026-11-06")
    assert ax.price_at(pd.concat([other_day, later]), CLICK_TS, 1, NOW + pd.Timedelta(days=2))[0] == "none"


def test_a_click_before_the_first_bar_has_no_price():
    assert ax.price_at(minute_bars(day="2026-11-06"), CLICK_TS, 1, NOW)[0] == "none"


def test_no_data_at_all_is_an_error_not_a_rejection():
    assert ax.price_at(None, CLICK_TS, 1, NOW)[0] == "error"


def test_five_minute_bars_use_the_close_of_the_five_minute_bucket():
    bars = minute_bars(minutes=5)
    state, price, when = ax.price_at(bars, CLICK_TS, 5, NOW)
    assert state == "ok" and when == at("10:45") and price == bars.loc[at("10:40"), "Close"]


# ---------------------------------------------------------------------------- applying
def test_a_pending_exit_closes_the_trade_at_the_clicked_minute():
    conn, store = portfolio(), FakeStore(exit_item())
    assert run(store, conn)["applied"] == 1
    t = trade(conn)
    assert t["status"] == "CLOSED" and t["exit_date"] == "2026-11-05"
    assert t["exit_price"] == pytest.approx(minute_bars().loc[at("10:42"), "Close"].item(), abs=1e-6)
    assert "EXIT TRADE by Andrea at 10:42 (1-minute bar)" in t["exit_note"]
    assert CLICK in t["exit_note"]                            # the marker used to recover a half-done run
    assert store.rows[1]["status"] == "APPLIED"
    assert store.rows[1]["exit_price"] == t["exit_price"] and store.rows[1]["exit_day"] == "2026-11-05"
    assert store.log == [(1, "PENDING", "APPLYING"), (1, "APPLYING", "APPLIED")]


def test_a_failed_final_update_is_logged_not_silent(caplog):
    """Bug 2 (laptop side): if the request was changed while being applied, the APPLIED write
    fails. The trade is still closed; the log must say the record could not be updated."""
    class Changed(FakeStore):
        def move(self, item, from_status, to_status, extra=None, event=None):
            return False if to_status == "APPLIED" else super().move(item, from_status, to_status, extra, event)
    conn, store = portfolio(), Changed(exit_item())
    run(store, conn)
    assert trade(conn)["status"] == "CLOSED"
    assert "could not be marked APPLIED" in caplog.text


def test_the_return_is_calculated_from_that_price():
    conn = portfolio()
    run(FakeStore(exit_item()), conn)
    t = trade(conn)
    assert t["pct"] == pytest.approx((t["exit_price"] / t["entry_price"] - 1) * 100, abs=0.01)


def test_an_already_closed_trade_is_rejected_and_untouched():
    conn = portfolio()
    ph.close_position(conn, 1, 105.0, "2026-11-04", "by hand", fetch=fake_fetch)
    store = FakeStore(exit_item())
    assert run(store, conn)["rejected"] == 1
    assert trade(conn)["exit_price"] == 105.0 and trade(conn)["exit_note"] == "by hand"
    assert store.rows[1]["status"] == "REJECTED" and "already closed" in store.rows[1]["result_note"]


def test_an_unknown_trade_is_rejected():
    store = FakeStore(exit_item(tid=99))
    assert run(store, portfolio())["rejected"] == 1 and store.rows[99]["status"] == "REJECTED"


def test_a_price_that_is_not_there_yet_leaves_the_request_pending():
    conn, store = portfolio(), FakeStore(exit_item())
    done = run(store, conn, fetch=lambda t, m: minute_bars(end="10:20"))
    assert done["waiting"] == 1 and store.rows[1]["status"] == "PENDING" and store.log == []
    assert trade(conn)["status"] == "OPEN"


def test_yahoo_returning_nothing_leaves_it_pending():
    conn, store = portfolio(), FakeStore(exit_item())
    assert run(store, conn, fetch=lambda t, m: None)["waiting"] == 1
    assert store.rows[1]["status"] == "PENDING" and trade(conn)["status"] == "OPEN"


def test_a_holiday_rejects_the_request_and_the_trade_stays_open():
    conn, store = portfolio(), FakeStore(exit_item())
    data = pd.concat([minute_bars(day="2026-11-04"), minute_bars(day="2026-11-06")])
    assert run(store, conn, fetch=lambda t, m: data, now=NOW + pd.Timedelta(days=2))["rejected"] == 1
    assert "holiday" in store.rows[1]["result_note"] and trade(conn)["status"] == "OPEN"


def test_a_click_cancelled_while_pricing_is_left_alone():
    conn, store = portfolio(), FakeStore(exit_item())
    store.cancel_before_claim.add(1)
    assert run(store, conn)["skipped"] == 1
    assert trade(conn)["status"] == "OPEN" and store.rows[1]["status"] == "CANCELLED"


def test_an_exit_date_before_the_entry_is_rejected_by_close_position():
    conn = portfolio()
    conn.execute(f"UPDATE {ph.TABLE} SET entry_date = '2026-12-01'")
    store = FakeStore(exit_item())
    assert run(store, conn)["rejected"] == 1
    assert "before the entry date" in store.rows[1]["result_note"] and trade(conn)["status"] == "OPEN"


def test_an_unexpected_failure_puts_the_request_back(monkeypatch):
    conn, store = portfolio(), FakeStore(exit_item())
    monkeypatch.setattr(ph, "close_position", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert run(store, conn)["waiting"] == 1
    assert store.rows[1]["status"] == "PENDING" and trade(conn)["status"] == "OPEN"


def test_dry_run_prices_but_changes_nothing():
    conn, store = portfolio(), FakeStore(exit_item())
    assert run(store, conn, dry_run=True)["skipped"] == 1
    assert trade(conn)["status"] == "OPEN" and store.rows[1]["status"] == "PENDING" and store.log == []


def test_only_pending_requests_are_touched():
    conn = portfolio()
    store = FakeStore(exit_item(status="CANCELLED"), exit_item(tid=2, status="APPLIED"))
    assert not any(run(store, conn).values()) and store.log == []


def test_a_request_a_week_old_uses_five_minute_bars():
    conn, store = portfolio(), FakeStore(exit_item())
    asked = []
    done = run(store, conn, now=NOW + pd.Timedelta(days=10), fetch=lambda t, m: asked.append(m) or intraday(t, m))
    assert asked == [5] and done["applied"] == 1 and "5-minute bar" in trade(conn)["exit_note"]


def test_a_request_older_than_the_data_is_rejected():
    store = FakeStore(exit_item())
    assert run(store, portfolio(), now=NOW + pd.Timedelta(days=90))["rejected"] == 1


# ---------------------------------------------------------- recovering from a half-done run
def test_applying_with_a_closed_trade_is_marked_applied():
    conn = portfolio()
    ph.close_position(conn, 1, 101.0, "2026-11-05", f"EXIT TRADE by Andrea [exit-req {CLICK}]", fetch=fake_fetch)
    store = FakeStore(exit_item(status="APPLYING"))
    assert run(store, conn)["applied"] == 1 and store.rows[1]["status"] == "APPLIED"
    assert trade(conn)["exit_price"] == 101.0                # not closed a second time


def test_applying_with_an_open_trade_goes_back_to_pending_and_is_then_applied():
    conn, store = portfolio(), FakeStore(exit_item(status="APPLYING"))
    run(store, conn)
    assert store.rows[1]["status"] == "APPLIED" and trade(conn)["status"] == "CLOSED"
    assert store.log[0] == (1, "APPLYING", "PENDING")


# ---------------------------------------------------------------- the DynamoDB attribute format
def test_dynamodb_attributes_round_trip():
    item = {"trade_id": 29, "ticker": "FOXA", "prov_pct": 3.1, "n": None, "ok": True,
            "history": [{"at": "x", "action": "REQUESTED"}]}
    assert {k: ax._py(ax._av(v)) for k, v in item.items()} == item
    assert ax._av(29) == {"N": "29"} and ax._py({"N": "29"}) == 29 and ax._py({"N": "3.10"}) == 3.1
