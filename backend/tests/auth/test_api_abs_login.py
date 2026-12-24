"""Login with Audiobookshelf accounts over HTTP, with a simulated Audiobookshelf."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.auth import AuthService
from audioarr.db.models import User
from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)
from audioarr.integrations.identity import AbsAccount
from tests.auth.rights import ADMIN_RIGHTS
from tests.auth.test_api_auth import PASSWORD, Browser, log_in

ABS_URL = "http://abs.test:13378"
ABS_PASSWORD = "Bücherregal im Flur 7"


class FakeAbsAccounts:
    """Accounts Audiobookshelf knows: user name (any case) to type, password ABS_PASSWORD."""

    def __init__(self) -> None:
        self.accounts = {"anna": "user", "alex": "root", "gast": "guest"}
        self.error: Exception | None = None
        self.asked: list[tuple[str, str]] = []

    async def __call__(self, base_url: str, username: str, password: str) -> AbsAccount:
        self.asked.append((base_url, username))
        if self.error is not None:
            raise self.error
        account_type = self.accounts.get(username.casefold())
        if account_type is None or password != ABS_PASSWORD:
            raise IntegrationAuthError("Audiobookshelf: access denied (HTTP 401)", status_code=401)
        return AbsAccount(username=username.casefold(), type=account_type, active=True)


@pytest.fixture
def auth(app: FastAPI) -> AuthService:
    service: AuthService = app.state.auth
    return service


@pytest.fixture
def browser(app: FastAPI) -> Browser:
    def open_browser() -> AbstractAsyncContextManager[httpx.AsyncClient]:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    return open_browser


@pytest.fixture
async def abs_accounts(app: FastAPI, auth: AuthService) -> AsyncIterator[FakeAbsAccounts]:
    """Admin account set up, Audiobookshelf has an address, login with its accounts is on."""
    code = auth._setup_code
    assert code is not None
    await auth.setup(code=code, username="admin", password=PASSWORD, client="test")
    await app.state.settings_store.update("audiobookshelf", {"url": ABS_URL})
    await auth.update_abs_login({"enabled": True})
    fake = FakeAbsAccounts()
    auth.abs_authenticator = fake
    yield fake


async def me(signed_in: httpx.AsyncClient) -> httpx.Response:
    return await signed_in.get("/api/v1/auth/me")


async def test_settings_and_switching_it_on(signed_in: httpx.AsyncClient, app: FastAPI) -> None:
    view = (await signed_in.get("/api/v1/auth/settings")).json()["audiobookshelf"]
    assert view == {
        "enabled": False,
        "admin_types": ["root", "admin"],
        "user_types": ["user"],
        "server_url": "",
    }

    changed = await signed_in.patch(
        "/api/v1/auth/audiobookshelf",
        json={"enabled": True, "admin_types": ["root"], "user_types": ["admin", "user"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["user_types"] == ["admin", "user"]
    # Without an address of Audiobookshelf the login page does not offer it yet.
    assert (await signed_in.get("/api/v1/auth/status")).json()["audiobookshelf"] is False

    await app.state.settings_store.update("audiobookshelf", {"url": ABS_URL})
    assert (await signed_in.get("/api/v1/auth/status")).json()["audiobookshelf"] is True
    view = (await signed_in.get("/api/v1/auth/settings")).json()["audiobookshelf"]
    assert view["server_url"] == ABS_URL

    refused = await signed_in.patch("/api/v1/auth/audiobookshelf", json={"user_types": ["owner"]})
    assert refused.status_code == 422


async def test_login_with_audiobookshelf_accounts(
    browser: Browser, app: FastAPI, abs_accounts: FakeAbsAccounts
) -> None:
    async with browser() as alex:
        response = await log_in(alex, "Alex", ABS_PASSWORD)
        assert response.status_code == 200, response.text
        assert response.json()["user"] == {
            "name": "alex",
            "method": "audiobookshelf",
            "role": "admin",
            "area": "admin",
            **ADMIN_RIGHTS,
        }
        assert (await me(alex)).json()["role"] == "admin"

    # Users of the request app log in via Keycloak only (AP-183): an account of the type
    # "user" no longer gets in with the form.
    async with browser() as anna:
        refused = await log_in(anna, "anna", ABS_PASSWORD)
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "abs_forbidden"
        assert (await me(anna)).status_code == 401

    assert abs_accounts.asked == [(ABS_URL, "Alex"), (ABS_URL, "anna")]
    async with app.state.session_factory() as session:
        logins = (await session.scalars(select(User.login).order_by(User.login))).all()
    assert "alex" in logins and "anna" not in logins


async def test_the_local_admin_does_not_ask_audiobookshelf(
    browser: Browser, abs_accounts: FakeAbsAccounts
) -> None:
    async with browser() as admin:
        response = await log_in(admin)
        assert response.json()["user"] == {
            "name": "admin",
            "method": "local",
            "role": "admin",
            "area": "admin",
            **ADMIN_RIGHTS,
        }
    assert abs_accounts.asked == []


async def test_refused_logins(browser: Browser, abs_accounts: FakeAbsAccounts) -> None:
    async with browser() as guest:
        forbidden = await log_in(guest, "gast", ABS_PASSWORD)
        assert forbidden.status_code == 403
        assert forbidden.json()["detail"]["code"] == "abs_forbidden"

        wrong = await log_in(guest, "anna", "falsch-falsch-falsch")
        assert wrong.status_code == 401
        assert wrong.json()["detail"]["code"] == "invalid_credentials"

        abs_accounts.error = IntegrationUnavailableError("Audiobookshelf: not reachable")
        down = await log_in(guest, "anna", ABS_PASSWORD)
        assert down.status_code == 503
        assert down.json()["detail"]["code"] == "abs_unavailable"

        abs_accounts.error = IntegrationRateLimitError(
            "Audiobookshelf: too many requests", status_code=429
        )
        blocked = await log_in(guest, "anna", ABS_PASSWORD)
        assert blocked.status_code == 429
        assert blocked.json()["detail"]["retry_after"] == 60
        assert (await me(guest)).status_code == 401


async def test_failed_attempts_count_also_while_audiobookshelf_is_down(
    browser: Browser, abs_accounts: FakeAbsAccounts
) -> None:
    abs_accounts.error = IntegrationUnavailableError("Audiobookshelf: not reachable")
    async with browser() as guesser:
        for _ in range(5):
            assert (await log_in(guesser, "admin", "geraten-geraten")).status_code == 503
        # Now even the right local password waits.
        throttled = await log_in(guesser)
        assert throttled.status_code == 429


async def test_switching_off_or_changing_types_applies_to_open_sessions(
    browser: Browser, signed_in: httpx.AsyncClient, abs_accounts: FakeAbsAccounts
) -> None:
    await signed_in.patch("/api/v1/auth/audiobookshelf", json={"admin_types": ["root", "user"]})
    async with browser() as anna:
        assert (await log_in(anna, "anna", ABS_PASSWORD)).status_code == 200
        assert (await me(anna)).json()["role"] == "admin"

        # No longer an admin type: the session ends, there is no request-app role for it.
        await signed_in.patch("/api/v1/auth/audiobookshelf", json={"admin_types": ["root"]})
        assert (await me(anna)).status_code == 401
        await signed_in.patch("/api/v1/auth/audiobookshelf", json={"admin_types": ["root", "user"]})
        assert (await log_in(anna, "anna", ABS_PASSWORD)).status_code == 200

        await signed_in.patch("/api/v1/auth/audiobookshelf", json={"enabled": False})
        assert (await me(anna)).status_code == 401
        refused = await log_in(anna, "anna", ABS_PASSWORD)
        assert refused.json()["detail"]["code"] == "invalid_credentials"
