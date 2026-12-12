#!/usr/bin/env python3
"""
fired_trigger_rule.py -- RUNNING TEST "fired trigger rule" (Test 4). Started 2026-12-08.

Question: when a WAIT names a trigger ("close above $X"), would it be better to BUY AT THE
TRIGGER PRICE $X as soon as the price gets there (a buy order resting at $X, i.e. a stop-buy)
than to do what the system does today, which is to judge the stock again on the next scan,
often WAIT again with a higher trigger, and buy days later or never?
(Changed by the user on 2026-12-08, before any out-of-sample data: the first version bought at
the close of the session after a close above the trigger.)
The decision counts only CALM runs (stretch label of the WAIT in force at the fill = CALM):
the rule as proposed would apply to CALM names only. Also set by the user on 2026-12-08,
before any out-of-sample data. ALL and STRETCHED runs are reported for information.
Full description, start date, pass rule and purpose: tests/running tests/fired trigger rule/README.txt

Commands (from the repo root C:\\Users\\marti\\trading_agent; quote the path, it has spaces):
  python "tests/running tests/fired trigger rule/fired_trigger_rule.py" nightly   rebuild + report
  python "tests/running tests/fired trigger rule/fired_trigger_rule.py" report    report only

Every night (22:45 task \\Trading\\scan_daily_update, action 3, launcher scan_shadow_breakout.py)
the whole table is REBUILT from the sources below, so a missed night costs nothing.

Reads only: data/scan_tracking.db (tracker WAIT / PASS / BUY rows; Test 3's parsed trigger levels)
and data/scan_test_group_history/ (every verdict of each day since 2026-12-04, repeats included);
data/daily_macro_report/ for the report's market-conditions split (VIX, sector tailwind/headwind).
Writes only: data/running_tests.db, table fired_trigger_rule.
Log: logs/fired_trigger_rule.log
"""
import argparse
import json
import logging
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "repo_paths.py").exists())   # repo root
for p in (ROOT, ROOT / "scan"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from scan_logger import (DEFAULT_TIME_STOP, STRATEGY_TIME_STOP,  # noqa: E402
                         TARGET_FLOOR_R, add_trading_days)

DB_PATH = ROOT / "data" / "running_tests.db"
TRACKING_DB = ROOT / "data" / "scan_tracking.db"
SCAN_HISTORY_DIR = ROOT / "data" / "scan_test_group_history"
LOG_FILE = ROOT / "logs" / "fired_trigger_rule.log"
TABLE = "fired_trigger_rule"
TRACKER_TABLE = "scan_tracking_bubble_watch"
TEST3_TABLE = "ab_early_entry_wait"
MACRO_DIR = ROOT / "data" / "daily_macro_report"      # macro_report_<date>.md, written by the 16:45 scan

# ---------------------------------------------------------------- fixed on 2026-12-08, do not tune
START_DATE = "2026-12-09"   # first FIRE (fill) date that counts as out-of-sample (designed on 12-08)
WINDOW_DAYS = 14            # a trigger stays live 14 calendar days after the WAIT that set it (as Test 3)
FOLLOW_DAYS = 30            # after a fire, how long we wait for the system's own BUY (calendar days)
SANITY_PCT = 20.0           # a level more than 20% from the scan price is a misread (as Test 3)
MIN_CLOSED = 30             # fully closed out-of-sample FIRED runs needed before deciding
MIN_GAP_PTS = 0.5           # TRIG minus REAL, average per run, to pass
DECISION_GROUP = "CALM"     # the pass rule counts only CALM runs (user, 2026-12-08, before any out-of-sample data)

log = logging.getLogger("fired_trigger_rule")

# "trigger: close above $X" / "close above MA50 $X" / "close above GBp 2970" / "close above EUR 27.33"
TRIGGER_RE = re.compile(
    r"close\s+(?:back\s+)?(?:>=?|above|over)\s*"
    r"(?:\d+(?:\.\d+)?\s*%\s*above\s+)?"     # "close >= 1% above $X": the level is $X, as Test 3 reads it
    r"(?:the\s+)?(?:(?:20d|52w|52-week)\s+high\s+)?(?:MA(?:20|50|200)\s+)?"
    r"(?:EUR|€|\$|USD|GBp|GBX)?\s?(?P<lvl>\d[\d,]*(?:\.\d+)?)", re.I)


# ---------------------------------------------------------------- parsing
def parse_trigger(reason):
    """The level of the LAST `trigger:` clause when it is a "close above <price>" trigger.
    None for pullback / after-the-report triggers, or when there is no trigger clause."""
    if not reason or "trigger:" not in reason:
        return None
    clause = reason[reason.rfind("trigger:") + len("trigger:"):].strip()
    if clause.lower().startswith(("after the report", "pullback")):
        return None
    m = TRIGGER_RE.match(clause)
    return float(m.group("lvl").replace(",", "")) if m else None


def conditional_trigger(reason):
    """True when the LAST `trigger:` clause is a pullback / after-the-report trigger."""
    if not reason or "trigger:" not in reason:
        return False
    clause = reason[reason.rfind("trigger:") + len("trigger:"):].strip().lower()
    return clause.startswith(("after the report", "pullback"))


def trigger_level(t3_level, reason):
    """Level for one WAIT: Test 3's stored level (it also fills MA triggers written without a number),
    else our own parse. Never for a pullback / after-the-report trigger, whatever Test 3 stored
    (fixed 2026-12-12: Test 3 read CCL's "after the report on 2026-12-18, then close above $30.00"
    as a plain $30.00 trigger, so this test bought CCL on 11 Dec, a week before the report)."""
    if conditional_trigger(reason):
        return None
    return t3_level or parse_trigger(reason)


# ---------------------------------------------------------------- market conditions (daily macro report)
# Context only (report split added 2026-12-08 at the user's request): never changes a run or the decision.
VIX_SPLIT = 20.0            # report split: fill day with VIX below / at or above this
MACRO_MAX_AGE_DAYS = 4      # a fill uses the latest report up to this many calendar days old, else "no report"
VIX_RE = re.compile(r"VIX\s*(?:\|\s*|at\s*|=\s*|is\s*)?(\d{2}\.\d{1,2})")      # not VIX9D / VIX3M
WIND_RE = re.compile(r"(Tailwind|Headwind|Neutral(?:\s*(?:→|->)\s*(?:Headwind|Tailwind))?)\s*[—–:-]", re.I)
SECTOR_WORDS = {   # yfinance sector -> how the macro report's "Macro Bias" names it
    "Technology": r"\btech|\bsemi|\bsoftware|\bAI\b|\bchips?\b|\bXLK\b|\bSMH\b",
    "Energy": r"\benergy|\boil\b|O&G|\bcrude|\bXLE\b",
    "Financial Services": r"financ|\bbanks?\b|\binsur|\bXLF\b",
    "Healthcare": r"health|pharma|biotech|\bXLV\b",
    "Consumer Defensive": r"staples|\bXLP\b",
    "Consumer Cyclical": r"discretionary|consumer cycl|\bretail|\bautos?\b|homebuild|travel|leisure|\bXLY\b",
    "Industrials": r"industrial|\baero|defen[cs]e\b|transport|airline|\bXLI\b",
    "Utilities": r"utilit|\bXLU\b",
    "Basic Materials": r"material|\bmetals?\b|\bminers?\b|chemical|\bXLB\b",
    "Real Estate": r"real estate|\bREITs?\b|\bXLRE\b",
    "Communication Services": r"\bcomm(?:unication)?s?\.?\s*(?:svcs|services|serv)|telecom|\bmedia\b|\bXLC\b",
}


def parse_macro_report(text):
    """-> (vix, macro_bias) from one daily macro report: the first VIX level quoted and the
    "Macro Bias" field of the section-11 verdict box (None when missing)."""
    m = VIX_RE.search(text or "")
    vix = float(m.group(1)) if m else None
    bias, on = [], False
    i = (text or "").find("MACRO VERDICT")
    for line in (text[i:] if i >= 0 else "").splitlines():
        inner = line.strip().strip("│").rstrip()          # keeps the indent: continuation lines are deep
        s = inner.strip()
        if s.startswith("└"):
            break
        field = re.match(r"\s{0,4}([A-Za-z][A-Za-z .]{0,16}?)\s*:\s(.*)", inner)
        if field:
            on = field.group(1).strip() == "Macro Bias"
            if on:
                bias.append(field.group(2))
        elif on and s and not s.startswith(("├", "─")):
            bias.append(s)
        elif s.startswith("├"):
            on = False
    return vix, (" ".join(bias) or None)


def sector_wind(macro_bias, sector):
    """'tailwind' / 'headwind' when the Macro Bias names the stock's sector on one side only,
    'neutral' otherwise (named as neutral, on both sides, or not named), None without a report."""
    if not macro_bias:
        return None
    words = SECTOR_WORDS.get(sector or "")
    if not words:
        return "neutral"
    marks = list(WIND_RE.finditer(macro_bias))
    kinds = set()
    for k, m in enumerate(marks):
        seg = macro_bias[m.end(): marks[k + 1].start() if k + 1 < len(marks) else len(macro_bias)]
        if re.search(words, seg, re.I):
            lab = m.group(1).lower()
            kinds.add("headwind" if lab.endswith("headwind") else "tailwind" if lab.endswith("tailwind") else "neutral")
    return kinds.pop() if len(kinds) == 1 and kinds <= {"tailwind", "headwind"} else "neutral"


def load_macro(folder=MACRO_DIR):
    """{date: (vix, macro_bias)} for every daily macro report."""
    out = {}
    for f in sorted(Path(folder).glob("macro_report_*.md")):
        d = f.stem.replace("macro_report_", "")
        try:
            out[d] = parse_macro_report(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return out


def fill_context(macro, fire_date, sector):
    """(vix, wind) on the fill day from the latest report dated on or before it (the fill-day report
    is written at ~16:45 Irish time, around the US midday)."""
    days = [d for d in macro if d <= fire_date]
    if not days:
        return None, None
    d = max(days)
    if (date.fromisoformat(fire_date) - date.fromisoformat(d)).days > MACRO_MAX_AGE_DAYS:
        return None, None
    vix, bias = macro[d]
    return vix, sector_wind(bias, sector)


def num(x):
    """float, or None for None / NaN (pandas turns a missing exit price into NaN)."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(x) else x


def usable(o):
    """A WAIT can start (or move) a run only with a close-above level near its scan price.
    A PASS, or a WAIT with a pullback / after-the-report trigger, is not usable: before a fire it
    ends the run (the scan may still drop or change a trigger that has not fired)."""
    if o.get("verdict", "WAIT") != "WAIT":
        return False
    lv, px = num(o.get("level")), num(o.get("price"))
    return bool(lv and px and abs(lv / px - 1) * 100 <= SANITY_PCT)


def add_days(day, n):
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def _rescued(group):
    return (group or "").upper().startswith("BUBBLE")


# ---------------------------------------------------------------- sources (read only)
def load_observations(tracking_db=TRACKING_DB, history_dir=SCAN_HISTORY_DIR):
    """Every WAIT and PASS the scan wrote: tracker rows (the tracker skips repeat WAITs) plus the
    dated scan copies (every row, repeats included, since 2026-12-04). Bubble rescues out.
    -> DataFrame date, ticker, verdict, price, level, stop, target, strategy, sector, rating, stretch."""
    rows = []
    con = sqlite3.connect(tracking_db)
    try:
        t3 = {(d, t): lv for d, t, lv in con.execute(f"SELECT scan_date, ticker, level FROM {TEST3_TABLE}")}
    except sqlite3.OperationalError:          # Test 3 closed and its table dropped
        t3 = {}
    con.row_factory = sqlite3.Row
    for r in con.execute(f"""SELECT scan_date, ticker, selection_group, final_verdict, entry, stop, target,
                                    target_pipeline, strategy_type, sector, rating, final_verdict_reason, stretch_label
                             FROM {TRACKER_TABLE}
                             WHERE final_verdict LIKE 'WAIT%' OR final_verdict LIKE 'PASS%'"""):
        if _rescued(r["selection_group"]):
            continue
        rows.append({"date": r["scan_date"], "ticker": r["ticker"], "verdict": r["final_verdict"][:4].upper(),
                     "price": r["entry"],
                     "level": trigger_level(t3.get((r["scan_date"], r["ticker"])), r["final_verdict_reason"]),
                     "stop": r["stop"], "target": r["target_pipeline"] or r["target"],
                     "strategy": r["strategy_type"], "sector": r["sector"], "rating": r["rating"],
                     "stretch": r["stretch_label"], "src": "tracker"})
    con.close()
    seen = {(r["date"], r["ticker"]) for r in rows}
    for f in sorted(Path(history_dir).glob("scan_test_group_*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("skipped %s: %s", f.name, e)
            continue
        day = data.get("scan_date") or f.stem.rsplit("_", 1)[-1]
        for r in data.get("candidates", []):              # rescued_candidates left out
            verdict = (r.get("final_verdict") or "")[:4].upper()
            if verdict not in ("WAIT", "PASS") or (day, r.get("ticker")) in seen:
                continue
            rows.append({"date": day, "ticker": r["ticker"], "verdict": verdict, "price": r.get("entry"),
                         "level": trigger_level(t3.get((day, r["ticker"])), r.get("final_verdict_reason")),
                         "stop": r.get("stop"), "target": r.get("target"), "strategy": r.get("strategy_type"),
                         "sector": r.get("sector"), "rating": r.get("rating"),
                         "stretch": r.get("stretch_label"), "src": "copy"})
    cols = ["date", "ticker", "verdict", "price", "level", "stop", "target", "strategy", "sector", "rating", "stretch", "src"]
    return pd.DataFrame(rows, columns=cols).sort_values(["ticker", "date"]).reset_index(drop=True)


def load_buys(tracking_db=TRACKING_DB):
    """The system's real BUYs (tracker rows; bubble rescues out)."""
    con = sqlite3.connect(tracking_db)
    b = pd.read_sql(f"""SELECT scan_date AS date, ticker, selection_group, entry, outcome, exit_date, exit_price
                        FROM {TRACKER_TABLE} WHERE final_verdict LIKE 'BUY%'""", con)
    con.close()
    return b[~b.selection_group.map(_rescued)].drop(columns="selection_group").sort_values(["ticker", "date"])


def download(tickers, start):
    """Unadjusted daily bars {ticker: DataFrame}, so they match the levels the scan wrote."""
    import yfinance as yf
    raw = yf.download(sorted(set(tickers)), start=start, progress=False, auto_adjust=False,
                      group_by="ticker", threads=True)
    out = {}
    for t in set(tickers):
        try:
            df = raw[t][[c for c in ("Open", "High", "Low", "Close", "Volume") if c in raw[t].columns]]
            df = df.dropna(subset=["Close"])
        except KeyError:
            continue
        if not df.empty:
            out[t] = df
    return out


def vol_ratio20(df, i):
    """Volume of bar i over the average of the 20 bars before it (None without volume data)."""
    if "Volume" not in df.columns or i < 20:
        return None
    avg = pd.to_numeric(df["Volume"].iloc[i - 20:i], errors="coerce").mean()
    v = num(df["Volume"].iloc[i])
    return round(v / avg, 2) if v is not None and avg and avg > 0 else None


def completed(df, now=None):
    """Drop today's bar unless it is late enough that every market has closed (as Test 3)."""
    now = now or datetime.now()
    return df if now.hour >= 22 else df[df.index.normalize() < pd.Timestamp(now.date())]


# ---------------------------------------------------------------- exit engine (as Test 3)
def replay(bars, entry, stop, target, close_date):
    """Walk the sessions AFTER the entry day -> dict(outcome, date, price) or None if still open.
    Target wins if target and stop are touched on one bar; fills at the level; otherwise the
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


def rule_arm(df, entry_date, entry, stop, target, strategy, intraday=False, at_open=False):
    """A rule entry on entry_date at `entry`. Target = the higher of the WAIT's target and
    entry + 1.2R (the tracker's floor rule), stop = the WAIT's stop, time stop by strategy.

    intraday=True: bought DURING entry_date (the buy order at the trigger filled), so the rest of
    that session counts too: the target if the day's high reached it (prices above the trigger
    come after the fill), the stop only if the day CLOSED at or below it (the day's low may have
    come before the fill). at_open=True: bought at entry_date's OPEN, so that whole session counts
    like any later one (Test 5's next-open context arm). Neither: bought at entry_date's close.
    -> dict(entry, target, outcome, exit_date, exit_price, pct); outcome None = still open,
    pct then marked to the last close."""
    out = {"entry": None, "target": None, "outcome": None, "exit_date": None, "exit_price": None, "pct": None}
    if entry_date is None or entry is None:
        return out
    out["entry"] = round(float(entry), 4)
    stop, target = num(stop), num(target)
    if stop is None or not stop < entry:
        out["outcome"] = "INVALID"
        return out
    tgt = max(float(target or 0), entry + TARGET_FLOOR_R * (entry - stop))
    out["target"] = round(tgt, 4)
    n = STRATEGY_TIME_STOP.get((strategy or "").upper(), DEFAULT_TIME_STOP)
    close_date = add_trading_days(date.fromisoformat(entry_date), n).isoformat()
    ex = None
    if intraday:
        b = df[df.index.normalize() == pd.Timestamp(entry_date)].iloc[0]
        if b["High"] >= tgt:
            ex = {"outcome": "TARGET_HIT", "date": entry_date, "price": tgt}
        elif b["Close"] <= stop:
            ex = {"outcome": "STOP_HIT", "date": entry_date, "price": float(stop)}
    if ex is None:
        after = df.index >= pd.Timestamp(entry_date) if at_open else df.index > pd.Timestamp(entry_date)
        ex = replay(df[after], entry, stop, tgt, close_date)
    if ex:
        out.update(outcome=ex["outcome"], exit_date=ex["date"], exit_price=round(ex["price"], 4))
        out["pct"] = round((ex["price"] / entry - 1) * 100, 2)
    else:
        out["pct"] = round((float(df["Close"].iloc[-1]) / entry - 1) * 100, 2)
    return out


# ---------------------------------------------------------------- runs
def build_runs(ticker, obs, buys, df, today, fill="touch"):
    """obs: this ticker's WAIT / PASS observations (dicts, sorted by date); buys: its BUY rows
    (dicts, sorted); df: completed daily bars. -> list of run dicts.

    fill="touch" (Test 4, described below): the order fills on the first session whose HIGH
    reaches the trigger. fill="close" (Test 5, "close above trigger", 2026-12-09): the FIRE is the
    first session that CLOSES above the trigger, bought at that close (trig_* = that arm; the next
    session's open is kept as next_date / next_open); everything else is the same.

    A run starts at a WAIT with a usable close-above trigger: a buy order rests at the trigger
    price from the NEXT session on (as Test 3: the scan day itself does not count). Day by day:
    a newer WAIT before the fill moves the order to its trigger (and restarts the 14 days); a
    newer PASS, or WAIT with a pullback / no trigger, cancels it (TRIGGER_DROPPED); a real BUY on
    or before the day ends the run (BOUGHT_BEFORE_FIRE: the rule changes nothing); 14 days
    without the price reaching the order: NOT_FIRED; the first session whose HIGH reaches the
    order is the FIRE: filled at the trigger price, or at the open if the stock opened above it.
    After a fire the next run can start only once the rule's trade has closed (and after a real
    BUY counted for this run); that next run's first WAIT also ends this run's 30-day watch for
    the system's own BUY, so one real BUY is never counted twice."""
    runs, i, last_end = [], 0, ""
    days = [d.strftime("%Y-%m-%d") for d in df.index]
    while i < len(obs):
        o = obs[i]
        if o["date"] <= last_end or not usable(o):
            i += 1
            continue
        run = {"ticker": ticker, "first_wait_date": o["date"], "first_level": o["level"],
               "first_price": o["price"], "n_waits_before_fire": 1, "status": None, "fire_date": None,
               "rewaits_after_fire": 0, "raised_after_fire": 0, "passed_after_fire": 0,
               "real_buy_date": None}
        in_force, window_end, k = o, add_days(o["date"], WINDOW_DAYS), i + 1
        for d_ix, ds in enumerate(days):
            if ds <= o["date"]:
                continue
            while k < len(obs) and obs[k]["date"] < ds:       # scans before this session's order
                ob = obs[k]
                k += 1
                run["n_waits_before_fire"] += 1
                if not usable(ob):
                    run["status"], run_end = "TRIGGER_DROPPED", ob["date"]
                    break
                in_force, window_end = ob, add_days(ob["date"], WINDOW_DAYS)
            if run["status"]:
                break
            b = next((b for b in buys if o["date"] < b["date"] <= ds), None)
            if b is not None:
                run.update(status="BOUGHT_BEFORE_FIRE", real_buy_date=b["date"])
                run_end = b["date"]
                break
            if ds > window_end:
                run["status"], run_end = "NOT_FIRED", window_end
                break
            bar, lvl = df.iloc[d_ix], float(in_force["level"])
            if fill == "close":
                if round(float(bar["Close"]), 4) > round(lvl, 4):     # Yahoo float noise: 67.29000001 is not above 67.29
                    cls = float(bar["Close"])
                    run.update(status="FIRED", fire_date=ds, fill_price=round(cls, 4), gap_fill=0,
                               fire_close=round(cls, 4), closed_below_on_fire=0,
                               fill_close_vs_level_pct=round((cls / lvl - 1) * 100, 2),
                               fill_vol20=vol_ratio20(df, d_ix))
                    if d_ix + 1 < len(days):
                        run.update(next_date=days[d_ix + 1], next_open=num(df["Open"].iloc[d_ix + 1]))
                    break
                continue
            if bar["High"] >= lvl:
                opn = num(bar["Open"])
                gap = opn is not None and opn > lvl
                run.update(status="FIRED", fire_date=ds, fill_price=round(opn if gap else lvl, 4), gap_fill=int(gap),
                           fire_close=round(float(bar["Close"]), 4),
                           closed_below_on_fire=int(float(bar["Close"]) <= lvl),
                           fill_close_vs_level_pct=round((float(bar["Close"]) / lvl - 1) * 100, 2),
                           fill_vol20=vol_ratio20(df, d_ix))
                conf = [j for j in range(d_ix, len(days)) if days[j] <= window_end and df["Close"].iloc[j] > lvl]
                if conf:
                    run.update(conf_date=days[conf[0]], conf_close=round(float(df["Close"].iloc[conf[0]]), 4))
                break
        if run["status"] is None:                              # ran out of bars: today's and later scans
            b = next((b for b in buys if o["date"] < b["date"]), None)
            while k < len(obs) and not run["status"] and (b is None or obs[k]["date"] < b["date"]):
                ob = obs[k]
                k += 1
                run["n_waits_before_fire"] += 1
                if not usable(ob):
                    run["status"], run_end = "TRIGGER_DROPPED", ob["date"]
                else:
                    in_force, window_end = ob, add_days(ob["date"], WINDOW_DAYS)
            if run["status"] is None and b is not None:
                run.update(status="BOUGHT_BEFORE_FIRE", real_buy_date=b["date"])
                run_end = b["date"]
            elif run["status"] is None:
                run["status"] = "NOT_FIRED" if today > window_end else "WAITING"
                run_end = window_end
        run.update(wait_date=in_force["date"], level=in_force["level"], scan_price=in_force["price"],
                   stop=in_force["stop"], target_wait=in_force["target"], strategy=in_force["strategy"],
                   sector=in_force["sector"], rating=in_force["rating"], stretch=in_force["stretch"])
        if run["status"] == "FIRED":
            f = run["fire_date"]
            trig = rule_arm(df, f, run["fill_price"], in_force["stop"], in_force["target"], in_force["strategy"],
                            intraday=(fill == "touch"))
            run.update({f"trig_{key}": v for key, v in trig.items()})
            # the rule is flat again once its trade has closed (at once if the levels were INVALID);
            # the next usable WAIT after that starts a new run and ends this run's 30-day watch
            flat_from = f if trig["outcome"] == "INVALID" else trig["exit_date"]
            follow_end = add_days(f, FOLLOW_DAYS)
            if flat_from:
                nxt = next((x for x in obs[k:] if x["date"] > flat_from and usable(x)), None)
                if nxt is not None and nxt["date"] < follow_end:
                    follow_end = nxt["date"]
            b = next((b for b in buys if f < b["date"] <= follow_end), None)
            stop_at = b["date"] if b is not None else follow_end
            later = [x for x in obs[k:] if f < x["date"] < stop_at]
            run["rewaits_after_fire"] = sum(1 for x in later if x.get("verdict", "WAIT") == "WAIT")
            run["raised_after_fire"] = sum(1 for x in later if x.get("verdict", "WAIT") == "WAIT"
                                           and (num(x.get("level")) or 0) > run["level"])
            run["passed_after_fire"] = sum(1 for x in later if x.get("verdict") == "PASS")
            if b is not None:
                run.update(real_buy_date=b["date"], real_entry=num(b["entry"]), real_outcome=b["outcome"] or None,
                           real_exit_date=b["exit_date"] or None, real_exit_price=num(b["exit_price"]))
            run["follow_end"] = follow_end
            run_end = max(flat_from or "9999-12-31", b["date"] if b is not None else f)   # open trade: no new run
        runs.append(run)
        last_end = run_end
        while i < len(obs) and obs[i]["date"] <= last_end:
            i += 1
    return runs


def score_run(run, df, today):
    """Add the arms to a FIRED run: TRIG (the rule: bought at the trigger price on the fire day),
    CONF (context: bought at the close of the first session that CLOSED above the trigger, what
    the WAIT text literally asks for, with a near-close alert) and REAL (the system's own BUY,
    or no trade)."""
    if run["status"] != "FIRED":
        return run
    a = rule_arm(df, run.get("conf_date"), run.get("conf_close"), run["stop"], run["target_wait"], run["strategy"])
    run.update({f"conf_{key}": v for key, v in a.items()})          # TRIG was scored in build_runs
    last = float(df["Close"].iloc[-1])
    if run.get("real_entry"):
        ex = run.get("real_exit_price")
        same_exit = ex if ex else last
        run["real_pct"] = round((same_exit / run["real_entry"] - 1) * 100, 2)
        run["real_vs_trig_entry_pct"] = round((run["real_entry"] / run["trig_entry"] - 1) * 100, 2)
        run["trig_same_exit_pct"] = round((same_exit / run["trig_entry"] - 1) * 100, 2)
        run["days_fire_to_buy"] = (date.fromisoformat(run["real_buy_date"]) - date.fromisoformat(run["fire_date"])).days
    else:
        run["real_pct"] = 0.0 if today > run["follow_end"] else None    # None = no BUY yet, still watching
    trig_done = run.get("trig_outcome") is not None
    real_done = (run.get("real_entry") and run.get("real_outcome")) or (not run.get("real_entry") and today > run["follow_end"])
    run["resolved"] = int(bool(trig_done and real_done))
    run["out_of_sample"] = int(run["fire_date"] >= START_DATE)
    return run


COLUMNS = ["ticker", "status", "out_of_sample", "resolved", "first_wait_date", "first_price", "first_level",
           "n_waits_before_fire", "wait_date", "scan_price", "level", "stop", "target_wait", "strategy", "sector",
           "rating", "stretch", "fire_date", "fill_price", "gap_fill", "fire_close", "closed_below_on_fire",
           "conf_date", "conf_close",
           "trig_entry", "trig_target", "trig_outcome", "trig_exit_date", "trig_exit_price", "trig_pct",
           "conf_entry", "conf_target", "conf_outcome", "conf_exit_date", "conf_exit_price", "conf_pct",
           "rewaits_after_fire", "raised_after_fire", "passed_after_fire", "follow_end", "real_buy_date",
           "days_fire_to_buy", "real_entry", "real_outcome", "real_exit_date", "real_exit_price", "real_pct",
           "real_vs_trig_entry_pct", "trig_same_exit_pct", "fill_vix", "fill_sector_wind",
           "fill_close_vs_level_pct", "fill_vol20"]


def rebuild(conn, obs=None, buys=None, px=None, today=None, now=None, macro=None):
    """Recompute every run from the sources and replace the table. -> DataFrame of runs.
    macro: {date: (vix, macro_bias)} (tests); None reads data/daily_macro_report/."""
    today = today or date.today().isoformat()
    obs = load_observations() if obs is None else obs
    buys = load_buys() if buys is None else buys
    macro = load_macro() if macro is None else macro
    if px is None:
        start = (pd.Timestamp(obs.date.min()) - pd.Timedelta(days=45)).strftime("%Y-%m-%d")  # 20+ bars for fill_vol20
        px = download(obs.ticker.unique().tolist(), start)
    runs = []
    for t, o in obs.groupby("ticker"):
        df = px.get(t)
        if df is None or df.empty:
            continue
        df = completed(df, now)
        b = buys[buys.ticker == t].to_dict("records")
        for run in build_runs(t, o.sort_values("date").to_dict("records"), b, df, today):
            if run.get("fire_date"):
                run["fill_vix"], run["fill_sector_wind"] = fill_context(macro, run["fire_date"], run.get("sector"))
            runs.append(score_run(run, df, today))
    out = pd.DataFrame(runs).reindex(columns=COLUMNS)
    out.insert(0, "updated_at", datetime.now().isoformat(timespec="seconds"))
    out.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()
    log.info("rebuilt %s: %d runs (%s)", TABLE, len(out), out.status.value_counts().to_dict() if len(out) else {})
    return out


# ---------------------------------------------------------------- report
def _arm_line(d, arm, words):
    x = d[d[f"{arm}_entry"].notna()]
    ev = pd.to_numeric(d[f"{arm}_pct"], errors="coerce").fillna(0)    # no trade / INVALID = 0
    tr = pd.to_numeric(x[x[f"{arm}_outcome"] != "INVALID"][f"{arm}_pct"], errors="coerce")
    if not len(tr):
        print(f"   {words}: no trades")
        return
    print(f"   {words}: avg per run {ev.mean():+.2f}% | trades {len(tr)}, win {100 * (tr > 0).mean():.0f}%, "
          f"avg per trade {tr.mean():+.2f}%")


def _block(name, d):
    print(f"\n-- {name}: {len(d)} fired runs ({int(d.resolved.sum())} fully closed)")
    if not len(d):
        return
    _arm_line(d, "trig", "RULE, bought at the trigger price           ")
    _arm_line(d, "conf", "context: bought at the first close above it ")
    known = d[d.real_pct.notna()]
    bought = d[d.real_entry.notna()]
    print(f"   REAL, what the system did                   : avg per run {known.real_pct.mean():+.2f}% "
          f"(no buy = 0) | bought in {len(bought)} of {len(d)}"
          + (f", median {bought.days_fire_to_buy.median():.0f} days after the fire, win "
             f"{100 * (bought.real_pct > 0).mean():.0f}%, avg per trade {bought.real_pct.mean():+.2f}%" if len(bought) else "")
          + (f"; {len(d) - len(known)} still watching" if len(known) < len(d) else ""))
    both = d[d.real_pct.notna()]
    if len(both):
        print(f"   RULE - REAL per run: {both.trig_pct.fillna(0).mean() - both.real_pct.mean():+.2f} pts  (n={len(both)})")
    bb = d[d.real_vs_trig_entry_pct.notna()]
    if len(bb):
        print(f"   Where the system did buy ({len(bb)}): its price vs the trigger price median "
              f"{bb.real_vs_trig_entry_pct.median():+.2f}%; to the same exit the rule {bb.trig_same_exit_pct.mean():+.2f}% "
              f"vs real {bb.real_pct.mean():+.2f}%")
    fake = d[d.closed_below_on_fire == 1]
    print(f"   Filled on a day that closed back at/below the trigger: {len(fake)} of {len(d)}"
          + (f" (rule avg {fake.trig_pct.fillna(0).mean():+.2f}%; later closed above within the window: "
             f"{int(fake.conf_date.notna().sum())})" if len(fake) else "")
          + f"; opened above the trigger (filled at the open): {int(d.gap_fill.sum())}")
    print(f"   After the fire the scan said WAIT again in {int((d.rewaits_after_fire > 0).sum())} of {len(d)} runs "
          f"(with a higher trigger in {int((d.raised_after_fire > 0).sum())}), PASS in "
          f"{int((d.passed_after_fire > 0).sum())}")


STRETCHED = ("STOCK", "SECTOR", "BOTH")    # scan/stretch_label.py; CALM = neither ran up


def _label(d):
    """Run-up label of the WAIT in force at the fill: CALM / STOCK / SECTOR / BOTH, '' if none."""
    return d.stretch.fillna("").astype(str).str.upper().str.split().str[0].fillna("")


def _period(name, d):
    """One period: all fired runs, then the CALM runs, then the stretched runs, each in full."""
    print(f"\n==== {name} ====")
    _block("ALL", d)
    lab = _label(d)
    _block("CALM (neither the stock nor its sector had run up)", d[lab == "CALM"])
    st = d[lab.isin(STRETCHED)]
    _block("STRETCHED (STOCK / SECTOR / BOTH ran up)", st)
    parts = []
    for s in STRETCHED:
        g = st[_label(st) == s]
        k = g[g.real_pct.notna()]
        if len(g):
            parts.append(f"{s} {len(g)}" + (f" (RULE {k.trig_pct.fillna(0).mean():+.2f}% vs REAL "
                                            f"{k.real_pct.mean():+.2f}%, n={len(k)})" if len(k) else ""))
    if parts:
        print("   stretched by label: " + "; ".join(parts))
    none = d[~lab.isin(("CALM",) + STRETCHED)]
    if len(none):
        print(f"   {len(none)} run(s) with no run-up label: in ALL only")
    if len(d):
        _conditions(d)
        _strength(d)


def _split_table(d, title, rows):
    lab = _label(d)
    print(f"\n-- {title}:")
    print(f"   {'':24s} {'CALM':46s} STRETCHED")
    for name, mask in rows:
        if mask.any():
            print(f"   {name:24s} {_cond_cell(d[mask & (lab == 'CALM')]):46s} {_cond_cell(d[mask & lab.isin(STRETCHED)])}")


VOL_WEAK, VOL_STRONG = 0.8, 1.5     # same cut-offs as the scan's breakout volume rule (WEAK / MEDIUM / STRONG)


def _strength(d):
    """CALM vs STRETCHED by how strong the breakout day was: where it CLOSED against the trigger,
    and its volume vs the 20-day average. Context only (2026-12-08): the close is known only after
    the order has filled, so it can inform holding / selling, not the entry."""
    if "fill_vol20" not in d.columns:
        print("\n-- by breakout strength on the fill day: not in this table yet (next nightly rebuild)")
        return
    c = pd.to_numeric(d.fill_close_vs_level_pct, errors="coerce")
    v = pd.to_numeric(d.fill_vol20, errors="coerce")
    _split_table(d, "by breakout strength on the fill day (close vs the trigger; volume x 20-day average)", [
        ("closed at/below trigger", c <= 0), ("closed 0-1% above", (c > 0) & (c <= 1)),
        ("closed 1-3% above", (c > 1) & (c <= 3)), ("closed >3% above", c > 3),
        (f"volume WEAK <{VOL_WEAK:g}x", v < VOL_WEAK), (f"volume MEDIUM {VOL_WEAK:g}-{VOL_STRONG:g}x", (v >= VOL_WEAK) & (v < VOL_STRONG)),
        (f"volume STRONG >={VOL_STRONG:g}x", v >= VOL_STRONG), ("volume unknown", v.isna())])


def _cond_cell(g):
    if not len(g):
        return "-"
    k = g[g.real_pct.notna()]
    s = f"n {len(g):3d}  RULE {pd.to_numeric(g.trig_pct, errors='coerce').fillna(0).mean():+.2f}%"
    if len(k):
        s += f" (RULE-REAL {pd.to_numeric(k.trig_pct, errors='coerce').fillna(0).mean() - k.real_pct.mean():+.2f}, n={len(k)})"
    return s


def _conditions(d):
    """CALM vs STRETCHED by the market on the fill day (daily macro report). Context only (2026-12-08):
    shows whether a result holds in calm and stressed markets and in tailwind / headwind sectors."""
    if "fill_vix" not in d.columns:
        print("\n-- by market conditions on the fill day: not in this table yet (next nightly rebuild)")
        return
    vix = pd.to_numeric(d.fill_vix, errors="coerce")
    wind = d.fill_sector_wind.fillna("").astype(str)
    _split_table(d, "by market conditions on the fill day (daily macro report: VIX, and the stock's sector in its Macro Bias)", [
        (f"VIX < {VIX_SPLIT:g}", vix < VIX_SPLIT), (f"VIX >= {VIX_SPLIT:g}", vix >= VIX_SPLIT), ("VIX unknown", vix.isna()),
        ("sector tailwind", wind == "tailwind"), ("sector neutral", wind == "neutral"),
        ("sector headwind", wind == "headwind"), ("no macro report", wind == "")])


def _decision(name, closed):
    """(text, passed) of the pass rule on these fully closed out-of-sample runs."""
    if len(closed) < MIN_CLOSED:
        return f"{name}: {len(closed)}/{MIN_CLOSED} fully closed out-of-sample fired runs. NOT YET.", None
    gap = closed.trig_pct.fillna(0).mean() - closed.real_pct.mean()
    tr = closed[closed.trig_outcome != "INVALID"].trig_pct
    ok = bool(gap >= MIN_GAP_PTS and len(tr) and tr.mean() > 0)
    return (f"{name}: {len(closed)} fully closed out-of-sample fired runs, RULE - REAL {gap:+.2f} pts per run "
            f"(need >= {MIN_GAP_PTS}), RULE per trade {tr.mean():+.2f}% (need > 0): {'PASS' if ok else 'FAIL'}."), ok


def report(conn):
    try:
        d = pd.read_sql(f"SELECT * FROM {TABLE}", conn)
    except Exception:
        print("No table yet: run `nightly` first.")
        return 1
    print(f"=== RUNNING TEST: fired trigger rule (Test 4) === {datetime.now():%Y-%m-%d %H:%M:%S}")
    print(f"   table rebuilt {d.updated_at.iloc[0] if len(d) else '-'}; runs by status: {d.status.value_counts().to_dict()}")
    print("   (BOUGHT_BEFORE_FIRE / NOT_FIRED / TRIGGER_DROPPED / WAITING: the rule changes nothing (yet); "
          "only FIRED runs, where the price reached the trigger, are compared)")
    print("   Each period is shown for ALL fired runs, then split by the run-up label of the WAIT in force "
          "at the fill (scan/stretch_label.py): CALM vs STRETCHED.")
    f = d[d.status == "FIRED"]
    _period("BACKFILL (fire before 2026-12-09)", f[f.out_of_sample == 0])
    oos = f[f.out_of_sample == 1]
    _period("OUT-OF-SAMPLE (fire from 2026-12-09)", oos)
    closed = oos[oos.resolved == 1]
    lab = _label(closed)
    print(f"\n  Decision check (the pass rule counts {DECISION_GROUP} runs only; ALL and STRETCHED for information):")
    groups = {"CALM": closed[lab == "CALM"], "ALL": closed, "STRETCHED": closed[lab.isin(STRETCHED)]}
    print(f"   DECISION  {_decision(DECISION_GROUP, groups[DECISION_GROUP])[0]}")
    for name, g in groups.items():
        if name != DECISION_GROUP:
            print(f"   info      {_decision(name, g)[0]}")
    return 0


# ---------------------------------------------------------------- main
def open_db(path=DB_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path)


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
    ap = argparse.ArgumentParser(description="Running test: fired trigger rule (tests/running tests/fired trigger rule/README.txt)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nightly")
    sub.add_parser("report")
    ap.add_argument("--db", default=str(DB_PATH), help=argparse.SUPPRESS)   # tests only
    a = ap.parse_args(argv)
    setup_logging()
    conn = open_db(a.db)
    try:
        if a.cmd == "nightly":
            rebuild(conn)
        return report(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
