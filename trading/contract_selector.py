"""
Contract analyzer.

Given a ticker, fetches the options chain from Alpaca and ranks contracts
by spread quality, delta range, distance from current price, and a
theta/vega fair value model. Outputs a ranked list for the user to review —
all purchasing decisions are made manually.
"""

import logging
from dataclasses import dataclass
from typing import Optional

from alpaca.data.historical import OptionHistoricalDataClient
from alpaca.data.requests import OptionChainRequest

logger = logging.getLogger(__name__)

# ── Parameters ──
MAX_SPREAD_PCT = 0.10
TARGET_DELTA_MIN = 0.25
TARGET_DELTA_MAX = 0.45
MAX_STRIKE_DISTANCE_PCT = 0.15


@dataclass
class ContractAnalysis:
    option_symbol: str
    strike: float
    expiry: str
    contract_type: str
    bid: float
    ask: float
    mid: float
    delta: float
    iv: float
    spread_pct: float
    distance_pct: float
    fair_value_score: float
    overall_score: float


class ContractAnalyzer:

    def __init__(self, api_key: str, secret_key: str):
        self._option_client = OptionHistoricalDataClient(api_key, secret_key)

    def analyze(self, ticker: str, underlying_price: float,
                max_budget: float, prefer_calls: bool = True,
                top_n: int = 5) -> list[ContractAnalysis]:
        """Analyze and rank options contracts for a given ticker.

        Returns the top N contracts sorted by overall score.
        """
        chain = self._fetch_chain(ticker)
        if not chain:
            logger.warning(f"[Analyzer] No chain data for {ticker}")
            return []

        candidates = []
        for symbol, snap in chain.items():
            pick = self._evaluate_contract(symbol, snap, underlying_price, max_budget, prefer_calls)
            if pick:
                candidates.append(pick)

        if not candidates:
            logger.warning(f"[Analyzer] No suitable contracts for {ticker} at ${underlying_price:.2f}")
            return []

        candidates.sort(key=lambda c: c.overall_score, reverse=True)
        top = candidates[:top_n]
        logger.info(
            f"[Analyzer] {ticker}: {len(candidates)} viable contracts, top={top[0].option_symbol} "
            f"strike={top[0].strike} mid=${top[0].mid:.2f} score={top[0].overall_score:.3f}"
        )
        return top

    def _evaluate_contract(self, symbol: str, snap, underlying_price: float,
                           max_budget: float, prefer_calls: bool) -> Optional[ContractAnalysis]:
        details = snap.details if hasattr(snap, "details") and snap.details else None
        if not details:
            return None

        contract_type = details.contract_type if details.contract_type else ""
        if prefer_calls and "call" not in str(contract_type).lower():
            return None
        if not prefer_calls and "put" not in str(contract_type).lower():
            return None

        quote = snap.latest_quote if hasattr(snap, "latest_quote") and snap.latest_quote else None
        greeks = snap.greeks if hasattr(snap, "greeks") and snap.greeks else None
        if not quote or not greeks:
            return None

        bid = float(quote.bid_price) if quote.bid_price else 0
        ask = float(quote.ask_price) if quote.ask_price else 0
        if bid <= 0 or ask <= 0:
            return None
        mid = (bid + ask) / 2

        if mid * 100 > max_budget:
            return None

        spread_pct = (ask - bid) / mid if mid > 0 else 1.0
        if spread_pct > MAX_SPREAD_PCT:
            return None

        delta = float(greeks.delta) if greeks.delta else 0
        if not (TARGET_DELTA_MIN <= abs(delta) <= TARGET_DELTA_MAX):
            return None

        strike = float(details.strike_price) if details.strike_price else 0
        distance_pct = abs(strike - underlying_price) / underlying_price if underlying_price > 0 else 1.0
        if distance_pct > MAX_STRIKE_DISTANCE_PCT:
            return None

        iv = float(snap.implied_volatility) if hasattr(snap, "implied_volatility") and snap.implied_volatility else 0

        spread_score = 1.0 - (spread_pct / MAX_SPREAD_PCT)
        delta_score = 1.0 - abs(abs(delta) - 0.35) / 0.10
        distance_score = 1.0 - (distance_pct / MAX_STRIKE_DISTANCE_PCT)
        fair_value_score = self._fair_value_score(snap)

        overall = (
            0.30 * spread_score +
            0.20 * delta_score +
            0.20 * distance_score +
            0.30 * fair_value_score
        )

        return ContractAnalysis(
            option_symbol=symbol,
            strike=strike,
            expiry=str(details.expiration_date) if details.expiration_date else "",
            contract_type=str(contract_type),
            bid=bid,
            ask=ask,
            mid=mid,
            delta=delta,
            iv=iv,
            spread_pct=round(spread_pct, 4),
            distance_pct=round(distance_pct, 4),
            fair_value_score=round(fair_value_score, 4),
            overall_score=round(overall, 4),
        )

    def _fair_value_score(self, snap) -> float:
        """Score how fairly priced this contract is relative to its IV.

        Contracts with low theta burn and high vega benefit more from IV expansion.
        """
        greeks = snap.greeks if hasattr(snap, "greeks") and snap.greeks else None
        if not greeks:
            return 0.5

        theta = float(greeks.theta) if greeks.theta else 0
        vega = float(greeks.vega) if greeks.vega else 0

        if abs(theta) > 0 and vega > 0:
            theta_vega_ratio = vega / abs(theta)
            return min(theta_vega_ratio / 5.0, 1.0)
        return 0.5

    def _fetch_chain(self, ticker: str) -> dict:
        request = OptionChainRequest(underlying_symbol=ticker)
        try:
            return self._option_client.get_option_chain(request)
        except Exception as e:
            logger.warning(f"[Analyzer] Chain fetch failed for {ticker}: {e}")
            return {}
