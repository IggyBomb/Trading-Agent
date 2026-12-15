RUNNING TEST 7  --  "consolidation entry"  (folder "tests\running tests\consolidation entry\")
==========================================================================================

  Started 2026-12-15   |   out-of-sample from scan date 2026-12-16   |   PERMANENT (monitor)

WHY
---
  Consolidation setups are about a third of the quality pool and had no test of their own:
  their "close above $X" WAITs sit inside Tests 3-5 mixed with breakouts, their pullback WAITs
  inside Test 6, and their BUY / PASS verdicts in no test. The 2026-12-15 setup-by-phase look
  (pool vs S&P, 9 Oct - 14 Dec) had consolidations best in plain CHOPPY markets (+3.57, CALM
  +4.22) and weak once defensives led (CHOPPY +DEF +0.36). The system buys few of them (7 of 91
  CALM events in the backfill).

QUESTION
--------
  For a consolidation setup in the pool, would simply buying at the scan price (inside the
  range) beat what the system does (BUY, WAIT for a trigger, or PASS)?

WHAT IS MEASURED (rebuilt every night from the tracker, bubble rescues excluded)
-------------------------------------------------------------------------------
  One EVENT per consolidation row of the pool, any verdict. A repeat row of the same ticker while
  an event's 14-day window is still live belongs to that event. All arms use the tracker's stop,
  target and planned close (Test 3's exit engine: target first, fills at the level).
    B     RULE: buy at the scan price on the scan day
    R     context: buy at the close of the first session (within the window) that closes above
          the range top = the highest high of the 20 sessions before the scan
    REAL  what the system did: the event's own BUY, else its first BUY of the ticker inside the
          window (tracker gain), else 0
  Results are % per event, a trade not made counts 0; open trades are marked at the last close.
  Split CALM / STRETCHED (run-up label, scan/stretch_label.py).

PASS RULE (fixed 2026-12-15, before any out-of-sample data)
-----------------------------------------------------------
  Counted only on FULLY CLOSED out-of-sample CALM events (window over, B's trade exited, the
  system's buy, if any, exited):
    - at least 30 of them, and
    - B minus REAL at least +1.0 point per event, and
    - B's trades win at least 55% of the time, and
    - B minus REAL positive in both halves (by scan date).
  PASS -> propose to the user: buy CALM consolidation setups at the scan (no WAIT trigger).
  FAIL -> keep the system as it is.
  Either way the test keeps running: the report always shows the last 20 closed CALM events
  (any period), and the rules scoreboard (tests\scoreboard\) shows it as rule T7, split by
  market phase. Nothing changes in the scan without the user's OK.

BACKFILL (2026-12-15, information only, never counts for the decision)
----------------------------------------------------------------------
  163 events, 9 Oct - 14 Dec. CALM 91: B -0.69% per event (win 46%), REAL +0.18%; but by month
  B +1.33 (Oct) / +1.01 (Nov) / -4.18 (Dec, mostly still open in the sell-off) vs REAL
  +0.65 / +0.07 / -0.25. Last 20 closed CALM events: B +1.42 vs REAL 0.00. The S&P fell ~2.7%
  over the average hold, so these are absolute returns in a falling market.

COMMANDS (from the repo root C:\Users\marti\trading_agent)
--------------------------------------------------------
  python "tests/running tests/consolidation entry/consolidation_entry_test.py" nightly
  python "tests/running tests/consolidation entry/consolidation_entry_test.py" report
  Nightly: 22:45 task \Trading\scan_daily_update, action 3 (launcher scan_shadow_breakout.py,
  step 5c, after Test 6). Table: data\running_tests.db, consolidation_entry.
  Log: logs\consolidation_entry_test.log. Unit tests: tests\test_consolidation_entry.py
