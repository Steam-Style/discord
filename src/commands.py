"""
The slash commands, and the replies they get. Replies use Discord's component layout: an image gallery of the items
with their names linked to the site underneath. Adult items are never shown.
"""

import re
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlencode

from config import settings
from items import (
    BLUE,
    CATEGORIES,
    app_url,
    capitalized,
    escape,
    game_name,
    image_url,
    item_url,
    kind,
    points,
    shorten,
)
from steam_style import SteamStyle

COMPONENTS = 1 << 15
EPHEMERAL = 1 << 6
RESULTS = 9
FREE_RESULTS = 10
MAX_QUERY_LENGTH = 200
MAX_NAME_LENGTH = 80
NAME_MATCHES = 10
COOLDOWN_COMMANDS = 5
COOLDOWN_SECONDS = 10.0

ACTION_ROW, BUTTON, TEXT, MEDIA_GALLERY, CONTAINER = 1, 2, 10, 12, 17
LINK_BUTTON = 5
STRING, BOOLEAN = 3, 5
GUILD_INSTALL, USER_INSTALL = 0, 1
GUILD, BOT_DM, PRIVATE_CHANNEL = 0, 1, 2

ITEM_LINKS = (
    re.compile(r"steam\.style/item/(\d+)"),
    re.compile(r"stea\.ms/i/(\d+)"),
    re.compile(r"points/shop/reward/(\d+)"),
    re.compile(r"^\s*(\d+)\s*$"),
)

TYPE_OPTION = {
    "type": STRING,
    "name": "type",
    "description": "Only this kind of item",
    "required": False,
    "choices": [{"name": short, "value": category} for category, (short, _, _) in CATEGORIES.items()],
}

COMMANDS: list[dict[str, Any]] = [
    {
        "name": "find",
        "description": "Search Points Shop items by what they look like",
        "options": [
            {
                "type": STRING,
                "name": "query",
                "description": "What you're looking for, like rainy city at night",
                "required": True,
                "max_length": MAX_QUERY_LENGTH,
            },
            TYPE_OPTION,
            {"type": BOOLEAN, "name": "animated", "description": "Only animated items, or only still ones"},
        ],
    },
    {
        "name": "item",
        "description": "Show one Points Shop item",
        "options": [
            {
                "type": STRING,
                "name": "item",
                "description": "A link to the item, its ID or its name",
                "required": True,
                "max_length": MAX_QUERY_LENGTH,
            },
        ],
    },
    {"name": "new", "description": "The newest Points Shop items", "options": [TYPE_OPTION]},
    {"name": "popular", "description": "The most popular Points Shop items", "options": [TYPE_OPTION]},
    {"name": "free", "description": "Points Shop items you can get for free right now"},
]
for command in COMMANDS:
    command["integration_types"] = [GUILD_INSTALL, USER_INSTALL]
    command["contexts"] = [GUILD, BOT_DM, PRIVATE_CHANNEL]


class Cooldown:
    """
    Lets each person run a few commands in a short time, so nobody can keep the API busy.
    """

    def __init__(self, commands: int = COOLDOWN_COMMANDS, seconds: float = COOLDOWN_SECONDS) -> None:
        self.commands = commands
        self.seconds = seconds
        self.recent: defaultdict[str, deque[float]] = defaultdict(deque)

    def allow(self, user_id: str) -> bool:
        """
        Whether the person may run a command now, counting it if so.
        """
        current = time.monotonic()
        recent = self.recent[user_id]
        while recent and current - recent[0] > self.seconds:
            recent.popleft()
        if len(recent) >= self.commands:
            return False
        recent.append(current)
        if len(self.recent) > 10000:
            active = {key: value for key, value in self.recent.items() if value and current - value[-1] <= self.seconds}
            self.recent = defaultdict(deque, active)
        return True


async def answer(api: SteamStyle, interaction: dict[str, Any]) -> dict[str, Any]:
    """
    The reply to a slash command.
    """
    data = interaction.get("data") or {}
    options = {option["name"]: option.get("value") for option in data.get("options") or []}
    name = data.get("name")

    if name == "find":
        return await find(api, str(options.get("query") or ""), options.get("type"), options.get("animated"))
    if name == "item":
        return await show_item(api, str(options.get("item") or ""))
    if name == "new":
        return await browse(api, "newest", options.get("type"))
    if name == "popular":
        return await browse(api, "popular", options.get("type"))
    if name == "free":
        return await free(api)
    return text_reply("That command isn't known.")


async def find(api: SteamStyle, query: str, category: str | None, animated: bool | None) -> dict[str, Any]:
    """
    Items that look like the query.
    """
    params: list[tuple[str, str | int | bool]] = [("query", query), ("limit", RESULTS), ("adult", False)]
    site: list[tuple[str, str]] = [("q", query)]
    if category in CATEGORIES:
        params.append(("category", category))
        site.append(("category", category))
    if animated is not None:
        params.append(("animated", animated))
        site.append(("animated", "only" if animated else "exclude"))

    results = await api.search(params)
    if not results:
        return text_reply(f"Nothing found for “{escape(query)}”.")
    return results_reply(f"Results for “{escape(shorten(query, 100))}”", results, _site_url(site))


