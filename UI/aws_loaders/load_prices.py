#!/usr/bin/env python3
"""
UI/aws_loaders/load_prices.py - upload the open trades and their prices.

Uploads one file, build/dashboard/api/data.json, which carries every position with its entry
price, last price, P&L, return against the S&P, stop, target - and the report_files map the
page uses to find each report. That one file is everything the dashboard's Trades tab shows.

It does NOT rebuild. Run publishing/publish_dashboard.py first, or use load_site.py --build.

Usage (from the repo root):
    python UI/aws_loaders/load_prices.py
    python UI/aws_loaders/load_prices.py --dry-run
"""

import argparse
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from aws_common import BUILD, CACHE_CONTROL, load_config, main, require_build, require_cli  # noqa: E402

KEY = "api/data.json"


def load(dry_run=False):
    require_cli()
    require_build(KEY)
    cfg = load_config()
    src = BUILD / KEY
    print(f"Uploading {src.stat().st_size / 1024:.0f} KB to s3://{cfg['bucket']}/{KEY}")
    # cp, not sync: a single file, and it changes every night anyway.
    return run_cp(cfg, src, KEY, dry_run)


def run_cp(cfg, src, key, dry_run):
    from aws_common import run_aws
    return run_aws(["s3", "cp", str(src), f"s3://{cfg['bucket']}/{key}",
                    "--cache-control", CACHE_CONTROL,
                    "--content-type", "application/json"], cfg, dry_run)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="show what would be uploaded")
    a = ap.parse_args()
    sys.exit(main(lambda: load(a.dry_run)))
