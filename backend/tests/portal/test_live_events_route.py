"""``GET /api/v1/events`` over HTTP. The stream never ends, so the tests read its first chunk
and then hang up, like a browser that closes the page."""

import asyncio
from collections.abc import MutableMapping
from typing import Any

import httpx
from fastapi import FastAPI

from .conftest import Login


async def _open(app: FastAPI, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    messages: list[MutableMapping[str, Any]] = []
    got_body = asyncio.Event()

    async def receive() -> dict[str, Any]:
        await got_body.wait()
        return {"type": "http.disconnect"}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(message)
        if message["type"] == "http.response.body" and message.get("body"):
            got_body.set()
        if message["type"] == "http.response.start" and message["status"] != 200:
            got_body.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/events",
        "raw_path": b"/api/v1/events",
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
        "app": app,
    }
    await asyncio.wait_for(app(scope, receive, send), 5)
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    response_headers = {k.decode(): v.decode() for k, v in start["headers"]}
    return start["status"], response_headers, body


async def test_admins_get_a_stream(app: FastAPI, client: httpx.AsyncClient) -> None:
    status, headers, body = await _open(app, {"X-Api-Key": client.headers["X-Api-Key"]})

    assert status == 200
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache"
    assert body.startswith(b"retry: ")


async def test_without_login_there_is_no_stream(app: FastAPI) -> None:
    status, _, _ = await _open(app, {})
    assert status == 401


async def test_portal_users_get_a_stream_too(app: FastAPI, login: Login) -> None:
    async with login("anna") as anna:
        cookie = "; ".join(f"{name}={value}" for name, value in anna.cookies.items())
        status, _, body = await _open(app, {"Cookie": cookie})

    assert status == 200
    assert body.startswith(b"retry: ")
