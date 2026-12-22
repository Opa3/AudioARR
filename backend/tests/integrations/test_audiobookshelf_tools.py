"""Audiobookshelf calls for the M4B merge (UP-07) against simulated responses.

Request formats follow the source of Audiobookshelf 2.38.0 (``ToolsController``,
``LibraryItemController``, ``MiscController``). Not captured from a live server.
"""

import copy
import json
from typing import Any

import httpx
import pytest

from audioarr.integrations.base import (
    IntegrationAuthError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.library.base import (
    EncodeOptions,
    LibraryChapter,
    LibraryMetadataUpdate,
    LibrarySeriesRef,
    LibraryTags,
    LibraryTools,
)

from .test_audiobookshelf import FakeAudiobookshelf, fixture, target

pytestmark = pytest.mark.integration


@pytest.fixture
def server() -> FakeAudiobookshelf:
    return FakeAudiobookshelf()


def _answer(status: int, body: Any = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if body is None:
            return httpx.Response(status, text="OK" if status < 400 else "Error")
        return httpx.Response(status, json=body)

    return handler


def test_implements_the_tools_interface(server: FakeAudiobookshelf) -> None:
    assert isinstance(target(server), LibraryTools)


async def test_details_of_several_items_come_in_one_request(server: FakeAudiobookshelf) -> None:
    first = copy.deepcopy(fixture("batch_get")["libraryItems"][0])
    first["media"]["chapters"] = [
        {"id": 0, "start": 0, "end": 930.2, "title": "Kapitel 1"},
        {"id": 1, "start": 930.2, "end": 1800, "title": "Kapitel 2"},
    ]
    second = copy.deepcopy(first)
    second["id"] = "li-second"
    second["media"]["chapters"] = None
    podcast = copy.deepcopy(first)
    podcast["id"] = "li-podcast"
    podcast["mediaType"] = "podcast"
    server.items = [first, second, podcast]

    async with target(server) as abs_:
        details = await abs_.get_item_details(["li-second", "li-unknown", "li-podcast", "li-moers"])
        nothing = await abs_.get_item_details([])

    assert nothing == []
    assert [detail.item.id for detail in details] == ["li-second", "li-moers"]
    assert details[0].chapters == []
    assert [(c.start, c.end, c.title) for c in details[1].chapters] == [
        (0.0, 930.2, "Kapitel 1"),
        (930.2, 1800.0, "Kapitel 2"),
    ]
    (request,) = server.calls("POST", "/api/items/batch/get")
    assert json.loads(request.content)["libraryItemIds"] == [
        "li-second",
        "li-unknown",
        "li-podcast",
        "li-moers",
    ]


async def test_detail_lists_the_played_files_in_order(server: FakeAudiobookshelf) -> None:
    item = copy.deepcopy(fixture("batch_get")["libraryItems"][0])
    first = item["media"]["audioFiles"][0]
    second = copy.deepcopy(first)
    second["index"] = 2
    second["ino"] = "1002"
    second["metadata"]["path"] = item["path"] + "/CD2/002.m4a"
    second["metadata"]["relPath"] = "002.m4a"
    second["metaTags"] = {"tagTitle": "Prolog"}
    second["chapters"] = [{"id": 0, "start": 0, "end": 12.5, "title": "Anfang"}]
    excluded = copy.deepcopy(first)
    excluded["index"] = 3
    excluded["exclude"] = True
    item["media"]["audioFiles"] = [second, excluded, first]
    item["media"]["chapters"] = [{"id": 0, "start": 0, "end": 930.2, "title": "Kapitel 1"}]
    server.items = [item]

    async with target(server) as abs_:
        detail = await abs_.get_item_detail("li-moers")
        missing = await abs_.get_item_detail("li-unknown")

    assert missing is None
    assert detail is not None
    assert detail.item.title == "Die Stadt der Träumenden Bücher"
    assert [
        (f.index, f.ino, f.rel_path, f.codec, f.bitrate, f.tag_title) for f in detail.audio_files
    ] == [
        (1, "1001", "Die Stadt der Träumenden Bücher - 001.m4a", "aac", 64000, None),
        (2, "1002", "CD2/002.m4a", "aac", 64000, "Prolog"),
    ]
    assert detail.audio_files[0].extension == "m4a"
    assert detail.audio_files[1].chapters == [LibraryChapter(start=0, end=12.5, title="Anfang")]
    assert detail.chapters == [LibraryChapter(start=0, end=930.2, title="Kapitel 1")]
    assert (detail.is_file, detail.genres) == (False, ["Fantasy"])


async def test_encoder_options_go_into_the_query(server: FakeAudiobookshelf) -> None:
    path = "/api/tools/item/li-moers/encode-m4b"
    server.overrides[("POST", path)] = _answer(200)

    async with target(server) as abs_:
        await abs_.start_m4b_encode("li-moers", EncodeOptions(codec="copy", bitrate="64k"))

    [call] = server.calls("POST", path)
    assert dict(call.url.params) == {"codec": "copy", "bitrate": "64k", "channels": "2"}
    assert call.content == b""


async def test_an_encode_that_is_already_running(server: FakeAudiobookshelf) -> None:
    # Audiobookshelf answers "Encode already in progress" with HTTP 500.
    server.overrides[("POST", "/api/tools/item/li-moers/encode-m4b")] = _answer(500)

    async with target(server) as abs_:
        with pytest.raises(IntegrationUnavailableError):
            await abs_.start_m4b_encode("li-moers", EncodeOptions())


async def test_cancel(server: FakeAudiobookshelf) -> None:
    path = "/api/tools/item/li-moers/encode-m4b"
    server.overrides[("DELETE", path)] = _answer(200)

    async with target(server) as abs_:
        assert await abs_.cancel_m4b_encode("li-moers") is True
        # Nothing running: Audiobookshelf answers 404, which is no error here.
        assert await abs_.cancel_m4b_encode("li-other") is False
        server.overrides[("DELETE", path)] = _answer(403)
        with pytest.raises(IntegrationAuthError):
            await abs_.cancel_m4b_encode("li-moers")


async def test_metadata_update_sends_only_what_is_set(server: FakeAudiobookshelf) -> None:
    path = "/api/items/li-moers/media"
    server.overrides[("PATCH", path)] = _answer(200, {"updated": True, "libraryItem": {}})
    update = LibraryMetadataUpdate(
        title="Die Jagd beginnt",
        authors=["Robert Jordan"],
        series=[
            LibrarySeriesRef(name="Das Rad der Zeit", sequence="2"),
            LibrarySeriesRef(name="X"),
        ],
        language="German",
        abridged=False,
    )

    async with target(server) as abs_:
        assert await abs_.update_metadata("li-moers", update) is True

    [call] = server.calls("PATCH", path)
    assert json.loads(call.content) == {
        "metadata": {
            "title": "Die Jagd beginnt",
            "language": "German",
            "abridged": False,
            "authors": [{"name": "Robert Jordan"}],
            "series": [{"name": "Das Rad der Zeit", "sequence": "2"}, {"name": "X"}],
        }
    }


async def test_chapters_are_numbered_from_zero(server: FakeAudiobookshelf) -> None:
    path = "/api/items/li-moers/chapters"
    server.overrides[("POST", path)] = _answer(200, {"success": True, "updated": False})
    chapters = [
        LibraryChapter(start=0, end=60, title="Prolog"),
        LibraryChapter(start=60, end=120.5, title="Der Wolf"),
    ]

    async with target(server) as abs_:
        assert await abs_.set_chapters("li-moers", chapters) is False

    [call] = server.calls("POST", path)
    assert json.loads(call.content) == {
        "chapters": [
            {"id": 0, "start": 0, "end": 60, "title": "Prolog"},
            {"id": 1, "start": 60, "end": 120.5, "title": "Der Wolf"},
        ]
    }


async def test_rescan_returns_the_result(server: FakeAudiobookshelf) -> None:
    server.overrides[("POST", "/api/items/li-moers/scan")] = _answer(200, {"result": "UPDATED"})

    async with target(server) as abs_:
        assert await abs_.rescan_item("li-moers") == "UPDATED"
        with pytest.raises(IntegrationResponseError):
            await abs_.rescan_item("../users")

    assert server.requests[-1].url.raw_path == b"/api/items/..%2Fusers/scan"


async def test_tasks(server: FakeAudiobookshelf) -> None:
    server.overrides[("GET", "/api/tasks")] = _answer(
        200,
        {
            "tasks": [
                {
                    "id": "t1",
                    "action": "encode-m4b",
                    "data": {"libraryItemId": "li-moers", "ffmpeg": {}},
                    "isFinished": False,
                    "isFailed": False,
                    "error": "",
                },
                {
                    "id": "t2",
                    "action": "embed-metadata",
                    "isFinished": True,
                    "isFailed": True,
                    "error": "Failed",
                },
            ],
            "queuedTaskData": {},
        },
    )

    async with target(server) as abs_:
        tasks = await abs_.list_tasks()

    assert [(t.id, t.action, t.item_id, t.is_finished, t.is_failed, t.error) for t in tasks] == [
        ("t1", "encode-m4b", "li-moers", False, False, None),
        ("t2", "embed-metadata", None, True, True, "Failed"),
    ]


async def test_embed_and_purge(server: FakeAudiobookshelf) -> None:
    embed = "/api/tools/item/li-moers/embed-metadata"
    server.overrides[("POST", embed)] = _answer(200)
    server.overrides[("POST", "/api/cache/items/purge")] = _answer(200)

    async with target(server) as abs_:
        await abs_.embed_metadata("li-moers")
        await abs_.purge_item_cache()

    [call] = server.calls("POST", embed)
    assert dict(call.url.params) == {"forceEmbedChapters": "1", "backup": "0"}
    assert len(server.calls("POST", "/api/cache/items/purge")) == 1


# --- tags ("Angefragt von anna") ------------------------------------------------------------


def test_implements_the_tags_interface(server: FakeAudiobookshelf) -> None:
    assert isinstance(target(server), LibraryTags)


async def test_tags_are_read_exactly_as_stored(server: FakeAudiobookshelf) -> None:
    first = copy.deepcopy(fixture("batch_get")["libraryItems"][0])
    first["media"]["tags"] = ["Fantasy", " Angefragt von anna", 7]
    untagged = copy.deepcopy(first)
    untagged["id"] = "li-untagged"
    untagged["media"]["tags"] = None
    server.items = [first, untagged]

    async with target(server) as abs_:
        tags = await abs_.item_tags(["li-moers", "li-untagged", "li-unknown", "li-moers"])
        item = await abs_.get_item("li-moers")

    assert tags == {"li-moers": ["Fantasy", " Angefragt von anna"], "li-untagged": []}
    assert item is not None and item.tags == ["Fantasy", " Angefragt von anna"]
    (request,) = server.calls("POST", "/api/items/batch/get")[:1]
    assert json.loads(request.content)["libraryItemIds"] == [
        "li-moers",
        "li-untagged",
        "li-unknown",
    ]


async def test_tags_of_many_items_are_read_in_groups(server: FakeAudiobookshelf) -> None:
    template = fixture("batch_get")["libraryItems"][0]
    server.items = []
    for number in range(120):
        item = copy.deepcopy(template)
        item["id"] = f"li-{number}"
        server.items.append(item)

    async with target(server) as abs_:
        tags = await abs_.item_tags([f"li-{number}" for number in range(120)])

    assert len(tags) == 120
    assert len(server.calls("POST", "/api/items/batch/get")) == 3


async def test_setting_tags_replaces_the_list_at_the_top_level(server: FakeAudiobookshelf) -> None:
    path = "/api/items/li%2Fodd/media"
    server.overrides[("PATCH", "/api/items/li/odd/media")] = _answer(
        200, {"updated": True, "libraryItem": {}}
    )

    async with target(server) as abs_:
        assert await abs_.set_item_tags("li/odd", ["Fantasy", "Angefragt von anna"]) is True

    [call] = [r for r in server.requests if r.method == "PATCH"]
    assert call.url.raw_path.decode() == path
    assert json.loads(call.content) == {"tags": ["Fantasy", "Angefragt von anna"]}


async def test_setting_tags_without_rights_is_an_auth_error(server: FakeAudiobookshelf) -> None:
    server.overrides[("PATCH", "/api/items/li-moers/media")] = _answer(403)

    async with target(server) as abs_:
        with pytest.raises(IntegrationAuthError):
            await abs_.set_item_tags("li-moers", ["Angefragt von anna"])
