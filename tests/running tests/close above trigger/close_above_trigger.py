#!/usr/bin/env python3
"""
close_above_trigger.py -- RUNNING TEST "close above trigger" (Test 5). Started 2026-12-09.

Question: when a WAIT names a trigger ("close above $X"), would it be better to BUY AT THE CLOSE
of the first session that CLOSES above $X (what the WAIT text literally says), instead of what the
system does today (judge the stock again on the next scan, often WAIT again with a higher
trigger, and buy days later or never)?
It is Test 4 ("fired trigger rule", buy on the first TOUCH of $X) with one change: the buy waits for
a close above the trigger. Asked for by the user on 2026-12-09, to run next to Test 4.
The decision counts only CALM runs, as Test 4 (fixed in advance, 2026-12-09).
Full description, start date, pass rule and purpose: tests/running tests/close above trigger/README.txt

Commands (from the repo root C:\\Users\\marti\\trading_agent; quote the path, it has spaces):
  python "tests/running tests/close above trigger/close_above_trigger.py" nightly   rebuild + report
  python "tests/running tests/close above trigger/close_above_trigger.py" report    report only

Every night (22:45 task \\Trading\\scan_daily_update, action 3, launcher scan_shadow_breakout.py)
the whole table is REBUILT from the sources, so a missed night costs nothing.

The run engine (sources, runs, exits) is Test 4's: fired_trigger_rule.py, called with fill="close".
Reads only: data/scan_tracking.db and data/scan_test_group_history/ (as Test 4); for the report's
comparison line, Test 4's table in data/running_tests.db.
Writes only: data/running_tests.db, table close_above_trigger.
Log: logs/close_above_trigger.log
"""
import argparse
import logging
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ENGINE_DIR = HERE.parent / "fired trigger rule"          # Test 4's folder: the shared run engine
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))
import fired_trigger_rule as eng  # noqa: E402

ROOT = eng.ROOT
DB_PATH = ROOT / "data" / "running_tests.db"
LOG_FILE = ROOT / "logs" / "close_above_trigger.log"
TABLE = "close_above_trigger"
TEST4_TABLE = eng.TABLE

# ---------------------------------------------------------------- fixed on 2026-12-09, do not tune
START_DATE = "2026-12-10"   # first close-above (buy) date that counts as out-of-sample (designed on 12-09)
MIN_CLOSED = 30             # fully closed out-of-sample CALM fired runs needed before deciding (as Test 4)
MIN_GAP_PTS = 0.5           # CLOSE minus REAL, average per run, to pass (as Test 4)
DECISION_GROUP = "CALM"     # the pass rule counts only CALM runs (as Test 4)
STRETCHED = eng.STRETCHED

log = logging.getLogger("close_above_trigger")

COLUMNS = ["ticker", "status", "out_of_sample", "resolved", "first_wait_date", "first_price", "first_level",
           "n_waits_before_fire", "wait_date", "scan_price", "level", "stop", "target_wait", "strategy", "sector",
           "rating", "stretch", "fire_date", "fill_price", "fill_close_vs_level_pct", "fill_vol20",
           "close_entry", "close_target", "close_outcome", "close_exit_date", "close_exit_price", "close_pct",
           "next_date", "open_entry", "open_target", "open_outcome", "open_exit_date", "open_exit_price", "open_pct",
           "rewaits_after_fire", "raised_after_fire", "passed_after_fire", "follow_end", "real_buy_date",
           "days_fire_to_buy", "real_entry", "real_outcome", "real_exit_date", "real_exit_price", "real_pct",
           "real_vs_close_entry_pct", "close_same_exit_pct"]


# ---------------------------------------------------------------- runs
def score(run, df, today):
    """Test 4's scoring (the REAL arm, resolved), then this test's names: trig_* is the CLOSE arm
    (bought at the close that closed above the trigger); open_* is the context arm bought at the
    next session's open (for a buy placed the morning after, without watching the close)."""
    run = eng.score_run(run, df, today)
    if run["status"] != "FIRED":
        return run
    run["out_of_sample"] = int(run["fire_date"] >= START_DATE)
    a = eng.rule_arm(df, run.get("next_date"), run.get("next_open"), run["stop"], run["target_wait"],
                     run["strategy"], at_open=True)
    run.update({f"open_{k}": v for k, v in a.items()})
    for k in ("entry", "target", "outcome", "exit_date", "exit_price", "pct"):
        run[f"close_{k}"] = run.pop(f"trig_{k}", None)
    run["real_vs_close_entry_pct"] = run.pop("real_vs_trig_entry_pct", None)
    run["close_same_exit_pct"] = run.pop("trig_same_exit_pct", None)
    return run


