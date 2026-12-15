PORTFOLIO_HUMAN -- the BUY portfolio that only YOU close
==========================================================
Created 2026-11-18.


WHAT IT IS
----------
A copy of every BUY / BUY -- REDUCED verdict of the daily scan, kept in the table
`portfolio_human` of data\scan_tracking.db.

The difference from the system's own tracker (table scan_tracking_bubble_watch):

  system tracker      closes each pick by its rules: stop, target or closing date.
  portfolio_human     NEVER closes anything by itself. A position stays OPEN until you
                      close it with the `close` command, at your date and your price.

So the two can be compared on the same picks: "my decisions" vs "the system's rules".

When the table was created (2026-11-18) all 14 BUYs since 2026-10-09 were copied, ALL OPEN,
even the 9 the system had already closed. Close those yourself when you decide (or with the
date and price at which you really sold them on Trade Republic).


HOW TO USE IT (from the repo folder C:\Users\marti\trading_agent)
------------------------------------------------------------------
  See the portfolio (refreshes prices first):
    python portfolio_human\portfolio_human.py show

  Close a position -- ticker or row id, your sell price, optional date and note:
    python portfolio_human\portfolio_human.py close DECK 81.20 --note "broke support"
    python portfolio_human\portfolio_human.py close DVN 44.10 --date 2026-10-30
    python portfolio_human\portfolio_human.py close UNH            (no price = that day's close)

  Use your real buy price instead of the scan's entry price:
    python portfolio_human\portfolio_human.py set-entry KDP 35.02 --date 2026-11-18

  Undo a close you made by mistake:
    python portfolio_human\portfolio_human.py reopen DECK

  Prices are in the stock's own currency: dollars for US tickers, euros for EU tickers,
  pence for .L tickers. `show` adds the EUR value next to dollar prices.
  If a ticker matches more than one row (bought again after you closed it), use the row id
  that `show` prints in the first column.


WHAT HAPPENS EVERY NIGHT
------------------------
  The 22:45 task (\Trading\scan_daily_update, action 3 = the old file scan_shadow_breakout.py,
  now a launcher) runs:
    python portfolio_human\portfolio_human.py sync

  sync does three things and nothing else:
    1. copies the day's new BUYs into the table as OPEN rows
       (a BUY of a ticker you already hold OPEN is stored as SKIPPED_ALREADY_OPEN -- never a
       second position);
    2. copies the system's own result for the same pick (system_outcome, system_pct), so you
       can compare;
    3. refreshes the last price, the return and the S&P 500 return of every position.
  It never closes, changes or deletes a position.
  Log: logs\portfolio_human.log (and logs\scan_shadow_breakout_cron.log for the nightly run).


HOW THE PRICES GET UPDATED  (added 2026-12-15)
--------------------------
  Three things write prices into this table; all three call the same refresh_prices() and
  mark(), so the numbers are always computed the same way.

    WHO                          WHEN                         WHICH ROWS        THEN
    ---------------------------  ---------------------------  ----------------  ---------------------
    intraday refresh             Mon-Fri 08:30-21:30, 15 min  OPEN only         uploads data.json
      UI\refresh_price\           (task \Trading\refresh_live) (today's bar,     to AWS at once
      refresh_live.py                                          still forming)
    nightly sync                 Mon-Fri 22:45                OPEN + CLOSED     23:00 task uploads
      portfolio_human.py sync     (task scan_daily_update)     (final close)     the whole website
    you, by hand                 any time                     OPEN + CLOSED     nothing uploaded
      portfolio_human.py show                                                   (local dashboard
                                                                                 reloads from the DB)

  One price update, step by step:

     +------------------------------+
     | refresh_prices(conn)         |   reads the rows from the table portfolio_human
     |  rows = OPEN (+ CLOSED)      |   (data\scan_tracking.db)
     +------------------------------+
                  |
                  |  every ticker + ^GSPC, from 7 days before the oldest entry
                  v
     +------------------------------+         +---------------------------------+
     | download()                   |  ask    |  Yahoo Finance (yfinance)       |
     |  yf.download, UNADJUSTED     |-------->|  daily bars, no dividend        |
     |  daily Open/High/Low/Close   |<--------|  adjustment (= Trade Republic)  |
     +------------------------------+         +---------------------------------+
                  |
                  |  a ticker with no data: logged "no prices for X -- left unchanged"
                  v
     +------------------------------+
     | mark(row) for each row       |   pure maths, no network:
     |  last_price, last_date       |    OPEN   = last daily close (today's bar if it exists)
     |  pct, sp500_pct, vs_sp500    |    CLOSED = your exit price, fixed
     |  best / worst since entry    |    S&P from the entry-day close (stored once the day
     +------------------------------+    is complete, after 22:00) to the same day
                  |
                  v
     +------------------------------+
     | save() + updated_at          |   UPDATE portfolio_human ... ; commit
     +------------------------------+
                  |
          +-------+-------------------------------+
          v                                       v
     local dashboard                         website (AWS)
     UI\dashboard\server.py reads the        publishing\publish_dashboard.py builds
     table on every page load                api\data.json, UI\aws_loaders uploads it
     (http://localhost:8000)                 (every 15 min: data.json only; 23:00: all)

  The nightly sync also does two things the intraday refresh never does: it copies the day's
  new BUYs from the system tracker (scan_tracking_bubble_watch) and the system's own result
  for each pick. Closing, set-entry and reopen are only ever done by you.

  Prices are what Yahoo returns: some exchanges are ~15 min delayed during the day, and a
  European stock's daily bar sometimes has no close for a while after the auction. download()
  drops a bar without a close, so in that case the row shows the PREVIOUS day's close (with
  that day as last_date) until a later refresh finds the bar complete. The full intraday process, with its
  own diagram, is in UI\refresh_price\README.txt; the website upload is in
  UI\aws_loaders\documentation\README.md.


COLUMNS OF THE TABLE portfolio_human
------------------------------------
  The scan's BUY (copied, never changed):
    scan_date, ticker, selection_group, strategy_type, sector, final_verdict
    system_entry        the scan's entry price
    stop, target        the system's levels -- shown for reference, NEVER applied here
    system_close_date   the system's closing date -- reference only

  The pick's stretch risk label (copied from the tracker by sync, since 2026-12-04):
    stretch_label             CALM / STOCK / SECTOR / BOTH at the scan date
                              (STOCK = stock up more than 8% in 20 sessions,
                               SECTOR = its sector ETF beat the S&P by more than 4 pts)
    stretch_risk              1 = BOTH + Undervalued rating: high stretch risk (⚠ in `show`)
    stretch_own20_pct         the stock's 20-session return, %
    stretch_sector_rs20_pts   the sector ETF minus the S&P over the same 20 sessions, pts
  A label only: it never changes or closes a position.

  Your position:
    entry_date, entry_price   start as the scan's; change them with set-entry
    entry_source              SYSTEM (scan price) or MANUAL (your own fill; * in `show`)
    sp500_entry               S&P 500 close on entry_date
    status                    OPEN / CLOSED / SKIPPED_ALREADY_OPEN
    exit_date, exit_price, exit_note   set only by your `close` command

  Refreshed every night:
    last_date, last_price     last price used (the exit, once CLOSED)
    pct                       your return in %: open = at the last price, closed = realised
    sp500_pct                 S&P 500 over the same days
    vs_sp500_pts              pct minus sp500_pct
    best_price / best_date    highest price after your entry (to the exit or today)
    worst_price / worst_date  lowest price after your entry

  The system's result for the same pick:
    system_outcome            TARGET_HIT / STOP_HIT / CLOSE_DATE_HIT (empty while open)
    system_exit_date, system_exit_price, system_pct

  Returns use unadjusted prices and do not include dividends.


FILES
-----
  portfolio_human\portfolio_human.py   the script (sync / show / close / set-entry / reopen)
  portfolio_human\README.txt           this file
  tests\test_portfolio_human.py        unit tests: python -m pytest tests\test_portfolio_human.py
  data\scan_tracking.backup_pre_portfolio_human_2026-11-18.db   DB copy taken before the table existed
