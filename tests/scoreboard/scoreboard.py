#!/usr/bin/env python3
"""
scoreboard.py -- the RULES SCOREBOARD (Phase 1, read-only). Added 2026-12-15.

Every running test compares a CHAMPION (what the system does today) with a CHALLENGER (an
alternative rule). This script reads all the test tables, turns them into one common format
(one row per event: champion result, challenger result, edge = challenger - champion, in %
points), and every night shows per rule:
  - out-of-sample result vs that test's own pass rule (mirrored here; the test's own report
    stays the authority) -> state COLLECTING / NOT PASSING / PROPOSE SWITCH
  - a ROLLING view (last 20 closed events, or 40 days for the daily tests) with a 90% range,
    so a rule that starts or stops working shows up -> AHEAD / LEVEL / BEHIND
  - the edge split by MARKET PHASE on the decision day (tests/scoreboard/market_phase.py)
It never changes the scan, a rule, a weight or a position. Switching a rule needs the user's OK
(Phase 2 will add a rules file for that). Read tests/scoreboard/README.txt.

Commands (from the repo root; quote the path, it has spaces):
  python tests/scoreboard/scoreboard.py nightly     rebuild market phases + scoreboard, print it
  python tests/scoreboard/scoreboard.py report      print the scoreboard from the saved JSON

Reads: data/scan_tracking.db (Test 3), data/running_tests.db (Tests 4, 5, 6, sector momentum,
stock vs ETF), index/sector-ETF prices from Yahoo (market phase).
Writes: data/scoreboard.json, data/running_tests.db tables market_phase (rebuilt) and
scoreboard_history (one row per rule per night). Log: logs/scoreboard.log
"""
import argparse
import importlib.util
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "repo_paths.py").exists())
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import market_phase as mp  # noqa: E402
import macro_wind as mw  # noqa: E402

RUNNING_DB = ROOT / "data" / "running_tests.db"
TRACKING_DB = ROOT / "data" / "scan_tracking.db"
MACRO_DIR = ROOT / "data" / "daily_macro_report"
FUND_JSON = ROOT / "data" / "fundamental_data.json"
# rules whose decision is taken at the 16:45 scan, after that day's macro report: they use the
# same day's report; the trigger tests (T4, T5) fire during the session and use the day before's
WIND_SAME_DAY = {"T3", "T6", "T7"}
JSON_PATH = ROOT / "data" / "scoreboard.json"
LOG_FILE = ROOT / "logs" / "scoreboard.log"
SECTOR_MOM = ROOT / "tests" / "running tests" / "sector momentum" / "sector_momentum_test.py"

ROLL_EVENTS, ROLL_DAYS = 20, 40       # rolling window: trade tests / daily tests
CI_LEVEL, N_BOOT = 0.90, 1000
EU_SUFFIX = (".MI", ".DE", ".PA", ".AS", ".MC", ".BR", ".LS", ".HE", ".VI", ".IR", ".L",
             ".SW", ".CO", ".ST", ".OL")

log = logging.getLogger("scoreboard")


def region_of(ticker):
    return "EU" if isinstance(ticker, str) and ticker.upper().endswith(EU_SUFFIX) else "US"


def _grp(label):
    return "CALM" if label == "CALM" else ("STRETCHED" if isinstance(label, str) and label else None)


# ---------------------------------------------------------------- readers -> common rows
COMMON = ["rule", "event_date", "ticker", "group", "region", "champion", "challenger",
          "edge", "challenger_traded", "closed", "oos"]


def _finish(df, rule):
    df = df.copy()
    df["rule"] = rule
    df["edge"] = df.challenger - df.champion
    return df[COMMON]


def read_test3(db=TRACKING_DB):
    with sqlite3.connect(db) as c:
        t = pd.read_sql("SELECT * FROM ab_early_entry_wait", c)
    t = t[~t.selection_group.fillna("").str.contains("RESCUE") & t.trigger_status.isin(["FIRED", "NOT_FIRED"])]
    out = pd.DataFrame({"event_date": t.scan_date, "ticker": t.ticker, "group": t.stretch_type.map(_grp),
                        "region": t.ticker.map(region_of), "champion": t.wait_pct.fillna(0.0),
                        "challenger": t.early_pct, "challenger_traded": t.early_pct.notna().astype(int),
                        "closed": t.resolved.fillna(0).astype(int), "oos": t.out_of_sample.fillna(0).astype(int)})
    return _finish(out.dropna(subset=["challenger"]), "T3")


