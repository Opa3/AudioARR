"""Prowlarr adapter against simulated answers. The fixtures follow real Prowlarr output and
contain no API keys, passkeys or internal addresses."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.indexers.base import DownloadProtocol, Indexer, IndexerInfo
from audioarr.integrations.indexers.prowlarr import (
    AUDIOBOOK_CATEGORY,
    ProwlarrIndexer,
    blocked_message,
    choose_indexer,
    failure_cause,
    search_plan,
)
from audioarr.logging import redact

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures" / "prowlarr"
API_KEY = "0123456789abcdef0123456789abcdef"

Handler = Callable[[httpx.Request], httpx.Response]


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def xml(name: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, text=fixture(name), headers={"content-type": "application/rss+xml"}
    )


def prowlarr(
    routes: dict[str, Handler | httpx.Response], *, indexer_id: str = "", usenet: bool = False
) -> tuple[ProwlarrIndexer, list[httpx.Request]]:
    """An adapter whose Prowlarr answers per path. Returns it with the list of seen requests."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        route = routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, json={"message": "NotFound"})
        return route(request) if callable(route) else route

    adapter = ProwlarrIndexer(
        "http://prowlarr.test:9696/",
        API_KEY,
        indexer_id=indexer_id,
        usenet=usenet,
        transport=httpx.MockTransport(handler),
    )
    return adapter, seen


def default_routes() -> dict[str, Handler | httpx.Response]:
    return {
        "/api/v1/system/status": httpx.Response(
            200, json=json.loads(fixture("system_status.json"))
        ),
        "/api/v1/indexer": httpx.Response(200, json=json.loads(fixture("indexers.json"))),
        "/api/v1/indexerstatus": httpx.Response(200, json=[]),
        "/api/v1/indexer/1/newznab": xml("search_mam.xml"),
    }


def test_adapter_implements_the_interface() -> None:
    adapter, _ = prowlarr({})

    assert isinstance(adapter, Indexer)


# --- What Prowlarr reports -----------------------------------------------------------------


async def test_health_lists_what_prowlarr_reports_in_its_words() -> None:
    routes = default_routes()
    routes["/api/v1/health"] = httpx.Response(
        200,
        json=[
            {
                "source": "IndexerStatusCheck",
                "type": "warning",
                "message": "Indexers unavailable due to failures for more than 6 hours:  ExNZB",
                "wikiUrl": "https://wiki.servarr.com/prowlarr/system#indexers-are-unavailable",
            },
            {"source": "UpdateCheck", "type": "notice", "message": "New update available"},
            {"source": "DownloadClientCheck", "type": "error", "message": f"Key {API_KEY}"},
            {"source": "Fine", "type": "ok", "message": "Nothing wrong"},
            {"source": "Quiet", "type": "warning", "message": "  "},
        ],
    )
    adapter, _ = prowlarr(routes)

    async with adapter:
        messages = await adapter.health()

    assert [(m.level, m.message) for m in messages] == [
        ("warning", "Indexers unavailable due to failures for more than 6 hours: ExNZB"),
        ("notice", "New update available"),
        ("error", "Key ***"),
    ]
    assert (
        messages[0].wiki_url == "https://wiki.servarr.com/prowlarr/system#indexers-are-unavailable"
    )
    assert messages[1].wiki_url is None


async def test_health_is_empty_when_prowlarr_has_nothing_to_say() -> None:
    routes = default_routes()
    routes["/api/v1/health"] = httpx.Response(200, json=[])
    adapter, _ = prowlarr(routes)

    async with adapter:
        assert await adapter.health() == []


async def test_health_fails_when_prowlarr_does_not_answer_with_a_list() -> None:
    routes = default_routes()
    routes["/api/v1/health"] = httpx.Response(200, json={"message": "nope"})
    adapter, _ = prowlarr(routes)

    async with adapter:
        with pytest.raises(IntegrationResponseError):
            await adapter.health()


# --- Connection test ------------------------------------------------------------------------


async def test_connection_test_reports_version_and_audiobook_indexers() -> None:
    adapter, seen = prowlarr(default_routes())

    async with adapter:
        result = await adapter.test()

    assert result.ok
    assert result.version == "2.3.0.5236"
    assert result.message == 'Prowlarr: sucht bei MyAnonamouse über "MAM"'
    assert "Movies only" not in result.message
    assert [request.url.path for request in seen] == [
        "/api/v1/system/status",
        "/api/v1/indexer",
        "/api/v1/indexerstatus",
    ]


