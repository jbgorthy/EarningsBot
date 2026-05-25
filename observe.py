#!/usr/bin/env python3
"""
observe.py — Price observer

Long-running process that records stock price and options chain snapshots
for user-defined tickers. Builds the forward-looking dataset for
determining optimal entry timing.

Usage:
    python observe.py
"""

import asyncio
import datetime
import logging
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common.secrets import get_keychain_secret
from common.notifier import DiscordNotifier
from common import db
from trading.observer import ChainObserver

# ── Watchlist ──
# Tickers to actively observe chain snapshots for.
# Format: {ticker: {"earnings_date": "YYYY-MM-DD", "duration_days": N}}
WATCHLIST = {
    # "PLTR": {"earnings_date": "2026-06-10", "duration_days": 10},
    # "SOFI": {"earnings_date": "2026-06-12", "duration_days": 7},
}

# ── Logging ──
_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(_LOG_DIR, exist_ok=True)
_LOG_FILE = os.path.join(
    _LOG_DIR, f"observe-{datetime.date.today().isoformat()}.log"
)
_fmt = logging.Formatter(
    "%(asctime)s.%(msecs)03d  %(levelname)-8s  [%(name)s]  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
_fh = logging.FileHandler(_LOG_FILE, mode="a")
_fh.setFormatter(_fmt)
_ch = logging.StreamHandler(sys.stdout)
_ch.setFormatter(_fmt)
logging.basicConfig(level=logging.INFO, handlers=[_fh, _ch])
sys.stderr = open(_LOG_FILE, "a")
logger = logging.getLogger(__name__)


async def run():
    api_key = get_keychain_secret("ALPACA_PAPER", "API_KEY", None)
    secret_key = get_keychain_secret("ALPACA_PAPER", "SECRET_KEY", None)

    if not api_key or not secret_key:
        logger.error("Alpaca credentials not found in keychain. Exiting.")
        return

    discord_token = get_keychain_secret("DISCORD", "TOKEN", None)
    discord_channel = get_keychain_secret("DISCORD", "CHANNEL_ID", None)

    if not WATCHLIST:
        logger.error("Watchlist is empty. Add tickers to WATCHLIST in observe.py.")
        return

    db.init_db()
    notifier = DiscordNotifier(discord_token, discord_channel, prefix="Observer")
    observer = ChainObserver(api_key, secret_key)

    exit_event = asyncio.Event()

    def _shutdown(sig):
        logger.info(f"Received {signal.Signals(sig).name} — shutting down")
        exit_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown, sig)

    tickers_str = ", ".join(f"{t} ({c['duration_days']}d)" for t, c in WATCHLIST.items())
    await notifier.notify(f"**Observer started**\nWatching: {tickers_str}")

    for ticker, cfg in WATCHLIST.items():
        observer.watch(ticker, cfg["earnings_date"], cfg["duration_days"])

    try:
        await exit_event.wait()
    finally:
        await observer.stop()
        await notifier.notify("**Observer stopped**")
        await notifier.close()
        logger.info("Observer shutdown complete.")


def main():
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("Interrupted by user. Exiting.")


if __name__ == "__main__":
    main()
