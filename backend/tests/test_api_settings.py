"""Settings API: read, change, test connections. Remote systems are simulated."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr import connections
from audioarr.api.v1 import settings as settings_api
from audioarr.connections import Adapters
from audioarr.core.settings import (
    AiSettings,
    AudiobookshelfSettings,
    FilmarrSettings,
    HardcoverSettings,
    ProwlarrSettings,
    QbittorrentSettings,
    SabnzbdSettings,
    SearxngSettings,
    SettingsStore,
)
from audioarr.core.settings.schema import SEARXNG_DEFAULT_URL
from audioarr.db.models import Job
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.base import ConnectionTestResult
from audioarr.integrations.download_clients.qbittorrent import QBittorrentClient
from audioarr.integrations.download_clients.sabnzbd import SabnzbdClient
from audioarr.integrations.filmarr.client import FilmarrClient
from audioarr.integrations.indexers.prowlarr import ProwlarrIndexer
from audioarr.integrations.library.audiobookshelf import AudiobookshelfTarget
from audioarr.integrations.metadata.hardcover import HardcoverClient
from audioarr.integrations.websearch.base import WebSearch
from audioarr.jobs.kinds import LIBRARY_TAG_REQUESTERS, USERS_LIMIT_ABS

from .integrations.download_clients.fake_sabnzbd import API_KEY as SAB_KEY
from .integrations.download_clients.fake_sabnzbd import NZB_KEY, SABNZBD_URL, FakeSabnzbd
from .integrations.fake_filmarr import FILMARR_KEY, FILMARR_URL, FakeFilmarr

FIXTURES = Path(__file__).parent / "integrations" / "fixtures"
PROWLARR_KEY = "prowlarr-key-0123456789abcdef"
ABS_TOKEN = "abs-token-0123456789abcdef"
QBT_KEY = "qbt-key-0123456789abcdef"
OLLAMA_KEY = "ollama-key-0123456789abcdef"
GEMINI_KEY = "AIzaSy-gemini-key-0123456789abcdef"
GEMINI_PROBE = httpx.Response(
    200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}, "finishReason": "STOP"}]}
)
"""The answer to the tiny request of the Google AI Studio connection test."""
HARDCOVER_TOKEN = "hardcover-token-0123456789abcdef"

Handler = Callable[[httpx.Request], httpx.Response]


def _fixture(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


def _store(app: FastAPI) -> SettingsStore:
    store: SettingsStore = app.state.settings_store
    return store


class Remote:
    """One simulated remote system: answers per (method, path) and records every request."""

    def __init__(self, routes: dict[tuple[str, str], httpx.Response]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.routes.get(
            (request.method, request.url.path), httpx.Response(404, json={"message": "NotFound"})
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture
def prowlarr(app: FastAPI) -> Remote:
    remote = Remote(
        {
            ("GET", "/api/v1/system/status"): httpx.Response(
                200, json=_fixture("prowlarr/system_status.json")
            ),
            ("GET", "/api/v1/indexer"): httpx.Response(
                200, json=_fixture("prowlarr/indexers.json")
            ),
        }
    )

    class Simulated(Adapters):
        def indexer(self, settings: ProwlarrSettings) -> ProwlarrIndexer:
            return connections.build_indexer(settings, transport=remote.transport)

    app.state.adapters = Simulated()
    return remote


@pytest.fixture
def audiobookshelf(app: FastAPI) -> Remote:
    remote = Remote(
        {
            ("POST", "/api/authorize"): httpx.Response(
                200, json=_fixture("audiobookshelf/authorize_admin.json")
            ),
            ("GET", "/api/libraries"): httpx.Response(
                200, json=_fixture("audiobookshelf/libraries.json")
            ),
        }
    )

    class Simulated(Adapters):
        def library_target(self, settings: AudiobookshelfSettings) -> AudiobookshelfTarget:
            return connections.build_library_target(settings, transport=remote.transport)

    app.state.adapters = Simulated()
    return remote


@pytest.fixture
def qbittorrent(app: FastAPI) -> Remote:
    remote = Remote(
        {
            ("GET", "/api/v2/app/version"): httpx.Response(200, text="v5.2.4"),
            ("GET", "/api/v2/app/webapiVersion"): httpx.Response(200, text="2.14.1"),
        }
    )

    class Simulated(Adapters):
        def download_client(self, settings: QbittorrentSettings) -> QBittorrentClient:
            return connections.build_download_client(settings, transport=remote.transport)

    app.state.adapters = Simulated()
    return remote


# --- Read ----------------------------------------------------------------------------------


async def test_all_sections_with_defaults(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/settings")

    assert response.status_code == 200
    body = response.json()
    assert list(body) == list(settings_api.EXPOSED_SECTIONS)
    assert body["general"] == {"default_language": "de", "fallback_language": "none"}
    assert body["prowlarr"] == {
        "url": "",
        "api_key_set": False,
        "indexer_id": "",
        "usenet": False,
    }
    assert body["qbittorrent"]["category"] == "audioarr"
    assert body["qbittorrent"]["path_mappings"] == []
    assert body["sabnzbd"] == {
        "url": "",
        "api_key_set": False,
        "category": "audioarr",
        "save_path": "",
        "path_mappings": [],
        "remove_after_import": True,
    }
    assert body["search"]["preferred_protocol"] == "torrent"


async def test_numbers_and_empty_limits(client: httpx.AsyncClient) -> None:
    response = await client.patch(
        "/api/v1/settings/downloads",
        json={"seed_ratio_limit": 2.5, "seed_time_limit_hours": None, "min_seed_hours": 96},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["seed_ratio_limit"] == 2.5
    assert body["seed_time_limit_hours"] is None
    assert body["min_seed_hours"] == 96

    too_low = await client.patch("/api/v1/settings/search", json={"interval_hours": 0})
    assert too_low.status_code == 422
    assert too_low.json()["detail"][0]["loc"] == ["body", "interval_hours"]


@pytest.mark.parametrize("section", ["auth", "oidc", "unknown"])
async def test_internal_sections_are_not_reachable(client: httpx.AsyncClient, section: str) -> None:
    assert (await client.get(f"/api/v1/settings/{section}")).status_code in (404, 405)
    assert (await client.patch(f"/api/v1/settings/{section}", json={})).status_code in (404, 405)
    assert section not in (await client.get("/api/v1/settings")).json()


async def test_every_exposed_section_is_documented(client: httpx.AsyncClient) -> None:
    paths = (await client.get("/api/openapi.json")).json()["paths"]

    for section in settings_api.EXPOSED_SECTIONS:
        assert {"get", "patch"} <= set(paths[f"/api/v1/settings/{section}"])


# --- Change --------------------------------------------------------------------------------


async def test_a_change_is_stored_and_the_secret_never_returned(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    response = await client.patch(
        "/api/v1/settings/prowlarr",
        json={"url": "http://prowlarr:9696/", "api_key": f"  {PROWLARR_KEY} "},
    )

    assert response.status_code == 200
    assert response.json() == {
        "url": "http://prowlarr:9696",
        "api_key_set": True,
        "indexer_id": "",
        "usenet": False,
    }
    stored = _store(app).current.prowlarr.api_key
    assert stored is not None
    assert stored.get_secret_value() == PROWLARR_KEY

    for read in (
        await client.get("/api/v1/settings"),
        await client.get("/api/v1/settings/prowlarr"),
    ):
        assert PROWLARR_KEY not in read.text
        assert "api_key_set" in read.text


async def test_a_secret_left_out_stays_and_null_removes_it(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    await client.patch(
        "/api/v1/settings/audiobookshelf",
        json={"url": "http://audiobookshelf:13378", "token": ABS_TOKEN},
    )

    kept = await client.patch("/api/v1/settings/audiobookshelf", json={"library_id": "lib_1"})
    assert kept.json()["token_set"] is True

    removed = await client.patch("/api/v1/settings/audiobookshelf", json={"token": None})
    assert removed.json()["token_set"] is False
    assert removed.json()["url"] == "http://audiobookshelf:13378"
    assert _store(app).current.audiobookshelf.token is None


async def test_the_tags_and_the_accounts_follow_a_change_right_away(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    async def queued() -> list[tuple[str, str | None]]:
        """Runs queued by a change, not by the schedule."""
        async with app.state.session_factory() as session:
            rows = await session.execute(
                select(Job.kind, Job.dedupe_key)
                .where(Job.kind.in_([LIBRARY_TAG_REQUESTERS, USERS_LIMIT_ABS]))
                .order_by(Job.kind)
            )
            return [(kind, key) for kind, key in rows if not (key or "").startswith("schedule:")]

    await client.patch("/api/v1/settings/audiobookshelf", json={"url": "http://abs:13378"})
    assert await queued() == []

    response = await client.patch("/api/v1/settings/audiobookshelf", json={"only_own_books": True})
    assert response.status_code == 200
    assert response.json()["only_own_books"] is True
    assert await queued() == [
        (LIBRARY_TAG_REQUESTERS, None),
        (USERS_LIMIT_ABS, None),
    ]


async def test_path_mappings_round_trip(client: httpx.AsyncClient) -> None:
    mappings = [{"remote": "/downloads", "local": "/data/downloads/torrents"}]

    response = await client.patch(
        "/api/v1/settings/qbittorrent", json={"path_mappings": mappings, "username": " admin "}
    )

    assert response.status_code == 200
    assert response.json()["path_mappings"] == mappings
    assert response.json()["username"] == "admin"
    assert (await client.get("/api/v1/settings/qbittorrent")).json()["path_mappings"] == mappings


async def test_an_invalid_value_names_the_field_but_not_the_value(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    response = await client.patch(
        "/api/v1/settings/prowlarr", json={"url": "prowlarr:9696", "api_key": PROWLARR_KEY}
    )

    assert response.status_code == 422
    errors = response.json()["detail"]
    assert [error["loc"] for error in errors] == [["body", "url"]]
    assert "prowlarr:9696" not in response.text
    assert PROWLARR_KEY not in response.text
    # Nothing of the refused change is stored, not even the valid key.
    assert _store(app).current.prowlarr.api_key is None


async def test_unknown_fields_and_wrong_types_are_refused(client: httpx.AsyncClient) -> None:
    unknown = await client.patch("/api/v1/settings/hardcover", json={"enabeld": True})
    wrong_type = await client.patch("/api/v1/settings/hardcover", json={"enabled": "maybe"})
    not_null = await client.patch("/api/v1/settings/hardcover", json={"enabled": None})

    for response in (unknown, wrong_type, not_null):
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"][0] == "body"
    assert (await client.get("/api/v1/settings/hardcover")).json()["enabled"] is False


@pytest.fixture
def ollama(app: FastAPI) -> Remote:
    remote = Remote(
        {
            ("GET", "/api/tags"): httpx.Response(
                200, json={"models": [{"name": "gpt-oss:120b"}, {"name": "glm-4.6"}]}
            ),
            ("GET", "/api/balance"): httpx.Response(
                200, json={"included": {"balance_usd": 9.5, "allowance_usd": 20}}
            ),
            ("GET", "/api/version"): httpx.Response(200, json={"version": "0.13.0"}),
        }
    )

    class Simulated(Adapters):
        def ai_client(self, settings: AiSettings) -> AiClient:
            return connections.build_ai_client(settings, transport=remote.transport)

    app.state.adapters = Simulated()
    return remote


# --- Connection tests ----------------------------------------------------------------------


async def test_a_test_without_settings_names_what_is_missing(client: httpx.AsyncClient) -> None:
    for section, missing in (
        ("prowlarr", ["url", "api_key"]),
        ("audiobookshelf", ["url", "token"]),
        ("qbittorrent", ["url"]),
        ("sabnzbd", ["url", "api_key"]),
    ):
        response = await client.post(f"/api/v1/settings/{section}/test")

        assert response.status_code == 200
        assert response.json()["ok"] is False
        assert response.json()["missing"] == missing

    # SearXNG has a default address (the service of docker/compose.example.yaml): only an
    # emptied field is missing.
    response = await client.post("/api/v1/settings/searxng/test", json={"url": ""})

    assert response.json()["ok"] is False
    assert response.json()["missing"] == ["url"]


async def test_unsaved_form_values_are_tested_and_not_stored(
    client: httpx.AsyncClient, app: FastAPI, prowlarr: Remote
) -> None:
    response = await client.post(
        "/api/v1/settings/prowlarr/test",
        json={"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True, body
    assert body["version"]
    assert body["missing"] == []
    assert prowlarr.requests[0].headers["X-Api-Key"] == PROWLARR_KEY
    assert str(prowlarr.requests[0].url).startswith("http://prowlarr.test:9696/")
    assert _store(app).current.prowlarr == ProwlarrSettings()


async def test_a_test_uses_the_stored_secret_when_it_is_left_out(
    client: httpx.AsyncClient, prowlarr: Remote
) -> None:
    await client.patch(
        "/api/v1/settings/prowlarr",
        json={"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY},
    )

    response = await client.post("/api/v1/settings/prowlarr/test", json={"usenet": True})

    assert response.json()["ok"] is True
    assert prowlarr.requests[0].url.host == "prowlarr.test"
    assert prowlarr.requests[0].headers["X-Api-Key"] == PROWLARR_KEY


@pytest.mark.parametrize("method", ["PATCH", "POST"])
async def test_a_stored_secret_does_not_go_to_another_server(
    client: httpx.AsyncClient, app: FastAPI, prowlarr: Remote, method: str
) -> None:
    await client.patch(
        "/api/v1/settings/prowlarr", json={"url": "http://old:9696", "api_key": PROWLARR_KEY}
    )
    path = "/api/v1/settings/prowlarr" + ("/test" if method == "POST" else "")

    refused = await client.request(method, path, json={"url": "http://prowlarr.test:9696"})

    assert refused.status_code == 422
    [error] = refused.json()["detail"]
    assert error["loc"] == ["body", "api_key"]
    assert prowlarr.requests == []
    assert _store(app).current.prowlarr.url == "http://old:9696"

    entered = {"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY}
    assert (await client.request(method, path, json=entered)).status_code == 200


async def test_a_failed_test_reports_without_the_secret(
    client: httpx.AsyncClient, prowlarr: Remote
) -> None:
    prowlarr.routes[("GET", "/api/v1/system/status")] = httpx.Response(401)

    response = await client.post(
        "/api/v1/settings/prowlarr/test",
        json={"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY},
    )

    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "401" in response.json()["message"]
    assert PROWLARR_KEY not in response.text


async def test_prowlarr_lists_only_mam_indexers(
    client: httpx.AsyncClient, prowlarr: Remote
) -> None:
    response = await client.post(
        "/api/v1/settings/prowlarr/indexers",
        json={"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY},
    )

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "message": "",
        "missing": [],
        "indexers": [{"id": "1", "name": "MAM", "priority": 25}],
    }
    assert prowlarr.requests[0].headers["X-Api-Key"] == PROWLARR_KEY


async def test_prowlarr_indexers_need_the_connection(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/settings/prowlarr/indexers")

    assert response.json() == {
        "ok": False,
        "message": "Prowlarr ist nicht eingerichtet, es fehlt: url, api_key",
        "missing": ["url", "api_key"],
        "indexers": [],
    }


async def test_a_chosen_indexer_that_is_gone_fails_the_test(
    client: httpx.AsyncClient, prowlarr: Remote
) -> None:
    response = await client.post(
        "/api/v1/settings/prowlarr/test",
        json={"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY, "indexer_id": "9"},
    )

    assert response.json()["ok"] is False
    assert "Indexer 9 ist weg" in response.json()["message"]


async def test_an_invalid_form_value_in_a_test_is_a_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/settings/prowlarr/test", json={"url": "prowlarr"})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "url"]


async def test_qbittorrent_with_api_key(client: httpx.AsyncClient, qbittorrent: Remote) -> None:
    response = await client.post(
        "/api/v1/settings/qbittorrent/test",
        json={"url": "http://qbittorrent.test:8081", "api_key": QBT_KEY},
    )

    assert response.json() == {
        "ok": True,
        "message": "WebAPI 2.14.1",
        "version": "5.2.4",
        "missing": [],
    }
    assert qbittorrent.requests[0].headers["Authorization"] == f"Bearer {QBT_KEY}"


async def test_qbittorrent_user_without_password(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/settings/qbittorrent/test",
        json={"url": "http://qbittorrent.test:8081", "username": "admin"},
    )

    assert response.json()["ok"] is False
    assert response.json()["missing"] == ["password"]


async def test_audiobookshelf_lists_only_book_libraries(
    client: httpx.AsyncClient, audiobookshelf: Remote
) -> None:
    response = await client.post(
        "/api/v1/settings/audiobookshelf/libraries",
        json={"url": "http://abs.test:13378", "token": ABS_TOKEN},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["libraries"] == [
        {"id": "lib-books", "name": "Hörbücher", "media_type": "book", "folders": ["/media/books"]}
    ]
    assert audiobookshelf.requests[0].headers["Authorization"] == f"Bearer {ABS_TOKEN}"


async def test_audiobookshelf_libraries_need_the_connection(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/settings/audiobookshelf/libraries")

    assert response.json() == {
        "ok": False,
        "message": "Audiobookshelf ist nicht eingerichtet, es fehlt: url, token",
        "missing": ["url", "token"],
        "libraries": [],
    }


@pytest.mark.parametrize(
    ("library_id", "ok"),
    [("", True), ("lib-books", True), ("lib-podcasts", False), ("lib-gone", False)],
)
async def test_audiobookshelf_checks_the_chosen_library(
    client: httpx.AsyncClient, audiobookshelf: Remote, library_id: str, ok: bool
) -> None:
    response = await client.post(
        "/api/v1/settings/audiobookshelf/test",
        json={"url": "http://abs.test:13378", "token": ABS_TOKEN, "library_id": library_id},
    )

    assert response.json()["ok"] is ok, response.json()


async def test_audible_uses_the_shared_provider(client: httpx.AsyncClient, app: FastAPI) -> None:
    calls: list[str] = []

    class FakeProvider:
        async def test(self) -> ConnectionTestResult:
            calls.append("test")
            return ConnectionTestResult(ok=True, message="Audible catalog and Audnexus reachable")

    app.state.metadata = FakeProvider()

    response = await client.post("/api/v1/settings/audible/test")

    assert response.json() == {
        "ok": True,
        "message": "Audible catalog and Audnexus reachable",
        "version": None,
        "missing": [],
    }
    assert calls == ["test"]


async def test_ollama_cloud_is_a_provider_with_its_own_key(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    response = await client.patch(
        "/api/v1/settings/ai",
        json={
            "provider": "ollama_cloud",
            "ollama_cloud_api_key": OLLAMA_KEY,
            "ollama_cloud_model": " gpt-oss:120b ",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "ollama_cloud"
    assert body["ollama_cloud_api_key_set"] is True
    assert body["ollama_cloud_model"] == "gpt-oss:120b"
    assert OLLAMA_KEY not in response.text
    stored = _store(app).current.ai.ollama_cloud_api_key
    assert stored is not None and stored.get_secret_value() == OLLAMA_KEY


async def test_ai_test_checks_ollama_cloud_with_the_stored_key(
    client: httpx.AsyncClient, ollama: Remote
) -> None:
    await client.patch(
        "/api/v1/settings/ai",
        json={"provider": "ollama_cloud", "ollama_cloud_api_key": OLLAMA_KEY},
    )

    response = await client.post(
        "/api/v1/settings/ai/test", json={"ollama_cloud_model": "gpt-oss:120b"}
    )

    body = response.json()
    assert body["ok"] is True, body
    assert "9.50 von 20.00 USD" in body["message"]
    assert {request.url.host for request in ollama.requests} == {"ollama.com"}
    assert ollama.requests[0].headers["Authorization"] == f"Bearer {OLLAMA_KEY}"
    assert OLLAMA_KEY not in response.text


async def test_ai_test_without_provider_or_key_names_what_is_missing(
    client: httpx.AsyncClient,
) -> None:
    none = await client.post("/api/v1/settings/ai/test")
    no_key = await client.post("/api/v1/settings/ai/test", json={"provider": "ollama_cloud"})
    no_url = await client.post("/api/v1/settings/ai/test", json={"provider": "ollama"})

    assert none.json()["missing"] == ["provider"]
    assert no_key.json()["missing"] == ["ollama_cloud_api_key"]
    assert no_url.json()["missing"] == ["ollama_url"]


async def test_searxng_test_searches_with_the_form_values(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    remote = Remote(
        {
            ("GET", "/search"): httpx.Response(
                200, json={"results": [{"url": "https://hoerbuch.test/", "title": "Hörbuch"}]}
            )
        }
    )

    class Simulated(Adapters):
        def web_search(self, settings: SearxngSettings) -> WebSearch:
            return connections.build_web_search(settings, transport=remote.transport)

    app.state.adapters = Simulated()

    response = await client.post(
        "/api/v1/settings/searxng/test", json={"url": "http://searxng.test:8080"}
    )

    body = response.json()
    assert body["ok"] is True, body
    assert "1 Treffer" in body["message"]
    assert remote.requests[0].url.host == "searxng.test"
    assert remote.requests[0].url.params["format"] == "json"
    assert _store(app).current.searxng.url == SEARXNG_DEFAULT_URL


async def test_filmarr_connection_is_tested_with_the_form_values(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    filmarr = FakeFilmarr(version="0.2.0")

    class Simulated(Adapters):
        def filmarr(
            self, settings: FilmarrSettings, *, timeout: httpx.Timeout | None = None
        ) -> FilmarrClient:
            return connections.build_filmarr(settings, timeout=timeout, transport=filmarr.transport)

    app.state.adapters = Simulated()

    empty = await client.post("/api/v1/settings/filmarr/test")
    wrong = await client.post(
        "/api/v1/settings/filmarr/test",
        json={"url": FILMARR_URL, "api_key": "wrong-key-0123456789abcdef"},
    )
    right = await client.post(
        "/api/v1/settings/filmarr/test", json={"url": FILMARR_URL, "api_key": FILMARR_KEY}
    )

    assert empty.json()["missing"] == ["url", "api_key"]
    assert wrong.json()["ok"] is False
    assert right.json() == {
        "ok": True,
        "message": "Filmarr 0.2.0",
        "version": "0.2.0",
        "missing": [],
    }
    assert not _store(app).current.filmarr.configured()  # a test saves nothing


async def test_filmarr_section_hides_the_key(client: httpx.AsyncClient, app: FastAPI) -> None:
    saved = await client.patch(
        "/api/v1/settings/filmarr",
        json={"url": FILMARR_URL + "/", "api_key": FILMARR_KEY, "public_url": "https://f.test/"},
    )
    everything = (await client.get("/api/v1/settings")).json()

    assert saved.status_code == 200, saved.text
    assert everything["filmarr"]["url"] == FILMARR_URL
    assert everything["filmarr"]["api_key_set"] is True
    assert FILMARR_KEY not in saved.text
    assert FILMARR_KEY not in json.dumps(everything)
    assert _store(app).current.filmarr.link_url == "https://f.test"


async def test_ai_models_lists_what_the_provider_offers(
    client: httpx.AsyncClient, ollama: Remote
) -> None:
    response = await client.post(
        "/api/v1/settings/ai/models",
        json={"provider": "ollama", "ollama_url": "http://ollama.test:11434"},
    )

    assert response.json() == {
        "ok": True,
        "message": "",
        "missing": [],
        "models": ["glm-4.6", "gpt-oss:120b"],
    }
    assert ollama.requests[0].url.host == "ollama.test"


async def test_google_ai_studio_is_tested_with_the_stored_key(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    remote = Remote(
        {
            ("GET", "/v1beta/models/gemini-flash-latest"): httpx.Response(
                200, json={"name": "models/gemini-flash-latest", "displayName": "Gemini Flash"}
            ),
            ("POST", "/v1beta/models/gemini-flash-latest:generateContent"): GEMINI_PROBE,
            ("GET", "/v1beta/models"): httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-3.6-flash",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ]
                },
            ),
        }
    )

    class Simulated(Adapters):
        def ai_client(self, settings: AiSettings) -> AiClient:
            return connections.build_ai_client(settings, transport=remote.transport)

    app.state.adapters = Simulated()

    missing = await client.post("/api/v1/settings/ai/test", json={"provider": "gemini"})
    assert missing.json()["missing"] == ["gemini_api_key"]

    saved = await client.patch(
        "/api/v1/settings/ai", json={"provider": "gemini", "gemini_api_key": GEMINI_KEY}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["gemini_api_key_set"] is True
    assert GEMINI_KEY not in saved.text

    tested = await client.post("/api/v1/settings/ai/test")
    models = await client.post("/api/v1/settings/ai/models")

    assert tested.json()["ok"] is True, tested.json()
    assert "Google AI Studio: API-Key angenommen" in tested.json()["message"]
    assert models.json()["models"] == ["gemini-3.6-flash"]
    assert {request.headers["x-goog-api-key"] for request in remote.requests} == {GEMINI_KEY}
    assert all(GEMINI_KEY not in str(request.url) for request in remote.requests)


async def test_the_ai_test_checks_every_fallback_in_order(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    remote = Remote(
        {
            ("GET", "/v1beta/models/gemini-flash-latest"): httpx.Response(
                200, json={"name": "models/gemini-flash-latest"}
            ),
            ("POST", "/v1beta/models/gemini-flash-latest:generateContent"): GEMINI_PROBE,
            ("GET", "/user/balance"): httpx.Response(
                200, json={"balance_infos": [{"currency": "USD", "total_balance": "2.00"}]}
            ),
            ("GET", "/models"): httpx.Response(200, json={"data": [{"id": "deepseek-chat"}]}),
        }
    )

    class Simulated(Adapters):
        def ai_client(self, settings: AiSettings) -> AiClient:
            return connections.build_ai_client(settings, transport=remote.transport)

    app.state.adapters = Simulated()
    await client.patch(
        "/api/v1/settings/ai",
        json={
            "provider": "gemini",
            "gemini_api_key": GEMINI_KEY,
            "fallback_providers": ["deepseek", "groq"],
        },
    )

    half = (await client.post("/api/v1/settings/ai/test")).json()
    full = (
        await client.post("/api/v1/settings/ai/test", json={"fallback_providers": ["deepseek"]})
    ).json()
    await client.patch("/api/v1/settings/ai", json={"deepseek_api_key": "sk-deepseek-123456"})
    both = (
        await client.post("/api/v1/settings/ai/test", json={"fallback_providers": ["deepseek"]})
    ).json()
    models = await client.post("/api/v1/settings/ai/models", json={"provider": "deepseek"})

    assert half["ok"] is False
    lines = half["message"].split("\n")
    assert lines[0].startswith("Google AI Studio: API-Key angenommen")
    assert lines[1] == "Ersatz 1: DeepSeek: nicht eingerichtet, es fehlt deepseek_api_key"
    assert lines[2] == "Ersatz 2: Groq: nicht eingerichtet, es fehlt groq_api_key"
    assert full["ok"] is False
    assert both["ok"] is True, both
    assert both["message"].split("\n")[1] == (
        "Ersatz 1: DeepSeek: Guthaben 2.00 USD, Modell deepseek-chat ist verfügbar"
    )
    assert models.json()["models"] == ["deepseek-chat"]
    stored = (await client.get("/api/v1/settings/ai")).json()
    assert stored["fallback_providers"] == ["deepseek", "groq"]


async def test_hardcover_checks_the_token_without_storing_it(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    seen: list[httpx.Request] = []

    def graphql(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": {"me": [{"username": "alex"}]}})

    class Simulated(Adapters):
        def hardcover(self, settings: HardcoverSettings) -> HardcoverClient:
            return connections.build_hardcover(settings, transport=httpx.MockTransport(graphql))

    app.state.adapters = Simulated()

    missing = await client.post("/api/v1/settings/hardcover/test")
    assert missing.json()["missing"] == ["token"]

    response = await client.post(
        "/api/v1/settings/hardcover/test", json={"token": f"Bearer {HARDCOVER_TOKEN}"}
    )

    assert response.json()["ok"] is True, response.json()
    assert response.json()["message"] == "Hardcover: verbunden als alex"
    assert seen[0].headers["Authorization"] == f"Bearer {HARDCOVER_TOKEN}"
    assert HARDCOVER_TOKEN not in response.text
    assert _store(app).current.hardcover.token is None


# --- SABnzbd (AP-048) ----------------------------------------------------------------------


@pytest.fixture
def sabnzbd(app: FastAPI) -> FakeSabnzbd:
    fake = FakeSabnzbd()

    class Simulated(Adapters):
        def usenet_client(self, settings: SabnzbdSettings) -> SabnzbdClient:
            return connections.build_usenet_client(settings, transport=fake.transport)

    app.state.adapters = Simulated()
    return fake


async def test_sabnzbd_is_tested_with_its_api_key(
    client: httpx.AsyncClient, app: FastAPI, sabnzbd: FakeSabnzbd
) -> None:
    response = await client.post(
        "/api/v1/settings/sabnzbd/test", json={"url": SABNZBD_URL, "api_key": SAB_KEY}
    )
    nzb_key = await client.post(
        "/api/v1/settings/sabnzbd/test", json={"url": SABNZBD_URL, "api_key": NZB_KEY}
    )

    assert (response.json()["ok"], response.json()["version"]) == (True, "4.5.1")
    assert nzb_key.json()["ok"] is False
    assert "Config → General" in nzb_key.json()["message"]
    assert NZB_KEY not in nzb_key.text
    assert _store(app).current.sabnzbd == SabnzbdSettings()


async def test_the_sabnzbd_test_fails_for_a_category_folder_in_the_library(
    client: httpx.AsyncClient, sabnzbd: FakeSabnzbd
) -> None:
    library = await client.post(
        "/api/v1/settings/sabnzbd/test",
        json={"url": SABNZBD_URL, "api_key": SAB_KEY, "save_path": "/data/books"},
    )
    beside = await client.post(
        "/api/v1/settings/sabnzbd/test",
        json={"url": SABNZBD_URL, "api_key": SAB_KEY, "save_path": "/data/downloads/usenet"},
    )

    assert library.json()["ok"] is False
    assert library.json()["message"] == (
        "API-Key angenommen, aber der Kategorie-Ordner /data/books liegt in der Bibliothek "
        "(/data/books): Downloads tauchen dann in Audiobookshelf auf, bevor AudioARR sie geprüft "
        "hat. Wähle einen Ordner außerhalb der Bibliothek, zum Beispiel im Download-Ordner"
    )
    assert library.json()["version"] == "4.5.1"
    assert beside.json()["ok"] is True


async def test_sabnzbd_settings_keep_the_key_secret(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    response = await client.patch(
        "/api/v1/settings/sabnzbd",
        json={"url": "http://sabnzbd:8080/", "api_key": SAB_KEY, "category": "Hörbücher"},
    )

    assert response.status_code == 200, response.text
    assert SAB_KEY not in response.text
    assert response.json()["api_key_set"] is True
    assert response.json()["url"] == "http://sabnzbd:8080"
    assert _store(app).current.sabnzbd.configured()


async def test_the_prowlarr_test_says_when_usenet_waits_for_sabnzbd(
    client: httpx.AsyncClient, prowlarr: Remote
) -> None:
    await client.patch("/api/v1/settings/prowlarr", json={"usenet": True})

    response = await client.post(
        "/api/v1/settings/prowlarr/test",
        json={"url": "http://prowlarr.test:9696", "api_key": PROWLARR_KEY},
    )

    body = response.json()
    assert body["ok"] is True, body
    assert body["message"] == (
        'Prowlarr: sucht bei MyAnonamouse über "MAM", Usenet über "Usenet audiobooks". '
        "SABnzbd ist noch nicht eingerichtet, erst dann wird im Usenet gesucht"
    )
