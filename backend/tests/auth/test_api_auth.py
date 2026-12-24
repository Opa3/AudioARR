"""Login over HTTP: setup, local login, sessions, CSRF, API key, throttling."""

import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from audioarr.config import Settings
from audioarr.core.auth import AuthMethod, AuthService, Principal, Role, TokenCodec
from audioarr.main import create_app
from tests.auth.rights import ADMIN_RIGHTS

PASSWORD = "Hörbuch-Abend 2026"
Browser = Callable[[], AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def auth(app: FastAPI) -> AuthService:
    service: AuthService = app.state.auth
    return service


@pytest.fixture
def browser(app: FastAPI) -> Browser:
    """A fresh browser: own cookie jar, no API key."""

    def open_browser() -> AbstractAsyncContextManager[httpx.AsyncClient]:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    return open_browser


@pytest.fixture
async def admin(auth: AuthService) -> AsyncIterator[None]:
    """The first start is finished: admin account ``admin`` exists."""
    code = auth._setup_code
    assert code is not None
    await auth.setup(code=code, username="admin", password=PASSWORD, client="test")
    yield


async def log_in(
    client: httpx.AsyncClient, username: str = "admin", password: str = PASSWORD
) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["audioarr_csrf"]}


# ------------------------------------------------------------------------- first start


async def test_first_start_requires_setup_and_protects_the_api(
    anonymous_client: httpx.AsyncClient,
) -> None:
    status = (await anonymous_client.get("/api/v1/auth/status")).json()

    assert status == {
        "authenticated": False,
        "user": None,
        "setup_required": True,
        "oidc": {"enabled": False, "provider_name": "Keycloak", "auto_redirect": False},
        "audiobookshelf": False,
        "app_url": "",
        "admin_url": "",
    }
    for path in ("/api/v1/system/status", "/api/v1/auth/me", "/api/docs", "/api/openapi.json"):
        assert (await anonymous_client.get(path)).status_code == 401, path
    assert (await anonymous_client.get("/healthz")).status_code == 200


async def test_setup_code_is_in_the_log(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app(Settings(config_dir=tmp_path / "config", static_dir=tmp_path / "static"))
    async with app.router.lifespan_context(app):
        code: str = app.state.auth._setup_code

    formatted = "-".join(code[i : i + 4] for i in range(0, 12, 4))
    assert f"setup code: {formatted}" in capsys.readouterr().out


async def test_setup_creates_the_admin_and_logs_in(
    anonymous_client: httpx.AsyncClient, auth: AuthService
) -> None:
    code = auth._setup_code
    assert code is not None
    body = {"setup_code": "WRONG-CODE-0000", "username": "alex", "password": PASSWORD}

    wrong = await anonymous_client.post("/api/v1/auth/setup", json=body)
    assert wrong.status_code == 401
    assert wrong.json()["detail"]["code"] == "invalid_setup_code"

    weak = await anonymous_client.post(
        "/api/v1/auth/setup", json={**body, "setup_code": code, "password": "short"}
    )
    assert weak.status_code == 422
    assert weak.json()["detail"]["code"] == "invalid_password"

    # Typed in lower case and without dashes: still accepted.
    ok = await anonymous_client.post(
        "/api/v1/auth/setup", json={**body, "setup_code": code.lower()}
    )
    assert ok.status_code == 200
    assert ok.json()["user"] == {
        "name": "alex",
        "method": "local",
        "role": "admin",
        "area": "admin",
        **ADMIN_RIGHTS,
    }
    assert ok.json()["setup_required"] is False

    cookies = ok.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("audioarr_session="))
    csrf_cookie = next(c for c in cookies if c.startswith("audioarr_csrf="))
    assert "HttpOnly" in session and "SameSite=lax" in session and "Path=/" in session
    assert "HttpOnly" not in csrf_cookie

    me = await anonymous_client.get("/api/v1/auth/me")
    assert me.json() == {
        "name": "alex",
        "method": "local",
        "role": "admin",
        "area": "admin",
        **ADMIN_RIGHTS,
    }

    again = await anonymous_client.post("/api/v1/auth/setup", json={**body, "setup_code": code})
    assert again.status_code == 409


