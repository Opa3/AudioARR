"""Chapter marks through the API (``docs/kapitel.md``)."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select

from audioarr.core.types import Language
from audioarr.db.models import Job, LibraryItem
from audioarr.jobs.chapters import CHAPTERS_CHECK, CHAPTERS_REPAIR, ChapterDoctor
from audioarr.jobs.registry import JobContext

from ..chapters.fakes import HOUR, FakeChapterAdapters, FakeChapterTools, audible, chapters
from ..fakes import FakeMetadata

URL = "/api/v1/library/chapters"
GOOD = "B0GOOD0001"
OTHER = "B0OTHER001"
NAMES = ["Prolog", "Der Auftrag", "Die Reise", "Heimkehr"]


@pytest.fixture
async def tools(app: FastAPI) -> FakeChapterTools:
    """The app with Audiobookshelf and Audible in memory, and no check queued."""
    fake = FakeChapterTools()
    app.state.adapters = FakeChapterAdapters(fake)
    app.state.metadata = FakeMetadata()
    await app.state.settings_store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "abs-token", "public_url": "https://abs.example"},
    )
    async with app.state.session_factory() as session:
        await session.execute(delete(Job).where(Job.kind == CHAPTERS_CHECK))
        await session.commit()
    return fake


async def _book(
    app: FastAPI,
    tools: FakeChapterTools,
    abs_id: str,
    title: str,
    marks: Any = (),
    *,
    files: tuple[float, ...] = (10 * HOUR,),
    asin: str | None = None,
) -> int:
    tools.add(abs_id, title, marks, files=files, asin=asin)
    async with app.state.session_factory() as session:
        item = LibraryItem(
            path=f"Anna Autorin/Reihe/{title}",
            abs_item_id=abs_id,
            file_count=len(files),
            language=Language.DE,
            detected={
                "title": title,
                "authors": ["Anna Autorin"],
                "series": [{"name": "Reihe", "sequence": "2"}],
                "asin": asin,
            },
        )
        session.add(item)
        await session.commit()
        return int(item.id)


async def _check(app: FastAPI) -> None:
    doctor: ChapterDoctor = app.state.chapters
    await doctor.check(
        JobContext(job_id=1, kind=CHAPTERS_CHECK, payload={}, attempt=1, max_attempts=2)
    )


async def _library(app: FastAPI, tools: FakeChapterTools) -> dict[str, int]:
    """Four books: fine, without chapters (Audible fits), broken (no fit), only its files."""
    metadata: FakeMetadata = app.state.metadata
    metadata.chapter_sets[GOOD] = audible(GOOD, HOUR, 4 * HOUR, 3 * HOUR, 2 * HOUR, names=NAMES)
    metadata.chapter_sets[OTHER] = audible(OTHER, HOUR, HOUR)
    ids = {
        "fine": await _book(
            app, tools, "li-fine", "Gut", chapters(0, HOUR, 10 * HOUR, names=NAMES), asin=GOOD
        ),
        "bare": await _book(app, tools, "li-bare", "Ohne Kapitel", asin=GOOD),
        "broken": await _book(
            app, tools, "li-broken", "Kaputt", chapters(0, HOUR, 2 * HOUR, names=NAMES), asin=OTHER
        ),
        "tracks": await _book(
            app,
            tools,
            "li-tracks",
            "Nur Dateien",
            chapters(0, 5 * HOUR, 10 * HOUR, names=["Track 01", "Track 02"]),
            files=(5 * HOUR, 5 * HOUR),
        ),
    }
    await _check(app)
    return ids


async def test_page_lists_the_problems_with_what_audible_offers(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    ids = await _library(app, tools)

    response = await client.get(URL)

    assert response.status_code == 200
    page = response.json()
    assert page["summary"] | {"checked_at": None} == {
        "checked": 4,
        "ok": 1,
        "missing": 1,
        "broken": 1,
        "tracks": 1,
        "ignored": 0,
        "repaired": 0,
        "sure": 1,
        "sure_tracks": 0,
        "waiting": 0,
        "checked_at": None,
    }
    assert page["summary"]["checked_at"] is not None
    assert (page["running"], page["repairing"], page["auto_repair"]) == (False, False, False)
    assert page["total"] == 2
    broken, bare = page["items"]
    assert (bare["library_item_id"], broken["library_item_id"]) == (ids["bare"], ids["broken"])
    assert bare | {"checked_at": None} == {
        "library_item_id": ids["bare"],
        "path": "Anna Autorin/Reihe/Ohne Kapitel",
        "title": "Ohne Kapitel",
        "authors": ["Anna Autorin"],
        "series": "Reihe #2",
        "book_id": None,
        "library_url": "https://abs.example/audiobookshelf/item/li-bare",
        "status": "missing",
        "findings": [{"code": "none", "count": None, "seconds": None}],
        "chapter_count": 0,
        "duration": 10 * HOUR,
        "asin_by_hand": None,
        "proposal": {
            "asin": GOOD,
            "fit": "exact",
            "chapters": 4,
            "trimmed": False,
            "difference": 0.0,
            "source_runtime": 10 * HOUR,
            "accurate": True,
            "named": True,
        },
        "ignored": False,
        "ignored_by": None,
        "repaired_at": None,
        "repaired_by": None,
        "can_undo": False,
        "checked_at": None,
    }
    assert broken["findings"] == [{"code": "ends_early", "count": None, "seconds": 8 * HOUR}]
    assert broken["proposal"]["fit"] == "mismatch"


async def test_views_search_and_fit_filter(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    ids = await _library(app, tools)

    async def listed(**params: Any) -> list[int]:
        response = await client.get(URL, params=params)
        assert response.status_code == 200
        return [item["library_item_id"] for item in response.json()["items"]]

    assert await listed(view="missing") == [ids["bare"]]
    assert await listed(view="broken") == [ids["broken"]]
    assert await listed(view="tracks") == [ids["tracks"]]
    assert await listed(view="repaired") == []
    assert len(await listed(view="all")) == 4
    assert await listed(view="all", q="nur dateien") == [ids["tracks"]]
    assert await listed(fit="exact") == [ids["bare"]]
    assert await listed(view="all", limit=1, offset=1) == [ids["broken"]]


async def test_detail_shows_current_and_proposed_chapters(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    ids = await _library(app, tools)

    detail = (await client.get(f"{URL}/{ids['broken']}")).json()

    assert [chapter["title"] for chapter in detail["current"]] == ["Prolog", "Der Auftrag"]
    assert detail["proposed"] == []
    assert detail["previous"] is None

    detail = (await client.get(f"{URL}/{ids['bare']}")).json()

    assert detail["current"] == []
    assert detail["proposed"][1] == {"start": HOUR, "end": 5 * HOUR, "title": "Der Auftrag"}

    tools.down = True
    detail = (await client.get(f"{URL}/{ids['bare']}")).json()
    assert detail["current"] is None
    assert len(detail["proposed"]) == 4

    assert (await client.get(f"{URL}/9999")).status_code == 404


async def test_repair_undo_and_ignore(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    ids = await _library(app, tools)

    response = await client.post(f"{URL}/{ids['bare']}/repair", json={})

    assert response.status_code == 200
    item = response.json()
    assert (item["status"], item["chapter_count"], item["can_undo"]) == ("ok", 4, True)
    assert item["repaired_by"] is not None
    assert [chapter.title for chapter in tools.details["li-bare"].chapters] == NAMES
    page = (await client.get(URL, params={"view": "repaired"})).json()
    assert [entry["library_item_id"] for entry in page["items"]] == [ids["bare"]]
    assert (page["summary"]["missing"], page["summary"]["repaired"]) == (0, 1)

    response = await client.post(f"{URL}/{ids['bare']}/undo")

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["can_undo"]) == ("missing", False)
    assert tools.details["li-bare"].chapters == []
    assert (await client.post(f"{URL}/{ids['bare']}/undo")).status_code == 409

    refused = await client.post(f"{URL}/{ids['broken']}/repair", json={"allow_close": True})
    assert refused.status_code == 409
    assert "keine passenden Kapitel" in refused.json()["detail"]

    response = await client.post(f"{URL}/{ids['broken']}/ignore", json={})
    assert response.json()["ignored"] is True
    page = (await client.get(URL)).json()
    assert [entry["library_item_id"] for entry in page["items"]] == [ids["bare"]]
    assert page["summary"]["ignored"] == 1
    ignored = (await client.get(URL, params={"view": "ignored"})).json()["items"]
    assert [entry["library_item_id"] for entry in ignored] == [ids["broken"]]
    response = await client.post(f"{URL}/{ids['broken']}/ignore", json={"ignored": False})
    assert response.json()["ignored"] is False


async def test_lookup_with_another_asin(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    ids = await _library(app, tools)
    tools.add("li-broken", "Kaputt", chapters(0, HOUR, 2 * HOUR, names=NAMES), asin=OTHER)

    response = await client.post(f"{URL}/{ids['broken']}/lookup", json={"asin": GOOD})

    assert response.status_code == 200
    item = response.json()
    assert (item["asin_by_hand"], item["proposal"]["fit"], item["proposal"]["asin"]) == (
        GOOD,
        "exact",
        GOOD,
    )

    response = await client.post(f"{URL}/{ids['broken']}/lookup", json={"forget_asin": True})
    assert (response.json()["asin_by_hand"], response.json()["proposal"]["fit"]) == (
        None,
        "mismatch",
    )

    response = await client.post(f"{URL}/{ids['broken']}/lookup", json={"asin": "zu kurz"})
    assert response.status_code == 409

    tools.down = True
    response = await client.post(f"{URL}/{ids['broken']}/lookup", json={})
    assert response.status_code == 502


async def test_check_and_repair_all_are_queued_once(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    await _library(app, tools)

    first = await client.post(f"{URL}/check")
    second = await client.post(f"{URL}/check")

    assert first.status_code == 202
    assert first.json() == second.json()
    assert (await client.get(URL)).json()["running"] is True

    response = await client.post(f"{URL}/repair", json={})

    assert response.status_code == 202
    assert response.json() == {"queued": 1}
    async with app.state.session_factory() as session:
        (job,) = list(await session.scalars(select(Job).where(Job.kind == CHAPTERS_REPAIR)))
    assert job.payload["statuses"] == ["missing", "broken"]
    assert (await client.get(URL)).json()["repairing"] is True

    # Nothing fits exactly among the books that are only their files: no job.
    response = await client.post(f"{URL}/repair", json={"statuses": ["tracks"]})
    assert response.json() == {"queued": 0}
    assert (await client.post(f"{URL}/repair", json={"statuses": ["ok"]})).status_code == 422


async def test_without_audiobookshelf_actions_say_so(
    client: httpx.AsyncClient, app: FastAPI, tools: FakeChapterTools
) -> None:
    ids = await _library(app, tools)
    await app.state.settings_store.update("audiobookshelf", {"url": ""})

    response = await client.post(f"{URL}/{ids['bare']}/repair", json={})

    assert response.status_code == 409
    assert "nicht eingerichtet" in response.json()["detail"]


async def test_users_of_the_portal_are_kept_out(
    anonymous_client: httpx.AsyncClient, tools: FakeChapterTools
) -> None:
    assert (await anonymous_client.get(URL)).status_code == 401
