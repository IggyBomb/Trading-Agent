"""What readers can see of our macro work: the analysis stays, desk notes and scores never leave this computer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI" / "dashboard"))
from macro_public import INTERNAL, PRIVATE, public_regime, public_report  # noqa: E402

RAW = """# Macro Research Report — 2026-12-19

[MACRO INPUTS: macro_regime 2026-12-19T14:44Z | fred (OK)]

## 1. Macro Regime
**Verdict: Transitioning.**
- macro_regime.json: DEFLATION (HIGH) — cpi_yoy null.
  - a detail of the line above
- FULL_DIVERGENCE market vs FRED persists. Direction changed as crude bleeds.
- The IPO pipeline is hot and energy feeds into inflation.

## 3. Central Bank Stance (live WebSearch 2026-12-19)
**Fed — Hawkish.** +25 bp.
**ECB — Hawkish.** +25 bp.

## 4. Cross-Asset Matrix
| Asset | Interpretation |
|---|---|
| GLD | Real yields + USD (gold_regime HEADWIND −10) |

## 10. Financial Cycle Analysis
**10c Minsky — 6/7 High.** Leverage highs.
#### 10d. Kindleberger
Stage 4.
4 frameworks late → **CYCLE OVERRIDE** stays.

## 11. Macro Verdict
```
│  Sizing Note    : CYCLE OVERRIDE — reduce size │
```
Changes: SMH downgraded (AVGO beat), so the ranker's crowded-sector penalty no longer fires; Materials added.

**Effect on your holdings (macro context only):**
- **Gold cert:** closest to its barrier.

Sources: CNBC (cnbc.com/a.html); BEA (bea.gov/b).

---
**Addendum (after pulling ddc51bd):** ranker rerun.
"""


def test_analysis_stays():
    out = public_report(RAW)
    for line in ("## 1. Macro Regime", "**Verdict: Transitioning.**", "- Direction changed as crude bleeds.",
                 "- The IPO pipeline is hot and energy feeds into inflation.", "| GLD | Real yields + USD |",
                 "### 10c. Minsky — 6/7 High", "### 10d. Kindleberger", "4 frameworks late.",
                 "Changes: SMH downgraded (AVGO beat); Materials added.", "- CNBC (cnbc.com/a.html)", "- BEA (bea.gov/b)"):
        assert line in out.splitlines(), line


def test_desk_notes_go():
    out = public_report(RAW)
    assert not INTERNAL.search(out) and not PRIVATE.search(out)
    for word in ("MACRO INPUTS", "a detail of the line above", "barrier", "Addendum", "│", "WebSearch"):
        assert word not in out, word


def test_each_bank_is_its_own_paragraph():
    assert "**Fed — Hawkish.** +25 bp.\n\n**ECB — Hawkish.** +25 bp." in public_report(RAW)


def test_unknown_sections_are_dropped():
    out = public_report("## 2. Rates\nA.\n## Desk notes (not published)\nB.\n## 12. Extra\nC.\n## Sources\n- [X](https://x.y)\n")
    assert out == "## 2. Rates\n\nA.\n\n## Sources\n\n- [X](https://x.y)\n"


def test_empty_report():
    assert public_report("") == "\n"


def test_regime_sends_readings_not_scores():
    out = public_regime({
        "regime": {"regime": "STAGFLATION", "cpi_yoy": 3.7, "minsky_score": 1, "regime_override": "x", "new_score": 9,
                   "sector_cross_check": [{"sector": "Defensives", "status": "CONTRADICTED", "ret_1m": -2.5, "ticker": "XLP"}]},
        "gold": {"regime": "HEADWIND", "adjustment": -10, "inputs": {"real_yield_10y": 2.86, "y2_off_6m_high_bp": 11}},
        "bubble_watch": {"entries": {"SMH": {"stage": 4, "confirmed": False, "theme": "Semis", "checklist_score": 6, "note": "n"}}},
        "rotation": {"us_sectors": {"XLK": {"name": "Technology", "ret_5d": 7.8, "price": 168}}},
        "earnings": {"tickers": [{"ticker": "PAYX", "conviction": "Low"}]}})
    assert out["regime"]["cpi_yoy"] == 3.7 and out["regime"]["sector_cross_check"][0]["ret_1m"] == -2.5
    assert out["rotation"]["us_sectors"]["XLK"]["ret_5d"] == 7.8 and out["bubble_watch"]["entries"]["SMH"]["stage"] == 4
    text = str(out)
    for word in ("minsky", "override", "new_score", "adjustment", "y2_off", "checklist", "note", "price", "PAYX", "conviction"):
        assert word not in text, word


def test_regime_with_no_files():
    out = public_regime({})
    assert out["regime"]["regime"] is None and out["bubble_watch"]["entries"] == {}
