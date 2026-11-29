"""
The bot's settings, read from the environment.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """
    Without the bot token nothing is sent to Discord, and a feed without a channel is off.
    """

    DISCORD_APPLICATION_ID: str = ""
    DISCORD_PUBLIC_KEY: str = ""
    DISCORD_BOT_TOKEN: str = ""
    DISCORD_API_URL: str = "https://discord.com/api/v10"

    NEW_ITEMS_CHANNEL_ID: str = ""
    EVENT_ITEMS_CHANNEL_ID: str = ""
    FREE_ITEMS_CHANNEL_ID: str = ""

    API_URL: str = "https://api.steam.style"
    SITE_URL: str = "https://steam.style"
    DATABASE_PATH: str = "/data/discord.sqlite3"

    FEED_INTERVAL_SECONDS: int = 900
    ANNOUNCE_WITHIN_DAYS: int = 3


settings = Settings()