def _read_fired(table, pct_col, rule, db=RUNNING_DB):
    with sqlite3.connect(db) as c:
        t = pd.read_sql(f"SELECT * FROM {table} WHERE status = 'FIRED'", c)
    real = np.where(t.real_buy_date.notna(), t.real_pct, 0.0)
    out = pd.DataFrame({"event_date": t.fire_date, "ticker": t.ticker, "group": t.stretch.map(_grp),
                        "region": t.ticker.map(region_of), "champion": pd.Series(real).astype(float).fillna(0.0).values,
                        "challenger": t[pct_col], "challenger_traded": t[pct_col].notna().astype(int),
                        "closed": t.resolved.fillna(0).astype(int), "oos": t.out_of_sample.fillna(0).astype(int)})
    return _finish(out.dropna(subset=["challenger"]), rule)


def read_test4(db=RUNNING_DB):
    return _read_fired("fired_trigger_rule", "trig_pct", "T4", db)


def read_test5(db=RUNNING_DB):
    return _read_fired("close_above_trigger", "close_pct", "T5", db)


def read_test6(db=RUNNING_DB):
    with sqlite3.connect(db) as c:
        t = pd.read_sql("SELECT * FROM pullback_trigger", c)
    t = t[t.status != "WAITING"]
    out = pd.DataFrame({"event_date": t.scan_date, "ticker": t.ticker, "group": t.stretch_label.map(_grp),
                        "region": t.ticker.map(region_of), "champion": t.real_pct.fillna(0.0),
                        "challenger": t.T_pct.fillna(0.0), "challenger_traded": t.T_pct.notna().astype(int),
                        "closed": t.closed.fillna(0).astype(int), "oos": (t.period == "TEST").astype(int)})
    return _finish(out, "T6")


def read_test7(db=RUNNING_DB):
    with sqlite3.connect(db) as c:
        t = pd.read_sql("SELECT * FROM consolidation_entry", c)
    out = pd.DataFrame({"event_date": t.scan_date, "ticker": t.ticker, "group": t.stretch_label.map(_grp),
                        "region": t.ticker.map(region_of), "champion": t.real_pct.fillna(0.0),
                        "challenger": t.B_pct.fillna(0.0), "challenger_traded": t.B_pct.notna().astype(int),
                        "closed": t.closed.fillna(0).astype(int), "oos": (t.period == "TEST").astype(int)})
    return _finish(out, "T7")


def read_sector_momentum(db=RUNNING_DB):
    spec = importlib.util.spec_from_file_location("sector_momentum_test", SECTOR_MOM)
    smt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smt)
    with sqlite3.connect(db) as c:
        t = pd.read_sql("SELECT * FROM sector_momentum", c)
    d = smt.daily_stats(t, smt.DECISION_HORIZON)
    if d.empty:
        return pd.DataFrame(columns=COMMON), pd.DataFrame(columns=COMMON), d
    base = pd.DataFrame({"event_date": d.snap_date, "ticker": None, "group": "ALL", "region": "US",
                         "champion": d.a_top, "challenger_traded": 1, "closed": 1,
                         "oos": (d.period == "TEST").astype(int)})
    b = _finish(base.assign(challenger=d.b_top), "SM_B")
    cc = _finish(base.assign(challenger=d.c_top), "SM_C")
    return b, cc, d


def read_stock_vs_etf(db=RUNNING_DB, horizon=10):
    with sqlite3.connect(db) as c:
        t = pd.read_sql(f"SELECT snap_date, corr_group, period, ex_etf_{horizon}d AS r FROM stock_vs_etf "
                        f"WHERE ex_etf_{horizon}d IS NOT NULL", c)
    if t.empty:
        return pd.DataFrame(columns=COMMON)
    p = t.pivot_table(index=["snap_date", "period"], columns="corr_group", values="r", aggfunc="mean").reset_index()
    p = p.dropna(subset=[c for c in ("LOOSE", "CLOSE") if c in p])
    if p.empty or "LOOSE" not in p or "CLOSE" not in p:
        return pd.DataFrame(columns=COMMON)
    out = pd.DataFrame({"event_date": p.snap_date, "ticker": None, "group": "ALL", "region": "US",
                        "champion": p.CLOSE, "challenger": p.LOOSE, "challenger_traded": 1, "closed": 1,
                        "oos": (p.period == "TEST").astype(int)})
    return _finish(out, "ETF")


