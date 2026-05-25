"""
Options chain observer.

Records periodic options chain snapshots for user-defined tickers. You
explicitly add tickers to the watchlist (with a duration), and the observer
snapshots their chains on an interval until the watch expires. This builds
the forward-looking dataset for determining optimal entry timing.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from alpaca.data.historical import OptionHistoricalDataClient
from alpaca.data.requests import OptionChainRequest

from common import db

logger = logging.getLogger(__name__)

# ── Parameters ──
SNAPSHOT_INTERVAL_MINUTES = 60


class ChainObserver:

    def __init__(self, api_key: str, secret_key: str):
        self._option_client = OptionHistoricalDataClient(api_key, secret_key)
        self._watching: dict[str, dict] = {}  # ticker -> {earnings_date, expires_at}
        self._tasks: dict[str, asyncio.Task] = {}

    def watch(self, ticker: str, earnings_date: str, duration_days: int):
        """Start recording chain snapshots for a ticker.

        Args:
            ticker: Stock symbol to observe.
            earnings_date: The earnings date this observation is for.
            duration_days: How many days to keep observing.
        """
        if ticker in self._watching:
            logger.info(f"[Observer] {ticker} already being watched — skipping")
            return
        expires_at = datetime.utcnow() + timedelta(days=duration_days)
        self._watching[ticker] = {"earnings_date": earnings_date, "expires_at": expires_at}
        task = asyncio.create_task(self._snapshot_loop(ticker, earnings_date, expires_at))
        self._tasks[ticker] = task
        logger.info(
            f"[Observer] Started watching {ticker} (earnings {earnings_date}, "
            f"observing for {duration_days} days)"
        )

    def unwatch(self, ticker: str):
        if ticker in self._tasks:
            self._tasks[ticker].cancel()
            del self._tasks[ticker]
        self._watching.pop(ticker, None)
        logger.info(f"[Observer] Stopped watching {ticker}")

    def get_watchlist(self) -> dict[str, dict]:
        return dict(self._watching)

    async def _snapshot_loop(self, ticker: str, earnings_date: str, expires_at: datetime):
        while datetime.utcnow() < expires_at:
            try:
                await self._take_snapshot(ticker, earnings_date)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"[Observer] Snapshot error for {ticker}: {e}")
            await asyncio.sleep(SNAPSHOT_INTERVAL_MINUTES * 60)

        logger.info(f"[Observer] Watch expired for {ticker}")
        self._watching.pop(ticker, None)
        self._tasks.pop(ticker, None)

    async def _take_snapshot(self, ticker: str, earnings_date: str):
        loop = asyncio.get_event_loop()
        snapshots = await loop.run_in_executor(None, self._fetch_chain, ticker)
        if not snapshots:
            return

        rows = []
        for symbol, snap in snapshots.items():
            greeks = snap.greeks if hasattr(snap, "greeks") and snap.greeks else None
            quote = snap.latest_quote if hasattr(snap, "latest_quote") and snap.latest_quote else None

            bid = float(quote.bid_price) if quote and quote.bid_price else None
            ask = float(quote.ask_price) if quote and quote.ask_price else None
            mid = (bid + ask) / 2 if bid is not None and ask is not None else None

            details = snap.details if hasattr(snap, "details") and snap.details else None

            rows.append({
                "ticker": ticker,
                "earnings_date": earnings_date,
                "option_symbol": symbol,
                "expiry": str(details.expiration_date) if details else "",
                "strike": float(details.strike_price) if details else 0,
                "contract_type": details.contract_type if details else "",
                "bid": bid,
                "ask": ask,
                "mid": mid,
                "iv": float(snap.implied_volatility) if hasattr(snap, "implied_volatility") and snap.implied_volatility else None,
                "delta": float(greeks.delta) if greeks and greeks.delta else None,
                "gamma": float(greeks.gamma) if greeks and greeks.gamma else None,
                "theta": float(greeks.theta) if greeks and greeks.theta else None,
                "vega": float(greeks.vega) if greeks and greeks.vega else None,
                "volume": None,
                "open_interest": int(snap.open_interest) if hasattr(snap, "open_interest") and snap.open_interest else None,
                "underlying_price": float(snap.underlying_price) if hasattr(snap, "underlying_price") and snap.underlying_price else None,
            })

        db.insert_chain_snapshot(rows)
        logger.info(f"[Observer] Snapshot {ticker}: {len(rows)} contracts recorded")

    def _fetch_chain(self, ticker: str) -> dict:
        request = OptionChainRequest(underlying_symbol=ticker)
        try:
            return self._option_client.get_option_chain(request)
        except Exception as e:
            logger.warning(f"[Observer] Chain fetch failed for {ticker}: {e}")
            return {}

    async def stop(self):
        for ticker in list(self._tasks):
            self.unwatch(ticker)
