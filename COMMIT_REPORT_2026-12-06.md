# Changes waiting to be committed (2026-12-06, updated after the folder reorganisation)

Last commit: `1deb98e`, 27 Nov 2026. Nothing has been committed since.

This report file is a note for you. **Do not commit it.**

## What is pending

| Kind | Count | Where |
|---|---|---|
| Files moved (all moves are already staged) | 118 | Folder reorganisation, part A below. 35 of them also have content changes. |
| Other changed files | 43 | Part B, plus the path updates from part A. |
| Files dropped from git (already staged) | 2 | `scan_step1_4_output.json` and `scan_short_screen_output.json`. They stay on your disk. |
| New files | 18 | Parts A and B. This report is not counted. |

**Commit it all as one commit.** It used to be five feature commits. That split no longer works, because the moved files mix the December feature changes with the new paths. Any piece committed on its own would leave scripts that point at files in the wrong place.

```powershell
git add -A
git reset -q COMMIT_REPORT_2026-12-06.md
git commit -m "Reorganise the repo into system folders; December rules, universe log, daily copies, picks report"
```

If you want to leave the optional research files out (point 2 under "Decide before committing"), run this between the `reset` and the `commit`:

```powershell
git reset -q rules_ideas long_term_analysis/reports/HPE_long_term_deep_dive_2026-12-01.docx long_term_analysis/reports/HPE_long_term_deep_dive_2026-12-01.pdf
```

---

## A. Folder reorganisation (6 Dec, modelled on `data/quant/`)

The new map is in `README.md` in the repo root.

| Moved to | What |
|---|---|
| `pipeline/` | The 16:00 data scripts. `fetch_data`, `fundamental_agent`, `sentiment_agent`, `alt_data`, `earnings_calendar`, `macro_regime_classifier`, `macro_data_fred`, `sector_rotation`, `gold_regime`, `institutional_data`, `build_watchlist`, `watchlist_ranker`, `rescue_bw` |
| `scan/` | `scan_step1_4`, `scan_short_screen`, `scan_logger`, `scan_daily_update`, `contrarian_scan`, `pre_market_scanner` |
| `monitors/` | `position_monitor`, `watchlist_monitor`, `price_alert_monitor`, `risk_dashboard`, `correlation_check` |
| `trades/` | `trade_logger`, `populate_trades`, `backtest`, `ptf_db`, `test_ptf`, `test_portfolio` |
| `tools/` | `fix_docx_toc`, `fetch_transcript`, `keep_awake_while_claude` |
| `docs/` | `ARCHITECTURE.md`, `AUTOMATIC_WATCHER_INSTRUCTIONS.md`, the investment checklist `.docx`. Your local notes `TESTING.md` and `PIPELINE_NOTES.md` moved here too; they stay out of git. |
| `long_term_analysis/reports/` | The 41 deep dives, the LT screen and the two macro reports from the old root `reports/` folder. That folder is gone. |
| `rules_ideas/` | The breakout-rule `.patch` and `.pdf` from the old `reports/`. |
| `archive/` | Old leftovers that nothing reads: `.scan_scratch/` (27 files), the early step tables, `catl_extract.txt`, `scan_live_check.json`, the 9 Nov scan-verdict PDF, and 3 Word lock files. |

**What makes it work**

| File | Change |
|---|---|
| `repo_paths.py` (new, root) | Puts the five code folders on the import path, so scripts still import each other by name, as before. |
| Every moved script | Starts with a 5-line header: repo root on the path, then `import repo_paths`. This is the same pattern `data/quant/main.py` uses. |
| `pipeline/fundamental_agent.py`, `pipeline/sentiment_agent.py`, `pipeline/gold_regime.py`, `pipeline/build_watchlist.py`, `scan/scan_logger.py`, `scan/contrarian_scan.py` | The paths they build from their own location now point back to the repo root (`No financial Advice/`, `data/watchlist.txt`, `ab_tests/`, `trades/trade_logger.py`). |
| `scan_daily_update.py` (root, now a launcher) | The 22:45 task still calls this path. It runs `scan/scan_daily_update.py`, passing the arguments through and returning the same exit code. |
| `ab_tests/ab_common.py`, `universe_log/universe_log.py`, `research/build_score_panel.py`, `dashboard/server.py`, `tests/conftest.py`, `tests/fetch_data_test.py` | Each imports `repo_paths`. `dashboard/server.py` also now runs `trades/test_ptf.py` and `pipeline/institutional_data.py`. |
| `run_pipeline.sh` | Runs `pipeline/<script>.py`. |
| `.claude/commands/*.md`, `.trading/agents/*.md`, `.trading/hooks/PostTrade.sh`, every README, `docs/*`, `config.py`, `RISK.md`, docstrings and messages | 388 mentions of the moved files were rewritten to their new paths, for example `python3 trades/trade_logger.py open`. The long-term analyst now writes to `long_term_analysis/reports/`. |
| `ab_tests/README.txt` | Action 1 is described as a launcher. The admin clean-up command calls `scan\scan_daily_update.py` and lists all three root launchers to delete. |
| `trading_agent.code-workspace` | The VS Code launch entries use the new paths. The file-nesting rules for the old flat layout were removed. |
| `README.md` (new, root) | The map: what is in each folder, the schedule, and how to start a new script. |

**What stayed in the root, and why**