async def test_connection_test_reports_an_indexer_prowlarr_has_disabled() -> None:
    routes = default_routes()
    till = datetime.now(UTC) + timedelta(hours=5, minutes=23)
    routes["/api/v1/indexerstatus"] = httpx.Response(
        200,
        json=[
            # Shape of Prowlarr's answer; only blocked indexers are listed.
            {
                "id": 7,
                "indexerId": 1,
                "disabledTill": till.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "mostRecentFailure": "2026-11-19T07:51:00Z",
                "initialFailure": "2026-11-19T02:30:00Z",
            }
        ],
    )
    adapter, _ = prowlarr(routes)

    async with adapter:
        result = await adapter.test()

    assert not result.ok
    assert result.version == "2.3.0.5236"
    assert result.message.startswith("Prowlarr hat MAM bis ")
    assert f"{till.astimezone():%H:%M} Uhr gesperrt" in result.message
    assert result.message.endswith(
        "weil die letzten Suchen dort fehlgeschlagen sind. Den Grund zeigt das Log von Prowlarr."
    )


@pytest.mark.parametrize(
    "status",
    [
        [{"indexerId": 1, "disabledTill": "2020-01-01T00:00:00Z"}],
        [{"indexerId": 3, "disabledTill": "2999-01-01T00:00:00Z"}],
        [{"indexerId": 1, "disabledTill": None}],
        {"unexpected": True},
    ],
)
async def test_connection_test_ignores_other_and_expired_blocks(status: object) -> None:
    routes = default_routes()
    routes["/api/v1/indexerstatus"] = httpx.Response(200, json=status)
    adapter, _ = prowlarr(routes)

    async with adapter:
        result = await adapter.test()

    assert result.ok


async def test_connection_test_works_without_the_status_endpoint() -> None:
    routes = default_routes()
    del routes["/api/v1/indexerstatus"]
    adapter, _ = prowlarr(routes)

    async with adapter:
        result = await adapter.test()

    assert result.ok


async def test_api_key_goes_into_the_header_and_never_into_the_url() -> None:
    adapter, seen = prowlarr(default_routes())

    async with adapter:
        await adapter.test()
        await adapter.search("der schwarm")

    assert seen
    for request in seen:
        assert request.headers["x-api-key"] == API_KEY
        assert API_KEY not in str(request.url)


async def test_api_key_is_registered_for_log_redaction() -> None:
    prowlarr({})

    assert API_KEY not in redact(f"GET http://prowlarr.test:9696/1/download?apikey={API_KEY}")


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(401), "Zugriff verweigert"),
        (httpx.Response(502), "Serverfehler"),
        (httpx.Response(200, text="<html>login</html>"), "kein gültiges JSON"),
        (httpx.Response(200, json={"appName": "Readarr", "version": "0.4"}), "nicht Prowlarr"),
        (httpx.Response(200, json=["unexpected"]), "nicht Prowlarr"),
    ],
)
async def test_connection_test_reports_problems_instead_of_raising(
    response: httpx.Response, expected: str
) -> None:
    adapter, _ = prowlarr({"/api/v1/system/status": response})

    async with adapter:
        result = await adapter.test()

    assert not result.ok
    assert expected in result.message
    assert API_KEY not in result.message
    assert result.refused is (response.status_code == 401)


async def test_connection_test_survives_an_unreachable_host() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    adapter, _ = prowlarr({"/api/v1/system/status": refuse})

    async with adapter:
        result = await adapter.test()

    assert not result.ok
    assert "nicht erreichbar" in result.message
    assert "prowlarr.test" not in result.message
    assert not result.refused


async def test_connection_test_fails_without_an_audiobook_indexer() -> None:
    routes = default_routes()
    indexers = [entry for entry in json.loads(fixture("indexers.json")) if entry["id"] != 1]
    routes["/api/v1/indexer"] = httpx.Response(200, json=indexers)
    adapter, _ = prowlarr(routes)

    async with adapter:
        result = await adapter.test()

    assert not result.ok
    assert "kein aktiver MyAnonamouse-Indexer" in result.message
    assert result.version == "2.3.0.5236"


async def test_url_base_of_a_reverse_proxy_is_kept() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json=[])

    adapter = ProwlarrIndexer(
        "http://media.test/prowlarr/", API_KEY, transport=httpx.MockTransport(handler)
    )
    async with adapter:
        await adapter.list_indexers()

    assert seen == ["/prowlarr/api/v1/indexer"]


# --- Indexer list ---------------------------------------------------------------------------


async def test_list_indexers() -> None:
    adapter, _ = prowlarr(default_routes())

    async with adapter:
        indexers = await adapter.list_indexers()

    assert [(i.id, i.name, i.enabled, i.protocol, i.supports_audiobooks) for i in indexers] == [
        ("1", "MAM", True, "torrent", True),
        ("2", "Movies only", True, "torrent", False),
        ("3", "Disabled audiobooks", False, "torrent", True),
        ("4", "Usenet audiobooks", True, "usenet", True),
    ]
    assert indexers[0].definition == "MyAnonamouse"


