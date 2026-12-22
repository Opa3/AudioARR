"""Progress of Audiobookshelf's M4B encoder, live from its Socket.IO connection (AP-073).

Audiobookshelf reports the progress of an encode only on its socket (``task_progress`` with
``libraryItemId`` and ``progress`` in percent, sent to admin users), never through the REST API.
This module speaks just enough of Socket.IO 4 (Engine.IO 4 over a WebSocket) for that:

1. ``GET <url>/socket.io/?EIO=4&transport=websocket``, the server opens with ``0{...}``.
2. Connect to the default namespace (``40``), then ``42["auth", <token>]``.
3. The server answers ``42["init", ...]`` or ``42["auth_failed", ...]``.
4. Pings (``2``) get a pong (``3``). Events arrive as ``42["task_progress", {...}]``.

Checked in the Audiobookshelf 2.38 source (``SocketAuthority.js``, ``AbMergeManager.js``): an
API key works for ``auth`` as well as a login token.

The connection only lives while the M4B job watches an encode (``watch``), and closes after a
few idle minutes. Without it everything works as before, just without a percentage.
"""

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

IDLE_SECONDS = 300.0
"""Close the connection when nobody asked for progress this long."""
RETRY_SECONDS = 30.0
STALE_SECONDS = 180.0
"""A value older than this is not shown: the encode may have ended or hung."""
_OPEN_TIMEOUT = 10.0


class AuthFailedError(Exception):
    """Audiobookshelf refused the token on the socket."""


def socket_url(base_url: str) -> str:
    """The WebSocket address of Audiobookshelf's Socket.IO server below ``base_url``."""
    parts = urlsplit(base_url.rstrip("/"))
    scheme = "wss" if parts.scheme == "https" else "ws"
    path = f"{parts.path.rstrip('/')}/socket.io/"
    return urlunsplit((scheme, parts.netloc, path, "EIO=4&transport=websocket", ""))


def parse_event(message: str) -> tuple[str, Any] | None:
    """``42["name", data]`` to ``("name", data)``; ``None`` for anything else."""
    if not message.startswith("42"):
        return None
    try:
        payload = json.loads(message[2:])
    except ValueError:
        return None
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], str):
        return None
    return payload[0], payload[1] if len(payload) > 1 else None


type Connector = Callable[[str], Any]
type Credentials = Callable[[], tuple[str, str] | None]
"""Address and token of Audiobookshelf as the settings say now, ``None`` if not set up."""


class AbsTaskProgress:
    """Latest encode progress per Audiobookshelf item, while the M4B job asks for it."""

    def __init__(
        self,
        credentials: Credentials,
        *,
        connector: Connector | None = None,
        idle_seconds: float = IDLE_SECONDS,
        retry_seconds: float = RETRY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._credentials = credentials
        self._connect = connector or (lambda url: connect(url, open_timeout=_OPEN_TIMEOUT))
        self._idle = idle_seconds
        self._retry = retry_seconds
        self._clock = clock
        self._task: asyncio.Task[None] | None = None
        self._last_watch = 0.0
        self._values: dict[str, tuple[float, float]] = {}
        self.connected = False
        self.last_error: str | None = None

    def watch(self) -> None:
        """Keep the connection open (or open it) for the next minutes."""
        self._last_watch = self._clock()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="abs-task-progress")

    def progress(self, item_id: str) -> float | None:
        value = self._values.get(item_id)
        if value is None or self._clock() - value[1] > STALE_SECONDS:
            return None
        return value[0]

    def forget(self, item_id: str) -> None:
        self._values.pop(item_id, None)

    async def aclose(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _idle_now(self) -> bool:
        return self._clock() - self._last_watch > self._idle

    async def _run(self) -> None:
        while not self._idle_now():
            credentials = self._credentials()
            if credentials is None:
                return
            url, token = credentials
            register_secret(token)
            try:
                async with self._connect(socket_url(url)) as socket:
                    await self._session(socket, token)
            except AuthFailedError as exc:
                self.last_error = str(exc)
                logger.warning("Audiobookshelf socket: %s", exc)
                return
            except (OSError, WebSocketException, TimeoutError, ValueError) as exc:
                self.last_error = str(exc) or type(exc).__name__
                logger.info("Audiobookshelf socket unavailable: %s", self.last_error)
            finally:
                self.connected = False
            if self._idle_now():
                return
            await asyncio.sleep(self._retry)

    async def _session(self, socket: ClientConnection, token: str) -> None:
        opened = await asyncio.wait_for(socket.recv(), _OPEN_TIMEOUT)
        if not isinstance(opened, str) or not opened.startswith("0"):
            raise ValueError("no Engine.IO open packet")
        await socket.send("40")
        while True:
            try:
                message = await asyncio.wait_for(socket.recv(), timeout=5.0)
            except TimeoutError:
                if self._idle_now():
                    return
                continue
            if not isinstance(message, str):
                continue
            if message == "2":
                await socket.send("3")
            elif message.startswith("40"):
                await socket.send(f"42{json.dumps(['auth', token])}")
            elif message.startswith("41") or message.startswith("1"):
                return
            elif message.startswith("44"):
                raise ValueError(f"connect refused: {message[2:200]}")
            else:
                self._handle(parse_event(message))
            if self._idle_now():
                return

    def _handle(self, event: tuple[str, Any] | None) -> None:
        if event is None:
            return
        name, data = event
        if name == "init":
            self.connected = True
            self.last_error = None
        elif name == "auth_failed":
            message = data.get("message") if isinstance(data, dict) else None
            raise AuthFailedError(str(message or "authentication failed"))
        elif name == "task_progress" and isinstance(data, dict):
            item_id = data.get("libraryItemId")
            value = data.get("progress")
            if isinstance(item_id, str) and isinstance(value, int | float):
                self._values[item_id] = (max(0.0, min(100.0, float(value))), self._clock())
