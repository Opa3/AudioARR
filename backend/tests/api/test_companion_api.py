"""Settings that are entered once for both apps: what AudioARR hands out to Filmarr, and the
page that takes Filmarr's over (``docs/einstellungen-teilen.md``)."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from ..fakes import FakeAdapters
from ..integrations.fake_filmarr import FILMARR_KEY, FILMARR_URL, FakeFilmarr

SETTINGS = "/api/v1/companion/settings"
TRANSFER = "/api/v1/companion/transfer"
PATH = "/api/v1/companion/settings/downloads"


async def connect(app: FastAPI, filmarr: FakeFilmarr) -> None:
    adapters = FakeAdapters()
    adapters.fake_filmarr = filmarr
    app.state.adapters = adapters
    await app.state.settings_store.update("filmarr", {"url": FILMARR_URL, "api_key": FILMARR_KEY})


def handed_out(group: str = "downloads", **sections: dict[str, Any]) -> dict[str, Any]:
    return {
        "app": "filmarr",
        "version": "0.5.0",
        "group": group,
        "sections": sections,
    }


# ------------------------------------------------------------------ what AudioARR hands out


async def test_nothing_is_handed_out_while_the_switch_is_off(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await app.state.settings_store.update("sabnzbd", {"api_key": "sab-key-0123456789"})

    answer = await client.get(f"{SETTINGS}/downloads")

    assert answer.status_code == 409
    assert "sab-key-0123456789" not in answer.text


async def test_with_the_switch_on_the_api_key_gets_the_values_in_plain_text(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await app.state.settings_store.update(
        "sabnzbd", {"url": "http://sab:8080", "api_key": "sab-key-0123456789"}
    )
    await app.state.settings_store.update("filmarr", {"share_settings": True})

    answer = await client.get(f"{SETTINGS}/downloads")

    assert answer.status_code == 200
    body = answer.json()
    assert body["app"] == "audioarr"
    assert body["group"] == "downloads"
    assert body["version"]
    assert body["sections"] == {
        "sabnzbd": {"url": "http://sab:8080", "api_key": "sab-key-0123456789"}
    }


async def test_a_group_that_does_not_exist_is_refused(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await app.state.settings_store.update("filmarr", {"share_settings": True})

    answer = await client.get(f"{SETTINGS}/everything")

    assert answer.status_code == 422


async def test_a_browser_never_gets_the_values_not_even_an_admin(
    app: FastAPI, anonymous_client: httpx.AsyncClient
) -> None:
    code = app.state.auth._setup_code
    await app.state.auth.setup(
        code=code, username="admin", password="a-good-password-1", client="t"
    )
    await app.state.settings_store.update("filmarr", {"share_settings": True})
    await app.state.settings_store.update("sabnzbd", {"api_key": "sab-key-0123456789"})
    login = await anonymous_client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "a-good-password-1"}
    )
    assert login.status_code == 200

    answer = await anonymous_client.get(f"{SETTINGS}/downloads")

    assert answer.status_code == 403
    assert "sab-key-0123456789" not in answer.text


async def test_without_a_login_there_is_nothing_at_all(
    app: FastAPI, anonymous_client: httpx.AsyncClient
) -> None:
    await app.state.settings_store.update("filmarr", {"share_settings": True})

    assert (await anonymous_client.get(f"{SETTINGS}/ai")).status_code == 401


# ---------------------------------------------------------------- what the page asks Filmarr


async def test_without_the_connection_the_page_says_so(client: httpx.AsyncClient) -> None:
    answer = await client.get(f"{TRANSFER}/downloads")

    assert answer.status_code == 200
    assert answer.json() == {"state": "not_set_up", "message": None, "version": None, "rows": []}


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        (httpx.Response(409, json={"detail": "off"}), "off"),
        (httpx.Response(404, json={"detail": "Not Found"}), "outdated"),
        (httpx.Response(500, json={"detail": "boom"}), "unreachable"),
        (httpx.Response(200, text="<html>login</html>"), "invalid"),
        ({"hello": "world"}, "invalid"),
        (handed_out("ai"), "invalid"),
        ({**handed_out(), "app": "audioarr"}, "invalid"),
    ],
)
async def test_every_way_filmarr_can_fail_is_a_state_not_an_error(
    app: FastAPI, client: httpx.AsyncClient, answer: Any, state: str
) -> None:
    filmarr = FakeFilmarr(routes={PATH: answer})
    await connect(app, filmarr)

    body = (await client.get(f"{TRANSFER}/downloads")).json()

    assert body["state"] == state
    assert body["rows"] == []


async def test_a_wrong_key_and_a_stopped_filmarr_are_told_apart(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    filmarr = FakeFilmarr(routes={PATH: handed_out()})
    await connect(app, filmarr)

    filmarr.down = True
    assert (await client.get(f"{TRANSFER}/downloads")).json()["state"] == "unreachable"

    filmarr.down = False
    await app.state.settings_store.update("filmarr", {"api_key": "wrong-key-0123456789abcdef"})
    assert (await client.get(f"{TRANSFER}/downloads")).json()["state"] == "refused"


async def test_the_page_shows_how_the_values_compare_and_hides_the_secrets(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    filmarr = FakeFilmarr(
        routes={
            PATH: handed_out(
                prowlarr={"url": "http://gluetun:9696", "api_key": "prowlarr-key-0123456789"},
                sabnzbd={"url": "http://sab:8080"},
            )
        }
    )
    await connect(app, filmarr)
    await app.state.settings_store.update("sabnzbd", {"url": "http://sab:8080"})

    body = (await client.get(f"{TRANSFER}/downloads")).json()

    assert body["state"] == "ok"
    assert body["version"] == "0.5.0"
    assert [(r["section"], r["field"], r["status"]) for r in body["rows"]] == [
        ("prowlarr", "url", "new"),
        ("prowlarr", "api_key", "new"),
        ("sabnzbd", "url", "same"),
    ]
    assert "prowlarr-key-0123456789" not in str(body)
    assert filmarr.requests[-1].headers["x-api-key"] == FILMARR_KEY


async def test_taking_over_writes_what_is_new_and_then_shows_the_result(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    filmarr = FakeFilmarr(
        routes={
            PATH: handed_out(
                prowlarr={"url": "http://gluetun:9696", "api_key": "prowlarr-key-0123456789"},
                sabnzbd={"url": "http://other-sab:8080"},
            )
        }
    )
    await connect(app, filmarr)
    await app.state.settings_store.update("sabnzbd", {"url": "http://own-sab:8080"})

    answer = await client.post(f"{TRANSFER}/downloads")

    assert answer.status_code == 200
    body = answer.json()
    assert body["result"] == {"applied": 2, "errors": {}}
    settings = app.state.settings_store.current
    assert settings.prowlarr.url == "http://gluetun:9696"
    assert settings.prowlarr.api_key.get_secret_value() == "prowlarr-key-0123456789"
    assert settings.sabnzbd.url == "http://own-sab:8080"
    states = {(r["section"], r["field"]): r["status"] for r in body["preview"]["rows"]}
    assert states == {
        ("prowlarr", "url"): "same",
        ("prowlarr", "api_key"): "same",
        ("sabnzbd", "url"): "different",
    }


async def test_overwrite_is_only_done_when_asked_for(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    filmarr = FakeFilmarr(routes={PATH: handed_out(sabnzbd={"url": "http://other-sab:8080"})})
    await connect(app, filmarr)
    await app.state.settings_store.update("sabnzbd", {"url": "http://own-sab:8080"})

    answer = await client.post(f"{TRANSFER}/downloads", json={"overwrite": True})

    assert answer.json()["result"]["applied"] == 1
    assert app.state.settings_store.current.sabnzbd.url == "http://other-sab:8080"


async def test_nothing_is_taken_over_while_filmarr_does_not_hand_out(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await connect(app, FakeFilmarr(routes={PATH: httpx.Response(409, json={"detail": "off"})}))

    answer = await client.post(f"{TRANSFER}/downloads")

    assert answer.status_code == 409
