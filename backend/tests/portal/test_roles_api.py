"""Roles from Keycloak and single permissions per user over HTTP (AP-180)."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from tests.auth.keycloak import FakeKeycloak
from tests.fakes import WOT_DE
from tests.portal.conftest import Login

pytestmark = pytest.mark.usefixtures("metadata")


async def save_roles(signed_in: httpx.AsyncClient, **changes: Any) -> httpx.Response:
    current = (await signed_in.get("/api/v1/roles")).json()
    body = {
        "roles": [
            {"id": r["id"], "name": r["name"], "permissions": r["permissions"]}
            for r in current["roles"]
        ],
        "mappings": current["mappings"],
        "default_role": current["default_role"],
        **changes,
    }
    return await signed_in.put("/api/v1/roles", json=body)


@pytest.mark.usefixtures("keycloak")
async def test_roles_start_from_the_older_group_fields(signed_in: httpx.AsyncClient) -> None:
    roles = (await signed_in.get("/api/v1/roles")).json()

    assert roles["configured"] is False
    assert roles["mappings"] == [{"source": "group", "value": "admins", "role": "admin"}]
    assert roles["default_role"] == "user"
    assert [role["id"] for role in roles["roles"]] == [
        "admin",
        "approver",
        "trusted",
        "user",
        "guest",
    ]
    assert "admin" not in roles["overridable"]


async def test_approver_works_in_the_admin_area_on_requests_only(
    signed_in: httpx.AsyncClient, login: Login
) -> None:
    saved = await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "helpers", "role": "approver"},
        ],
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["configured"] is True

    async with login("anna") as anna:
        wish = (await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})).json()
        assert wish["status"] == "awaiting_approval"

    async with login("ben", groups=("helpers",)) as ben:
        me = (await ben.get("/api/v1/auth/me")).json()
        assert me["role"] == "user" and me["area"] == "admin" and me["role_id"] == "approver"
        assert "manage_requests" in me["permissions"]

        listed = (await ben.get("/api/v1/wishes")).json()
        assert [item["requested_by"] for item in listed] == ["anna"]
        assert listed[0]["actions"] == ["approve", "reject", "cancel"]
        assert (await ben.get("/api/v1/users")).status_code == 200

        approved = await ben.post(f"/api/v1/wishes/{wish['id']}/approve")
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "pending"

        # Own wishes of an approver start at once (auto_approve).
        own = await ben.post("/api/v1/wishes", json={"edition_asin": "B0STAND001"})
        assert own.json()["status"] == "pending"

        # Still no settings, library or user changes.
        assert (await ben.get("/api/v1/settings/general")).status_code == 403
        assert (await ben.get("/api/v1/roles")).status_code == 403
        assert (await ben.patch("/api/v1/users/1", json={})).status_code == 403


async def test_guest_browses_but_cannot_wish(signed_in: httpx.AsyncClient, login: Login) -> None:
    await save_roles(signed_in, default_role="guest")

    async with login("anna") as anna:
        assert (await anna.get("/api/v1/catalog/search", params={"q": "Jagd"})).status_code == 200
        refused = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert refused.status_code == 403
        # In the words of the request portal.
        assert refused.json()["detail"] == "Du darfst keine Hörbücher anfragen"
        assert (await anna.get("/api/v1/users/me")).json()["permissions"] == []


async def test_trusted_users_skip_the_approval(signed_in: httpx.AsyncClient, login: Login) -> None:
    await save_roles(
        signed_in,
        mappings=[
            {"source": "group", "value": "admins", "role": "admin"},
            {"source": "group", "value": "family", "role": "trusted"},
        ],
    )

    async with login("anna") as anna:
        wish = await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert wish.json()["status"] == "pending"
        series = await anna.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        assert series.status_code == 201, series.text
        profile = await anna.post(
            "/api/v1/wishes", json={"edition_asin": "B0RAD00003", "quality_profile_id": 1}
        )
        assert profile.status_code == 403


async def test_keycloak_roles_map_too(signed_in: httpx.AsyncClient, login: Login) -> None:
    await save_roles(
        signed_in,
        mappings=[{"source": "role", "value": "audioarr-approver", "role": "approver"}],
        default_role=None,
    )
    claims = {
        "realm_access": {"roles": ["offline_access"]},
        "resource_access": {"audioarr": {"roles": ["audioarr-approver"]}},
    }

    async with login("ben", claims=claims) as ben:
        assert (await ben.get("/api/v1/auth/me")).json()["role_id"] == "approver"

        # Without a mapping and without a default role the session ends at once.
        await save_roles(signed_in, mappings=[], default_role=None)
        assert (await ben.get("/api/v1/auth/me")).status_code == 401


async def test_unmapped_accounts_cannot_log_in(
    app: FastAPI, signed_in: httpx.AsyncClient, keycloak: FakeKeycloak
) -> None:
    await save_roles(signed_in, mappings=[], default_role=None)
    keycloak.claims = {"sub": "x", "preferred_username": "nobody", "groups": ["/family"]}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        start = await browser.get("/api/v1/auth/oidc/login", params={"next": "/app"})
        code, state = keycloak.authorize(start.headers["location"])
        done = await browser.get(
            "/api/v1/auth/oidc/callback", params={"code": code, "state": state}
        )

    assert done.headers["location"] == "/app/login?error=oidc_forbidden"


async def test_overrides_per_user(signed_in: httpx.AsyncClient, login: Login) -> None:
    async with login("anna"):
        pass
    anna = next(u for u in (await signed_in.get("/api/v1/users")).json() if u["login"] == "anna")

    changed = await signed_in.patch(
        f"/api/v1/users/{anna['id']}",
        json={"permission_overrides": {"auto_approve": True, "request_series": False}},
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["permission_overrides"] == {"auto_approve": True, "request_series": False}
    assert body["skip_approval"] is True
    assert body["permissions"] == ["request", "auto_approve", "report_issues"]

    async with login("anna") as browser:
        wish = await browser.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        assert wish.json()["status"] == "pending"
        series = await browser.post("/api/v1/wishes", json={"series_asin": WOT_DE})
        assert series.status_code == 403
        assert series.json()["detail"] == "Du darfst keine ganzen Serien anfragen"
        assert (await browser.get("/api/v1/users/me")).json()["requires_approval"] is False

    # admin can never be granted per user
    refused = await signed_in.patch(
        f"/api/v1/users/{anna['id']}", json={"permission_overrides": {"admin": True}}
    )
    assert refused.status_code == 422


async def test_saving_inconsistent_roles_is_refused(signed_in: httpx.AsyncClient) -> None:
    response = await signed_in.put("/api/v1/roles", json={"roles": [], "mappings": []})

    assert response.status_code == 422
    assert (await signed_in.get("/api/v1/roles")).json()["configured"] is False


async def test_profile_shows_keycloak_name_and_picture(login: Login) -> None:
    claims = {"name": "Anna Beispiel", "picture": "https://keycloak.test/anna.png"}
    async with login("anna", claims=claims) as anna:
        me = (await anna.get("/api/v1/users/me")).json()
        assert me["display_name"] == "Anna Beispiel"
        assert me["picture_url"] == "https://keycloak.test/anna.png"

        changed = await anna.patch("/api/v1/users/me", json={"default_language": "en"})
        assert changed.json()["own_language"] == "en"
        assert changed.json()["default_language"] == "en"


async def test_logout_at_keycloak_on_request(signed_in: httpx.AsyncClient, login: Login) -> None:
    async with login("anna") as anna:
        plain = (await anna.post("/api/v1/auth/logout")).json()
    assert plain == {"provider_logout_url": None}

    await signed_in.patch("/api/v1/auth/oidc", json={"logout_at_provider": True})
    async with login("anna") as anna:
        result = await anna.post("/api/v1/auth/logout", json={"return_to": "/app/login"})
        url = httpx.URL(result.json()["provider_logout_url"])
        assert url.path.endswith("/protocol/openid-connect/logout")
        assert url.params["client_id"] == "audioarr"
        assert url.params["post_logout_redirect_uri"] == "http://test/app/login"
        assert (await anna.get("/api/v1/auth/me")).status_code == 401
