"""
Earnings calendar collector.

Fetches upcoming US earnings dates from Yahoo Finance, enriches each
ticker with market cap and sector data, and filters out stocks that
don't have options chains or fall below the minimum market cap.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

import aiohttp
from alpaca.trading.client import TradingClient

logger = logging.getLogger(__name__)

# ── Parameters ──
LOOKAHEAD_DAYS = 14
MIN_MARKET_CAP = 200_000_000  # 200M floor

YAHOO_CALENDAR_URL = "https://finance.yahoo.com/calendar/earnings"
YAHOO_QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
}


class EarningsCalendarCollector:

    def __init__(self, alpaca_api_key: str = None, alpaca_secret_key: str = None):
        self._session: Optional[aiohttp.ClientSession] = None
        self._trading_client: Optional[TradingClient] = None
        if alpaca_api_key and alpaca_secret_key:
            self._trading_client = TradingClient(alpaca_api_key, alpaca_secret_key, paper=True)

    async def _ensure_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=HEADERS)

    async def fetch_upcoming(self, lookahead_days: int = LOOKAHEAD_DAYS,
                             min_market_cap: float = MIN_MARKET_CAP) -> list[dict]:
        """Fetch earnings for the next N days.

        Filters:
          - Stocks below min_market_cap are excluded
          - Stocks without options chains are excluded (via Alpaca asset check)

        Returns list of dicts with keys: ticker, earnings_date, market_cap, sector
        """
        await self._ensure_session()
        today = datetime.utcnow().date()
        results = []

        for offset in range(lookahead_days):
            date = today + timedelta(days=offset)
            date_str = date.strftime("%Y-%m-%d")
            tickers = await self._fetch_day(date_str)
            if tickers:
                logger.info(f"[EarningsCal] {date_str}: found {len(tickers)} tickers")
                for t in tickers:
                    t["earnings_date"] = date_str
                results.extend(tickers)
            await asyncio.sleep(0.5)

        enriched = await self._enrich_market_data(results)

        # Filter by minimum market cap
        before_mcap = len(enriched)
        enriched = [e for e in enriched if (e.get("market_cap") or 0) >= min_market_cap]
        logger.info(f"[EarningsCal] {len(enriched)}/{before_mcap} pass market cap filter (>=${min_market_cap/1e6:.0f}M)")

        # Filter out non-optionable stocks
        enriched = await self._filter_optionable(enriched)

        logger.info(f"[EarningsCal] {len(enriched)} optionable earnings in next {lookahead_days} days")
        return enriched

    async def _fetch_day(self, date_str: str) -> list[dict]:
        """Scrape tickers reporting on a given date from Yahoo Finance earnings calendar."""
        url = f"{YAHOO_CALENDAR_URL}?day={date_str}"
        try:
            async with self._session.get(url) as resp:
                if resp.status != 200:
                    logger.warning(f"[EarningsCal] Yahoo calendar returned {resp.status} for {date_str}")
                    return []
                html = await resp.text()
        except Exception as e:
            logger.warning(f"[EarningsCal] Failed to fetch {date_str}: {e}")
            return []

        return self._parse_calendar_html(html)

    def _parse_calendar_html(self, html: str) -> list[dict]:
        """Extract ticker symbols from Yahoo earnings calendar HTML."""
        tickers = []
        marker = 'data-symbol="'
        start = 0
        while True:
            idx = html.find(marker, start)
            if idx == -1:
                break
            sym_start = idx + len(marker)
            sym_end = html.find('"', sym_start)
            symbol = html[sym_start:sym_end].strip().upper()
            if symbol and symbol not in [t["ticker"] for t in tickers]:
                tickers.append({"ticker": symbol})
            start = sym_end
        return tickers

    async def _enrich_market_data(self, tickers: list[dict]) -> list[dict]:
        """Batch-query Yahoo Finance to attach market cap and sector to each ticker."""
        if not tickers:
            return []

        symbols = list({t["ticker"] for t in tickers})
        date_map = {t["ticker"]: t["earnings_date"] for t in tickers}
        enriched = []

        for batch_start in range(0, len(symbols), 50):
            batch = symbols[batch_start:batch_start + 50]
            joined = ",".join(batch)
            url = f"{YAHOO_QUOTE_URL}?symbols={joined}&fields=marketCap,sector"

            try:
                async with self._session.get(url) as resp:
                    if resp.status != 200:
                        logger.warning(f"[EarningsCal] Quote API returned {resp.status}")
                        continue
                    data = await resp.json()
            except Exception as e:
                logger.warning(f"[EarningsCal] Quote API error: {e}")
                continue

            for quote in data.get("quoteResponse", {}).get("result", []):
                sym = quote.get("symbol", "").upper()
                mcap = quote.get("marketCap", 0)
                sector = quote.get("sector", "")
                enriched.append({
                    "ticker": sym,
                    "earnings_date": date_map.get(sym, ""),
                    "market_cap": mcap,
                    "sector": sector,
                })

            await asyncio.sleep(0.5)

        return enriched

    async def _filter_optionable(self, tickers: list[dict]) -> list[dict]:
        """Remove tickers that don't have options chains available on Alpaca."""
        if not self._trading_client:
            logger.warning("[EarningsCal] No Alpaca client — skipping optionable filter")
            return tickers

        loop = asyncio.get_event_loop()
        optionable = []
        checked = 0

        for entry in tickers:
            ticker = entry["ticker"]
            try:
                asset = await loop.run_in_executor(
                    None, self._trading_client.get_asset, ticker
                )
                if getattr(asset, "options_eligible", False):
                    optionable.append(entry)
            except Exception:
                pass
            checked += 1
            if checked % 50 == 0:
                await asyncio.sleep(0.5)

        logger.info(f"[EarningsCal] {len(optionable)}/{len(tickers)} are optionable")
        return optionable

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
