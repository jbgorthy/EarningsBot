# EarningsBot

## Overview

Two-program system for finding overhyped US stock earnings and observing options chain pricing for entry timing analysis. All trading decisions are manual — Alpaca is used only for price/chain polling.

## Programs

### 1. Hype Scanner (`scan.py`)
On-demand tool that scrapes social media, scores tickers by hype acceleration, stores results in SQLite, and serves a local web UI for browsing/filtering. Run it whenever you want a fresh scan.

### 2. Price Observer (`observe.py`)
Long-running process that records hourly options chain snapshots for user-defined watchlist tickers. Builds the forward-looking dataset for determining optimal entry timing.

## Architecture Constraints

- **Alpaca**: Price and chain data polling only. No auto-execution.
- **Communication**: Scan results and observer status via Discord.
- **Target Universe**: Stocks with options chains and market cap >= $200M (configurable in `collectors/earnings_calendar.py`). Further filterable in the UI by score, market cap, sector, date.
- **Scoring**: 1–100 scale. Driven by mention *velocity* (acceleration), not raw volume. Large-cap scores are dampened logarithmically.
- **No backtesting**: System learns optimal entry timing from its own forward-collected observation data.
- **Watchlist-driven observation**: User explicitly defines which tickers to observe in `observe.py`.

## Tech Stack

- Python
- SQLite (single file, no server — with CSV export for analysis)
- Flask (local web UI for scan results)
- Alpaca API (price/chain polling only)
- Discord API (raw HTTP via aiohttp, not a bot framework)
- Reddit API / asyncpraw
- X/Twitter API
- StockTwits API
- pytrends (Google Trends)

## Key Design Principles

- All secrets stored in **macOS Keychain** — never in .env or config files
- Config values as module-level constants
- Modular pipeline: each data source is an independent collector that feeds a unified scoring engine
- Hype scoring emphasizes **velocity** (acceleration of mentions) not raw volume
- Market cap dampening: larger stocks need proportionally larger hype spikes to score well
- Correctness > maintainability > speed
- Composition over inheritance
- Async (asyncio) for collectors and observer

## Keychain Services

| Service         | Account          | Description              |
|-----------------|------------------|--------------------------|
| ALPACA_PAPER    | API_KEY          | Alpaca paper API key     |
| ALPACA_PAPER    | SECRET_KEY       | Alpaca paper secret      |
| DISCORD         | TOKEN            | Discord bot token        |
| DISCORD         | CHANNEL_ID       | Earnings bot channel     |
| REDDIT          | CLIENT_ID        | Reddit app client ID     |
| REDDIT          | CLIENT_SECRET    | Reddit app secret        |
| TWITTER         | BEARER_TOKEN     | X/Twitter bearer token   |

## README Accuracy

**Always check README.md when making changes.** If you modify the file structure, parameters, setup steps, scoring weights, or any user-facing behavior, update the README to match. The README is the primary reference for understanding this project — it must stay accurate.

## Commands

```bash
python scan.py              # scan + launch UI on http://localhost:8050
python scan.py --no-ui      # scan only, skip the UI
python scan.py --ui-only    # launch UI with existing data
python observe.py           # start observing watchlist tickers
```

## File Structure

```
EarningsBot/
├── scan.py                 # hype scanner entry point
├── observe.py              # price observer entry point
├── common/
│   ├── __init__.py
│   ├── secrets.py          # macOS Keychain retrieval
│   ├── notifier.py         # Discord notifications
│   └── db.py               # SQLite schema and helpers
├── collectors/
│   ├── __init__.py
│   ├── earnings_calendar.py
│   ├── reddit.py
│   ├── stocktwits.py
│   ├── google_trends.py
│   └── twitter.py
├── scoring/
│   ├── __init__.py
│   └── hype_scorer.py
├── trading/
│   ├── __init__.py
│   ├── observer.py         # options chain snapshot recorder
│   └── contract_selector.py  # contract analysis (recommendation only)
├── ui/
│   ├── __init__.py
│   ├── app.py              # Flask web UI
│   └── templates/
│       └── index.html
├── logs/                   # daily log files (gitignored)
└── data/                   # SQLite DB lives here (gitignored)
```
