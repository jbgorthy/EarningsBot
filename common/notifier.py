"""Discord notifications via raw HTTP API."""

import logging
from typing import Optional

import aiohttp

DISCORD_API_BASE = "https://discord.com/api/v10"

logger = logging.getLogger(__name__)


class DiscordNotifier:
    """Sends messages to a Discord channel via the HTTP API."""

    def __init__(self, token: Optional[str], channel_id: Optional[str], prefix: str = ""):
        self._token = token
        self._channel_id = channel_id
        self._prefix = prefix
        self._session: Optional[aiohttp.ClientSession] = None

    async def notify(self, message: str):
        """Send a message to the configured channel. No-ops silently if credentials are unset."""
        if self._prefix:
            message = f"[{self._prefix}] {message}"
        logger.info(f"[Discord] {message}")
        if not self._token or not self._channel_id:
            return
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        url = f"{DISCORD_API_BASE}/channels/{self._channel_id}/messages"
        headers = {
            "Authorization": f"Bot {self._token}",
            "Content-Type": "application/json",
        }
        try:
            async with self._session.post(
                url, headers=headers, json={"content": message}
            ) as resp:
                if resp.status not in (200, 201):
                    text = await resp.text()
                    logger.warning(f"Discord notification failed ({resp.status}): {text}")
        except Exception as e:
            logger.warning(f"Discord notification error: {e}")

    async def close(self):
        """Close the underlying HTTP session."""
        if self._session and not self._session.closed:
            await self._session.close()
