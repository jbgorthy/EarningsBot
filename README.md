# EarningsBot

Two-program system for finding overhyped US stock earnings and tracking options pricing for entry timing analysis. All trading decisions are yours — this is a signal and observation tool, not an auto-trader.

## Why It Works

When retail traders pile into a stock ahead of earnings, options demand spikes and IV inflates contract prices. Buying during that ramp-up and selling *before* the report drops avoids the post-earnings IV crush. This system helps you find those opportunities and time the entry.

## The Two Programs

### 1. Hype Scanner (`scan.py`)

Run on-demand (daily, hourly, whenever). Scrapes upcoming earnings, filters out stocks without options chains and below the market cap floor ($200M default), scores each ticker by social media hype, stores everything in SQLite, and launches a local web UI where you can filter and sort results.

```bash
python scan.py              # scan + launch UI on http://localhost:8050
python scan.py --no-ui      # scan only, skip the UI
python scan.py --ui-only    # launch UI with existing data (no new scan)
python scan.py --port 9000  # use a different port
```

The UI lets you filter by:
- Hype score range (1–100)
- Market cap (small/mid/large or custom range)
- Sector
- Earnings date range

You can sort by any column and export results as CSV.

### 2. Price Observer (`observe.py`)

Long-running process. You define which tickers to watch in the `WATCHLIST` dict, and it records hourly options chain snapshots via Alpaca for the configured duration. Over successive earnings cycles, this builds a dataset for determining optimal entry timing.

```bash
python observe.py
```

Configure the watchlist in `observe.py`:

```python
WATCHLIST = {
    "PLTR": {"earnings_date": "2026-06-10", "duration_days": 10},
    "SOFI": {"earnings_date": "2026-06-12", "duration_days": 7},
}
```

## Project Structure

```
EarningsBot/
├── scan.py                         # hype scanner + web UI launcher
├── observe.py                      # price observer (long-running)
├── common/
│   ├── secrets.py                  # macOS Keychain retrieval
│   ├── notifier.py                 # Discord notifications (raw HTTP)
│   └── db.py                       # SQLite schema + helpers
├── collectors/
│   ├── earnings_calendar.py        # Yahoo Finance upcoming earnings
│   ├── reddit.py                   # mention velocity across subreddits
│   ├── stocktwits.py               # message volume + sentiment
│   ├── google_trends.py            # search interest spikes
│   └── twitter.py                  # cashtag mention counts
├── scoring/
│   └── hype_scorer.py              # composite scoring engine (1–100)
├── trading/
│   ├── observer.py                 # options chain snapshot recorder
│   └── contract_selector.py        # contract ranking (analysis only)
├── ui/
│   ├── app.py                      # Flask web UI backend
│   └── templates/
│       └── index.html              # scanner dashboard
├── logs/                           # daily log files (gitignored)
└── data/                           # SQLite database (gitignored)
```

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Add secrets to macOS Keychain

All credentials are stored in the macOS Keychain, not environment variables. Add each one with:

```bash
security add-generic-password -s SERVICE -a ACCOUNT -w "your_secret"
```

Required entries:

| Service | Account | What |
|---|---|---|
| `ALPACA_PAPER` | `API_KEY` | Alpaca paper trading API key |
| `ALPACA_PAPER` | `SECRET_KEY` | Alpaca paper trading secret |
| `DISCORD` | `TOKEN` | Discord bot token |
| `DISCORD` | `CHANNEL_ID` | Channel ID for alerts |
| `REDDIT` | `CLIENT_ID` | Reddit app client ID |
| `REDDIT` | `CLIENT_SECRET` | Reddit app secret |

Optional (collectors degrade gracefully if missing):

| Service | Account | What |
|---|---|---|
| `TWITTER` | `BEARER_TOKEN` | X/Twitter API bearer token |

### 3. Run a scan

```bash
python scan.py
```

Browse results at http://localhost:8050.

### 4. Start observing

Edit `WATCHLIST` in `observe.py` with tickers you want to track, then:

```bash
python observe.py
```

## Pre-Filters

Before scoring, the scanner automatically excludes:
- **Non-optionable stocks** — checked via Alpaca's asset API
- **Stocks below market cap floor** — default $200M, configurable via `MIN_MARKET_CAP` in `collectors/earnings_calendar.py`

## Hype Scoring

Scores are 1–100, driven by mention **velocity** (acceleration), not raw volume.

| Source | Weight | Key Signal |
|---|---|---|
| Reddit | 40% | Mention velocity across r/wallstreetbets, r/options, r/stocks, r/smallstreetbets |
| StockTwits | 20% | Message count + bullish sentiment ratio |
| Twitter/X | 20% | Cashtag mention velocity |
| Google Trends | 20% | Search interest spike ratio |

**Market cap dampening**: Stocks above ~$2B get their score reduced logarithmically. A mega-cap ($500B+) needs ~3x the hype signal of a small-cap to achieve the same score. This prevents always-in-the-news stocks from dominating the rankings — what matters is *abnormal* buzz, not raw volume.

If a source is unavailable (missing credentials or API down), its weight is redistributed proportionally across active sources.

## What-If Data

The system does not backtest. Instead, for tickers you add to the observer watchlist, it records hourly chain snapshots for the configured duration. Over successive earnings cycles, this builds a dataset of real options pricing at every lead time — enabling empirical analysis of when the optimal entry point actually is.

Export snapshot data for analysis:

```python
from common.db import export_csv
csv_data = export_csv("chain_snapshots")
```