# ---------------------------------------------------------------- rule catalogue
# Each entry mirrors the test's README pass rule (the test's own report is the authority).
RULES = {
    "T3": {"setup": "BREAKOUT", "setup_detail": "WAIT with a close-above trigger (price or MA20/50/200)",
           "name": "BREAKOUT | Test 3: buy at the scan (B) vs wait for the trigger (A)",
           "champion": "wait for the trigger", "challenger": "buy at the scan price",
           "group": "ALL", "unit": "events", "min_n": 40, "min_edge": 0.5,
           "hint": "~early-mid January 2027"},
    "T4": {"setup": "BREAKOUT", "setup_detail": "WAIT with a close-above trigger",
           "name": "BREAKOUT | Test 4: buy order at the trigger (touch) vs the system",
           "champion": "the system (re-judge)", "challenger": "buy order at the trigger",
           "group": "CALM", "unit": "events", "min_n": 30, "min_edge": 0.5, "per_trade_positive": True,
           "hint": "~late February 2027"},
    "T5": {"setup": "BREAKOUT", "setup_detail": "WAIT with a close-above trigger",
           "name": "BREAKOUT | Test 5: buy the close above the trigger vs the system",
           "champion": "the system (re-judge)", "challenger": "buy the close above the trigger",
           "group": "CALM", "unit": "events", "min_n": 30, "min_edge": 0.5, "per_trade_positive": True,
           "hint": "~late February / March 2027"},
    "T6": {"setup": "PULLBACK", "setup_detail": "WAIT with a 'pullback holding $X' trigger",
           "name": "PULLBACK | Test 6: limit buy at the pullback level vs the system",
           "champion": "the system (re-judge)", "challenger": "limit buy at the pullback level",
           "group": "CALM", "unit": "events", "min_n": 20, "min_edge": 1.0, "min_win_pct": 55.0,
           "both_halves": True, "hint": "~late February 2027"},
    "T7": {"setup": "CONSOLIDATION", "setup_detail": "every consolidation row of the pool, any verdict",
           "name": "CONSOLIDATION | Test 7: buy at the scan price vs the system",
           "champion": "the system (BUY / WAIT / PASS)", "challenger": "buy at the scan price",
           "group": "CALM", "unit": "events", "min_n": 30, "min_edge": 1.0, "min_win_pct": 55.0,
           "both_halves": True, "hint": "~early February 2027"},
    "SM_B": {"setup": "ALL SETUPS", "setup_detail": "ranking of the whole universe (composite)",
             "name": "ALL SETUPS (ranking) | Sector momentum B: composite +/-5 by sector ETF strength (top 50)",
             "champion": "composite as it is", "challenger": "composite +/-5 (always)",
             "group": "ALL", "unit": "days", "min_n": 40, "min_edge": 0.25, "min_ahead_pct": 55.0,
             "both_halves": True, "hint": "~early March 2027"},
    "SM_C": {"setup": "ALL SETUPS", "setup_detail": "ranking of the whole universe (composite)",
             "name": "ALL SETUPS (ranking) | Sector momentum C: the +/-5 only while it has recently worked (top 50)",
             "champion": "composite as it is", "challenger": "composite +/-5 (dynamic)",
             "group": "ALL", "unit": "days", "min_n": 40, "min_edge": 0.25, "min_ahead_pct": 55.0,
             "both_halves": True, "hint": "~early March 2027"},
    "ETF": {"setup": "ALL SETUPS", "setup_detail": "label on every scored stock",
            "name": "ALL SETUPS (label) | Stock vs ETF: LOOSE minus CLOSE stocks (10 days vs their ETF)",
            "champion": "stocks that follow their ETF", "challenger": "stocks that move on their own",
            "group": "ALL", "unit": "days", "min_n": 20, "min_edge": 0.5, "min_ahead_pct": 60.0,
            "kind": "label", "hint": "~20 January 2027"},
}