async def browse(api: SteamStyle, sort: str, category: str | None) -> dict[str, Any]:
    """
    The newest or most popular items, of one kind or all.
    """
    params: list[tuple[str, str | int | bool]] = [("sort", sort), ("limit", RESULTS), ("adult", False)]
    site: list[tuple[str, str]] = [("sort", sort)] if sort != "popular" else []
    if category in CATEGORIES:
        params.append(("category", category))
        site.append(("category", category))

    what = kind(category, 2) if category in CATEGORIES else "items"
    title = f"Newest {what}" if sort == "newest" else f"Most popular {what}"
    results = await api.search(params)
    if not results:
        return text_reply("Nothing found.")
    return results_reply(title, results, _site_url(site))


async def free(api: SteamStyle) -> dict[str, Any]:
    """
    The items that cost nothing right now, most popular first.
    """
    results = await api.search([("max_points", 0), ("sort", "popular"), ("limit", FREE_RESULTS), ("adult", False)])
    if not results:
        return text_reply("There are no free items right now.")
    return results_reply("Free items", results, f"{settings.SITE_URL}/free")


async def show_item(api: SteamStyle, value: str) -> dict[str, Any]:
    """
    One item, found by a link, an ID or by searching for the text.
    """
    item: dict[str, Any] | None = None
    for pattern in ITEM_LINKS:
        if match := pattern.search(value):
            item = await api.item(int(match.group(1)))
            break
    else:
        results = await api.search([("query", value), ("limit", NAME_MATCHES), ("adult", False)])
        wanted = value.strip().casefold()
        item = next((result for result in results if (result["item"].get("name") or "").casefold() == wanted), None)
        item = item or (results[0] if results else None)

    if item is None:
        return text_reply("No item found for that.")

    app = item.get("app") or {}
    adult = [("app_id", app.get("id")), ("adult", True), ("include_unavailable", True)]
    if app.get("id") is not None and await api.count(adult) > 0:
        return text_reply("That item is from a game Steam marks as adult, so it isn't shown here.")

    details = item["item"]
    lines = [
        f"### [{escape(shorten(details.get('name') or 'Item', 200))}]({item_url(item)})",
        (
            f"{capitalized(kind(details.get('category') or ''))} from "
            f"[{escape(game_name(item))}]({app_url(app.get('id'))}) · {points(details.get('point_cost'))}"
        ),
    ]
    rank = await api.category_rank(int(details["id"]))
    if rank is not None:
        lines.append(f"#{rank:,} most popular {kind(details.get('category') or '')}")
    if not details.get("available", True):
        lines.append("No longer sold")

    components: list[dict[str, Any]] = [{"type": TEXT, "content": "\n".join(lines)}]
    if picture := image_url(item):
        components.append({"type": MEDIA_GALLERY, "items": [{"media": {"url": picture}}]})
    buttons = [_link_button("Steam Style", item_url(item))]
    if shop := ((item.get("urls") or {}).get("points_shop") or {}).get("item"):
        buttons.append(_link_button("Points Shop", shop))
    components.append({"type": ACTION_ROW, "components": buttons})
    return _reply(components)


def results_reply(title: str, results: list[dict[str, Any]], more_url: str) -> dict[str, Any]:
    """
    A list of items: their pictures as a gallery, then each name linked to its page, its kind and price.
    """
    gallery = [
        {"media": {"url": picture}, "description": shorten(result["item"].get("name") or "Item", 1024)}
        for result in results
        if (picture := image_url(result))
    ]
    lines = [
        f"{index}. [{escape(shorten(result['item'].get('name') or 'Item', MAX_NAME_LENGTH))}]({item_url(result)})"
        f" · {capitalized(kind(result['item'].get('category') or ''))} · {points(result['item'].get('point_cost'))}"
        for index, result in enumerate(results, start=1)
    ]
    components: list[dict[str, Any]] = [{"type": TEXT, "content": f"### {title}"}]
    if gallery:
        components.append({"type": MEDIA_GALLERY, "items": gallery})
    components.append({"type": TEXT, "content": "\n".join(lines)})
    components.append({"type": ACTION_ROW, "components": [_link_button("More on Steam Style", more_url)]})
    return _reply(components)


def text_reply(text: str) -> dict[str, Any]:
    """
    A reply that's only a line of text.
    """
    return _reply([{"type": TEXT, "content": text}])


def busy_reply() -> dict[str, Any]:
    """
    The answer when someone runs commands too quickly, shown only to them.
    """
    return {"type": 4, "data": {"content": "Too many commands at once, try again in a few seconds.", "flags": EPHEMERAL}}


def _reply(components: list[dict[str, Any]]) -> dict[str, Any]:
    """
    A component message in the site's colour, with no mentions.
    """
    return {
        "flags": COMPONENTS,
        "components": [{"type": CONTAINER, "accent_color": BLUE, "components": components}],
        "allowed_mentions": {"parse": []},
    }


def _link_button(label: str, url: str) -> dict[str, Any]:
    """
    A button that opens a link.
    """
    return {"type": BUTTON, "style": LINK_BUTTON, "label": label, "url": url}


def _site_url(params: list[tuple[str, str]]) -> str:
    """
    Explore on the site with these parameters.
    """
    return f"{settings.SITE_URL}/?{urlencode(params)}" if params else settings.SITE_URL
