TESTS  --  folder tests\
=====================================================================

Since 2026-12-08 this folder holds three things:

  running tests\   trading-rule tests that run every night. ONE SUBFOLDER PER TEST, each with
                   its own README.txt (start date, what it measures, purpose, pass rule).
  closed tests\    trading-rule tests that are finished: result, decision, what was removed.
  conftest.py, test_*.py, *_test.py, fixture_file
                   the repo's unit tests (pytest). They check that the CODE works, not whether
                   a trading rule works. pytest skips running tests\ and closed tests\.

None of the trading-rule tests ever places, changes or closes a real trade, or edits the real
tracker table. They only measure.


LAYOUT
------
  tests\
    README.txt                          this file
    running tests\
      early entry on wait\              A/B Test 3: buy WAIT names at the scan price, or wait
        README.txt                      for their trigger?
        ab_early_entry_wait.py
        ab_common.py
      stock move vs etf\                does a stock's correlation with its sector ETF tell us
        README.txt                      anything about its returns? (for a label)
        stock_vs_etf_test.py
      fired trigger rule\               Test 4: buy WAIT names at their trigger price (a buy
        README.txt                      order at the level) instead of judging them again?
        fired_trigger_rule.py           (also the run engine Test 5 uses)
      close above trigger\              Test 5: buy WAIT names at the CLOSE above their
        README.txt                      trigger instead of judging them again?
        close_above_trigger.py
      pullback trigger\                 Test 6: limit buy WAIT names at their "pullback
        README.txt                      holding $X" level instead of judging them again?
        pullback_trigger_test.py        (permanent monitor)
      consolidation entry\              Test 7: buy every consolidation setup at the scan price
        README.txt                      instead of BUY / WAIT / PASS? (permanent monitor)
        consolidation_entry_test.py
      sector momentum\                  shadow test: +/-5 composite points for stocks in the
        README.txt                      strongest / weakest sector ETFs (21 sessions)?
                                        B always, C only while it has recently worked
        sector_momentum_test.py
    scoreboard\                         the RULES SCOREBOARD (since 2026-12-15): reads every
      README.txt                        running test, champion vs challenger, rolling view,
      scoreboard.py, market_phase.py    edge by market phase and by macro sector stance
      macro_wind.py                     (macro_wind.py). Read-only, nightly.
      test_scoreboard.py                (its unit tests live here too)
    closed tests\
      closed_tests_1_and_2_2026-12-08.txt   Test 1 give-back exit, Test 2 breakout confirmation
    conftest.py, test_*.py, ...         unit tests