async def test_reset_file_starts_the_setup_again(tmp_path: Path) -> None:
    settings = Settings(config_dir=tmp_path / "config", static_dir=tmp_path / "static")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        auth: AuthService = app.state.auth
        await auth.setup(
            code=auth._setup_code or "", username="admin", password=PASSWORD, client="t"
        )
        old_key = auth._auth.session_key

    reset = settings.config_dir / "reset-login"
    reset.touch()
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        auth = app.state.auth
        assert auth.setup_required
        assert auth._auth.session_key != old_key, "old sessions are logged out"
    assert not reset.exists()


# ------------------------------------------------------------------------ local login


@pytest.mark.usefixtures("admin")
async def test_login_and_logout(browser: Browser) -> None:
    async with browser() as client:
        assert (await log_in(client, password="wrong password")).status_code == 401
        assert (await log_in(client, username="nobody")).status_code == 401

        response = await log_in(client, username=" ADMIN ")
        assert response.status_code == 200
        assert response.json()["authenticated"] is True
        assert (await client.get("/api/v1/system/status")).status_code == 200

        assert (await client.post("/api/v1/auth/logout")).status_code == 200
        assert (await client.get("/api/v1/system/status")).status_code == 401


@pytest.mark.usefixtures("admin")
async def test_failed_logins_are_throttled(browser: Browser) -> None:
    async with browser() as client:
        for _ in range(5):
            assert (await log_in(client, password="wrong password")).status_code == 401

        blocked = await log_in(client)

    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert blocked.json()["detail"]["code"] == "throttled"


@pytest.mark.usefixtures("admin")
async def test_changing_requests_with_a_session_need_the_csrf_token(browser: Browser) -> None:
    async with browser() as client:
        await log_in(client)

        assert (await client.get("/api/v1/auth/settings")).status_code == 200
        missing = await client.post("/api/v1/auth/api-key")
        assert missing.status_code == 403
        wrong = await client.post("/api/v1/auth/api-key", headers={"X-CSRF-Token": "guess"})
        assert wrong.status_code == 403
        cross_site = await client.post(
            "/api/v1/auth/api-key", headers={**csrf(client), "Sec-Fetch-Site": "cross-site"}
        )
        assert cross_site.status_code == 403

        assert (await client.post("/api/v1/auth/api-key", headers=csrf(client))).status_code == 201


async def test_invalid_session_cookie_is_removed(anonymous_client: httpx.AsyncClient) -> None:
    anonymous_client.cookies.set("audioarr_session", "garbage")

    response = await anonymous_client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert any(
        c.startswith('audioarr_session=""') or c.startswith("audioarr_session=;")
        for c in response.headers.get_list("set-cookie")
    )


@pytest.mark.usefixtures("admin")
async def test_old_session_is_renewed_on_use(browser: Browser, auth: AuthService) -> None:
    key = auth._auth.session_key
    assert key is not None
    two_days_ago = TokenCodec(key.get_secret_value(), clock=lambda: time.time() - 2 * 86400)
    session = two_days_ago.issue_session(
        Principal(name="admin", method=AuthMethod.LOCAL, role=Role.ADMIN)
    )

    async with browser() as client:
        client.cookies.set("audioarr_session", two_days_ago.encode_session(session))
        response = await client.get("/api/v1/auth/me")

    assert response.status_code == 200
    renewed = [
        c for c in response.headers.get_list("set-cookie") if c.startswith("audioarr_session=")
    ]
    assert renewed
    fresh = auth.read_session(renewed[0].split(";")[0].split("=", 1)[1])
    assert fresh is not None
    assert fresh.csrf_token == session.csrf_token
    assert fresh.issued_at > session.issued_at


