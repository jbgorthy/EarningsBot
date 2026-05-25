"""
StockTwits mention collector.

Uses the public StockTwits API (no auth required) to pull recent message
counts and sentiment for target tickers.
"""

import asyncio
import logging
from typing import Optional

import aiohttp

logger = logging.getLogger(__name__)

STOCKTWITS_API = "https://api.stocktwits.com/api/2"
HEADERS = {"User-Agent": "EarningsBot/1.0"}


class StockTwitsCollector:

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None

    async def _ensure_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=HEADERS)

    async def collect(self, target_tickers: list[str]) -> dict[str, dict]:
        """Fetch recent message volume and sentiment for each ticker.

        Returns {ticker: {"count": int, "bullish": int, "bearish": int, "sentiment_ratio": float}}
        """
        await self._ensure_session()
        results = {}

        for ticker in target_tickers:
            data = await self._fetch_ticker(ticker)
            if data:
                results[ticker] = data
            await asyncio.sleep(1.0)

        logger.info(f"[StockTwits] Collected data for {len(results)}/{len(target_tickers)} tickers")
        return results

    async def _fetch_ticker(self, ticker: str) -> Optional[dict]:
        url = f"{STOCKTWITS_API}/streams/symbol/{ticker}.json"
        try:
            async with self._session.get(url) as resp:
                if resp.status == 429:
                    logger.warning(f"[StockTwits] Rate limited on {ticker}")
                    await asyncio.sleep(5)
                    return None
                if resp.status != 200:
                    return None
                data = await resp.json()
        except Exception as e:
            logger.warning(f"[StockTwits] Error fetching {ticker}: {e}")
            return None

        messages = data.get("messages", [])
        if not messages:
            return None

        bullish = sum(1 for m in messages if m.get("entities", {}).get("sentiment", {}).get("basic") == "Bullish")
        bearish = sum(1 for m in messages if m.get("entities", {}).get("sentiment", {}).get("basic") == "Bearish")
        total = len(messages)
        sentiment_ratio = bullish / total if total > 0 else 0.5

        return {
            "count": total,
            "bullish": bullish,
            "bearish": bearish,
            "sentiment_ratio": round(sentiment_ratio, 3),
        }

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
