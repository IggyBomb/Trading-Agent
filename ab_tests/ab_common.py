"""
ab_common.py -- shared setup for every A/B test in this folder.

Each test script starts with `import ab_common`, which:
  * puts the repo root on the import path (so `config`, `common_utils`, `scan_logger` import),
  * gives absolute paths (DB, logs) so a test runs the same from any working directory,
  * opens the tracking database and renames the old shadow tables to their clear names once.

Nothing in here changes how any test decides or scores a trade.
"""

import logging
import os
import sqlite3
import sys
from pathlib import Path

AB_DIR = Path(__file__).resolve().parent          # .../trading_agent/ab_tests
ROOT = AB_DIR.parent                              # .../trading_agent
for p in (str(ROOT), str(AB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)
import repo_paths  # noqa: E402,F401  (adds pipeline/, scan/, monitors/, trades/, tools/ - 2026-12-06)

DB_PATH = ROOT / "data" / "scan_tracking.db"
LOG_DIR = ROOT / "logs"

# One table per test. Old names (before 2026-11-17) are renamed automatically on first open.
TABLE_EXIT_GIVEBACK          = "ab_exit_giveback"           # Test 1
TABLE_BREAKOUT_CONFIRMATION  = "ab_breakout_confirmation"   # Test 2
TABLE_EARLY_ENTRY_WAIT       = "ab_early_entry_wait"        # Test 3

LEGACY_TABLE_NAMES = {
    "scan_shadow_giveback": TABLE_EXIT_GIVEBACK,
    "scan_shadow_breakout": TABLE_BREAKOUT_CONFIRMATION,
}


def _table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def rename_legacy_tables(conn):
    """Rename old shadow tables to the clear ab_* names (no-op once done)."""
    for old, new in LEGACY_TABLE_NAMES.items():
        if _table_exists(conn, old) and not _table_exists(conn, new):
            conn.execute(f"ALTER TABLE {old} RENAME TO {new}")
            print(f"  Renamed table {old} -> {new}")
    conn.commit()


def open_db():
    """Connection to the tracking DB (rows as sqlite3.Row), legacy tables renamed."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rename_legacy_tables(conn)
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
