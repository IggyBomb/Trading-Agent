"""Classic and vector ranking side by side (pipeline/rank_compare.py, 2026-12-19). Offline."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np

import rank_compare as rc

ROOT = Path(__file__).resolve().parent.parent


def test_only_the_vector_points_separate_the_two():
    scored = [{"ticker": "TEC", "sector": "Technology", "score": 74.0}, {"ticker": "HLT", "sector": "Healthcare", "score": 71.0},
              {"ticker": "ENE", "sector": "Energy", "score": 72.0}, {"ticker": "TEC.DE", "sector": "Technology", "score": 60.0}]
    order = lambda rows, k: [r["ticker"] for r in sorted(rows, key=lambda r: r[f"rank_{k}"])]
    off, on = rc.both_rankings(scored, "OFF"), rc.both_rankings(scored, "ON")
    assert order(off, "classic") == order(on, "classic") == ["TEC", "ENE", "HLT", "TEC.DE"]
    assert order(off, "vector") == ["HLT", "ENE", "TEC", "TEC.DE"]
    assert order(on, "vector") == ["TEC", "ENE", "HLT", "TEC.DE"]


def test_pool_rule_is_the_one_of_the_scan(tmp_path):
    """Runs the real scan_step1_4.py on a made-up universe and compares the pools."""
    rng = np.random.default_rng(2)
    names = [f"T{i}" for i in range(120)]
    sig = [{"ticker": n, "conviction": str(rng.choice(["High", "Medium", "Low"], p=[.1, .6, .3])), "setup": "x", "entry": 1, "stop": 1,
            "target": 1, "volume_ratio": 1.0, "atr_pct": 2.0, "trend": "up", "rr": 1, "close": 10, "ma50": 9, "ma200": 8,
            "rsi": float(rng.uniform(30, 70))} for n in names]
    fund = {n: {"f_score": float(rng.uniform(20, 90)), "sector": "Energy",
                "rating": str(rng.choice(["Undervalued", "Fair", "Overvalued"]))} for n in names}
    (tmp_path / "data").mkdir()
    (tmp_path / "data/market_data.json").write_text(json.dumps({"signals": sig}))
    (tmp_path / "data/fundamental_data.json").write_text(json.dumps({"fundamentals": fund}))
    r = subprocess.run([sys.executable, str(ROOT / "scan" / "scan_step1_4.py")], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads((tmp_path / "scan_step1_4_output.json").read_text())
    score = {c["ticker"]: c["composite"] for c in out["confirmed"] if c["composite"] is not None}
    mine = rc.pool(sig, fund, score)
    assert set(mine) == set(out["quality_pool"])
    assert sum(v == "MEDIUM_TOP20" for v in mine.values()) == rc.MEDIUM_POOL_SIZE


def test_a_second_run_replaces_the_day(tmp_path):
    db = tmp_path / "r.db"
    rows = [{"snap_date": "2026-12-18", "ticker": "AAA", "points": -5.0}]
    rc.save(rows, "2026-12-18", db)
    rc.save(rows, "2026-12-18", db)
    rc.save([{"snap_date": "2026-12-21", "ticker": "AAA", "points": 5.0}], "2026-12-21", db)
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM rank_compare").fetchone()[0] == 2


def test_side_by_side_shows_both_orders_and_who_moves():
    scored = [{"ticker": "TEC", "sector": "Technology", "score": 74.0}, {"ticker": "HLT", "sector": "Healthcare", "score": 71.0}]
    rows = rc.both_rankings(scored, "OFF")
    for r in rows:
        r.update(pool_classic="HIGH" if r["ticker"] == "TEC" else None, pool_vector="HIGH" if r["ticker"] == "HLT" else None)
    text = rc.side_by_side({"date": "2026-12-18", "state": "OFF", "micro": 0.62, "entered": ["HLT"], "left": ["TEC"], "rows": rows})
    first, second = [x for x in text.splitlines() if x.lstrip()[:2] in ("1*", "2 ")]
    assert first.index("TEC") < first.index("HLT") and second.index("HLT") < second.index("TEC")
    assert "HLT (2 -> 1)" in text and "TEC (1 -> 2)" in text and "\033" not in text
