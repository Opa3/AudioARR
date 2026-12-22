"""The live progress of Audiobookshelf's encoder over its Socket.IO connection, against a small
server that speaks the same protocol (Engine.IO 4, Socket.IO 5) as Audiobookshelf 2.38."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve

from audioarr.integrations.library.abs_events import AbsTaskProgress, parse_event, socket_url


class FakeSocketServer:
    """Accepts ``auth`` with one token, then sends what the test queues."""

    def __init__(self, token: str = "abs-token") -> None:  # noqa: S107 - test value
        self.token = token
        self.received: list[str] = []
        self.outbox: asyncio.Queue[str] = asyncio.Queue()
        self.paths: list[str] = []
        self.connections = 0

    async def handler(self, socket: ServerConnection) -> None:
        self.connections += 1
        self.paths.append(socket.request.path if socket.request else "")
        await socket.send('0{"sid":"e1","upgrades":[],"pingInterval":25000,"pingTimeout":20000}')
        sender = asyncio.create_task(self._send(socket))
        try:
            async for message in socket:
                assert isinstance(message, str)
                self.received.append(message)
                if message == "40":
                    await socket.send('40{"sid":"s1"}')
                elif message.startswith("42"):
                    name, token = json.loads(message[2:])
                    if name == "auth" and token == self.token:
                        await socket.send('42["init",{"userId":"u1","username":"audioarr"}]')
                    else:
                        await socket.send('42["auth_failed",{"message":"Invalid token"}]')
        finally:
            sender.cancel()

    async def _send(self, socket: ServerConnection) -> None:
        while True:
            await socket.send(await self.outbox.get())


@pytest.fixture
async def server() -> AsyncIterator[tuple[FakeSocketServer, str]]:
    fake = FakeSocketServer()
    async with serve(fake.handler, "127.0.0.1", 0) as running:
        port = next(iter(running.sockets)).getsockname()[1]
        yield fake, f"http://127.0.0.1:{port}"


def _direct(url: str) -> Any:
    return connect(url, proxy=None, open_timeout=5)


async def _eventually(check: Callable[[], bool]) -> None:
    for _ in range(200):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached")


def test_socket_url_keeps_a_base_path() -> None:
    assert socket_url("http://abs:13378") == "ws://abs:13378/socket.io/?EIO=4&transport=websocket"
    assert (
        socket_url("https://example.org/audiobookshelf/")
        == "wss://example.org/audiobookshelf/socket.io/?EIO=4&transport=websocket"
    )


def test_events_are_parsed() -> None:
    assert parse_event('42["task_progress",{"progress":5}]') == ("task_progress", {"progress": 5})
    assert parse_event('42["init"]') == ("init", None)
    assert parse_event("2") is None
    assert parse_event("42{broken") is None


async def test_progress_arrives_after_authentication(
    server: tuple[FakeSocketServer, str],
) -> None:
    fake, url = server
    listener = AbsTaskProgress(lambda: (url, "abs-token"), connector=_direct)

    listener.watch()
    await _eventually(lambda: listener.connected)
    await fake.outbox.put("2")
    await fake.outbox.put('42["task_progress",{"libraryItemId":"li_rad2","progress":42.46}]')
    await fake.outbox.put('42["task_progress",{"libraryItemId":"li_x","progress":250}]')
    await _eventually(lambda: listener.progress("li_x") is not None)

    assert listener.progress("li_rad2") == pytest.approx(42.46)
    assert listener.progress("li_x") == 100.0
    assert listener.progress("unknown") is None
    assert fake.received[:2] == ["40", '42["auth", "abs-token"]']
    assert "3" in fake.received
    assert fake.paths == ["/socket.io/?EIO=4&transport=websocket"]
    await listener.aclose()


async def test_a_refused_token_stops_listening(server: tuple[FakeSocketServer, str]) -> None:
    fake, url = server
    listener = AbsTaskProgress(lambda: (url, "wrong"), connector=_direct, retry_seconds=0.01)

    listener.watch()
    await _eventually(lambda: listener.last_error is not None)
    await asyncio.sleep(0.1)

    assert listener.last_error == "Invalid token"
    assert fake.connections == 1
    assert not listener.connected
    await listener.aclose()


async def test_it_closes_when_nobody_asks(server: tuple[FakeSocketServer, str]) -> None:
    fake, url = server
    now = [0.0]
    listener = AbsTaskProgress(
        lambda: (url, "abs-token"), connector=_direct, idle_seconds=60, clock=lambda: now[0]
    )

    listener.watch()
    await _eventually(lambda: listener.connected)
    now[0] = 61.0
    await fake.outbox.put("2")
    await _eventually(lambda: not listener.connected)

    assert fake.connections == 1
    await listener.aclose()


async def test_without_audiobookshelf_nothing_connects() -> None:
    listener = AbsTaskProgress(lambda: None, connector=_direct)

    listener.watch()
    await asyncio.sleep(0.05)

    assert not listener.connected and listener.last_error is None
    await listener.aclose()


async def test_an_unreachable_server_is_retried(server: tuple[FakeSocketServer, str]) -> None:
    _, url = server
    attempts: list[str] = []

    def flaky(address: str) -> Any:
        attempts.append(address)
        if len(attempts) == 1:
            raise OSError("connection refused")
        return _direct(address)

    listener = AbsTaskProgress(lambda: (url, "abs-token"), connector=flaky, retry_seconds=0.01)

    listener.watch()
    await _eventually(lambda: listener.connected)

    assert len(attempts) == 2
    await listener.aclose()
