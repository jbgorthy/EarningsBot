"""
Twitter/X collector.

Uses the Twitter API v2 recent search endpoint to count cashtag mentions
for target tickers. Requires a bearer token in keychain.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import aiohttp

from common.secrets import get_keychain_secret

logger = logging.getLogger(__name__)

TWITTER_SEARCH_URL = "https://api.twitter.com/2/tweets/counts/recent"
LOOKBACK_HOURS = 72


class TwitterCollector:

    def __init__(self):
        self._bearer_token: Optional[str] = None
        self._session: Optional[aiohttp.ClientSession] = None

    async def _ensure_client(self):
        if self._bearer_token is not None:
            return
        self._bearer_token = get_keychain_secret("TWITTER", "BEARER_TOKEN", None)
        if not self._bearer_token:
            logger.warning("[Twitter] Bearer token not found in keychain — collector disabled")
            return
        self._session = aiohttp.ClientSession(headers={
            "Authorization": f"Bearer {self._bearer_token}",
            "User-Agent": "EarningsBot/1.0",
        })

    async def collect(self, target_tickers: list[str],
                      lookback_hours: int = LOOKBACK_HOURS) -> dict[str, dict]:
        """Count cashtag mentions for each ticker on X.

        Returns {ticker: {"count": int, "velocity": float}}
        """
        await self._ensure_client()
        if not self._bearer_token:
            return {}

        results = {}
        start_time = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")

        for ticker in target_tickers:
            data = await self._fetch_counts(ticker, start_time, lookback_hours)
            if data:
                results[ticker] = data
            await asyncio.sleep(1.0)

        logger.info(f"[Twitter] Collected data for {len(results)}/{len(target_tickers)} tickers")
        return results

    async def _fetch_counts(self, ticker: str, start_time: str,
                            lookback_hours: int) -> Optional[dict]:
        params = {
            "query": f"${ticker}",
            "start_time": start_time,
            "granularity": "hour",
        }
        try:
            async with self._session.get(TWITTER_SEARCH_URL, params=params) as resp:
                if resp.status == 429:
                    logger.warning(f"[Twitter] Rate limited on {ticker}")
                    await asyncio.sleep(15)
                    return None
                if resp.status != 200:
                    logger.warning(f"[Twitter] API returned {resp.status} for {ticker}")
                    return None
                data = await resp.json()
        except Exception as e:
            logger.warning(f"[Twitter] Error fetching {ticker}: {e}")
            return None

        buckets = data.get("data", [])
        if not buckets:
            return None

        total = sum(b.get("tweet_count", 0) for b in buckets)
        half = len(buckets) // 2
        recent_count = sum(b.get("tweet_count", 0) for b in buckets[half:])
        older_count = sum(b.get("tweet_count", 0) for b in buckets[:half])
        half_hours = lookback_hours / 2
        velocity = (recent_count / half_hours) - (older_count / half_hours) if half_hours > 0 else 0

        return {
            "count": total,
            "velocity": round(velocity, 4),
        }

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
