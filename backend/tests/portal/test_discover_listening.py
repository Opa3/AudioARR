"""The row "Weiterhören" over HTTP: listening progress with the next volume (docs/entdecken.md)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from audioarr.core.discover import ListeningHistory
from audioarr.db.models import Edition, LibraryItem, User
from audioarr.integrations.library.base import ListeningProgress
from tests.fakes import FakeAdapters, FakeLibraryTarget, FakeMetadata

from .conftest import Login

ROW = "continue_listening"
RAD_1, RAD_2, RAD_3 = "B0RAD00001", "B0RAD00002", "B0RAD00003"
EYE, STANDALONE = "B0EYE00001", "B0STAND001"


@pytest.fixture
async def audiobookshelf(app: FastAPI) -> FakeLibraryTarget:
    """Audiobookshelf set up and replaced by a fake; Anna's account is ``abs-anna``."""
    adapters = FakeAdapters()
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "token": "abs-secret-token"}
    )
    return adapters.fake_library


async def _link(app: FastAPI, login: str, abs_user_id: str) -> None:
    async with app.state.session_factory() as session:
        await session.execute(
            update(User).where(User.login == login).values(abs_user_id=abs_user_id)
        )
        await session.commit()


async def _own(client: httpx.AsyncClient, app: FastAPI, asin: str, *, missing: bool = False) -> str:
    """Put the book of ``asin`` into the library; the id of its item in Audiobookshelf."""
    response = await client.post("/api/v1/wishes", json={"edition_asin": asin})
    assert response.status_code == 201, response.text
    item = f"li-{asin}"
    async with app.state.session_factory() as session:
        found = await session.scalar(select(Edition).where(Edition.asin == asin))
        assert found is not None
        session.add(
            LibraryItem(
                book_id=found.book_id,
                edition_id=found.id,
                path=f"Bücher/{asin}",
                abs_item_id=item,
                is_missing=missing,
            )
        )
        await session.commit()
    return item


def _at(
    asin: str,
    progress: float,
    *,
    minutes_ago: int = 5,
    days_ago: int = 0,
    seconds: tuple[float, float] | None = None,
    hidden: bool = False,
) -> ListeningProgress:
    """Progress in the book of ``asin``; ``seconds`` is (position, length)."""
    when = datetime.now(UTC) - timedelta(days=days_ago, minutes=minutes_ago)
    finished = progress >= 1
    return ListeningProgress(
        library_item_id=f"li-{asin}",
        progress=progress,
        is_finished=finished,
        last_update=when,
        current_seconds=seconds[0] if seconds else None,
        duration_seconds=seconds[1] if seconds else None,
        hidden=hidden,
        finished_at=when if finished else None,
    )


async def _items(browser: httpx.AsyncClient, app: FastAPI, **params: str) -> list[dict]:  # type: ignore[type-arg]
    """The row, read fresh from Audiobookshelf."""
    app.state.listening = ListeningHistory()
    response = await browser.get(f"/api/v1/discover/rows/{ROW}", params=params)
    assert response.status_code == 200, response.text
    items: list[dict] = response.json()["items"]  # type: ignore[type-arg]
    return items


async def _keys(browser: httpx.AsyncClient) -> list[str]:
    return [row["key"] for row in (await browser.get("/api/v1/discover/rows")).json()]


@pytest.mark.usefixtures("metadata")
async def test_row_only_for_people_linked_with_audiobookshelf(
    app: FastAPI, client: httpx.AsyncClient, login: Login, audiobookshelf: FakeLibraryTarget
) -> None:
    audiobookshelf.progress["abs-anna"] = []
    async with login("anna") as anna:
        assert ROW not in await _keys(anna)
        assert await _items(anna, app) == []
        assert audiobookshelf.progress_calls == []

        await _link(app, "anna", "abs-anna")

        # First by default: it is the most personal row.
        assert (await _keys(anna))[0] == ROW
        assert await _items(anna, app) == []

    # The API key has no account anywhere.
    assert ROW not in await _keys(client)
    assert await _items(client, app) == []


@pytest.mark.usefixtures("metadata")
async def test_books_in_progress_with_the_next_volume(
    app: FastAPI, client: httpx.AsyncClient, login: Login, audiobookshelf: FakeLibraryTarget
) -> None:
    for asin in (RAD_1, EYE, STANDALONE):
        await _own(client, app, asin)
    audiobookshelf.progress["abs-anna"] = [
        _at(RAD_1, 0.4, minutes_ago=5, seconds=(21_600.0, 54_000.0)),
        _at(STANDALONE, 1.0, minutes_ago=30),  # finished, and nothing follows
        _at(EYE, 0.1, minutes_ago=60),
        ListeningProgress(library_item_id="li-not-in-audioarr", progress=0.5),
        _at(RAD_3, 0.0, minutes_ago=1),  # opened, never played
    ]

    async with login("anna") as anna:
        await _link(app, "anna", "abs-anna")
        # The page shows German books; someone's own listening comes in every language.
        items = await _items(anna, app, language="de")

        assert [item["asin"] for item in items] == [RAD_1, EYE]
        first, english = items
        assert first["owned"] is True
        assert first["library_url"] == f"http://abs:13378/audiobookshelf/item/li-{RAD_1}"
        assert first["listening"]["progress"] == 0.4
        assert first["listening"]["finished"] is False
        assert first["listening"]["seconds_left"] == 32_400
        assert first["listening"]["at"] is not None
        following = first["next_volume"]
        assert following["asin"] == RAD_2
        assert following["series"][0]["position"] == "2"
        assert (following["owned"], following["wish"]) == (False, None)
        # Audiobookshelf sent no length: the runtime of the edition stands in (900 minutes).
        assert english["listening"]["seconds_left"] == 48_600
        # The fake knows no English series, so nothing follows.
        assert english["next_volume"] is None

        # Requested from the card: the next volume shows where its request stands.
        response = await anna.post("/api/v1/wishes", json={"edition_asin": RAD_2})
        assert response.status_code == 201, response.text
        following = (await _items(anna, app))[0]["next_volume"]
        assert following["wish"]["id"] == response.json()["id"]
        assert following["progress"] is not None


