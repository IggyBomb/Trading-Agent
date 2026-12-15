# How the dashboard gets to AWS

Written 2026-12-13. The diagram is [`ui_upload_process.svg`](ui_upload_process.svg). It opens in any
browser or in VS Code. The full hosting design is in [`docs/AWS_HOSTING.md`](../../../../docs/AWS_HOSTING.md).

![UI upload process](ui_upload_process.svg)

## In one paragraph

The hosted dashboard is a set of **flat files** in an S3 bucket, served by CloudFront. Nothing runs
on AWS to make a page. Every weekday night the laptop does three things:
1. **Refreshes** the data.
2. **Builds** the site into `build/dashboard/` (`publishing/publish_dashboard.py`).
3. **Uploads** that folder to the bucket (`UI/aws_loaders/load_site.py`).

CloudFront serves the files only to someone who has signed in with Google, which a small Lambda
(`UI/aws_auth/index.mjs`) handles once per session.

## The nightly run, step by step

Two scheduled tasks run every weekday (Monday to Friday). The website is built and uploaded only
**once**, at the end, after everything it shows exists.

**22:45 · `\Trading\scan_daily_update`** (data). Its third action is `scan_shadow_breakout.py`, a
launcher that runs these steps in order. If a step fails, the launcher logs it and carries on.
Log: `logs/scan_shadow_breakout_cron.log`.

| # | Script | What it does for the dashboard |
|---|---|---|
| 1 | `portfolio_human/portfolio_human.py sync` | Adds the day's new BUYs and stores the latest prices and returns in `data/scan_tracking.db` (table `portfolio_human`). |
| 2–5 | `universe_log.py`, the running tests | Not used by the dashboard; they share the launcher. |
| 6 | `pipeline/sector_rotation.py` | Re-runs sector rotation on full-day data, replacing the partial 16:00 run (feeds the Market regime tab). |

**23:00 · `\Trading\picks_report`** (reports, then the website). Two actions, one after the other:

| # | Action | What it does |
|---|---|---|
| 7 | `claude -p "/picks_report"` | Writes the day's report for every open position into `data/picks daily report/<date>/`. Log: `logs/picks_report.log`. |
| 8 | `UI/aws_loaders/load_site.py --build` | **BUILD** with `publishing/publish_dashboard.py` (writes `build/dashboard/`, see below), then **UPLOAD**: `aws s3 sync build/dashboard s3://<bucket>/ --delete`, then a CloudFront invalidation of `/*`. Log: `logs/load_site_after_picks.log`. |

Why it's set up this way:
- **Until 14 Dec 2026, the upload ran at 22:45.** The reports are only written at 23:00–23:04, so the website always showed the previous day's reports, and new trades had none.
- **Action 8 runs even if action 7 fails.** Task Scheduler runs a task's actions in order regardless of exit codes. If the report step breaks (for example an expired Claude login), the prices and tabs still go online, and the reports stay at the last day that has them.
- **Order matters.** The build comes after the price refresh, the rotation re-run and the reports, so it uses the night's numbers; the upload comes after the build, so it never sends the previous night's files.

## What the build contains

`publish_dashboard.py` imports `UI/dashboard/server.py` and calls the same functions the local
dashboard serves, then saves their answers as files. So the hosted copy shows the same data as
http://localhost:8000.

| File in `build/dashboard/` | Comes from | Used by tab |
|---|---|---|
| `index.html` | `UI/dashboard/index.html`, with `window.__STATIC__` injected | all |
| `login.html`, `privacy.html` | `UI/dashboard/pages/` | sign-in |
| `api/data.json` | `portfolio_human` table, with EUR rates and report links added | Trades |
| `api/report/<TICKER>_trade_report_<date>-<hash>.json` | newest picks-report spec of each **open** position (`data/picks daily report/<date>/`) | Reports |
| `api/macro.json` | newest file in `data/daily_macro_report/` (only the latest; the static page can't ask for older dates) | Macro |
| `api/regime.json` | `data/macro_regime.json`, `sector_rotation.json`, `gold_regime.json`, `sentiment_data.json`, `bubble_watch.json`, `earnings_calendar.json` | Market regime |

The build always goes into a separate folder and never uploads the repo itself. `.env`, `secrets/`
and the raw data sit next to these files and must never reach the bucket.

## The upload

| Script | Uploads | When to use it |
|---|---|---|
| `load_site.py` | everything (`--delete`, so the bucket matches the build exactly) | nightly, and normally by hand |
| `load_prices.py` | only `api/data.json` | numbers changed, nothing else |
| `load_reports.py` | only `api/report/` (`--delete`) | reports changed, nothing else |

`--delete` keeps the bucket tidy: when you close a position, its report is removed from the bucket
on the next upload instead of being left behind with nothing linking to it.

All files go up with `Cache-Control: public, max-age=60`.

## Caching: why an upload can look "missing"

There are two caches between the bucket and your screen:

1. **CloudFront's copy at the edge.** `load_site.py` clears it after every successful upload (an
   invalidation of `/*`, which needs `cloudfront.distribution_id` in `secrets/aws.json` and the
   `cloudfront:CreateInvalidation` permission on the upload user). AWS gives 1,000 free invalidation
   paths a month, and `/*` counts as one, so the nightly run uses about 22 a month.
