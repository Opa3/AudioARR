"""Login via Keycloak over HTTP, against the simulated realm."""

import time
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI

from audioarr.connections import build_identity_provider
from audioarr.core.auth import AuthService
from audioarr.core.settings import OidcSettings
from tests.auth.keycloak import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeKeycloak
from tests.auth.rights import KEYCLOAK_ADMIN_RIGHTS

CALLBACK = "http://test/api/v1/auth/oidc/callback"


@pytest.fixture
def keycloak(app: FastAPI) -> FakeKeycloak:
    fake = FakeKeycloak()
    auth: AuthService = app.state.auth

    def factory(settings: OidcSettings) -> object:
        return build_identity_provider(settings, transport=fake.transport)

    auth.provider_factory = factory  # type: ignore[assignment]
    return fake


@pytest.fixture
async def configured(signed_in: httpx.AsyncClient, keycloak: FakeKeycloak) -> AsyncIterator[None]:
    response = await signed_in.patch(
        "/api/v1/auth/oidc",
        json={
            "enabled": True,
            "issuer_url": f"{ISSUER}/",
            "client_id": CLIENT_ID,
            "client_secret": f"  {CLIENT_SECRET}  ",
        },
    )
    assert response.status_code == 200, response.text
    yield


async def keycloak_login(
    browser: httpx.AsyncClient, keycloak: FakeKeycloak, next_path: str = "/wishes"
) -> httpx.Response:
    start = await browser.get("/api/v1/auth/oidc/login", params={"next": next_path})
    assert start.status_code == 303, start.text
    code, state = keycloak.authorize(start.headers["location"])
    return await browser.get("/api/v1/auth/oidc/callback", params={"code": code, "state": state})


@pytest.mark.usefixtures("configured")
async def test_settings_show_redirect_uri_but_never_the_secret(
    signed_in: httpx.AsyncClient,
) -> None:
    response = await signed_in.get("/api/v1/auth/settings")

    oidc = response.json()["oidc"]
    assert oidc["redirect_uri"] == CALLBACK
    assert oidc["issuer_url"] == ISSUER
    assert oidc["client_secret_set"] is True
    assert CLIENT_SECRET not in response.text


