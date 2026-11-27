#!/usr/bin/env python3
"""
TEST 3 -- Early entry on WAIT names  (table: ab_early_entry_wait)
Added 2026-11-17.

Question: when the final analyst says WAIT with a price trigger ("buy a close above $X"),
is it better to buy straight away at the scan price than to wait for the trigger?
This is the "late entry" problem: by the time the trigger fires the stock has already moved
(median +2.8% above the scan price in the backfill) and it often stalls right after.

Population: exactly Test 2's events -- every WAIT row of the tracker whose reason carries a
parsable price trigger (same parser, sanity check and same-level de-duplication:
ab_breakout_confirmation.find_trigger_events). Nothing here changes the real tracker.

Arms -- same stop, same target, same strategy time stop counted from each arm's own entry
day, exits replayed on the same unadjusted daily bars with Test 1's control engine:
  A  WAIT for the trigger   buy at the close of the first close above the trigger level within
                            14 calendar days of the scan (the live rule). Never fires = no trade.
  B  EARLY: buy at the scan buy at the scan price on the scan date (the tracker's entry).
  C  STAGED (derived)       half at the scan (B) + half when the trigger fires (A).

Results are counted per EVENT (a no-trade counts as 0%), because that is what each policy
earns from the same list of WAIT names. Returns are also compared with the S&P 500 over the
same days. Rows scanned on/after AB_START_DATE are out-of-sample; earlier rows are backfill
(the idea was chosen on that backfill: +1.71% vs +0.17% per event on 102 resolved events).

Usage (from the repo root):
    python ab_tests/ab_early_entry_wait.py            # sync + update + report
    python ab_tests/ab_early_entry_wait.py --report   # report only
"""

import argparse
import logging
from datetime import datetime, timedelta

import ab_common  # noqa: F401  (sets the import path and DB/log paths)
import pandas as pd

from common_utils import keep_awake
from ab_exit_giveback import SECTOR_ETF, completed_bars, extended_flag, stretch_type
from ab_breakout_confirmation import (decide, download, find_trigger_events, moving_avg,
                                      run_trade, spx_change)

log = logging.getLogger("ab_early_entry_wait")

TABLE = ab_common.TABLE_EARLY_ENTRY_WAIT
AB_START_DATE = "2026-11-18"   # idea chosen on scans to 2026-11-17: out-of-sample from here
STAKE_EUR = 1000               # per trade, for the EUR totals in the report
MIN_EVENTS_FOR_DECISION = 40   # resolved out-of-sample events before judging (see README.txt)
DECISION_EDGE_PTS = 0.5        # B must beat A by at least this many % points per event

