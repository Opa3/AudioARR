"""Taking over settings from Filmarr: what is offered, how it compares, what is written
(``docs/einstellungen-teilen.md``)."""

from typing import Any

import pytest
from fastapi import FastAPI

from audioarr.core.companion import apply, compare, offer
from audioarr.core.companion.transfer import layout
from audioarr.core.settings import SettingsStore


@pytest.fixture
def store(app: FastAPI) -> SettingsStore:
    store: SettingsStore = app.state.settings_store
    return store


# -------------------------------------------------------------------------------- offer


async def test_only_what_holds_something_of_its_own_is_offered(store: SettingsStore) -> None:
    await store.update(
        "ai",
        {
            "provider": "anthropic",
            "anthropic_api_key": "sk-ant-secret-0123456789",
            "anthropic_model": "claude-sonnet-5-5",
            "max_tokens_per_day": 5_000,
        },
    )
    await store.update("ntfy", {"enabled": True, "topic": "medien"})

    ai = offer(store.current, "ai")
    channels = offer(store.current, "channels")

    # Secrets travel in plain text; the limits and the empty fields stay at home.
    assert ai == {
        "ai": {
            "provider": "anthropic",
            "anthropic_api_key": "sk-ant-secret-0123456789",
            "anthropic_model": "claude-sonnet-5-5",
        }
    }
    # The default address of ntfy is nothing of the person's own, the switch is no access data.
    assert channels == {"ntfy": {"topic": "medien"}}
    assert offer(store.current, "downloads") == {}


async def test_the_groups_name_no_switch_and_no_limit() -> None:
    for group in ("ai", "channels", "downloads"):
        for fields in layout(group).values():
            assert not {"enabled", "groups", "category", "save_path", "path_mappings"} & set(fields)
            assert not any(name.startswith("max_") for name in fields)


async def test_a_list_of_providers_goes_over_as_names(store: SettingsStore) -> None:
    await store.update(
        "ai", {"gemini_api_key": "gemini-key-0123456789", "fallback_providers": ["gemini"]}
    )

    assert offer(store.current, "ai")["ai"]["fallback_providers"] == ["gemini"]


# ------------------------------------------------------------------------------ compare


async def test_every_field_is_new_the_same_or_different(store: SettingsStore) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": "own-key-0123456789"})
    await store.update("sabnzbd", {"url": "http://sab:8080"})
    offered: dict[str, dict[str, Any]] = {
        "prowlarr": {"url": "http://gluetun:9696", "api_key": "own-key-0123456789"},
        "sabnzbd": {"url": "http://sab:8080", "api_key": "sab-key-0123456789"},
        "qbittorrent": {"url": "http://gluetun:8081", "password": "pw-0123456789"},
    }

    rows = {(r.section, r.field): r for r in compare(store.current, "downloads", offered)}

    assert rows["prowlarr", "url"].status == "different"
    assert rows["prowlarr", "url"].own == "http://prowlarr:9696"
    assert rows["prowlarr", "url"].other == "http://gluetun:9696"
    assert rows["prowlarr", "api_key"].status == "same"
    assert rows["sabnzbd", "url"].status == "same"
    assert rows["sabnzbd", "api_key"].status == "new"
    assert rows["qbittorrent", "url"].status == "new"
    # A secret is compared, never shown.
    secret = rows["sabnzbd", "api_key"]
    assert secret.secret is True
    assert secret.own is None
    assert secret.other is None
    assert rows["qbittorrent", "password"].other is None


async def test_what_the_other_app_has_and_this_one_does_not_know_is_ignored(
    store: SettingsStore,
) -> None:
    offered: dict[str, dict[str, Any]] = {
        "ntfy": {"topic": "medien", "from_the_future": "x"},
        "pigeon": {"loft": "north"},
    }

    rows = compare(store.current, "channels", offered)

    assert [(r.section, r.field) for r in rows] == [("ntfy", "topic")]


# --------------------------------------------------------------------------------- apply


async def test_new_fields_are_written_and_different_ones_kept(store: SettingsStore) -> None:
    await store.update("sabnzbd", {"url": "http://own-sab:8080"})
    offered: dict[str, dict[str, Any]] = {
        "sabnzbd": {"url": "http://other-sab:8080", "api_key": "sab-key-0123456789"},
        "prowlarr": {"url": "http://gluetun:9696"},
    }

    result = await apply(store, "downloads", offered, overwrite=False)

    assert result.applied == 2
    assert result.errors == {}
    assert store.current.sabnzbd.url == "http://own-sab:8080"
    assert store.current.sabnzbd.api_key is not None
    assert store.current.sabnzbd.api_key.get_secret_value() == "sab-key-0123456789"
    assert store.current.prowlarr.url == "http://gluetun:9696"


async def test_overwrite_replaces_what_is_different(store: SettingsStore) -> None:
    await store.update("sabnzbd", {"url": "http://own-sab:8080"})

    result = await apply(
        store, "downloads", {"sabnzbd": {"url": "http://other-sab:8080"}}, overwrite=True
    )

    assert result.applied == 1
    assert store.current.sabnzbd.url == "http://other-sab:8080"


async def test_taking_over_leaves_everything_else_of_the_section_alone(
    store: SettingsStore,
) -> None:
    await store.update("ntfy", {"enabled": True, "url": "https://ntfy.example.org"})

    await apply(store, "channels", {"ntfy": {"topic": "medien"}}, overwrite=False)

    ntfy = store.current.ntfy
    assert (ntfy.enabled, ntfy.url, ntfy.topic) == (True, "https://ntfy.example.org", "medien")


async def test_a_section_with_a_value_this_version_refuses_is_left_as_it_is(
    store: SettingsStore,
) -> None:
    offered: dict[str, dict[str, Any]] = {
        "ai": {"provider": "a_provider_from_the_future", "anthropic_model": "claude-x"},
        "ntfy": {"topic": "medien"},
    }

    result = await apply(store, "ai", offered, overwrite=False)
    other = await apply(store, "channels", offered, overwrite=False)

    assert result.applied == 0
    assert list(result.errors) == ["ai"]
    assert "provider" in result.errors["ai"]
    assert "a_provider_from_the_future" not in result.errors["ai"]
    assert store.current.ai.anthropic_model == ""
    assert other.applied == 1
    assert store.current.ntfy.topic == "medien"
