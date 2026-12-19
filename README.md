# trading_agent: where things are

Folder layout since 2026-12-06. The scripts that used to sit loose in the repo root were grouped
by system, the same way `data/quant/` is organised. Run everything **from the repo root**,
because the data paths are `./data/...`. For example:

```
python pipeline/fetch_data.py
python trades/trade_logger.py open
python universe_log/universe_log.py report
```

## Root (shared code and the files the schedules call)

| File | What it is |
|---|---|
| `config.py` | All settings and paths. Every system reads it. |
| `common_utils.py` | Shared helpers: watchlist loader, keep-awake, dated daily copies. |
| `schemas.py` | The pipeline's output contracts (checked by the pipeline scripts). |
| `repo_paths.py` | Puts `pipeline/`, `scan/`, `monitors/`, `trades/` and `tools/` on the import path, so scripts still import each other by name. |
| `run_pipeline.sh` | The 16:00 data pipeline. Called by Task Scheduler, and on the Mac by `pipeline/auto_update.py` (switch on once with `--install`). |
| `scan_daily_update.py`, `scan_shadow_exit.py`, `scan_shadow_breakout.py` | **Launchers only**, for the 22:45 task. Each runs its real script: `scan/scan_daily_update.py`, the A/B test in `tests/running tests/early entry on wait/`, then `portfolio_human` sync, `universe_log` nightly and the running test `tests/running tests/stock move vs etf/`. They stay here because changing the task needs admin rights. See `tests/README.txt`. |
| `cert_barrier_monitor.py` | Certificate barrier check. Stays in the root because the SessionStart hook calls this path. |
| `RISK.md` | Risk rules every agent reads. `RISK.local.md` holds your real account and is not in git. |
| `scan_step1_4_output.json`, `scan_short_screen_output.json` | Written by every `/scan` and not in git. |
| `requirements.txt`, `package.json`, `settings.json`, `trading_agent.code-workspace` | Tooling. |

## Code, one folder per system

| Folder | System | Main scripts |
|---|---|---|
| `pipeline/` | 16:00 data build (`run_pipeline.sh`) | `fetch_data` (prices, setups), `fundamental_agent`, `sentiment_agent`, `alt_data`, `earnings_calendar`, `macro_regime_classifier`, `fred_client` (the one way to read FRED: API with `FRED_API_KEY`, else the public page), `macro_data_fred`, `sector_rotation`, `gold_regime`, `regime_vector` (tech against defensives), `watchlist_ranker`, `rank_compare` (a second ranking with the vector's points, comparison only) (composite rank), `rescue_bw` (bubble rescue), `institutional_data` (scan Step 8), `build_watchlist` |
| `scan/` | The `/scan` steps and the tracker | `scan_step1_4` (Steps 2-4), `scan_short_screen` (Step 13), `scan_logger` (JSON to `scan_tracking.db`), `scan_daily_update` (22:45 outcomes), `contrarian_scan`, `pre_market_scanner` |
| `monitors/` | Live checks on positions and the watchlist | `risk_dashboard`, `position_monitor`, `watchlist_monitor`, `price_alert_monitor`, `correlation_check`, `portfolio_beta` (beta held against the regime target, advice only) |
| `trades/` | Trade journal and paper portfolios | `trade_logger`, `backtest`, `populate_trades`, `test_ptf` + `ptf_db` (Test_PTF), `test_portfolio` |
| `tools/` | Small standalone helpers | `fetch_transcript`, `fix_docx_toc`, `keep_awake_while_claude` |
| `tests/` | Unit tests (pytest), plus the trading-rule tests: `running tests/` (one subfolder per test, run nightly) and `closed tests/` (finished ones) | read `tests/README.txt`; unit tests: `python -m pytest tests` |
| `universe_log/` | Daily log of all ~780 tickers plus forward returns | read `universe_log/README.txt` |
| `portfolio_human/` | Your own BUY portfolio table | read `portfolio_human/README.txt` |
| `picks_report/` | The daily colour-coded picks PDF (`/picks_report`) | read `picks_report/README.txt` |
| `robots/` | Google Sheet export of `portfolio_human` | `swing_trades_db_to_sheet.py` |
| `data/quant/` | The quant valuation system (`main.py`, weekly task) | `data/quant/sector_comparison/` |
| `sector_comparison/` | PEG / forward estimates fetcher for the quant work | `fetch_PEG_FWD_estimates.py` |
| `long_term_analysis/` | Long-term workflow: pre-screen, models; `reports/` holds every deep dive | `pre_screen.py` |
| `research/` | Score-panel regressions | `build_score_panel.py`, `run_regressions.py` |
| `publishing/` | Market-outlook publishing with a compliance guard | `publish.py` |
| `UI/` | Local web dashboard (`UI/dashboard/`) + React UI kit (`UI.zip`) | `dashboard/server.py` |
| `No financial Advice/` | Disclaimer text used by the agents and publishing | `disclaimer.py` |

## Not code

| Folder | What |
|---|---|
| `.claude/commands/` | The slash commands: `/scan`, `/macro`, `/contrarian`, `/picks_report`. |
| `.trading/agents/` | The agent instructions the commands use. |
| `docs/` | `ARCHITECTURE.md` (older full map, flat layout), `AUTOMATIC_WATCHER_INSTRUCTIONS.md`, the investment checklist. `TESTING.md` and `PIPELINE_NOTES.md` are local notes and not in git. |
| `rules_ideas/` | Rule studies (PDFs, the 291-signal study, the breakout-rule patch). |
| `archive/` | Old one-off files kept for reference: scan scratch from September to November, early step tables. Nothing reads them. |
| `data/` | Everything the scripts generate. Not in git, apart from `watchlist.txt` and `data/quant/`. |
| `logs/`, `sessions/`, `secrets/` | Not in git. |

## Schedule (Irish time)

| When | Task | Runs |
|---|---|---|
| Mon-Fri 15:00 | `\TradingAgent_PreSessionPipeline` | `run_pipeline.sh`, which runs the `pipeline/` scripts (`\Trading\run_pipeline` runs the same thing but is disabled) |
| Mon-Fri 16:45 | `\Trading\claude_scan` | `claude -p`: `/macro`, then `/scan` (`.claude/commands/`) |
| Mon-Fri 22:45 | `\Trading\scan_daily_update` | the 3 root launchers, then `robots/swing_trades_db_to_sheet.py` |
| Sat 10:00 | `\Trading\quant_weekly` | `data/quant/main.py` |

## Adding a script to one of the code folders

Start it like the others, so it can import `config` and the other systems by name:

```python
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repo_paths  # noqa: E402,F401
```

For a new code folder, add its name to `CODE_DIRS` in `repo_paths.py`.