@pytest.mark.parametrize("payload", [{"error": "x"}, ["not an object"], [{"name": "no id"}]])
async def test_list_indexers_rejects_unexpected_answers(payload: object) -> None:
    adapter, _ = prowlarr({"/api/v1/indexer": httpx.Response(200, json=payload)})

    async with adapter:
        with pytest.raises(IntegrationResponseError):
            await adapter.list_indexers()


# --- Search ---------------------------------------------------------------------------------


async def test_search_asks_only_usable_indexers_in_the_audiobook_category() -> None:
    adapter, seen = prowlarr(default_routes())

    async with adapter:
        await adapter.search("  der schwarm ", limit=25)

    searches = [request for request in seen if request.url.path.endswith("/newznab")]
    assert [request.url.path for request in searches] == ["/api/v1/indexer/1/newznab"]
    assert dict(searches[0].url.params) == {
        "t": "search",
        "cat": str(AUDIOBOOK_CATEGORY),
        "extended": "1",
        "limit": "25",
        "q": "der schwarm",
    }


async def test_an_ebook_search_asks_the_book_category_and_keeps_only_ebooks() -> None:
    adapter, seen = prowlarr(default_routes())

    async with adapter:
        results = await adapter.search_ebooks("good omens")

    searches = [request for request in seen if request.url.path.endswith("/newznab")]
    assert [request.url.params["cat"] for request in searches] == ["7000"]
    assert [candidate.title for candidate in results] == [
        "Good Omens by Terry Pratchett, Neil Gaiman [ENG / EPUB]"
    ]


async def test_search_fills_the_release_candidate() -> None:
    adapter, _ = prowlarr(default_routes())

    async with adapter:
        results = await adapter.search("der schwarm")

    # The e-book and the entry without guid are dropped.
    assert [candidate.title for candidate in results] == [
        "Der Schwarm by Frank Schätzing [GER / M4B] [VIP]",
        "Good Omens by Terry Pratchett, Neil Gaiman [ENG / MP3]",
    ]
    first = results[0]
    assert first.indexer_id == "1"
    assert first.indexer_name == "MAM"
    assert first.guid == "https://www.myanonamouse.net/t/100001"
    assert first.info_url == "https://www.myanonamouse.net/t/100001"
    assert first.size_bytes == 1288490188
    assert first.download_url is not None
    assert first.download_url.startswith("http://prowlarr.test:9696/1/download?")
    assert first.published_at == datetime(2026, 3, 14, 16, 10, 42, tzinfo=UTC)
    assert (first.seeders, first.leechers, first.grabs) == (42, 3, 310)
    assert first.categories == [AUDIOBOOK_CATEGORY]
    assert first.freeleech is True
    assert results[1].freeleech is False
    assert results[1].leechers == 0


async def test_search_fills_the_mam_extras() -> None:
    adapter, _ = prowlarr(default_routes())

    async with adapter:
        first, second = await adapter.search("x")

    assert first.attributes == {
        "source": "myanonamouse",
        "torrent_id": "100001",
        "author": "Frank Schätzing",
        "authors": ["Frank Schätzing"],
        "book_title": "Der Schwarm",
        "language_code": "GER",
        "language": "de",
        "filetypes": ["m4b"],
        "vip": True,
        "files": 1,
        "minimum_ratio": 1.0,
        "minimum_seed_time_seconds": 259200,
        "download_volume_factor": 0.0,
        "upload_volume_factor": 1.0,
    }
    assert second.attributes["authors"] == ["Terry Pratchett", "Neil Gaiman"]
    assert second.attributes["language"] == "en"
    assert second.attributes["filetypes"] == ["mp3"]
    assert second.attributes["vip"] is False
    # Prowlarr does not pass the narrator on, so the adapter must not invent one.
    assert "narrator" not in first.attributes


async def test_title_flags_are_only_read_for_mam() -> None:
    routes = default_routes()
    indexers = json.loads(fixture("indexers.json"))
    indexers[0]["definitionName"] = "SomethingElse"
    routes["/api/v1/indexer"] = httpx.Response(200, json=indexers)
    adapter, _ = prowlarr(routes)

    async with adapter:
        first = (await adapter.search("x", indexer_ids=["1"]))[0]

    assert first.attributes["author"] == "Frank Schätzing"
    assert "language_code" not in first.attributes
    assert "vip" not in first.attributes
    assert first.freeleech is True


async def test_search_respects_the_limit() -> None:
    adapter, _ = prowlarr(default_routes())

    async with adapter:
        results = await adapter.search("x", limit=1)

    assert len(results) == 1


