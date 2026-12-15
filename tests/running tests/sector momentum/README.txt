RUNNING TEST: SECTOR MOMENTUM  --  folder "tests\running tests\sector momentum\"
=====================================================================

  Started 2026-12-15   |   Status RUNNING   |   Decision ~early March 2027

A running test runs by itself every night and collects evidence for one rule idea. It never
changes the scan, the composite score, the tracker or any position: it only reads the universe
log and writes its own table. Overview of every test: tests\README.txt.

WHY
---
  The 2026-12-15 audit of the ~780-stock universe (15 months of prices, 62 weekly dates) found
  that no pillar of the composite score ranks stocks well, and that the best signal the pipeline
  does NOT use is the sector ETF's return over the last month: stocks in the strongest sectors
  beat stocks in the weakest by about +1.5 points over the next 20 days, and the effect was
  stronger in the recent half of the period. It was not statistically significant (t below 2),
  and stock momentum, which looked similar, faded during 2026. Hence a test before any change.

START DATE
----------
  Designed 2026-12-15. Scan days from 2026-12-16 on are the real (out-of-sample) test.
  The universe-log days 2026-12-04 to 2026-12-15 are built too, marked BACKFILL, context only.

WHAT IT MEASURES
----------------
  Every night the table is rebuilt from the universe log (every stock the pipeline scored each day):

  1. Version A = the composite score exactly as the pipeline computed it that day.
  2. Each stock's sector ETF (US stocks -> US sector ETF XLK, XLE, XLF, XLV, XLP, XLY, XLI, XLU,
     XLB, XLRE, XLC; European stocks -> European sector ETF EXH4.DE, EXV4.DE, EXV3.DE, EXH1.DE,
     EXV6.DE, EXH3.DE, EXV2.DE, EXV1.DE -- the same map as the "stock move vs etf" test).
  3. The ETF's return over the last 21 sessions, up to the last close BEFORE that day
     (what the 16:45 scan could have known).
  4. That day the ETFs are ranked, US and European separately:
       top third    -> TOP     +5 points
       bottom third -> BOTTOM  -5 points
       the rest     -> MIDDLE   0
     Stocks without a sector ETF in the map (European consumer-cyclical, utility, real-estate,
     other markets) get 0 (NONE).
  5. Version B = composite + those points, every day.
     Version C (the DYNAMIC version, added 2026-12-15 at the user's request, before any test
     day) = B's points only while sector momentum has recently been working, else A:
       - take the earlier days whose 10-day result was already known that morning (at least
         12 weekdays before: 10 sessions + 1 + 2 for holidays), the most recent 20 of them;
       - average their TOP-minus-BOTTOM spread (market-neutral, 10 days);
       - average above 0 -> C is ON (= B), otherwise OFF (= A);
       - fewer than 10 such days -> OFF (not enough history). With the universe log starting
         on 2026-12-04, C can first switch ON on 2027-01-05.
     All three versions are ranked each day.
  6. Results from the universe log: each stock's return 5 / 10 / 20 sessions after that day's
     close, minus the average of all stocks that day (market-neutral, so a falling market
     does not count against either version).

  Main comparison: the 50 best-ranked stocks of B (and of C) vs the 50 best-ranked of A (roughly the
  size of the scan's quality pool plus a margin). With +/-5 points about half of the top 50
  changes, so the test is a real difference, not a cosmetic one.

PASS RULE (fixed on 2026-12-15)
-------------------------------
  Read at the 10-day horizon, TEST days only, counting DAYS not rows:
    - at least 40 test days with 10-day results (~end of February / early March 2027), and
    - B's top 50 beats A's top 50 by at least +0.25 points per day on average, and
    - B is ahead on at least 55% of the days, and
    - TOP-sector stocks beat BOTTOM-sector stocks on average, and
    - B's edge is positive in BOTH halves of the test days (one good stretch is not enough).
  The same rule is applied separately to C (C minus A instead of B minus A).
  If both pass, the one with the larger average edge over A wins. If only one passes, that one.
  The numbers above are never tuned after the start.

  After the decision the test can stay running permanently as a monitor: if the winning version
  is adopted and its edge over A later turns negative over a set period, the points come off.

  If B or C passes: adding the points (always, or with C's switch) to
  pipeline/watchlist_ranker.py needs the user's OK.
  If it fails: the test is closed and moved to tests\closed tests\.

COMMANDS (from the repo root; quote the path, it has spaces)
-------------------------------------------------------------
  python "tests/running tests/sector momentum/sector_momentum_test.py" nightly
  python "tests/running tests/sector momentum/sector_momentum_test.py" report --horizon 10   (5 / 10 / 20)

  Nightly: 22:45 task \Trading\scan_daily_update, action 3 (launcher scan_shadow_breakout.py,
  step 6, after the universe log).
  Results: data\running_tests.db, table sector_momentum (rebuilt every night).
  Log: logs\sector_momentum_test.log
  Unit tests: tests\test_sector_momentum.py
