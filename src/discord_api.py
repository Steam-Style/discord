"""
The parts of Discord's HTTP API the bot uses. Nothing here needs a gateway connection.
"""

import asyncio
import json
import logging
from typing import Any

import httpx

MAX_RATE_LIMIT_WAIT = 10
MAX_ATTEMPTS = 3

logger = logging.getLogger(__name__)


class DiscordError(Exception):
    """
    Discord refused a request. A 429 with a long wait means a rate limit, like the 10 publishes an hour per channel.
    """

    def __init__(self, status: int, body: str, retry_after: float | None = None) -> None:
        super().__init__(f"Discord answered {status}: {body[:500]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


class Discord:
    """
    Sends messages, publishes them, registers commands and answers interactions.
    """

    def __init__(self, base_url: str, token: str, application_id: str) -> None:
        self.token = token
        self.application_id = application_id
        self.client = httpx.AsyncClient(
            base_url=base_url,
            timeout=30,
            headers={"User-Agent": "DiscordBot (https://github.com/Steam-Style/discord, 0.1.0)"},
        )

    async def request(self, method: str, path: str, *, authorized: bool = True, **kwargs: Any) -> httpx.Response:
        """
        Sends a request, waiting out short rate limits, and raises DiscordError when it doesn't go through.
        """
        headers = {"Authorization": f"Bot {self.token}"} if authorized else {}

        for attempt in range(MAX_ATTEMPTS):
            response = await self.client.request(method, path, headers=headers, **kwargs)
            if response.status_code != httpx.codes.TOO_MANY_REQUESTS:
                break
            retry_after = _retry_after(response)
            if retry_after > MAX_RATE_LIMIT_WAIT or attempt == MAX_ATTEMPTS - 1:
                raise DiscordError(response.status_code, response.text, retry_after)
            logger.info("Rate limited on %s %s, waiting %.1f seconds", method, path, retry_after)
            await asyncio.sleep(retry_after)

        if response.is_error:
            raise DiscordError(response.status_code, response.text)
        return response

    async def create_message(
        self, channel_id: str, payload: dict[str, Any], files: list[tuple[str, bytes, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Posts a message to a channel, with files as name, content and type, and returns it.
        """
        if files:
            response = await self.request(
                "POST",
                f"/channels/{channel_id}/messages",
                data={"payload_json": json.dumps(payload)},
                files=[(f"files[{index}]", file) for index, file in enumerate(files)],
            )
        else:
            response = await self.request("POST", f"/channels/{channel_id}/messages", json=payload)
        return response.json()

    async def crosspost(self, channel_id: str, message_id: str) -> None:
        """
        Publishes a message in an announcement channel to the servers that follow it.
        """
        await self.request("POST", f"/channels/{channel_id}/messages/{message_id}/crosspost")

    async def set_commands(self, commands: list[dict[str, Any]]) -> None:
        """
        Replaces the app's global commands with these.
        """
        await self.request("PUT", f"/applications/{self.application_id}/commands", json=commands)

    async def edit_reply(self, interaction_token: str, payload: dict[str, Any]) -> None:
        """
        Fills in the reply to an interaction that was answered with a deferred response.
        """
        await self.request(
            "PATCH",
            f"/webhooks/{self.application_id}/{interaction_token}/messages/@original",
            authorized=False,
            json=payload,
        )


def _retry_after(response: httpx.Response) -> float:
    """
    How long a rate limited request has to wait, in seconds.
    """
    try:
        return float(response.json().get("retry_after", 1))
    except ValueError:
        return float(response.headers.get("Retry-After", 1))