async def test_search_without_hits_is_an_empty_list() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = xml("search_empty.xml")
    adapter, _ = prowlarr(routes)

    async with adapter:
        assert await adapter.search("gibt es nicht") == []


async def test_search_without_a_mam_indexer_asks_nobody() -> None:
    routes = default_routes()
    indexers = json.loads(fixture("indexers.json"))
    indexers[0]["definitionName"] = "SomethingElse"
    routes["/api/v1/indexer"] = httpx.Response(200, json=indexers)
    adapter, seen = prowlarr(routes)

    async with adapter:
        with pytest.raises(IntegrationResponseError, match="kein aktiver MyAnonamouse-Indexer"):
            await adapter.search("x")

    assert [request.url.path for request in seen] == ["/api/v1/indexer"]


def _mam(
    indexer_id: int, name: str, *, priority: int = 25, enable: bool = True
) -> dict[str, object]:
    entry = dict(json.loads(fixture("indexers.json"))[0])
    entry.update(id=indexer_id, name=name, priority=priority, enable=enable)
    return entry


def _trackers() -> list[dict[str, object]]:
    """Like a real Prowlarr: a public tracker with audiobooks and several MAM entries."""
    public = dict(json.loads(fixture("indexers.json"))[0])
    public.update(id=7, name="ExampleTracker", definitionName="exampletracker", priority=1)
    return [
        public,
        _mam(11, "MyAnonamouse -freeleech", priority=30),
        _mam(12, "MyAnonamouse", priority=10),
        _mam(13, "MyAnonamouse - VIP", priority=10),
        _mam(14, "MyAnonamouse off", priority=1, enable=False),
    ]


async def test_search_asks_one_mam_indexer_and_no_other_tracker() -> None:
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(200, json=_trackers())
    routes["/api/v1/indexer/12/newznab"] = xml("search_mam.xml")
    adapter, seen = prowlarr(routes)

    async with adapter:
        assert len(await adapter.search("x")) == 2

    # The best priority wins, and on a tie the first in Prowlarr's list.
    assert [request.url.path for request in seen if request.url.path.endswith("/newznab")] == [
        "/api/v1/indexer/12/newznab"
    ]


async def test_search_asks_the_chosen_mam_indexer() -> None:
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(200, json=_trackers())
    routes["/api/v1/indexer/11/newznab"] = xml("search_mam.xml")
    adapter, seen = prowlarr(routes, indexer_id="11")

    async with adapter:
        await adapter.search("x")
        result = await adapter.test()

    assert [request.url.path for request in seen if request.url.path.endswith("/newznab")] == [
        "/api/v1/indexer/11/newznab"
    ]
    assert result.message == 'Prowlarr: sucht bei MyAnonamouse über "MyAnonamouse -freeleech"'


@pytest.mark.parametrize("chosen", ["7", "14", "99"])
async def test_a_chosen_indexer_that_is_no_usable_mam_is_an_error(chosen: str) -> None:
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(200, json=_trackers())
    adapter, seen = prowlarr(routes, indexer_id=chosen)

    async with adapter:
        with pytest.raises(IntegrationResponseError, match=f"Indexer {chosen} ist weg"):
            await adapter.search("x")

    assert not [request for request in seen if request.url.path.endswith("/newznab")]


async def test_choose_indexer_orders_by_priority() -> None:
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(200, json=_trackers())
    adapter, _ = prowlarr(routes)

    async with adapter:
        indexers = await adapter.list_indexers()

    assert [indexer.priority for indexer in indexers] == [1, 30, 10, 10, 1]
    assert choose_indexer(indexers).name == "MyAnonamouse"
    assert choose_indexer(indexers, "13").name == "MyAnonamouse - VIP"


async def test_search_on_named_indexers() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/3/newznab"] = xml("search_empty.xml")
    adapter, seen = prowlarr(routes)

    async with adapter:
        await adapter.search("x", indexer_ids=["3", "1", "3"])

    assert [request.url.path for request in seen if request.url.path.endswith("/newznab")] == [
        "/api/v1/indexer/3/newznab",
        "/api/v1/indexer/1/newznab",
    ]


