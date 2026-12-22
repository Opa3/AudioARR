"""The search in the settings: the index this app tells Filmarr, and Filmarr's index for the
page of the settings (``docs/einstellungen.md#suche-in-den-einstellungen``)."""

import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.config import Settings
from audioarr.core.settings_search.index import MAX_ENTRIES

from ..fakes import FakeAdapters
from ..integrations.fake_filmarr import (
    FILMARR_KEY,
    FILMARR_PUBLIC_URL,
    FILMARR_URL,
    FakeFilmarr,
)

INDEX_ROUTE = "/api/v1/settings-search/index"


def _entry(entry_id: str = "radarr.url", **fields: Any) -> dict[str, Any]:
    return {
        "id": entry_id,
        "kind": "field",
        "tab": "Verbindungen",
        "group": "Radarr",
        "label": "Adresse",
        "text": "Wo Radarr erreichbar ist.",
        "keywords": "",
        "path": "/settings/connections#radarr-url",
        **fields,
    }


def _index(*entries: dict[str, Any], app: str = "filmarr") -> dict[str, Any]:
    return {"app": app, "version": "0.4.0", "entries": list(entries)}


def _write_build(settings: Settings, content: Any) -> None:
    """What `pnpm build` leaves next to the UI."""
    settings.static_dir.mkdir(parents=True, exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content)
    (settings.static_dir / "settings-index.json").write_text(text, encoding="utf-8")


async def _connect(app: FastAPI, filmarr: FakeFilmarr) -> None:
    adapters = FakeAdapters()
    adapters.fake_filmarr = filmarr
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "filmarr",
        {"url": FILMARR_URL, "api_key": FILMARR_KEY, "public_url": FILMARR_PUBLIC_URL},
    )


async def _switch_on(app: FastAPI) -> None:
    await app.state.settings_store.update("settings_search", {"other_app": True})


# ------------------------------------------------------------------ what this app tells


async def test_without_a_build_the_index_is_empty(client: httpx.AsyncClient) -> None:
    answer = await client.get(INDEX_ROUTE)

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["app"] == "audioarr"
    assert body["version"]
    assert body["entries"] == []


async def test_the_index_has_the_entries_of_the_language_asked_for(
    settings: Settings, client: httpx.AsyncClient
) -> None:
    german = _entry("qbittorrent.category", label="Kategorie")
    english = _entry("qbittorrent.category", label="Category")
    _write_build(settings, {"de": [german], "en": [english]})

    de = await client.get(INDEX_ROUTE)
    en = await client.get(INDEX_ROUTE, params={"lang": "en"})

    assert [entry["label"] for entry in de.json()["entries"]] == ["Kategorie"]
    assert [entry["label"] for entry in en.json()["entries"]] == ["Category"]
    assert de.json()["entries"][0]["path"] == "/settings/connections#radarr-url"


async def test_another_language_is_refused(client: httpx.AsyncClient) -> None:
    answer = await client.get(INDEX_ROUTE, params={"lang": "fr"})

    assert answer.status_code == 422


@pytest.mark.parametrize(
    "broken",
    [
        "not json at all",
        "[]",
        {"de": "nothing"},
        {"de": [{"id": "x"}]},
        {"de": [_entry(path="//elsewhere.test/x")]},
        {"de": [_entry(path="settings/x")]},
        {"de": [_entry(kind="page")]},
    ],
)
async def test_a_broken_build_file_gives_an_empty_index(
    settings: Settings, client: httpx.AsyncClient, broken: Any
) -> None:
    _write_build(settings, broken)

    answer = await client.get(INDEX_ROUTE)

    assert answer.status_code == 200, answer.text
    assert answer.json()["entries"] == []


async def test_the_index_follows_a_new_build(settings: Settings, client: httpx.AsyncClient) -> None:
    _write_build(settings, {"de": [_entry(label="Alt")]})
    first = await client.get(INDEX_ROUTE)
    _write_build(settings, {"de": [_entry(label="Neu"), _entry("b", label="Zwei")]})
    second = await client.get(INDEX_ROUTE)

    assert [entry["label"] for entry in first.json()["entries"]] == ["Alt"]
    assert [entry["label"] for entry in second.json()["entries"]] == ["Neu", "Zwei"]


async def test_the_index_needs_a_login(anonymous_client: httpx.AsyncClient) -> None:
    assert (await anonymous_client.get(INDEX_ROUTE)).status_code == 401
    assert (await anonymous_client.get("/api/v1/settings-search/other")).status_code == 401


# ---------------------------------------------------------------------- Filmarr's index


