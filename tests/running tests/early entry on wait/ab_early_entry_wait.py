#!/usr/bin/env python3
"""
TEST 3 -- Early entry on WAIT names  (table: ab_early_entry_wait)
Added 2026-11-17.

Question: when the final analyst says WAIT with a price trigger ("buy a close above $X"),
is it better to buy straight away at the scan price than to wait for the trigger?
This is the "late entry" problem: by the time the trigger fires the stock has already moved
(median +2.8% above the scan price in the backfill) and it often stalls right after.

Population: every WAIT row of the tracker whose reason carries a parsable price trigger
("close > $X", "close >= 1% above EUR X", "close above MA200 $X", "close > MA50"), after a
sanity check and a same-level de-duplication (find_trigger_events below). Until 2026-12-08
Test 2 (breakout confirmation) used the very same events; when Tests 1 and 2 were closed and
their scripts removed, the parser and the exit engine were moved here unchanged.
Nothing here changes the real tracker.

Arms -- same stop, same target, same strategy time stop counted from each arm's own entry
day, exits replayed on the same unadjusted daily bars with one exit engine (replay below,
same conventions as scan/scan_daily_update.py):
  A  WAIT for the trigger   buy at the close of the first close above the trigger level within
                            14 calendar days of the scan (the live rule). Never fires = no trade.
  B  EARLY: buy at the scan buy at the scan price on the scan date (the tracker's entry).
  C  STAGED (derived)       half at the scan (B) + half when the trigger fires (A).

Results are counted per EVENT (a no-trade counts as 0%), because that is what each policy
earns from the same list of WAIT names. Returns are also compared with the S&P 500 over the
same days. Rows scanned on/after AB_START_DATE are out-of-sample; earlier rows are backfill
(the idea was chosen on that backfill: +1.71% vs +0.17% per event on 102 resolved events).

Usage (from the repo root):
    python "tests/running tests/early entry on wait/ab_early_entry_wait.py"            # sync + update + report
    python "tests/running tests/early entry on wait/ab_early_entry_wait.py" --report   # report only
(Nightly: the 22:45 task's action 2 runs it through the root launcher scan_shadow_exit.py.
Until 2026-12-08 this lived in ab_tests/, run by ab_tests/run_all_ab_tests.py.)
Full description, decision rule and history: README.txt in this folder.
"""

import argparse
import logging
import re
from datetime import date, datetime, timedelta

import ab_common  # noqa: F401  (sets the import path and DB/log paths)
import pandas as pd
import yfinance as yf

from config import SCAN_TRACKING_TABLE
from common_utils import keep_awake
from scan_logger import STRATEGY_TIME_STOP, DEFAULT_TIME_STOP, add_trading_days
from stretch_label import SECTOR_ETF, extended_flag, stretch_type

log = logging.getLogger("ab_early_entry_wait")

SOURCE_TABLE = SCAN_TRACKING_TABLE    # scan_tracking_bubble_watch
TABLE = ab_common.TABLE_EARLY_ENTRY_WAIT
AB_START_DATE = "2026-11-18"   # idea chosen on scans to 2026-11-17: out-of-sample from here
STAKE_EUR = 1000               # per trade, for the EUR totals in the report
MIN_EVENTS_FOR_DECISION = 40   # resolved out-of-sample events before judging (see README.txt)
DECISION_EDGE_PTS = 0.5        # B must beat A by at least this many % points per event

# Trigger events (same values Test 2 used, so the 266 backfill events stay the same)
WINDOW_DAYS    = 14     # calendar days after the scan a WAIT trigger stays live (~10 sessions)
SANITY_PCT     = 20.0   # a parsed level further than this from the scan price is a mis-parse
SAME_LEVEL_PCT = 1.0    # a repeat WAIT within this % of a live event's level is the same event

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

    -- how stretched the stock was at the scan (closes BEFORE the scan date, scan/stretch_label.py)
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


# ---------------------------------------------------------------- trigger parser
# (moved unchanged from ab_breakout_confirmation.py, Test 2, removed 2026-12-08)
_NUM = r"(?P<num>\d[\d,]*(?:\.\d+)?)"
TRIGGER_RE = re.compile(
    r"(?P<who>\b[A-Z]{2,5}\s+)?"                      # "SMH close ..." = another ticker's trigger
    r"(?P<paren>\(\s*)?"                              # "(close > ...)" = an aside / stale trigger
    r"close\s+(?:back\s+)?"
    r"(?:>=?|above|over)\s*"
    r"(?:\d+(?:\.\d+)?%\s*above\s+)?"                 # "close >= 1% above ..."
    r"(?:the\s+)?"
    r"(?:(?:20d|20-day|52w)\s+high\s+)?"
    r"(?:(?P<ma>MA(?:200|50|20)(?!\d))\s*)?"
    r"(?:resistance\s+)?"
    r"(?P<cparen>\(\s*)?~?\s*"
    r"(?P<cur>\$|EUR\s?|€|�)?\s*"
    + _NUM +
    r"(?P<pence>p)?"
    r"(?!\d|\.\d|\s*[x%])",
    re.I,
)
TRIGGER_MA_ONLY_RE = re.compile(
    r"(?P<who>\b[A-Z]{2,5}\s+)?(?P<paren>\(\s*)?"
    r"close\s+(?:back\s+)?(?:>=?|above|over)\s*(?:the\s+)?(?P<ma>MA(?:200|50|20)(?!\d))\b",
    re.I,
)


