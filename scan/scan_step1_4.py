#!/usr/bin/env python3

# Scripts live in folders since 2026-12-06 (README.md): put the repo root on the import
# path; repo_paths then adds pipeline/, scan/, monitors/, trades/ and tools/.
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401

import json
from types import SimpleNamespace

from watchlist_ranker import build_scored_universe

# Quality pool (changed 2026-11-17): all High CONFIRMED + the top MEDIUM_POOL_SIZE
# Medium CONFIRMED ranked by watchlist_ranker's composite score (tech/fund/alt/volatility
# + regime penalty), no longer by f_score. A 2026-11-17 replay of 9 Oct-2 Nov found the
# f_score cut-off kept the worse names (10-day fwd: top 20 by f_score -1.9% vs the cut
# Medium names +2.6%; e.g. GEHC cut 11 days running) and the at-the-time logged f_score
# had no edge (corr with outcome -0.15).
MEDIUM_POOL_SIZE = 20

with open('data/market_data.json', encoding='utf-8') as f:
    market = json.load(f)
with open('data/fundamental_data.json', encoding='utf-8') as f:
    fund = json.load(f).get('fundamentals', {})

signals = market.get('signals', [])

# Composite score for the whole universe -- same function and inputs as pipeline/watchlist_ranker.py
scored = build_scored_universe(SimpleNamespace(eu=False, us=False))
composite = {r['ticker']: r['score'] for r in scored[0]} if scored else {}
if not composite:
    print("WARNING: composite scores unavailable -- Medium pool falls back to f_score order")

rows = []
for s in signals:
    conv = s.get('conviction')
    if conv not in ('High', 'Medium'):
        continue
    ticker = s.get('ticker')
    f = fund.get(ticker)
    if f is None:
        flag = ''
        f_score = None
        rating = None
    else:
        f_score = f.get('f_score')
        rating = f.get('rating')
        if rating in ('Undervalued', 'Fair'):
            flag = 'CONFIRMED'
        elif rating == 'Overvalued':
            flag = 'CAUTION'
        else:
            flag = ''
    rows.append({
        'ticker': ticker, 'setup': s.get('setup'), 'entry': s.get('entry'),
        'stop': s.get('stop'), 'target': s.get('target'), 'tech': conv,
        'f_score': f_score, 'rating': rating, 'flag': flag,
        'composite': composite.get(ticker),
        'volume_ratio': s.get('volume_ratio'), 'atr_pct': s.get('atr_pct'),
        'trend': s.get('trend'), 'rr': s.get('rr'),
        'quality_pool': None,
    })

confirmed = [r for r in rows if r['flag'] == 'CONFIRMED']
caution = [r for r in rows if r['flag'] == 'CAUTION']
nodata = [r for r in rows if r['flag'] == '']

# CONFIRMED order = composite desc (f_score as tie-break / fallback)
pool_key = lambda r: ((r['composite'] if r['composite'] is not None else -1), (r['f_score'] or 0))
confirmed.sort(key=pool_key, reverse=True)
caution.sort(key=lambda r: (r['volume_ratio'] or 0), reverse=True)

high_pool = [r for r in confirmed if r['tech'] == 'High']
medium_pool = [r for r in confirmed if r['tech'] == 'Medium'][:MEDIUM_POOL_SIZE]
for r in high_pool:
    r['quality_pool'] = 'HIGH'
for r in medium_pool:
    r['quality_pool'] = 'MEDIUM_TOP20'

print(f"Total High/Medium technical signals: {len(rows)}")
print(f"CONFIRMED: {len(confirmed)}  CAUTION: {len(caution)}  NO FUND DATA: {len(nodata)}")
print(f"QUALITY POOL: {len(high_pool)} High + {len(medium_pool)} Medium (top {MEDIUM_POOL_SIZE} by composite) = {len(high_pool) + len(medium_pool)}")
print("  High:   " + ", ".join(r['ticker'] for r in high_pool))
print("  Medium: " + ", ".join(f"{r['ticker']} ({r['composite']})" for r in medium_pool))
print()
print("=== CONFIRMED (sorted by composite desc; * = quality pool) ===")
for r in confirmed:
    mark = '*' if r['quality_pool'] else ' '
    print(f"{mark}{r['ticker']:<10} {r['setup']:<14} entry={r['entry']:<10} stop={r['stop']:<10} target={r['target']:<10} tech={r['tech']:<7} composite={str(r['composite']):<6} f_score={r['f_score']:<6} rating={r['rating']:<12} vol_ratio={r['volume_ratio']:<6} atr%={r['atr_pct']:<6} trend={r['trend']:<9} rr={r['rr']}")

print()
print("=== CAUTION (sorted by volume_ratio desc) ===")
for r in caution:
    print(f"{r['ticker']:<10} {r['setup']:<14} entry={r['entry']:<10} stop={r['stop']:<10} target={r['target']:<10} tech={r['tech']:<7} f_score={r['f_score']:<6} rating={r['rating']:<12} vol_ratio={r['volume_ratio']:<6} atr%={r['atr_pct']:<6} trend={r['trend']:<9} rr={r['rr']}")

print()
print(f"=== NO FUNDAMENTAL DATA ({len(nodata)}) — included as-is ===")
for r in nodata:
    print(f"{r['ticker']:<10} {r['setup']:<14} tech={r['tech']:<7} vol_ratio={r['volume_ratio']:<6}")

with open('scan_step1_4_output.json', 'w', encoding='utf-8') as f:
    json.dump({'quality_pool_rule': f'all High CONFIRMED + top {MEDIUM_POOL_SIZE} Medium CONFIRMED by composite',
               'quality_pool': [r['ticker'] for r in high_pool + medium_pool],
               'confirmed': confirmed, 'caution': caution, 'nodata': nodata}, f, indent=2)
