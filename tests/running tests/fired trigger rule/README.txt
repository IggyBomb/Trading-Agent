RUNNING TEST: FIRED TRIGGER RULE (Test 4)  --  folder "tests\running tests\fired trigger rule\"
=====================================================================

  Started 2026-12-08   |   Status RUNNING   |   Decision ~late February 2027, on CALM runs only

A running test runs by itself every night and collects evidence for one rule idea. It never
changes the scan, the tracker or any position: it only reads the scan's data and writes its
own table. Overview of every test: tests\README.txt.

THE RULE BEING TESTED: buy at the trigger price
-----------------------------------------------
  Today: a WAIT says "trigger: close above $X". When the stock gets there, nothing happens
  automatically. The next scan judges the stock again from scratch and often says WAIT again
  with a NEW, higher trigger (or the stock drops out of the quality pool), so the system buys
  days later at a higher price, or never.

  The rule: the stock is bought AT THE TRIGGER PRICE $X as soon as the price reaches it, i.e.
  a buy order resting at $X (a stop-buy) from the session after the WAIT:
    - it fills on the first session whose high reaches $X, at $X; if the stock OPENS above
      $X it fills at the open (the price can jump over the order);
    - a later WAIT before the fill moves the order to its new trigger and restarts the 14 days;
      a later PASS, or a WAIT with a pullback / after-the-report trigger, cancels it;
    - no fill within 14 days of the latest WAIT: the order expires;
    - after the fill the trade is managed like every tracked pick: the WAIT's stop, target =
      the higher of the WAIT's target and entry + 1.2R, time stop by strategy.
  Changed by the user on 2026-12-08, before any out-of-sample data. The first version bought
  at the close of the session after a CLOSE above the trigger ("a fired trigger is not moved,
  the next scan buys").

  The trade-off: the order does not wait for a CLOSE above $X, so it also fills on intraday
  fakes (the price touches $X and closes back below, like GEN on 7 Dec). The report counts
  them and shows how they did.

  Since 2026-12-09 the "close above" version runs next to it as its own test, with its own
  out-of-sample period and the same pass rule: Test 5, "tests\running tests\close above trigger\"
  (it uses this script's engine: build_runs(..., fill="close")). This test's default, the touch,
  is unchanged.

START DATE
----------
  2026-12-08 (the day the test was designed). Out-of-sample = orders that FILL from
  2026-12-09 on. Earlier fills (since the tracker began, October 2026) are rebuilt too,
  marked BACKFILL, and shown as context only.

PURPOSE: A SCAN RULE CHANGE
---------------------------
  If the test passes, a WAIT on a CALM name with a "close above $X" trigger comes with a buy
  order at $X (written in the scan output and the picks report, placed by the user at the
  broker), instead of waiting for the next scan to judge it again. Adding it needs the user's OK after
  the result is in. The test itself never places, suggests or changes an order.

WHAT IT MEASURES
----------------
  1. Runs. For every ticker the scan put on WAIT with a "close above <price>" trigger, the
     order is followed day by day as described above. Results:
       FIRED               the price reached the order: compared below
       NOT_FIRED           expired after 14 days
       TRIGGER_DROPPED     cancelled by a PASS / pullback WAIT before the fill
       BOUGHT_BEFORE_FIRE  the system bought before the order would have filled
       WAITING             order still live
     Only FIRED runs are compared. After a fill, the next run of the same stock can start only
     once the rule's trade has closed; that next WAIT also ends the earlier run's watch for a
     real BUY, so one real BUY is never counted twice.
     Levels: Test 3's parsed level when it has the row, otherwise parsed from the WAIT reason.
     A level more than 20% from the scan price is treated as a misread and skipped.

  2. Arms for every FIRED run (unadjusted prices; exits as Test 3 and the tracker; target wins
     if target and stop are touched the same day):
       RULE     bought at the trigger price (or the open, on a gap) on the fill day. On the
                fill day itself the target counts if the high reached it (prices above the
                order come after the fill), the stop only if the day CLOSED at or below it (the
                low may have come before the fill). THE DECISION USES THIS ARM.
       context  bought at the close of the first session that CLOSED above the trigger within
                the 14 days (what the WAIT text literally says, plus a near-close alert); no
                such close = no trade.
       REAL     what the system did: its first BUY within 30 days after the fill (the
                tracker's result, open trades marked to the last close), or 0% if it never
                bought.
  3. Where the system did buy: its price vs the trigger price, and the rule's result to the
     SAME exit (the late-buy cost, in % points).
  4. Fills on a day that closed back at or below the trigger (intraday fakes): how many, how
     they did, and how many still closed above the trigger later in the window. Gap fills.
  5. How often the scan said WAIT again after the fill (and with a higher trigger), or PASS.
  6. Split by the run-up label (scan/stretch_label.py) of the WAIT in force at the fill: every
     period (BACKFILL, OUT-OF-SAMPLE) is printed in full three times, for ALL fired runs, for
     the CALM runs and for the STRETCHED runs (STOCK / SECTOR / BOTH), plus one line per
     stretched label. Runs with no label are in ALL only. The decision check is printed for
     CALM (THE DECISION, see the pass rule) and, for information, for ALL and STRETCHED
     (report split asked for by the user on 2026-12-08).
  7. CALM vs STRETCHED by the market on the fill day, from the daily macro report
     (data\daily_macro_report\, the latest report on or before the fill day, at most 4 days
     old): VIX below / at or above 20, and whether that day's "Macro Bias" named the stock's
     sector a tailwind, a headwind, or neither / both (neutral). Columns fill_vix and
     fill_sector_wind. Context only, it never changes a run or the decision: it shows whether
     a CALM result holds in calm and stressed markets (added at the user's request on
     2026-12-08, after the backfill check below).
  8. CALM vs STRETCHED by breakout strength on the fill day: where the day CLOSED against the
     trigger (at/below, 0-1%, 1-3%, >3% above; column fill_close_vs_level_pct) and its volume
     vs the 20 sessions before (WEAK < 0.8x, MEDIUM, STRONG >= 1.5x, the scan's breakout
     volume cut-offs; column fill_vol20). Context only. The close is known only after the
     order has filled, so it can inform holding or selling, not the entry. Added at the
     user's request on 2026-12-08: in the backfill the close went with the result (rho about
     +0.23, both groups) and volume did not (STRONG volume: CALM -2.0%, n=9).

  Limits: the rule buys EVERY order that fills; the real version would still let the user
  cancel an order on bad news. Before 2026-12-04 the tracker did not keep repeat WAITs or a
  later PASS, so BACKFILL misses some moved and cancelled orders; from 2026-12-04 the dated
  scan copies hold every verdict. The order is counted from the session after the WAIT, also
  for US stocks where it could be placed at 16:45 the same day (as Test 3, kept simple).

PASS RULE (fixed on 2026-12-08: CALM runs only)
-----------------------------------------------
  Counted only on FULLY CLOSED out-of-sample FIRED runs whose WAIT (the one in force at the
  fill) was labelled CALM: neither the stock (up > 8% in 20 days) nor its sector ETF (beat the
  S&P by > 4 points in 20 days) had already run up (scan/stretch_label.py). Fully closed = the
  rule's trade closed AND the real BUY closed, or no real BUY and the watch is over.
    - at least 30 of them, and
    - RULE minus REAL at least +0.5 points per run (average % result, a run with no real BUY
      = 0), and
    - RULE positive per trade (the rule's own trades make money on average).
  PASS -> propose the rule to the user, for CALM names only.
  FAIL -> drop the idea (the data is kept).
  ALL runs and STRETCHED runs are reported next to it for information only; they do not
  change the decision.

  Why CALM only: the user chose it on 2026-12-08, the day the test started and before any
  out-of-sample fill, after the backfill split (see the evidence below): CALM runs RULE +2.1%
  per fully closed run vs stretched -2.6%. That split was found by looking at the same
  October-December data, so only the out-of-sample CALM runs can confirm it. If it passes,
  the stretch label becomes a filter for this rule only; everywhere else it stays a label
  (user decision 2026-12-04).

REVIEW DATES
------------
  Mid-December 2026    first look only (few runs closed).
  ~late February 2027  decision (not before ~mid-February). About 40% of fills are CALM
                       (66 of 160 in the backfill, ~8 a week), so 30 CALM fills take ~4-5
                       weeks from 9 Dec (holidays included), and each run then needs the
                       trade's time stop (SWING 15 trading days, POSITION 30) and the 30-day
                       watch for a real BUY.

WHY WE ARE TESTING IT (the evidence so far, 2026-12-08)
-------------------------------------------------------
  - Test 3 (early entry on wait): buying at the scan price beat waiting for the trigger; the
    trigger fires in 62% of WAITs, a median 2.85% higher, a median 4 days later.
  - Late-buy check, 2026-12-08: 23 of 46 real BUYs came after a WAIT on the same stock within
    30 days, a median +3.2% above the first WAIT price and 11 days later. In the 10 cases where
    the trigger had fired first, buying at the trigger close made +6.1% vs the real +2.7%.
  - FOXA example: 20 Nov trigger $65.95. The price touched it on 24 Nov (the order would have
    filled at $65.95, though the day closed at $65.22) and closed above it on 30 Nov; the scan
    said WAIT twice more with higher triggers and bought on 8 Dec at $70.99, 7.6% higher.
  - First backfill of this test (2026-12-08, 160 fills from October, many still open):
      RULE -0.22% per run, 56% winners | context (first close above) -0.36% | REAL +0.09%
      (the system bought in only 9 of the 160); RULE - REAL -0.11 pts on the 77 runs where
      REAL is known; on the 71 fully closed runs RULE -0.41% vs REAL +0.01%.
      Where the system did buy (9): it paid a median 2.1% more than the trigger price, and the
      rule made +4.3% vs the real +0.8% to the same exit.
      Intraday fakes: 82 of the 160 fills closed back at/below the trigger that day; those
      averaged -1.2%. 51 fills were gaps (filled at the open).
      By run-up label (all fills, open trades marked to the last close):
        CALM (66)      RULE +1.6% per run, 68% winners; RULE - REAL +2.1 pts (n=37);
                       intraday fakes 37, still +0.5% on average
        STRETCHED (92) RULE -1.5% per run, 49% winners; RULE - REAL -2.2 pts (n=40);
                       intraday fakes 43, -2.7% on average (SECTOR 64: -2.6%, BOTH 18: -2.6%,
                       STOCK 10: -0.2%)
      Against the daily macro reports (2026-12-08 check; every report that period said SHORT
      BIAS, VIX 15-31; S&P -10% from 26 Oct to 21 Nov, then +5% to 8 Dec): CALM beat
      STRETCHED with VIX < 20 and >= 20, on risk-off and mixed days, in every month, in 7 of
      8 weeks, and net of the S&P (+3.6 vs -0.7 pts) and of the sector ETF (+1.7 vs -0.7).
      The gap is largest for stretched names in sectors the report called a tailwind (the
      November defensive rotation that held up in the sell-off and lagged the rebound).
      Test 3 shows the same split (CALM +2.0% vs -0.45%). One market phase only.
    So: buying at the trigger beats the system's LATE buys clearly, but buying EVERY touch is
    flat overall because of the fakes and the stretched names. Hence this test.

HOW IT RUNS
-----------
  Every weeknight at 22:45, task \Trading\scan_daily_update, action 3 (launcher
  scan_shadow_breakout.py), after the stock-vs-ETF test:
      python "tests/running tests/fired trigger rule/fired_trigger_rule.py" nightly
  It rebuilds the whole table from the sources each night (downloads prices), then prints the
  report. A missed night costs nothing.

  By hand, from C:\Users\marti\trading_agent (quote the path: it has spaces):
      python "tests/running tests/fired trigger rule/fired_trigger_rule.py" report    report only
      python "tests/running tests/fired trigger rule/fired_trigger_rule.py" nightly   rebuild now

WHERE THINGS ARE
----------------
  This file: tests\running tests\fired trigger rule\README.txt
  Script:   tests\running tests\fired trigger rule\fired_trigger_rule.py
  Data:     data\running_tests.db, table fired_trigger_rule (one row per run; rebuilt nightly)
  Log:      logs\fired_trigger_rule.log
  Tests:    tests\test_fired_trigger_rule.py
  Reads only: data\scan_tracking.db (tracker WAIT / PASS / BUY rows, Test 3's table
  ab_early_entry_wait for the levels) and data\scan_test_group_history\ (every verdict of each
  day since 2026-12-04). Bubble rescues are left out. It writes nothing else.
