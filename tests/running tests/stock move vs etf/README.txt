RUNNING TEST: STOCK MOVE VS ETF  --  folder "tests\running tests\stock move vs etf\"
=====================================================================

  Started 2026-12-08   |   Status RUNNING   |   Decision ~20 January 2027

A running test runs by itself every night and collects evidence for one rule idea. It never
changes the scan, the tracker or any position: it only reads the scan's data and writes its
own table. The A/B test "early entry on WAIT names" (Test 3) runs in parallel with it, from
its own folder next to this one. Overview of every test: tests\README.txt.

START DATE
----------
  2026-12-08 (the day the test was designed). Only days from 2026-12-08 on count for the
  decision. The two earlier universe-log days (2026-12-04 and 2026-12-07) are logged too, marked
  BACKFILL, and shown as context only.

PURPOSE: ADDING A LABEL
-----------------------
  If the test passes, every scan verdict (BUY / BUY - REDUCED / WAIT) gets a new label next to
  the run-up label:
      "Moves on its own (corr 0.31)"     or     "Follows its sector (corr 0.85)"
  It is a LABEL ONLY, like the run-up and HIGH RISK labels: shown to help the decision, never a
  filter that blocks a buy. Adding it needs the user's OK after the result is in.

WHAT IT MEASURES
----------------
  For every stock the pipeline scores each day (~780 tickers, taken from the universe log):

  1. How closely the stock has been following its sector ETF:
     the correlation of its daily moves with the ETF's daily moves over the last 60 sessions
     (also 20 sessions, kept for later), using only closes BEFORE that day, so it is exactly
     what the scan could have known at 16:45.
       - close to 1 = the stock is a copy of its sector ("you are buying the sector")
       - close to 0 = the stock moves on its own news ("you are buying the company")
     Sector ETF: US stocks -> the US sector ETF (XLK, XLE, XLF, XLV, XLP, XLY, XLI, XLU, XLB,
     XLRE, XLC). European stocks -> a European sector ETF (EXH4.DE industrials, EXV4.DE health,
     EXV3.DE tech, EXH1.DE oil & gas, EXV6.DE resources, EXH3.DE food & drink, EXV2.DE telecom,
     EXV1.DE banks), because a US ETF closes 4.5 hours later and would make every European stock
     look loose. European consumer-cyclical, utility and real-estate stocks are not logged (no
     ETF in the map); neither are other markets (.SA, .TO, ...).

  2. Three groups, cut points FIXED on 2026-12-08 (never tuned afterwards):
       LOOSE  = 60-day correlation below 0.47
       MIDDLE = 0.47 to 0.72
       CLOSE  = above 0.72

  3. What happened next: the stock's return 1 / 5 / 10 / 20 sessions after that day's close,
     minus its sector ETF over the same days (main measure: what the stock did beyond its
     sector, so sector-wide events such as an oil rally drop out), minus the S&P 500, and minus
     the average of all logged stocks that day. Plus the scan's verdict that day (BUY / WAIT /
     PASS), so the scan's own names can be read separately.

PASS RULE (fixed on 2026-12-08)
-------------------------------
  Read at the 10-day horizon, test-period days only, counting DAYS not rows (one day's 780
  stocks move together):
    - at least 20 test days with 10-day results (about 20 January 2027), and
    - whole universe: LOOSE beats CLOSE by at least 0.5 points (stock minus its ETF, averaged
      per day), and LOOSE is ahead on at least 60% of the days, and
    - BUY + WAIT names: LOOSE ahead of CLOSE too (counted when at least 10 days have both groups).
  PASS -> propose the label.   FAIL -> drop the idea (the data is kept).

REVIEW DATES
------------
  Mid-December 2026   first look only, 5-day horizon (report --horizon 5), a handful of days.
  ~20 January 2027    decision, 10-day horizon (report).

WHY WE ARE TESTING IT (the evidence so far, 2026-12-08)
-------------------------------------------------------
  - Study of 440 BUY/WAIT scan signals, 21 Sep - 7 Dec 2026, 10 sessions after the scan, stock
    minus its sector ETF:  LOOSE +1.69 pts (beat the ETF 63%),  MIDDLE +0.30,  CLOSE -0.93 (50%).
    Result to the tracker's exit: LOOSE +0.9%, CLOSE -1.3%. It held when each ticker was counted
    once, within the same day and within the same ETF.
  - The user's own 28 buys: LOOSE +4.6% (7 of 7 winners), MIDDLE +1.3%, CLOSE +2.0%. With the
    sector's move taken out (e.g. the October oil rally): LOOSE +3.2 pts, CLOSE +0.35 pts.
  - Weak points: strong in October, weak from 29 Oct on (rank correlation -0.08, p 0.24); the 32
    actual BUY rows alone showed no pattern; a short, mostly falling market. Hence this test.
  - Earlier related checks: holding up better than the ETF on a sector sell-off and beating the
    ETF over the previous 5 / 20 days showed NO edge (if anything a mild giving-back). This test
    is about how CLOSELY a stock follows its ETF, not whether it has been beating it.

HOW IT RUNS
-----------
  Every weeknight at 22:45, task \Trading\scan_daily_update, action 3 (launcher
  scan_shadow_breakout.py), right after universe_log:
      python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" nightly
    1. log:    new universe-log days -> ETF, 20/60-day correlation, group
    2. update: forward results for every row that does not have its 20-day result yet

  By hand, from C:\Users\marti\trading_agent (quote the path: it has spaces):
      python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" report               10-day + verdict
      python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" report --horizon 5   early look
      python "tests/running tests/stock move vs etf/stock_vs_etf_test.py" nightly              catch up now

WHERE THINGS ARE
----------------
  This file: tests\running tests\stock move vs etf\README.txt
  Scripts:  tests\running tests\stock move vs etf\stock_vs_etf_test.py
  Data:     data\running_tests.db, table stock_vs_etf (one row per day + ticker)
  Log:      logs\stock_vs_etf_test.log
  Tests:    tests\test_stock_vs_etf.py
  Reads only: data\universe_log.db (which tickers were scored each day) and the scan's verdicts
  from data\scan_test_group_history\ (every verdict of each day; data\scan_tracking.db only as a
  fallback, because the tracker skips a WAIT that repeats while its earlier row is open).
  It writes nothing else.
