"""The hint that a newer release is out (core/updates, api/v1/system.py#update)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.crypto import SecretCipher
from audioarr.core.settings import SettingsStore
from audioarr.core.updates import (
    UpdateChecker,
    image_name,
    parse_releases,
    parse_version,
)
from audioarr.core.updates.checker import MAX_BODY, MAX_NEWER
from tests.fakes import FakeAdapters
from tests.integrations.fake_github import GITHUB_TOKEN, release

type Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    return settings_store


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def adapters() -> FakeAdapters:
    fakes = FakeAdapters()
    fakes.fake_github.releases = [
        release("0.14.0", body="## Neu\n\n- Update-Hinweis"),
        release("0.13.0", body="Systemseite"),
        release("0.12.0"),
    ]
    return fakes


def checker_for(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock, current: str = "0.13.0"
) -> UpdateChecker:
    return UpdateChecker(
        settings_store=store,
        adapters=adapters,  # type: ignore[arg-type]
        current=current,
        clock=clock,
    )


async def _switch_on(store: SettingsStore, *, token: str | None = GITHUB_TOKEN) -> None:
    changes: dict[str, object] = {"enabled": True}
    if token is not None:
        changes["github_token"] = token
    await store.update("updates", changes)


# --- Versions and the answer of GitHub ---------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0.14.0", (0, 14, 0)),
        ("v1.2.3", (1, 2, 3)),
        (" v10.0.12 ", (10, 0, 12)),
        ("0.0.0+unknown", None),
        ("1.0.0-rc1", None),
        ("1.0", None),
        ("latest", None),
        ("v1.2.3; rm -rf /", None),
        ("", None),
        (None, None),
        (3, None),
    ],
)
def test_only_plain_versions_count(text: object, expected: tuple[int, int, int] | None) -> None:
    assert parse_version(text) == expected


def test_releases_are_sorted_by_version_not_by_date_and_drafts_and_prereleases_are_left_out() -> (
    None
):
    found = parse_releases(
        [
            release("0.9.0", published_at="2026-12-20T00:00:00Z"),
            release("0.10.0", published_at="2026-12-01T00:00:00Z"),
            release("0.11.0", draft=True),
            release("0.12.0", prerelease=True),
            {"tag_name": "nightly", "published_at": "2026-12-01T00:00:00Z"},
            {"tag_name": "v0.8.0", "published_at": "not a time"},
            {"tag_name": "v0.7.0", "draft": False, "created_at": "2026-12-01T00:00:00Z"},
            release("0.10.0", body="a second release with the same tag is ignored"),
        ]
    )

    assert [item.version for item in found] == ["0.10.0", "0.9.0", "0.7.0"]
    assert found[0].body == ""


def test_the_address_of_a_release_is_built_not_taken_from_the_answer() -> None:
    entry = release("0.14.0")
    entry["html_url"] = "https://evil.example/phish"

    (found,) = parse_releases([entry])

    assert found.url == "https://github.com/Opa3/AudioARR/releases/tag/v0.14.0"


def test_notes_are_normalised_and_cut() -> None:
    (found,) = parse_releases(
        [release("0.14.0", body="Zeile 1\r\n\r\nZeile 2\r\n" + "x" * (MAX_BODY + 50), name="")]
    )

    assert found.body.startswith("Zeile 1\n\nZeile 2\n")
    assert len(found.body) == MAX_BODY
    assert found.name == "0.14.0"


def test_the_image_is_the_repository_in_lower_case() -> None:
    assert image_name() == "ghcr.io/opa3/audioarr"


# --- Asking ------------------------------------------------------------------------------------


async def test_nothing_is_asked_while_the_hint_is_off(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    state = await checker_for(store, adapters, clock).state()

    assert state.status == "off"
    assert not state.update_available
    assert state.latest is None
    assert adapters.fake_github.requests == []


async def test_a_newer_release_is_found_with_its_notes_newest_first(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "ok"
    assert state.update_available
    assert [item.version for item in state.newer] == ["0.14.0"]
    assert state.newer[0].body == "## Neu\n\n- Update-Hinweis"
    assert state.latest is not None and state.latest.version == "0.14.0"
    assert state.current == "0.13.0"
    assert state.checked_at == NOW
    request = adapters.fake_github.requests[0]
    assert request.headers["authorization"] == f"Bearer {GITHUB_TOKEN}"
    assert request.url.path == "/repos/Opa3/AudioARR/releases"


async def test_every_release_since_the_running_one_is_kept_but_not_more_than_ten(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)
    adapters.fake_github.releases = [release(f"0.{minor}.0") for minor in range(40, 10, -1)]

    state = await checker_for(store, adapters, clock, current="0.13.0").state()

    assert len(state.newer) == MAX_NEWER
    assert [item.version for item in state.newer][:2] == ["0.40.0", "0.39.0"]


async def test_the_running_version_is_the_newest_so_there_is_no_update(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)

    state = await checker_for(store, adapters, clock, current="0.14.0").state()

    assert state.status == "ok"
    assert not state.update_available
    assert state.latest is not None and state.latest.version == "0.14.0"


async def test_a_build_ahead_of_the_releases_is_no_update(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)

    state = await checker_for(store, adapters, clock, current="0.15.0").state()

    assert state.status == "ok"
    assert not state.update_available


async def test_a_version_that_is_no_release_is_not_compared(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)

    state = await checker_for(store, adapters, clock, current="0.0.0+unknown").state()

    assert state.status == "ok"
    assert not state.current_known
    assert not state.update_available
    assert state.latest is not None


# --- Failures ----------------------------------------------------------------------------------


async def test_a_private_repository_without_a_token_asks_for_one(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store, token=None)

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "needs_token"
    assert state.message is not None and "privat" in state.message
    assert "authorization" not in adapters.fake_github.requests[0].headers


async def test_a_public_repository_needs_no_token(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store, token=None)
    adapters.fake_github.private = False

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "ok"
    assert state.update_available


async def test_a_wrong_token_is_rejected(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store, token="github_pat_wrong0123456789abcdef0123456789")

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "token_rejected"
    assert state.message is not None
    assert "github_pat_wrong" not in state.message


@pytest.mark.parametrize(
    ("status", "expected"),
    [(429, "rate_limited"), (403, "token_rejected"), (500, "unreachable"), (418, "invalid")],
)
async def test_what_github_answers_decides_the_state(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock, status: int, expected: str
) -> None:
    await _switch_on(store)
    adapters.fake_github.status = status

    state = await checker_for(store, adapters, clock).state()

    assert state.status == expected
    assert state.latest is None


async def test_without_a_token_a_refusal_reads_as_the_limit_for_anonymous_clients(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store, token=None)
    adapters.fake_github.status = 403

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "rate_limited"


async def test_github_not_reachable(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)
    adapters.fake_github.down = True

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "unreachable"
    assert state.message == "GitHub: nicht erreichbar"


async def test_an_answer_that_is_no_list_is_invalid(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)
    adapters.fake_github.releases = {"message": "surprise"}  # type: ignore[assignment]

    state = await checker_for(store, adapters, clock).state()

    assert state.status == "invalid"


# --- Keeping the answer ------------------------------------------------------------------------


async def test_a_good_answer_is_kept_for_six_hours_and_refresh_asks_at_once(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)
    checker = checker_for(store, adapters, clock)
    first = await checker.state()

    adapters.fake_github.releases.insert(0, release("0.15.0"))
    clock.now += timedelta(hours=5, minutes=59)
    assert await checker.state() is first
    assert len(adapters.fake_github.requests) == 1

    clock.now += timedelta(minutes=2)
    later = await checker.state()
    assert later is not first
    assert later.newer[0].version == "0.15.0"

    adapters.fake_github.releases.insert(0, release("0.16.0"))
    assert (await checker.state()).newer[0].version == "0.15.0"
    assert (await checker.state(force=True)).newer[0].version == "0.16.0"


async def test_a_failed_answer_is_kept_for_fifteen_minutes_only(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)
    adapters.fake_github.down = True
    checker = checker_for(store, adapters, clock)
    assert (await checker.state()).status == "unreachable"

    adapters.fake_github.down = False
    clock.now += timedelta(minutes=14)
    assert (await checker.state()).status == "unreachable"

    clock.now += timedelta(minutes=2)
    assert (await checker.state()).status == "ok"


async def test_a_new_token_is_used_at_once(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store, token="github_pat_wrong0123456789abcdef0123456789")
    checker = checker_for(store, adapters, clock)
    assert (await checker.state()).status == "token_rejected"

    await store.update("updates", {"github_token": GITHUB_TOKEN})

    assert (await checker.state()).status == "ok"


async def test_switching_off_stops_asking_and_forgets(
    store: SettingsStore, adapters: FakeAdapters, clock: Clock
) -> None:
    await _switch_on(store)
    checker = checker_for(store, adapters, clock)
    assert (await checker.state()).update_available

    await store.update("updates", {"enabled": False})
    off = await checker.state()

    assert off.status == "off"
    assert off.newer == ()
    assert len(adapters.fake_github.requests) == 1


# --- API ---------------------------------------------------------------------------------------


async def test_api_says_off_and_asks_nobody_until_it_is_switched_on(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    fakes = FakeAdapters()
    app.state.update_checker.adapters = fakes

    response = await client.get("/api/v1/system/update")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "off"
    assert body["update_available"] is False
    assert body["newer"] == []
    assert body["compose_line"] is None
    assert body["service"] == "audioarr"
    assert fakes.fake_github.requests == []


async def test_api_names_the_changes_and_the_compose_line(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters
) -> None:
    app.state.update_checker.adapters = adapters
    app.state.update_checker.current = "0.12.0"
    await app.state.settings_store.update(
        "updates", {"enabled": True, "github_token": GITHUB_TOKEN}
    )

    response = await client.get("/api/v1/system/update")

    body = response.json()
    assert body["status"] == "ok"
    assert body["update_available"] is True
    assert body["current"] == "0.12.0"
    assert [item["version"] for item in body["newer"]] == ["0.14.0", "0.13.0"]
    assert body["newer"][0] == {
        "version": "0.14.0",
        "name": "AudioARR 0.14.0",
        "notes": "## Neu\n\n- Update-Hinweis",
        "published_at": "2026-12-15T18:58:46Z",
        "url": "https://github.com/Opa3/AudioARR/releases/tag/v0.14.0",
    }
    assert body["latest"]["version"] == "0.14.0"
    assert body["image"] == "ghcr.io/opa3/audioarr"
    assert body["compose_line"] == "image: ghcr.io/opa3/audioarr:0.14.0"
    assert GITHUB_TOKEN not in response.text

    adapters.fake_github.releases.insert(0, release("0.15.0"))
    assert (await client.get("/api/v1/system/update")).json()["latest"]["version"] == "0.14.0"
    fresh = await client.get("/api/v1/system/update", params={"refresh": "true"})
    assert fresh.json()["compose_line"] == "image: ghcr.io/opa3/audioarr:0.15.0"


async def test_api_has_no_compose_line_when_the_app_is_up_to_date(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters
) -> None:
    app.state.update_checker.adapters = adapters
    app.state.update_checker.current = "0.14.0"
    await app.state.settings_store.update(
        "updates", {"enabled": True, "github_token": GITHUB_TOKEN}
    )

    body = (await client.get("/api/v1/system/update")).json()

    assert body["status"] == "ok"
    assert body["update_available"] is False
    assert body["compose_line"] is None
    assert body["latest"]["version"] == "0.14.0"


async def test_api_is_for_signed_in_people(anonymous_client: httpx.AsyncClient) -> None:
    response = await anonymous_client.get("/api/v1/system/update")

    assert response.status_code == 401


async def test_the_token_is_never_returned_by_the_settings(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    changed = await client.patch(
        "/api/v1/settings/updates", json={"enabled": True, "github_token": GITHUB_TOKEN}
    )

    assert changed.status_code == 200
    assert changed.json() == {"enabled": True, "github_token_set": True}
    assert GITHUB_TOKEN not in (await client.get("/api/v1/settings")).text


async def test_the_token_is_tested_without_saving_it(
    app: FastAPI, client: httpx.AsyncClient, adapters: FakeAdapters
) -> None:
    app.state.adapters = adapters

    without = await client.post("/api/v1/settings/updates/test")
    right = await client.post("/api/v1/settings/updates/test", json={"github_token": GITHUB_TOKEN})
    wrong = await client.post(
        "/api/v1/settings/updates/test", json={"github_token": "github_pat_wrong0123456789ab"}
    )

    assert without.json()["ok"] is False
    assert "privat" in without.json()["message"]
    assert right.json() == {
        "ok": True,
        "message": "GitHub: Opa3/AudioARR gefunden, neueste Version 0.14.0",
        "version": "0.14.0",
        "missing": [],
    }
    assert wrong.json()["ok"] is False
    assert "github_pat_wrong" not in wrong.json()["message"]
    assert not app.state.settings_store.current.updates.github_token  # a test saves nothing
