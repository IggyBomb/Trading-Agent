"""The macro report readers can download: the analysis stays, the desk notes never leave this computer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UI" / "dashboard"))
from macro_public import INTERNAL, PRIVATE, public_report  # noqa: E402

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
