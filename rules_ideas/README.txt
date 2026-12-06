RULES IDEAS  --  folder rules_ideas\
=====================================================================

Research reports with rule ideas for picking and managing trades.
They are ideas and evidence, not rules the scan follows automatically:
anything that changes the live scan is listed under "What is already in place".

FILES
-----
  risk_labels_and_management_rules_2026-12-04.pdf
      Start here. Summary of all ideas: the risk labels (run-up before buy,
      HIGH RISK, late/early tailwind, breakout volume), how careful to be,
      the management playbook, open positions, questions for the mid-December review.

  breakout_rules_2026-12-03.pdf
      Breakout research: retests, the day-1 test, volume, clearance, APP.

  macro_tailwind_runup_2026-12-04.pdf
      Macro tailwind x run-up study, early vs late tailwind, Nov-Dec test.
      (Corrected version: the first version misread "Neutral" sectors and
      "Healthcare/Biotech" in the macro reports.)

  stock_sector_down_warning_2026-12-05.pdf
      One page: a day when the stock falls >1% AND its sector ETF falls was
      followed by weaker days and more exit signals (16 reported trades).
      Small sample - candidate for a shadow A/B test, not a rule.

WHAT IS ALREADY IN PLACE (2026-12-03/04, not committed)
-------------------------------------------------------
  .trading/agents/final-analyst.md   breakout volume label + run-up label (plain words)
                                     on every BUY / REDUCED / WAIT; never changes a verdict
  scan/scan_logger.py                     stores stretch_* columns in scan_tracking_bubble_watch
  portfolio_human/portfolio_human.py same columns in portfolio_human; `show` prints them
  robots/swing_trades_db_to_sheet.py Sheet columns run_up_before_buy, run_up_risk,
                                     stock_change_20d_pct, sector_vs_sp500_20d_pts

NEXT
----
  All open questions are for the mid-December review (see section 8 of the summary).
