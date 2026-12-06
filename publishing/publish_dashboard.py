#!/usr/bin/env python3
"""
publishing/publish_dashboard.py - build the static copy of the dashboard for S3 + CloudFront.

The hosted dashboard is read only, so nothing has to run on AWS to serve a page: this script
renders the replies UI/dashboard/server.py would give and writes them as flat files. See
docs/AWS_HOSTING.md for the whole design.

What it writes (into build/dashboard/ by default):

    index.html              the dashboard, with window.__STATIC__ injected
    api/data.json           {"portfolio": [...], "report_files": {...}}
    api/report/<name>.json  one per picks-report spec the portfolio links to
    api/perf.json           only with --with-perf (the page does not read it yet)

It writes a STAGING DIRECTORY and never syncs the repo, because .env, secrets/ and
RISK.local.md sit next to the data and must not be reachable by an allowlist mistake.

Only what the page actually reads is published. The current index.html uses D.error and
D.portfolio and nothing else, so the scans, certificates, institutional scores and market
context that /api/data also carries are left out: ~20 KB instead of ~600 KB, and none of it
leaves the laptop. If a tab is ever added that needs one of them, add the key in
build_data() below and it will be published too.

Usage (from the repo root):
    python publishing/publish_dashboard.py
    python publishing/publish_dashboard.py --out build/dashboard --with-perf

Then check it locally before it ever reaches AWS:
    cd build/dashboard && python -m http.server 8111
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "UI" / "dashboard"))  # server.py is not importable by package path

# server.py chdir()s to the repo root and puts pipeline/, scan/, trades/ etc. on the path.
# Importing it is the point: these are the same functions the local dashboard serves.
from server import portfolio_payload, report_index  # noqa: E402

INDEX_SRC = ROOT / "UI" / "dashboard" / "index.html"


def slug(path: str) -> str:
    """A flat filename for a report spec: readable, and unique even if two day folders hold a
    report with the same basename. The page never computes this - it reads report_files."""
    stem = Path(path).stem
    return f"{stem}-{hashlib.sha1(path.encode()).hexdigest()[:8]}"


def build_reports(out: Path, rows) -> dict:
    """Write one JSON per report spec the portfolio links to. Returns {pdf path: served path}."""
    wanted = {x["path"] for r in rows for x in (r.get("reports") or []) if x.get("spec")}
    index = {x["path"]: x for x in report_index()}
    (out / "api" / "report").mkdir(parents=True, exist_ok=True)
    files, missing = {}, []
    for path in sorted(wanted):
        hit = index.get(path)
        if not hit:
            missing.append(path)
            continue
        src = ROOT / Path(path).parent / f"{hit['base']}_spec.json"
        try:
            spec = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            missing.append(f"{path} ({e})")
            continue
        name = f"api/report/{slug(path)}.json"
        (out / name).write_text(json.dumps(spec, default=str), encoding="utf-8")
        files[path] = name
    for m in missing:
        print(f"  ! skipped (no readable spec): {m}")
    return files


def build_data(out: Path) -> int:
    rows = portfolio_payload()
    payload = {
        "portfolio": rows,
        "report_files": build_reports(out, rows),
        "served": datetime.now().isoformat(timespec="seconds"),
        # Add here if a tab starts reading it: "scan", "scan_history", "old", "certs",
        # "institutional", "market". See the module docstring.
    }
    (out / "api" / "data.json").write_text(json.dumps(payload, default=str), encoding="utf-8")
    return len(rows)


def build_perf(out: Path) -> None:
    """Optional: the page defines loadPerf() but never calls it and has no chart elements yet.
    This fetches from Yahoo and takes about a minute, so it is off by default."""
    from server import portfolio_perf
    (out / "api" / "perf.json").write_text(
        json.dumps(portfolio_perf(force=True), default=str), encoding="utf-8")


def build_index(out: Path) -> None:
    """The same index.html, with the static flag set before the page script runs."""
    html = INDEX_SRC.read_text(encoding="utf-8")
    flag = "<script>window.__STATIC__ = true;</script>\n</head>"
    if "</head>" not in html:
        raise SystemExit("index.html has no </head>: cannot inject the static flag")
    (out / "index.html").write_text(html.replace("</head>", flag, 1), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="build/dashboard", help="staging directory (default: %(default)s)")
    ap.add_argument("--with-perf", action="store_true", help="also publish api/perf.json (slow)")
    a = ap.parse_args(argv)

    out = (ROOT / a.out).resolve()
    if out == ROOT or ROOT not in out.parents:
        raise SystemExit(f"refusing to build into {out}: pick a directory inside the repo")
    if out.exists():
        shutil.rmtree(out)          # a stale file must never be published
    (out / "api").mkdir(parents=True)

    n = build_data(out)
    if a.with_perf:
        build_perf(out)
    build_index(out)

    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    count = sum(1 for f in out.rglob("*") if f.is_file())
    rel = out.relative_to(ROOT).as_posix()
    print(f"\n{count} files, {size / 1024:.0f} KB in {rel}/   ({n} portfolio rows)")
    print(f"\nCheck it before AWS:\n    cd {rel} && python -m http.server 8111")
    print("")
    print("Then, once the bucket exists:")
    print(f'    aws s3 sync {rel}/ s3://<bucket>/ --delete --cache-control "public,max-age=60"')


if __name__ == "__main__":
    main()
