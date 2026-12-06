#!/usr/bin/env python3
"""
scan/scan_logger.py — reads scan_test_group.json (written by /scan's Test Group
Log step) and loads it into the scan_test_group SQLite table.

============================================================================
SESSION HANDOFF NOTE (2026-09-08) — read this before touching the tracking
system again, especially if picking this up with no prior conversation
context.

>>> NEXT SESSION STARTS HERE: rewrite scan_backtest.py for the new SQLite
>>> schema (data/scan_tracking.db, scan_test_group table). It currently
>>> still targets the discarded logs/scan_candidates.jsonl design and will
>>> not work against this file's output. Full requirements are in
>>> "NOT DONE YET / NEXT STEPS" below — read decision #1-8 above it first,
>>> the rewrite won't make sense without that context (esp. #5 on why it's
>>> one table not two, and #6/#7 on dedup + expected_close_date, since
>>> resolve logic needs to respect both).
============================================================================

THE GOAL (why this exists at all):
Build a system to track /scan's daily picks over time, to find out whether
the selection methodology actually predicts good outcomes — not just "did
the user's real trades work" (trades/trade_logger.py already does that), but "is
CONFIRMED actually better than CAUTION, does conviction level matter, does
the deep research pass actually add value." This is a forward-test /
paper-trading harness for the scan methodology itself.

KEY DESIGN DECISIONS FROM TODAY'S SESSION, IN ORDER:

1. Not every ticker /scan touches gets the same depth of analysis. There's
   a funnel: Step 4 (mechanical CONFIRMED/CAUTION cross-reference, cheap,
   covers everyone) -> a target_atr >= 2.4 gate (only some CONFIRMED tickers pass)
   -> Steps 5-9 (real strategy/alt-data/institutional/risk-manager verdicts,
   only for tickers that passed the target_atr gate) -> Step 5 specifically (real
   market-researcher web research) only for High conviction (mandatory) +
   top 10 Medium conviction by f_score (also mandatory, drawn from the
   target_atr-qualified pool only). Logging everything with no marker for how much
   analysis actually backed it would confound "research helps" with "this
   was already the strongest candidate." See .claude/commands/scan.md's
   "Steps 5-9 scope" sections and Step 5 for the formal rules.

2. /scan ITSELF writes the results (not a script recomputing from
   market_data.json/fundamental_data.json after the fact) — because a
   mechanical recompute cannot see what a real research pass found. Example
   that proved this mattered: TSN on 2026-09-08 mechanically looked like a
   clean TURNAROUND setup (trend down + reversal), but market-researcher
   found an active, worsening guidance-cut cycle (2nd cut in a month) with
   no confirmed reversal signal — real analysis disqualified it; a
   mechanical recompute would have logged it as a good TURNAROUND anyway.
   See scan.md's "Test Group Log" section (added today, right after Step 9)
   for exactly what /scan writes to data/scan_test_group.json and why.

3. The tracked population ("test group") = ALL High conviction CONFIRMED
   tickers + the top 10 Medium conviction CONFIRMED tickers by f_score
   (that top 10 drawn only from Medium CONFIRMED tickers that already
   passed the target_atr >= 2.4 gate — a ticker that can't be traded on R:R
   grounds is never worth spending research budget on). This keeps daily
   research volume to a predictable ~15 tickers rather than scaling with
   the full CONFIRMED list — scan.md's own documented history shows a full
   agent stack across 74 tickers with no forking blew the token budget
   before finishing (vs. 41 tickers working fine).

4. An EARLIER, DIFFERENT version of this file existed today: it read
   market_data.json/fundamental_data.json directly and mechanically
   recomputed CONFIRMED/CAUTION + a strategy_type classifier (including a
   POSITION-eligibility proxy: weinstein_stage2_proxy() approximated
   Weinstein Stage 2 from daily MA50/MA200/trend since no weekly OHLCV
   exists in this pipeline, and classify_lynch_category() approximated
   Lynch's Stalwart/FastGrower/Cyclical categories from earnings_growth
   and sector). That version wrote to logs/scan_candidates.jsonl and was
   meant to capture the FULL CONFIRMED+CAUTION list (~107 tickers/day),
   no LLM session required. IT WAS DELIBERATELY DISCARDED (explicit user
   instruction: "just overwrite it") in favor of this narrower,
   research-backed design. If the broader mechanical capture is ever
   wanted again (see "NOT DONE YET" below), that classification logic
   will need to be rebuilt — it is not preserved anywhere in the codebase
   anymore, only in this session's conversation history.

5. Single table, not two (open vs. closed). Considered a two-table split
   (open tickers vs. closed/resolved tickers) but rejected it: a "closed"
   table still needs every field a candidate has (ticker, entry, stop,
   target, strategy_type, etc.) to be meaningful, not just outcome columns
   — so it isn't actually narrower, just a duplicate schema. Resolving a
   row would also require insert-into-closed + delete-from-open as two
   operations that must succeed together, vs. one atomic UPDATE on a
   single table. Went with one table (scan_test_group) with nullable
   outcome columns instead.

6. Dedup behavior: if a ticker is reselected (e.g. BEN CONFIRMED again
   tomorrow) while it ALREADY has an unresolved (outcome IS NULL) row from
   a prior day, compare final_verdict on the ladder BUY > WAIT > PASS >
   None (see VERDICT_RANK / verdict_rank()). Insert a NEW row only if
   today's verdict is a strict step UP from the open row's (e.g. WAIT ->
   BUY, PASS -> WAIT); otherwise SKIP — don't insert, don't update the
   existing one. Same-level or downgraded reappearances are ignored; the
   original row stays the tracked sample. After an upgrade the ticker has
   two open rows (the older non-BUY one is NOT closed) — the resolve step
   must handle both independently. (Originally a pure skip, chosen among
   skip / update-in-place / insert linked-by-streak-id; upgraded to the
   ladder rule on 2026-09-11 so a WAIT that later becomes a BUY is
   captured as its own sample.)

7. expected_close_date: computed at insert time as scan_date + the
   strategy_type's time-stop window in trading days (from
   strategy-analyst.md's own table: MOMENTUM=7, SWING=15, POSITION=30,
   TURNAROUND=45, EVENT=3). Mon-Fri counting only, no market holiday
   calendar — a soft "go check this" target, not a hard cutoff.

8. data/scan_test_group.json is OVERWRITTEN by /scan every run (not a
   dated file per day) — deliberate, to avoid a pile of per-day files
   accumulating over a months-long test. This creates a real risk: if
   /scan runs twice without this script running in between, the first
   day's results are lost with no trace. FIXED (2026-09-08, same session):
   scan.md's "Test Group Log" step now explicitly instructs /scan to run
   `python scan/scan_logger.py` itself, immediately after writing the JSON,
   before moving on to Step 10 — not deferred to the user to remember. The
   loss window only reopens if that instruction is skipped or a session
   ends between the JSON write and the scan/scan_logger.py call.

NOT DONE YET / NEXT STEPS:

- scan_backtest.py (the sibling script) has NOT been updated for this new
  SQLite schema — it still expects the old logs/scan_candidates.jsonl
  format from the discarded mechanical version. It needs a full rewrite:
  read from data/scan_tracking.db's scan_test_group table, resolve rows
  where outcome IS NULL by walking price history forward (reuse
  trades/backtest.py's simulate_trade() the way the old version did), and UPDATE
  the row in place (not insert-elsewhere) with outcome/exit_date/
  exit_price/days_held/r_achieved/max_favorable_pct/max_adverse_pct/
  resolved_at. expected_close_date is a natural "is this overdue" signal
  for that resolve step.
- The broader, mechanical, ALL-CONFIRMED+CAUTION capture (~107 tickers/day,
  no research, no LLM needed) was explicitly deferred, not abandoned —
  "we will add it later" (user's words). If resurrected, it's a different
  table/source, not a replacement for scan_test_group.
- This script has not yet been run end-to-end against a real
  data/scan_test_group.json produced by an actual /scan session under the
  new scan.md rules (only tested conceptually during design). Do that
  before trusting it.
============================================================================
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401


import json, sqlite3, sys
from datetime import datetime, timedelta
from pathlib import Path

from config import SCAN_TRACKING_TABLE, SCAN_TEST_GROUP_HISTORY_DIR
from common_utils import save_daily_copy

DB_PATH   = "data/scan_tracking.db"
JSON_PATH = "data/scan_test_group.json"   # fixed name, overwritten by every /scan; a dated
                                          # copy goes to data/scan_test_group_history/ (main())
TABLE     = SCAN_TRACKING_TABLE  # new table; scan_test_group is the frozen old one

# strategy-analyst.md's own time-stop table (trading days)
STRATEGY_TIME_STOP = {
    "MOMENTUM":   7,
    "SWING":      15,
    "POSITION":   30,
    "TURNAROUND": 45,
    "EVENT":      3,
}
DEFAULT_TIME_STOP = 15  # SWING fallback if strategy_type is missing/unrecognized

# Minimum distance for the TRACKED target, in R (R = entry - stop). The
# pipeline's consolidation targets are often just nearby resistance, 0.1-2%
# above entry, so any ordinary day 'hits' them and the row closes and gets
# re-picked on the next scan. RISK.md's floor is 1.2:1, so a row is tracked
# against max(pipeline target, entry + 1.2R); the pipeline's own target is
# kept in target_pipeline (rr_planned stays the pipeline's R:R, i.e. it
# pairs with target_pipeline). Added 2026-10-10.
TARGET_FLOOR_R = 1.2

# Verdict ladder for the reselection rule: a ticker that already has an open
# row is only re-inserted when today's verdict is a step UP from that row.
# this allows only the latest buy to be inserted even if they are already present in the table as a non-buy, and allows a WAIT to be upgraded to a BUY later.
VERDICT_RANK = {"BUY": 3, "WAIT": 2, "PASS": 1}


def verdict_rank(verdict):
    """Map a final_verdict string to its rung on VERDICT_RANK; 0 for None or
    anything unrecognized. Uses substring match so 'BUY — REDUCED (50%)'
    counts as BUY regardless of dash style or sizing suffix."""
    for name, rank in VERDICT_RANK.items():
        if name in (verdict or ""):
            return rank
    return 0

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS scan_test_group (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,

    scan_date                TEXT NOT NULL,
    ticker                   TEXT NOT NULL,
    conviction                TEXT,
    setup                     TEXT,
    entry                     REAL,
    stop                      REAL,
    target                    REAL,
    rr_planned                 REAL,
    f_score                    REAL,
    rating                     TEXT,
    sector                     TEXT,
    strategy_type               TEXT,
    alt_data_score               REAL,
    institutional_score          REAL,
    institutional_alignment       TEXT,
    risk_manager_verdict          TEXT,
    risk_manager_reason           TEXT,
    final_verdict                 TEXT,
    final_verdict_reason          TEXT,
    research_summary              TEXT,
    expected_close_date           TEXT,

    outcome                       TEXT,
    exit_date                     TEXT,
    exit_price                    REAL,
    days_held                     INTEGER,
    r_achieved                    REAL,

    -- Daily tracking written by scan/scan_daily_update.py (level-based, added
    -- 2026-09-23). max_high/min_low are the best/worst PRICE reached while the
    -- row was open, capped at target/stop; day_close_price + gain_pct are
    -- refreshed on every run.
    day_close_price               REAL,
    gain_pct                      REAL,
    sp500_gain_pct                REAL,
    sp500_entry_close             REAL,
    max_high                      REAL,
    max_high_date                 TEXT,
    min_low                       REAL,
    min_low_date                  TEXT,

    -- Superseded by max_high/min_low above; kept so historical rows stay
    -- readable. Nothing writes these any more (trades/backtest.py's same-named
    -- fields are its own dicts, not this table).
    max_favorable_pct             REAL,
    max_adverse_pct               REAL,
    resolved_at                   TEXT,

    UNIQUE(scan_date, ticker)
);
"""

