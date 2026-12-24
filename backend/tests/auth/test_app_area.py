"""The request app (AP-183): own address, login via Keycloak coming back to it."""

from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from starlette.requests import HTTPConnection

from audioarr.api.app_area import (
    APP_LOGIN_PAGE,
    app_netloc,
    in_app,
    login_page_for,
    on_app_host,
)
from audioarr.config import Settings
from audioarr.connections import build_identity_provider
from audioarr.core.auth import AuthService
from audioarr.core.settings import OidcSettings
from audioarr.main import create_app
from tests.auth.keycloak import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeKeycloak

APP_URL = "https://hoerbuecher.example.test"


def connection(host: str, scheme: str = "https") -> HTTPConnection:
    return HTTPConnection(
        {
            "type": "http",
            "scheme": scheme,
            "path": "/",
            "headers": [(b"host", host.encode())],
            "query_string": b"",
        }
    )


@pytest.mark.parametrize(
    ("app_url", "host", "expected"),
    [
        (APP_URL, "hoerbuecher.example.test", True),
        (APP_URL, "HOERBUECHER.example.test", True),
        (APP_URL, "hoerbuecher.example.test:443", True),
        (APP_URL, "audioarr.example.test", False),
        (APP_URL, "hoerbuecher.example.test:8443", False),
        ("http://10.0.0.5:8080", "10.0.0.5:8080", True),
        ("http://10.0.0.5:8080", "10.0.0.5", False),
        ("", "hoerbuecher.example.test", False),
    ],
)
def test_on_app_host(app_url: str, host: str, expected: bool) -> None:
    assert on_app_host(connection(host), app_url) is expected


def test_paths_and_login_pages() -> None:
    assert in_app("/app") and in_app("/app/requests")
    assert not in_app("/apple") and not in_app("/wishes") and not in_app(None)
    assert app_netloc("https://Hoerbuecher.example.test") == "hoerbuecher.example.test"
    assert login_page_for("/app/requests", app_host=False) == APP_LOGIN_PAGE
    assert login_page_for("/wishes", app_host=True) == APP_LOGIN_PAGE
    assert login_page_for("/wishes", app_host=False) == "/login"
    assert login_page_for(None, app_host=False) == "/login"


# ------------------------------------------------------------------------- the web UI


@pytest.fixture
async def ui_app(tmp_path: Path) -> AsyncIterator[FastAPI]:
    static_dir = tmp_path / "static"
    (static_dir / "_app").mkdir(parents=True)
    (static_dir / "index.html").write_text("<html>app shell</html>")
    (static_dir / "_app" / "app.js").write_text("console.log('ui')")
    app = create_app(Settings(config_dir=tmp_path / "config", static_dir=static_dir))
    async with app.router.lifespan_context(app):
        yield app


def browser_for(app: FastAPI, base_url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url)


async def test_own_address_lands_in_the_request_app(ui_app: FastAPI) -> None:
    await ui_app.state.settings_store.update("portal", {"app_url": APP_URL})

    async with browser_for(ui_app, APP_URL) as family:
        for path in ("/", "/wishes", "/login", "/settings/security"):
            response = await family.get(path)
            assert response.status_code == 307, path
            assert response.headers["location"] == "/app", path
        for path in ("/app", "/app/login", "/app/requests"):
            response = await family.get(path)
            assert response.status_code == 200, path
            assert "app shell" in response.text
        # Files of the web UI and the API work as on any address.
        assert (await family.get("/_app/app.js")).status_code == 200
        assert (await family.get("/api/v1/auth/status")).status_code == 200

    async with browser_for(ui_app, "https://audioarr.example.test") as admin:
        response = await admin.get("/settings/security")
        assert response.status_code == 200
        assert "app shell" in response.text
        assert (await admin.get("/app")).status_code == 200


async def test_status_names_both_addresses(ui_app: FastAPI) -> None:
    store = ui_app.state.settings_store
    await store.update("portal", {"app_url": f"{APP_URL}/"})
    await store.update("oidc", {"public_url": "https://audioarr.example.test"})

    async with browser_for(ui_app, APP_URL) as family:
        status = (await family.get("/api/v1/auth/status")).json()

    assert status["app_url"] == APP_URL
    assert status["admin_url"] == "https://audioarr.example.test"


# ----------------------------------------------------------------------------- Keycloak


@pytest.fixture
async def keycloak(app: FastAPI, signed_in: httpx.AsyncClient) -> FakeKeycloak:
    fake = FakeKeycloak()
    auth: AuthService = app.state.auth

    def factory(settings: OidcSettings) -> object:
        return build_identity_provider(settings, transport=fake.transport)

    auth.provider_factory = factory  # type: ignore[assignment]
    response = await signed_in.patch(
        "/api/v1/auth/oidc",
        json={
            "enabled": True,
            "issuer_url": ISSUER,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "public_url": "https://audioarr.example.test",
        },
    )
    assert response.status_code == 200, response.text
    await app.state.settings_store.update("portal", {"app_url": APP_URL})
    return fake


async def test_login_on_the_own_address_comes_back_there(
    app: FastAPI, signed_in: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    view = (await signed_in.get("/api/v1/auth/settings")).json()["oidc"]
    assert view["redirect_uri"] == "https://audioarr.example.test/api/v1/auth/oidc/callback"
    assert view["app_redirect_uri"] == f"{APP_URL}/api/v1/auth/oidc/callback"

    async with browser_for(app, APP_URL) as family:
        start = await family.get("/api/v1/auth/oidc/login", params={"next": "/app"})
        query = parse_qs(urlsplit(start.headers["location"]).query)
        assert query["redirect_uri"] == [f"{APP_URL}/api/v1/auth/oidc/callback"]

        code, state = keycloak.authorize(start.headers["location"])
        done = await family.get("/api/v1/auth/oidc/callback", params={"code": code, "state": state})
        assert done.headers["location"] == "/app"
        assert (await family.get("/api/v1/auth/me")).json()["name"] == "alex"

    # The admin address keeps using the address of AudioARR.
    async with browser_for(app, "https://audioarr.example.test") as admin:
        start = await admin.get("/api/v1/auth/oidc/login", params={"next": "/"})
        query = parse_qs(urlsplit(start.headers["location"]).query)
        assert query["redirect_uri"] == ["https://audioarr.example.test/api/v1/auth/oidc/callback"]


async def test_failed_login_from_the_request_app_goes_back_to_its_login(
    app: FastAPI, anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    start = await anonymous_client.get("/api/v1/auth/oidc/login", params={"next": "/app/requests"})
    cancelled = await anonymous_client.get(
        "/api/v1/auth/oidc/callback", params={"error": "access_denied"}
    )
    assert start.status_code == 303
    assert cancelled.headers["location"] == "/app/login?error=oidc_denied"

    # Started at the admin login: back there.
    await anonymous_client.get("/api/v1/auth/oidc/login", params={"next": "/wishes"})
    cancelled = await anonymous_client.get(
        "/api/v1/auth/oidc/callback", params={"error": "access_denied"}
    )
    assert cancelled.headers["location"] == "/login?error=oidc_denied"

    # On the own address always the request app's login.
    async with browser_for(app, APP_URL) as family:
        refused = await family.get("/api/v1/auth/oidc/callback", params={"code": "x"})
        assert refused.headers["location"] == "/app/login?error=oidc_state"
