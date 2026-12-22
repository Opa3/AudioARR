"""ntfy (https://docs.ntfy.sh/publish/): the message is published as JSON to the root URL.

JSON instead of headers, because titles with umlauts do not fit into HTTP headers. An access
token for a protected topic goes into ``Authorization: Bearer``.
"""

from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.integrations.http import build_client, request
from audioarr.integrations.notify.base import Category, Notification
from audioarr.logging import register_secret

_PRIORITY = {
    Category.ERROR: 4,
    Category.ATTENTION: 4,
    Category.AVAILABLE: 3,
    Category.ACTIVITY: 2,
    Category.TEST: 3,
}
_TAGS = {
    Category.ERROR: ["warning"],
    Category.ATTENTION: ["question"],
    Category.AVAILABLE: ["headphones"],
    Category.ACTIVITY: ["information_source"],
    Category.TEST: ["white_check_mark"],
}


class NtfyNotifier:
    name = "ntfy"

    def __init__(
        self,
        base_url: str,
        topic: str,
        *,
        token: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._topic = topic
        headers: dict[str, str] = {}
        if token:
            register_secret(token)
            headers["Authorization"] = f"Bearer {token}"
        self._client = build_client(base_url, headers=headers, transport=transport)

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
        body: dict[str, Any] = {
            "topic": self._topic,
            "title": notification.title,
            "message": notification.message or notification.title,
            "priority": _PRIORITY[notification.category],
            "tags": _TAGS[notification.category],
        }
        if notification.link:
            body["click"] = notification.link
        await request(self._client, "POST", "/", system="ntfy", json=body)