2. **Your browser's copy.** No invalidation reaches it. A hard reload (**Ctrl + F5**) does.

What happened on 12 Dec 2026: the new UI was in the bucket at 18:42, but the browser kept showing
Friday night's version until an invalidation of `/*` was created by hand in the CloudFront console.
CloudFront was holding its copy much longer than the 60 seconds the files ask for, so check the
distribution's cache policy: its minimum TTL should be 0, so that `max-age=60` is respected.

## Sign-in (why the bucket isn't public)

1. A visitor with no CloudFront cookies gets `login.html` ("Continue with Google").
2. Google sign-in goes through **Cognito**, which sends the browser to `/auth/callback?code=…`.
3. The Lambda in `UI/aws_auth/index.mjs` exchanges the code for tokens, checks them, records the
   visit in DynamoDB, sets the **CloudFront signed cookies** and redirects to the dashboard.
4. From then on CloudFront checks the cookies itself at the edge, so every page and JSON file is
   a plain cache hit with no code running.

The bucket is private: only this CloudFront distribution can read it (Origin Access Control).

## Running it by hand

From the repo root (`C:\Users\marti\trading_agent`):

```powershell
python UI/aws_loaders/load_site.py --build          # rebuild, upload, invalidate (the usual one)
python UI/aws_loaders/load_site.py --dry-run        # show what would change, change nothing
python UI/aws_loaders/load_site.py --no-invalidate  # upload but leave CloudFront's cache alone
python publishing/publish_dashboard.py           # build only, into build/dashboard/
python UI/aws_loaders/load_prices.py                # upload api/data.json only (no rebuild)
python UI/aws_loaders/load_reports.py               # upload api/report/ only (no rebuild)
```

To look at a build before it goes online:

```powershell
cd build\dashboard; python -m http.server 8111
```

Then open http://localhost:8111. Note that the local dashboard (`UI/dashboard/server.py`, port
8000) is a different thing: it reads the database live and is never uploaded.

## Configuration and permissions

`secrets/aws.json` (gitignored; this repo is public) holds the settings, and none of them are
credentials:

| Key | Used for |
|---|---|
| `bucket`, `profile`, `region` | the upload (`aws s3 sync`) |
| `cloudfront.distribution_id` | the invalidation after the upload |
| `cloudfront.distribution_domain`, `key_pair_id`, `private_key_file` | signed cookies (sign-in) |
| `cognito.*` | the sign-in button on `login.html` |

Environment variables override the file: `TRADING_UI_BUCKET`, `AWS_PROFILE`, `AWS_DEFAULT_REGION`.

The upload runs through the AWS CLI profile `trading-ui`, which is the IAM user `trading-ui-updater`.
That user should only be allowed `s3:PutObject`, `s3:DeleteObject` and `s3:ListBucket` on the one
bucket, plus `cloudfront:CreateInvalidation` on the one distribution. It can't list distributions
or read objects back, and that is intended.

## When something goes wrong

| Symptom | Likely cause | What to do |
|---|---|---|
| The site still shows yesterday's page | browser or CloudFront cache | Ctrl + F5; check the log for "the invalidation failed"; if needed, create an invalidation of `/*` in the CloudFront console |
| Log says "no cloudfront.distribution_id" | missing key in `secrets/aws.json` | add it; the upload itself still worked |
| Log says "the invalidation failed" | upload user lacks `cloudfront:CreateInvalidation` | add that permission in IAM; the files will show once the cache expires |
| "the AWS CLI is not on PATH" | CLI missing for the task's user | install the AWS CLI and run `aws configure --profile trading-ui` |
| "no bucket configured" | `secrets/aws.json` missing or broken | recreate it (see the table above) |
| Trades fine, Macro or Market regime old | the macro report or the 16:00 pipeline didn't run that day | the tabs show the newest files that exist; check `logs/` for the 16:00 and 16:45 runs |
| Sign-in loops back to `login.html` | Cognito or Lambda settings | see `UI/aws_auth/README.txt` |
