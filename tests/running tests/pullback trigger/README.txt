RUNNING TEST 6: PULLBACK TRIGGER  --  folder "tests\running tests\pullback trigger\"
=====================================================================

  Started 2026-12-15   |   Status RUNNING (PERMANENT)   |   First decision ~late February 2027

A running test runs by itself every night and collects evidence for one rule idea. It never
changes the scan, the tracker or any position: it only reads the tracker and writes its own
table. Overview of every test: tests\README.txt.

This test is PERMANENT (user's wish, 2026-12-15: a dynamic system, not a locked one). After
the first decision it keeps running as a champion/challenger monitor: every report also shows
the last 20 closed CALM events, so a rule that stops working shows up.

WHY
---
  Tests 3-5 only cover WAITs with a "close above $X" (breakout) trigger; WAITs with a
  "pullback holding $X" trigger were taken out of them on 2026-12-12. The 2026-12-15 study
  (Oct 9 - Dec 14) found:
    - pullback is half of the scan pool and its weakest setup (+0.85 vs the S&P, win 44%;
      breakout +2.94, win 63%); the system's pullback BUYs made -0.22 vs the S&P;
    - for CALM pullback WAITs (9 finished events) a limit buy at the level made +3.49% per
      event (8 of 8 trades won) while the system made -0.06% (it bought 1 of 9);
    - buying at the close after the level holds was worse than the limit fill;
    - stretched pullbacks lost with every entry.
  Too few events to adopt anything, hence this test.

START DATE
----------
  Designed 2026-12-15. WAITs from scan date 2026-12-16 on are the real (out-of-sample) test.
  Earlier ones (from 2026-11-18, when the structured trigger text started) are BACKFILL.

WHAT IT MEASURES
----------------
  Event = a WAIT (bubble rescues excluded) whose trigger reads "pullback holding ... $X", e.g.
  "pullback holding $83.97" or "pullback holding MA20 $403.49 (EUR 374.04)". A repeat WAIT of
  the same ticker while an event's window is still live belongs to that event. A level more
  than 20% from the scan price is treated as a mis-read and skipped.
  Window: 14 calendar days (~10 sessions) after the scan, the same as Test 3.

  Four ways to trade it, all with the tracker's stop, target and planned close (Test 3's exit
  engine: target first if both are hit on one day, fills at the level, else the planned close):
    T     THE RULE: limit buy at X on the first session whose low reaches X (at the open if
          the stock opens below X). Not touched inside the window = no trade (0).
    B     context: buy at the scan price.
    H     context: buy at the close of the first session that touches X and closes at or above it.
    REAL  what the system really did: its first BUY of the ticker inside the window (the
          tracker's result for that buy), else 0.
  Split by the run-up label of the WAIT (CALM vs STRETCHED = STOCK / SECTOR / BOTH).
  Open trades are marked to the last close; "fully closed" = window over and every trade exited.

PASS RULE (fixed on 2026-12-15, CALM events only, out-of-sample)
----------------------------------------------------------------
  - at least 20 fully closed out-of-sample CALM events (~late February 2027), and
  - T minus REAL at least +1.0 point per event (no trade = 0), and
  - T's trades win at least 55% of the time, and
  - T's edge is positive in both halves of the events.
  If it passes: the final analyst could place a limit order at the pullback level for CALM
  names instead of re-judging them -- that change needs the user's OK.
  Either way the test keeps running as a monitor (rolling last 20 closed CALM events).

COMMANDS (from the repo root; quote the path, it has spaces)
-------------------------------------------------------------
  python "tests/running tests/pullback trigger/pullback_trigger_test.py" nightly
  python "tests/running tests/pullback trigger/pullback_trigger_test.py" report

  Nightly: 22:45 task \Trading\scan_daily_update, action 3 (launcher scan_shadow_breakout.py,
  step 5b, after Test 5).
  Results: data\running_tests.db, table pullback_trigger (rebuilt every night).
  Log: logs\pullback_trigger_test.log
  Unit tests: tests\test_pullback_trigger.py