async def test_the_other_app_is_not_asked_while_the_search_is_off(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    filmarr = FakeFilmarr(routes={INDEX_ROUTE: _index(_entry())})
    await _connect(app, filmarr)

    answer = await client.get("/api/v1/settings-search/other")

    assert app.state.settings_store.current.settings_search.other_app is False
    assert answer.json() == {
        "enabled": False,
        "app": "filmarr",
        "name": "Filmarr",
        "state": "off",
        "message": None,
        "version": None,
        "url": None,
        "entries": [],
    }
    assert filmarr.requests == []


async def test_the_other_apps_entries_come_with_the_address_in_that_app(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await _switch_on(app)
    filmarr = FakeFilmarr(
        routes={
            INDEX_ROUTE: _index(
                _entry("radarr.url", label="Adresse"),
                _entry("card:quality", kind="card", group="", label="Qualität"),
            )
        }
    )
    await _connect(app, filmarr)

    answer = await client.get("/api/v1/settings-search/other", params={"lang": "en"})

    body = answer.json()
    assert (body["enabled"], body["state"], body["version"]) == (True, "ok", "0.4.0")
    assert body["url"] == f"{FILMARR_PUBLIC_URL}/"
    assert [entry["href"] for entry in body["entries"]] == [
        f"{FILMARR_PUBLIC_URL}/settings/connections#radarr-url"
    ] * 2
    assert body["entries"][0]["label"] == "Adresse"
    request = filmarr.requests[-1]
    assert request.url.params["lang"] == "en"
    assert request.headers["x-api-key"] == FILMARR_KEY


@pytest.mark.parametrize(
    ("setup", "state"),
    [
        ("unset", "not_set_up"),
        ("down", "unreachable"),
        ("key", "refused"),
        ("old", "outdated"),
        ("noindex", "invalid"),
        ("other_app", "invalid"),
        ("garbled", "invalid"),
        ("nested", "invalid"),
        ("elsewhere", "invalid"),
        ("backslash", "invalid"),
        ("too_many", "invalid"),
    ],
)
async def test_the_search_works_without_the_other_app(
    app: FastAPI, client: httpx.AsyncClient, setup: str, state: str
) -> None:
    await _switch_on(app)
    filmarr = FakeFilmarr(routes={INDEX_ROUTE: {"hello": "world"}})
    if setup != "unset":
        await _connect(app, filmarr)
    if setup == "down":
        filmarr.down = True
    if setup == "key":
        await app.state.settings_store.update("filmarr", {"api_key": "wrong-key-0123456789abcdef"})
    if setup == "old":
        filmarr.routes.clear()
    if setup == "other_app":
        filmarr.routes[INDEX_ROUTE] = _index(_entry(), app="audioarr")
    if setup == "garbled":
        # Says it is compressed and is not: reading the answer fails inside httpx.
        filmarr.routes[INDEX_ROUTE] = httpx.Response(
            200, stream=httpx.ByteStream(b"not gzip"), headers={"content-encoding": "gzip"}
        )
    if setup == "nested":
        filmarr.routes[INDEX_ROUTE] = httpx.Response(
            200, content=b"[" * 200_000, headers={"content-type": "application/json"}
        )
    if setup == "elsewhere":
        # A path that is none would move the link to another host.
        filmarr.routes[INDEX_ROUTE] = _index(_entry(path="//evil.test/settings"))
    if setup == "backslash":
        filmarr.routes[INDEX_ROUTE] = _index(_entry(path="/\\evil.test"))
    if setup == "too_many":
        filmarr.routes[INDEX_ROUTE] = _index(*[_entry(str(n)) for n in range(MAX_ENTRIES + 1)])

    answer = await client.get("/api/v1/settings-search/other")

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["enabled"] is True
    assert body["state"] == state
    assert body["entries"] == []


async def test_a_long_text_of_the_other_app_is_cut_not_refused(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    await _switch_on(app)
    long = _entry("radarr.url", label="L" * 500, text="T" * 2000, group="G" * 500)
    await _connect(app, FakeFilmarr(routes={INDEX_ROUTE: _index(long)}))

    answer = await client.get("/api/v1/settings-search/other")

    entry = answer.json()["entries"][0]
    assert (len(entry["label"]), len(entry["text"]), len(entry["group"])) == (300, 600, 120)


# ---------------------------------------------------------------------------- the switch


async def test_the_switch_is_a_setting_that_is_off(client: httpx.AsyncClient) -> None:
    before = await client.get("/api/v1/settings/settings_search")
    saved = await client.patch("/api/v1/settings/settings_search", json={"other_app": True})

    assert before.json() == {"other_app": False}
    assert saved.json() == {"other_app": True}
