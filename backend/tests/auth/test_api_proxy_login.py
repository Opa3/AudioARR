"""Login via the header of a reverse proxy (Authelia, Authentik), over HTTP."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.config import Settings
from audioarr.db.models import User
from tests.auth.rights import ADMIN_RIGHTS
from tests.auth.test_api_auth import PASSWORD, csrf, log_in

PROXY = "10.0.0.2"
OTHER = "192.168.1.50"
Browser = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """X-Forwarded-For counts from the proxy only, as with FORWARDED_ALLOW_IPS=10.0.0.2."""
    return Settings(
        config_dir=tmp_path / "config",
        static_dir=tmp_path / "static",
        forwarded_allow_ips=PROXY,
    )


@pytest.fixture
def browser(app: FastAPI) -> Browser:
    """A fresh browser whose requests reach AudioARR from ``address``."""

    def open_browser(address: str = PROXY) -> AbstractAsyncContextManager[httpx.AsyncClient]:
        transport = httpx.ASGITransport(app=app, client=(address, 51000))
        return httpx.AsyncClient(transport=transport, base_url="http://test")

    return open_browser


@pytest.fixture
async def proxy_on(app: FastAPI) -> AsyncIterator[None]:
    """Admin account set up, header login on for the proxy, admins by group."""
    auth = app.state.auth
    code = auth._setup_code
    assert code is not None
    await auth.setup(code=code, username="admin", password=PASSWORD, client="test")
    await auth.update_proxy_auth(
        {"enabled": True, "trusted_proxies": (PROXY,), "admin_groups": ("audioarr-admins",)}
    )
    yield


def proxy_headers(user: str, groups: str = "", **extra: str) -> dict[str, str]:
    return {"Remote-User": user, "Remote-Groups": groups, **extra}


async def test_settings(signed_in: httpx.AsyncClient) -> None:
    view = (await signed_in.get("/api/v1/auth/settings")).json()["proxy"]
    assert view == {
        "enabled": False,
        "trusted_proxies": [],
        "user_header": "Remote-User",
        "groups_header": "Remote-Groups",
        "email_header": "Remote-Email",
        "allowed_groups": [],
        "admin_groups": [],
        "request_peer": "127.0.0.1",
    }

    for body in (
        {"enabled": True},
        {"trusted_proxies": ["traefik"]},
        {"trusted_proxies": ["0.0.0.0/0"]},
        {"user_header": "Remote User"},
        {"user_header": ""},
    ):
        response = await signed_in.patch("/api/v1/auth/proxy", json=body)
        assert response.status_code == 422, body

    response = await signed_in.patch(
        "/api/v1/auth/proxy",
        json={
            "enabled": True,
            "trusted_proxies": ["172.18.0.5", "fd00::1/128", "172.18.0.5"],
            "user_header": " X-authentik-username ",
            "groups_header": "X-authentik-groups",
            "email_header": "",
        },
    )
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["trusted_proxies"] == ["172.18.0.5/32", "fd00::1/128"]
    assert (view["user_header"], view["email_header"]) == ("X-authentik-username", "")


@pytest.mark.usefixtures("proxy_on")
async def test_login_from_the_proxy(browser: Browser, app: FastAPI) -> None:
    async with browser() as anna:
        headers = proxy_headers(
            "anna", "/family|audioarr-admins", **{"Remote-Email": "anna@example.test"}
        )
        status = (await anna.get("/api/v1/auth/status", headers=headers)).json()
        assert status["authenticated"] is True
        assert status["user"] == {
            "name": "anna",
            "method": "proxy",
            "role": "admin",
            "area": "admin",
            **ADMIN_RIGHTS,
        }
        assert "audioarr_session" in anna.cookies

        # The session carries on, also for a request without the header.
        me = await anna.get("/api/v1/auth/me")
        assert me.json() == {
            "name": "anna",
            "method": "proxy",
            "role": "admin",
            "area": "admin",
            **ADMIN_RIGHTS,
        }

    # Outside the admin groups nobody gets in through the proxy: users of the request app log
    # in via Keycloak (AP-183).
    async with browser() as bob:
        me = await bob.get("/api/v1/auth/me", headers=proxy_headers("bob", "family"))
        assert me.status_code == 401
        assert "audioarr_session" not in bob.cookies

    async with app.state.session_factory() as session:
        users = {user.login: user for user in await session.scalars(select(User))}
    assert users["anna"].email == "anna@example.test"
    assert users["anna"].role == "admin"
    assert "bob" not in users


@pytest.mark.usefixtures("proxy_on")
async def test_only_the_proxy_may_send_the_header(browser: Browser) -> None:
    async with browser(OTHER) as stranger:
        response = await stranger.get("/api/v1/auth/me", headers=proxy_headers("admin"))
        assert response.status_code == 401
        # Claiming to come from the proxy does not help.
        response = await stranger.get(
            "/api/v1/auth/me",
            headers={**proxy_headers("admin"), "X-Forwarded-For": PROXY},
        )
        assert response.status_code == 401

    # Through the proxy, the browser's own address still counts for everything else.
    async with browser() as through_proxy:
        response = await through_proxy.get(
            "/api/v1/auth/me",
            headers={**proxy_headers("anna", "audioarr-admins"), "X-Forwarded-For": OTHER},
        )
        assert response.json()["name"] == "anna"


@pytest.mark.usefixtures("proxy_on")
async def test_the_first_request_may_only_read(browser: Browser) -> None:
    async with browser() as alex:
        headers = proxy_headers("alex", "audioarr-admins")
        # Another site could make the browser send this through the proxy: refused.
        forged = await alex.post("/api/v1/auth/sessions/revoke", headers=headers)
        assert forged.status_code == 403
        assert "audioarr_session" not in alex.cookies

        # The web UI reads first (the login status), which opens the session.
        assert (await alex.get("/api/v1/auth/status", headers=headers)).status_code == 200
        allowed = await alex.post("/api/v1/auth/sessions/revoke", headers={**headers, **csrf(alex)})
        assert allowed.status_code == 204


@pytest.mark.usefixtures("proxy_on")
async def test_groups_and_names_from_the_proxy_apply(
    browser: Browser, signed_in: httpx.AsyncClient
) -> None:
    await signed_in.patch("/api/v1/auth/proxy", json={"allowed_groups": ["audioarr"]})
    async with browser() as browser_a:
        # Allowed, but not an admin: no way in through the proxy.
        refused = await browser_a.get("/api/v1/auth/me", headers=proxy_headers("anna", "audioarr"))
        assert refused.status_code == 401

        me = await browser_a.get(
            "/api/v1/auth/me", headers=proxy_headers("anna", "audioarr-admins")
        )
        assert me.json()["role"] == "admin"
        token = browser_a.cookies["audioarr_csrf"]

        # Someone else logs in at the proxy in the same browser: AudioARR follows.
        me = await browser_a.get(
            "/api/v1/auth/me", headers=proxy_headers("alex", "audioarr-admins")
        )
        assert me.json() == {
            "name": "alex",
            "method": "proxy",
            "role": "admin",
            "area": "admin",
            **ADMIN_RIGHTS,
        }
        assert browser_a.cookies["audioarr_csrf"] == token

        # Without admin groups the allowed groups decide, and everyone allowed is an admin.
        await signed_in.patch("/api/v1/auth/proxy", json={"admin_groups": []})
        me = await browser_a.get("/api/v1/auth/me", headers=proxy_headers("anna", "audioarr"))
        assert me.json()["name"] == "anna"
        assert me.json()["role"] == "admin"
        refused = await browser_a.get("/api/v1/auth/me", headers=proxy_headers("bob", "family"))
        assert refused.json()["name"] == "anna"  # bob is not let in, anna's session stays

        # Switched off, the proxy's sessions end.
        await signed_in.patch("/api/v1/auth/proxy", json={"enabled": False})
        assert (await browser_a.get("/api/v1/auth/me")).status_code == 401


@pytest.mark.usefixtures("proxy_on")
async def test_a_login_with_the_form_stays(browser: Browser) -> None:
    async with browser() as admin:
        assert (await log_in(admin)).status_code == 200
        me = await admin.get("/api/v1/auth/me", headers=proxy_headers("anna"))
        assert me.json() == {
            "name": "admin",
            "method": "local",
            "role": "admin",
            "area": "admin",
            **ADMIN_RIGHTS,
        }