async def test_search_on_unknown_indexer_is_an_error() -> None:
    adapter, _ = prowlarr(default_routes())

    async with adapter:
        with pytest.raises(IntegrationResponseError, match="unbekannte Indexer-ID 99"):
            await adapter.search("x", indexer_ids=["99"])


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(401), IntegrationAuthError),
        (httpx.Response(503), IntegrationUnavailableError),
        (
            httpx.Response(429, text='<error code="429" description="Query limit reached" />'),
            IntegrationRateLimitError,
        ),
        (httpx.Response(200, text="not xml at all"), IntegrationResponseError),
        (httpx.Response(200, text="<html><body>login</body></html>"), IntegrationResponseError),
        (
            httpx.Response(200, text='<error code="100" description="Incorrect credentials" />'),
            IntegrationResponseError,
        ),
        (
            httpx.Response(
                200,
                text='<!DOCTYPE rss [<!ENTITY a "aaaa">]><rss><channel><item>&a;</item>'
                "</channel></rss>",
            ),
            IntegrationResponseError,
        ),
    ],
)
async def test_search_failures_are_translated(
    response: httpx.Response, expected: type[Exception]
) -> None:
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = response
    adapter, _ = prowlarr(routes)

    async with adapter:
        with pytest.raises(expected) as error:
            await adapter.search("x")

    assert API_KEY not in str(error.value)
    assert "prowlarr.test" not in str(error.value)


async def test_one_failing_indexer_does_not_hide_the_hits_of_another(
    caplog: pytest.LogCaptureFixture,
) -> None:
    routes = default_routes()
    routes["/api/v1/indexer/3/newznab"] = httpx.Response(503)
    adapter, _ = prowlarr(routes)

    async with adapter:
        with caplog.at_level(logging.WARNING):
            results = await adapter.search("x", indexer_ids=["3", "1"])

    assert len(results) == 2
    assert "Disabled audiobooks" in caplog.text
    assert API_KEY not in caplog.text


