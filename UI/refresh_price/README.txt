UI/refresh_price - live prices on the dashboard, every 15 minutes
===================================================================
Added 2026-12-13; every 15 minutes at first, hourly on 2026-12-14, every 15 minutes again
since 2026-12-15.

During the trading day your laptop re-prices the OPEN trades of portfolio_human with yfinance
and uploads the result to AWS, so the dashboard is at most about 15 minutes behind instead of a
whole day. At night, the 22:45 sync writes the final close-of-day prices and the 23:00 task
(after the picks reports) does the full upload with an invalidation.


WHAT IS IN THIS FOLDER
----------------------
  refresh_live.py      the script the scheduled task runs (window check, then the 3 steps)
  register_task.ps1    creates the task \Trading\refresh_live (run once, admin PowerShell)
  README.txt           this file

It also USES three files that stay where they are, because the nightly run needs them too:
  portfolio_human\portfolio_human.py   refresh_prices(only_open=True)   step 1
  publishing\publish_dashboard.py      builds build\dashboard\           step 2
  UI\aws_loaders\load_prices.py        uploads api\data.json             step 3


THE PROCESS, ONE RUN  (~10 seconds)
-----------------------------------

   Task Scheduler, every 15 minutes
   \Trading\refresh_live
            |
            v
   +--------------------------------+
   | refresh_live.py: may I run?    |   no: weekend, before 08:00, after 21:30,
   |  Mon-Fri, 08:00-21:30,         |------> or 16:00-16:30 (the pipeline is using
   |  not 16:00-16:30               |        Yahoo). Logs "skipped: ..." and stops.
   +--------------------------------+
            | yes
            v
   +--------------------------------+         +-------------------------+
   | 1. RE-PRICE                    |  ask    |                         |
   |  portfolio_human.py            |-------->|  Yahoo Finance          |
   |  refresh_prices(only_open)     |<--------|  (yfinance, daily bars) |
   |                                | today's |                         |
   |  OPEN rows only: closed rows   | bar so  +-------------------------+
   |  are fixed at their exit       | far
   +--------------------------------+
            |                     \
            |                      `-> nothing came back (rate limit, no network):
            |                          upload NOTHING, the site keeps the last good prices
            |  writes last_price, pct, vs S&P
            v
   +--------------------------------+
   |   data\scan_tracking.db        |   the laptop's database: always the source of truth
   |   table portfolio_human        |
   +--------------------------------+
            |
            v
   +--------------------------------+
   | 2. BUILD                       |   same build as the nightly run; data.json also gets
   |  publish_dashboard.py          |   "intraday": true and the time it was built
   |  -> build\dashboard\           |
   +--------------------------------+
            |
            v
   +--------------------------------+          +----------------------------------+
   | 3. UPLOAD                      |  HTTPS   |  AWS                             |
   |  load_prices.py                |--------->|  S3 bucket: api/data.json        |
   |  api\data.json only, ~50 KB    |          |  CloudFront (60 s cache)         |
   |  no CloudFront invalidation    |          |  sign-in gate -> you, Andrea     |
   +--------------------------------+          +----------------------------------+
                                                            |
                                                            v
                                     dashboard: "Prices as of 14 Dec 15:30 -
                                                 refreshed every 15 min, delayed"


THE DAY  (Irish time = CET minus 1 hour, Mon-Fri)
-------------------------------------------------

  one refresh at each  o  (drawn hourly; the task actually runs every 15 minutes,
  08:30-21:30, 53 a day, 16:00 and 16:15 skip themselves)

  08:00     10:00     12:00     14:00     16:00     18:00     20:00    22:00 22:45 23:00
    |---------|---------|---------|---------|---------|---------|---------|.....|
       o    o    o    o    o    o    o    o    o    o    o    o    o    o      SYNC  UPLOAD
     08:30                                    16:30                    21:30   final reports,
    |                            |    |    |     |                  |          close full upload,
  Europe opens            US opens  pipeline  Europe closes   US closes        prices invalidation
  (09:00 CET)            14:30     16:00-16:25 (17:30 CET)   21:00 (16:00 NY)
                                   16:45 scan

  From 21:30 to about 23:05 the page shows the 21:30 prices (the US close is already in them);
  the 22:45 sync stores the final close in the database, and the 23:00 upload (after the picks
  reports, since 2026-12-14) puts it online, so the label goes back to "close".
  The 21:30 run needs the task's repetition to last 13h10m: with exactly 13 hours it never
  fired (14 Dec 2026). Re-run register_task.ps1 after changing it. The 16:30 run is
  the first after the 16:00 pipeline, so the two never download from Yahoo at the same time.
  The laptop clock decides the times, so they follow Irish summer time; for the two or three
  weeks a year when the US changes its clocks on a different date, the US close moves to
  20:00 here, still before the last run.


WHAT THE DASHBOARD LABEL SAYS
-----------------------------
  during the day     Prices as of 14 Dec 15:30 - refreshed every 15 min, delayed
  after the close    Prices as of 14 Dec close
  The time is shown in each viewer's own time zone (Andrea in Italy sees 16:30).
  If the laptop is off, the label keeps the time of the last refresh, so stale prices are
  visible as stale.


WHAT IT DOES NOT DO
-------------------
  - It is not live: up to 15 minutes behind, plus Yahoo's own delay on some
    exchanges (often ~15 min for European ones).
  - It only runs while the laptop is on. A sleeping laptop is not woken up.
  - It does not add new BUYs, close anything, or touch closed trades.
  - It does not invalidate CloudFront: with the 60-second cache it would gain at most a
    minute.
  - It does not change the data-licence position: the prices still come from Yahoo.


RUN IT BY HAND  (from C:\Users\marti\trading_agent)
-------------------------------------------------
  python UI\refresh_price\refresh_live.py --force --dry-run    re-price + build, upload nothing
  python UI\refresh_price\refresh_live.py --force              the real thing, any time
  python UI\refresh_price\refresh_live.py                      what the task runs (obeys the window)


SET IT UP  (once)
-----------------
  From an ADMIN PowerShell:
    powershell -ExecutionPolicy Bypass -File UI\refresh_price\register_task.ps1
  Check it:  Task Scheduler -> Task Scheduler Library -> Trading -> refresh_live
  Remove it: Unregister-ScheduledTask -TaskPath "\Trading\" -TaskName refresh_live


WHEN SOMETHING LOOKS WRONG
--------------------------
  Log: logs\refresh_live_cron.log  (one block per run, a "skipped" line outside the window)

  "skipped: ..." all day          the clock or the window; or it really is a weekend/holiday
  "no open row re-priced"         Yahoo returned nothing: rate limit or no network. Clears up
                                  by itself; the site keeps the last good prices meanwhile.
  "publish_dashboard.py failed"   the build broke: the log has the end of its error
  "The AWS CLI reported a failure" credentials or the IAM permissions of trading-ui-updater
  label says "close" in the day  the page is an old index.html: run
                                  python UI\aws_loaders\load_site.py --build
  nothing in the log at all       the task is not registered, or the laptop was asleep


EXIT TRADE (since 2026-12-15)
-----------------------------
  Step 0 of this run is UI\exit_trade\apply_exits.py: the trades that an editor asked to close
  on the dashboard are closed first (at the price of the exact minute of the click), so the
  re-pricing, the build and the upload that follow already show them as closed. If AWS cannot
  be reached or refuses the keys, the log gets a "exits not processed" warning and the price
  refresh carries on. A run that closed something uploads even if no open row was re-priced.
  Description: UI\exit_trade\README.txt
