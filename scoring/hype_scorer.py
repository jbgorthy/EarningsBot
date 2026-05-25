"""
Hype scoring engine.

Combines signals from all collectors into a single composite score (1–100)
for each ticker. The key insight: raw mention volume is misleading because
large-cap stocks (NVDA, TSLA, etc.) are *always* heavily discussed. What
matters is the *relative increase* — how much more buzz a stock is getting
now compared to its baseline. A small-cap going from 5 to 50 mentions/hour
is far more significant than NVDA going from 500 to 550.

Each source score is driven primarily by velocity (acceleration of mentions)
rather than raw volume, and market cap is used as a dampening factor —
larger companies need proportionally larger spikes to score high.
"""

import logging
import math

logger = logging.getLogger(__name__)

# ── Weights (must sum to 1.0) ──
W_REDDIT = 0.40
W_STOCKTWITS = 0.20
W_TWITTER = 0.20
W_GTRENDS = 0.20

# ── Velocity thresholds ──
# A velocity at or above the cap scores 100 on that source (before market cap dampening).
REDDIT_VELOCITY_CAP = 10.0        # mentions/hour acceleration
STOCKTWITS_COUNT_CAP = 100        # messages in window
TWITTER_VELOCITY_CAP = 8.0        # mentions/hour acceleration
GTRENDS_SPIKE_CAP = 3.0           # spike_ratio (current / avg)

# ── Market cap dampening ──
# Stocks above this cap get their score dampened. The idea: a mega-cap stock
# with high raw volume is not "hyped" — it's just always in the news.
# Dampening is logarithmic so it's gradual, not a cliff.
MCAP_DAMPEN_FLOOR = 2_000_000_000    # 2B — no dampening below this
MCAP_DAMPEN_CEILING = 500_000_000_000  # 500B — max dampening at this level
MIN_DAMPEN_FACTOR = 0.3               # mega-caps can still score, just harder


def score_ticker(
    ticker: str,
    reddit: dict = None,
    stocktwits: dict = None,
    twitter: dict = None,
    gtrends: dict = None,
    market_cap: float = None,
) -> dict:
    """Compute composite hype score (1–100) for a single ticker.

    Each source dict is the output from its respective collector.
    Missing sources are excluded from the weighted average.
    Market cap dampens scores for large/mega-cap stocks.
    """
    reddit = reddit or {}
    stocktwits = stocktwits or {}
    twitter = twitter or {}
    gtrends = gtrends or {}

    reddit_score = _score_reddit(reddit)
    stocktwits_score = _score_stocktwits(stocktwits)
    twitter_score = _score_twitter(twitter)
    gtrends_score = _score_gtrends(gtrends)

    active_weight = 0.0
    weighted_sum = 0.0

    for score, weight in [
        (reddit_score, W_REDDIT),
        (stocktwits_score, W_STOCKTWITS),
        (twitter_score, W_TWITTER),
        (gtrends_score, W_GTRENDS),
    ]:
        if score is not None:
            weighted_sum += score * weight
            active_weight += weight

    raw_composite = weighted_sum / active_weight if active_weight > 0 else 0.0

    dampen = _market_cap_dampen(market_cap)
    composite = round(raw_composite * dampen)
    composite = max(1, min(100, composite)) if raw_composite > 0 else 1

    result = {
        "ticker": ticker,
        "reddit_score": round(reddit_score or 0.0),
        "stocktwits_score": round(stocktwits_score or 0.0),
        "twitter_score": round(twitter_score or 0.0),
        "gtrends_score": round(gtrends_score or 0.0),
        "composite_score": composite,
        "market_cap_dampen": round(dampen, 3),
        "reddit_mentions": reddit.get("count", 0),
        "stocktwits_mentions": stocktwits.get("count", 0),
        "twitter_mentions": twitter.get("count", 0),
    }

    logger.info(
        f"[HypeScorer] {ticker}: composite={composite} "
        f"(r={result['reddit_score']} st={result['stocktwits_score']} "
        f"tw={result['twitter_score']} gt={result['gtrends_score']} "
        f"dampen={dampen:.2f})"
    )
    return result


def _market_cap_dampen(market_cap: float = None) -> float:
    """Logarithmic dampening factor based on market cap.

    Returns 1.0 for small/mid-caps, scaling down to MIN_DAMPEN_FACTOR
    for mega-caps. This means a mega-cap needs ~3x the hype signal of a
    small-cap to get the same score.
    """
    if market_cap is None or market_cap <= MCAP_DAMPEN_FLOOR:
        return 1.0
    if market_cap >= MCAP_DAMPEN_CEILING:
        return MIN_DAMPEN_FACTOR

    log_range = math.log(MCAP_DAMPEN_CEILING / MCAP_DAMPEN_FLOOR)
    log_pos = math.log(market_cap / MCAP_DAMPEN_FLOOR)
    t = log_pos / log_range  # 0 at floor, 1 at ceiling

    return 1.0 - t * (1.0 - MIN_DAMPEN_FACTOR)


def _score_reddit(data: dict):
    """Score based on mention velocity (acceleration). Raw volume is secondary."""
    if not data or data.get("count", 0) == 0:
        return None
    velocity = max(data.get("velocity", 0), 0)
    velocity_norm = min(velocity / REDDIT_VELOCITY_CAP, 1.0)
    return round(velocity_norm * 100, 1)


def _score_stocktwits(data: dict):
    if not data or data.get("count", 0) == 0:
        return None
    count_norm = min(data.get("count", 0) / STOCKTWITS_COUNT_CAP, 1.0)
    sentiment = data.get("sentiment_ratio", 0.5)
    sentiment_boost = max(sentiment - 0.5, 0) * 2
    return round((0.5 * count_norm + 0.5 * sentiment_boost) * 100, 1)


def _score_twitter(data: dict):
    """Score based on cashtag mention velocity."""
    if not data or data.get("count", 0) == 0:
        return None
    velocity = max(data.get("velocity", 0), 0)
    velocity_norm = min(velocity / TWITTER_VELOCITY_CAP, 1.0)
    return round(velocity_norm * 100, 1)


def _score_gtrends(data: dict):
    if not data:
        return None
    spike = data.get("spike_ratio", 0)
    if spike <= 0:
        return None
    return round(min(spike / GTRENDS_SPIKE_CAP, 1.0) * 100, 1)
