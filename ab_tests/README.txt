A/B SHADOW TESTS  --  folder ab_tests\
=====================================================================

WHAT THIS FOLDER IS
-------------------
Paper ("shadow") A/B tests of trading rules. They never place, change or close a real
trade and never edit the real tracker table (scan_tracking_bubble_watch).

Every night each test:
  1. copies the day's new picks from the tracker,
  2. replays two (or three) versions of a rule on the SAME picks and the SAME daily prices,
  3. stores the results of every version side by side in its own table in
     data\scan_tracking.db, and prints a report.

Same picks + same prices + same exit engine = a fair comparison. The only thing that
differs between the versions ("arms") is the rule being tested.


FILES
-----
  README.txt                    this file
  run_all_ab_tests.py           runs every test in order  <-- what the nightly job runs
  ab_common.py                  shared setup: paths, database, logging, old-table renames
  ab_exit_giveback.py           TEST 1  give-back exit            table ab_exit_giveback
  ab_breakout_confirmation.py   TEST 2  breakout confirmation     table ab_breakout_confirmation
  ab_early_entry_wait.py        TEST 3  early entry on WAIT names table ab_early_entry_wait

  Unit tests (in the repo's tests\ folder):
      tests\test_ab_exit_giveback.py
      tests\test_ab_breakout_confirmation.py
      tests\test_ab_early_entry_wait.py


HOW TO RUN  (from C:\Users\marti\trading_agent)
------------------------------------------------
  python ab_tests\run_all_ab_tests.py               update all tests + print all reports
  python ab_tests\run_all_ab_tests.py --report      reports only (no downloads, no DB writes)
  python ab_tests\ab_early_entry_wait.py --report   one test's report (same for the other two)
  python ab_tests\ab_breakout_confirmation.py --show-parsed   list the trigger levels read
  python -m pytest tests\test_ab_exit_giveback.py tests\test_ab_breakout_confirmation.py tests\test_ab_early_entry_wait.py

  A missed night costs nothing: every run replays the whole price path and catches up.
  Prices are only used up to the last COMPLETED day (before 22:00 today's bar is ignored).


NIGHTLY SCHEDULE
----------------
  Task Scheduler  \Trading\scan_daily_update   Mon-Fri 22:45 Irish time
    action 1  scan_daily_update.py     OLD PATH, since 2026-12-06 a launcher -> runs
                                       scan\scan_daily_update.py, the real tracker
                                       (outcomes of the real picks)
    action 2  scan_shadow_exit.py      OLD NAME, now a launcher -> runs run_all_ab_tests.py
                                       (= Test 1, Test 2 and Test 3)
    action 3  scan_shadow_breakout.py  OLD NAME, since 2026-11-18 a launcher -> runs
                                       portfolio_human\portfolio_human.py sync (NOT an A/B test:
                                       your own BUY portfolio, read portfolio_human\README.txt)
                                       and since 2026-12-06 universe_log\universe_log.py nightly
                                       (whole-universe daily log, read universe_log\README.txt)
    action 4  robots\swing_trades_db_to_sheet.py   portfolio_human -> Google Sheet "swing_db"

  The three old names stay in the repo root only because changing the task needs admin rights.

  Logs:
    logs\scan_shadow_exit_cron.log       the whole nightly A/B run (all three tests, appended)
    logs\ab_exit_giveback.log            last run of Test 1 (overwritten each run)
    logs\ab_breakout_confirmation.log    last run of Test 2
    logs\ab_early_entry_wait.log         last run of Test 3

  OPTIONAL CLEAN-UP -- run in a PowerShell opened "as Administrator":

    $py  = 'C:\Users\marti\AppData\Local\Programs\Python\Python311\python.exe'
    $dir = 'C:\Users\marti\trading_agent'
    $a1  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py scan\scan_daily_update.py >> logs\scan_daily_update_logs\scan_daily_update.log 2>&1"
    $a2  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py ab_tests\run_all_ab_tests.py >> logs\ab_tests_cron.log 2>&1"
    $a3  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py portfolio_human\portfolio_human.py sync >> logs\portfolio_human_cron.log 2>&1"
    $a4  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py universe_log\universe_log.py nightly >> logs\universe_log_cron.log 2>&1"
    $a5  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py robots\swing_trades_db_to_sheet.py >> logs\swing_trades_db_to_sheet_cron.log 2>&1"
    Set-ScheduledTask -TaskPath '\Trading\' -TaskName 'scan_daily_update' -Action $a1,$a2,$a3,$a4,$a5

  After that, delete scan_daily_update.py, scan_shadow_exit.py and scan_shadow_breakout.py
  from the repo root (the launchers; the real scripts are in scan\, ab_tests\, portfolio_human\n  and universe_log\).
  The nightly logs then become logs\ab_tests_cron.log and logs\portfolio_human_cron.log.


WORDS USED IN THE REPORTS
-------------------------
  arm            one version of the rule. A = what the system does today, B (and C) = the
                 alternative being tested.
  backfill       picks scanned BEFORE the test's start date. The rule was designed looking at
                 them ("in-sample"), so they only show the idea is plausible -- not proof.
  out-of-sample  picks scanned FROM the start date on. Nobody has seen them when the rule was
                 set, so this is the real test. Decisions are taken on these only.
  R              result divided by the risk taken (entry - stop). +1R = gained what was risked.
  vs S&P         the trade's % minus the S&P 500's % over the same days.
  stretched      at the scan the stock was up > 8% in 20 days (STOCK), or its sector ETF beat
                 the S&P by > 4 points in 20 days (SECTOR), or both (BOTH). Otherwise CALM.
  bubble rescues (selection_group BUBBLE_RESCUED) are left out of every report
                 (decision of 2026-11-17).


=====================================================================
TEST 1 -- GIVE-BACK EXIT
          ab_exit_giveback.py   |   table ab_exit_giveback
=====================================================================
  QUESTION   Once a pick has gone up, should we sell it when it gives back most of the gain,
             instead of holding it to the normal stop / target / closing date?

  PICKS      every row of the tracker: BUY, WAIT and PASS (WAIT/PASS scored as if bought at
             the scan price).

  ARMS       A control    normal exits: stop, target, closing date.
             B give-back  same, plus: once the best high since entry is >= +3% above the
                          entry, sell at the close of any day that closes below
                          entry + 45% of the best gain.

  STARTED    out-of-sample from scan date 2026-11-13.

  SO FAR     backfill on 2026-11-17 (194 closed picks, bubble rescues excluded):
               CALM     A +1.38%  ->  B +0.66%   (rule hurts: cuts winners early)
               STOCK    A +1.73%  ->  B +1.85%
               SECTOR   A +0.44%  ->  B +0.86%
               BOTH     A -2.11%  ->  B -0.41%   (rule helps most)
             -> the rule only makes sense for STRETCHED picks.

  HOW TO READ  "OUT-OF-SAMPLE extended" block and the "by stretch type" lines.

  SUGGESTED DECISION (mid-December review)
             adopt B for stretched picks only if, on >= 30 closed out-of-sample stretched
             picks, B's total R is higher than A's and B is better more often than worse.

  TABLE      extended, own_20d_pct, sector_rs20_pts  = how stretched at the scan
             ctrl_*  = arm A        rule_*  = arm B
             peak_price, armed_date, floor_price = how the give-back level moved


=====================================================================
TEST 2 -- BREAKOUT CONFIRMATION
          ab_breakout_confirmation.py   |   table ab_breakout_confirmation
=====================================================================
  QUESTION   When a WAIT trigger fires ("close above $X"), should we buy the first close
             above the level (A, the LIVE rule) or wait for a stronger confirmation (B)?

  EVENTS     WAIT rows whose reason carries a price trigger, e.g. "close > $X",
             "close >= 1% above EUR X", "close above MA200 $X", "close > MA50".
             The trigger stays live for 14 calendar days after the scan.

  ARMS       A first close   buy at the close of the first close above the level (LIVE RULE).
             B confirmation  buy that close only if it is >= 1% above the level on >= 1.5x
                             the 20-day volume (or the previous close was already above);
                             otherwise buy the next close if still above, else no trade.
                             Below the 200-day average it also needs R:R to MA200 >= 1.2
                             (not for TURNAROUND).
             Both arms: same stop and target, time stop by strategy counted from entry.

  STARTED    out-of-sample from scan date 2026-11-11. B was taken out of the live agent on
             2026-11-14 and kept here as a test only.

  SO FAR     2026-11-17, 79 breakouts (per EUR 1,000 per trade):
               A +EUR 189   vs   B +EUR 98     -> confirmation does not help so far.

  HOW TO READ  "OUT-OF-SAMPLE" block: average, vs S&P, total EUR of A and B.

  SUGGESTED DECISION  keep A unless B beats A out-of-sample on >= 30 breakouts.

  TABLE      status (PENDING / CROSSED / NO_CROSS / NO_DATA), level, cross_date,
             b_decision (why B bought or not), failed_5d (fell back below within 5 days)
             a_*  = arm A        b_*  = arm B


=====================================================================
TEST 3 -- EARLY ENTRY ON WAIT NAMES          (added 2026-11-17)
          ab_early_entry_wait.py   |   table ab_early_entry_wait
=====================================================================
  WHY        Our "late entry" problem. When the analyst says WAIT and gives a trigger, the
             trigger usually fires after the stock has already moved (it buys a median 2.8%
             higher than the scan price) and the stock then often stalls.

  QUESTION   For WAIT names with a price trigger, is it better to buy straight away at the
             scan price than to wait for the trigger?

  EVENTS     exactly Test 2's events (same parser, same rules), read with the shared
             function ab_breakout_confirmation.find_trigger_events.

  ARMS       A WAIT     buy when the trigger fires: first close above the level within 14 days
                        of the scan (the LIVE RULE). Never fires = no trade (counts as 0%).
             B EARLY    buy at the scan price on the scan day.
             C STAGED   half at the scan + half when the trigger fires (computed from A and B).
             All arms: same stop, same target, time stop by strategy (MOMENTUM 7, SWING 15,
             POSITION 30, TURNAROUND 45, EVENT 3 sessions) counted from each arm's own entry.

  COUNTED    per EVENT (no trade = 0%), because that is what each policy earns from the same
             list of WAIT names.

  STARTED    out-of-sample from scan date 2026-11-18.

  SO FAR     backfill, 102 events whose trigger window is over (scans 9 Oct - 6 Nov):
               A WAIT    +0.17% per event
               B EARLY   +1.71% per event   (better in 84 events, worse in 18)
               C STAGED  +0.94% per event
               trigger fired (80):  A +0.22%  vs  B +3.01%
               never fired  (22):   A no trade  vs  B -3.06%
               by stretch:  CALM   A +0.90  B +2.63
                            STOCK  A +3.29  B +5.66   (only 5 events)
                            SECTOR A -0.73  B +1.39
                            BOTH   A -1.43  B -1.89   <- buying early is WORSE when the stock
                                                         AND its sector have already run
             Out-of-sample: none yet.

  HOW TO READ  the "OUT-OF-SAMPLE" block: "B - A per event", and the CALM / STOCK / SECTOR /
             BOTH lines. The last lines show how many fully closed out-of-sample events
             exist and whether the decision rule is met.

  DECISION RULE (fixed in advance)
             once >= 40 out-of-sample events are fully closed (estimate: early-to-mid January;
             TURNAROUND trades take the longest), B WINS if its average per event beats A by
             >= 0.5 points.
             Then check: if B is not better for BOTH-stretched names, the live change would be
             "buy WAIT names at the scan, except BOTH-stretched ones".
             If C (staged) is close to B with smaller losses on never-fired events, prefer C:
             half position at the scan, the other half when the trigger fires.

  TABLE      trigger_status   WAITING (window still open) / FIRED / NOT_FIRED / NO_DATA
             trigger_vs_scan_pct  how much higher arm A bought than arm B
             stretch_type     CALM / STOCK / SECTOR / BOTH (with own_20d_pct, sector_rs20_pts)
             wait_*   = arm A        early_*  = arm B        staged_pct = arm C
             resolved = 1 when the trigger window is over and every arm that bought has closed


=====================================================================
OTHER "LATE ENTRY" IDEAS CHECKED ON 2026-11-17 -- NOT TURNED INTO TESTS
=====================================================================
  None of these beat the current entry in the backfill, so they were dropped:
  - Buy orders below the price (previous close, -2%, -3%): fill mostly on the losers and
    miss the winners (the 13 BUYs: +25.0 points now vs +12.2 with a previous-close order).
  - Wait for a pullback to the 10-day average, then a close above the previous high:
    worse than buying at the scan (-0.16% vs +0.20% per stretched pick, 139 picks).
  - Early-trend screens (quiet leaders; relative-strength line at a high before the price):
    no better than an average stock of the universe.
  - Buy earnings gap-ups on the gap day: no edge over 155 earnings gaps (Jan - Nov 2026).


HISTORY
-------
  2026-11-13  Test 1 started as scan_shadow_exit.py (table scan_shadow_giveback).
  2026-11-14  Test 2 started as scan_shadow_breakout.py (table scan_shadow_breakout).
  2026-11-17  Folder ab_tests\ created. Tests 1 and 2 moved here, their tables renamed to
              ab_exit_giveback and ab_breakout_confirmation (logic unchanged, the rename
              happens automatically the first time a test opens the database).
              Test 3 added. Database backup taken before the change:
              data\scan_tracking.backup_pre_ab_tests_2026-11-17.db
