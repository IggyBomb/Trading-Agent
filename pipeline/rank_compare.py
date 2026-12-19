#!/usr/bin/env python3
"""
pipeline/rank_compare.py -- the same ranking twice: classic, and with the regime vector's points
(added 2026-12-19)

Both rankings come from ONE run on the same prices, so every difference is the vector's and
nothing else. Read-only for the rest of the system: watchlist_ranked.json, the scan and the
agents keep using the classic ranking.

  classic   composite score of watchlist_ranker.py
  vector    classic + the points of regime_vector.points_for() (US tech / healthcare / staples)

It also applies the scan's own pool rule (scan/scan_step1_4.py: all High CONFIRMED + top 20
Medium CONFIRMED) to both, because that is where the order really matters: who gets analysed.

Writes data/rank_compare.json (today) and data/rank_compare.db, table rank_compare (one row per
ticker and day, a re-run replaces the day). For studies join it on (snap_date, ticker) with the
universe log, which has the forward returns.

This is for looking, not for deciding. Rule to adopt the points, fixed on 2026-12-17: at least 40
days from 2026-12-18 AND 4 changes of state (~6 months); at 10 sessions the top 50 of the vector
ranking beat the classic top 50 by 0.25 points on average, on 55% of the days and in both halves.

Usage: python3 pipeline/rank_compare.py            (after regime_vector.py and the ranker)
       python3 pipeline/rank_compare.py --show     prints today's saved comparison again; this is
                                                   what run_pipeline.sh shows at the end
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401

import json
import sqlite3
from datetime import datetime
from types import SimpleNamespace

from config import (  # noqa: E402
    DATA_DIR, FUNDAMENTAL_PATH, MARKET_DATA_PATH, REGIME_VECTOR_PATH, RV_MAX_AGE_HOURS,
)
from regime_vector import message, points_for
from watchlist_ranker import build_scored_universe, load_gold_regime as load_fresh_json

MEDIUM_POOL_SIZE = 20           # same as scan/scan_step1_4.py (a test keeps them equal)
SHOW_ROWS = 15                  # rows printed for each ranking
OUT_JSON = DATA_DIR / "rank_compare.json"
OUT_DB = DATA_DIR / "rank_compare.db"
COLS = ["snap_date", "ticker", "sector", "state", "micro", "points", "score_classic", "score_vector",
        "rank_classic", "rank_vector", "pool_classic", "pool_vector"]


def both_rankings(scored: list[dict], state: str | None) -> list[dict]:
    rows = []
    for s in scored:
        pts = points_for(state, s.get("sector"), s["ticker"])
        rows.append({"ticker": s["ticker"], "sector": s.get("sector"), "points": pts,
                     "score_classic": s["score"],
                     "score_vector": round(min(100.0, max(0.0, s["score"] + pts)), 1)})
    for kind in ("classic", "vector"):
        for i, r in enumerate(sorted(rows, key=lambda r: -r[f"score_{kind}"]), 1):
            r[f"rank_{kind}"] = i
    return rows


def pool(signals: list[dict], fund: dict, score: dict) -> dict[str, str]:
    """{ticker: 'HIGH' | 'MEDIUM_TOP20'} by the rule of scan/scan_step1_4.py."""
    ok = [s for s in signals if s.get("conviction") in ("High", "Medium")
          and (fund.get(s["ticker"]) or {}).get("rating") in ("Undervalued", "Fair")]
    ok.sort(key=lambda s: (score.get(s["ticker"], -1), fund[s["ticker"]].get("f_score") or 0), reverse=True)
    medium = [s["ticker"] for s in ok if s["conviction"] == "Medium"][:MEDIUM_POOL_SIZE]
    return {**{s["ticker"]: "HIGH" for s in ok if s["conviction"] == "High"},
            **{t: "MEDIUM_TOP20" for t in medium}}


def save(rows: list[dict], day: str, db=OUT_DB):
    with sqlite3.connect(db) as c:
        c.execute(f"CREATE TABLE IF NOT EXISTS rank_compare ({', '.join(COLS)}, PRIMARY KEY (snap_date, ticker))")
        c.execute("DELETE FROM rank_compare WHERE snap_date = ?", (day,))
        c.executemany(f"INSERT INTO rank_compare VALUES ({', '.join('?' * len(COLS))})",
                      [tuple(r.get(k) for k in COLS) for r in rows])


def side_by_side(data: dict, color: bool = False) -> str:
    """The two rankings next to each other, then who enters and who leaves the analysed group."""
    rows, by = data["rows"], {r["ticker"]: r for r in data["rows"]}

    def paint(text, pts):
        return f"\033[{32 if pts > 0 else 31}m{text}\033[0m" if color and pts else text

    def cell(r, kind):
        mark = "*" if r[f"pool_{kind}"] else " "
        text = f"{r[f'rank_{kind}']:>3}{mark} {r['ticker']:<9} {(r['sector'] or '-')[:18]:<18} {r[f'score_{kind}']:>5.1f}"
        if kind == "vector":
            moved = r["rank_classic"] - r["rank_vector"]
            text += f"  {r['points']:+3.0f}  {moved:+5d}" if r["points"] else f"   --  {moved:+5d}"
            text = paint(text, r["points"])
        return text

    top = {k: sorted(rows, key=lambda r: r[f"rank_{k}"])[:SHOW_ROWS] for k in ("classic", "vector")}
    out = ["", f"=== RANKING: CLASSIC vs VECTOR === {data['date']}   vector {data['state']} (micro {data['micro']})", "",
           f"  {'CLASSIC (the scan uses this one)':<40} |  WITH THE VECTOR (comparison only)",
           f"  {'  #  TICKER    SECTOR             SCORE':<40} |    #  TICKER    SECTOR             SCORE  PTS  MOVED",
           f"  {'-' * 40} | {'-' * 53}"]
    out += [f"  {cell(a, 'classic'):<40} |  {cell(b, 'vector')}" for a, b in zip(top["classic"], top["vector"])]
    out += ["", "  * = in the group the agents analyse (all High + top 20 Medium)",
            f"  With the vector {len(data['entered'])} names would enter that group and {len(data['left'])} would leave it:"]
    for word, names in (("IN ", data["entered"]), ("OUT", data["left"])):
        listed = ", ".join(paint(f"{t} ({by[t]['rank_classic']} -> {by[t]['rank_vector']})", by[t]["points"]) for t in names)
        out.append(f"    {word}  {listed or 'nobody'}")
    if data.get("message"):
        out += ["", "  " + data["message"]]
    return "\n".join(out) + "\n"


def show() -> int:
    data = json.loads(OUT_JSON.read_text()) if OUT_JSON.exists() else {}
    if data.get("date") != datetime.today().strftime("%Y-%m-%d"):
        print("\n  Ranking comparison: not available today.\n")
        return 1
    print(side_by_side(data, color=sys.stdout.isatty()))
    return 0


def main() -> int:
    if "--show" in sys.argv[1:]:
        return show()
    vector = load_fresh_json(REGIME_VECTOR_PATH, RV_MAX_AGE_HOURS)
    state = vector.get("state")
    if state not in ("ON", "OFF"):
        print("\n  Regime vector missing, old or UNKNOWN: no comparison today.\n")
        return 1
    result = build_scored_universe(SimpleNamespace(eu=False, us=False))
    if not result:
        print("\n  market_data.json not found -- run pipeline/fetch_data.py first.\n")
        return 1
    rows = both_rankings(result[0], state)
    with open(MARKET_DATA_PATH, encoding="utf-8") as f:
        signals = json.load(f).get("signals", [])
    with open(FUNDAMENTAL_PATH, encoding="utf-8") as f:
        fund = json.load(f).get("fundamentals", {})
    pools = {k: pool(signals, fund, {r["ticker"]: r[f"score_{k}"] for r in rows}) for k in ("classic", "vector")}
    day = datetime.today().strftime("%Y-%m-%d")
    for r in rows:
        r.update(snap_date=day, state=state, micro=vector.get("micro"),
                 pool_classic=pools["classic"].get(r["ticker"]), pool_vector=pools["vector"].get(r["ticker"]))
    save(rows, day)
    by = {r["ticker"]: r for r in rows}
    entered = sorted(set(pools["vector"]) - set(pools["classic"]), key=lambda t: by[t]["rank_vector"])
    left = sorted(set(pools["classic"]) - set(pools["vector"]), key=lambda t: by[t]["rank_classic"])
    keep = [r for r in rows if min(r["rank_classic"], r["rank_vector"]) <= 100 or r["ticker"] in entered + left]
    with open(OUT_JSON, "w") as f:
        json.dump({"date": day, "state": state, "micro": vector.get("micro"), "message": message(vector), "entered": entered, "left": left,
                   "rows": keep}, f, indent=2)
    return show()


if __name__ == "__main__":
    sys.exit(main())
