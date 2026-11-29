"""
The Steam Style API, which answers everything the bot shows.
"""

from typing import Any

import httpx

ADDED_PAGE_SIZE = 500


class SteamStyle:
    """
    A small client for the public API.
    """

    def __init__(self, base_url: str) -> None:
        self.client = httpx.AsyncClient(
            base_url=base_url, timeout=30, headers={"User-Agent": "steam-style-discord"})

    async def search(self, params: list[tuple[str, str | int | bool]]) -> list[dict[str, Any]]:
        """
        Searches or browses items, with the same parameters as `/search`.
        """
        response = await self.client.get("/search", params=[(key, _param(value)) for key, value in params])
        response.raise_for_status()
        return response.json()["results"]

    async def count(self, params: list[tuple[str, str | int | bool]]) -> int:
        """
        How many items pass the filters, with the same parameters as `/search/count`.
        """
        response = await self.client.get("/search/count", params=[(key, _param(value)) for key, value in params])
        response.raise_for_status()
        return int(response.json()["total"])

    async def item(self, item_id: int) -> dict[str, Any] | None:
        """
        One item, or None when it doesn't exist.
        """
        response = await self.client.get(f"/item/{item_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        response.raise_for_status()
        return response.json()

    async def category_rank(self, item_id: int) -> int | None:
        """
        The item's latest place in its category in the Points Shop's popular order, or None.
        """
        response = await self.client.get(f"/item/{item_id}/popularity")
        response.raise_for_status()
        days = response.json()["days"]
        return days[-1]["category_rank"] if days else None

    async def added_since(self, since: str) -> list[dict[str, Any]]:
        """
        Every item Steam Style found at or after the given time.
        """
        items: list[dict[str, Any]] = []
        cursor: int | None = None

        while True:
            params: dict[str, str | int] = {"since": since, "limit": ADDED_PAGE_SIZE}
            if cursor is not None:
                params["cursor"] = cursor
            response = await self.client.get("/items/added", params=params)
            response.raise_for_status()
            page = response.json()
            items.extend(page["items"])
            cursor = page["next_cursor"]
            if cursor is None:
                return items


def _param(value: str | int | bool) -> str:
    """
    A query parameter as the API reads it, with booleans as true and false.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
