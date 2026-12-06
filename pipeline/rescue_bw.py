#!/usr/bin/env python3
"""
pipeline/rescue_bw.py — Rescued_BW: a second, autonomous rank alongside pipeline/watchlist_ranker.py

Runs after pipeline/watchlist_ranker.py in the pipeline, as its own separate step with
its own output file (data/rescued_bw.json) -- deliberately not a section glued
onto pipeline/watchlist_ranker.py's own run or output. It builds the exact same scored
universe (via watchlist_ranker.build_scored_universe(), imported rather than
reimplemented, so both pipelines score identically by construction) and then
asks a different question of it: not "who's in the top N", but "who in the
top RESCUE_BW_POOL_END on composite score sits in a sector/industry whose
bubble watch says a rally may be under way?" (2026-10-10: the pool starts at
pipeline-1 rank #1 -- RESCUE_BW_TOP_CUTOFF = 0 -- not #21 as originally.)

Mirrors watchlist_ranker.regime_penalty()'s bubble-watch gate from the other
side: that function penalizes a sector once Kindleberger Stage 4 is CONFIRMED
(too late, distribution phase). This script rescues the opposite case -- Stage
2 (Boom) or Stage 3 (Euphoria) only -- as names worth a second look, whether
or not their composite score made the main cut (pool = ranks 1-100 since
2026-10-10). Stage 4 is never rescued here, confirmed or not (2026-10-29: an
unconfirmed Stage 4 is already late-stage, not an early rally).

Usage:
  python3 pipeline/rescue_bw.py              — full universe (pool = pipeline-1 ranks 1-100)
  python3 pipeline/rescue_bw.py --eu         — EU tickers only
  python3 pipeline/rescue_bw.py --us         — US tickers only
"""

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401


import json, argparse, sys
from datetime import datetime
from pathlib import Path

from config import RESCUE_BW_TOP_CUTOFF, RESCUE_BW_POOL_END, RESCUED_BW_PATH, RESCUE_BW_WEIGHTS
from watchlist_ranker import build_scored_universe, resolve_bubble_etf

OUTPUT_PATH = RESCUED_BW_PATH


def main():
    parser = argparse.ArgumentParser(prog="rescue_bw")
    parser.add_argument("--eu", action="store_true", help="EU tickers only")
    parser.add_argument("--us", action="store_true", help="US tickers only")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # so the arrows/dashes print on any Windows console
    except Exception:
        pass

    # Two passes, deliberately -- "who's excluded" and "how do they score"
    # are different questions that must NOT share one weight set:
    #
    # 1) Pipeline 1's OWN weights (config.COMPOSITE_WEIGHTS, the default)
    #    decide who is actually in pipeline/watchlist_ranker.py's real top
    #    RESCUE_BW_TOP_CUTOFF -- that's the exclusion set this script rescues
    #    FROM (empty since 2026-10-10, cutoff = 0; the pool's ranks still come
    #    from these weights). Scoring this with RESCUE_BW_WEIGHTS instead would silently
    #    change who counts as "already in the top 20", which is a different
    #    universe than the one pipeline 1 actually produced (verified live,
    #    2026-10-05: 4 tickers differed between the two top-20s on the same
    #    day's data -- APA/SNDK dropped out, AMP.MI/ENI.MI appeared).
    # 2) RESCUE_BW_WEIGHTS then scores and orders the rescued pool itself --
    #    this is the part that's legitimately allowed to use a different
    #    pillar split, per the earlier request.
    result_default = build_scored_universe(args)
    if result_default is None:
        print("\n  market_data.json not found — run pipeline/fetch_data.py first.\n")
        return
    scored_default, _, _ = result_default
    # Pool = pipeline 1's ranks RESCUE_BW_TOP_CUTOFF+1 .. RESCUE_BW_POOL_END
    # (1-100 since 2026-10-10), ranked on pipeline 1's own weights; pipeline-1 rank is kept
    # on each rescued row so the output shows where it came from.
    ranked_default = sorted(scored_default, key=lambda x: -x["score"])
    pool_ranks = {
        row["ticker"]: i
        for i, row in enumerate(ranked_default, 1)
        if RESCUE_BW_TOP_CUTOFF < i <= RESCUE_BW_POOL_END
    }

    result_rescue = build_scored_universe(args, weights=RESCUE_BW_WEIGHTS)
    if result_rescue is None:
        print("\n  market_data.json not found — run pipeline/fetch_data.py first.\n")
        return
    scored, sector_rotation_raw, bubble_watch_raw = result_rescue

    rescue_pool = [row for row in scored if row["ticker"] in pool_ranks]

    rescued = []
    for row in rescue_pool:
        etf, _, _ = resolve_bubble_etf(row.get("sector"), row.get("industry"), sector_rotation_raw)
        if not etf:
            continue
        bubble_entry = (bubble_watch_raw or {}).get(etf)
        if not bubble_entry:
            continue
        stage = bubble_entry.get("stage")
        if stage not in (2, 3):
            continue  # Stage 4 (confirmed or initial) is never rescued
        rescued.append({
            **row,
            "bubble_stage": stage,
            "bubble_theme": bubble_entry.get("theme"),
            "bubble_etf":   etf,
            "normal_rank":  pool_ranks[row["ticker"]],   # name read by scan.md / scan_logger / print below
            "rescue_flag":  None,                         # Stage 4 never rescued -> no late-stage flag
        })
    rescued.sort(key=lambda x: -x["score"])

    # ── Print ─────────────────────────────────────────────────────────────
    today = datetime.today().strftime("%Y-%m-%d")
    filter_label = " (EU)" if args.eu else " (US)" if args.us else ""
    print(f"\n  {'='*72}")
    print(f"  RESCUED_BW{filter_label} — pipeline-1 ranks {RESCUE_BW_TOP_CUTOFF + 1}-{RESCUE_BW_POOL_END}, early bubble-watch stage — {today}")
    print(f"  {'='*72}")
    if rescued:
        print(f"  {'TICKER':<12} {'P1#':>4} {'SCORE':>6}  {'CONV':<8} {'STAGE':>5}  THEME / FLAG")
        print(f"  {'─'*72}")
        for row in rescued:
            flag  = f" — {row['rescue_flag']}" if row.get("rescue_flag") else ""
            theme = row.get("bubble_theme") or ""
            print(f"  {row['ticker']:<12} {row['normal_rank']:>4} {row['score']:>6.1f}  {row['conviction']:<8} "
                  f"{row['bubble_stage']:>5}  {theme}{flag}")
    else:
        print("  (none — data/bubble_watch.json missing/stale, or nothing in pipeline-1 ranks "
              f"{RESCUE_BW_TOP_CUTOFF + 1}-{RESCUE_BW_POOL_END} is at an early bubble-watch stage right now)")

    # ── Save ──────────────────────────────────────────────────────────────
    output = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "top_cutoff":   RESCUE_BW_TOP_CUTOFF,
        "pool_end":     RESCUE_BW_POOL_END,
        "Rescued_BW":   rescued,
    }
    Path(OUTPUT_PATH).parent.mkdir(exist_ok=True)
    with open(OUTPUT_PATH, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\n  Saved → {OUTPUT_PATH}\n")


if __name__ == "__main__":
    main()
