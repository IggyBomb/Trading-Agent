RUNNING TEST: CLOSE ABOVE TRIGGER (Test 5)  --  folder "tests\running tests\close above trigger\"
=====================================================================

  Started 2026-12-09   |   Status RUNNING   |   Decision ~late February / March 2027, on CALM runs only

A running test runs by itself every night and collects evidence for one rule idea. It never
changes the scan, the tracker or any position: it only reads the scan's data and writes its
own table. Overview of every test: tests\README.txt.

THE RULE BEING TESTED: buy at the close above the trigger
---------------------------------------------------------
  Today: a WAIT says "trigger: close above $X". When the stock gets there, nothing happens
  automatically. The next scan judges the stock again from scratch and often says WAIT again
  with a NEW, higher trigger (or the stock drops out of the quality pool), so the system buys
  days later at a higher price, or never.

  The rule: the stock is bought AT THE CLOSE of the first session that CLOSES above $X, which is
  what the WAIT text literally asks for. In practice: a price alert near $X and a buy just before
  the close (EU names ~16:25 Irish time, US names ~20:55), once the price is clearly above $X.
    - the trigger counts from the session after the WAIT (the scan day itself does not count);
    - a later WAIT before that close moves the trigger and restarts the 14 days (also when the
      price had already touched $X without closing above it); a later PASS, or a WAIT with a
      pullback / after-the-report trigger, cancels it. A WAIT written at 16:45 on the same day
      counts from the next session, as in Test 4;
    - no close above within 14 days of the latest WAIT: the trigger expires;
    - after the buy the trade is managed like every tracked pick: the WAIT's stop, target =
      the higher of the WAIT's target and entry + 1.2R, time stop by strategy; the exits start
      the next session (bought at the close).

  Same as Test 4 ("fired trigger rule") in every way except the buy: Test 4 buys on the first
  TOUCH of $X (a stop-buy order at $X, fills on intraday fakes too); this test waits for a CLOSE
  above $X (skips the fakes, but pays the higher closing price). The two run side by side.
  Asked for by the user on 2026-12-09, after GEN: its 4 Nov trigger $31.20 was touched on 5 Nov
  but the day closed 1.9% below (Test 4 bought, -2.3%); its 30 Nov trigger $31.17 closed above on
  2 Dec (this rule would buy at $31.45).

START DATE
----------
  2026-12-09 (the day the test was designed). Out-of-sample = buys (closes above the trigger)
  from 2026-12-10 on. Earlier buys (since the tracker began, October 2026) are rebuilt too,
  marked BACKFILL, and shown as context only. In Test 4's backfill the same "first close above"
  idea did +1.24% per run on CALM names (vs +1.71% for the touch), so the backfill is already
  known: only out-of-sample counts.

PURPOSE: A SCAN RULE CHANGE
---------------------------
  If the test passes, a WAIT on a CALM name with a "close above $X" trigger becomes binding: the
  first close above $X is a buy (written in the scan output and the picks report, bought by the
  user), instead of waiting for the next scan to judge it again. Adding it needs the user's OK
  after the result is in. The test itself never places, suggests or changes an order.
  If Test 4 and this test both pass, the user picks one, with both reports side by side.

WHAT IT MEASURES
----------------
  1. Runs, built exactly as Test 4's (same sources, same 14-day window, same 30-day watch for the
     system's own BUY, same parsed trigger levels; a level more than 20% from the scan price is
     a misread and skipped). Results:
       FIRED               the stock closed above the trigger: compared below
       NOT_FIRED           no close above within 14 days
       TRIGGER_DROPPED     cancelled by a PASS / pullback WAIT before the close above
       BOUGHT_BEFORE_FIRE  the system bought before the close above (that day's 16:45 scan
                           included): the rule changes nothing
       WAITING             trigger still live
     Only FIRED runs are compared.
  2. Arms for every FIRED run (unadjusted prices; exits as Test 3, Test 4 and the tracker; target
     wins if target and stop are touched the same day):
       CLOSE    bought at the close of the session that closed above the trigger.
                THE DECISION USES THIS ARM.
       context  bought at the OPEN of the next session (a buy placed the morning after, without
                watching the close); that whole session counts for the stop and the target.
       REAL     what the system did: its first BUY within 30 days after the close above (the
                tracker's result, open trades marked to the last close), or 0% if it never bought.
  3. Where the system did buy: its price vs the rule's close, and the rule's result to the SAME
     exit (the late-buy cost, in % points).
  4. How far above the trigger the buy day closed (column fill_close_vs_level_pct), and the
     buy day's volume vs the 20 sessions before (fill_vol20).
  5. How often the scan said WAIT again after the buy (and with a higher trigger), or PASS.
  6. Every period (BACKFILL, OUT-OF-SAMPLE) is printed for CALM (the decision group), STRETCHED
     (STOCK / SECTOR / BOTH) and ALL, each with Test 4's result for the same label and period
     (read from Test 4's table, for comparison only: its runs are not the same runs).

  Limits: the rule buys EVERY close above; the real version would still let the user skip on
  bad news. Buying exactly at the close is an approximation of a buy a few minutes before it.
  Before 2026-12-04 the tracker did not keep repeat WAITs or a later PASS, so BACKFILL misses
  some moved and cancelled triggers; from 2026-12-04 the dated scan copies hold every verdict.

PASS RULE (fixed on 2026-12-09, before any out-of-sample data; the same as Test 4)
-------------------------------------------------------------------------------
  Counted only on FULLY CLOSED out-of-sample FIRED runs whose WAIT (the one in force at the
  close above) was labelled CALM: neither the stock (up > 8% in 20 days) nor its sector ETF
  (beat the S&P by > 4 points in 20 days) had already run up (scan/stretch_label.py). Fully
  closed = the rule's trade closed AND the real BUY closed, or no real BUY and the watch is over.
    - at least 30 of them, and
    - CLOSE minus REAL at least +0.5 points per run (average % result, a run with no real BUY
      = 0), and
    - CLOSE positive per trade (the rule's own trades make money on average).
  PASS -> propose the rule to the user, for CALM names only.
  FAIL -> drop the idea (the data is kept).
  ALL runs and STRETCHED runs are reported next to it for information only.

  Expected timing: a close above happens less often than a touch, so 30 closed CALM runs take
  a little longer than Test 4's: ~late February to March 2027.

HOW TO RUN  (from C:\Users\marti\trading_agent)
------------------------------------------------
  python "tests\running tests\close above trigger\close_above_trigger.py" report
  python "tests\running tests\close above trigger\close_above_trigger.py" nightly   (rebuild + report)

  Nightly: 22:45 task \Trading\scan_daily_update, action 3 (launcher scan_shadow_breakout.py),
  step 5, after Test 4. The table is rebuilt every night, so a missed night costs nothing.
  Results: data\running_tests.db, table close_above_trigger.   Log: logs\close_above_trigger.log
  Code: close_above_trigger.py here; the run engine is Test 4's fired_trigger_rule.py
  (build_runs with fill="close"), so this folder needs Test 4's folder next to it.
  Unit tests: tests\test_close_above_trigger.py
