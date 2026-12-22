"""Webhook of a chat agent (Hermes Agent): AudioARR reports what became of a request.

The agent's webhook platform accepts a route only with a signature. AudioARR signs the way
Hermes calls "generic V2": the header ``X-Webhook-Timestamp`` carries the Unix time in seconds,
``X-Webhook-Signature-V2`` the HMAC-SHA256 (hex) of ``<timestamp>.<body>`` under the secret of
the route. ``X-Request-ID`` stays the same when a message is sent again, so the agent drops
the repeat.
"""

import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any, Self

import httpx

from audioarr.integrations.http import build_client, request
from audioarr.integrations.notify.base import Notification
from audioarr.logging import register_secret

TIMESTAMP_HEADER = "X-Webhook-Timestamp"
SIGNATURE_HEADER = "X-Webhook-Signature-V2"
DELIVERY_HEADER = "X-Request-ID"
SOURCE = "audioarr"


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """Hex HMAC-SHA256 of ``<timestamp>.<body>``."""
    message = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


class HermesWebhook:
    name = "Hermes"

    def __init__(
        self,
        url: str,
        secret: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        register_secret(secret)
        self._url = url
        self._secret = secret
        self._clock = clock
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

    async def post(self, payload: Mapping[str, Any], *, delivery_id: str | None = None) -> None:
        """Send ``payload`` signed. Raises ``IntegrationError`` when the agent refuses it."""
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(self._clock()))
        headers = {
            "Content-Type": "application/json",
            TIMESTAMP_HEADER: timestamp,
            SIGNATURE_HEADER: sign(self._secret, timestamp, body),
        }
        if delivery_id:
            headers[DELIVERY_HEADER] = delivery_id
        await request(
            self._client, "POST", self._url, system=self.name, content=body, headers=headers
        )

    async def send(self, notification: Notification) -> None:
        """A plain message, for the connection test."""
        await self.post(
            {
                "source": SOURCE,
                "event_type": notification.event_type or notification.category.value,
                "kind": notification.category.value,
                "text": notification.plain_text(),
                "title": notification.title,
                "link": notification.link,
            },
            delivery_id=notification.key,
        )
