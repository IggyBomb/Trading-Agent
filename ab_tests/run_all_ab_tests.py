#!/usr/bin/env python3
"""
run_all_ab_tests.py -- runs every A/B shadow test in this folder, in order.

  TEST 1  ab_exit_giveback.py          give-back exit             table ab_exit_giveback
  TEST 2  ab_breakout_confirmation.py  breakout confirmation      table ab_breakout_confirmation
  TEST 3  ab_early_entry_wait.py       early entry on WAIT names  table ab_early_entry_wait

Run it after the 22:45 tracker (scan/scan_daily_update.py) has written the day's outcomes.
One test failing does not stop the others; the exit code is 1 if any test failed.
What each test is testing: README.txt in this folder.

Usage (from the repo root C:\\Users\\marti\\trading_agent):
    python ab_tests/run_all_ab_tests.py            # update every test + print every report
    python ab_tests/run_all_ab_tests.py --report   # reports only (no downloads, no DB writes)
"""

import argparse
import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # so it also works via the old launchers

import ab_common  # noqa: E402,F401
from common_utils import keep_awake  # noqa: E402
import ab_exit_giveback  # noqa: E402
import ab_breakout_confirmation  # noqa: E402
import ab_early_entry_wait  # noqa: E402

TESTS = [
    ("TEST 1 give-back exit", ab_exit_giveback),
    ("TEST 2 breakout confirmation", ab_breakout_confirmation),
    ("TEST 3 early entry on WAIT names", ab_early_entry_wait),
]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run every A/B shadow test (see ab_tests/README.txt)")
    ap.add_argument("--report", action="store_true", help="print the reports only")
    args = ap.parse_args(argv)

    print(f"##### A/B shadow tests -- {datetime.now():%Y-%m-%d %H:%M:%S} #####\n")
    failed = []
    for name, module in TESTS:
        try:
            module.main(["--report"] if args.report else [])
        except Exception:
            traceback.print_exc()
            failed.append(name)
        print()
    if failed:
        print("FAILED: " + ", ".join(failed))
        return 1
    print("All A/B tests finished.")
    return 0


if __name__ == "__main__":
    keep_awake()
    sys.exit(main())