INSERT_SQL = """
INSERT OR IGNORE INTO scan_test_group (
    scan_date, ticker, conviction, setup, entry, stop, target, rr_planned,
    f_score, rating, sector, strategy_type, alt_data_score,
    institutional_score, institutional_alignment, risk_manager_verdict,
    risk_manager_reason, final_verdict, final_verdict_reason,
    research_summary, expected_close_date
) VALUES (
    :scan_date, :ticker, :conviction, :setup, :entry, :stop, :target, :rr_planned,
    :f_score, :rating, :sector, :strategy_type, :alt_data_score,
    :institutional_score, :institutional_alignment, :risk_manager_verdict,
    :risk_manager_reason, :final_verdict, :final_verdict_reason,
    :research_summary, :expected_close_date
);
"""

# The single source of truth for column order (everything in CREATE_TABLE_SQL
# except the `id` primary key, in the order it should physically appear).
# CREATE TABLE IF NOT EXISTS only applies to a brand-new DB file — a DB that
# already exists (e.g. data/scan_tracking.db from before 2026-09-09's
# buy/not-buy/final-analyst layer was added) keeps its old column set and
# order forever unless something explicitly fixes it. `ALTER TABLE ADD
# COLUMN` alone isn't enough for that: SQLite always appends a new column at
# the end, so a column added after the fact (final_verdict/final_verdict_reason)
# would sit after `resolved_at` instead of next to `risk_manager_verdict`
# where CREATE_TABLE_SQL actually declares it — correct set, wrong order.
DESIRED_COLUMNS = [
    ("scan_date",                "TEXT"),
    ("ticker",                   "TEXT"),
    ("conviction",                "TEXT"),
    ("setup",                     "TEXT"),
    ("entry",                     "REAL"),
    ("stop",                      "REAL"),
    ("target",                    "REAL"),
    ("rr_planned",                "REAL"),
    ("f_score",                   "REAL"),
    ("rating",                    "TEXT"),
    ("sector",                    "TEXT"),
    ("strategy_type",             "TEXT"),
    ("alt_data_score",            "REAL"),
    ("institutional_score",       "REAL"),
    ("institutional_alignment",   "TEXT"),
    ("risk_manager_verdict",      "TEXT"),
    ("risk_manager_reason",       "TEXT"),
    ("final_verdict",             "TEXT"),
    ("final_verdict_reason",      "TEXT"),
    ("research_summary",          "TEXT"),
    ("expected_close_date",       "TEXT"),
    ("outcome",                   "TEXT"),
    ("exit_date",                 "TEXT"),
    ("exit_price",                "REAL"),
    ("days_held",                 "INTEGER"),
    ("r_achieved",                "REAL"),
    ("day_close_price",           "REAL"),
    ("gain_pct",                  "REAL"),
    ("sp500_gain_pct",            "REAL"),
    ("sp500_entry_close",         "REAL"),
    ("max_high",                  "REAL"),
    ("max_high_date",             "TEXT"),
    ("min_low",                   "REAL"),
    ("min_low_date",              "TEXT"),
    ("max_favorable_pct",         "REAL"),
    ("max_adverse_pct",           "REAL"),
    ("resolved_at",               "TEXT"),
]

