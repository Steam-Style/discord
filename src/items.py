"""
How items are named, priced and linked in Discord messages.
"""

from typing import Any
from urllib.parse import urlencode

from config import settings

BLUE = 0x1A9FFF
ADULT_DESCRIPTORS = frozenset({3, 4})

CATEGORIES: dict[str, tuple[str, str, str]] = {
    "profile backgrounds": ("Backgrounds", "profile background", "profile backgrounds"),
    "mini-profile backgrounds": ("Mini-profiles", "mini-profile background", "mini-profile backgrounds"),
    "avatars": ("Avatars", "avatar", "avatars"),
    "avatar frames": ("Frames", "avatar frame", "avatar frames"),
    "game profiles": ("Game profiles", "game profile", "game profiles"),
    "emoticons": ("Emoticons", "emoticon", "emoticons"),
    "animated stickers": ("Stickers", "sticker", "stickers"),
    "chat effects": ("Chat effects", "chat effect", "chat effects"),
    "steam deck keyboards": ("Deck keyboards", "Steam Deck keyboard", "Steam Deck keyboards"),
    "steam startup movies": ("Startup movies", "startup movie", "startup movies"),
}
"""The categories the site shows, with their short name, and their name for one item and for several"""

MARKDOWN = str.maketrans({character: f"\\{character}" for character in "\\*_~`|>[]"})


def kind(category: str, count: int = 1) -> str:
    """
    What a number of items of a category are called, like emoticon or emoticons.
    """
    _, one, several = CATEGORIES.get(category, ("Items", "item", "items"))
    return one if count == 1 else several


def capitalized(text: str) -> str:
    """
    Text starting with a capital letter, leaving the rest as it is.
    """
    return text[:1].upper() + text[1:]


def points(cost: int | None) -> str:
    """
    A price in points, or Free.
    """
    if not cost:
        return "Free"
    return f"{cost:,} points"


def price_range(costs: list[int]) -> str:
    """
    The prices of several items, like 100 to 3,000 points.
    """
    low, high = min(costs), max(costs)
    if high == 0:
        return "Free"
    if low == high:
        return f"{points(low)} each" if len(costs) > 1 else points(low)
    return f"{'Free' if low == 0 else f'{low:,}'} to {high:,} points"


def image_url(item: dict[str, Any]) -> str | None:
    """
    The item's picture, or for a game profile its background's.
    """
    images = item["item"]["assets"]["images"]
    if images.get("large") or images.get("small"):
        return images.get("large") or images.get("small")
    background = ((item.get("profile") or {}).get("background") or {}).get("images") or {}
    return background.get("large") or background.get("small")


def item_url(item: dict[str, Any]) -> str:
    """
    The item's page on Steam Style.
    """
    return f"{settings.SITE_URL}/item/{item['item']['id']}"


def app_url(app_id: int | None) -> str:
    """
    A game's newest items on Steam Style.
    """
    if app_id is None:
        return settings.SITE_URL
    return f"{settings.SITE_URL}/?{urlencode({'app': app_id, 'sort': 'newest'})}"


def game_name(item: dict[str, Any]) -> str:
    """
    The name of the item's game, without the stray spaces some have on Steam.
    """
    return ((item.get("app") or {}).get("name") or "Steam").strip()


def is_adult(item: dict[str, Any]) -> bool:
    """
    Whether Steam marks the item's game as adult only or with frequent nudity, when the item says.
    """
    descriptors = (item.get("app") or {}).get("content_descriptors") or []
    return bool(ADULT_DESCRIPTORS.intersection(descriptors))


def escape(text: str) -> str:
    """
    Text with Discord's markdown characters escaped, so names show as written.
    """
    return text.translate(MARKDOWN)


def shorten(text: str, length: int) -> str:
    """
    Text cut to a length, ending in an ellipsis when it was cut.
    """
    return text if len(text) <= length else text[: length - 1].rstrip() + "…"
