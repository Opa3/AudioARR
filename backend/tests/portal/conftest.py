"""Portal users: Keycloak logins that are not in an admin group."""

from collections.abc import AsyncIterator, Callable, Generator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import httpx
import pytest
from fastapi import FastAPI

from audioarr.api.deps import get_metadata
from audioarr.connections import build_identity_provider
from audioarr.core.auth import AuthService
from audioarr.core.settings import OidcSettings
from tests.auth.keycloak import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeKeycloak
from tests.fakes import FakeMetadata, default_fake

Login = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture(autouse=True)
async def _no_background_jobs(app: FastAPI) -> None:
    """Jobs stay queued: the tests check what is queued."""
    await app.state.job_worker.stop(grace=0)


@pytest.fixture
def metadata(app: FastAPI) -> FakeMetadata:
    fake = default_fake()
    app.dependency_overrides[get_metadata] = lambda: fake
    return fake


@pytest.fixture
async def keycloak(app: FastAPI, signed_in: httpx.AsyncClient) -> FakeKeycloak:
    """Keycloak set up with the admin group ``admins``. The fake user is not a member."""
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
            "admin_groups": ["admins"],
        },
    )
    assert response.status_code == 200, response.text
    return fake


class CsrfAuth(httpx.Auth):
    """Sends the CSRF cookie back as header, like the web UI does."""

    def __init__(self, cookies: httpx.Cookies) -> None:
        self._cookies = cookies

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        token = self._cookies.get("audioarr_csrf")
        if token:
            request.headers["X-CSRF-Token"] = token
        yield request


@pytest.fixture
def login(app: FastAPI, keycloak: FakeKeycloak) -> Login:
    """``async with login("anna", groups=[...]) as browser``: a browser logged in via Keycloak."""

    @asynccontextmanager
    async def _login(
        username: str = "anna",
        *,
        groups: tuple[str, ...] = ("family",),
        claims: dict[str, object] | None = None,
    ) -> AsyncIterator[httpx.AsyncClient]:
        keycloak.claims = {
            "sub": f"sub-{username}",
            "preferred_username": username,
            "email": f"{username}@example.test",
            "groups": [f"/{group}" for group in groups],
            **(claims or {}),
        }
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
            browser.auth = CsrfAuth(browser.cookies)
            start = await browser.get("/api/v1/auth/oidc/login", params={"next": "/"})
            code, state = keycloak.authorize(start.headers["location"])
            done = await browser.get(
                "/api/v1/auth/oidc/callback", params={"code": code, "state": state}
            )
            assert done.status_code == 303, done.text
            assert done.headers["location"] == "/", done.headers["location"]
            yield browser

    return _login