# Columns for the new TABLE: every DESIRED_COLUMNS column, in the same order,
# plus the selection group and the bubble-watch rescue fields. Derived from
# DESIRED_COLUMNS (not a hand-copied list) so the two tables can never drift
# apart on their shared core columns.
#   selection_group  -> right after conviction: HIGH / MEDIUM_POOL / BUBBLE_RESCUED
#   bubble_* fields  -> right after research_summary; NULL for non-rescued rows,
#                       copied from data/rescued_bw.json for BUBBLE_RESCUED rows
SELECTION_GROUP_COLUMN = ("selection_group", "TEXT")
BUBBLE_RESCUE_COLUMNS = [
    ("bubble_etf",                "TEXT"),
    ("bubble_stage",              "INTEGER"),
    ("bubble_theme",              "TEXT"),
    ("normal_rank",               "INTEGER"),
    ("rescue_score",              "REAL"),
]

# Stretch risk label (2026-12-04), right after rating. Computed here at log time
# with the same function and thresholds as Test 1 (ab_tests/ab_exit_giveback.py):
# stock 20-session return and sector ETF vs S&P over closes before scan_date.
# A label only -- it never changes the verdict.
STRETCH_COLUMNS = [
    ("stretch_own20_pct",         "REAL"),     # stock return over the last 20 sessions, %
    ("stretch_sector_rs20_pts",   "REAL"),     # sector ETF minus S&P over 20 sessions, pts
    ("stretch_label",             "TEXT"),     # CALM / STOCK / SECTOR / BOTH
    ("stretch_risk",              "INTEGER"),  # 1 = BOTH + Undervalued (HIGH STRETCH RISK)
]

