UNIVERSE LOG  (added 2026-12-06)
================================

Logs EVERY ticker the pipeline scores (~780 a day), not only the scan's picks, and later
fills in what each one did next. Why: the tracker follows ~8 picks a day chosen by the
agents, so every rule idea gets tested on a few dozen trades. With the whole universe
logged, any filter (composite, rating, run-up label, HIGH RISK, macro tag, setup, ...) can be
tested on thousands of observations within weeks, on exactly the inputs the scan saw.

It is read-only for everything else: it never writes the pipeline files or scan_tracking.db.

WHERE
-----
  data/universe_log.db               table universe_daily, one row per snap_date + ticker
  data/universe_archive/<date>/      that day's input files, gzipped, + manifest.json
                                     (alt_data, sentiment, sector rotation, macro regime, bubble
                                     watch, earnings, ranked list, institutional, scan step 1-4 /
                                     short screen). The macro report is already dated, not copied.
                                     market_data, fundamental_data and scan_test_group are NOT here:
                                     their own scripts keep dated copies in
                                     data/market_data_history/, data/fundamental_data_history/,
                                     data/scan_test_group_history/ (since 2026-12-06; the 12-04
                                     archive still holds all three).
  logs/universe_log.log              every run

NIGHTLY
-------
  22:45 task \Trading\scan_daily_update, action 3 (launcher scan_shadow_breakout.py), after
  portfolio_human sync:   python universe_log/universe_log.py nightly
    1. snapshot of today - only if data/market_data.json was generated today
       (weekends, holidays and failed pipeline runs are skipped, never logged as today)
    2. update of every row that does not yet have its 20-day result

  First day logged: 2026-12-04 (taken on 2026-12-06 from the files still on disk).
  Earlier days cannot be rebuilt: their input files were overwritten.

BY HAND (from C:\Users\marti\trading_agent)
-------------------------------------------
  python universe_log/universe_log.py report                 counts + first cuts at 10 days
  python universe_log/universe_log.py report --horizon 20    (1, 5, 10 or 20)
  python universe_log/universe_log.py export                 all rows -> data/universe_log_export.csv
  python universe_log/universe_log.py snapshot --date D      only works while the files are from D
  python universe_log/universe_log.py update

WHAT EACH ROW HOLDS
-------------------
  At the snapshot (as the scan saw it that day)
    price at the 16:00 pipeline run (ref_price; intraday for US names), change, trend, setup,
    conviction, entry/stop/target, R:R, RSI, ATR%, volume ratio (PARTIAL day for US names: at
    16:00 they have done ~25% of the day - use d0_vol_ratio20 below), distance to MA20/50/200 and
    the 52-week high, MA slopes, support/resistance, short setup, gap event,
    composite score + rank (same function as pipeline/watchlist_ranker.py, checked equal on 2026-12-04),
    tech/fund/alt scores, regime flags, sessions to earnings,
    f_score + sub-scores, rating, P/E, forward P/E, growth, market cap, alt-data score,
    run-up label (stock 20d % and sector ETF lead over the S&P, dividend-adjusted, same
    numbers as the tracker), HIGH RISK (stock and sector ran up + Undervalued),
    macro tag of the sector in that day's macro report (tailwind / headwind / neutral /
    mixed / no report), market sentiment score.

  Filled in later by update
    d0_date / d0_close        the close of the snapshot day (or the last close before it)
    day0_from_ref_pct         16:00 price -> that close
    d0_volume                 full-day volume of d0 (added 2026-12-07)
    d0_vol_ratio20 / 50       d0 volume / average of the 20 / 50 sessions before it
                              (STRONG >= 1.5x, MEDIUM 0.8-1.5x, WEAK < 0.8x, as in the breakout rule)
    d0_ret_pct, sec_d0_pct    the stock's and its sector ETF's full-day move on d0 (dividend-adjusted;
                              sec empty when the ETF did not trade that day, e.g. US holiday)
                              - recomputed every night until the row is complete. Backfilled for
                              2026-12-04. Report rows: day0_volume, day0_move_x_volume.
    ret_Nd                    stock, N = 1 / 5 / 10 / 20 trading days after d0 (dividend-adjusted)
    spx_Nd, sec_Nd            S&P 500 and the sector ETF over the same dates
    ex_spx_Nd, ex_sec_Nd      stock minus S&P, stock minus sector ETF (points)
    mfe_20d / mae_20d         best high / worst low in the 20 days, vs d0 close
    hit_20d, hit_day          which of the scan's stop / target was touched first (STOP / TARGET /
                              BOTH same day / NONE in 20 days); only when the price sat between them
    scan_verdict, scan_group  the scan's verdict if the ticker was a pick that day
    complete                  1 = has its 20-day result; -1 = gave up (no 20 bars after 45 days)

  EU names are compared with the S&P and the US sector ETF (same as the tracker).

READING RESULTS
---------------
  One day's 780 rows move together (same market, same sectors). Count DAYS, not rows,
  before trusting a difference: the report prints both. A cut that works on 5 days is
  one market episode, not a rule.

Tests: tests/test_universe_log.py