CREATE_SQL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_date           TEXT NOT NULL,
    ticker              TEXT NOT NULL,
    strategy_type       TEXT,
    sector              TEXT,
    selection_group     TEXT,
    scan_price          REAL,         -- tracker entry at the scan = arm B's buy price
    stop                REAL,
    target              REAL,
    level               REAL,         -- trigger level (parsed, or the MA at the scan close)
    level_kind          TEXT,         -- PRICE / MA20 / MA50 / MA200
    level_source        TEXT,         -- TEXT / NEEDS_MA / COMPUTED
    trigger_text        TEXT,
    window_end          TEXT,         -- last calendar day the trigger may fire (scan + 14 days)
    out_of_sample       INTEGER,      -- 1 if scan_date >= AB_START_DATE

    -- how stretched the stock was at the scan (closes BEFORE the scan date, Test 1 definition)
    own_20d_pct         REAL,
    sector_rs20_pts     REAL,
    stretch_type        TEXT,         -- CALM / STOCK / SECTOR / BOTH

    trigger_status      TEXT,         -- WAITING / FIRED / NOT_FIRED / NO_DATA
    trigger_date        TEXT,
    trigger_vs_scan_pct REAL,         -- how much higher arm A buys than arm B, in %

    -- arm A: WAIT for the trigger (live rule)
    wait_entry_date     TEXT,
    wait_entry          REAL,
    wait_outcome        TEXT,         -- TARGET_HIT / STOP_HIT / CLOSE_DATE_HIT / INVALID / NULL = open
    wait_exit_date      TEXT,
    wait_exit_price     REAL,
    wait_pct            REAL,         -- open trades: marked to the last close
    wait_r              REAL,
    wait_spx_pct        REAL,

    -- arm B: EARLY, buy at the scan
    early_entry_date    TEXT,
    early_entry         REAL,
    early_outcome       TEXT,
    early_exit_date     TEXT,
    early_exit_price    REAL,
    early_pct           REAL,
    early_r             REAL,
    early_spx_pct       REAL,

    -- arm C: STAGED = 0.5 x early_pct + 0.5 x wait_pct (wait = 0 if the trigger never fired)
    staged_pct          REAL,

    resolved            INTEGER DEFAULT 0,   -- 1 = trigger window over and every taken arm closed
    updated_at          TEXT,
    UNIQUE(scan_date, ticker)
)
"""


# ---------------------------------------------------------------- per-arm result
def arm_result(prefix, df, spx, entry_date, entry, row):
    """Replay one entry with the shared exit engine -> dict of `<prefix>_*` columns."""
    out = {f"{prefix}_entry_date": entry_date, f"{prefix}_entry": round(float(entry), 4)}
    ex = run_trade(df, entry_date, entry, row["stop"], row["target"], row["strategy_type"])
    if ex is None:                                   # still open: mark to the last close
        last = df.index[-1].strftime("%Y-%m-%d")
        out[f"{prefix}_pct"] = round((float(df["Close"].iloc[-1]) / entry - 1) * 100, 2)
        out[f"{prefix}_spx_pct"] = spx_change(spx, entry_date, last)
        return out
    out[f"{prefix}_outcome"] = ex["outcome"]
    if ex["outcome"] == "INVALID":                   # fill outside stop/target: no trade
        return out
    out.update({
        f"{prefix}_exit_date": ex["date"],
        f"{prefix}_exit_price": round(ex["price"], 4),
        f"{prefix}_pct": round((ex["price"] / entry - 1) * 100, 2),
        f"{prefix}_r": round((ex["price"] - entry) / (entry - row["stop"]), 3),
        f"{prefix}_spx_pct": spx_change(spx, entry_date, ex["date"]),
    })
    return out


# ---------------------------------------------------------------- main steps
def sync_new_rows(conn):
    """Add Test 2's trigger events that this table doesn't hold yet. Returns how many."""
    added = 0
    for e in find_trigger_events(conn, TABLE):
        conn.execute(f"""
            INSERT OR IGNORE INTO {TABLE}
                (scan_date, ticker, strategy_type, sector, selection_group, scan_price, stop, target,
                 level, level_kind, level_source, trigger_text, window_end, out_of_sample, trigger_status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'WAITING')
        """, (e["scan_date"], e["ticker"], e["strategy_type"], e["sector"], e["selection_group"],
              e["entry"], e["stop"], e["target"], e["level"], e["level_kind"], e["level_source"],
              e["trigger_text"], e["window_end"], int(e["scan_date"] >= AB_START_DATE)))
        added += 1
    return added


def update_open_rows(conn):
    rows = conn.execute(f"SELECT * FROM {TABLE} WHERE resolved = 0").fetchall()
    if not rows:
        print("  Nothing to update")
        return
    start = (pd.Timestamp(min(r["scan_date"] for r in rows)) - timedelta(days=320)).strftime("%Y-%m-%d")
    tickers = {r["ticker"] for r in rows} | {"^GSPC"} | set(SECTOR_ETF.values())
    print(f"  Rows to update: {len(rows)} ({len(tickers)} tickers incl. ETFs) from {start}")
    px = {t: completed_bars(df) for t, df in download(tickers, start).items()}
    spx = px.get("^GSPC")

    for r in rows:
        vals = {}
        if r["stretch_type"] is None:
            own20, rs, _ = extended_flag(px, r["ticker"], r["sector"], r["scan_date"])
            if own20 is not None:            # no price history yet: try again next run
                vals.update(own_20d_pct=own20, sector_rs20_pts=rs, stretch_type=stretch_type(own20, rs))
        df = px.get(r["ticker"])
        if df is None or df.empty:
            vals["trigger_status"] = "NO_DATA"
        else:
            level = r["level"]
            if level is None:                # "close > MA50" with no number: the MA at the scan close
                hist = df[df.index <= pd.Timestamp(r["scan_date"])]
                level = moving_avg(hist["Close"], len(hist) - 1, int(r["level_kind"][2:])) if len(hist) else None
                if level is not None:
                    vals["level"], vals["level_source"] = round(level, 4), "COMPUTED"
            if level is None:
                vals["trigger_status"] = "NO_DATA"
            else:
                f = decide(df, r["scan_date"], level, r["window_end"], r["strategy_type"], r["stop"])
                vals["trigger_status"] = {"PENDING": "WAITING", "NO_CROSS": "NOT_FIRED",
                                          "CROSSED": "FIRED"}[f["status"]]
                if f["status"] == "CROSSED":
                    vals["trigger_date"] = f["cross_date"]
                    vals["trigger_vs_scan_pct"] = round((f["a_entry"] / r["scan_price"] - 1) * 100, 2)
                    vals.update(arm_result("wait", df, spx, f["a_entry_date"], f["a_entry"], r))
                vals.update(arm_result("early", df, spx, r["scan_date"], r["scan_price"], r))

        early, wait = vals.get("early_pct"), vals.get("wait_pct")
        if early is not None:
            vals["staged_pct"] = round(0.5 * early + 0.5 * (wait or 0.0), 2)
        st = vals.get("trigger_status")
        early_done = vals.get("early_outcome") is not None
        wait_done = st == "NOT_FIRED" or vals.get("wait_outcome") is not None
        # NO_DATA is retried every run (a download can fail one night), like Test 2
        vals["resolved"] = int(st in ("FIRED", "NOT_FIRED") and early_done and wait_done)
        vals["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sets = ", ".join(f"{k} = :{k}" for k in vals)
        conn.execute(f"UPDATE {TABLE} SET {sets} WHERE id = :id", {**vals, "id": r["id"]})
    conn.commit()
    s = conn.execute(f"SELECT trigger_status, COUNT(*) FROM {TABLE} GROUP BY 1").fetchall()
    print("  Trigger status: " + ", ".join(f"{a} {b}" for a, b in s))


# ---------------------------------------------------------------- report
def _policy_line(label, per_event, traded, spx_gap):
    t = per_event[traded]
    vs = spx_gap[traded]
    return (f"   {label}: avg per event {per_event.mean():+5.2f}%  median {per_event.median():+5.2f}%"
            f"  | trades {traded.sum():3d}  win {100 * (t > 0).mean() if len(t) else 0:3.0f}%"
            f"  vs S&P {vs.mean() if len(vs) else 0:+5.2f} pts"
            f"  | total EUR {per_event.sum() * STAKE_EUR / 100:+7.0f}")


def report(conn):
    df = pd.read_sql(f"SELECT * FROM {TABLE}", conn)
    print(f"\n=== TEST 3 early entry on WAIT names: {len(df)} trigger events ===")
    if df.empty:
        return
    print("  " + ", ".join(f"{k} {v}" for k, v in df.trigger_status.value_counts().items()))
    x = df[(df.selection_group != "BUBBLE_RESCUED") & df.trigger_status.isin(["FIRED", "NOT_FIRED"])
           & df.early_pct.notna()].copy()
    if x.empty:
        return
    x["A"] = x.wait_pct.fillna(0.0)                  # no trade = 0
    x["B"] = x.early_pct
    x["C"] = x.staged_pct
    x["A_traded"] = x.wait_pct.notna()
    x["B_traded"] = True
    x["A_vs_spx"] = x.wait_pct - x.wait_spx_pct.fillna(0)
    x["B_vs_spx"] = x.early_pct - x.early_spx_pct.fillna(0)
    print("  (events whose trigger window is over; open trades marked to the last close;"
          " bubble rescues excluded)")
    for name, g in (("ALL (backfill + out-of-sample)", x),
                    (f"OUT-OF-SAMPLE (scan >= {AB_START_DATE})", x[x.out_of_sample == 1])):
        fired = (g.trigger_status == "FIRED").sum()
        print(f"\n-- {name}: {len(g)} events ({fired} trigger fired, {len(g) - fired} never fired,"
              f" {int(g.resolved.sum())} fully closed)")
        if g.empty:
            continue
        print(_policy_line("A WAIT for trigger", g.A, g.A_traded, g.A_vs_spx))
        print(_policy_line("B EARLY at scan   ", g.B, g.B_traded, g.B_vs_spx))
        print(_policy_line("C STAGED half/half", g.C, g.B_traded, g.B_vs_spx))
        d = g.B - g.A
        print(f"   B - A per event {d.mean():+5.2f} pts  (B better {(d > 0.01).sum()}, worse {(d < -0.01).sum()})")
        f = g[g.trigger_status == "FIRED"]
        if len(f):
            print(f"   trigger fired: A {f.A.mean():+5.2f}%  B {f.B.mean():+5.2f}%"
                  f"  (A bought a median {f.trigger_vs_scan_pct.median():+.1f}% higher)")
        nf = g[g.trigger_status == "NOT_FIRED"]
        if len(nf):
            print(f"   never fired:   A no trade  B {nf.B.mean():+5.2f}%  (n={len(nf)})")
        for k in ("CALM", "STOCK", "SECTOR", "BOTH"):
            h = g[g.stretch_type == k]
            if len(h):
                print(f"   {k:6} n={len(h):3d}  A {h.A.mean():+5.2f}%  B {h.B.mean():+5.2f}%  C {h.C.mean():+5.2f}%")
    oos = x[(x.out_of_sample == 1) & (x.resolved == 1)]
    print(f"\n  Decision check: {len(oos)}/{MIN_EVENTS_FOR_DECISION} fully closed out-of-sample events."
          f" B wins if its average per event beats A by >= {DECISION_EDGE_PTS} pts (README.txt).")
    if len(oos) >= MIN_EVENTS_FOR_DECISION:
        edge = (oos.B - oos.A).mean()
        print(f"  -> B - A = {edge:+.2f} pts per event: {'B WINS' if edge >= DECISION_EDGE_PTS else 'NOT PROVEN'}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="TEST 3 -- early entry on WAIT names (shadow A/B)")
    ap.add_argument("--report", action="store_true", help="print the A/B comparison only")
    args = ap.parse_args(argv)

    ab_common.start("ab_early_entry_wait")
    print(f"=== TEST 3 ab_early_entry_wait === {datetime.now():%Y-%m-%d %H:%M:%S}")
    conn = ab_common.open_db()
    conn.execute(CREATE_SQL)

    if not args.report:
        added = sync_new_rows(conn)
        conn.commit()
        print(f"  New trigger events: {added}")
        update_open_rows(conn)
    report(conn)
    conn.close()


if __name__ == "__main__":
    keep_awake()
    main()