# ---------------------------------------------------------------------------- API key


async def test_api_key_is_shown_once_and_works_until_deleted(
    anonymous_client: httpx.AsyncClient, client: httpx.AsyncClient, signed_in: httpx.AsyncClient
) -> None:
    created = await signed_in.post("/api/v1/auth/api-key")
    assert created.status_code == 201
    key = created.json()["api_key"]
    headers = {"X-Api-Key": key}
    settings = await signed_in.get("/api/v1/auth/settings")
    assert settings.json()["api_key_set"] is True
    assert key not in settings.text

    # The fixture's key was replaced by the new one.
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    me = await anonymous_client.get("/api/v1/auth/me", headers=headers)
    assert me.json() == {
        "name": "api",
        "method": "api_key",
        "role": "admin",
        "area": "admin",
        **ADMIN_RIGHTS,
    }

    # No CSRF token needed: the key is not sent by the browser on its own.
    changed = await anonymous_client.patch("/api/v1/settings/general", json={}, headers=headers)
    assert changed.status_code == 200
    assert (await signed_in.delete("/api/v1/auth/api-key")).status_code == 204
    assert (await anonymous_client.get("/api/v1/auth/me", headers=headers)).status_code == 401


async def test_wrong_api_key_does_not_fall_back_to_the_session(
    anonymous_client: httpx.AsyncClient, auth: AuthService
) -> None:
    await anonymous_client.post(
        "/api/v1/auth/setup",
        json={"setup_code": auth._setup_code, "username": "admin", "password": PASSWORD},
    )
    assert (await anonymous_client.get("/api/v1/auth/me")).status_code == 200

    response = await anonymous_client.get("/api/v1/auth/me", headers={"X-Api-Key": "wrong"})

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid API key"}


# ---------------------------------------------------------------------- password, sessions


@pytest.mark.usefixtures("admin")
async def test_password_change_logs_out_other_sessions(browser: Browser) -> None:
    new_password = "Neues Passwort 2027"
    async with browser() as this, browser() as other:
        await log_in(this)
        await log_in(other)

        wrong = await this.post(
            "/api/v1/auth/password",
            json={"current_password": "not it at all", "new_password": new_password},
            headers=csrf(this),
        )
        assert wrong.status_code == 401
        missing = await this.post(
            "/api/v1/auth/password", json={"new_password": new_password}, headers=csrf(this)
        )
        assert missing.status_code == 401

        changed = await this.post(
            "/api/v1/auth/password",
            json={"current_password": PASSWORD, "new_password": new_password},
            headers=csrf(this),
        )
        assert changed.status_code == 204

        assert (await this.get("/api/v1/auth/me")).status_code == 200
        assert (await other.get("/api/v1/auth/me")).status_code == 401
        assert (await log_in(other)).status_code == 401
        assert (await log_in(other, password=new_password)).status_code == 200


@pytest.mark.usefixtures("admin")
async def test_log_out_everywhere_keeps_this_session(browser: Browser) -> None:
    async with browser() as this, browser() as other:
        await log_in(this)
        await log_in(other)

        response = await this.post("/api/v1/auth/sessions/revoke", headers=csrf(this))

        assert response.status_code == 204
        assert (await this.get("/api/v1/auth/me")).status_code == 200
        assert (await other.get("/api/v1/auth/me")).status_code == 401


# ------------------------------------------------------------------------------ OpenAPI


async def test_openapi_documents_the_api_key(client: httpx.AsyncClient) -> None:
    schema = (await client.get("/api/openapi.json")).json()

    assert schema["components"]["securitySchemes"]["APIKeyHeader"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-Api-Key",
        "description": schema["components"]["securitySchemes"]["APIKeyHeader"]["description"],
    }
    assert {"APIKeyHeader": []} in schema["paths"]["/api/v1/system/status"]["get"]["security"]