# conviction -> selection_group for quality-pool rows (rescued rows are
# tagged BUBBLE_RESCUED in main() regardless of conviction).
SELECTION_GROUPS = {"High": "HIGH", "Medium": "MEDIUM_POOL"}

TRACKING_COLUMNS = []
for _col in DESIRED_COLUMNS:
    TRACKING_COLUMNS.append(_col)
    if _col[0] == "target":
        TRACKING_COLUMNS.append(("target_pipeline", "REAL"))  # see TARGET_FLOOR_R
    elif _col[0] == "conviction":
        TRACKING_COLUMNS.append(SELECTION_GROUP_COLUMN)
    elif _col[0] == "research_summary":
        TRACKING_COLUMNS.extend(BUBBLE_RESCUE_COLUMNS)
    elif _col[0] == "rating":
        TRACKING_COLUMNS.extend(STRETCH_COLUMNS)

# CREATE / INSERT for the new TABLE, both generated from TRACKING_COLUMNS so
# the table shape and the insert can't disagree. Same contract as the old
# table: id primary key, one row per (scan_date, ticker), and the insert only
# writes the columns /scan itself produces (scan_date .. expected_close_date)
# -- everything after that (outcome, exit_*, max_high, gain_pct, ...) is
# filled in later by scan/scan_daily_update.py.
_tracking_names = [c for c, _ in TRACKING_COLUMNS]
TRACKING_INSERT_COLUMNS = _tracking_names[: _tracking_names.index("expected_close_date") + 1]

