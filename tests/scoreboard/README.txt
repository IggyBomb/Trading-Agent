RULES SCOREBOARD  --  folder "tests\scoreboard\"
=====================================================================

  Phase 1 built 2026-12-15   |   read-only   |   runs every night after the tests

WHAT IT IS
----------
  The user wants a DYNAMIC system, not a locked one (2026-12-15): every rule test keeps running
  and a scoreboard shows, every night, whether the rule the system uses today (the CHAMPION) is
  still the best one, or whether an alternative (the CHALLENGER) has overtaken it -- overall,
  recently, and in which MARKET PHASE.

  It NEVER changes the scan, a rule, a weight or a position. A switch is only PROPOSED; it needs
  the user's OK. (Phase 2 will add a rules file the scan reads, so an approved switch is one
  change; Phase 3 a "Rules" tab on the dashboard.)

WHAT IT SHOWS PER RULE
----------------------
  Every test is turned into the same rows: one per event (or per day for the daily tests),
  champion result, challenger result, EDGE = challenger minus champion in % points (a trade not
  made counts 0).

  1. STATE, from the test's own pass rule on fully closed OUT-OF-SAMPLE events (mirrored here;
     the test's own report stays the authority):
       COLLECTING      not enough closed events yet
       NOT PASSING     enough events, the challenger does not meet the pass rule
       PROPOSE SWITCH  the challenger meets the pass rule -> shown at the top, needs the user's OK
     (labels, e.g. stock vs ETF: LABEL PASSES / LABEL NOT PASSING)
  2. ROLLING: the last 20 closed events (40 days for daily tests), ANY period, with a 90% range
     (resampled by whole days, because stocks on one day move together):
       AHEAD   the whole range is above 0     BEHIND   the whole range is below 0
       LEVEL   the range includes 0           TOO FEW  fewer than 3 events
     This is the "is it working right now" view; it is information, not a switch.
  3. BY MARKET PHASE: the edge on closed events split by the phase of the decision day.
  4. BY MACRO SECTOR STANCE (added 2026-12-15): the same split by what that day's macro report
     said about the stock's sector -- TAILWIND / NEUTRAL / HEADWIND / NOT LISTED (MIXED if a
     keyword sits in two lists). Read from the "Macro Bias" box by keyword matching
     (macro_wind.py), so it is approximate. Scan-day rules (T3, T6, T7) use that day's report;
     trigger rules (T4, T5) the report of the day before. Daily ranking tests have no stance.
     First look (pool 9 Oct - 14 Dec): 89% of TAILWIND rows were already stretched; CALM names
     in NOT LISTED sectors did best (+2.80 vs S&P, both halves positive).

  Early on, "closed" events lean towards trades that ended fast (stops hit early), so early
  out-of-sample numbers can look worse or better than the final ones. Read them with the
  count next to them.

MARKET PHASE (market_phase.py, definitions fixed on 2026-12-15, never tuned)
----------------------------------------------------------------------------
  index: US = S&P 500, EU = STOXX Europe 600 (US decisions use US, European stocks use EU)
  UPTREND     index above its 50-day average, 50-day above the 200-day and rising (10 sessions)
  DOWNTREND   index below a falling 50-day average
  CHOPPY      neither, or the efficiency ratio is below 0.25 (20-day net move divided by the
              sum of the daily moves: the market goes back and forth without getting anywhere)
  +DEF        overlay: defensive sectors beat cyclical ones by more than 2 points over 21
              sessions (US: XLU XLP XLV vs XLK XLY XLI; EU: health + food vs tech + industrials)
  VIX         recorded next to it (VIX 20+ = stress)
  A decision on day d gets the phase of the last close BEFORE d (what the 16:45 scan knew).
  Phases come with a lag (a 50-day average confirms a trend weeks late): fine for labelling
  results, not a timing tool.

  First look (2026-12-15): Sep 2025 - Dec 2026 was mostly CHOPPY / CHOPPY +DEF; there was no
  UPTREND week after September 2026, so every test result so far comes from choppy, defensive
  or falling markets.

RULES COVERED (key -> setup tested -> test)
-------------------------------------------
  T3    BREAKOUT  Test 3  WAIT (close above a price / MA): buy at the scan vs wait   (all events)
  T4    BREAKOUT  Test 4  WAIT (close above $X): buy order at the trigger vs system  (CALM)
  T5    BREAKOUT  Test 5  WAIT (close above $X): buy the close above vs the system   (CALM)
  T6    PULLBACK  Test 6  WAIT (pullback holding $X): limit buy at the level vs system (CALM)
  T7    CONSOLIDATION  Test 7  any verdict: buy at the scan price vs the system      (CALM)
  SM_B  ALL SETUPS  sector momentum: composite +/-5 always vs the composite (top 50, per day)
  SM_C  ALL SETUPS  sector momentum: composite +/-5 only while it has recently worked
  ETF   ALL SETUPS  stock vs ETF label: LOOSE minus CLOSE stocks (a label, not a rule)
  Each rule's setup is also in data\scoreboard.json ("setup", "setup_detail").
  A new test is added by writing a reader (one function) and an entry in RULES.

COMMANDS (from the repo root)
-----------------------------
  python tests/scoreboard/scoreboard.py nightly     rebuild phases + scoreboard and print it
  python tests/scoreboard/scoreboard.py report      print it from data\scoreboard.json
  Files: scoreboard.py (the board), market_phase.py (phase labels), macro_wind.py (macro sector
  stance), test_scoreboard.py (unit tests), README.txt (this file).

  Nightly: 22:45 task \Trading\scan_daily_update, action 3 (launcher scan_shadow_breakout.py,
  step 6b, after every test).
  Output: data\scoreboard.json; data\running_tests.db tables market_phase (rebuilt) and
  scoreboard_history (one row per rule per night, for trend lines). Log: logs\scoreboard.log
  Unit tests: tests\scoreboard\test_scoreboard.py (run with: python -m pytest tests -q)
