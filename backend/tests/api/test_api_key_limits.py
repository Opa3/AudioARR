"""What the API key does not open (``api.security.SIGN_IN_ONLY``)."""

import httpx
import pytest
from fastapi import FastAPI

LOCKED = [
    ("GET", "/api/v1/auth/settings"),
    ("POST", "/api/v1/auth/password"),
    ("POST", "/api/v1/auth/sessions/revoke"),
    ("POST", "/api/v1/auth/api-key"),
    ("DELETE", "/api/v1/auth/api-key"),
    ("PATCH", "/api/v1/auth/oidc"),
    ("POST", "/api/v1/auth/oidc/test"),
    ("PATCH", "/api/v1/auth/audiobookshelf"),
    ("PATCH", "/api/v1/auth/proxy"),
    ("GET", "/api/v1/system/backups"),
    ("POST", "/api/v1/system/backups"),
    ("GET", "/api/v1/system/backups/audioarr-20260101.tar.gz"),
    ("POST", "/api/v1/system/backups/package"),
    ("POST", "/api/v1/system/backups/upload"),
    ("POST", "/api/v1/system/backups/audioarr-20260101.tar.gz/restore"),
    ("DELETE", "/api/v1/system/restore"),
    ("POST", "/api/v1/system/update/install"),
    ("PUT", "/api/v1/roles"),
    ("POST", "/api/v1/hermes/token"),
    ("DELETE", "/api/v1/hermes/token"),
    ("PATCH", "/api/v1/settings/hermes"),
]


@pytest.mark.parametrize(("method", "path"), LOCKED)
async def test_the_api_key_does_not_open_it(
    client: httpx.AsyncClient, signed_in: httpx.AsyncClient, method: str, path: str
) -> None:
    refused = await client.request(method, path)
    assert refused.status_code == 403
    assert "API-Key" in refused.json()["detail"]

    assert (await signed_in.request(method, path)).status_code != 403


async def test_reading_and_connecting_still_work(client: httpx.AsyncClient) -> None:
    for path in ("settings", "roles", "hermes", "system/status", "auth/me", "auth/status"):
        assert (await client.get(f"/api/v1/{path}")).status_code == 200, path
    entered = {"url": "http://prowlarr:9696", "api_key": "prowlarr-key-0123456789"}
    assert (await client.patch("/api/v1/settings/prowlarr", json=entered)).status_code == 200
    updates = await client.patch("/api/v1/settings/updates", json={"enabled": True})
    assert updates.status_code == 200


async def test_only_an_admin_switches_sharing_on(
    client: httpx.AsyncClient, signed_in: httpx.AsyncClient
) -> None:
    path, on = "/api/v1/settings/filmarr", {"share_settings": True}

    assert (await client.patch(path, json=on)).status_code == 403
    assert (await signed_in.patch(path, json=on)).json()["share_settings"] is True
    # Nothing changes, and switching it off is fine.
    assert (await client.patch(path, json=on)).status_code == 200
    assert (await client.patch(path, json={"share_settings": False})).status_code == 200


async def test_the_server_that_decides_who_logs_in_takes_an_admin(
    client: httpx.AsyncClient, signed_in: httpx.AsyncClient, app: FastAPI
) -> None:
    path = "/api/v1/settings/audiobookshelf"
    first = {"url": "http://audiobookshelf:13378", "token": "abs-token-0123456789"}
    second = {"url": "http://other.example.com", "token": "another-token-0123456789"}
    assert (await client.patch(path, json=first)).status_code == 200

    await app.state.settings_store.update("abs_login", {"enabled": True})

    assert (await client.patch(path, json=second)).status_code == 403
    assert (await client.patch(path, json={**first, "library_id": "lib_1"})).status_code == 200
    assert (await signed_in.patch(path, json=second)).status_code == 200
