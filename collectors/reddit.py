"""
Reddit mention collector.

Uses PRAW (async wrapper) to scan configured subreddits for ticker mentions.
Measures both raw mention count and mention velocity (acceleration) over
the lookback window.
"""

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import asyncpraw

from common.secrets import get_keychain_secret

logger = logging.getLogger(__name__)

# ── Parameters ──
DEFAULT_SUBREDDITS = ["wallstreetbets", "options", "stocks", "smallstreetbets"]
LOOKBACK_HOURS = 72
POST_LIMIT = 500

TICKER_PATTERN = re.compile(r"\$([A-Z]{1,5})\b")
BARE_TICKER_PATTERN = re.compile(r"\b([A-Z]{2,5})\b")

COMMON_WORDS = {
    "I", "A", "AM", "AN", "AS", "AT", "BE", "BY", "DO", "GO", "IF", "IN",
    "IS", "IT", "ME", "MY", "NO", "OF", "OK", "ON", "OR", "SO", "TO", "UP",
    "US", "WE", "DD", "EPS", "CEO", "CFO", "IPO", "SEC", "ETF", "ITM", "OTM",
    "ATM", "IV", "DTE", "FD", "YOLO", "HODL", "WSB", "IMO", "LMAO", "LOL",
    "OP", "TL", "DR", "TLDR", "EDIT", "PM", "THE", "AND", "FOR", "ARE",
    "NOT", "YOU", "ALL", "CAN", "HER", "WAS", "ONE", "OUR", "OUT", "HAS",
    "HIS", "HOW", "ITS", "LET", "MAY", "NEW", "NOW", "OLD", "SEE", "WAY",
    "WHO", "DID", "GET", "HIM", "GOT", "SAY", "SHE", "TOO", "USE",
    "AI", "GDP", "CPI", "FED", "RIP", "BUY", "PUT", "ANY", "BAD", "BIG",
    "RED", "RUN", "TOP", "LOW", "HIGH", "LONG", "BEAR", "BULL", "CALL",
    "GAIN", "LOSS", "PUMP", "DUMP", "RISK", "SELL", "PUTS", "CASH", "DEBT",
    "HOLD", "JUST", "LIKE", "MADE", "MAKE", "MUCH", "PLAY", "TAKE", "THAT",
    "THAN", "THEM", "THIS", "VERY", "WANT", "WEEK", "WHAT", "WHEN", "WILL",
    "WITH", "BEEN", "SOME", "TIME", "THEY", "FROM", "HAVE", "BEEN", "OVER",
    "ONLY", "YOUR", "INTO", "MOST", "THEN", "ALSO", "BACK", "EVEN", "GOOD",
    "WELL", "MORE", "HERE",
}


class RedditCollector:

    def __init__(self, subreddits: Optional[list[str]] = None):
        self._subreddits = subreddits or DEFAULT_SUBREDDITS
        self._reddit: Optional[asyncpraw.Reddit] = None

    async def _ensure_client(self):
        if self._reddit is not None:
            return
        client_id = get_keychain_secret("REDDIT", "CLIENT_ID", None)
        client_secret = get_keychain_secret("REDDIT", "CLIENT_SECRET", None)
        if not client_id or not client_secret:
            logger.warning("[Reddit] Credentials not found in keychain — collector disabled")
            return
        self._reddit = asyncpraw.Reddit(
            client_id=client_id,
            client_secret=client_secret,
            user_agent="EarningsBot/1.0",
        )

    async def collect(self, target_tickers: list[str],
                      lookback_hours: int = LOOKBACK_HOURS) -> dict[str, dict]:
        """Count mentions of target tickers across subreddits.

        Returns {ticker: {"count": int, "velocity": float, "posts": int}}
        where velocity = mentions per hour in the most recent lookback_hours / 2
              minus mentions per hour in the older half.
        """
        await self._ensure_client()
        if not self._reddit:
            return {}

        target_set = {t.upper() for t in target_tickers}
        cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
        midpoint = datetime.now(timezone.utc) - timedelta(hours=lookback_hours / 2)

        counts_recent: dict[str, int] = {t: 0 for t in target_set}
        counts_older: dict[str, int] = {t: 0 for t in target_set}
        post_counts: dict[str, int] = {t: 0 for t in target_set}

        for sub_name in self._subreddits:
            try:
                subreddit = await self._reddit.subreddit(sub_name)
                async for post in subreddit.new(limit=POST_LIMIT):
                    created = datetime.fromtimestamp(post.created_utc, tz=timezone.utc)
                    if created < cutoff:
                        continue
                    text = f"{post.title} {post.selftext}".upper()
                    found = self._extract_tickers(text, target_set)
                    is_recent = created >= midpoint
                    for ticker in found:
                        if is_recent:
                            counts_recent[ticker] += 1
                        else:
                            counts_older[ticker] += 1
                        post_counts[ticker] += 1
            except Exception as e:
                logger.warning(f"[Reddit] Error scanning r/{sub_name}: {e}")
            await asyncio.sleep(0.5)

        half_window = lookback_hours / 2
        results = {}
        for ticker in target_set:
            total = counts_recent[ticker] + counts_older[ticker]
            if total == 0:
                continue
            recent_rate = counts_recent[ticker] / half_window
            older_rate = counts_older[ticker] / half_window
            velocity = recent_rate - older_rate
            results[ticker] = {
                "count": total,
                "velocity": round(velocity, 4),
                "posts": post_counts[ticker],
            }

        logger.info(f"[Reddit] Scanned {len(self._subreddits)} subs, found mentions for {len(results)} tickers")
        return results

    def _extract_tickers(self, text: str, target_set: set[str]) -> set[str]:
        found = set()
        for match in TICKER_PATTERN.findall(text):
            if match in target_set:
                found.add(match)
        for match in BARE_TICKER_PATTERN.findall(text):
            if match in target_set and match not in COMMON_WORDS:
                found.add(match)
        return found

    async def close(self):
        if self._reddit:
            await self._reddit.close()
