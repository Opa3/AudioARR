"""Webhook: the message as JSON to an address, in AudioARR's own shape or for Discord.

The address is treated as a secret: Discord puts the token of a webhook into its path.
"""

from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.integrations.http import build_client, request
from audioarr.integrations.notify.base import Notification
from audioarr.logging import register_secret

DISCORD_LIMIT = 2000
"""Characters Discord accepts in ``content``."""
_NO_MASKED_LINKS = str.maketrans({"\\": "\\\\", "[": "\\[", "]": "\\]"})
"""Titles and notes are other people's text: without this ``[words](address)`` in one would show
as a link that hides where it goes. A backslash of the writer is escaped too, or it would undo
the one set in front of the bracket."""


class WebhookNotifier:
    name = "Webhook"

    def __init__(
        self, url: str, *, discord: bool = False, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        register_secret(url)
        self._url = url
        self._discord = discord
        self._client = build_client("", transport=transport)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send(self, notification: Notification) -> None:
        body: dict[str, Any]
        if self._discord:
            text = f"**{notification.title.translate(_NO_MASKED_LINKS)}**"
            if notification.message:
                text += f"\n{notification.message.translate(_NO_MASKED_LINKS)}"
            if notification.link:
                text += f"\n{notification.link}"
            if len(text) > DISCORD_LIMIT:
                text = text[: DISCORD_LIMIT - 1] + "…"
            # No mention pings anyone, whatever a title or a note says.
            body = {"content": text, "username": "AudioARR", "allowed_mentions": {"parse": []}}
        else:
            body = {
                "source": "audioarr",
                "event": notification.event_type,
                "category": notification.category.value,
                "title": notification.title,
                "message": notification.message,
                "link": notification.link,
            }
        await request(self._client, "POST", self._url, system="Webhook", json=body)