TRACKING_CREATE_SQL = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} (\n"
    "    id INTEGER PRIMARY KEY AUTOINCREMENT,\n"
    + "".join(
        f"    {c} {t}{' NOT NULL' if c in ('scan_date', 'ticker') else ''},\n"
        for c, t in TRACKING_COLUMNS
    )
    + "    UNIQUE(scan_date, ticker)\n"
    ");"
)

TRACKING_INSERT_SQL = (
    f"INSERT OR IGNORE INTO {TABLE} (\n    "
    + ", ".join(TRACKING_INSERT_COLUMNS)
    + "\n) VALUES (\n    "
    + ", ".join(f":{c}" for c in TRACKING_INSERT_COLUMNS)
    + "\n);"
)


def migrate_schema(conn):
    """Idempotent: brings an existing scan_test_group table's column SET and
    ORDER in line with DESIRED_COLUMNS / CREATE_TABLE_SQL. No-ops if a fresh
    CREATE_TABLE_SQL already produced the right shape (the common case)."""
    existing = [row[1] for row in conn.execute("PRAGMA table_info(scan_test_group)")]
    desired_names = [c for c, _ in DESIRED_COLUMNS]
    if [c for c in existing if c != "id"] == desired_names:
        return  # already correct set and order — nothing to do

    # Phase 1: add any genuinely missing columns (cheap, safe, preserves data)
    # so phase 2's rebuild can select every desired column without erroring.
    for col, coltype in DESIRED_COLUMNS:
        if col not in existing:
            conn.execute(f"ALTER TABLE scan_test_group ADD COLUMN {col} {coltype}")

    # Phase 2: rebuild with the correct column order. SQLite has no
    # "ALTER TABLE ... reorder column" — the standard, safe pattern is
    # rename-old -> create-new-with-right-shape -> copy -> drop-old.
    conn.execute("ALTER TABLE scan_test_group RENAME TO scan_test_group_reorder_old")
    conn.execute(CREATE_TABLE_SQL)
    cols_csv = ", ".join(desired_names)
    conn.execute(
        f"INSERT INTO scan_test_group (id, {cols_csv}) "
        f"SELECT id, {cols_csv} FROM scan_test_group_reorder_old"
    )
    conn.execute("DROP TABLE scan_test_group_reorder_old")


