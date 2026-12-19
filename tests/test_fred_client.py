"""pipeline/fred_client.py: API first, public CSV second, and never the key on screen."""
import json
import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import repo_paths  # noqa: F401,E402

import fred_client as fc  # noqa: E402
import macro_regime_classifier as mrc  # noqa: E402

API = {"observations": [{"date": "2026-11-02", "value": "4.1"}, {"date": "2026-11-03", "value": "."}, {"date": "2026-11-04", "value": "4.2"}]}
CSV = "observation_date,DGS10\n2026-11-02,4.1\n2026-11-03,\n2026-11-04,4.2\n"


class Answer:
    def __init__(self, text="", payload=None):
        self.text, self.payload = text, payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


@pytest.fixture
def web(monkeypatch):
    """Fake internet: web.down = set of closed doors, web.calls = doors tried."""
    import requests

    class Web:
        down, calls = set(), []

    Web.down, Web.calls = set(), []

    def get(url, params=None, **_):
        door = "api" if "api." in url else "csv"
        Web.calls.append(door)
        if door in Web.down:
            raise requests.ConnectionError(f"{url}?api_key={(params or {}).get('api_key')}")
        return Answer(payload=API) if door == "api" else Answer(text=CSV)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(fc.time, "sleep", lambda s: None)
    monkeypatch.setattr(fc, "_failed_in_a_row", {})
    monkeypatch.setenv("FRED_API_KEY", "SECRET")
    return Web


def test_api_first(web):
    s = fc.fetch_fred("DGS10", "2026-11-01")
    assert list(s) == [4.1, 4.2] and web.calls == ["api"]


def test_csv_when_api_is_down_and_key_never_printed(web, capsys):
    web.down = {"api"}
    assert list(fc.fetch_fred("DGS10", "2026-11-01")) == [4.1, 4.2]
    assert web.calls == ["api", "api", "csv"]
    assert "SECRET" not in capsys.readouterr().out


def test_without_key_uses_csv(web, monkeypatch):
    monkeypatch.delenv("FRED_API_KEY")
    assert len(fc.fetch_fred("DGS10", "2026-11-01")) == 2 and web.calls == ["csv"]


def test_none_when_both_are_down(web):
    web.down = {"api", "csv"}
    assert fc.fetch_fred("DGS10", "2026-11-01") is None


def test_stops_knocking_when_fred_is_down(web):
    web.down = {"api", "csv"}
    for sid in ("A", "B", "C", "D"):
        assert fc.fetch_fred(sid, "2026-11-01") is None
    assert len(web.calls) == 8          # two series x two doors x two tries, then silence


def test_csv_down_like_2026_12_19_still_gives_cpi(web):
    web.down = {"csv"}
    assert mrc.fetch_fred("CPIAUCSL", "2026-11-01") is not None


def _saved(tmp_path, days_old, cpi=3.9):
    p = tmp_path / "macro_regime.json"
    month = (datetime.today() - timedelta(days=days_old)).strftime("%Y-%m-%d")
    p.write_text(json.dumps({"cpi_yoy": cpi, "cpi_month": month}))
    return str(p), month


def test_last_known_cpi(tmp_path):
    p, month = _saved(tmp_path, 60)
    assert mrc.last_known_cpi(p) == (3.9, month)
    assert mrc.last_known_cpi(_saved(tmp_path, 130)[0]) == (None, None)
    assert mrc.last_known_cpi(_saved(tmp_path, 60, None)[0]) == (None, None)
    assert mrc.last_known_cpi(str(tmp_path / "nope.json")) == (None, None)
