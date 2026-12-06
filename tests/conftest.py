# conftest.py — pytest loads this automatically before any test in this folder.
# Its only job: put the repo root on the import path so tests can
# `import fetch_data` even though they live one level down in tests/,
# and the ab_tests/ folder so the A/B test modules import by name.
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "ab_tests"))
sys.path.insert(0, os.path.join(ROOT, "portfolio_human"))
import repo_paths  # noqa: E402,F401  (adds pipeline/, scan/, monitors/, trades/, tools/ - 2026-12-06)
