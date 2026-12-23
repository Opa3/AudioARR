"""Audiobookshelf adapter against simulated responses.

The fixtures follow the documented response format (https://api.audiobookshelf.org) with made-up
ids and an invented folder layout. They were not captured from a live server.
"""

import copy
import json
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.library import audiobookshelf
from audioarr.integrations.library.audiobookshelf import AudiobookshelfTarget
from audioarr.integrations.library.base import LibrarySeriesRef, LibraryTarget
from audioarr.logging import redact

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures" / "audiobookshelf"
TOKEN = "abs-test-token-0123456789"

Handler = Callable[[httpx.Request], httpx.Response]


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class FakeAudiobookshelf:
    """Answers like Audiobookshelf and remembers every request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.pages: list[Any] = [fixture("items_page_0"), fixture("items_page_1")]
        self.items: list[Any] = fixture("batch_get")["libraryItems"]
        self.authorize: Any = fixture("authorize_admin")
        self.overrides: dict[tuple[str, str], Handler] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, text="Unauthorized")

        route = (request.method, request.url.path)
        if route in self.overrides:
            return self.overrides[route](request)
        if route == ("POST", "/api/authorize"):
            return httpx.Response(200, json=self.authorize)
        if route == ("GET", "/api/libraries"):
            return httpx.Response(200, json=fixture("libraries"))
        if route == ("GET", "/api/libraries/lib-books/items"):
            page = int(request.url.params["page"])
            if page < len(self.pages):
                return httpx.Response(200, json=self.pages[page])
            return httpx.Response(200, json={**self.pages[0], "results": [], "page": page})
        if route == ("POST", "/api/items/batch/get"):
            wanted = json.loads(request.content)["libraryItemIds"]
            found = [item for item in self.items if item["id"] in wanted]
            return httpx.Response(200, json={"libraryItems": found})
        if route == ("POST", "/api/libraries/lib-books/scan"):
            return httpx.Response(200, text="OK")
        if route == ("GET", "/api/users"):
            return httpx.Response(200, json=fixture("users"))
        return httpx.Response(404, text="Not Found")

    def calls(self, method: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and r.url.path == path]


@pytest.fixture
def server() -> FakeAudiobookshelf:
    return FakeAudiobookshelf()


def target(server: Handler, *, token: str = TOKEN, base_url: str = "http://abs:13378/") -> Any:
    return AudiobookshelfTarget(base_url, token, transport=httpx.MockTransport(server))


def test_implements_the_library_target_interface(server: FakeAudiobookshelf) -> None:
    assert isinstance(target(server), LibraryTarget)


def test_token_is_registered_as_secret(server: FakeAudiobookshelf) -> None:
    target(server, token="abs-another-secret-token")

    assert redact("Bearer abs-another-secret-token") == "Bearer ***"


# --- test connection ---------------------------------------------------------------------


async def test_connection_test_reports_version_for_admin_token(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        result = await abs_target.test()

    assert result.ok is True
    assert result.version == "2.30.0"
    assert server.requests[0].headers["authorization"] == f"Bearer {TOKEN}"


async def test_connection_test_rejects_token_without_admin_rights(
    server: FakeAudiobookshelf,
) -> None:
    server.authorize["user"]["type"] = "user"

    async with target(server) as abs_target:
        result = await abs_target.test()

    assert result.ok is False
    assert "kein Admin" in result.message
    assert result.version == "2.30.0"


async def test_connection_test_rejects_deactivated_user(server: FakeAudiobookshelf) -> None:
    server.authorize["user"]["isActive"] = False

    async with target(server) as abs_target:
        result = await abs_target.test()

    assert result.ok is False
    assert "deaktiviert" in result.message
    assert result.refused


async def test_connection_test_with_wrong_token_fails_without_raising(
    server: FakeAudiobookshelf,
) -> None:
    async with target(server, token="wrong-token-0000") as abs_target:
        result = await abs_target.test()

    assert result.ok is False
    assert "401" in result.message
    assert "wrong-token-0000" not in result.message
    assert result.refused


async def test_connection_test_when_server_is_down() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with target(refuse) as abs_target:
        result = await abs_target.test()

    assert result.ok is False
    assert result.message == "Audiobookshelf: nicht erreichbar"


async def test_unexpected_response_names_the_field_but_never_quotes_values(
    server: FakeAudiobookshelf,
) -> None:
    # Something else answers on that address: the payload has a user token but not the
    # expected shape. The token must not show up in the message.
    server.authorize = {"user": "fixture-legacy-user-token-not-real"}

    async with target(server) as abs_target:
        result = await abs_target.test()

    assert result.ok is False
    assert result.message == "Audiobookshelf: unerwartetes Antwortformat (user)"


async def test_base_url_with_sub_path_is_kept(server: FakeAudiobookshelf) -> None:
    server.overrides["POST", "/audiobookshelf/api/authorize"] = lambda request: httpx.Response(
        200, json=server.authorize
    )

    async with target(server, base_url="https://media.example/audiobookshelf/") as abs_target:
        result = await abs_target.test()

    assert result.ok is True


# --- libraries ---------------------------------------------------------------------------


async def test_list_libraries_returns_folders_as_the_server_sees_them(
    server: FakeAudiobookshelf,
) -> None:
    async with target(server) as abs_target:
        libraries = await abs_target.list_libraries()

    assert [(lib.id, lib.name, lib.media_type) for lib in libraries] == [
        ("lib-books", "Hörbücher", "book"),
        ("lib-podcasts", "Podcasts", "podcast"),
    ]
    assert libraries[0].folders == ["/media/books"]


async def test_list_libraries_with_broken_response(server: FakeAudiobookshelf) -> None:
    server.overrides["GET", "/api/libraries"] = lambda request: httpx.Response(200, json=[])

    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.list_libraries()


# --- items -------------------------------------------------------------------------------


async def test_list_items_pages_through_the_library_and_skips_podcasts(
    server: FakeAudiobookshelf,
) -> None:
    async with target(server) as abs_target:
        items = await abs_target.list_items("lib-books")

    # Order of the listing, not of the batch response.
    assert [item.id for item in items] == ["li-rad-14", "li-percy-1", "li-moers"]
    pages = server.calls("GET", "/api/libraries/lib-books/items")
    assert [request.url.params["page"] for request in pages] == ["0", "1"]
    assert all(request.url.params["minified"] == "1" for request in pages)


async def test_items_carry_series_and_sequence(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        items = {item.id: item for item in await abs_target.list_items("lib-books")}

    rad = items["li-rad-14"]
    assert rad.title == "Stadt des Verderbens"
    assert rad.subtitle == "Das Original"
    assert rad.authors == ["Robert Jordan", "Brandon Sanderson"]
    assert rad.narrators == ["Helmut Krauss"]
    assert rad.series == [LibrarySeriesRef(name="Das Rad der Zeit", sequence="14", id="ser-0")]
    # Identifiers for links to the series and author pages (AP-191).
    assert [(ref.name, ref.id) for ref in rad.author_refs] == [
        ("Robert Jordan", "aut-0"),
        ("Brandon Sanderson", "aut-1"),
    ]
    assert rad.language == "German"
    assert rad.asin == "B000000000"
    assert rad.library_id == "lib-books"
    assert rad.path == "/media/books/Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens"
    assert rad.rel_path == "Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens"
    assert rad.duration_seconds == 120000.5
    assert rad.is_missing is False

    # In the listing this book's series reads "Percy Jackson #1, Camp Half-Blood, Die Chroniken
    # #1": a series name with a comma. Only the structured form keeps the two apart.
    assert items["li-percy-1"].series == [
        LibrarySeriesRef(name="Percy Jackson", sequence="1", id="ser-0"),
        LibrarySeriesRef(name="Camp Half-Blood, Die Chroniken", sequence="1", id="ser-1"),
    ]

    moers = items["li-moers"]
    assert moers.series == []
    assert moers.isbn == "9783000000000"
    assert moers.asin is None


async def test_item_with_129_audio_parts(server: FakeAudiobookshelf) -> None:
    rad = next(item for item in server.items if item["id"] == "li-rad-14")
    rad["media"]["audioFiles"] = [
        {**rad["media"]["audioFiles"][0], "index": index} for index in range(1, 130)
    ]

    async with target(server) as abs_target:
        item = await abs_target.get_item("li-rad-14")

    assert item is not None
    assert item.audio_file_count == 129


async def test_odd_values_in_an_item_are_tolerated(server: FakeAudiobookshelf) -> None:
    moers = next(item for item in server.items if item["id"] == "li-moers")
    moers["isMissing"] = True
    moers["media"]["metadata"].update(
        {
            "title": None,
            "authors": None,
            "narrators": ["", "Dirk Bach"],
            # Old servers stored the sequence as a number, and an empty one as "".
            "series": [
                {"name": "Zamonien", "sequence": 4.0},
                {"name": "Ohne Nummer", "sequence": ""},
            ],
            "asin": " ",
        }
    )
    del moers["media"]["audioFiles"]
    moers["media"]["numAudioFiles"] = 7

    async with target(server) as abs_target:
        item = await abs_target.get_item("li-moers")

    assert item is not None
    assert item.title == "Die Stadt der Träumenden Bücher"  # falls back to the folder name
    assert item.authors == []
    assert item.narrators == ["Dirk Bach"]
    assert item.series == [
        LibrarySeriesRef(name="Zamonien", sequence="4"),
        LibrarySeriesRef(name="Ohne Nummer", sequence=None),
    ]
    assert item.asin is None
    assert item.audio_file_count == 7
    assert item.is_missing is True


async def test_large_library_is_fetched_in_batches(
    server: FakeAudiobookshelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audiobookshelf, "_PAGE_SIZE", 50)
    template_entry = server.pages[0]["results"][0]
    template_item = server.items[0]
    ids = [f"li-{number:03d}" for number in range(120)]
    server.items = [{**copy.deepcopy(template_item), "id": item_id} for item_id in ids]
    server.pages = [
        {
            **server.pages[0],
            "total": len(ids),
            "results": [{**template_entry, "id": item_id} for item_id in ids[start : start + 50]],
        }
        for start in range(0, len(ids), 50)
    ]

    async with target(server) as abs_target:
        items = await abs_target.list_items("lib-books")

    assert [item.id for item in items] == ids
    batches = server.calls("POST", "/api/items/batch/get")
    assert [len(json.loads(request.content)["libraryItemIds"]) for request in batches] == [
        50,
        50,
        20,
    ]


async def test_item_that_vanishes_between_listing_and_fetch_is_left_out(
    server: FakeAudiobookshelf,
) -> None:
    server.items = [item for item in server.items if item["id"] != "li-percy-1"]

    async with target(server) as abs_target:
        items = await abs_target.list_items("lib-books")

    assert [item.id for item in items] == ["li-rad-14", "li-moers"]


async def test_empty_library(server: FakeAudiobookshelf) -> None:
    server.pages = [{**server.pages[0], "results": [], "total": 0}]

    async with target(server) as abs_target:
        assert await abs_target.list_items("lib-books") == []

    assert server.calls("POST", "/api/items/batch/get") == []


async def test_listing_that_never_ends_is_an_error(
    server: FakeAudiobookshelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audiobookshelf, "_MAX_PAGES", 3)
    server.overrides["GET", "/api/libraries/lib-books/items"] = lambda request: httpx.Response(
        200, json={**server.pages[0], "total": 1_000_000}
    )

    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.list_items("lib-books")


async def test_get_item_returns_none_for_unknown_id(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        assert await abs_target.get_item("li-does-not-exist") is None


async def test_find_item_by_rel_path(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        item = await abs_target.find_item_by_rel_path(
            "lib-books", "/Rick Riordan/Percy Jackson (DE)/01 - Diebe im Olymp/"
        )
        missing = await abs_target.find_item_by_rel_path("lib-books", "Rick Riordan/Nichts")

    assert item is not None
    assert item.id == "li-percy-1"
    assert missing is None


async def test_find_item_by_rel_path_ignores_how_umlauts_are_stored(
    server: FakeAudiobookshelf,
) -> None:
    decomposed = unicodedata.normalize("NFD", "Walter Moers/Die Stadt der Träumenden Bücher")
    assert decomposed != "Walter Moers/Die Stadt der Träumenden Bücher"

    async with target(server) as abs_target:
        item = await abs_target.find_item_by_rel_path("lib-books", decomposed)

    assert item is not None
    assert item.id == "li-moers"


async def test_list_ebooks_names_what_can_be_read(server: FakeAudiobookshelf) -> None:
    """Checked against 2.38.0 and 3.0.1: the light listing carries ``media.ebookFormat``."""
    server.pages = copy.deepcopy(server.pages)
    moers = next(e for e in server.pages[1]["results"] if e["id"] == "li-moers")
    moers["media"] = {**moers.get("media", {}), "ebookFormat": "epub"}
    moers["relPath"] = unicodedata.normalize("NFD", moers["relPath"])
    gone = next(e for e in server.pages[0]["results"] if e["id"] == "li-percy-1")
    gone["media"] = {**gone.get("media", {}), "ebookFormat": "pdf"}
    gone["isMissing"] = True

    async with target(server) as abs_target:
        ebooks = await abs_target.list_ebooks("lib-books")

    assert ebooks == {"Walter Moers/Die Stadt der Träumenden Bücher": "li-moers"}
    assert server.calls("POST", "/api/items/batch/get") == []


# --- scan --------------------------------------------------------------------------------


async def test_scan_posts_to_the_library(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        await abs_target.scan("lib-books")
        await abs_target.scan("lib-books", force=True)

    first, second = server.calls("POST", "/api/libraries/lib-books/scan")
    assert "force" not in first.url.params
    assert second.url.params["force"] == "1"


async def test_scan_without_admin_rights_is_an_auth_error(server: FakeAudiobookshelf) -> None:
    server.overrides["POST", "/api/libraries/lib-books/scan"] = lambda request: httpx.Response(403)

    async with target(server) as abs_target:
        with pytest.raises(IntegrationAuthError) as error:
            await abs_target.scan("lib-books")

    assert TOKEN not in str(error.value)
    assert "abs:13378" not in str(error.value)


async def test_scan_of_unknown_library_is_a_response_error(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.scan("lib-unknown")


async def test_library_id_is_escaped_in_the_path(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.scan("../users")

    assert server.requests[-1].url.raw_path == b"/api/libraries/..%2Fusers/scan"


# --- quick match -------------------------------------------------------------------------


async def test_match_asks_for_the_asin_and_leaves_overwriting_to_the_server(
    server: FakeAudiobookshelf,
) -> None:
    server.overrides["POST", "/api/items/li-rad-14/match"] = lambda request: httpx.Response(
        200, json={"updated": True, "libraryItem": server.items[0]}
    )

    async with target(server) as abs_target:
        result = await abs_target.match_item("li-rad-14", provider="audible.de", asin="B0RAD00014")

    assert result.updated is True and result.warning is None
    [request] = server.calls("POST", "/api/items/li-rad-14/match")
    # No overrideCover/overrideDetails: the server's "Prefer matched metadata" decides.
    assert json.loads(request.content) == {"provider": "audible.de", "asin": "B0RAD00014"}


async def test_match_without_a_result_carries_the_warning(server: FakeAudiobookshelf) -> None:
    server.overrides["POST", "/api/items/li-rad-14/match"] = lambda request: httpx.Response(
        200, json={"warning": "No audible.de match found"}
    )

    async with target(server) as abs_target:
        result = await abs_target.match_item("li-rad-14", provider="audible.de")

    assert result.updated is False
    assert result.warning == "No audible.de match found"
    [request] = server.calls("POST", "/api/items/li-rad-14/match")
    assert json.loads(request.content) == {"provider": "audible.de"}


async def test_match_without_update_rights_is_an_auth_error(server: FakeAudiobookshelf) -> None:
    server.overrides["POST", "/api/items/li-rad-14/match"] = lambda request: httpx.Response(403)

    async with target(server) as abs_target:
        with pytest.raises(IntegrationAuthError):
            await abs_target.match_item("li-rad-14", provider="audible.de", asin="B0RAD00014")


async def test_item_id_is_escaped_in_the_match_path(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.match_item("../users", provider="audible.de")

    assert server.requests[-1].url.raw_path == b"/api/items/..%2Fusers/match"


# --- accounts (AP-173) --------------------------------------------------------------------


async def test_list_users_reads_accounts_without_their_tokens(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        accounts = await abs_target.list_users()

    assert [(a.username, a.type, a.is_active, a.has_openid_link) for a in accounts] == [
        ("root", "root", True, False),
        ("Anna", "user", True, True),
        ("gast", "guest", False, False),
    ]
    assert accounts[1].email == "anna@example.org"
    assert accounts[2].email is None
    dumped = json.dumps([account.model_dump() for account in accounts])
    assert "token" not in dumped.lower()
    assert "not-real" not in dumped


async def test_list_users_without_admin_rights_is_an_auth_error(
    server: FakeAudiobookshelf,
) -> None:
    server.overrides["GET", "/api/users"] = lambda request: httpx.Response(403, text="Forbidden")

    async with target(server) as abs_target:
        with pytest.raises(IntegrationAuthError):
            await abs_target.list_users()


async def test_list_users_reads_which_books_an_account_sees(server: FakeAudiobookshelf) -> None:
    users = copy.deepcopy(fixture("users"))
    _, anna, guest = users["users"]
    anna["permissions"] |= {"accessAllTags": False, "selectedTagsNotAccessible": False}
    anna["itemTagsSelected"] = ["Kinder", "Angefragt von anna", 3]
    guest["permissions"] = {"accessAllTags": False, "selectedTagsNotAccessible": True}
    guest["itemTagsSelected"] = ["Horror"]
    server.overrides["GET", "/api/users"] = lambda request: httpx.Response(200, json=users)

    async with target(server) as abs_target:
        accounts = await abs_target.list_users()

    # Root has no tag permission in the answer: it sees every book.
    assert [(a.access_all_tags, a.tags_denied, a.tags) for a in accounts] == [
        (True, False, []),
        (False, False, ["Kinder", "Angefragt von anna"]),
        (False, True, ["Horror"]),
    ]


async def test_tag_access_changes_only_the_tag_permission(server: FakeAudiobookshelf) -> None:
    server.overrides["PATCH", "/api/users/usr anna"] = lambda request: httpx.Response(
        200, json={"success": True, "user": {"id": "usr anna", "token": "not-real-token"}}
    )

    async with target(server) as abs_target:
        await abs_target.set_tag_access(
            "usr anna", all_tags=False, tags=["Kinder", "Angefragt von anna"]
        )
        await abs_target.set_tag_access("usr anna", all_tags=True, tags=[])

    calls = server.calls("PATCH", "/api/users/usr anna")
    assert calls[0].url.raw_path == b"/api/users/usr%20anna"
    # Audiobookshelf keeps every permission the request does not name.
    assert [json.loads(call.content) for call in calls] == [
        {
            "permissions": {"accessAllTags": False, "selectedTagsNotAccessible": False},
            "itemTagsSelected": ["Kinder", "Angefragt von anna"],
        },
        {
            "permissions": {"accessAllTags": True, "selectedTagsNotAccessible": False},
            "itemTagsSelected": [],
        },
    ]


async def test_tag_access_of_the_root_account_is_refused(server: FakeAudiobookshelf) -> None:
    server.overrides["PATCH", "/api/users/root"] = lambda request: httpx.Response(
        403, text="Forbidden"
    )

    async with target(server) as abs_target:
        with pytest.raises(IntegrationAuthError):
            await abs_target.set_tag_access("root", all_tags=False, tags=["Angefragt von root"])


async def test_listening_progress_of_one_account(server: FakeAudiobookshelf) -> None:
    account = {
        "id": "usr anna",
        "username": "Anna",
        "token": "not-real-token",
        "bookmarks": [{"libraryItemId": "li-x", "title": "Stelle"}],
        "mediaProgress": [
            {
                "id": "li-rad-14",
                "libraryItemId": "li-rad-14",
                "episodeId": None,
                "progress": 0.25,
                "isFinished": False,
                "lastUpdate": 1763550000000,
                "duration": 40000.5,
                "currentTime": 10000.125,
                "hideFromContinueListening": True,
                "startedAt": 1763540000000,
                "finishedAt": None,
                "media": {"metadata": {"title": "Ein großes Objekt"}},
            },
            {
                "id": "li-pod-ep1",
                "libraryItemId": "li-pod",
                "episodeId": "ep1",
                "progress": 1,
                "isFinished": True,
                "lastUpdate": 1763560000000,
            },
            {
                "id": "li-nichts",
                "libraryItemId": "li-nichts",
                "episodeId": None,
                "progress": 1,
                "isFinished": True,
                "lastUpdate": 1763555000000,
                # Marked as finished without listening: Audiobookshelf knows no length.
                "duration": 0,
                "currentTime": 0,
                "finishedAt": 1763555000000,
            },
        ],
    }
    server.overrides["GET", "/api/users/usr anna"] = lambda request: httpx.Response(
        200, json=account
    )

    async with target(server) as abs_target:
        progress = await abs_target.listening_progress("usr anna")

    # Books only (no podcast episodes), the newest first.
    assert [(p.library_item_id, p.is_finished, p.progress) for p in progress] == [
        ("li-nichts", True, 1.0),
        ("li-rad-14", False, 0.25),
    ]
    assert progress[0].last_update == datetime(2025, 11, 19, 12, 23, 20, tzinfo=UTC)
    # What the row "Weiterhören" needs: where the account stopped, and what it put away.
    finished, started = progress
    assert (finished.duration_seconds, finished.hidden) == (None, False)
    assert finished.finished_at == datetime(2025, 11, 19, 12, 23, 20, tzinfo=UTC)
    assert (started.current_seconds, started.duration_seconds) == (10000.125, 40000.5)
    assert (started.hidden, started.finished_at) == (True, None)
    assert server.requests[-1].url.raw_path == b"/api/users/usr%20anna"
    assert "not-real" not in json.dumps([p.model_dump(mode="json") for p in progress])


async def test_one_account_now_with_its_permission_and_what_it_listened_to(
    server: FakeAudiobookshelf,
) -> None:
    """``GET /api/users/{id}`` as ``UserController.findOne`` answers in 2.38: the account as
    ``toOldJSONForBrowser`` shows it, with ``mediaProgress``. Podcasts count too: the tag
    permission hides them as well."""
    account = {
        "id": "usr anna",
        "username": "Anna",
        "email": "",
        "type": "user",
        "token": "not-real-token",
        "isActive": True,
        "permissions": {
            "download": True,
            "accessAllTags": False,
            "selectedTagsNotAccessible": False,
        },
        "librariesAccessible": [],
        "itemTagsSelected": ["Angefragt von anna"],
        "hasOpenIDLink": True,
        "mediaProgress": [
            {"libraryItemId": "li-rad-14", "episodeId": None, "progress": 0.5, "lastUpdate": 2},
            {"libraryItemId": "li-pod", "episodeId": "ep1", "progress": 1, "lastUpdate": 1},
            {"libraryItemId": "li-pod", "episodeId": "ep2", "progress": 0.1, "lastUpdate": 3},
        ],
    }
    server.overrides["GET", "/api/users/usr anna"] = lambda request: httpx.Response(
        200, json=account
    )

    async with target(server) as abs_target:
        found, heard = await abs_target.account("usr anna")

    assert (found.id, found.username, found.email, found.type) == ("usr anna", "Anna", None, "user")
    assert (found.access_all_tags, found.tags_denied, found.tags) == (
        False,
        False,
        ["Angefragt von anna"],
    )
    assert heard == ["li-pod", "li-rad-14"]
    assert "not-real" not in found.model_dump_json()


async def test_listening_progress_of_an_unknown_account(server: FakeAudiobookshelf) -> None:
    server.overrides["GET", "/api/users/gone"] = lambda request: httpx.Response(
        404, text="Not Found"
    )

    async with target(server) as abs_target:
        with pytest.raises(IntegrationError):
            await abs_target.listening_progress("gone")


LISTENING_STATS = {
    "totalTime": 54321.5,
    "items": {
        "li-rad-14": {
            "id": "li-rad-14",
            "timeListening": 7200,
            "mediaMetadata": {
                "title": "Ein großes Objekt",
                "authors": [{"id": "au-1", "name": "Robert Jordan"}, {"id": "au-2", "name": " "}],
                "narrators": ["Helmut Krauss", 7],
                "series": [{"id": "se-1", "name": "Das Rad der Zeit", "sequence": "14"}],
                "asin": "B0RAD00014",
            },
        },
        "li-nichts": {
            "id": "li-nichts",
            "timeListening": "45000.5",
            "mediaMetadata": {"title": "Nichts", "authors": [], "narrators": None},
        },
        "li-pod": {
            "id": "li-pod",
            "timeListening": 2121,
            "mediaMetadata": {"title": "Ein Podcast", "author": "Jemand"},
        },
        "li-kaputt": {"id": "li-kaputt", "timeListening": 5, "mediaMetadata": None},
    },
    "days": {"2026-11-18": 3600, "2026-11-19": 0, "2026-10-01": 50721.5},
    "dayOfWeek": {"Mittwoch": 3600},
    "today": 0,
    "recentSessions": [
        {
            "id": "ses-1",
            "deviceInfo": {"ipAddress": "192.168.1.23", "clientName": "Abs Android"},
            "timeListening": 60,
        }
    ],
}


async def test_listening_stats_of_one_account(server: FakeAudiobookshelf) -> None:
    server.overrides["GET", "/api/users/usr anna/listening-stats"] = lambda request: httpx.Response(
        200, json=LISTENING_STATS
    )

    async with target(server) as abs_target:
        stats = await abs_target.listening_stats("usr anna")

    assert stats.total_seconds == 54321.5
    # Days without listening are dropped.
    assert stats.days == {"2026-11-18": 3600, "2026-10-01": 50721.5}
    # Books only (the podcast has one author text instead of a list), the most heard first.
    assert [(book.library_item_id, book.seconds) for book in stats.books] == [
        ("li-nichts", 45000.5),
        ("li-rad-14", 7200),
    ]
    rad = stats.books[1]
    assert (rad.title, rad.authors, rad.narrators, rad.asin) == (
        "Ein großes Objekt",
        ["Robert Jordan"],
        ["Helmut Krauss"],
        "B0RAD00014",
    )
    assert server.requests[-1].url.raw_path == b"/api/users/usr%20anna/listening-stats"
    # The recent sessions carry IP addresses and devices: never read.
    assert "192.168.1.23" not in stats.model_dump_json()


async def test_listening_stats_of_an_unknown_account(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        with pytest.raises(IntegrationError):
            await abs_target.listening_stats("gone")


async def test_listening_stats_with_an_odd_answer(server: FakeAudiobookshelf) -> None:
    server.overrides["GET", "/api/users/anna/listening-stats"] = lambda request: httpx.Response(
        200, json={"items": [], "days": "nope"}
    )

    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.listening_stats("anna")


# --- read-only ---------------------------------------------------------------------------


async def test_reading_never_uses_a_changing_endpoint(server: FakeAudiobookshelf) -> None:
    async with target(server) as abs_target:
        await abs_target.test()
        await abs_target.list_libraries()
        await abs_target.list_items("lib-books")
        await abs_target.get_item("li-rad-14")
        await abs_target.find_item_by_rel_path("lib-books", "Rick Riordan/Nichts")
        await abs_target.list_users()
        with pytest.raises(IntegrationError):
            await abs_target.listening_stats("gone")

    # The two POSTs below only read. Nothing else may be sent while reading.
    reading_posts = {"/api/authorize", "/api/items/batch/get"}
    assert all(
        request.method == "GET" or (request.method == "POST" and request.url.path in reading_posts)
        for request in server.requests
    )


ITUNES_HITS = [
    {
        "id": 293863242,
        "artistId": 279725677,
        "title": "Die Jagd beginnt: Das Rad der Zeit 2 (Ungekürzt)",
        "author": "Robert Jordan",
        "description": "...",
        "publishedYear": "2008",
        "genres": ["Sci-Fi & Fantasy"],
        "cover": "https://is1-ssl.mzstatic.com/image/thumb/Music/v4/rm_image.jpg/600x600bb.jpg",
    },
    {"id": 2, "title": " ", "author": "Niemand", "cover": None},
    "not an object",
]


async def test_search_books_at_a_provider(server: FakeAudiobookshelf) -> None:
    server.overrides["GET", "/api/search/books"] = lambda request: httpx.Response(
        200, json=ITUNES_HITS
    )

    async with target(server) as abs_target:
        hits = await abs_target.search_books("Die Jagd beginnt", "Robert Jordan", provider="itunes")

    assert [(hit.title, hit.author, hit.cover) for hit in hits] == [
        (
            "Die Jagd beginnt: Das Rad der Zeit 2 (Ungekürzt)",
            "Robert Jordan",
            "https://is1-ssl.mzstatic.com/image/thumb/Music/v4/rm_image.jpg/600x600bb.jpg",
        )
    ]
    [request] = server.calls("GET", "/api/search/books")
    assert dict(request.url.params) == {
        "title": "Die Jagd beginnt",
        "author": "Robert Jordan",
        "provider": "itunes",
    }


async def test_search_books_without_author_and_with_a_wrapped_list(
    server: FakeAudiobookshelf,
) -> None:
    server.overrides["GET", "/api/search/books"] = lambda request: httpx.Response(
        200, json={"results": ITUNES_HITS[:1]}
    )

    async with target(server) as abs_target:
        hits = await abs_target.search_books("Die Jagd beginnt", None, provider="itunes")

    assert len(hits) == 1
    [request] = server.calls("GET", "/api/search/books")
    assert "author" not in request.url.params


AUDIBLE_HITS = [
    {
        "title": "Die Jagd beginnt",
        "subtitle": "Das Rad der Zeit 2",
        "author": "Robert Jordan",
        "narrator": "Detlef Bierstedt, Anna Sprecherin",
        "publisher": "Audible Studios",
        "publishedYear": "2014",
        "description": "Rand al'Thor ...",
        "cover": "https://m.media-amazon.com/images/I/51abc.jpg",
        "asin": "B0RAD00002",
        "isbn": None,
        "genres": ["Fantasy"],
        "tags": "Fantasy, Epic",
        "series": [{"series": "Das Rad der Zeit", "sequence": "2"}],
        "language": "German",
        "duration": 1234,
        "region": "de",
        "rating": "4.6",
        "abridged": False,
    },
    # Odd values are left out instead of failing the search.
    {
        "title": "Ohne alles",
        "series": [{"name": "Nach Doku", "sequence": 3}, "x"],
        "duration": 0,
        "asin": 12,
        "abridged": "no",
        "language": None,
    },
]


async def test_search_books_at_audible_keeps_the_audible_details(
    server: FakeAudiobookshelf,
) -> None:
    server.overrides["GET", "/api/search/books"] = lambda request: httpx.Response(
        200, json=AUDIBLE_HITS
    )

    async with target(server) as abs_target:
        first, odd = await abs_target.search_books("Die Jagd beginnt", None, provider="audible.de")

    assert (first.asin, first.narrator, first.language) == (
        "B0RAD00002",
        "Detlef Bierstedt, Anna Sprecherin",
        "German",
    )
    assert first.series == [("Das Rad der Zeit", "2")]
    assert (first.duration_minutes, first.abridged, first.publisher) == (
        1234,
        False,
        "Audible Studios",
    )
    assert odd.series == [("Nach Doku", "3")]
    assert (odd.asin, odd.duration_minutes, odd.abridged, odd.language) == (
        None,
        None,
        None,
        None,
    )


async def test_search_books_with_an_odd_answer(server: FakeAudiobookshelf) -> None:
    server.overrides["GET", "/api/search/books"] = lambda request: httpx.Response(200, json="no")

    async with target(server) as abs_target:
        with pytest.raises(IntegrationResponseError):
            await abs_target.search_books("Die Jagd beginnt", None, provider="itunes")