# ---------------------------------------------------------------- statistics
def boot_ci(edges, dates, level=CI_LEVEL, n=N_BOOT, seed=7):
    """Range for the mean edge, resampling whole DAYS (events on one day move together)."""
    e = pd.Series(np.asarray(edges, dtype=float))
    if len(e) < 3:
        return None, None
    g = pd.DataFrame({"e": e.values, "d": np.asarray(dates)}).groupby("d").e.agg(["sum", "count"])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(g), size=(n, len(g)))
    s, c = g["sum"].values[idx].sum(axis=1), g["count"].values[idx].sum(axis=1)
    m = s / c
    lo, hi = np.quantile(m, [(1 - level) / 2, 1 - (1 - level) / 2])
    return round(float(lo), 2), round(float(hi), 2)


def pass_check(cfg, rows):
    """Mirror of the test's pass rule on fully closed out-of-sample rows of its decision group."""
    n = len(rows)
    if n < cfg["min_n"]:
        return None, [f"{n} of {cfg['min_n']} {cfg['unit']}"]
    edge = rows.edge.mean()
    checks = [(edge >= cfg["min_edge"], f"edge {edge:+.2f} (need >= +{cfg['min_edge']})")]
    if cfg.get("per_trade_positive"):
        tr = rows.loc[rows.challenger_traded == 1, "challenger"]
        checks.append((len(tr) > 0 and tr.mean() > 0, f"challenger per trade {tr.mean():+.2f}% (need > 0)"))
    if cfg.get("min_win_pct"):
        tr = rows.loc[rows.challenger_traded == 1, "challenger"]
        w = 100 * (tr > 0).mean() if len(tr) else 0
        checks.append((w >= cfg["min_win_pct"], f"challenger wins {w:.0f}% (need >= {cfg['min_win_pct']:.0f}%)"))
    if cfg.get("min_ahead_pct"):
        nz = rows.edge[rows.edge.abs() > 1e-9]
        a = 100 * (nz > 0).mean() if len(nz) else 0
        checks.append((a >= cfg["min_ahead_pct"], f"ahead on {a:.0f}% (need >= {cfg['min_ahead_pct']:.0f}%)"))
    if cfg.get("both_halves"):
        r = rows.sort_values("event_date").edge
        h1, h2 = r.iloc[: n // 2].mean(), r.iloc[n // 2:].mean()
        checks.append((h1 > 0 and h2 > 0, f"halves {h1:+.2f} / {h2:+.2f} (need both > 0)"))
    return all(ok for ok, _ in checks), [("OK " if ok else "NO ") + txt for ok, txt in checks]


def rolling_signal(lo, hi):
    if lo is None:
        return "TOO FEW"
    return "AHEAD" if lo > 0 else ("BEHIND" if hi < 0 else "LEVEL")


def score_rule(key, rows):
    cfg = RULES[key]
    g = rows if cfg["group"] == "ALL" else rows[rows.group == cfg["group"]]
    closed = g[g.closed == 1].sort_values("event_date")
    oos = closed[closed.oos == 1]
    ok, reasons = pass_check(cfg, oos)
    if cfg.get("kind") == "label":
        state = "COLLECTING" if ok is None else ("LABEL PASSES" if ok else "LABEL NOT PASSING")
    else:
        state = "COLLECTING" if ok is None else ("PROPOSE SWITCH" if ok else "NOT PASSING")
    win = ROLL_DAYS if cfg["unit"] == "days" else ROLL_EVENTS
    roll = closed.tail(win)
    lo, hi = boot_ci(roll.edge, roll.event_date)
    olo, ohi = boot_ci(oos.edge, oos.event_date)
    def split(col):
        out = []
        if col in closed and closed[col].notna().any():
            for v, pg in closed.groupby(closed[col].fillna("unknown")):
                out.append({col: v, "n": int(len(pg)), "edge": round(float(pg.edge.mean()), 2),
                            "champion": round(float(pg.champion.mean()), 2),
                            "challenger": round(float(pg.challenger.mean()), 2)})
        return sorted(out, key=lambda p: -p["n"])
    return {
        "rule": key, "name": cfg["name"], "setup": cfg["setup"], "setup_detail": cfg["setup_detail"],
        "champion": cfg["champion"], "challenger": cfg["challenger"],
        "group": cfg["group"], "unit": cfg["unit"], "kind": cfg.get("kind", "rule"), "state": state,
        "decision_hint": cfg["hint"], "checks": reasons,
        "oos": {"n": int(len(oos)), "need": cfg["min_n"],
                "edge": None if oos.empty else round(float(oos.edge.mean()), 2), "range": [olo, ohi],
                "open": int(((g.oos == 1) & (g.closed == 0)).sum())},
        "rolling": {"n": int(len(roll)), "window": win,
                    "edge": None if roll.empty else round(float(roll.edge.mean()), 2),
                    "range": [lo, hi], "signal": rolling_signal(lo, hi),
                    "champion": None if roll.empty else round(float(roll.champion.mean()), 2),
                    "challenger": None if roll.empty else round(float(roll.challenger.mean()), 2)},
        "by_phase": split("phase"),
        "by_wind": split("wind"),
        "all_closed": int(len(closed)),
    }


# ---------------------------------------------------------------- build
def attach_phase(rows, phases):
    if rows.empty or phases.empty:
        rows = rows.copy()
        rows["phase"] = None
        return rows
    out = []
    for region, g in rows.groupby("region"):
        p = phases[phases.region == region][["date", "label"]].sort_values("date")
        g = g.copy()
        g["_d"] = pd.to_datetime(g.event_date)
        p = p.assign(_d=pd.to_datetime(p.date) + pd.Timedelta(days=1))   # known from the next day
        m = pd.merge_asof(g.sort_values("_d"), p[["_d", "label"]], on="_d", direction="backward")
        out.append(m.rename(columns={"label": "phase"}).drop(columns="_d"))
    return pd.concat(out, ignore_index=True)


def gather():
    rows, problems = [], []
    readers = [("T3", read_test3), ("T4", read_test4), ("T5", read_test5), ("T6", read_test6),
               ("T7", read_test7),
               ("ETF", read_stock_vs_etf)]
    for key, fn in readers:
        try:
            rows.append(fn())
        except Exception as e:                       # one broken test must not hide the others
            problems.append(f"{key}: {e}")
    try:
        b, c, _ = read_sector_momentum()
        rows += [b, c]
    except Exception as e:
        problems.append(f"SM: {e}")
    rows = [r for r in rows if r is not None and not r.empty]
    return (pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=COMMON)), problems