def rebuild(conn, obs=None, buys=None, px=None, today=None, now=None):
    """Recompute every run from the sources and replace the table. -> DataFrame of runs."""
    today = today or date.today().isoformat()
    obs = eng.load_observations() if obs is None else obs
    buys = eng.load_buys() if buys is None else buys
    if px is None:
        start = (pd.Timestamp(obs.date.min()) - pd.Timedelta(days=45)).strftime("%Y-%m-%d")  # 20+ bars for fill_vol20
        px = eng.download(obs.ticker.unique().tolist(), start)
    runs = []
    for t, o in obs.groupby("ticker"):
        df = px.get(t)
        if df is None or df.empty:
            continue
        df = eng.completed(df, now)
        b = buys[buys.ticker == t].to_dict("records")
        for run in eng.build_runs(t, o.sort_values("date").to_dict("records"), b, df, today, fill="close"):
            runs.append(score(run, df, today))
    out = pd.DataFrame(runs).reindex(columns=COLUMNS)
    out.insert(0, "updated_at", datetime.now().isoformat(timespec="seconds"))
    out.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()
    log.info("rebuilt %s: %d runs (%s)", TABLE, len(out), out.status.value_counts().to_dict() if len(out) else {})
    return out


# ---------------------------------------------------------------- report
def _num(s):
    return pd.to_numeric(s, errors="coerce")


def _arm_line(d, arm, words):
    ev = _num(d[f"{arm}_pct"]).fillna(0)                      # no trade / INVALID = 0
    x = d[d[f"{arm}_entry"].notna() & (d[f"{arm}_outcome"] != "INVALID")]
    tr = _num(x[f"{arm}_pct"])
    if not len(tr):
        print(f"   {words}: no trades")
        return
    print(f"   {words}: avg per run {ev.mean():+.2f}% | trades {len(tr)}, win {100 * (tr > 0).mean():.0f}%, "
          f"avg per trade {tr.mean():+.2f}%")


def _test4_line(t4, label, oos):
    """Test 4 (buy on the first touch) for the same label and period, from its own table."""
    if t4 is None or not len(t4):
        return
    f = t4[(t4.status == "FIRED") & (t4.out_of_sample == oos)]
    lab = eng._label(f)
    g = f if label == "ALL" else f[lab == "CALM"] if label == "CALM" else f[lab.isin(STRETCHED)]
    if not len(g):
        return
    tr = _num(g[g.trig_outcome != "INVALID"].trig_pct).dropna()
    print(f"   Test 4, bought on the first TOUCH (same label and period; its own runs): {len(g)} fired runs, "
          f"avg per run {_num(g.trig_pct).fillna(0).mean():+.2f}%, avg per trade {tr.mean():+.2f}%")


def _block(name, d, t4, label, oos):
    print(f"\n-- {name}: {len(d)} fired runs ({int(d.resolved.sum())} fully closed)")
    if not len(d):
        return
    _arm_line(d, "close", "CLOSE, bought at the close above the trigger ")
    _arm_line(d, "open", "context: bought at the next morning's open  ")
    known = d[d.real_pct.notna()]
    bought = d[d.real_entry.notna()]
    print(f"   REAL, what the system did                     : avg per run {known.real_pct.mean():+.2f}% "
          f"(no buy = 0) | bought in {len(bought)} of {len(d)}"
          + (f", median {bought.days_fire_to_buy.median():.0f} days after the close above, win "
             f"{100 * (bought.real_pct > 0).mean():.0f}%, avg per trade {bought.real_pct.mean():+.2f}%" if len(bought) else "")
          + (f"; {len(d) - len(known)} still watching" if len(known) < len(d) else ""))
    if len(known):
        print(f"   CLOSE - REAL per run: {_num(known.close_pct).fillna(0).mean() - known.real_pct.mean():+.2f} pts  "
              f"(n={len(known)})")
    bb = d[d.real_vs_close_entry_pct.notna()]
    if len(bb):
        print(f"   Where the system did buy ({len(bb)}): its price vs the rule's close median "
              f"{bb.real_vs_close_entry_pct.median():+.2f}%; to the same exit the rule {bb.close_same_exit_pct.mean():+.2f}% "
              f"vs real {bb.real_pct.mean():+.2f}%")
    c = _num(d.fill_close_vs_level_pct)
    print(f"   The buy day closed a median {c.median():+.2f}% above the trigger (>3% above: {int((c > 3).sum())} of {len(d)})")
    print(f"   After the buy the scan said WAIT again in {int((d.rewaits_after_fire > 0).sum())} of {len(d)} runs "
          f"(with a higher trigger in {int((d.raised_after_fire > 0).sum())}), PASS in "
          f"{int((d.passed_after_fire > 0).sum())}")
    _test4_line(t4, label, oos)


