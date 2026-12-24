import json
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.config import Settings
from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import (
    AppSettings,
    AuthSettings,
    InvalidSettingError,
    PathMapping,
    ProwlarrSettings,
    PushSettings,
    SettingsStore,
    UnknownSettingError,
    section_classes,
)
from audioarr.core.types import Language
from audioarr.db.models import Setting
from audioarr.logging import redact

API_KEY = "prowlarr-0123456789abcdef"


@pytest.fixture
def cipher(tmp_path: Path) -> SecretCipher:
    return SecretCipher.load_or_create(tmp_path / "secret.key")


@pytest.fixture
async def store(
    session_factory: async_sessionmaker[AsyncSession], cipher: SecretCipher
) -> SettingsStore:
    settings_store = SettingsStore(session_factory, cipher)
    await settings_store.load()
    return settings_store


async def _raw_settings(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, str]:
    async with session_factory() as session:
        rows = (await session.execute(text("SELECT key, value FROM settings"))).all()
    return {row[0]: row[1] for row in rows}


async def test_an_empty_database_gives_the_defaults(store: SettingsStore) -> None:
    assert store.current == AppSettings()
    assert store.current.general.default_language is Language.DE
    assert store.current.qbittorrent.category == "audioarr"
    assert store.current.prowlarr.api_key is None


