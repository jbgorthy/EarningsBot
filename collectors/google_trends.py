"""
Google Trends collector.

Uses pytrends to measure search interest acceleration for target tickers.
Compares recent interest to the baseline to detect spikes.
"""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from pytrends.request import TrendReq

logger = logging.getLogger(__name__)

# ── Parameters ──
TIMEFRAME = "now 7-d"
BATCH_SIZE = 5  # pytrends allows up to 5 keywords per request


class GoogleTrendsCollector:

    def __init__(self):
        self._executor = ThreadPoolExecutor(max_workers=2)

    async def collect(self, target_tickers: list[str]) -> dict[str, dict]:
        """Fetch Google Trends interest for target tickers.

        Returns {ticker: {"current_interest": int, "avg_interest": float, "spike_ratio": float}}
        where spike_ratio = current / average (>1 means above-average interest).
        """
        loop = asyncio.get_event_loop()
        results = {}

        for batch_start in range(0, len(target_tickers), BATCH_SIZE):
            batch = target_tickers[batch_start:batch_start + BATCH_SIZE]
            try:
                batch_results = await loop.run_in_executor(
                    self._executor, self._fetch_batch, batch
                )
                results.update(batch_results)
            except Exception as e:
                logger.warning(f"[GoogleTrends] Error fetching batch {batch}: {e}")
            await asyncio.sleep(1.0)

        logger.info(f"[GoogleTrends] Collected trends for {len(results)}/{len(target_tickers)} tickers")
        return results

    def _fetch_batch(self, tickers: list[str]) -> dict[str, dict]:
        pytrends = TrendReq(hl="en-US", tz=360)
        search_terms = [f"{t} stock" for t in tickers]
        pytrends.build_payload(search_terms, timeframe=TIMEFRAME, geo="US")
        df = pytrends.interest_over_time()

        results = {}
        if df.empty:
            return results

        for ticker, search_term in zip(tickers, search_terms):
            if search_term not in df.columns:
                continue
            series = df[search_term]
            avg = series.mean()
            current = series.iloc[-1] if len(series) > 0 else 0
            spike_ratio = current / avg if avg > 0 else 0.0
            results[ticker] = {
                "current_interest": int(current),
                "avg_interest": round(float(avg), 2),
                "spike_ratio": round(spike_ratio, 3),
            }
        return results

    async def close(self):
        self._executor.shutdown(wait=False)
