#!/usr/bin/env python3
"""
OLD NAME -- this file is now only a launcher for the nightly task's action 3.

Since 2026-11-18 it runs `portfolio_human/portfolio_human.py sync`: it copies the day's
new BUYs into the table portfolio_human and refreshes the prices of your positions
(read portfolio_human/README.txt). It never closes anything.

(Until 2026-11-17 this was the breakout shadow test. That test is now
ab_tests/ab_breakout_confirmation.py and runs in action 2 -- read ab_tests/README.txt.)

Delete this file once the task calls portfolio_human\\portfolio_human.py sync directly
(command in ab_tests/README.txt, needs an admin PowerShell).
"""
import runpy
import sys
from pathlib import Path

script = Path(__file__).resolve().parent / "portfolio_human" / "portfolio_human.py"
sys.argv = [str(script), "sync"]
runpy.run_path(str(script), run_name="__main__")
