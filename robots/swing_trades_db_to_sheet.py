#!/usr/bin/env python3
"""
swing_trades_db_to_sheet.py - copy the portfolio_human table to the shared Google Sheet.

One-way: the db is opened read-only, the Sheet tab is cleared and rewritten.
Tab "portfolio_human" = the table, tab "last_update" = when it was copied.
Since 2026-12-04 each row also shows how far the stock and its sector had run up before
the buy, in plain words ("Stock and sector ran up" ...; "⚠ HIGH RISK" = both ran up and the
stock was rated Undervalued). The db keeps the short codes CALM / STOCK / SECTOR / BOTH.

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
# stretch risk label of the pick, joined from the tracker on (scan_date, ticker);
# shown right after final_verdict. stretch_risk 1 is written as "⚠ HIGH".
TRACKER = "scan_tracking_bubble_watch"
STRETCH_COLUMNS = ["stretch_label", "stretch_risk", "stretch_own20_pct", "stretch_sector_rs20_pts"]
AFTER_COLUMN = "final_verdict"
# plain-language headers and labels for the Sheet (the db keeps the short codes)
STRETCH_HEADERS = {
    "stretch_label": "run_up_before_buy",
    "stretch_risk": "run_up_risk",
    "stretch_own20_pct": "stock_change_20d_pct",
    "stretch_sector_rs20_pts": "sector_vs_sp500_20d_pts",
}
STRETCH_WORDS = {
    "CALM": "No big run-up",
    "STOCK": "Stock ran up",
    "SECTOR": "Sector ran up",
    "BOTH": "Stock and sector ran up",
}
RISK_WORDS = "⚠ HIGH RISK: ran up + rated cheap"

log = logging.getLogger("swing_trades_db_to_sheet")


def read_table():
    """Header + rows of TABLE without DROP_COLUMNS, plus the tracker's stretch
    columns after AFTER_COLUMN, ordered by id. None -> empty cell."""
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    try:
        cols = [c[1] for c in conn.execute(f"PRAGMA table_info({TABLE})")]
        base = [c for c in cols if c not in DROP_COLUMNS and c not in STRETCH_COLUMNS]
        tracker = {c[1] for c in conn.execute(f"PRAGMA table_info({TRACKER})")}
        # stretch: from portfolio_human itself when it has the column, else from the tracker
        stretch = [c for c in STRETCH_COLUMNS if c in cols or c in tracker]
        at = base.index(AFTER_COLUMN) + 1 if AFTER_COLUMN in base else len(base)
        header = base[:at] + stretch + base[at:]
        select = [f"COALESCE(p.{c}, t.{c})" if c in stretch and c in cols and c in tracker
                  else f"t.{c}" if c in stretch and c not in cols
                  else f"p.{c}" for c in header]
        cur = conn.execute(
            f"SELECT {', '.join(select)} FROM {TABLE} p "
            f"LEFT JOIN {TRACKER} t ON t.scan_date = p.scan_date AND t.ticker = p.ticker "
            "ORDER BY p.id")
        risk_i = header.index("stretch_risk") if "stretch_risk" in header else None
        label_i = header.index("stretch_label") if "stretch_label" in header else None
        rows = []
        for r in cur.fetchall():
            row = []
            for i, v in enumerate(r):
                if i == risk_i:
                    v = RISK_WORDS if v == 1 else ""
                elif i == label_i:
                    v = STRETCH_WORDS.get(v, v or "")
                elif v is None:
                    v = ""
                elif isinstance(v, float):
                    v = round(v, 4)
                row.append(v)
            rows.append(row)
    finally:
        conn.close()
    return [STRETCH_HEADERS.get(c, c) for c in header], rows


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