def is_us(ticker):
    return "." not in ticker


def _foreign(m, ticker):
    """True if the match is another instrument's trigger (e.g. 'SMH close >= MA20')
    or an aside in brackets."""
    who = (m.group("who") or "").strip()
    if who and who.upper() == who and who != ticker.split(".")[0]:
        return True
    return bool(m.group("paren"))


def parse_trigger(reason, ticker):
    """-> (level or None, kind, source, snippet). kind PRICE/MA20/MA50/MA200;
    source TEXT, or NEEDS_MA when the MA is named without a usable number."""
    if not reason:
        return None, None, None, None
    text = reason
    i = text.lower().find("trigger:")
    if i >= 0:                       # new-format reasons: only read the trigger clause
        text = text[i:]
        # Conditional triggers are not a plain price level (fixed 2026-12-12): "after the report on
        # 2026-12-18, then close above $30.00" (CCL) must not count as "close above $30.00" before
        # the report, and "pullback holding $X" is a level to hold from above, not to cross.
        # Same check as Test 4's parse_trigger. Before the fix 7 rows (ADSK, MDT, PDD, DLTR, ACN,
        # CCL, PAYX) were read as plain close-above triggers, and Test 4 / Test 5 took them over.
        if text[len("trigger:"):].strip().lower().startswith(("after the report", "pullback")):
            return None, None, None, None
    for m in TRIGGER_RE.finditer(text):
        if _foreign(m, ticker):
            continue
        cur = (m.group("cur") or "").strip().upper()
        if is_us(ticker) and cur in ("EUR", "€", "�"):
            continue                 # "(EUR 121.8)" is a conversion of a USD level
        level = float(m.group("num").replace(",", ""))
        kind = (m.group("ma") or "PRICE").upper()
        return level, kind, "TEXT", m.group(0).strip()
    for m in TRIGGER_MA_ONLY_RE.finditer(text):
        if _foreign(m, ticker):
            continue
        return None, m.group("ma").upper(), "NEEDS_MA", m.group(0).strip()
    return None, None, None, None


def find_trigger_events(conn, table):
    """WAIT rows of the source table with a parsable price trigger that `table` doesn't
    hold yet, after the sanity check and the same-level de-duplication.
    Returns a list of dicts: the source row's fields plus level / kind / source / snippet /
    window_end."""
    have = {(r[0], r[1]) for r in conn.execute(f"SELECT scan_date, ticker FROM {table}")}
    events = {}
    for r in conn.execute(f"SELECT ticker, level, window_end FROM {table} WHERE level IS NOT NULL"):
        events.setdefault(r[0], []).append((r[1], r[2]))
    src = conn.execute(f"""
        SELECT scan_date, ticker, strategy_type, sector, selection_group, entry, stop, target,
               final_verdict_reason
        FROM {SOURCE_TABLE}
        WHERE final_verdict = 'WAIT' AND entry IS NOT NULL AND stop IS NOT NULL
          AND target IS NOT NULL AND entry > stop
        ORDER BY scan_date, ticker
    """).fetchall()
    out = []
    for s in src:
        if (s["scan_date"], s["ticker"]) in have:
            continue
        level, kind, source, snippet = parse_trigger(s["final_verdict_reason"], s["ticker"])
        if kind is None:
            continue
        if level is not None and abs(level / s["entry"] - 1) * 100 > SANITY_PCT:
            log.info("  %s %s: level %.2f too far from %.2f, skipped (%s)",
                     s["scan_date"], s["ticker"], level, s["entry"], snippet)
            continue
        if level is not None and any(abs(level / lv - 1) * 100 <= SAME_LEVEL_PCT and s["scan_date"] <= we
                                     for lv, we in events.get(s["ticker"], [])):
            continue                 # same trigger re-issued while the first one is still live
        window_end = (date.fromisoformat(s["scan_date"]) + timedelta(days=WINDOW_DAYS)).isoformat()
        out.append({**dict(s), "level": level, "level_kind": kind, "level_source": source,
                    "trigger_text": snippet, "window_end": window_end})
        if level is not None:
            events.setdefault(s["ticker"], []).append((level, window_end))
    return out