def _period(name, d, t4, oos):
    print(f"\n==== {name} ====")
    lab = eng._label(d)
    _block("CALM (neither the stock nor its sector had run up)  <- THE DECISION GROUP", d[lab == "CALM"], t4, "CALM", oos)
    _block("STRETCHED (STOCK / SECTOR / BOTH ran up)", d[lab.isin(STRETCHED)], t4, "STRETCHED", oos)
    _block("ALL", d, t4, "ALL", oos)


def _decision(name, closed):
    """(text, passed) of the pass rule on these fully closed out-of-sample runs."""
    if len(closed) < MIN_CLOSED:
        return f"{name}: {len(closed)}/{MIN_CLOSED} fully closed out-of-sample fired runs. NOT YET.", None
    gap = _num(closed.close_pct).fillna(0).mean() - closed.real_pct.mean()
    tr = _num(closed[closed.close_outcome != "INVALID"].close_pct)
    ok = bool(gap >= MIN_GAP_PTS and len(tr) and tr.mean() > 0)
    return (f"{name}: {len(closed)} fully closed out-of-sample fired runs, CLOSE - REAL {gap:+.2f} pts per run "
            f"(need >= {MIN_GAP_PTS}), CLOSE per trade {tr.mean():+.2f}% (need > 0): {'PASS' if ok else 'FAIL'}."), ok


def report(conn):
    try:
        d = pd.read_sql(f"SELECT * FROM {TABLE}", conn)
    except Exception:
        print("No table yet: run `nightly` first.")
        return 1
    try:
        t4 = pd.read_sql(f"SELECT * FROM {TEST4_TABLE}", conn)
    except Exception:
        t4 = None
    print(f"=== RUNNING TEST: close above trigger (Test 5) === {datetime.now():%Y-%m-%d %H:%M:%S}")
    print(f"   table rebuilt {d.updated_at.iloc[0] if len(d) else '-'}; runs by status: {d.status.value_counts().to_dict()}")
    print("   (FIRED = the stock closed above the trigger and the rule bought at that close; the other statuses "
          "change nothing (yet))")
    print("   Test 4's line in each block is for comparison only: it buys on the first touch, so it has more runs "
          "and its own run boundaries.")
    f = d[d.status == "FIRED"]
    _period(f"BACKFILL (close above before {START_DATE})", f[f.out_of_sample == 0], t4, 0)
    oos = f[f.out_of_sample == 1]
    _period(f"OUT-OF-SAMPLE (close above from {START_DATE})", oos, t4, 1)
    closed = oos[oos.resolved == 1]
    lab = eng._label(closed)
    print(f"\n  Decision check (the pass rule counts {DECISION_GROUP} runs only; ALL and STRETCHED for information):")
    groups = {"CALM": closed[lab == "CALM"], "ALL": closed, "STRETCHED": closed[lab.isin(STRETCHED)]}
    print(f"   DECISION  {_decision(DECISION_GROUP, groups[DECISION_GROUP])[0]}")
    for name, g in groups.items():
        if name != DECISION_GROUP:
            print(f"   info      {_decision(name, g)[0]}")
    return 0


# ---------------------------------------------------------------- main
def setup_logging():
    LOG_FILE.parent.mkdir(exist_ok=True)
    if log.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for h in (logging.FileHandler(LOG_FILE, encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Running test: close above trigger (tests/running tests/close above trigger/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    sub.add_parser("report")
    ap.add_argument("--db", default=str(DB_PATH), help=argparse.SUPPRESS)   # tests only
    a = ap.parse_args(argv)
    setup_logging()
    conn = eng.open_db(a.db)
    try:
        if a.cmd == "nightly":
            rebuild(conn)
        return report(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
