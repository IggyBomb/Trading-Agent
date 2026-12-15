# test_fundamental_currency.py -- the pence fix in pipeline/fundamental_agent.py
# (2026-12-15). London prices come in pence ("GBp") while Yahoo's EPS and book
# value are in pounds, so UK P/E used to come out ~100x too high.
# All tests are offline: no yfinance calls.

import pytest

import fundamental_agent as fa


def test_pence_become_pounds():
    assert fa._to_major(1966.5, "GBp") == pytest.approx(19.665)
    assert fa._to_major(1966.5, "GBX") == pytest.approx(19.665)


def test_other_currencies_unchanged():
    assert fa._to_major(26.25, "EUR") == 26.25
    assert fa._to_major(332.67, "USD") == 332.67
    assert fa._to_major(10.0, None) == 10.0
    assert fa._to_major(None, "GBp") is None


def _raw(**kw):
    base = {"price": None, "trailing_eps": None, "forward_eps": None,
            "book_value": None, "enterprise_value": None, "ebitda": None,
            "net_income": None, "total_revenue": None, "total_debt": None,
            "equity": None, "free_cashflow_yahoo": None, "earnings_growth_yahoo": None}
    base.update(kw)
    return base


def test_compute_ratios_uses_major_unit_price():
    # TSCO.L-style: 450p price, EPS 0.2467 GBP -> P/E 18.24, not 1,824
    r = fa.compute_ratios(_raw(price=450.0, price_major=4.50, trailing_eps=0.2467,
                               book_value=1.5))
    assert r["pe"] == pytest.approx(4.50 / 0.2467, abs=0.01)
    assert r["pb"] == pytest.approx(3.0)


def test_compute_ratios_falls_back_without_major_price():
    assert fa.compute_ratios(_raw(price=100.0, trailing_eps=5.0))["pe"] == 20.0