async def test_settings_survive_a_restart(
    store: SettingsStore,
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696/", "api_key": API_KEY})
    await store.update(
        "qbittorrent",
        {
            "url": "http://192.168.1.100:8081",
            "path_mappings": [{"remote": "/downloads", "local": "/data/downloads/torrents"}],
        },
    )

    restarted = SettingsStore(session_factory, cipher)
    settings = await restarted.load()

    assert settings.prowlarr.url == "http://prowlarr:9696"
    assert settings.prowlarr.api_key is not None
    assert settings.prowlarr.api_key.get_secret_value() == API_KEY
    assert settings.qbittorrent.path_mappings == (
        PathMapping(remote="/downloads", local="/data/downloads/torrents"),
    )
    assert settings == store.current


async def test_secrets_are_stored_encrypted(
    store: SettingsStore, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": API_KEY})

    raw = await _raw_settings(session_factory)

    assert json.loads(raw["prowlarr.url"]) == "http://prowlarr:9696"
    assert API_KEY not in raw["prowlarr.api_key"]
    assert API_KEY not in json.dumps(raw)
    async with session_factory() as session:
        row = (
            await session.scalars(select(Setting).where(Setting.key == "prowlarr.api_key"))
        ).one()
    assert row.is_secret


async def test_secrets_never_leave_through_the_public_view_or_repr(store: SettingsStore) -> None:
    section = await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": API_KEY})

    assert section.public_dump() == {
        "url": "http://prowlarr:9696",
        "api_key_set": True,
        "indexer_id": "",
        "usenet": False,
    }
    assert API_KEY not in repr(store.current)
    assert API_KEY not in str(section)
    assert API_KEY not in store.current.model_dump_json()


def test_every_section_hides_all_its_secrets() -> None:
    # Guards new sections: whatever is typed as a secret must not show up in the public view.
    for name, section_class in section_classes().items():
        secrets = section_class.secret_fields()
        filled = section_class.model_validate(
            {field: SecretStr(f"secret-value-of-{field}") for field in secrets}
        )
        public = json.dumps(filled.public_dump())

        assert "secret-value-of" not in public, name
        for field in secrets:
            assert field not in filled.public_dump(), f"{name}.{field}"
            assert filled.public_dump()[f"{field}_set"] is True

    assert ProwlarrSettings.secret_fields() == {"api_key"}


async def test_saved_secrets_are_masked_in_logs(store: SettingsStore) -> None:
    await store.update("audiobookshelf", {"token": "abs-token-9f8e7d6c5b4a"})

    assert redact("Authorization: Bearer abs-token-9f8e7d6c5b4a") == "Authorization: Bearer ***"


async def test_loaded_secrets_are_masked_in_logs(
    session_factory: async_sessionmaker[AsyncSession], cipher: SecretCipher
) -> None:
    # Written behind the back of the logging module, as if by an earlier run of the program.
    async with session_factory() as session:
        session.add(
            Setting(
                key="hardcover.token",
                value=cipher.encrypt("hardcover-token-from-last-run"),
                is_secret=True,
            )
        )
        await session.commit()
    assert "hardcover-token-from-last-run" in redact("hardcover-token-from-last-run")

    await SettingsStore(session_factory, cipher).load()

    assert redact("token=hardcover-token-from-last-run") == "token=***"


async def test_fields_that_are_not_mentioned_keep_their_value(store: SettingsStore) -> None:
    await store.update("qbittorrent", {"url": "http://qbit:8081", "password": "pw-123456"})

    section = await store.update("qbittorrent", {"username": "admin"})

    assert section.public_dump()["url"] == "http://qbit:8081"
    assert section.public_dump()["username"] == "admin"
    assert section.public_dump()["password_set"] is True
    assert store.current.qbittorrent.password is not None
    assert store.current.qbittorrent.password.get_secret_value() == "pw-123456"


@pytest.mark.parametrize("empty", [None, "", "   "])
async def test_an_empty_value_removes_a_secret(
    store: SettingsStore,
    session_factory: async_sessionmaker[AsyncSession],
    empty: str | None,
) -> None:
    await store.update("prowlarr", {"api_key": API_KEY})

    section = await store.update("prowlarr", {"api_key": empty})

    assert section.public_dump()["api_key_set"] is False
    assert "prowlarr.api_key" not in await _raw_settings(session_factory)


async def test_pasted_whitespace_around_a_token_is_dropped(store: SettingsStore) -> None:
    await store.update("prowlarr", {"api_key": f"  {API_KEY}\n"})

    assert store.current.prowlarr.api_key is not None
    assert store.current.prowlarr.api_key.get_secret_value() == API_KEY


async def test_unknown_sections_and_fields_are_refused(store: SettingsStore) -> None:
    with pytest.raises(UnknownSettingError):
        await store.update("sonarr", {"url": "http://sonarr"})
    with pytest.raises(UnknownSettingError, match="apikey"):
        await store.update("prowlarr", {"apikey": API_KEY})


async def test_invalid_values_are_refused_without_echoing_them(
    store: SettingsStore, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    pasted = "prowlarr:9696/?apikey=should-not-be-echoed"

    with pytest.raises(InvalidSettingError) as caught:
        await store.update("prowlarr", {"url": pasted})

    assert list(caught.value.errors) == ["url"]
    assert "should-not-be-echoed" not in str(caught.value)
    assert caught.value.__cause__ is None
    # Nothing was saved, neither in memory nor in the database.
    assert store.current.prowlarr.url == ""
    assert await _raw_settings(session_factory) == {}


async def test_secrets_of_a_lost_key_count_as_not_set(
    store: SettingsStore,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": API_KEY})
    new_key = SecretCipher.load_or_create(tmp_path / "new.key")

    with caplog.at_level(logging.WARNING):
        settings = await SettingsStore(session_factory, new_key).load()

    assert settings.prowlarr.url == "http://prowlarr:9696"
    assert settings.prowlarr.api_key is None
    assert "prowlarr.api_key" in caplog.text


async def test_stored_values_that_no_longer_fit_fall_back_to_the_default(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with session_factory() as session:
        session.add_all(
            [
                Setting(key="general.default_language", value='"fr"'),
                Setting(key="qbittorrent.category", value='"hoerbuch"'),
                Setting(key="qbittorrent.url", value="{broken json"),
                Setting(key="qbittorrent.removed_in_this_version", value="1"),
                Setting(key="retired_section.value", value="1"),
                # A secret must never be read from a row that is not marked as one.
                Setting(key="prowlarr.api_key", value='"plaintext"', is_secret=False),
            ]
        )
        await session.commit()

    with caplog.at_level(logging.WARNING):
        settings = await SettingsStore(session_factory, cipher).load()

    assert settings.general.default_language is Language.DE
    assert settings.qbittorrent.category == "hoerbuch"
    assert settings.qbittorrent.url == ""
    assert settings.prowlarr.api_key is None
    assert "general.default_language" in caplog.text


async def test_current_is_not_available_before_load(
    session_factory: async_sessionmaker[AsyncSession], cipher: SecretCipher
) -> None:
    with pytest.raises(RuntimeError):
        _ = SettingsStore(session_factory, cipher).current


async def test_the_application_loads_the_settings_at_start(
    app: FastAPI, settings: Settings
) -> None:
    store: SettingsStore = app.state.settings_store

    # The start creates the key for the session cookies and the key pair for Web Push,
    # everything else keeps its default.
    assert store.current.auth.session_key is not None
    assert store.current.push.vapid_private_key is not None
    assert store.current.push.vapid_public_key
    assert (
        store.current.model_copy(update={"auth": AuthSettings(), "push": PushSettings()})
        == AppSettings()
    )
    assert settings.secret_key_path.exists()
    assert settings.secret_key_path.parent == settings.config_dir


async def test_preview_merges_like_update_but_stores_nothing(
    store: SettingsStore, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": API_KEY})
    before = await _raw_settings(session_factory)

    preview = store.preview("prowlarr", {"url": "http://prowlarr:9696/indexer/"})

    assert isinstance(preview, ProwlarrSettings)
    assert preview.url == "http://prowlarr:9696/indexer"
    assert preview.api_key is not None
    assert preview.api_key.get_secret_value() == API_KEY
    assert store.preview("prowlarr", {"api_key": "  "}).public_dump()["api_key_set"] is False
    assert store.current.prowlarr.url == "http://prowlarr:9696"
    assert await _raw_settings(session_factory) == before


async def test_preview_refuses_like_update(store: SettingsStore) -> None:
    with pytest.raises(InvalidSettingError):
        store.preview("prowlarr", {"url": "prowlarr:9696"})
    with pytest.raises(UnknownSettingError):
        store.preview("prowlarr", {"nope": 1})
    with pytest.raises(UnknownSettingError):
        store.preview("nope", {})
