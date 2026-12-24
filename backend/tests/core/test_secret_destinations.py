"""A stored secret stays with the server it was entered for (``core/settings/destinations.py``)."""

from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.companion import apply
from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import InvalidSettingError, SettingsStore, section_classes
from audioarr.core.settings.destinations import same_server

SECRET = "stored-secret-0123456789"


@pytest.fixture
async def store(session_factory: async_sessionmaker[AsyncSession]) -> SettingsStore:
    settings = SettingsStore(session_factory, SecretCipher(Fernet.generate_key()))
    await settings.load()
    return settings


@pytest.mark.parametrize(
    ("before", "after", "same"),
    [
        ("http://prowlarr:9696", "http://prowlarr:9696/prowlarr", True),
        ("https://abs.example.com", "https://ABS.example.com:443", True),
        ("http://abs.example.com", "https://abs.example.com", False),
        ("http://prowlarr:9696", "http://prowlarr:9697", False),
        ("http://prowlarr:9696", "http://prowlarr:9696@other.example.com", False),
        ("", "http://prowlarr:9696", False),
        ("mail.example.com", "mail.example.org", False),
        (587, 587, True),
        (587, 25, False),
    ],
)
def test_which_addresses_are_the_same_server(before: object, after: object, same: bool) -> None:
    assert same_server(before, after) is same


FIRST: dict[str, Any] = {"host": "mail.example.com", "port": 587, "security": "starttls"}
OTHER: dict[str, Any] = {"host": "mail.example.org", "port": 25, "security": "none"}
MOVES = [
    (section.section, secret, field)
    for section in section_classes().values()
    for secret, fields in section.secret_destinations.items()
    for field in fields
]


@pytest.mark.parametrize(("section", "secret", "field"), MOVES)
async def test_every_secret_has_to_be_entered_again_for_another_server(
    store: SettingsStore, section: str, secret: str, field: str
) -> None:
    fields = section_classes()[section].secret_destinations[secret]
    address = {name: FIRST.get(name, "http://first.example.com:8080") for name in fields}
    await store.update(section, {**address, secret: SECRET})
    changes = {field: OTHER.get(field, "http://second.example.com:8080")}

    with pytest.raises(InvalidSettingError) as tested:
        store.preview(section, changes)
    with pytest.raises(InvalidSettingError) as saved:
        await store.update(section, changes)
    for refused in (tested.value, saved.value):
        assert set(refused.errors) == {secret}
        assert SECRET not in str(refused)

    # With the secret for the new server, without any, or without a server it goes through.
    assert store.preview(section, {**changes, secret: "another"}).public_dump()[f"{secret}_set"]
    assert not store.preview(section, {**changes, secret: None}).public_dump()[f"{secret}_set"]
    if fields[0] == field:
        assert store.preview(section, {field: ""}).public_dump()[f"{secret}_set"]


async def test_the_way_over_an_empty_address_is_closed_too(store: SettingsStore) -> None:
    await store.update("prowlarr", {"url": "http://prowlarr:9696", "api_key": SECRET})
    await store.update("prowlarr", {"url": ""})

    with pytest.raises(InvalidSettingError):
        await store.update("prowlarr", {"url": "http://other.example.com"})


def test_a_new_secret_says_where_it_goes() -> None:
    """Secrets of sections with an address, that are not in ``secret_destinations``: they never
    leave AudioARR, or their server is fixed."""
    undeclared = {
        f"{name}.{secret}"
        for name, section in section_classes().items()
        if any(
            field.endswith(("url", "host")) and field not in ("public_url", "link_url")
            for field in section.model_fields
        )
        for secret in section.secret_fields() - set(section.secret_destinations)
    }
    fixed_providers = {
        f"ai.{name}_api_key"
        for name in (
            "anthropic",
            "deepseek",
            "gemini",
            "groq",
            "mistral",
            "moonshot",
            "ollama_cloud",
            "openai",
            "openrouter",
            "qwen",
            "xai",
            "zai",
        )
    }
    assert undeclared == fixed_providers | {
        "hermes.webhook_secret",  # signs the messages, is never sent itself
        "myanonamouse.session_id",  # only to MyAnonamouse, encrypted through the proxy
        "webhook.url",  # the address itself
    }


async def test_taking_over_an_address_takes_over_its_secret(store: SettingsStore) -> None:
    await store.update("prowlarr", {"url": "http://old:9696", "api_key": SECRET})
    await store.update("ntfy", {"url": "https://ntfy.example.com", "topic": "a", "token": SECRET})

    # The other app has the same key under another address: "same" is not taken over by itself.
    prowlarr = {"prowlarr": {"url": "http://new:9696", "api_key": SECRET}}
    result = await apply(store, "downloads", prowlarr, overwrite=True)
    assert (result.applied, result.errors) == (1, {})
    assert store.current.prowlarr.url == "http://new:9696"
    assert store.current.prowlarr.api_key == SecretStr(SECRET)

    # The other app has no token for its server: ours does not go there.
    ntfy = {"ntfy": {"url": "https://other.example.com", "topic": "b"}}
    result = await apply(store, "channels", ntfy, overwrite=True)
    assert (result.applied, result.errors) == (2, {})
    assert store.current.ntfy.url == "https://other.example.com"
    assert store.current.ntfy.token is None