# ---------------------------------------------------------------- trigger crossing + exits
def moving_avg(close, pos, n):
    """n-session simple average of closes ending at integer position pos (inclusive)."""
    if pos + 1 < n:
        return None
    return float(close.iloc[pos + 1 - n: pos + 1].mean())


def find_cross(df, scan_date, level, window_end):
    """First close above `level` after the scan and up to window_end (arm A's buy).
    df: daily history of completed bars. -> {"status": PENDING / NO_CROSS / CROSSED,
    plus "cross_date" and "cross_close" when CROSSED}. Same result as the first part of
    Test 2's decide() (its arm-B confirmation logic was dropped with Test 2)."""
    close = df["Close"]
    after = [i for i, ix in enumerate(df.index) if pd.Timestamp(scan_date) < ix <= pd.Timestamp(window_end)]
    p = next((i for i in after if close.iloc[i] > level), None)
    if p is None:
        over = len(df) and df.index[-1] >= pd.Timestamp(window_end)
        return {"status": "NO_CROSS" if over else "PENDING"}
    return {"status": "CROSSED", "cross_date": df.index[p].strftime("%Y-%m-%d"),
            "cross_close": round(float(close.iloc[p]), 4)}


def replay(bars, entry, stop, target, close_date):
    """Walk daily bars (sessions AFTER the entry day only) -> dict(outcome, date, price),
    or None if still open. Same conventions as scan/scan_daily_update.py: target wins if
    target and stop are both touched on one bar; fills are at the level; otherwise the
    close of the planned close date."""
    for ix, b in bars.iterrows():
        day = ix.strftime("%Y-%m-%d")
        if b["High"] >= target:
            return {"outcome": "TARGET_HIT", "date": day, "price": float(target)}
        if b["Low"] <= stop:
            return {"outcome": "STOP_HIT", "date": day, "price": float(stop)}
        if day >= close_date:
            return {"outcome": "CLOSE_DATE_HIT", "date": day, "price": float(b["Close"])}
    return None


def run_trade(df, entry_date, entry, stop, target, strategy):
    """Exit for an entry at entry_date's close -> dict(outcome,date,price) or None (open)."""
    if not (stop < entry < target):
        return {"outcome": "INVALID", "date": None, "price": None}
    n = STRATEGY_TIME_STOP.get((strategy or "").upper(), DEFAULT_TIME_STOP)
    close_date = add_trading_days(date.fromisoformat(entry_date), n).isoformat()
    bars = df[df.index > pd.Timestamp(entry_date)]
    return replay(bars, entry, stop, target, close_date)


def spx_change(spx, d0, d1):
    """% change of the S&P close from d0 to d1 (as-of, so EU holidays still line up)."""
    if spx is None or d0 is None or d1 is None:
        return None
    s = spx["Close"].dropna()
    a, b = s.asof(pd.Timestamp(d0)), s.asof(pd.Timestamp(d1))
    if pd.isna(a) or pd.isna(b):
        return None
    return round((b / a - 1) * 100, 2)


# ---------------------------------------------------------------- data helpers
def download(tickers, start):
    """Unadjusted daily OHLCV per ticker as {ticker: DataFrame} (matches the scan's levels)."""
    raw = yf.download(sorted(set(tickers)), start=start, progress=False,
                      auto_adjust=False, group_by="ticker", threads=True)
    out = {}
    for t in set(tickers):
        try:
            df = raw[t][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
        except KeyError:
            continue
        if not df.empty:
            out[t] = df
    return out


def completed_bars(df):
    """Drop today's bar unless it is late enough that every market has closed."""
    now = datetime.now()
    if now.hour < 22:
        df = df[df.index.normalize() < pd.Timestamp(now.date())]
    return df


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
    """Add the trigger events this table doesn't hold yet. Returns how many."""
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
                f = find_cross(df, r["scan_date"], level, r["window_end"])
                vals["trigger_status"] = {"PENDING": "WAITING", "NO_CROSS": "NOT_FIRED",
                                          "CROSSED": "FIRED"}[f["status"]]
                if f["status"] == "CROSSED":
                    vals["trigger_date"] = f["cross_date"]
                    vals["trigger_vs_scan_pct"] = round((f["cross_close"] / r["scan_price"] - 1) * 100, 2)
                    vals.update(arm_result("wait", df, spx, f["cross_date"], f["cross_close"], r))
                vals.update(arm_result("early", df, spx, r["scan_date"], r["scan_price"], r))

        early, wait = vals.get("early_pct"), vals.get("wait_pct")
        if early is not None:
            vals["staged_pct"] = round(0.5 * early + 0.5 * (wait or 0.0), 2)
        st = vals.get("trigger_status")
        early_done = vals.get("early_outcome") is not None
        wait_done = st == "NOT_FIRED" or vals.get("wait_outcome") is not None
        # NO_DATA is retried every run (a download can fail one night)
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
