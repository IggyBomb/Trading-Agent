#!/usr/bin/env python3
"""
OLD PATH -- launcher only. The tracker itself moved to scan/scan_daily_update.py on
2026-12-06 (folder reorganisation, read README.md).

It stays here because the 22:45 task \\Trading\\scan_daily_update (action 1) calls this path,
and changing the task needs an admin PowerShell. Any arguments are passed through and the
exit code is the tracker's own.

Delete this file once the task calls scan\\scan_daily_update.py directly
(command in ab_tests/README.txt).
"""
import runpy
import sys
from pathlib import Path

script = Path(__file__).resolve().parent / "scan" / "scan_daily_update.py"
sys.argv = [str(script)] + sys.argv[1:]
runpy.run_path(str(script), run_name="__main__")