@pytest.mark.usefixtures("configured")
async def test_login_via_keycloak(
    anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    status = (await anonymous_client.get("/api/v1/auth/status")).json()
    assert status["oidc"] == {"enabled": True, "provider_name": "Keycloak", "auto_redirect": False}

    start = await anonymous_client.get("/api/v1/auth/oidc/login", params={"next": "/wishes"})
    assert start.status_code == 303
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["redirect_uri"] == [CALLBACK]
    flow_cookie = next(
        c for c in start.headers.get_list("set-cookie") if c.startswith("audioarr_oidc=")
    )
    assert "Path=/api/v1/auth/oidc" in flow_cookie and "HttpOnly" in flow_cookie

    code, state = keycloak.authorize(start.headers["location"])
    done = await anonymous_client.get(
        "/api/v1/auth/oidc/callback", params={"code": code, "state": state}
    )

    assert done.status_code == 303
    assert done.headers["location"] == "/wishes"
    me = await anonymous_client.get("/api/v1/auth/me")
    assert me.json() == {
        "name": "alex",
        "method": "oidc",
        "role": "admin",
        "area": "admin",
        **KEYCLOAK_ADMIN_RIGHTS,
    }


@pytest.mark.usefixtures("configured")
async def test_a_keycloak_login_keeps_its_age_and_ends_after_a_week(
    app: FastAPI, anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    # Keycloak is asked at the login only: a locked account must not stay in for good.
    auth: AuthService = app.state.auth
    await keycloak_login(anonymous_client, keycloak)
    session = auth.read_session(anonymous_client.cookies["audioarr_session"])
    assert session is not None

    def browser_from(days: float) -> None:
        older = auth.codec.issue_session(
            session.principal,
            csrf_token=session.csrf_token,
            logged_in_at=int(time.time() - days * 86400),
        )
        anonymous_client.cookies.clear()
        anonymous_client.cookies.set("audioarr_session", auth.encode_session(older))

    browser_from(days=6)
    revoked = await anonymous_client.post(
        "/api/v1/auth/sessions/revoke", headers={"X-CSRF-Token": session.csrf_token}
    )
    assert revoked.status_code == 204, revoked.text
    cookie = next(
        c for c in revoked.headers.get_list("set-cookie") if c.startswith("audioarr_session=")
    )
    fresh = auth.read_session(cookie.split(";")[0].split("=", 1)[1])
    assert fresh is not None
    assert time.time() - fresh.logged_in_at > 5 * 86400

    browser_from(days=8)
    assert (await anonymous_client.get("/api/v1/auth/me")).status_code == 401


@pytest.mark.usefixtures("configured")
async def test_only_allowed_groups_may_log_in(
    signed_in: httpx.AsyncClient, anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    await signed_in.patch("/api/v1/auth/oidc", json={"allowed_groups": ["/admins", " "]})
    assert (await signed_in.get("/api/v1/auth/settings")).json()["oidc"]["allowed_groups"] == [
        "admins"
    ]

    refused = await keycloak_login(anonymous_client, keycloak)
    assert refused.headers["location"] == "/login?error=oidc_forbidden"
    assert (await anonymous_client.get("/api/v1/auth/me")).status_code == 401

    await signed_in.patch("/api/v1/auth/oidc", json={"allowed_groups": ["admins", "audioarr"]})
    allowed = await keycloak_login(anonymous_client, keycloak)
    assert allowed.headers["location"] == "/wishes"


@pytest.mark.usefixtures("configured")
@pytest.mark.parametrize(
    "next_path", ["//evil.test/x", "https://evil.test", "/\\evil.test", "/api/v1/auth/me"]
)
async def test_next_path_cannot_leave_the_site(
    anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak, next_path: str
) -> None:
    done = await keycloak_login(anonymous_client, keycloak, next_path)

    assert done.headers["location"] == "/"


@pytest.mark.usefixtures("configured")
async def test_callback_without_the_flow_cookie_is_refused(
    anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    start = await anonymous_client.get("/api/v1/auth/oidc/login")
    code, state = keycloak.authorize(start.headers["location"])
    anonymous_client.cookies.clear()

    done = await anonymous_client.get(
        "/api/v1/auth/oidc/callback", params={"code": code, "state": state}
    )

    assert done.headers["location"] == "/login?error=oidc_state"


@pytest.mark.usefixtures("configured")
async def test_callback_with_another_state_is_refused(
    anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    start = await anonymous_client.get("/api/v1/auth/oidc/login")
    code, _ = keycloak.authorize(start.headers["location"])

    done = await anonymous_client.get(
        "/api/v1/auth/oidc/callback", params={"code": code, "state": "forged"}
    )

    assert done.headers["location"] == "/login?error=oidc_state"


@pytest.mark.usefixtures("configured")
async def test_cancel_at_keycloak(anonymous_client: httpx.AsyncClient) -> None:
    done = await anonymous_client.get(
        "/api/v1/auth/oidc/callback", params={"error": "access_denied", "state": "x"}
    )

    assert done.headers["location"] == "/login?error=oidc_denied"


@pytest.mark.usefixtures("configured")
async def test_bad_token_ends_on_the_login_page(
    anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    keycloak.sign_with_other_key = True

    done = await keycloak_login(anonymous_client, keycloak)

    assert done.headers["location"] == "/login?error=oidc_token"


async def test_disabled_oidc_sends_back_to_the_login_page(
    anonymous_client: httpx.AsyncClient,
) -> None:
    done = await anonymous_client.get("/api/v1/auth/oidc/login")

    assert done.status_code == 303
    assert done.headers["location"] == "/login?error=oidc_disabled"


@pytest.mark.usefixtures("configured")
async def test_keycloak_user_may_set_the_local_password_without_the_old_one(
    anonymous_client: httpx.AsyncClient, keycloak: FakeKeycloak, app: FastAPI
) -> None:
    auth: AuthService = app.state.auth
    await auth.setup(
        code=auth._setup_code or "", username="admin", password="Altes Passwort 1", client="t"
    )
    await keycloak_login(anonymous_client, keycloak)

    response = await anonymous_client.post(
        "/api/v1/auth/password",
        json={"new_password": "Neues Passwort 2"},
        headers={"X-CSRF-Token": anonymous_client.cookies["audioarr_csrf"]},
    )

    assert response.status_code == 204
    assert (await anonymous_client.get("/api/v1/auth/me")).status_code == 200


@pytest.mark.usefixtures("configured")
async def test_connection_test(signed_in: httpx.AsyncClient) -> None:
    result = (await signed_in.post("/api/v1/auth/oidc/test")).json()

    assert result["ok"] is True


async def test_connection_test_names_missing_fields(signed_in: httpx.AsyncClient) -> None:
    result = (await signed_in.post("/api/v1/auth/oidc/test")).json()

    assert result == {
        "ok": False,
        "message": "Keycloak: es fehlt issuer_url, client_id",
        "version": None,
    }


async def test_invalid_oidc_settings_are_refused(signed_in: httpx.AsyncClient) -> None:
    response = await signed_in.patch("/api/v1/auth/oidc", json={"issuer_url": "keycloak.local"})

    assert response.status_code == 422
    assert "issuer_url" in response.json()["detail"]


async def test_removing_the_client_secret(signed_in: httpx.AsyncClient) -> None:
    await signed_in.patch("/api/v1/auth/oidc", json={"client_secret": "something-secret"})
    assert (await signed_in.get("/api/v1/auth/settings")).json()["oidc"][
        "client_secret_set"
    ] is True

    await signed_in.patch("/api/v1/auth/oidc", json={"client_secret": ""})

    assert (await signed_in.get("/api/v1/auth/settings")).json()["oidc"][
        "client_secret_set"
    ] is False


async def test_public_url_overrides_the_redirect_uri(signed_in: httpx.AsyncClient) -> None:
    response = await signed_in.patch(
        "/api/v1/auth/oidc", json={"public_url": "https://audioarr.example.test/"}
    )

    assert response.json()["redirect_uri"] == (
        "https://audioarr.example.test/api/v1/auth/oidc/callback"
    )
