#!/usr/bin/env python3
"""
UI/aws_loaders/load_reports.py - upload the daily reports of the open positions.

Uploads build/dashboard/api/report/, which publish_dashboard.py fills with the newest report
of each OPEN position and nothing else - one file per open ticker.

It syncs with --delete, so the bucket ends up holding exactly today's set: when you close a
position its report disappears from the next upload, and a superseded report is replaced.
That is what keeps the published reports tracking the open book instead of piling up.

It does NOT rebuild. Run publishing/publish_dashboard.py first, or use load_site.py --build.

Usage (from the repo root):
    python UI/aws_loaders/load_reports.py
    python UI/aws_loaders/load_reports.py --dry-run
"""

import argparse
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from aws_common import (BUILD, CACHE_CONTROL, load_config, main,  # noqa: E402
                        require_build, require_cli, run_aws)

PREFIX = "api/report"


def load(dry_run=False):
    require_cli()
    require_build(PREFIX)
    cfg = load_config()
    src = BUILD / PREFIX
    files = sorted(p.name for p in src.glob("*.json"))
    print(f"Uploading {len(files)} report(s) to s3://{cfg['bucket']}/{PREFIX}/")
    for f in files:
        print(f"    {f}")
    if not files:
        print("  (none - no open position has a report with a spec)")
    # --delete removes whatever is in the bucket but not in today's build.
    return run_aws(["s3", "sync", str(src), f"s3://{cfg['bucket']}/{PREFIX}/",
                    "--delete",
                    "--cache-control", CACHE_CONTROL,
                    "--content-type", "application/json"], cfg, dry_run)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="show what would be uploaded")
    a = ap.parse_args()
    sys.exit(main(lambda: load(a.dry_run)))
