#!/usr/bin/env python3
"""
OLD NAME -- this file is now only a launcher for the nightly task's action 3.

It runs, in order (one failing does not stop the others; exit code 1 if any failed):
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
  6. `publishing/publish_dashboard.py` (since 2026-12-11): rebuilds the static copy of the
     dashboard in build/dashboard/ for S3 + CloudFront, so it must come after step 1's fresh
     prices (read docs/AWS_HOSTING.md). It only builds.
  7. `aws_loaders/load_site.py` (since 2026-12-11): uploads that build to the S3 bucket behind
     CloudFront (read aws_loaders/README.txt). Needs secrets/aws.json and the scoped IAM keys;
     until those exist it fails with a readable message and the other steps are unaffected.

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
STEPS = [
    (ROOT / "portfolio_human" / "portfolio_human.py", ["sync"]),
    (ROOT / "universe_log" / "universe_log.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "stock move vs etf" / "stock_vs_etf_test.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "fired trigger rule" / "fired_trigger_rule.py", ["nightly"]),
    (ROOT / "tests" / "running tests" / "close above trigger" / "close_above_trigger.py", ["nightly"]),
    (ROOT / "publishing" / "publish_dashboard.py", []),
    (ROOT / "aws_loaders" / "load_site.py", []),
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
