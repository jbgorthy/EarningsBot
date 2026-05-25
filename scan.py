#!/usr/bin/env python3
"""
scan.py — Hype scanner

Run on-demand to scan upcoming earnings, score them by social media hype,
store results in the DB, and launch a local web UI for browsing/filtering.

Usage:
    python scan.py              # scan + launch UI on http://localhost:8050
    python scan.py --no-ui      # scan only, skip the UI
    python scan.py --ui-only    # skip scan, just launch UI with existing data
"""

import argparse
import asyncio
import datetime
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common.secrets import get_keychain_secret
from common.notifier import DiscordNotifier
from common import db
from collectors.earnings_calendar import EarningsCalendarCollector
from collectors.reddit import RedditCollector
from collectors.stocktwits import StockTwitsCollector
from collectors.google_trends import GoogleTrendsCollector
from collectors.twitter import TwitterCollector
from scoring.hype_scorer import score_ticker

# ── Logging ──
_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(_LOG_DIR, exist_ok=True)
_LOG_FILE = os.path.join(
    _LOG_DIR, f"scan-{datetime.date.today().isoformat()}.log"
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


async def run_scan():
    """Execute one full scan cycle: calendar → hype signals → scoring → DB + Discord."""
    api_key = get_keychain_secret("ALPACA_PAPER", "API_KEY", None)
    secret_key = get_keychain_secret("ALPACA_PAPER", "SECRET_KEY", None)
    discord_token = get_keychain_secret("DISCORD", "TOKEN", None)
    discord_channel = get_keychain_secret("DISCORD", "CHANNEL_ID", None)

    db.init_db()
    notifier = DiscordNotifier(discord_token, discord_channel, prefix="Scanner")
    calendar = EarningsCalendarCollector(api_key, secret_key)
    reddit = RedditCollector()
    stocktwits = StockTwitsCollector()
    gtrends = GoogleTrendsCollector()
    twitter = TwitterCollector()

    scan_id = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    logger.info(f"[Scan] Starting scan {scan_id}")

    try:
        # 1. Fetch upcoming earnings
        upcoming = await calendar.fetch_upcoming()
        if not upcoming:
            logger.info("[Scan] No upcoming earnings found")
            await notifier.notify("**Scan complete** — no upcoming earnings found")
            return

        tickers = [e["ticker"] for e in upcoming]
        date_map = {e["ticker"]: e["earnings_date"] for e in upcoming}
        mcap_map = {e["ticker"]: e.get("market_cap") for e in upcoming}

        for e in upcoming:
            db.upsert_earnings(e["ticker"], e["earnings_date"], e.get("market_cap"), e.get("sector"))

        logger.info(f"[Scan] {len(tickers)} tickers with upcoming earnings")

        # 2. Collect hype signals in parallel
        reddit_data, stocktwits_data, gtrends_data, twitter_data = await asyncio.gather(
            reddit.collect(tickers),
            stocktwits.collect(tickers),
            gtrends.collect(tickers),
            twitter.collect(tickers),
        )

        # 3. Score each ticker and store
        scored = []
        for ticker in tickers:
            result = score_ticker(
                ticker,
                reddit=reddit_data.get(ticker),
                stocktwits=stocktwits_data.get(ticker),
                twitter=twitter_data.get(ticker),
                gtrends=gtrends_data.get(ticker),
                market_cap=mcap_map.get(ticker),
            )
            result["earnings_date"] = date_map[ticker]
            result["market_cap"] = mcap_map.get(ticker)
            scored.append(result)

            db.insert_hype_score(
                ticker, date_map[ticker],
                reddit=result["reddit_score"],
                stocktwits=result["stocktwits_score"],
                twitter=result["twitter_score"],
                gtrends=result["gtrends_score"],
                composite=result["composite_score"],
                reddit_mentions=result["reddit_mentions"],
                stocktwits_mentions=result["stocktwits_mentions"],
                twitter_mentions=result["twitter_mentions"],
            )

        # 4. Report top candidates to Discord
        scored.sort(key=lambda s: s["composite_score"], reverse=True)
        top = [s for s in scored if s["composite_score"] >= 50]

        if top:
            top_list = "\n".join(
                f"  {c['ticker']}: **{c['composite_score']}**/100 (earnings {c['earnings_date']})"
                for c in top[:10]
            )
            await notifier.notify(f"**Scan {scan_id}** — {len(top)} candidates above 50:\n{top_list}")
        else:
            await notifier.notify(f"**Scan {scan_id}** — no candidates above 50 ({len(scored)} scored)")

        logger.info(f"[Scan] Complete: {len(scored)} tickers scored, {len(top)} above threshold")

    finally:
        await calendar.close()
        await reddit.close()
        await stocktwits.close()
        await gtrends.close()
        await twitter.close()
        await notifier.close()


def launch_ui(port: int = 8050):
    """Launch the local web UI for browsing scan results."""
    from ui.app import create_app
    app = create_app()
    logger.info(f"[UI] Starting web UI on http://localhost:{port}")
    app.run(host="127.0.0.1", port=port, debug=False)


def main():
    parser = argparse.ArgumentParser(description="EarningsBot Hype Scanner")
    parser.add_argument("--no-ui", action="store_true", help="Scan only, skip the UI")
    parser.add_argument("--ui-only", action="store_true", help="Launch UI without scanning")
    parser.add_argument("--port", type=int, default=8050, help="UI port (default: 8050)")
    args = parser.parse_args()

    db.init_db()

    if not args.ui_only:
        asyncio.run(run_scan())

    if not args.no_ui:
        launch_ui(args.port)


if __name__ == "__main__":
    main()