def ensure_tracking_columns(conn):
    """Add any TRACKING_COLUMNS missing from an existing table (appended at the
    end -- every reader uses column names, so the order does not matter)."""
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    for col, coltype in TRACKING_COLUMNS:
        if col not in existing:
            conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN {col} {coltype}")


def add_stretch(rows, scan_date):
    """Fill the stretch_* fields on each row. Never fails the import: if the
    prices can't be fetched, keep any values already in the JSON, else NULL."""
    for c in rows:
        for col, _ in STRETCH_COLUMNS:
            c.setdefault(col, None)
    if not rows:
        return
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ab_tests"))
        import yfinance as yf
        from ab_exit_giveback import extended_flag, stretch_type, SECTOR_ETF

        syms = {"^GSPC"} | {c["ticker"] for c in rows}
        syms |= {SECTOR_ETF[c["sector"]] for c in rows if c.get("sector") in SECTOR_ETF}
        px = {}
        for s in sorted(syms):
            h = yf.Ticker(s).history(period="6mo")
            if len(h):
                px[s] = h.tz_localize(None)
        for c in rows:
            own20, rs, _ = extended_flag(px, c["ticker"], c.get("sector"), scan_date)
            if own20 is None and rs is None:
                continue                      # no prices: keep the JSON values
            c["stretch_own20_pct"] = own20
            c["stretch_sector_rs20_pts"] = rs
            c["stretch_label"] = stretch_type(own20, rs)
    except Exception as e:                    # network / yfinance trouble
        print(f"  ⚠ stretch not computed ({e}); using JSON values where present")
    for c in rows:
        if c["stretch_label"] is not None:
            c["stretch_risk"] = int(c["stretch_label"] == "BOTH" and c.get("rating") == "Undervalued")


def add_trading_days(start, n):
    """Mon-Fri count only — does not account for market holidays.
    expected_close_date is a soft target for 'go check this,' not a hard
    cutoff, so this approximation is treated as good enough for now."""
    d = start
    added = 0
    while added < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d


