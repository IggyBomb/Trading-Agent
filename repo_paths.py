"""
repo_paths.py - puts the repo's code folders on the import path (added 2026-12-06).

On 2026-12-06 the scripts that used to sit in the repo root were grouped into folders, the
way data/quant/ is organised (read README.md for the map):

    pipeline/   the 16:00 data scripts (fetch_data, fundamental_agent, ..., watchlist_ranker)
    scan/       the scan's own scripts (scan_step1_4, scan_logger, scan_daily_update, ...)
    monitors/   position / watchlist / price monitors, risk dashboard, correlation check
    trades/     trade log, backtest, Test_PTF portfolio
    tools/      small standalone helpers

They still import each other by bare name (`from watchlist_ranker import ...`,
`from config import ...`). For that to keep working, every script in those folders starts with

    import sys
    from pathlib import Path
    if str(Path(__file__).resolve().parents[1]) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # repo root
    import repo_paths  # noqa: E402,F401

and scripts in other folders (ab_tests, universe_log, research, UI/dashboard, tests) import this
module after putting the repo root on the path. The folders go right after the root, before
the installed packages, as the root itself was before the move.

Run every script from the repo root, as before (the data paths are ./data/...):
    python pipeline/fetch_data.py
New code folder: add it to CODE_DIRS.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CODE_DIRS = ["pipeline", "scan", "monitors", "trades", "tools"]

_missing = [str(ROOT / d) for d in CODE_DIRS if str(ROOT / d) not in sys.path]
_at = sys.path.index(str(ROOT)) + 1 if str(ROOT) in sys.path else 0
sys.path[_at:_at] = _missing
