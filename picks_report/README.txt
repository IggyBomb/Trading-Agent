PICKS DAILY REPORT  (added 2026-12-04)
=====================================

One colour-coded PDF per position in portfolio_human (all OPEN rows, plus rows closed
that day), written by the picks-report analyst (.trading/agents/picks-report-analyst.md).

Every report has these parts:
  1  Snapshot at the buy
  2  Type of trade, what happened, and what our rules said
     Macro - sector trend: stock, rule sector ETF, closest industry ETF (+ a Europe-listed ETF
     for EU names) and the S&P over 1 / 5 / 20 / 50 days, colour-coded (required since 2026-12-05)
  3  Handling in the current scenario - always includes the rows "Stock and sector today"
     (stock down >1% AND sector ETF down >0.3% = RED warning sign) and "Macro now"
     (required since 2026-12-05; the renderer refuses a spec without them)

Banner and sections 1-2 show the colour of the trade AT THE BUY.
Section 3 shows the colour NOW.
  GREEN   calm trade - let it run
  YELLOW  stretched or late tailwind - higher risk, watch closely
  RED     HIGH RISK at the buy, or (in section 3) an exit rule has fired

Run it:   /picks_report            (Claude command, .claude/commands/picks_report.md)
          /picks_report 2026-12-04 (another day)

Steps inside the command:
  python picks_report/picks_facts.py --date D   -> facts.json (all numbers, colours, HOLD/SELL)
  the analyst writes <TICKER>_spec.json          (the words; the shape is checked)
  python picks_report/render_report.py --date D -> <TICKER>_trade_report_D.pdf

Output:   data/picks daily report/<date>/
          facts.json, *_spec.json, *_trade_report_<date>.pdf, summary.md
          2026-12-04/manual/ holds the hand-made reference reports.

Files:
  picks_facts.py     facts per position: run-up label (scan/stretch_label.py, same as the scan logger),
                     breakout and macro checks, and sector_trend (the trend table + the
                     stock-and-sector check; study in rules_ideas/stock_sector_down_warning_2026-12-05.pdf). Exits = breakout level / system stop / target /
                     planned close. The give-back exit is NOT used (removed 2026-12-05, user
                     decision: it had not beaten holding out-of-sample; A/B Test 1 closed 2026-12-08).
  report_lib.py      PDF layout, plus validate_spec / render_spec
  render_report.py   spec JSON -> PDF (skips a bad spec and says why)

Read-only: it never opens, closes or edits a portfolio_human row.
Research notes, not personal financial advice.
