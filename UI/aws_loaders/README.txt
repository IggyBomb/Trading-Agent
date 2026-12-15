AWS_LOADERS -- uploading the dashboard to S3
==============================================
Created 2026-12-11.


WHAT THIS IS
------------
The dashboard on AWS is a set of flat files in an S3 bucket, served by CloudFront. Nothing
runs on AWS to produce a page. Two steps put it there:

  1. publishing/publish_dashboard.py   BUILDS  build/dashboard/ on this machine
  2. UI/aws_loaders/                      UPLOADS build/dashboard/ to the bucket

These scripts are step 2. They never build and never touch the database -- they only copy
what is already in build/dashboard/. The whole design is in docs/AWS_HOSTING.md.

They drive the AWS CLI rather than boto3, so there is nothing to pip install. `aws s3 sync`
already gives incremental upload, content types and removal of stale files.


THE SCRIPTS
-----------
  load_site.py       everything: index.html, prices and reports. This is the one the
                     nightly task runs. --build rebuilds first.
  load_prices.py     api/data.json only -- every position with entry, last price, P&L,
                     return vs the S&P, stop and target.
  load_reports.py    api/report/ only -- the newest report of each OPEN position.

Run them from the repo root:

    python UI/aws_loaders/load_site.py --build      # the usual one: rebuild, then upload
    python UI/aws_loaders/load_site.py --dry-run    # show what would change, change nothing
    python UI/aws_loaders/load_prices.py            # just the numbers
    python UI/aws_loaders/load_reports.py           # just the reports


CONFIGURATION
-------------
Create secrets/aws.json (that folder is gitignored, and this repo is public):

    {
      "bucket":  "trading-agent-ui-test-f929a9",
      "profile": "trading-ui",
      "region":  "eu-north-1"
    }

Environment variables win over the file: TRADING_UI_BUCKET, AWS_PROFILE, AWS_DEFAULT_REGION.

The profile needs an IAM user whose policy allows only s3:PutObject, s3:DeleteObject and
s3:ListBucket on that one bucket -- not your admin keys. The policy is in
docs/AWS_HOSTING.md. If those keys ever leak, the damage is one bucket of data that was
published anyway.

ListBucket is in the list because `aws s3 sync --delete` has to enumerate the bucket to
know what to remove.


WHY --delete
------------
Every loader that syncs a folder passes --delete, so the bucket matches the build exactly.
That is what makes the published reports follow the open book: close a position and its
report is gone from the bucket on the next run, instead of sitting there unreachable.


WHAT HAPPENS EVERY NIGHT
------------------------
The 22:45 task (\Trading\scan_daily_update, action 3 = scan_shadow_breakout.py) refreshes the
data: portfolio_human sync (prices), the running tests, then pipeline/sector_rotation.py (full-
session rotation). It no longer builds or uploads.

The 23:00 task (\Trading\picks_report) writes the day's picks reports (action 1), then runs
`UI/aws_loaders/load_site.py --build` (action 2, since 2026-12-14): publish_dashboard.py builds
build/dashboard/, load_site.py uploads it and invalidates CloudFront. Log:
logs/load_site_after_picks.log. Until 2026-12-14 the build and upload were steps 7-8 at 22:45,
before the reports existed, so the website showed the previous day's reports.

Task Scheduler runs action 2 even if action 1 fails, so the prices still go online on a night
the reports break. The full description and a diagram are in documentation/.

CACHING
-------
Everything is uploaded with Cache-Control: public, max-age=60. CloudFront therefore serves a
new upload within a minute, and we never need an invalidation (only 1,000 invalidation paths
a month are free, and a nightly rebuild would burn through them).

refresh_live.py - moved to UI/refresh_price/
--------------------------------------------
The 15-minute intraday refresh lives in its own folder, UI/refresh_price/, with its task
registration and a description of the process. It uses load_prices.py from this folder.
