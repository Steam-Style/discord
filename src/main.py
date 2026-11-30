"""
The Steam Style Discord bot: slash commands answered over HTTP, and feeds of new items for the community server.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from functools import cache
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from litestar import Litestar, Request, Response, get, post
from litestar.background_tasks import BackgroundTask

import commands
import feeds
from config import settings
from discord_api import Discord
from presence import Presence
from steam_style import SteamStyle
from storage import Store

PING, APPLICATION_COMMAND = 1, 2
PONG, DEFERRED_REPLY = 1, 5

logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(asctime)s - %(name)s - %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)
MAX_REQUEST_AGE_SECONDS = 300

api = SteamStyle(settings.API_URL)
discord = Discord(settings.DISCORD_API_URL, settings.DISCORD_BOT_TOKEN, settings.DISCORD_APPLICATION_ID)
cooldown = commands.Cooldown()


@cache
def public_key() -> Ed25519PublicKey | None:
    """
    The app's public key from the Developer Portal, which Discord's requests are signed with.
    """
    try:
        return Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings.DISCORD_PUBLIC_KEY))
    except ValueError:
        logger.exception("DISCORD_PUBLIC_KEY isn't a valid key, so no commands can be answered")
        return None


def is_from_discord(request: Request, body: bytes) -> bool:
    """
    Whether a request was signed by Discord recently. Discord sends unsigned requests on purpose to check that they're
    refused, and old ones are refused too so a copied request can't be sent again later.
    """
    key = public_key()
    signature = request.headers.get("X-Signature-Ed25519", "")
    timestamp = request.headers.get("X-Signature-Timestamp", "")
    if key is None or not signature or not timestamp:
        return False
    try:
        key.verify(bytes.fromhex(signature), timestamp.encode() + body)
        return abs(time.time() - int(timestamp)) <= MAX_REQUEST_AGE_SECONDS
    except (ValueError, InvalidSignature):
        return False


@get("/", include_in_schema=False)
async def index() -> dict[str, str]:
    """
    Says the bot is running, for health checks.
    """
    return {"status": "ok"}


@post("/interactions", status_code=200, include_in_schema=False)
async def interactions(request: Request) -> Response[dict[str, Any]]:
    """
    Where Discord sends commands. Each command gets a deferred response straight away, since Discord waits only 3
    seconds, and the reply is filled in once it's ready.
    """
    body = await request.body()
    if not is_from_discord(request, body):
        return Response({"error": "invalid request signature"}, status_code=401)

    interaction = json.loads(body)
    if interaction.get("type") == PING:
        return Response({"type": PONG})
    if interaction.get("type") != APPLICATION_COMMAND:
        return Response({"error": "unsupported interaction"}, status_code=400)

    user = (interaction.get("member") or {}).get("user") or interaction.get("user") or {}
    if not cooldown.allow(str(user.get("id"))):
        return Response(commands.busy_reply())
    return Response({"type": DEFERRED_REPLY}, background=BackgroundTask(reply, interaction))


async def reply(interaction: dict[str, Any]) -> None:
    """
    Works out a command's reply and fills it in, or says something went wrong.
    """
    name = (interaction.get("data") or {}).get("name")
    try:
        payload = await commands.answer(api, interaction)
    except Exception:
        logger.exception("Answering /%s failed", name)
        payload = commands.text_reply("Something went wrong, try again in a moment.")
    try:
        await discord.edit_reply(interaction["token"], payload)
    except Exception:
        logger.exception("Sending the reply to /%s failed", name)


@asynccontextmanager
async def lifespan(_: Litestar) -> AsyncIterator[None]:
    """
    Registers the commands and starts the feeds, then closes everything when the bot stops.
    """
    if settings.DISCORD_BOT_TOKEN and settings.DISCORD_APPLICATION_ID:
        try:
            await discord.set_commands(commands.COMMANDS)
            logger.info("Registered %d commands", len(commands.COMMANDS))
        except Exception:
            logger.exception("Registering the commands failed")

    store = Store(settings.DATABASE_PATH)
    tasks = [asyncio.create_task(feeds.run(store, api, discord))]
    presence = Presence(settings.DISCORD_BOT_TOKEN) if settings.DISCORD_BOT_TOKEN else None
    if presence:
        tasks.append(asyncio.create_task(presence.run()))
    try:
        yield
    finally:
        if presence:
            await presence.close()
        for task in tasks:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await api.client.aclose()
        await discord.client.aclose()


app = Litestar(route_handlers=[index, interactions], lifespan=[lifespan])
