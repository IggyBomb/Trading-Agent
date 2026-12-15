#!/usr/bin/env python3
"""
UI/aws_loaders/load_site.py - upload the whole dashboard: page, prices and reports.

This is the one the nightly task runs. It syncs all of build/dashboard to the bucket root
with --delete, so the bucket ends up matching the build exactly: index.html, api/data.json
and today's reports, and nothing left over from previous days.

load_prices.py and load_reports.py do the two halves on their own, for when you only changed
one of them and do not want to touch the rest.

Usage (from the repo root):
    python UI/aws_loaders/load_site.py              # upload what is already built
    python UI/aws_loaders/load_site.py --build      # rebuild first, then upload
    python UI/aws_loaders/load_site.py --dry-run    # show what would change
    python UI/aws_loaders/load_site.py --no-invalidate   # upload, leave the edge cache alone

After a successful upload it invalidates the CloudFront cache, so the new files are live at
once rather than when the 60 second cache expires. Read invalidate() in aws_common.py: the
browser keeps its own copy, which an invalidation cannot reach.
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aws_common import (BUILD, CACHE_CONTROL, ROOT, LoaderError, invalidate,  # noqa: E402
                        load_config, main, require_build, require_cli, run_aws)


def rebuild():
    """Run the publish step, so the upload cannot ship yesterday's numbers. With --with-perf
    since 2026-12-15: the Trades tab's performance chart reads api/perf.json (about a minute of
    Yahoo downloads). The 15-minute price refresh uploads only api/data.json, so the chart
    keeps the 23:00 version until the next night."""
    script = ROOT / "publishing" / "publish_dashboard.py"
    print(f"Rebuilding: {script.relative_to(ROOT).as_posix()}")
    if subprocess.run([sys.executable, str(script), "--with-perf"], cwd=str(ROOT)).returncode:
        raise LoaderError("the publish step failed; nothing was uploaded")
    print()


def load(build=False, dry_run=False, no_invalidate=False):
    require_cli()
    if build:
        rebuild()
    require_build("index.html", "api/data.json")
    cfg = load_config()
    n = sum(1 for p in BUILD.rglob("*") if p.is_file())
    size = sum(p.stat().st_size for p in BUILD.rglob("*") if p.is_file())
    print(f"Uploading {n} files, {size / 1024:.0f} KB to s3://{cfg['bucket']}/")
    # --delete keeps the bucket identical to the build: a report for a position you closed
    # today is removed rather than left behind where nothing links to it.
    rc = run_aws(["s3", "sync", str(BUILD), f"s3://{cfg['bucket']}/",
                  "--delete",
                  "--cache-control", CACHE_CONTROL], cfg, dry_run)

    # Only after a clean upload: invalidating when the sync failed would just advertise the
    # old files again. A dry run changes nothing, so there is nothing to invalidate.
    if rc == 0 and not dry_run and not no_invalidate:
        print()
        invalidate(cfg)      # deliberately not part of rc: see invalidate()
    return rc


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build", action="store_true", help="run publish_dashboard.py first")
    ap.add_argument("--dry-run", action="store_true", help="show what would change")
    ap.add_argument("--no-invalidate", action="store_true",
                    help="skip the CloudFront invalidation after uploading")
    a = ap.parse_args()
    sys.exit(main(lambda: load(a.build, a.dry_run, a.no_invalidate)))
