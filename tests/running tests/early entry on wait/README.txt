RUNNING TEST: EARLY ENTRY ON WAIT NAMES  (A/B Test 3)
folder "tests\running tests\early entry on wait\"
=====================================================================
  Started    2026-11-17  (out-of-sample from scan date 2026-11-18)
  Status     RUNNING, every night at 22:45 Irish time
  Decision   once 40 out-of-sample events are fully closed (estimate: early-to-mid January 2027)
  Results    data\scan_tracking.db, table ab_early_entry_wait

  Overview of every test (running and closed), the nightly schedule and the words used in the
  reports: tests\README.txt


WHAT IT IS
----------
A paper ("shadow") A/B test. It never places, changes or closes a real trade and never edits the
real tracker table (scan_tracking_bubble_watch). Every night it:
  1. picks up the new WAIT names with a price trigger from the tracker,
  2. replays three entry policies on the SAME names and the SAME daily prices,
  3. stores the results side by side in table ab_early_entry_wait, and prints a report.
Same names + same prices + same exit engine = a fair comparison. The only thing that differs
between the policies ("arms") is when they buy.


WHY
---
Our "late entry" problem. When the analyst says WAIT and gives a trigger, the trigger usually
fires after the stock has already moved (it buys a median 2.8% higher than the scan price) and
the stock then often stalls.


QUESTION
--------
For WAIT names with a price trigger, is it better to buy straight away at the scan price than
to wait for the trigger?


EVENTS
------
WAIT rows whose reason carries a price trigger, e.g. "close > $X", "close >= 1% above EUR X",
"close above MA200 $X", "close > MA50" (find_trigger_events in ab_early_entry_wait.py).
  - The trigger stays live for 14 calendar days after the scan.
  - The same trigger repeated (within 1% of a live event's level) is the same event.
  - A level more than 20% away from the scan price is a misread and is skipped.
Until 2026-12-08 the closed Test 2 used exactly the same events.


ARMS
----
  A WAIT     buy when the trigger fires: first close above the level within 14 days of the scan
             (the LIVE RULE). Never fires = no trade (counts as 0%).
  B EARLY    buy at the scan price on the scan day.
  C STAGED   half at the scan + half when the trigger fires (computed from A and B).
  All arms: same stop, same target, time stop by strategy (MOMENTUM 7, SWING 15, POSITION 30,
  TURNAROUND 45, EVENT 3 sessions) counted from each arm's own entry. Target wins if target and
  stop are hit on the same day. Unadjusted daily prices, so they match the levels the scan wrote.


COUNTED
-------
Per EVENT (no trade = 0%), because that is what each policy earns from the same list of WAIT
names. Returns are also compared with the S&P 500 over the same days.


SO FAR
------
  Backfill (2026-11-17), 102 events whose trigger window was over (scans 9 Oct - 6 Nov):
    A WAIT    +0.17% per event
    B EARLY   +1.71% per event   (better in 84 events, worse in 18)
    C STAGED  +0.94% per event
    trigger fired (80):  A +0.22%  vs  B +3.01%
    never fired  (22):   A no trade  vs  B -3.06%
    by stretch:  CALM   A +0.90  B +2.63
                 STOCK  A +3.29  B +5.66   (only 5 events)
                 SECTOR A -0.73  B +1.39
                 BOTH   A -1.43  B -1.89   <- buying early is WORSE when the stock AND its
                                              sector have already run
  Out-of-sample on 2026-12-08 (75 events, 12 of them fully closed):
    A WAIT +0.21%, B EARLY +2.19%, C STAGED +1.20% per event; B - A +1.98 pts
    (B better 62, worse 13). Not decided yet: 12 of the 40 closed events needed.


HOW TO READ THE REPORT
----------------------
The "OUT-OF-SAMPLE" block: "B - A per event", and the CALM / STOCK / SECTOR / BOTH lines. The
last lines show how many fully closed out-of-sample events exist and whether the decision rule
is met.


DECISION RULE  (fixed in advance)
---------------------------------
Once >= 40 out-of-sample events are fully closed (TURNAROUND trades take the longest), B WINS if
its average per event beats A by >= 0.5 points.
  Then check: if B is not better for BOTH-stretched names, the live change would be "buy WAIT
  names at the scan, except BOTH-stretched ones".
  If C (staged) is close to B with smaller losses on never-fired events, prefer C: half position
  at the scan, the other half when the trigger fires.


TABLE  ab_early_entry_wait
--------------------------
  trigger_status       WAITING (window still open) / FIRED / NOT_FIRED / NO_DATA
  trigger_vs_scan_pct  how much higher arm A bought than arm B
  stretch_type         CALM / STOCK / SECTOR / BOTH (with own_20d_pct, sector_rs20_pts)
  wait_*  = arm A      early_*  = arm B      staged_pct = arm C
  resolved = 1 when the trigger window is over and every arm that bought has closed


FILES
-----
  README.txt               this file
  ab_early_entry_wait.py   the test: trigger parser, event finder, exit engine, nightly update,
                           report
  ab_common.py             shared setup: paths, database, logging
  Unit tests: tests\test_ab_early_entry_wait.py (pytest)


HOW TO RUN  (from C:\Users\marti\trading_agent)
------------------------------------------------
  python "tests\running tests\early entry on wait\ab_early_entry_wait.py" --report   report only
  python "tests\running tests\early entry on wait\ab_early_entry_wait.py"            update + report
  python scan_shadow_exit.py --report        the same, through the nightly launcher
  python -m pytest tests\test_ab_early_entry_wait.py

  A missed night costs nothing: every run replays the whole price path and catches up.
  Prices are only used up to the last COMPLETED day (before 22:00 today's bar is ignored).
  Logs: logs\scan_shadow_exit_cron.log (nightly, appended), logs\ab_early_entry_wait.log (last run).


OTHER "LATE ENTRY" IDEAS CHECKED ON 2026-11-17 -- NOT TURNED INTO TESTS
-----------------------------------------------------------------------
None of these beat the current entry in the backfill, so they were dropped:
  - Buy orders below the price (previous close, -2%, -3%): fill mostly on the losers and miss
    the winners (the 13 BUYs: +25.0 points now vs +12.2 with a previous-close order).
  - Wait for a pullback to the 10-day average, then a close above the previous high: worse than
    buying at the scan (-0.16% vs +0.20% per stretched pick, 139 picks).
  - Early-trend screens (quiet leaders; relative-strength line at a high before the price):
    no better than an average stock of the universe.
  - Buy earnings gap-ups on the gap day: no edge over 155 earnings gaps (Jan - Nov 2026).


HISTORY
-------
  2026-11-17  Added in ab_tests\ next to Tests 1 and 2.
  2026-12-08  Tests 1 and 2 closed; the trigger parser and exit engine it borrowed from them
              moved into ab_early_entry_wait.py unchanged (all 266 events recomputed with the
              old and the new code: identical).
  2026-12-08  ab_tests\ merged into tests\: the test now lives in this folder. The runner
              ab_tests\run_all_ab_tests.py was removed (this was the only test it ran); the
              22:45 launcher scan_shadow_exit.py runs this script directly.
