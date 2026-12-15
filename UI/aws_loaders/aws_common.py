#!/usr/bin/env python3
"""
UI/aws_loaders/aws_common.py - shared pieces for the upload scripts in this folder.

The loaders do not talk to AWS directly. They drive the AWS CLI, which is already installed
and which gives us incremental upload, content-type detection and stale-file deletion for
free. Nothing here needs boto3.

Read UI/aws_loaders/README.txt first. The whole hosting design is in docs/AWS_HOSTING.md.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# This file lives in UI/aws_loaders/, so the repo root is two folders up. If the folder
# moves again, this is the line to change: everything below is relative to it.
ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "dashboard"      # what publishing/publish_dashboard.py writes
CONFIG = ROOT / "secrets" / "aws.json"    # not in git; see README.txt for the shape

# The dashboard is rebuilt nightly, so nothing may be cached for long. 60 seconds means a
# re-upload is visible almost at once without ever needing a CloudFront invalidation
# (only 1,000 invalidation paths a month are free).
CACHE_CONTROL = "public, max-age=60"


class LoaderError(Exception):
    """Something the user needs to fix: a missing build, missing config, missing CLI."""


def load_config():
    """Bucket and profile, from secrets/aws.json, with environment variables winning.

    secrets/ is gitignored, which matters because this repo is public.
    """
    cfg = {}
    if CONFIG.is_file():
        try:
            cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        except ValueError as e:
            raise LoaderError(f"{CONFIG} is not valid JSON: {e}")
    cfg["bucket"] = os.environ.get("TRADING_UI_BUCKET") or cfg.get("bucket") or ""
    cfg["profile"] = os.environ.get("AWS_PROFILE") or cfg.get("profile") or ""
    cfg["region"] = os.environ.get("AWS_DEFAULT_REGION") or cfg.get("region") or ""
    if not cfg["bucket"]:
        raise LoaderError(
            "no bucket configured.\n"
            f"  Create {CONFIG} with:\n"
            '      {"bucket": "trading-agent-ui-test-f929a9",\n'
            '       "profile": "trading-ui",\n'
            '       "region": "eu-north-1"}\n'
            "  or set TRADING_UI_BUCKET in the environment.")
    return cfg


def require_cli():
    if not shutil.which("aws"):
        raise LoaderError("the AWS CLI is not on PATH. Install it, then run `aws configure`.")


def require_build(*needed):
    """Fail before uploading if publish_dashboard.py has not run, or produced nothing."""
    if not BUILD.is_dir():
        raise LoaderError(
            f"{BUILD} does not exist.\n"
            "  Run:  python publishing/publish_dashboard.py")
    for rel in needed:
        p = BUILD / rel
        if not p.exists():
            raise LoaderError(
                f"{p} is missing - the build looks incomplete.\n"
                "  Run:  python publishing/publish_dashboard.py")


def _printable(cmd):
    """The command as you would have to type it: arguments holding a space get quoted, so a
    value like `public, max-age=60` is not mistaken for two arguments when copied."""
    return " ".join('"' + c + '"' if " " in c else c for c in cmd)


def run_aws(args, cfg, dry_run=False, quiet=False):
    """Run one `aws` command. Returns its exit code; never raises on a non-zero exit."""
    cmd = ["aws"] + list(args)
    if cfg.get("profile"):
        cmd += ["--profile", cfg["profile"]]
    if cfg.get("region"):
        cmd += ["--region", cfg["region"]]
    if dry_run:
        cmd.append("--dryrun")
    if not quiet:
        print("  $ " + _printable(cmd))
    # An AWS_PROFILE that is set but empty makes the CLI look for a profile named "" and fail
    # with "The config profile () could not be found". Drop it rather than pass it on.
    env = None
    if os.environ.get("AWS_PROFILE", "x") == "":
        env = {k: v for k, v in os.environ.items() if k != "AWS_PROFILE"}
    return subprocess.run(cmd, env=env).returncode


def invalidate(cfg, paths=("/*",)):
    """Clear CloudFront's edge caches so an upload is visible at once instead of in a minute.

    Two caches sit in front of a visitor, and this only empties one of them. CloudFront
    holds a copy at the edge; the browser holds its own. Cache-Control says 60 seconds, so
    without this a change takes up to a minute to appear, and the browser can hold its copy
    for up to a minute more on top. Invalidating makes the edge fetch again immediately; a
    reload (or waiting out the minute) deals with the browser.

    An invalidation is not worth failing the upload over: the files are already in the
    bucket and would appear on their own. So this warns and lets the caller carry on.
    AWS gives 1000 invalidation paths a month free, and "/*" counts as one, so the nightly
    run uses about 30 of them.
    """
    dist = (cfg.get("cloudfront") or {}).get("distribution_id")
    if not dist:
        print("  ! no cloudfront.distribution_id in secrets/aws.json: not invalidating.")
        print("    The upload still lands; it just takes up to a minute to show.")
        return 0
    print(f"Invalidating the CloudFront cache of {dist}")
    rc = run_aws(["cloudfront", "create-invalidation",
                  "--distribution-id", dist,
                  "--paths", *paths,
                  "--query", "Invalidation.{id:Id,status:Status}",
                  # explicit, so a profile saved with `output = JSON` (the CLI only accepts
                  # lowercase) cannot break it: sync prints no formatted output, this does
                  "--output", "json"], cfg)
    if rc:
        print("  ! the invalidation failed. The upload itself was fine; the new files will")
        print("    appear once the 60 second cache expires. If this keeps happening, the")
        print("    IAM user needs cloudfront:CreateInvalidation on the distribution.")
    return rc


def main(fn):
    """Run a loader's body, turning the expected failures into a readable message."""
    try:
        rc = fn()
    except LoaderError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if rc:
        print("\nThe AWS CLI reported a failure. The usual causes:\n"
              "  - no credentials: run `aws configure --profile <name>`\n"
              "  - AccessDenied: the IAM user lacks s3:PutObject/DeleteObject/ListBucket\n"
              "    on this bucket (see docs/AWS_HOSTING.md)", file=sys.stderr)
    return rc