async def test_feed_with_odd_values_is_read_as_far_as_possible() -> None:
    feed = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="1.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">
      <channel>
        <item>
          <title>Momo by Michael Ende [M4B]</title>
          <guid>https://www.myanonamouse.net/t/100009</guid>
          <pubDate>not a date</pubDate>
          <size>unknown</size>
          <link></link>
          <enclosure url="" type="application/x-bittorrent" />
          <torznab:attr name="seeders" value="many" />
          <torznab:attr name="tag" value="FreeLeech" />
        </item>
      </channel>
    </rss>"""
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = httpx.Response(200, text=feed)
    adapter, _ = prowlarr(routes)

    async with adapter:
        (candidate,) = await adapter.search("momo")

    assert candidate.published_at is None
    assert candidate.size_bytes is None
    assert candidate.download_url is None
    assert candidate.seeders is None
    assert candidate.leechers is None
    assert candidate.categories == []
    assert candidate.freeleech is True
    assert candidate.indexer_id == "1"
    assert candidate.indexer_name == "MAM"
    assert candidate.attributes == {
        "source": "myanonamouse",
        "torrent_id": "100009",
        "filetypes": ["m4b"],
        "vip": False,
        "flags": ["freeleech"],
    }


# Error documents as Prowlarr's NewznabController writes them.
DISABLED = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<error code="429" description="Indexer is disabled '
    'till 19.11.2026 13:51:00 due to recent failures." />'
)
QUERY_LIMIT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<error code="429" description="User configurable '
    'Indexer Query Limit of 100 in last 24 hour(s) reached." />'
)


async def test_an_indexer_disabled_after_failures_says_why_and_until_when(
    caplog: pytest.LogCaptureFixture,
) -> None:
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = httpx.Response(
        429, text=DISABLED, headers={"Retry-After": "600"}
    )
    adapter, _ = prowlarr(routes)

    async with adapter:
        with caplog.at_level(logging.WARNING), pytest.raises(IntegrationRateLimitError) as error:
            await adapter.search("x")

    assert error.value.retry_after == timedelta(minutes=10)
    message = str(error.value)
    assert message.startswith("Prowlarr hat MAM bis ")
    assert message.endswith(
        " Uhr gesperrt, weil die letzten Suchen dort fehlgeschlagen sind. "
        "Den Grund zeigt das Log von Prowlarr."
    )
    # Prowlarr's own words stay in the log for whoever looks into it.
    assert "due to recent failures" in caplog.text


EXPIRED_SESSION = (
    "Die Sitzung bei MyAnonamouse (mam_id) ist abgelaufen oder ungültig. Auf MyAnonamouse unter "
    "Preferences → Security eine neue Sitzung anlegen, die mam_id in Prowlarr eintragen und den "
    "Indexer dort testen."
)


async def test_a_block_after_failures_names_the_cause_from_prowlarrs_log() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = httpx.Response(
        429, text=DISABLED, headers={"Retry-After": "600"}
    )
    routes["/api/v1/log"] = httpx.Response(200, json=json.loads(fixture("log_mam_auth.json")))
    adapter, seen = prowlarr(routes)

    async with adapter:
        with pytest.raises(IntegrationRateLimitError) as error:
            await adapter.search("x")

    assert error.value.retry_after == timedelta(minutes=10)
    assert str(error.value).endswith(
        " Uhr gesperrt, weil die letzten Suchen dort fehlgeschlagen sind. "
        f"Grund laut Prowlarr: {EXPIRED_SESSION}"
    )
    (log_request,) = [request for request in seen if request.url.path == "/api/v1/log"]
    assert log_request.url.params["level"] == "warn"
    assert log_request.url.params["sortDirection"] == "descending"


async def test_connection_test_names_the_cause_of_a_block() -> None:
    routes = default_routes()
    till = datetime.now(UTC) + timedelta(hours=5)
    routes["/api/v1/indexerstatus"] = httpx.Response(
        200, json=[{"indexerId": 1, "disabledTill": till.isoformat()}]
    )
    routes["/api/v1/log"] = httpx.Response(200, json=json.loads(fixture("log_mam_auth.json")))
    adapter, _ = prowlarr(routes)

    async with adapter:
        result = await adapter.test()

    assert not result.ok
    assert result.message.endswith(f"Grund laut Prowlarr: {EXPIRED_SESSION}")


async def test_a_query_limit_does_not_look_into_the_log() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = httpx.Response(429, text=QUERY_LIMIT)
    routes["/api/v1/log"] = httpx.Response(200, json=json.loads(fixture("log_mam_auth.json")))
    adapter, seen = prowlarr(routes)

    async with adapter:
        with pytest.raises(IntegrationRateLimitError):
            await adapter.search("x")

    assert "/api/v1/log" not in [request.url.path for request in seen]


MAM = IndexerInfo(id="1", name="MyAnonamouse", definition="myanonamouse")


def _record(message: str, exception: str = "", logger: str = "MyAnonamouse") -> dict[str, str]:
    return {"level": "warn", "logger": logger, "message": message, "exception": exception}


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        (
            [_record("Invalid Credentials for MyAnonamouse [https://www.myanonamouse.net/x]")],
            EXPIRED_SESSION,
        ),
        (
            # The newest warning is about another MAM entry whose name starts alike.
            [
                _record("Request Limit reached for MyAnonamouse -all. Disabled for 01:00:00"),
                _record(
                    "https://www.myanonamouse.net/x",
                    "IndexerAuthException: [403 Forbidden] - mam_id expired or invalid",
                ),
            ],
            "MyAnonamouse hat zu viele Anfragen gemeldet.",
        ),
        (
            [
                _record("Request Limit reached for MyAnonamouse -all. Disabled for 01:00:00"),
                _record("Invalid Credentials for MyAnonamouse [https://www.myanonamouse.net/x]"),
            ],
            EXPIRED_SESSION,
        ),
        (
            [
                _record(
                    "Cloudflare protection detected for [MyAnonamouse], "
                    "Flaresolverr may be required."
                )
            ],
            "MyAnonamouse ist hinter einem Cloudflare-Schutz.",
        ),
        (
            [_record("Unable to connect to indexer, possibly due to a timeout. [https://x]")],
            "Prowlarr hat MyAnonamouse nicht erreicht (Netz, DNS oder Zeitüberschreitung).",
        ),
        ([_record("Something nobody knows", "SomeException")], None),
        ([_record("Invalid Credentials for ExampleTracker [https://x]", logger="Cardigann")], None),
        ([], None),
        (["not a record"], None),
    ],
)
def test_failure_cause(records: list[object], expected: str | None) -> None:
    assert failure_cause(records, MAM) == expected


async def test_a_query_limit_set_in_prowlarr_is_named() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = httpx.Response(429, text=QUERY_LIMIT)
    adapter, _ = prowlarr(routes)

    async with adapter:
        with pytest.raises(IntegrationRateLimitError) as error:
            await adapter.search("x")

    assert error.value.retry_after is None
    assert str(error.value) == (
        "In Prowlarr ist die Suchgrenze für MAM erreicht (100 Suchen in 24 Std.)."
    )


NOW = datetime(2026, 11, 19, 8, 28, tzinfo=UTC)


@pytest.mark.parametrize(
    ("description", "retry_after", "expected"),
    [
        (
            "Indexer is disabled till 19.11.2026 13:51:00 due to recent failures.",
            timedelta(minutes=323),
            "Prowlarr hat MAM bis {until} gesperrt, weil die letzten Suchen dort "
            "fehlgeschlagen sind. Den Grund zeigt das Log von Prowlarr.",
        ),
        (
            "Indexer is disabled till 19.11.2026 13:51:00 due to recent failures.",
            None,
            "Prowlarr hat MAM gesperrt, weil die letzten Suchen dort fehlgeschlagen sind. "
            "Den Grund zeigt das Log von Prowlarr.",
        ),
        (
            "User configurable Indexer Query Limit of 30 in last 1 hour(s) reached.",
            timedelta(minutes=20),
            "In Prowlarr ist die Suchgrenze für MAM erreicht (30 Suchen in 1 Std.). "
            "Wieder möglich ab {until}.",
        ),
        (
            None,
            timedelta(hours=24),
            "Prowlarr lässt MAM gerade nicht suchen (HTTP 429). Wieder möglich ab {until}.",
        ),
        (None, None, "Prowlarr lässt MAM gerade nicht suchen (HTTP 429)."),
    ],
)
def test_blocked_message(
    description: str | None, retry_after: timedelta | None, expected: str
) -> None:
    # The time is shown in the container's time zone: build the expected text the same way.
    if retry_after is not None:
        local = (NOW + retry_after).astimezone()
        same_day = local.date() == NOW.astimezone().date()
        until = f"{local:%H:%M} Uhr" if same_day else f"{local:%d.%m. %H:%M} Uhr"
        expected = expected.format(until=until)

    assert blocked_message("MAM", description, retry_after, now=NOW) == expected


# --- Usenet (AP-048) -----------------------------------------------------------------------


def _usenet(indexer_id: int, name: str, *, priority: int = 25) -> dict[str, object]:
    entry = dict(json.loads(fixture("indexers.json"))[3])
    entry.update(id=indexer_id, name=name, priority=priority)
    return entry


async def test_usenet_indexers_are_only_asked_when_switched_on() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/4/newznab"] = xml("search_usenet.xml")
    off, seen_off = prowlarr(routes)
    on, seen_on = prowlarr(routes, usenet=True)

    async with off, on:
        torrents = await off.search("der schwarm")
        both = await on.search("der schwarm")

    def searched(seen: list[httpx.Request]) -> list[str]:
        return [request.url.path for request in seen if request.url.path.endswith("/newznab")]

    assert searched(seen_off) == ["/api/v1/indexer/1/newznab"]
    assert searched(seen_on) == ["/api/v1/indexer/1/newznab", "/api/v1/indexer/4/newznab"]
    assert {candidate.protocol for candidate in torrents} == {DownloadProtocol.TORRENT}
    assert [candidate.protocol for candidate in both].count(DownloadProtocol.USENET) == 1


async def test_a_usenet_hit_is_read_from_newznab_attributes() -> None:
    routes = default_routes()
    routes["/api/v1/indexer/4/newznab"] = xml("search_usenet.xml")
    adapter, _ = prowlarr(routes, usenet=True)

    async with adapter:
        results = await adapter.search("der schwarm", indexer_ids=["4"])

    (hit,) = results
    assert hit.protocol is DownloadProtocol.USENET
    assert (hit.indexer_id, hit.indexer_name) == ("4", "Usenet audiobooks")
    assert hit.size_bytes == 1288490188
    assert hit.published_at == datetime(2026, 3, 14, 16, 10, 42, tzinfo=UTC)
    assert (hit.seeders, hit.leechers, hit.grabs) == (None, None, 17)
    assert hit.freeleech is False
    assert hit.attributes["group"] == "alt.binaries.audiobooks"
    assert hit.download_url is not None
    assert hit.download_url.startswith("http://prowlarr.test:9696/4/download?")


async def test_usenet_alone_when_there_is_no_mam_indexer() -> None:
    usenet_only = [entry for entry in json.loads(fixture("indexers.json")) if entry["id"] != 1]
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(200, json=usenet_only)
    routes["/api/v1/indexer/4/newznab"] = xml("search_usenet.xml")
    adapter, _ = prowlarr(routes, usenet=True)

    async with adapter:
        results = await adapter.search("der schwarm")
        result = await adapter.test()

    assert [hit.protocol for hit in results] == [DownloadProtocol.USENET]
    assert result.ok
    assert result.message == (
        'Prowlarr: kein MyAnonamouse-Indexer, sucht nur im Usenet, Usenet über "Usenet audiobooks"'
    )


async def test_the_connection_test_names_the_usenet_indexers() -> None:
    routes = default_routes()
    indexers = json.loads(fixture("indexers.json"))
    routes["/api/v1/indexer"] = httpx.Response(
        200, json=[*indexers, _usenet(8, "NZBgeek", priority=5)]
    )
    adapter, _ = prowlarr(routes, usenet=True)
    without, _ = prowlarr(
        default_routes() | {"/api/v1/indexer": httpx.Response(200, json=indexers[:3])}, usenet=True
    )

    async with adapter, without:
        result = await adapter.test()
        missing = await without.test()

    assert result.message == (
        'Prowlarr: sucht bei MyAnonamouse über "MAM", Usenet über "NZBgeek", "Usenet audiobooks"'
    )
    assert missing.ok
    assert missing.message == (
        'Prowlarr: sucht bei MyAnonamouse über "MAM", kein Usenet-Indexer bietet Hörbücher'
    )


def _mixed_audio_usenet(categories: list[dict[str, object]]) -> dict[str, object]:
    """A Usenet indexer as many are: audiobooks under Audio/Other and Audio/Lossless,
    no Audio/Audiobook in its categories."""
    entry = _usenet(9, "Example Usenet")
    entry["capabilities"] = {"categories": categories}
    return entry


_AUDIO_WITHOUT_AUDIOBOOK = [
    {
        "id": 3000,
        "name": "Audio",
        "subCategories": [
            {"id": 3010, "name": "Audio/MP3", "subCategories": []},
            {"id": 3020, "name": "Audio/Video", "subCategories": []},
            {"id": 3040, "name": "Audio/Lossless", "subCategories": []},
            {"id": 3050, "name": "Audio/Other", "subCategories": []},
        ],
    },
    {"id": 7000, "name": "Books", "subCategories": [{"id": 7020, "name": "Books/EBook"}]},
]


async def test_usenet_indexers_are_asked_for_all_audio_categories() -> None:
    routes = default_routes()
    indexers = json.loads(fixture("indexers.json"))
    routes["/api/v1/indexer"] = httpx.Response(
        200, json=[*indexers, _mixed_audio_usenet(_AUDIO_WITHOUT_AUDIOBOOK)]
    )
    routes["/api/v1/indexer/4/newznab"] = xml("search_usenet.xml")
    routes["/api/v1/indexer/9/newznab"] = xml("search_usenet_audio.xml")
    adapter, seen = prowlarr(routes, usenet=True)

    async with adapter:
        listed = {indexer.id: indexer for indexer in await adapter.list_indexers()}
        await adapter.search("Stadt der Nebel Mara Fielding")

    # Without Audio/Audiobook the indexer used to count as one without audiobooks.
    assert listed["9"].supports_audiobooks is True
    searched = {
        request.url.path: request.url.params["cat"]
        for request in seen
        if request.url.path.endswith("/newznab")
    }
    assert searched == {
        "/api/v1/indexer/1/newznab": "3030",
        "/api/v1/indexer/4/newznab": "3000",
        "/api/v1/indexer/9/newznab": "3000",
    }


async def test_usenet_hits_in_other_audio_categories_are_kept() -> None:
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(
        200, json=[_mixed_audio_usenet(_AUDIO_WITHOUT_AUDIOBOOK)]
    )
    routes["/api/v1/indexer/9/newznab"] = xml("search_usenet_audio.xml")
    adapter, _ = prowlarr(routes, usenet=True)

    async with adapter:
        results = await adapter.search("Stadt der Nebel")

    # Audio/Other, Audio/Lossless and plain Audio stay; the e-book and the music video do not.
    assert [(hit.title, hit.categories) for hit in results] == [
        ("Mara Fielding - Die Nebelmoor-Chroniken 02 - Stadt der Nebel", [3000, 3050]),
        ("Die verborgene Stadt-Folge 1 Der Thron der Nebel-16BIT-44kHz", [3040]),
        ("Falk Jonas - Stadt der Nebel 01 - Nebelkoenig", [3000]),
    ]
    assert {hit.protocol for hit in results} == {DownloadProtocol.USENET}
    assert results[0].size_bytes == 1395864371


async def test_a_torrent_hit_still_needs_the_audiobook_category() -> None:
    feed = fixture("search_usenet_audio.xml").replace('id="9"', 'id="1"')
    routes = default_routes()
    routes["/api/v1/indexer/1/newznab"] = httpx.Response(200, text=feed)
    adapter, _ = prowlarr(routes)

    async with adapter:
        results = await adapter.search("Stadt der Nebel")

    assert results == []


@pytest.mark.parametrize(
    ("categories", "offers"),
    [
        (_AUDIO_WITHOUT_AUDIOBOOK, True),
        ([{"id": 3000, "name": "Audio", "subCategories": []}], True),
        ([{"id": 3020, "name": "Audio/Video", "subCategories": []}], False),
        ([{"id": 2000, "name": "Movies", "subCategories": []}], False),
    ],
)
async def test_a_usenet_indexer_offers_audiobooks_with_any_audio_category(
    categories: list[dict[str, object]], offers: bool
) -> None:
    routes = default_routes()
    routes["/api/v1/indexer"] = httpx.Response(200, json=[_mixed_audio_usenet(categories)])
    adapter, _ = prowlarr(routes, usenet=True)

    async with adapter:
        (indexer,) = await adapter.list_indexers()

    assert indexer.supports_audiobooks is offers


def test_search_plan_without_any_indexer_keeps_the_mam_error() -> None:
    movies = [IndexerInfo(id="2", name="Movies", supports_audiobooks=False)]

    with pytest.raises(IntegrationResponseError):
        search_plan(movies, usenet=True)
