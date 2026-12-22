"""User name and password checked at Audiobookshelf, against a simulated server."""

import json

import httpx
import pytest

from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.identity import AbsAccount, check_abs_account

BASE = "http://abs.test:13378/"
PASSWORD = "Hörbuch-Abend 2026"
REFRESH = "abs-refresh-token-0123456789abcdef"


def login_answer(**user: object) -> dict[str, object]:
    """The parts of Audiobookshelf's answer to ``POST /login`` the check reads, and some more."""
    return {
        "user": {
            "id": "a1b2",
            "username": "Anna",
            "type": "user",
            "isActive": True,
            "isLocked": False,
            "accessToken": "abs-access-token",
            "refreshToken": REFRESH,
            **user,
        },
        "userDefaultLibraryId": "lib1",
        "serverSettings": {"version": "2.30.0"},
        "Source": "docker",
    }


class FakeAbs:
    def __init__(self, login: httpx.Response, logout: httpx.Response | None = None) -> None:
        self.login = login
        self.logout = logout or httpx.Response(200, json={"redirect_url": None})
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/login":
            return self.login
        if request.url.path == "/logout":
            return self.logout
        return httpx.Response(404)


async def test_the_account_comes_back_and_its_session_is_ended() -> None:
    abs_server = FakeAbs(httpx.Response(200, json=login_answer()))

    account = await check_abs_account(BASE, "anna", PASSWORD, transport=abs_server.transport)

    assert account == AbsAccount(username="Anna", type="user", active=True)
    login, logout = abs_server.requests
    assert (login.method, login.url.path) == ("POST", "/login")
    assert json.loads(login.content) == {"username": "anna", "password": PASSWORD}
    assert login.headers["x-return-tokens"] == "true"
    assert (logout.method, logout.url.path) == ("POST", "/logout")
    assert logout.headers["x-refresh-token"] == REFRESH


async def test_older_versions_without_refresh_token() -> None:
    answer = login_answer(type="admin", token="old-style-token")
    del answer["user"]["refreshToken"]  # type: ignore[attr-defined]
    abs_server = FakeAbs(httpx.Response(200, json=answer))

    account = await check_abs_account(BASE, "anna", PASSWORD, transport=abs_server.transport)

    assert account.type == "admin"
    assert "x-refresh-token" not in abs_server.requests[1].headers


async def test_a_failing_logout_changes_nothing() -> None:
    abs_server = FakeAbs(httpx.Response(200, json=login_answer()), logout=httpx.Response(500))

    account = await check_abs_account(BASE, "anna", PASSWORD, transport=abs_server.transport)

    assert account.username == "Anna"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401, text="Unauthorized"), IntegrationAuthError),
        (
            httpx.Response(429, text="Too many requests", headers={"retry-after": "600"}),
            IntegrationRateLimitError,
        ),
        (httpx.Response(502), IntegrationUnavailableError),
        (httpx.Response(200, text="<html>proxy login</html>"), IntegrationResponseError),
        (httpx.Response(200, json={"user": {"id": "a1b2"}}), IntegrationResponseError),
    ],
)
async def test_failures(response: httpx.Response, error: type[Exception]) -> None:
    abs_server = FakeAbs(response)

    with pytest.raises(error) as raised:
        await check_abs_account(BASE, "anna", PASSWORD, transport=abs_server.transport)

    assert PASSWORD not in str(raised.value)
    # No session was opened, so there is nothing to end.
    assert [request.url.path for request in abs_server.requests] == ["/login"]


async def test_unreachable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(IntegrationUnavailableError):
        await check_abs_account(BASE, "anna", PASSWORD, transport=httpx.MockTransport(refuse))


async def test_without_address() -> None:
    with pytest.raises(IntegrationError):
        await check_abs_account("", "anna", PASSWORD)