def attach_wind(rows, reports=None, tracking_db=TRACKING_DB, fund_json=FUND_JSON):
    """Add column `wind`: the macro report's stance on the stock's sector on the decision day
    (tests/scoreboard/macro_wind.py). Rows without a ticker (daily tests) get None."""
    rows = rows.copy()
    rows["wind"] = None
    if rows.empty or rows.ticker.isna().all():
        return rows
    if reports is None:
        reports = mw.load_reports(MACRO_DIR)
    dates = sorted(reports)
    with sqlite3.connect(tracking_db) as c:
        sec = pd.read_sql("SELECT ticker, sector FROM scan_tracking_bubble_watch WHERE sector IS NOT NULL "
                          "ORDER BY scan_date", c).drop_duplicates("ticker", keep="last").set_index("ticker").sector
    try:
        fund = json.loads(Path(fund_json).read_text(encoding="utf-8")).get("fundamentals", {})
    except Exception:
        fund = {}
    out = []
    for r in rows.itertuples():
        if not r.ticker or r.ticker not in sec.index:
            out.append(None)
            continue
        d = mw.report_for(dates, r.event_date, same_day=r.rule in WIND_SAME_DAY)
        ind = (fund.get(r.ticker) or {}).get("industry")
        out.append(mw.stance(reports[d], mw.keywords(sec[r.ticker], ind, r.region)) if d else None)
    rows["wind"] = out
    return rows


