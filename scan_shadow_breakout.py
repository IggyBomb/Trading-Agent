#!/usr/bin/env python3
"""
OLD NAME -- this file is now only a launcher for the nightly task's action 3.

It runs, in order (one failing does not stop the other; exit code 1 if either failed):
  1. `portfolio_human/portfolio_human.py sync` (since 2026-11-18): copies the day's new BUYs
     into the table portfolio_human and refreshes the prices of your positions
     (read portfolio_human/README.txt). It never closes anything.
  2. `universe_log/universe_log.py nightly` (since 2026-12-06): logs the whole scan universe
     for the day and fills in forward returns (read universe_log/README.txt).

(Until 2026-11-17 this was the breakout shadow test. That test is now
ab_tests/ab_breakout_confirmation.py and runs in action 2 -- read ab_tests/README.txt.)

Delete this file once the task calls those two scripts directly
(needs an admin PowerShell; see ab_tests/README.txt).
"""
import runpy
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [
    (ROOT / "portfolio_human" / "portfolio_human.py", ["sync"]),
    (ROOT / "universe_log" / "universe_log.py", ["nightly"]),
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
