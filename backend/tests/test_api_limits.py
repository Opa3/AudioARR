"""Size of request bodies (``api.limits``) and the page ``/api/docs`` (``api.docs``)."""

import re
from collections.abc import AsyncIterator

import httpx
from fastapi import FastAPI

from audioarr.api.limits import MAX_BODY_BYTES, OWN_LIMIT

LOGIN = "/api/v1/auth/login"
OVERSIZED = b'{"username": "a", "password": "' + b"x" * MAX_BODY_BYTES + b'"}'


async def test_a_huge_login_is_refused_and_not_echoed(anonymous_client: httpx.AsyncClient) -> None:
    response = await anonymous_client.post(
        LOGIN, content=OVERSIZED, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert len(response.content) < 200


async def test_the_limit_holds_without_a_content_length(
    anonymous_client: httpx.AsyncClient,
) -> None:
    async def pieces() -> AsyncIterator[bytes]:
        for start in range(0, len(OVERSIZED), 100_000):
            yield OVERSIZED[start : start + 100_000]

    response = await anonymous_client.post(
        LOGIN, content=pieces(), headers={"Content-Type": "application/json"}
    )
    assert response.request.headers.get("content-length") is None
    assert response.status_code == 413
    assert len(response.content) < 200


async def test_an_ordinary_login_still_gets_its_answer(
    anonymous_client: httpx.AsyncClient,
) -> None:
    response = await anonymous_client.post(LOGIN, json={"username": "a", "password": "b"})
    assert response.status_code != 413


def test_the_routes_that_take_a_file_keep_their_own_limit(app: FastAPI) -> None:
    paths = app.openapi()["paths"]
    for path in (
        "/api/v1/auth/setup/restore",
        "/api/v1/system/backups/upload",
        "/api/v1/lists/{list_id}/import",
    ):
        assert "post" in paths[path]
        assert OWN_LIMIT.fullmatch(path.replace("{list_id}", "7"))
    assert not OWN_LIMIT.fullmatch(LOGIN)


async def test_a_file_larger_than_the_limit_reaches_its_route(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/system/backups/upload", content=b"x" * (MAX_BODY_BYTES + 1)
    )
    assert response.status_code != 413  # not a backup, which the route itself says


async def test_the_docs_page_takes_only_the_swagger_ui_it_knows(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/docs")
    assert response.status_code == 200
    loaded = re.findall(
        r'<(?:script|link rel="stylesheet")[^>]*(?:src|href)="(http[^"]+)"'
        r'\s+integrity="sha384-[A-Za-z0-9+/]{64}"',
        response.text,
    )
    assert [url.rsplit("/", 1)[1] for url in loaded] == ["swagger-ui.css", "swagger-ui-bundle.js"]
    assert all(re.search(r"/swagger-ui-dist@\d+\.\d+\.\d+/", url) for url in loaded)
    assert response.text.count("https://") == len(loaded)
    assert (await client.get("/docs/oauth2-redirect")).status_code == 404