def build(phases=None, db=RUNNING_DB):
    if phases is None:
        phases = mp.build(mp.download_closes())
    rows, problems = gather()
    rows = attach_phase(rows, phases)
    try:
        rows = attach_wind(rows)
    except Exception as e:                       # the split is extra: never lose the board for it
        problems.append(f"macro wind: {e}")
        rows["wind"] = None
    board = [score_rule(k, rows[rows.rule == k]) for k in RULES]
    now_phase = {r: (phases[phases.region == r].iloc[-1][["date", "label", "vix"]].to_dict()
                     if not phases[phases.region == r].empty else None) for r in mp.REGIONS}
    out = {"built_at": datetime.now().isoformat(timespec="seconds"), "market_phase_now": now_phase,
           "phase_days_since_2025_09": (phases[(phases.date >= "2025-09-01")].groupby(["region", "label"])
                                        .size().unstack(0).fillna(0).astype(int).to_dict() if not phases.empty else {}),
           "rules": board, "problems": problems}
    JSON_PATH.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    with sqlite3.connect(db) as c:
        if not phases.empty:
            phases.to_sql("market_phase", c, if_exists="replace", index=False)
        today = datetime.now().strftime("%Y-%m-%d")
        c.execute("CREATE TABLE IF NOT EXISTS scoreboard_history (date TEXT, rule TEXT, state TEXT, oos_n INTEGER,"
                  " oos_edge REAL, roll_n INTEGER, roll_edge REAL, roll_lo REAL, roll_hi REAL, signal TEXT,"
                  " PRIMARY KEY (date, rule))")
        for r in board:
            c.execute("INSERT OR REPLACE INTO scoreboard_history VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (today, r["rule"], r["state"], r["oos"]["n"], r["oos"]["edge"], r["rolling"]["n"],
                       r["rolling"]["edge"], r["rolling"]["range"][0], r["rolling"]["range"][1],
                       r["rolling"]["signal"]))
    for p in problems:
        log.warning("reader failed: %s", p)
    log.info("scoreboard built: %d rules, %d event rows", len(board), len(rows))
    return out


# ---------------------------------------------------------------- report
def _f(x, fmt="{:+.2f}"):
    return "  n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else fmt.format(x)


def report(out=None):
    if out is None:
        if not JSON_PATH.exists():
            print("no scoreboard yet - run nightly first")
            return
        out = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    print(f"\n=== RULES SCOREBOARD (read-only)  built {out['built_at']} ===")
    for region, p in (out.get("market_phase_now") or {}).items():
        if p:
            print(f"  market phase {region}: {p['label']} (last close {p['date']}, VIX {p['vix']})")
    props = [r for r in out["rules"] if r["state"] in ("PROPOSE SWITCH", "LABEL PASSES")]
    if props:
        print("  >>> PROPOSALS (need your OK): " + "; ".join(f"{r['rule']} {r['challenger']}" for r in props))
    print("  edge = challenger minus champion, % points per event/day; range = 90%, resampled by day")
    for r in out["rules"]:
        o, ro = r["oos"], r["rolling"]
        print(f"\n  [{r['rule']}] {r['name']}")
        print(f"      setup: {r.get('setup', '?')} ({r.get('setup_detail', '')})  |  group {r['group']}")
        print(f"      champion: {r['champion']}  |  challenger: {r['challenger']}")
        print(f"      STATE {r['state']:<16} out-of-sample {o['n']}/{o['need']} {r['unit']} closed (+{o['open']} open), "
              f"edge {_f(o['edge'])} range [{_f(o['range'][0])}, {_f(o['range'][1])}]  -> decision {r['decision_hint']}")
        print(f"      ROLLING last {ro['n']}/{ro['window']} closed (any period): champion {_f(ro['champion'])}% "
              f"challenger {_f(ro['challenger'])}% edge {_f(ro['edge'])} [{_f(ro['range'][0])}, {_f(ro['range'][1])}]"
              f"  -> {ro['signal']}")
        if r["by_phase"]:
            print("      by market phase (closed, any period): " +
                  "  ".join(f"{p['phase']} n{p['n']} {p['edge']:+.2f}" for p in r["by_phase"]))
        if r.get("by_wind"):
            print("      by macro sector stance (closed, any period): " +
                  "  ".join(f"{p['wind']} n{p['n']} {p['edge']:+.2f}" for p in r["by_wind"]))
        if r["state"] != "COLLECTING":
            print("      checks: " + " | ".join(r["checks"]))
    for p in out.get("problems") or []:
        print(f"  !! reader problem: {p}")


def setup_logging():
    LOG_FILE.parent.mkdir(exist_ok=True)
    if log.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for h in (logging.FileHandler(LOG_FILE, encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


def main(argv=None):
    ap = argparse.ArgumentParser(description="Rules scoreboard (tests/scoreboard/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    sub.add_parser("report")
    args = ap.parse_args(argv)
    os.chdir(ROOT)
    setup_logging()
    report(build() if args.cmd == "nightly" else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