def main():
    if not Path(JSON_PATH).exists():
        print(f"  No {JSON_PATH} found — nothing to import.")
        return

    with open(JSON_PATH, encoding="utf-8") as f:
        data = json.load(f)

    scan_date     = data["scan_date"]
    scan_date_obj = datetime.strptime(scan_date, "%Y-%m-%d").date()
    # keep this scan's JSON before the next /scan overwrites it (dated by scan_date)
    saved = save_daily_copy(JSON_PATH, SCAN_TEST_GROUP_HISTORY_DIR, day=scan_date)
    print(f"  Dated copy: {saved}" if saved else "  ⚠ dated copy of scan_test_group.json NOT saved")
    candidates    = data["candidates"]
    # Step 12b (bubble watch rescue) rows; absent in files written before it
    # existed, so default to none rather than failing on an older JSON.
    rescued       = data.get("rescued_candidates", [])

    # Tag every row with its selection group. Quality-pool rows get theirs
    # from conviction (that's how they qualified); rescued rows are always
    # BUBBLE_RESCUED, whatever their technical conviction. Pool rows come
    # first, so if a ticker is in both lists on the same day the pool row
    # wins and the rescued one is dropped by UNIQUE(scan_date, ticker).
    for c in candidates:
        c["selection_group"] = SELECTION_GROUPS.get(c.get("conviction"))
    for c in rescued:
        c["selection_group"] = "BUBBLE_RESCUED"

    conn = sqlite3.connect(DB_PATH)
    # Only the new TABLE is written from here on; scan_test_group is the
    # frozen old-rules table (CREATE_TABLE_SQL / migrate_schema() are kept
    # for it but no longer run).
    conn.execute(TRACKING_CREATE_SQL)
    ensure_tracking_columns(conn)
    add_stretch(candidates + rescued, scan_date)

    # Open (unresolved) rows from prior days, keyed by ticker, with the
    # final_verdict they were logged with. ORDER BY id so that if a ticker
    # has more than one open row (after an upgrade insert), the newest
    # verdict is the one kept in the dict. Only the new TABLE counts -- a
    # ticker still open in scan_test_group doesn't block a new row here.
    open_tickers = {row[0]: row[1] for row in conn.execute(
        f"SELECT ticker, final_verdict FROM {TABLE} "
        "WHERE outcome IS NULL ORDER BY id"
    )}

    # Per-group counters: [in JSON, inserted, skipped open, skipped duplicate]
    # -- the groups are what the new table exists to compare, so report each.
    counts = {}
    for c in candidates + rescued:
        n = counts.setdefault(c["selection_group"], [0, 0, 0, 0])
        n[0] += 1
        c.setdefault("risk_manager_reason", None)
        c.setdefault("final_verdict", None)
        c.setdefault("final_verdict_reason", None)
        for col, _ in BUBBLE_RESCUE_COLUMNS:  # NULL for non-rescued rows
            c.setdefault(col, None)

        # Reselection rule: skip unless today's verdict outranks the open row's.
        if c["ticker"] in open_tickers:
            if verdict_rank(c["final_verdict"]) <= verdict_rank(open_tickers[c["ticker"]]):
                n[2] += 1
                continue

        c["scan_date"] = scan_date
        # Tracked target floor (see TARGET_FLOOR_R): keep the pipeline target in
        # target_pipeline, raise target to entry + 1.2R when it sits closer.
        c["target_pipeline"] = c["target"]
        risk = (c["entry"] - c["stop"]) if c["entry"] is not None and c["stop"] is not None else None
        if risk and risk > 0 and c["target"] is not None:
            c["target"] = round(max(c["target"], c["entry"] + TARGET_FLOOR_R * risk), 4)
        time_stop = STRATEGY_TIME_STOP.get(c.get("strategy_type"), DEFAULT_TIME_STOP)
        c["expected_close_date"] = add_trading_days(scan_date_obj, time_stop).isoformat()

        cur = conn.execute(TRACKING_INSERT_SQL, c)
        if cur.rowcount:
            n[1] += 1
        else:
            n[3] += 1

    conn.commit()
    conn.close()

    print(f"  Scan date: {scan_date}")
    print(f"  Candidates in JSON: {len(candidates)} pool + {len(rescued)} bubble-rescued")
    print(f"  Table: {TABLE}")
    print(f"  {'GROUP':<16} {'IN JSON':>7} {'INSERTED':>8} {'SKIP OPEN':>9} {'SKIP DUP':>8}")
    for group, (in_json, ins, sk_open, sk_dup) in counts.items():
        print(f"  {str(group):<16} {in_json:>7} {ins:>8} {sk_open:>9} {sk_dup:>8}")
    totals = [sum(col) for col in zip(*counts.values())] or [0, 0, 0, 0]
    print(f"  {'TOTAL':<16} {totals[0]:>7} {totals[1]:>8} {totals[2]:>9} {totals[3]:>8}")
    print("  SKIP OPEN = ticker already open in this table (from a prior day or an")
    print("              earlier run today), verdict not upgraded")
    print("  SKIP DUP  = same-day row already present (e.g. a rescued ticker that")
    print("              was also in the quality pool -- the pool row wins)")
    labels = {}
    for c in candidates + rescued:
        labels[c.get("stretch_label") or "n/a"] = labels.get(c.get("stretch_label") or "n/a", 0) + 1
    words = {"CALM": "no big run-up", "STOCK": "stock ran up", "SECTOR": "sector ran up",
             "BOTH": "stock+sector ran up"}
    print("  Run-up before the scan: " + ", ".join(f"{words.get(k, k)} {v}" for k, v in sorted(labels.items())))
    high = [c["ticker"] for c in candidates + rescued if c.get("stretch_risk") == 1]
    print(f"  ⚠ HIGH RISK (stock+sector ran up and rated Undervalued): {', '.join(high) if high else 'none'}")


if __name__ == "__main__":
    main()
