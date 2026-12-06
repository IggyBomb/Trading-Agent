# Picks Report Command

Writes the daily colour-coded trade report (PDF) for every position in the human portfolio
(`portfolio_human` OPEN rows, plus rows closed today), using `.trading/agents/picks-report-analyst.md`.

Output folder: `data/picks daily report/<date>/`, which holds:
- `facts.json`
- `<TICKER>_spec.json`
- `<TICKER>_trade_report_<date>.pdf`
- `summary.md`

Scheduled daily at 23:00 Irish time (task `\Trading\picks_report`), after the 22:45 tracker
and portfolio sync. Can also be run by hand at any time. During market hours, prices are
live and the report says so.

Optional argument: a date (`/picks_report 2026-12-04`). With no argument, it uses today.

---

## Step 1: Facts

```bash
PYTHONIOENCODING=utf-8 python picks_report/picks_facts.py --date <date>
```

Print its summary lines.
- If it reports 0 positions, write `summary.md` saying "No open positions" and stop.
- If a ticker shows `ERROR`, skip that ticker, list it in the summary, and continue.

## Step 2: Context

Read these:
- `data/picks daily report/<date>/facts.json`;
- today's `data/daily_macro_report/macro_report_<date>.md`. If it is missing, use the latest one and say which date it is;
- `.trading/agents/picks-report-analyst.md`, in full.

For the format, you may also open one reference spec, or the reference PDFs in
`data/picks daily report/2026-12-04/manual/` (hand-made references).

## Step 3: One spec per position

Follow `picks-report-analyst.md` exactly. Write `data/picks daily report/<date>/<TICKER>_spec.json`
for every position in facts.json.
- Colours come from `rules.colour_at_buy` and `rules.colour_now`.
- The action comes from `rules.action_now`.
- Every report has the **Macro - sector trend** section (`macro_trend`, copied from `sector_trend`) and, in
  section 3, the **Stock and sector today** and **Macro now** rows plus the warning-sign line (required since
  2026-12-05; the renderer refuses a spec without them).
- Every number comes from the facts or today's macro report.

## Step 4: Render

```bash
PYTHONIOENCODING=utf-8 python picks_report/render_report.py --date <date>
```

Fix any spec reported as SKIPPED, then re-run until every spec prints OK.

## Step 5: Summary

Write `data/picks daily report/<date>/summary.md` as one table with these columns:
- ticker;
- banner colour;
- section 3 colour;
- action (HOLD / SELL);
- exit level (with EUR);
- % vs entry;
- one-line reason.

Below the table, list every SELL signal. Print the same table as the command's final output.

## Rules

- This command only reads the database. It never closes, opens or edits a `portfolio_human` row:
  only the user closes positions.
- It never places or suggests placing an order through any tool. The reports are research notes,
  not personal financial advice.
- If the user later asks to close a position, that goes through `portfolio_human/portfolio_human.py close`.
