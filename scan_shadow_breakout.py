#!/usr/bin/env python3
"""
OLD NAME -- this file is now only a launcher for the nightly task's action 3.

It runs, in order (one failing does not stop the others; exit code 1 if any failed):
  0. `UI/exit_trade/apply_exits.py` (since 2026-12-15): closes the trades that an editor asked
     to close with EXIT TRADE on the dashboard, at the price of the exact minute of the click
     (read UI/exit_trade/README.txt). First, so that step 1 and the 23:00 website build already
     see those trades as closed.
  1. `portfolio_human/portfolio_human.py sync` (since 2026-11-18): copies the day's new BUYs
     into the table portfolio_human and refreshes the prices of your positions
     (read portfolio_human/README.txt). It never closes anything.
  2. `universe_log/universe_log.py nightly` (since 2026-12-06): logs the whole scan universe
     for the day and fills in forward returns (read universe_log/README.txt).
  3. `tests/running tests/stock move vs etf/stock_vs_etf_test.py nightly` (since 2026-12-08): the
     running test "stock move vs ETF"; needs step 2's rows
     (read "tests/running tests/stock move vs etf/README.txt").
  4. `tests/running tests/fired trigger rule/fired_trigger_rule.py nightly` (since 2026-12-08): the
     running test "fired trigger rule" (Test 4: buy WAIT names at their trigger price); rebuilds
     its table from the tracker (action 1 has run by now) and the dated scan copies
     (read "tests/running tests/fired trigger rule/README.txt").
  5. `tests/running tests/close above trigger/close_above_trigger.py nightly` (since 2026-12-09): the
     running test "close above trigger" (Test 5: buy WAIT names at the close above their trigger);
     same sources as step 4, and its report compares with step 4's table
     (read "tests/running tests/close above trigger/README.txt").
  5b. `tests/running tests/pullback trigger/pullback_trigger_test.py nightly` (since 2026-12-15): the
     running test "pullback trigger" (Test 6: limit buy WAIT names at their "pullback holding $X"
     level); rebuilds its table from the tracker (action 1 has run by now)
     (read "tests/running tests/pullback trigger/README.txt").
  5c. `tests/running tests/consolidation entry/consolidation_entry_test.py nightly` (since
     2026-12-15): the running test "consolidation entry" (Test 7: buy every consolidation row at the
     scan price vs what the system did); rebuilds its table from the tracker
     (read "tests/running tests/consolidation entry/README.txt").
  6. `tests/running tests/sector momentum/sector_momentum_test.py nightly` (since 2026-12-15): the
     running test "sector momentum" (shadow +/-5 composite points for the strongest/weakest
     sector ETFs); rebuilds its table from step 2's universe log
     (read "tests/running tests/sector momentum/README.txt").
  6b. `tests/scoreboard/scoreboard.py nightly` (since 2026-12-15): the RULES SCOREBOARD -- reads
     every test table above (so it runs after them), labels the market phase of each decision day,
     writes data/scoreboard.json and the history table (read tests/scoreboard/README.txt).
  7. `pipeline/sector_rotation.py` (since 2026-12-12): reruns the sector rotation after the US
     close, so the dashboard shows full-session ETF moves instead of the partial 16:00 data.
     Overwrites data/sector_rotation.json, so it must come after step 2 (which archives the
     16:00 copy the scan used); the next 16:00 pipeline run rewrites it as usual.

The website build and upload (publish_dashboard.py + UI/aws_loaders/load_site.py) were steps 7-8
here from 2026-12-11 to 2026-12-14 (numbered 7-8 before step 6 was added). They moved to the 23:00 task \Trading\picks_report (its
second action, `load_site.py --build`), because at 22:45 the day's picks reports do not exist yet
and the website kept showing the previous day's reports. Steps 1 and 7 above still have to run
first: the 23:00 build uses their prices and rotation.

(Until 2026-11-17 this was the breakout shadow test. That test became A/B Test 2, which was
closed and removed on 2026-12-08 -- read "tests/closed tests/closed_tests_1_and_2_2026-12-08.txt".)

Delete this file once the task calls those scripts directly
(needs an admin PowerShell; see tests/README.txt).
"""
import runpy
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# The task redirects output to a log file, which Windows opens as cp1252: box-drawing
# characters (sector_rotation.py's tables) would raise UnicodeEncodeError. run_pipeline.sh
# avoids this with PYTHONUTF8=1; here the streams are switched to UTF-8 once for every step.
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")
STEPS = [
    (ROOT / "UI" / "exit_trade" / "apply_exits.py", []),
    (ROOT / "portfolio_human" / "portfolio_human.py", ["sync"]),
    (ROOT / "universe_log" / "universe_log.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "stock move vs etf" / "stock_vs_etf_test.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "fired trigger rule" / "fired_trigger_rule.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "close above trigger" / "close_above_trigger.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "pullback trigger" / "pullback_trigger_test.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "consolidation entry" / "consolidation_entry_test.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "sector momentum" / "sector_momentum_test.py", ["nightly"]),
    (ROOT / "tests" / "scoreboard" / "scoreboard.py", ["nightly"]),
    (ROOT / "pipeline" / "sector_rotation.py", []),
]

failed = []
for script, args in STEPS:
    sys.argv = [str(script)] + args
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as e:                     # scripts end with sys.exit(main())
        if e.code not in (None, 0):
            failed.append(script.name)
    except Exception:
        traceback.print_exc()
        failed.append(script.name)
if failed:
    print("FAILED: " + ", ".join(failed))
sys.exit(1 if failed else 0)
