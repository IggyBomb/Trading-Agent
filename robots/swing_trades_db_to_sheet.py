#!/usr/bin/env python3
"""
swing_trades_db_to_sheet.py - copy the portfolio_human table to the shared Google Sheet.

One-way: the db is opened read-only, the Sheet tab is cleared and rewritten.
Tab "portfolio_human" = the table, tab "last_update" = when it was copied.

Needs: pip install gspread, and the service account key in secrets/google_service_account.json
(the Sheet must be shared with that account as Editor).

Run from anywhere:  python robots/swing_trades_db_to_sheet.py
"""

import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import gspread

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "scan_tracking.db"
KEY_PATH = ROOT / "secrets" / "google_service_account.json"
LOG_PATH = ROOT / "logs" / "swing_trades_db_to_sheet.log"

SHEET_ID = "1DV-ZbL4hGZIiUQnDObxLg91mMOuEeEbzC6CFs_7wDc8"   # "swing_db"
TABLE = "portfolio_human"
TAB = "portfolio_human"
INFO_TAB = "last_update"
# the system tracker's own result for the same pick - not shown in the Sheet
DROP_COLUMNS = {"system_outcome", "system_exit_date", "system_exit_price", "system_pct"}

log = logging.getLogger("swing_trades_db_to_sheet")


def read_table():
    """Header + rows of TABLE without DROP_COLUMNS, ordered by id. None -> empty cell."""
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    try:
        cols = [c[1] for c in conn.execute(f"PRAGMA table_info({TABLE})")]
        header = [c for c in cols if c not in DROP_COLUMNS]
        cur = conn.execute(f"SELECT {', '.join(header)} FROM {TABLE} ORDER BY id")
        rows = []
        for r in cur.fetchall():
            row = []
            for v in r:
                if v is None:
                    v = ""
                elif isinstance(v, float):
                    v = round(v, 4)
                row.append(v)
            rows.append(row)
    finally:
        conn.close()
    return header, rows


def get_tab(sh, title, rows, cols):
    try:
        ws = sh.worksheet(title)
    except gspread.WorksheetNotFound:
        return sh.add_worksheet(title, rows=rows, cols=cols)
    if ws.row_count < rows or ws.col_count < cols:
        ws.resize(rows=max(rows, ws.row_count), cols=max(cols, ws.col_count))
    return ws


def write_sheet(header, rows):
    gc = gspread.service_account(filename=str(KEY_PATH))
    sh = gc.open_by_key(SHEET_ID)

    ws = get_tab(sh, TAB, rows=len(rows) + 10, cols=len(header))
    ws.clear()
    ws.resize(rows=len(rows) + 1, cols=len(header))   # no leftover empty columns
    ws.update([header] + rows, "A1", value_input_option="RAW")
    ws.freeze(rows=1)
    ws.format("1:1", {"textFormat": {"bold": True}})

    info = get_tab(sh, INFO_TAB, rows=5, cols=2)
    info.clear()
    info.update([["last update", datetime.now().strftime("%Y-%m-%d %H:%M")],
                 ["rows", len(rows)],
                 ["source", f"{DB_PATH.name} / {TABLE}"]], "A1", value_input_option="RAW")


def main():
    LOG_PATH.parent.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S",
                        handlers=[logging.StreamHandler(sys.stdout),
                                  logging.FileHandler(LOG_PATH, encoding="utf-8")])
    if not KEY_PATH.exists():
        log.error("key not found: %s - nothing copied", KEY_PATH)
        return 1
    try:
        header, rows = read_table()
        write_sheet(header, rows)
    except Exception as e:
        log.error("copy failed, Sheet left as it was or partly written: %s", e)
        return 1
    log.info("copied %d rows of %s to the Sheet", len(rows), TABLE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
