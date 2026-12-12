"""
ab_common.py -- shared setup for the A/B test in this folder (Test 3, early entry on WAIT names).

The test script starts with `import ab_common`, which:
  * puts the repo root on the import path (so `config`, `common_utils`, `scan_logger` import),
  * gives absolute paths (DB, logs) so the test runs the same from any working directory,
  * opens the tracking database.

Nothing in here changes how the test decides or scores a trade.
Was ab_tests/ab_common.py until 2026-12-08 (folder merged into tests/, read tests/README.txt).
"""

import logging
import os
import sqlite3
import sys
from pathlib import Path

AB_DIR = Path(__file__).resolve().parent          # .../trading_agent/tests/running tests/early entry on wait
ROOT = next(p for p in AB_DIR.parents if (p / "repo_paths.py").exists())   # .../trading_agent
for p in (str(ROOT), str(AB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)
import repo_paths  # noqa: E402,F401  (adds pipeline/, scan/, monitors/, trades/, tools/ - 2026-12-06)

DB_PATH = ROOT / "data" / "scan_tracking.db"
LOG_DIR = ROOT / "logs"

# One table per test. Tests 1 and 2 (tables ab_exit_giveback, ab_breakout_confirmation) were
# closed on 2026-12-08: tables dropped, scripts removed (tests/closed tests/closed_tests_1_and_2_2026-12-08.txt).
TABLE_EARLY_ENTRY_WAIT       = "ab_early_entry_wait"        # Test 3


def open_db():
    """Connection to the tracking DB (rows as sqlite3.Row)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def start(name):
    """Common start for a test run: repo root as working directory, UTF-8 console,
    log file logs/<name>.log (overwritten each run)."""
    os.chdir(ROOT)
    LOG_DIR.mkdir(exist_ok=True)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s  %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(LOG_DIR / f"{name}.log", mode="w", encoding="utf-8")],
        force=True,
    )
