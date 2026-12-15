"""Unit tests for tests/scoreboard/ (rules scoreboard + market phase, 2026-12-15).
Lives in tests/scoreboard/ with the code; pytest from the repo root collects it.
Offline: synthetic prices and rows, no Yahoo calls, no real databases."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent          # tests/scoreboard/
sys.path.insert(0, str(HERE))
import market_phase as mp  # noqa: E402
import scoreboard as sb  # noqa: E402


# ---------------------------------------------------------------- market phase
def _closes(index_path, n=320):
    idx = pd.bdate_range("2025-01-01", periods=n)
    c = pd.DataFrame(index=idx)
    c["^GSPC"] = index_path
    for t in ["XLU", "XLP", "XLV", "XLK", "XLY", "XLI"]:
        c[t] = 100.0
    c["^VIX"] = 15.0
    return c


def test_steady_rise_is_uptrend():
    p = mp.classify(_closes(np.linspace(100, 160, 320)), "US")
    assert p.phase.iloc[-1] == "UPTREND"
    assert not p.defensive.iloc[-1] and not p.vix_high.iloc[-1]
    assert p.label.iloc[-1] == "UPTREND"


def test_steady_fall_is_downtrend():
    p = mp.classify(_closes(np.linspace(160, 100, 320)), "US")
    assert p.phase.iloc[-1] == "DOWNTREND"


def test_back_and_forth_is_choppy():
    zig = 100 + 3 * np.sin(np.arange(320) * 1.3)          # lots of movement, no net progress
    p = mp.classify(_closes(zig), "US")
    assert p.phase.iloc[-1] == "CHOPPY"
    assert p.er.iloc[-1] < mp.ER_CHOPPY


def test_defensive_overlay_and_vix():
    c = _closes(np.linspace(100, 160, 320))
    c.loc[c.index[-30]:, "XLU"] = np.linspace(100, 110, 30)   # defensives +10% over the last month
    c["^VIX"] = 25.0
    p = mp.classify(c, "US")
    assert p.defensive.iloc[-1] and p.vix_high.iloc[-1]
    assert p.label.iloc[-1] == "UPTREND +DEF"


def test_phase_before_uses_previous_session():
    t = pd.DataFrame({"date": ["2026-12-10", "2026-12-11"], "region": "US", "label": ["CHOPPY", "UPTREND"]})
    assert mp.phase_before(t, "US", "2026-12-11") == "CHOPPY"
    assert mp.phase_before(t, "US", "2026-12-12") == "UPTREND"
    assert mp.phase_before(t, "EU", "2026-12-12") is None


# ---------------------------------------------------------------- scoreboard
def _rows(rule, edges, oos=1, closed=1, group="CALM", start="2027-01-04"):
    d = pd.bdate_range(start, periods=len(edges)).strftime("%Y-%m-%d")
    return pd.DataFrame({"rule": rule, "event_date": d, "ticker": "X", "group": group, "region": "US",
                         "champion": 0.0, "challenger": np.asarray(edges, float), "edge": np.asarray(edges, float),
                         "challenger_traded": 1, "closed": closed, "oos": oos, "phase": "CHOPPY"})


def test_region_of():
    assert sb.region_of("LDO.MI") == "EU" and sb.region_of("AAPL") == "US" and sb.region_of(None) == "US"


def test_states_collecting_pass_and_fail():
    assert sb.score_rule("T6", _rows("T6", [2.0] * 5))["state"] == "COLLECTING"
    good = sb.score_rule("T6", _rows("T6", [2.0] * 20))
    assert good["state"] == "PROPOSE SWITCH" and good["oos"]["n"] == 20
    bad = sb.score_rule("T6", _rows("T6", [2.0] * 10 + [-1.0] * 10))       # second half negative
    assert bad["state"] == "NOT PASSING"


def test_only_decision_group_and_closed_oos_count():
    r = pd.concat([_rows("T4", [1.0] * 30), _rows("T4", [-5.0] * 30, group="STRETCHED"),
                   _rows("T4", [9.0] * 10, closed=0)])
    s = sb.score_rule("T4", r)
    assert s["oos"]["n"] == 30 and s["oos"]["edge"] == 1.0 and s["oos"]["open"] == 10
    assert s["state"] == "PROPOSE SWITCH"


def test_rolling_signal_and_range():
    s = sb.score_rule("T6", _rows("T6", [3.0, 3.5, 2.5, 3.2, 2.8] * 4, oos=0))
    assert s["rolling"]["signal"] == "AHEAD" and s["rolling"]["n"] == 20
    assert s["state"] == "COLLECTING"            # backfill never counts for the switch
    assert sb.rolling_signal(None, None) == "TOO FEW"
    assert sb.rolling_signal(-2.0, -0.5) == "BEHIND"
    assert sb.rolling_signal(-1.0, 1.0) == "LEVEL"


def test_boot_ci_contains_mean():
    lo, hi = sb.boot_ci([1, 2, 3, 4, 5, 6], ["a", "a", "b", "b", "c", "c"])
    assert lo <= 3.5 <= hi
    assert sb.boot_ci([1, 2], ["a", "b"]) == (None, None)


def test_attach_phase_uses_day_before():
    rows = _rows("T6", [1.0, 1.0], start="2026-12-11").drop(columns="phase")
    phases = pd.DataFrame({"date": ["2026-12-10", "2026-12-11"], "region": "US", "label": ["CHOPPY", "UPTREND"]})
    out = sb.attach_phase(rows, phases).sort_values("event_date")
    assert out.phase.tolist() == ["CHOPPY", "UPTREND"]      # 11 Dec -> phase of 10 Dec close


def test_by_phase_split():
    r = _rows("T6", [2.0] * 4)
    r.loc[r.index[:2], "phase"] = "UPTREND"
    s = sb.score_rule("T6", r)
    ph = {p["phase"]: p for p in s["by_phase"]}
    assert ph["UPTREND"]["n"] == 2 and ph["CHOPPY"]["n"] == 2


# ---------------------------------------------------------------- macro sector stance
import macro_wind as mw  # noqa: E402

BOX = """
│  Macro Bias     : Tailwind — Long duration; Healthcare,     │
│                   Staples (> MA50)                          │
│                   Headwind — Semis/AI hardware, memory,     │
│                   Tech broadly, Energy, Regional banks, EU  │
│                   banks, Rate- sensitives                   │
│                   Neutral — Utilities, Software,            │
│                   Financials ex-banks                       │
├─────────────────────────────────────────────────────────────┤
│  Directional    : SHORT BIAS                                │
"""


def test_parse_box_splits_lists():
    b = mw.parse_box(BOX)
    assert "healthcare" in b["tailwind"] and "staples" in b["tailwind"]
    assert "regional banks" in b["headwind"] and "rate-sensitives" in b["headwind"]
    assert "software" in b["neutral"] and "directional" not in " ".join(b.values())
    assert mw.parse_box("no box here") is None


def test_stance_specific_keywords_first():
    b = mw.parse_box(BOX)
    st = lambda s, i, r="US": mw.stance(b, mw.keywords(s, i, r))
    assert st("Healthcare", "Drug Manufacturers") == "TAILWIND"
    assert st("Technology", "Semiconductors") == "HEADWIND"
    assert st("Technology", "Software - Application") == "NEUTRAL"       # not 'tech broadly'
    assert st("Financial Services", "Banks - Regional") == "HEADWIND"
    assert st("Financial Services", "Banks - Diversified", "EU") == "HEADWIND"
    assert st("Financial Services", "Insurance - Life") == "NEUTRAL"
    assert st("Utilities", "Utilities - Regulated Electric") == "NEUTRAL"
    assert st("Industrials", "Specialty Industrial Machinery") == "NOT LISTED"


def test_report_for_same_day_or_before():
    dates = ["2026-12-10", "2026-12-11"]
    assert mw.report_for(dates, "2026-12-11") == "2026-12-11"
    assert mw.report_for(dates, "2026-12-11", same_day=False) == "2026-12-10"
    assert mw.report_for(dates, "2026-12-09") is None


def test_attach_wind_and_split(tmp_path):
    import sqlite3 as _sq
    db = tmp_path / "t.db"
    pd.DataFrame({"scan_date": ["2026-12-01", "2026-12-01"], "ticker": ["AAA", "BBB"],
                  "sector": ["Healthcare", "Technology"]}).to_sql("scan_tracking_bubble_watch", _sq.connect(db), index=False)
    fund = tmp_path / "f.json"
    fund.write_text('{"fundamentals": {"BBB": {"industry": "Semiconductors"}}}', encoding="utf-8")
    rows = pd.concat([_rows("T6", [2.0]), _rows("T6", [-1.0])], ignore_index=True)
    rows["ticker"] = ["AAA", "BBB"]
    rows["event_date"] = "2026-12-11"
    reports = {"2026-12-11": mw.parse_box(BOX)}
    out = sb.attach_wind(rows.drop(columns="phase"), reports, tracking_db=db, fund_json=fund)
    assert out.wind.tolist() == ["TAILWIND", "HEADWIND"]
    s = sb.score_rule("T6", out.assign(phase="CHOPPY"))
    w = {p["wind"]: p for p in s["by_wind"]}
    assert w["TAILWIND"]["edge"] == 2.0 and w["HEADWIND"]["edge"] == -1.0
