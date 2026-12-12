# conftest.py — pytest loads this automatically before any test in this folder.
# Its job: put the repo root on the import path so tests can
# `import fetch_data` even though they live one level down in tests/,
# and the Test 3 folder so the A/B test module imports by name.
#
# Since 2026-12-08 tests/ also holds the trading-rule tests ("running tests/", "closed tests/",
# read tests/README.txt). Those are scripts, not unit tests: pytest must not collect them
# (stock_vs_etf_test.py matches pytest's *_test.py pattern), hence collect_ignore.
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(HERE, "running tests", "early entry on wait"))
sys.path.insert(0, os.path.join(ROOT, "portfolio_human"))
import repo_paths  # noqa: E402,F401  (adds pipeline/, scan/, monitors/, trades/, tools/ - 2026-12-06)

collect_ignore = ["running tests", "closed tests"]