| File | Why |
|---|---|
| `config.py`, `common_utils.py`, `schemas.py` | Shared by everything. |
| `run_pipeline.sh` | Called by Task Scheduler and by the Mac's launchd. |
| The 3 launchers (`scan_daily_update.py`, `scan_shadow_exit.py`, `scan_shadow_breakout.py`) | The 22:45 task calls these paths. |
| `cert_barrier_monitor.py` | The SessionStart hook calls it by path. It was planned for `monitors/`; it stayed in the root so the hook keeps working. |

## B. The December feature work (unchanged from the earlier version of this report)

1. **Position cap 15, no per-sector limit (5 Dec).** Files: `RISK.md`, `risk-manager.md`, `scan.md` and `contrarian.md`, plus `monitors/correlation_check.py` and `monitors/risk_dashboard.py`.
2. **Final-analyst rules (3-4 Dec).**
   - The breakout-volume label (STRONG / MEDIUM / WEAK) and the run-up label, with ⚠ HIGH RISK. Labels only.
   - Fix: the leftover header in the run-up table was deleted.
   - The run-up label is also shown in `portfolio_human` (`show`, README) and in the Google Sheet export.
3. **Dated daily copies (6 Dec).**
   - `common_utils.save_daily_copy()`, plus the `config.py` folders.
   - `pipeline/fetch_data.py`, `pipeline/fundamental_agent.py` and `scan/scan_logger.py` save the copies. `scan_logger` also stores the run-up label.
   - New tests: `tests/test_daily_copy.py`.
4. **Universe log (6 Dec).**
   - New: `universe_log/` and `tests/test_universe_log.py`.
   - The `scan_shadow_breakout.py` launcher now also runs it nightly.
   - `ab_tests/README.txt` is updated to match.
5. **Daily picks report (4-5 Dec).** `/picks_report`, `picks-report-analyst.md` and the `picks_report/` scripts.
6. **Stop tracking (6 Dec).** `.gitignore` now excludes the two scan outputs and `portfolio_human/reports/`.

---

## Checks done (6 Dec, after the move)

| Check | Result |
|---|---|
| Compile every Python file | All compile. |
| Load every script's top level from its new folder (the main code does not run) | 44 of 44 load. |
| Imports inside functions | `universe_log` → `watchlist_ranker`, `scan_logger` → `ab_tests`, `contrarian_scan` → `trade_logger` and the `dashboard` subprocess paths all resolve. |
| Root `scan_daily_update.py` launcher | Points at `scan/scan_daily_update.py` and passes the arguments through. Its target was not run, so it gets its first real run at Monday 22:45. |
| `scan/scan_step1_4.py` and `scan/scan_short_screen.py`, run for real | Both exit 0. Their outputs were then put back to the 4 Dec versions. |
| `trades/trade_logger.py open` and `monitors/risk_dashboard.py`, run for real | Both OK. |
| `scan_shadow_breakout.py`, the nightly action-3 launcher, run for real | Exit 0: portfolio sync, then the universe-log update. |
| Every `python <path>.py` written in the commands, agent instructions, docs and READMEs | All exist, except `publish.py` in `publishing/README.md`. That one was already like this; it means `publishing/publish.py`. |
| `tests/` folder | 101 pass and 12 fail, the same as before the move. All 12 are the old `tests/test_fetch_data.py` failures, which also fail on the last commit. |

**Not run** (they hit the network or write live data on a Sunday): the full `run_pipeline.sh`, the A/B tests, and `scan/scan_daily_update.py` itself. Their first real runs are Monday's 15:00 pipeline, 16:45 scan and 22:45 tracker.

**Backup of the state before the move:** a full copy of the working files is in this session's scratchpad (`repo_before_reorg.tgz`). The tracked changes are also saved as stash commit `f7dd938`.

## Decide before committing

1. **One older portfolio PDF is still in git:** `portfolio_human/reports/human_portfolio_trades_2026-11-26.pdf`. To drop it from git (it stays on your disk), run `git rm --cached "portfolio_human/reports/human_portfolio_trades_2026-11-26.pdf"` before committing.
2. **Optional research files:**
   - The HPE deep dive (`.docx` and `.pdf`).
   - `rules_ideas/`: the study PDFs and the 291-signal CSV/XLSX.
   - By default the command above includes them. Use the second command to leave them out.
3. **The other copy on the Mac:** after it pulls this commit, the scripts there are in the new folders too. Its `run_pipeline.sh` and the cert hook keep working. If any hand-made shortcuts there call the old paths, update them.

## Not in git (on purpose)

`data/universe_log.db`, `data/universe_archive/`, `data/*_history/`, `data/picks daily report/`, `logs/`, `secrets/`, `sessions/`, `portfolio_human/reports/`, the two scan outputs, `docs/TESTING.md`, `docs/PIPELINE_NOTES.md`.

## After the commit

- Run `picks_report\register_task.ps1` once from an admin PowerShell. It schedules the 23:00 picks report.
- On Monday 7 Dec, check:
  - **15:00 pipeline:** `logs/pipeline_cron.log` shows every step OK, and `data/market_data_history/` gets the 7 Dec file.
  - **16:45 scan:** `logs/claude_scan.log` has no "file not found", and `data/scan_test_group_history/` gets the 7 Dec file.
  - **22:45 tracker:** `logs/scan_daily_update_logs/scan_daily_update.log` and `logs/universe_log.log` (the first live snapshot).
