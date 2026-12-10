"""
Posts new items to the server's feed channels and publishes them to the servers that follow those channels.

Each check asks the API for the items it found since the last check, queues the ones worth announcing for each feed,
then posts one message per feed. Discord lets a channel publish only 10 messages an hour, so one message holds
everything waiting, with one embed per game, or per item for free items.
"""

import asyncio
import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

import collage
from config import settings
from discord_api import Discord, DiscordError
from items import (
    BLUE,
    CATEGORIES,
    app_url,
    capitalized,
    escape,
    game_name,
    image_url,
    is_adult,
    item_url,
    kind,
    points,
    price_range,
    shorten,
)
from steam_style import SteamStyle
from storage import Store, now

OVERLAP = timedelta(hours=1)
PUBLISH_WITHIN = timedelta(days=1)
MAX_EMBEDS = 10
MAX_OVERFLOW_TEXT = 3000
CURSOR = "cursor"

logger = logging.getLogger(__name__)


def channels() -> dict[str, str]:
    """
    Each feed that has a channel set, with its channel.
    """
    feeds = {
        "new": settings.NEW_ITEMS_CHANNEL_ID,
        "event": settings.EVENT_ITEMS_CHANNEL_ID,
        "free": settings.FREE_ITEMS_CHANNEL_ID,
    }
    return {feed: channel for feed, channel in feeds.items() if channel}


def feeds_for(item: dict[str, Any]) -> list[str]:
    """
    The feeds an item belongs in: every item in new, Steam's sale and event items in event, and free ones in free.
    """
    feeds = ["new"]
    if (item.get("app") or {}).get("type") == "Config":
        feeds.append("event")
    if item["item"].get("point_cost") == 0:
        feeds.append("free")
    return feeds


def released_at(timestamps: dict[str, Any]) -> datetime | None:
    """
    About when an item came out: the latest of when it goes on sale, was created and was last changed. Developers
    often upload items privately weeks before releasing them, and Steam changes an item when it goes public, so the
    creation time alone would make most new items look old.
    """
    times = [
        datetime.fromisoformat(value)
        for key in ("available_at", "created_at", "updated_at")
        if (value := timestamps.get(key))
    ]
    return max(times, default=None)


def announceable(item: dict[str, Any], now_time: datetime) -> bool:
    """
    Whether to announce an item: shown on the site, not from an adult game, still sold, and released lately. Only items
    Steam Style found recently get here, so an old item that was only just found stays out because its times are old.
    """
    details = item["item"]
    if details.get("category") not in CATEGORIES or not details.get("available", True) or is_adult(item):
        return False
    released = released_at(item.get("timestamps") or {})
    return released is None or now_time - released <= timedelta(days=settings.ANNOUNCE_WITHIN_DAYS)


async def run(store: Store, api: SteamStyle, discord: Discord) -> None:
    """
    Checks for new items now and then, for as long as the bot runs.
    """
    feeds = channels()
    if not settings.DISCORD_BOT_TOKEN or not feeds:
        logger.info("Feeds are off, set the bot token and at least one channel to post new items")
        return

    async with httpx.AsyncClient(headers={"User-Agent": "steam-style-discord"}) as downloads:
        while True:
            try:
                await check(store, api, discord, downloads, feeds)
            except Exception:
                logger.exception("Checking for new items failed")
            await asyncio.sleep(settings.FEED_INTERVAL_SECONDS)


async def check(
    store: Store, api: SteamStyle, discord: Discord, downloads: httpx.AsyncClient, feeds: dict[str, str],
) -> None:
    """
    Queues what's new, posts each feed's queue and publishes what wasn't published yet. The first check only notes
    the time, so the first posts are of items released after the bot started.
    """
    cursor = store.get_state(CURSOR)
    if cursor is None:
        store.set_state(CURSOR, now())
        logger.info("Feeds start from now")
        return

    since = datetime.fromisoformat(cursor) - OVERLAP
    items = await api.added_since(since.isoformat(timespec="seconds").replace("+00:00", "Z"))
    now_time = datetime.now(UTC)
    latest = cursor
    queued = 0

    for item in items:
        added_at = (item.get("timestamps") or {}).get("added_at")
        if added_at and added_at > latest:
            latest = added_at
        if announceable(item, now_time):
            queued += store.add_pending(item, [feed for feed in feeds_for(item) if feed in feeds])

    store.set_state(CURSOR, latest)
    if queued:
        logger.info("Queued %d new announcements", queued)

    for feed, channel in feeds.items():
        await post(store, discord, downloads, feed, channel)
    await publish(store, discord)


async def post(store: Store, discord: Discord, downloads: httpx.AsyncClient, feed: str, channel: str) -> None:
    """
    Posts everything waiting in a feed as one message. Items Discord refuses are marked failed, and items that
    couldn't be sent for another reason wait for the next check.
    """
    items = store.pending(feed)
    if not items:
        return

    payload, files = await (free_message(items) if feed == "free" else games_message(items, downloads))
    item_ids = [int(item["item"]["id"]) for item in items]

    try:
        message = await discord.create_message(channel, payload, files)
    except DiscordError as error:
        if error.status != httpx.codes.TOO_MANY_REQUESTS and error.status < httpx.codes.INTERNAL_SERVER_ERROR:
            store.mark(feed, item_ids, "failed")
            logger.error("Discord refused the %s feed's message: %s", feed, error)
        else:
            logger.warning("Could not post the %s feed's message: %s", feed, error)
        return
    except httpx.HTTPError as error:
        logger.warning("Could not post the %s feed's message: %s", feed, error)
        return

    store.mark(feed, item_ids, "posted", message["id"])
    store.add_message(message["id"], channel)
    logger.info("Posted %d items to the %s feed", len(items), feed)