RUNNING NOW
-----------
  early entry on wait   started 2026-11-17 (out-of-sample from scan date 2026-11-18)
                        decision when 40 out-of-sample events are fully closed (~early-mid January)
                        results: data\scan_tracking.db, table ab_early_entry_wait
                        nightly: 22:45 task, action 2
  stock move vs etf     started 2026-12-08, decision ~20 January 2027 (first look mid-December)
                        results: data\running_tests.db, table stock_vs_etf
                        nightly: 22:45 task, action 3 (after the universe log, whose rows it reads)
  fired trigger rule    started 2026-12-08 (out-of-sample = orders that fill from 2026-12-09)
                        decision when 30 out-of-sample CALM fired runs are fully closed
                        (~late February; CALM only, set by the user on 2026-12-08)
                        results: data\running_tests.db, table fired_trigger_rule (rebuilt nightly)
                        nightly: 22:45 task, action 3 (step 4; needs action 1's tracker rows)
  close above trigger   started 2026-12-09 (out-of-sample = closes above the trigger from 2026-12-10)
                        decision when 30 out-of-sample CALM fired runs are fully closed
                        (~late February / March; CALM only, same pass rule as Test 4)
                        results: data\running_tests.db, table close_above_trigger (rebuilt nightly)
                        nightly: 22:45 task, action 3 (after Test 4)
  pullback trigger      started 2026-12-15 (out-of-sample from scan date 2026-12-16), Test 6, PERMANENT
                        decision when 20 out-of-sample CALM events are fully closed (~late February)
                        results: data\running_tests.db, table pullback_trigger (rebuilt nightly)
                        nightly: 22:45 task, action 3 (step 5b, after Test 5)
  consolidation entry   started 2026-12-15 (out-of-sample from scan date 2026-12-16), Test 7, PERMANENT
                        decision when 30 out-of-sample CALM events are fully closed (~early February)
                        results: data\running_tests.db, table consolidation_entry (rebuilt nightly)
                        nightly: 22:45 task, action 3 (step 5c, after Test 6)
  sector momentum       started 2026-12-15 (out-of-sample from scan date 2026-12-16)
                        decision when 40 test days have 10-day results (~early March 2027)
                        results: data\running_tests.db, table sector_momentum (rebuilt nightly)
                        nightly: 22:45 task, action 3 (step 6, after the universe log)


CLOSED
------
  2026-12-08  Test 1 give-back exit and Test 2 breakout confirmation. Both FAILED out-of-sample:
              tables dropped, scripts removed -> closed tests\closed_tests_1_and_2_2026-12-08.txt


HOW TO RUN  (from C:\Users\marti\trading_agent)
------------------------------------------------
  python "tests\running tests\early entry on wait\ab_early_entry_wait.py" --report
  python "tests\running tests\stock move vs etf\stock_vs_etf_test.py" report
  python "tests\running tests\stock move vs etf\stock_vs_etf_test.py" report --horizon 5
  python "tests\running tests\fired trigger rule\fired_trigger_rule.py" report
  python "tests\running tests\close above trigger\close_above_trigger.py" report
  python -m pytest tests                       all unit tests

  Without --report / report, a script updates its table first (downloads prices), then reports.
  A missed night costs nothing: every run catches up.


ADDING OR CLOSING A TEST
------------------------
  New test   a new subfolder in running tests\ with its scripts and a README.txt: start date,
             what it measures, purpose, pass rule fixed IN ADVANCE, decision date. Hook its
             nightly command into one of the 22:45 launchers in the repo root.
  Closing    write the result and the decision in a .txt in closed tests\, take it out of the
             launcher, remove its subfolder (git keeps the code) and drop its table after a
             database backup.


NIGHTLY SCHEDULE
----------------
  Task Scheduler  \Trading\scan_daily_update   Mon-Fri 22:45 Irish time
    action 1  scan_daily_update.py     OLD PATH, a launcher -> scan\scan_daily_update.py,
                                       the real tracker (outcomes of the real picks)
    action 2  scan_shadow_exit.py      OLD NAME, a launcher -> early entry on wait (Test 3)
    action 3  scan_shadow_breakout.py  OLD NAME, a launcher -> in order:
                                       portfolio_human\portfolio_human.py sync (your own BUY
                                       portfolio, NOT a test), universe_log\universe_log.py
                                       nightly (whole-universe daily log), stock move vs etf,
                                       fired trigger rule, then close above trigger
    action 4  robots\swing_trades_db_to_sheet.py   portfolio_human -> Google Sheet "swing_db"

  The three old names stay in the repo root only because changing the task needs admin rights.

  Logs:
    logs\scan_shadow_exit_cron.log       action 2, appended every night
    logs\ab_early_entry_wait.log         last run of early entry on wait (overwritten each run)
    logs\stock_vs_etf_test.log           stock move vs etf
    logs\fired_trigger_rule.log          fired trigger rule
    logs\close_above_trigger.log         close above trigger

  OPTIONAL CLEAN-UP -- run in a PowerShell opened "as Administrator":

    $py  = 'C:\Users\marti\AppData\Local\Programs\Python\Python311\python.exe'
    $dir = 'C:\Users\marti\trading_agent'
    $a1  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py scan\scan_daily_update.py >> logs\scan_daily_update_logs\scan_daily_update.log 2>&1"
    $a2  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py `"tests\running tests\early entry on wait\ab_early_entry_wait.py`" >> logs\ab_tests_cron.log 2>&1"
    $a3  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py portfolio_human\portfolio_human.py sync >> logs\portfolio_human_cron.log 2>&1"
    $a4  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py universe_log\universe_log.py nightly >> logs\universe_log_cron.log 2>&1"
    $a5  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py `"tests\running tests\stock move vs etf\stock_vs_etf_test.py`" nightly >> logs\stock_vs_etf_cron.log 2>&1"
    $a6  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py `"tests\running tests\fired trigger rule\fired_trigger_rule.py`" nightly >> logs\fired_trigger_rule_cron.log 2>&1"
    $a7  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py `"tests\running tests\close above trigger\close_above_trigger.py`" nightly >> logs\close_above_trigger_cron.log 2>&1"
    $a8  = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $dir -Argument "/c $py robots\swing_trades_db_to_sheet.py >> logs\swing_trades_db_to_sheet_cron.log 2>&1"
    Set-ScheduledTask -TaskPath '\Trading\' -TaskName 'scan_daily_update' -Action $a1,$a2,$a3,$a4,$a5,$a6,$a7,$a8

  After that, delete scan_daily_update.py, scan_shadow_exit.py and scan_shadow_breakout.py from
  the repo root (the launchers; the real scripts are in scan\, tests\running tests\,
  portfolio_human\ and universe_log\).


WORDS USED IN THE REPORTS
-------------------------
  arm            one version of the rule. A = what the system does today, B (and C) = the
                 alternative being tested.
  backfill       picks scanned BEFORE the test's start date. The rule was designed looking at
                 them ("in-sample"), so they only show the idea is plausible -- not proof.
  out-of-sample  picks scanned FROM the start date on. Nobody had seen them when the rule was
                 set, so this is the real test. Decisions are taken on these only.
  R              result divided by the risk taken (entry - stop). +1R = gained what was risked.
  vs S&P         the trade's % minus the S&P 500's % over the same days.
  stretched      at the scan the stock was up > 8% in 20 days (STOCK), or its sector ETF beat
                 the S&P by > 4 points in 20 days (SECTOR), or both (BOTH). Otherwise CALM.
                 Computed by scan\stretch_label.py.
  bubble rescues (selection_group BUBBLE_RESCUED) are left out of the A/B reports
                 (decision of 2026-11-17).


HISTORY
-------
  2026-11-13  Test 1 started as scan_shadow_exit.py (table scan_shadow_giveback).
  2026-11-14  Test 2 started as scan_shadow_breakout.py (table scan_shadow_breakout).
  2026-11-17  Folder ab_tests\ created: Tests 1 and 2 moved there (tables renamed ab_exit_giveback,
              ab_breakout_confirmation), Test 3 added. Backup:
              data\scan_tracking.backup_pre_ab_tests_2026-11-17.db
  2026-12-08  Running test "stock move vs etf" started, in a new root folder running tests\.
  2026-12-08  Tests 1 and 2 CLOSED, tables dropped (backup:
              data\scan_tracking.backup_pre_close_tests_1_2_2026-12-08.db), scripts removed. The
              run-up label moved to scan\stretch_label.py; the trigger parser and exit engine into
              Test 3's script, both unchanged.
  2026-12-08  ab_tests\ and running tests\ merged into tests\ (this layout). ab_tests\run_all_ab_tests.py
              removed: Test 3 was the only test it still ran, so the launcher runs Test 3 directly.
              The old ab_tests\README.txt, with the full Test 1 and Test 2 designs, is in git
              history (commit 79b76ab).
  2026-12-08  Running test "fired trigger rule" (Test 4) started: does buying a WAIT at its
              trigger price (a buy order at the level) beat what the scan does today (judge
              again, often WAIT again)? Same day, before any out-of-sample data, the user changed
              the rule from "buy at the next close after a close above the trigger" to this,
              and then made the pass rule count CALM runs only (backfill: CALM +2.1% per closed
              run vs stretched -2.6%); decision moved to ~late February.
  2026-12-09  Running test "close above trigger" (Test 5) started, at the user's request, next to
              Test 4: the same rule, but the buy waits for a CLOSE above the trigger and is made
              at that close (what the WAIT text says; skips intraday fakes like GEN on 5 Nov).
              Uses Test 4's engine (build_runs fill="close"). Same pass rule, CALM runs only;
              out-of-sample = closes above from 2026-12-10. Backfill CALM: +1.46% per run
              (Test 4's touch +1.71%), CLOSE - REAL +1.9 pts (n=31).
