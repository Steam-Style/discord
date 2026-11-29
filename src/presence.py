"""
Keeps the bot shown as online. Discord only shows a bot online while it holds a gateway connection, which the bot
doesn't otherwise need, since commands come over HTTP and the feeds post through Discord's HTTP API. The connection
asks for no events and caches nothing, so it costs very little.
"""

import logging

import discord

logger = logging.getLogger(__name__)

UNNEEDED = ("voice will NOT be supported", "Guilds intent seems to be disabled")


class Unneeded(logging.Filter):
    """
    Leaves out discord.py's warnings about voice support and the guilds intent, since this connection uses neither.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(text in message for text in UNNEEDED)


for name in ("discord.client", "discord.state"):
    logging.getLogger(name).addFilter(Unneeded())


class Presence:
    """
    A gateway connection that only says the bot is online, with a custom status. Discord's member list leaves the verb
    out of a "watching" activity, while a custom status shows exactly as written. discord.py keeps the connection
    alive, reconnecting and resuming on its own.
    """

    def __init__(self, token: str) -> None:
        self.token = token
        self.client = discord.Client(
            intents=discord.Intents.none(),
            status=discord.Status.online,
            activity=discord.CustomActivity("Watching the Points Shop"),
            max_messages=None,
            member_cache_flags=discord.MemberCacheFlags.none(),
            chunk_guilds_at_startup=False,
        )

    async def run(self) -> None:
        """
        Connects and stays connected until the bot stops. A refused token or a lasting failure only makes the bot
        show as offline, so it's logged and commands and feeds go on.
        """
        try:
            await self.client.start(self.token)
        except discord.LoginFailure:
            logger.error("Discord refused the bot token, so the bot shows as offline")
        except Exception:
            logger.exception("The gateway connection stopped, so the bot shows as offline")

    async def close(self) -> None:
        """
        Disconnects, so the bot shows as offline straight away instead of after a timeout.
        """
        await self.client.close()