async def publish(store: Store, discord: Discord) -> None:
    """
    Publishes posted messages to the servers following their channel. When the hourly limit is reached, the rest wait
    for the next check. A message that can't be published, like one in a channel that isn't an announcement channel,
    isn't tried again.
    """
    for message_id, channel in store.unpublished(PUBLISH_WITHIN):
        try:
            await discord.crosspost(channel, message_id)
        except DiscordError as error:
            if error.status == httpx.codes.TOO_MANY_REQUESTS:
                logger.info("Publishing is rate limited for %.0f seconds", error.retry_after or 0)
                return
            if error.status >= httpx.codes.INTERNAL_SERVER_ERROR:
                logger.warning("Could not publish message %s: %s", message_id, error)
                continue
            logger.warning("Message %s can't be published: %s", message_id, error)
        except httpx.HTTPError as error:
            logger.warning("Could not publish message %s: %s", message_id, error)
            continue
        store.mark_published(message_id)


async def games_message(
    items: list[dict[str, Any]], downloads: httpx.AsyncClient,
) -> tuple[dict[str, Any], list[tuple[str, bytes, str]]]:
    """
    A message with one embed per game, each with a picture of its new items. Past 10 games, the last embed lists the
    rest by name. The pictures are made one at a time, since the bot has little memory.
    """
    games: dict[int | None, list[dict[str, Any]]] = {}
    for item in items:
        games.setdefault((item.get("app") or {}).get("id"), []).append(item)

    groups = sorted(games.values(), key=len, reverse=True)
    shown = groups if len(groups) <= MAX_EMBEDS else groups[: MAX_EMBEDS - 1]
    pictures = [
        await collage.build(downloads, [url for item in group if (url := image_url(item))]) for group in shown
    ]

    embeds: list[dict[str, Any]] = []
    files: list[tuple[str, bytes, str]] = []
    for index, (group, picture) in enumerate(zip(shown, pictures, strict=True)):
        embed = game_embed(group)
        if picture:
            name = f"items-{index}.jpg"
            embed["image"] = {"url": f"attachment://{name}"}
            files.append((name, picture, "image/jpeg"))
        embeds.append(embed)
    if len(shown) < len(groups):
        embeds.append(overflow_embed(groups[len(shown):]))

    if len(groups) == 1:
        content = f"{len(items)} new {'item' if len(items) == 1 else 'items'} from {escape(game_name(groups[0][0]))}"
    else:
        content = f"{len(items)} new items from {len(groups)} games"
    return {"content": content, "embeds": embeds, "allowed_mentions": {"parse": []}}, files


def game_embed(group: list[dict[str, Any]]) -> dict[str, Any]:
    """
    One game's new items: how many of each kind and what they cost, linking to the game's items on the site.
    """
    app = group[0].get("app") or {}
    counts = Counter(item["item"].get("category") for item in group)
    kinds = " · ".join(f"{count} {kind(category, count)}" for category, count in counts.most_common())
    costs = [item["item"].get("point_cost") or 0 for item in group]
    return {
        "title": shorten(game_name(group[0]), 256),
        "url": app_url(app.get("id")),
        "description": f"{kinds}\n{price_range(costs)}",
        "color": BLUE,
    }


def overflow_embed(groups: list[list[dict[str, Any]]]) -> dict[str, Any]:
    """
    The games that didn't get an embed of their own, by name.
    """
    lines: list[str] = []
    length = 0
    for group in groups:
        app = group[0].get("app") or {}
        line = f"[{escape(game_name(group[0]))}]({app_url(app.get('id'))}): {len(group)} items"
        length += len(line) + 1
        if length > MAX_OVERFLOW_TEXT:
            break
        lines.append(line)
    return {"title": f"And {len(groups)} more games", "description": "\n".join(lines), "color": BLUE}


async def free_message(items: list[dict[str, Any]]) -> tuple[dict[str, Any], list[tuple[str, bytes, str]]]:
    """
    A message with one embed per free item, linking to where it's claimed. Past 10 items, the last embed lists the
    rest by name.
    """
    shown = items if len(items) <= MAX_EMBEDS else items[: MAX_EMBEDS - 1]
    embeds = [free_embed(item) for item in shown]
    if len(shown) < len(items):
        rest = items[len(shown):]
        lines = [f"[{escape(item['item'].get('name') or 'Item')}]({item_url(item)})" for item in rest]
        embeds.append({
            "title": f"And {len(rest)} more",
            "description": shorten("\n".join(lines), MAX_OVERFLOW_TEXT),
            "color": BLUE,
        })

    if len(items) == 1:
        content = f"Free to claim: {escape(items[0]['item'].get('name') or 'a new item')}"
    else:
        content = f"{len(items)} free items to claim"
    return {"content": content, "embeds": embeds, "allowed_mentions": {"parse": []}}, []


def free_embed(item: dict[str, Any]) -> dict[str, Any]:
    """
    One free item: its picture, its game, and links to claim it and to see it on the site.
    """
    details = item["item"]
    app = item.get("app") or {}
    claim = ((item.get("urls") or {}).get("points_shop") or {}).get("item") or item_url(item)
    description = (
        f"{capitalized(kind(details.get('category') or ''))} from "
        f"[{escape(game_name(item))}]({app_url(app.get('id'))}) · {points(details.get('point_cost'))}\n"
        f"[See it on Steam Style]({item_url(item)})"
    )
    embed: dict[str, Any] = {
        "title": shorten(details.get("name") or "Item", 256),
        "url": claim,
        "description": description,
        "color": BLUE,
    }
    if picture := image_url(item):
        embed["image"] = {"url": picture}
    return embed
