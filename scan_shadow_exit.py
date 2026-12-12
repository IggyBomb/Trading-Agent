#!/usr/bin/env python3
"""
OLD NAME -- this file is now only a launcher.

The 22:45 scheduled task (\\Trading\\scan_daily_update, action 2) still calls this path, so this
launcher runs the nightly A/B test:
  "tests/running tests/early entry on wait/ab_early_entry_wait.py"  (Test 3, early entry on WAIT names)
Any arguments are passed through (e.g. --report).

History: until 2026-11-17 this file was the give-back shadow test itself; then it ran every A/B
test in ab_tests/ via ab_tests/run_all_ab_tests.py. On 2026-12-08 Tests 1 and 2 were closed
("tests/closed tests/"), ab_tests/ was merged into tests/ and the runner removed: Test 3 was the
only test left in it. Read tests/README.txt.

Delete this file once the task calls the test directly
(command in tests/README.txt, needs an admin PowerShell).
"""
import runpy
import sys
from datetime import datetime
from pathlib import Path

test_dir = Path(__file__).resolve().parent / "tests" / "running tests" / "early entry on wait"
script = test_dir / "ab_early_entry_wait.py"

sys.path.insert(0, str(test_dir))          # so `import ab_common` works (runpy does not add it)
sys.argv = [str(script)] + sys.argv[1:]
print(f"##### A/B shadow tests -- {datetime.now():%Y-%m-%d %H:%M:%S} #####\n")
runpy.run_path(str(script), run_name="__main__")