@pytest.mark.usefixtures("metadata")
async def test_finished_volume_brings_up_the_next_one(
    app: FastAPI, client: httpx.AsyncClient, login: Login, audiobookshelf: FakeLibraryTarget
) -> None:
    await _own(client, app, RAD_1)
    await _own(client, app, RAD_2)
    async with login("anna") as anna:
        await _link(app, "anna", "abs-anna")

        audiobookshelf.progress["abs-anna"] = [_at(RAD_1, 1.0, days_ago=2)]
        (item,) = await _items(anna, app)
        assert item["asin"] == RAD_1
        assert item["listening"] == {
            "progress": 1.0,
            "finished": True,
            "seconds_left": None,
            "at": item["listening"]["at"],
        }
        # The next volume is in the library already: open it instead of requesting it.
        assert item["next_volume"]["asin"] == RAD_2
        assert item["next_volume"]["owned"] is True
        assert (
            item["next_volume"]["library_url"] == f"http://abs:13378/audiobookshelf/item/li-{RAD_2}"
        )

        # Started the next one: the row moves on, the finished volume is done with.
        audiobookshelf.progress["abs-anna"] = [
            _at(RAD_2, 0.05, minutes_ago=1),
            _at(RAD_1, 1.0, days_ago=2),
        ]
        (item,) = await _items(anna, app)
        assert (item["asin"], item["next_volume"]["asin"]) == (RAD_2, RAD_3)

        # Long finished: nobody is waiting for the next volume any more.
        audiobookshelf.progress["abs-anna"] = [_at(RAD_1, 1.0, days_ago=200)]
        assert await _items(anna, app) == []


@pytest.mark.usefixtures("metadata")
async def test_what_is_left_out(
    app: FastAPI, client: httpx.AsyncClient, login: Login, audiobookshelf: FakeLibraryTarget
) -> None:
    await _own(client, app, RAD_1)
    await _own(client, app, RAD_3)
    await _own(client, app, STANDALONE, missing=True)
    async with login("anna") as anna:
        await _link(app, "anna", "abs-anna")

        # Taken off "Continue Listening" in Audiobookshelf; the files of the other one are gone.
        audiobookshelf.progress["abs-anna"] = [
            _at(RAD_1, 0.4, hidden=True),
            _at(STANDALONE, 0.2),
        ]
        assert await _items(anna, app) == []

        # Further in the series already: volume 1 comes without a next volume, and the last
        # volume has none.
        audiobookshelf.progress["abs-anna"] = [_at(RAD_1, 0.4), _at(RAD_3, 0.1, minutes_ago=9)]
        items = await _items(anna, app)
        assert [(item["asin"], item["next_volume"]) for item in items] == [
            (RAD_1, None),
            (RAD_3, None),
        ]

        # Audiobookshelf does not answer: the row is empty, not broken.
        audiobookshelf.unreachable = True
        assert await _items(anna, app) == []

    async with login("bert") as bert:
        # Someone else's listening is theirs alone.
        await _link(app, "bert", "abs-bert")
        audiobookshelf.unreachable = False
        audiobookshelf.progress["abs-bert"] = []
        assert await _items(bert, app) == []


async def test_series_the_provider_cannot_load_only_loses_its_next_volume(
    app: FastAPI,
    client: httpx.AsyncClient,
    login: Login,
    metadata: FakeMetadata,
    audiobookshelf: FakeLibraryTarget,
) -> None:
    from audioarr.api.deps import get_metadata
    from audioarr.core.types import Language
    from audioarr.integrations.base import IntegrationError
    from audioarr.integrations.metadata.base import SeriesMetadata

    await _own(client, app, RAD_1)

    class SeriesDown(FakeMetadata):
        async def get_series(
            self, provider_id: str, *, language: Language | None = None
        ) -> SeriesMetadata | None:
            raise IntegrationError("Audible antwortet nicht")

    down = SeriesDown(editions=list(metadata.editions.values()))
    app.dependency_overrides[get_metadata] = lambda: down
    audiobookshelf.progress["abs-anna"] = [_at(RAD_1, 0.4)]

    async with login("anna") as anna:
        await _link(app, "anna", "abs-anna")
        (item,) = await _items(anna, app)

    assert (item["asin"], item["next_volume"]) == (RAD_1, None)
    assert item["listening"]["progress"] == 0.4
