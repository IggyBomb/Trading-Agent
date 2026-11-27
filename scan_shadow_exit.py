#!/usr/bin/env python3
"""
OLD NAME -- this file is now only a launcher.

Since 2026-11-17 every A/B shadow test lives in ab_tests/ (read ab_tests/README.txt).
The 22:45 scheduled task (\\Trading\\scan_daily_update, action 2) still calls this path,
so this launcher runs ALL the A/B tests: Test 1 (give-back exit), Test 2 (breakout
confirmation) and Test 3 (early entry on WAIT names), via ab_tests/run_all_ab_tests.py.

Delete this file once the task calls ab_tests\\run_all_ab_tests.py directly
(command in ab_tests/README.txt, needs an admin PowerShell).
"""
import runpy
import sys
from pathlib import Path

runner = Path(__file__).resolve().parent / "ab_tests" / "run_all_ab_tests.py"
sys.argv = [str(runner)] + sys.argv[1:]
runpy.run_path(str(runner), run_name="__main__")
