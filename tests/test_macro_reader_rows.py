"""The plain-English reader rows at the foot of the MACRO VERDICT box (macro-analyst.md section 11,
added 2026-12-30 for the Macro tab's dials) parse as rows of their own and leave the older readers alone."""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "UI", "dashboard"))
import server  # noqa: E402

BOX = """```
┌─────────────────────────────────────────────────────────────┐
│  MACRO VERDICT — 2026-12-30                                 │
├─────────────────────────────────────────────────────────────┤
│  Regime         : Transitioning (Stagflation → Deflation)   │
│  Fragility      : High — Minsky 6/7                         │
├─────────────────────────────────────────────────────────────┤
│  Risk Posture   : Mixed                                     │
│  Macro Bias     : Headwind for Energy, Materials; Tailwind  │
│                   for Defensives (XLV/XLU)                  │
├─────────────────────────────────────────────────────────────┤
│  Directional    : SHORT BIAS                                │
│  Bias                                                       │
│  Short Sectors  : Semis (SMH), Regional Banks (KRE)         │
├─────────────────────────────────────────────────────────────┤
│  Sizing Note    : reduce size — late cycle, Minsky 6/7      │
├─────────────────────────────────────────────────────────────┤
│  Headline       : The market looks fragile, so we are       │
│                   playing it safe.                          │
│  Stance Note    : Avoiding the weakest areas.               │
│  Economy Now    : Stagflation                               │
│  Economy Next   : Slowdown                                  │
│                   — or "Same"                               │
│  Avoiding       : Regional banks, chipmakers                │
│  Only If Worse  : Utilities, real estate, consumer          │
│                   staples                                   │
│  Holding Up     : None                                      │
└─────────────────────────────────────────────────────────────┘
```
"""


def rows():
    return {r["label"]: r["value"] for r in server.macro_verdict(BOX)}


def test_reader_rows_are_rows_of_their_own():
    v = rows()
    assert v["Headline"] == "The market looks fragile, so we are playing it safe."
    assert v["Stance Note"] == "Avoiding the weakest areas."
    assert v["Economy Now"] == "Stagflation"
    assert v["Economy Next"].startswith("Slowdown")
    assert v["Only If Worse"] == "Utilities, real estate, consumer staples"
    assert v["Holding Up"] == "None"


def test_older_rows_unchanged():
    v = rows()
    assert v["Directional Bias"] == "SHORT BIAS"
    assert v["Sizing Note"] == "reduce size — late cycle, Minsky 6/7"
    assert v["Short Sectors"] == "Semis (SMH), Regional Banks (KRE)"


def test_macro_bias_readers_stop_before_the_reader_rows():
    spec = importlib.util.spec_from_file_location("picks_facts", os.path.join(ROOT, "picks_report", "picks_facts.py"))
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    box = pf._bias_box(BOX)
    assert "Defensives" in box and "Headline" not in box and "Avoiding" not in box
