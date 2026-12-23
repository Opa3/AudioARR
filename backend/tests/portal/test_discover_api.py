"""Discover page over HTTP: rows of covers, narrators, favourite narrators (UP-17)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from audioarr.api.deps import get_metadata
from audioarr.core.discover import other_language
from audioarr.core.types import EditionKind, Language
from audioarr.db.models import Book, Edition, LibraryItem, User
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import EditionMetadata
from tests.fakes import (
    RAD_1,
    RAD_2,
    RAD_2_ABRIDGED,
    RAD_3,
    RAD_BOX,
    FakeAdapters,
    FakeAiClient,
    FakeLibraryTarget,
    FakeMetadata,
    answer,
    edition,
    rad_der_zeit_series,
)

from .conftest import Login

TODAY = date.today()


def _dated(meta: EditionMetadata, days: int) -> EditionMetadata:
    return meta.model_copy(update={"release_date": TODAY + timedelta(days=days)})


NEW = _dated(edition("B0NEW00001", "Neu erschienen", narrators=("David Nathan",)), -10)
OLD = _dated(edition("B0OLD00001", "Ein Klassiker", narrators=("Anna Thalbach",)), -800)
SOON = _dated(edition("B0SOON0001", "Bald da", narrators=("David Nathan",)), 30)
ENGLISH = _dated(edition("B0ENG00001", "Brand new", language=Language.EN), -5)
NATHAN_OLD = _dated(edition("B0NATOLD01", "Lange her", narrators=("David Nathan",)), -900)


@pytest.fixture
def metadata(app: FastAPI) -> FakeMetadata:
    """Best sellers in this order: NEW, OLD, SOON, then the series."""
    fake = FakeMetadata(
        editions=[
            NEW,
            OLD,
            SOON,
            ENGLISH,
            NATHAN_OLD,
            _dated(RAD_1, -3000),
            _dated(RAD_2, -20),
            _dated(RAD_3, 60),
            RAD_BOX,
        ],
        series=[
            rad_der_zeit_series(
                _dated(RAD_1, -3000), _dated(RAD_2, -20), _dated(RAD_3, 60), RAD_BOX
            )
        ],
    )
    app.dependency_overrides[get_metadata] = lambda: fake
    return fake


def _asins(body: dict[str, object]) -> list[str]:
    items = body["items"]
    assert isinstance(items, list)
    return [item["asin"] for item in items]


async def _row(client: httpx.AsyncClient, key: str, **params: str) -> dict[str, object]:
    response = await client.get(f"/api/v1/discover/rows/{key}", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


async def _own(app: FastAPI, asin: str, *, path: str, abs_item_id: str | None = None) -> None:
    """Put the book of ``asin`` into the library, as an inventory run would."""
    async with app.state.session_factory() as session:
        found = await session.scalar(select(Edition).where(Edition.asin == asin))
        assert found is not None
        session.add(
            LibraryItem(
                book_id=found.book_id, edition_id=found.id, path=path, abs_item_id=abs_item_id
            )
        )
        await session.commit()


@pytest.mark.usefixtures("metadata")
async def test_rows_in_the_order_of_the_settings(client: httpx.AsyncClient) -> None:
    keys = [row["key"] for row in (await client.get("/api/v1/discover/rows")).json()]

    # No favourite narrators (and the API key cannot have any): that row is left out.
    assert keys == [
        "new_releases",
        "popular",
        "new_in_series",
        "recent_requests",
        "recently_added",
        "upcoming",
    ]

    response = await client.patch(
        "/api/v1/settings/discover", json={"rows": ["upcoming", "popular", "upcoming"]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["rows"] == ["upcoming", "popular"]
    keys = [row["key"] for row in (await client.get("/api/v1/discover/rows")).json()]
    assert keys == ["upcoming", "popular"]


@pytest.mark.usefixtures("metadata")
async def test_best_seller_rows(client: httpx.AsyncClient) -> None:
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": NEW.provider_id})).json()

    new = await _row(client, "new_releases", language="de")
    popular = await _row(client, "popular", language="de")
    upcoming = await _row(client, "upcoming", language="de")

    assert new["language"] == "de"
    assert _asins(new) == ["B0NEW00001", "B0RAD00002"]
    first: dict[str, Any] = new["items"][0]  # type: ignore[index]
    assert first["wish"] == {"id": wish["id"], "status": "pending", "mine": True, "asks_you": False}
    # Where the request stands, as on "my requests" (AP-190); nothing for the others.
    assert new["items"][0]["progress"]["stage"] == "searching"  # type: ignore[index]
    assert new["items"][1]["progress"] is None  # type: ignore[index]
    assert _asins(popular)[:3] == ["B0NEW00001", "B0OLD00001", "B0NATOLD01"]
    assert "B0SOON0001" not in _asins(popular)
    assert _asins(upcoming) == ["B0SOON0001", "B0RAD00003"]
    assert _asins(await _row(client, "new_releases", language="en")) == ["B0ENG00001"]


async def test_language_defaults_to_the_users_own(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("anna") as anna:
        users = (await client.get("/api/v1/users")).json()
        anna_id = next(user["id"] for user in users if user["login"] == "anna")
        await client.patch(f"/api/v1/users/{anna_id}", json={"default_language": "en"})

        body = await _row(anna, "new_releases")

    assert body["language"] == "en"
    assert _asins(body) == ["B0ENG00001"]


async def test_hidden_rows_are_only_for_admins(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    await client.patch("/api/v1/settings/discover", json={"rows": ["popular"]})

    async with login("anna") as anna:
        assert (await anna.get("/api/v1/discover/rows/upcoming")).status_code == 404
    assert (await client.get("/api/v1/discover/rows/upcoming")).status_code == 200


async def test_rows_from_the_library(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    # The series is in the catalog, volume 1 in the library.
    await client.post("/api/v1/wishes", json={"series_asin": "B0WOTDE000"})
    async with app.state.session_factory() as session:
        for asin, days in (("B0RAD00002", -20), ("B0RAD00003", 60), ("B0RADBOX13", -1)):
            found = await session.scalar(select(Edition).where(Edition.asin == asin))
            assert found is not None
            await session.execute(
                update(Book)
                .where(Book.id == found.book_id)
                .values(release_date=TODAY + timedelta(days=days))
            )
        await session.commit()
    await _own(app, "B0RAD00001", path="Robert Jordan/Das Rad der Zeit/01")

    in_series = await _row(client, "new_in_series")
    added = await _row(client, "recently_added")

    # A volume that is only planned has no day and no cover yet: no news.
    async with app.state.session_factory() as session:
        found = await session.scalar(select(Edition).where(Edition.asin == "B0RAD00003"))
        assert found is not None
        await session.execute(
            update(Book).where(Book.id == found.book_id).values(release_date=date(2200, 1, 1))
        )
        await session.commit()
    assert _asins(await _row(client, "new_in_series")) == ["B0RAD00002"]

    # Newest first, the omnibus is no volume of its own, owned volumes are left out.
    assert _asins(in_series) == ["B0RAD00003", "B0RAD00002"]
    assert in_series["items"][1]["wish"]["status"] == "pending"  # type: ignore[index]
    assert _asins(added) == ["B0RAD00001"]
    assert added["items"][0]["owned"] is True  # type: ignore[index]
    assert added["items"][0]["series"] == [  # type: ignore[index]
        {"name": "Das Rad der Zeit", "position": "1", "asin": "B0WOTDE000"}
    ]


async def test_recent_requests_show_users_their_own(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    await client.post("/api/v1/wishes", json={"edition_asin": OLD.provider_id})
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": NEW.provider_id})
        own = await _row(anna, "recent_requests")

    assert _asins(own) == ["B0NEW00001"]
    assert _asins(await _row(client, "recent_requests")) == ["B0NEW00001", "B0OLD00001"]


async def test_narrator_page_and_favourites(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("anna") as anna:
        page = (
            await anna.get("/api/v1/discover/narrator", params={"name": " David  Nathan "})
        ).json()
        assert page["name"] == "David Nathan"
        assert page["favorite"] is False
        assert [book["asin"] for book in page["books"]] == [
            "B0SOON0001",
            "B0NEW00001",
            "B0NATOLD01",
        ]
        assert "favorite_narrators" not in [
            row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()
        ]

        response = await anna.post(
            "/api/v1/discover/favorite-narrators", json={"name": "David Nathan"}
        )
        assert response.status_code == 201, response.text
        assert response.json() == ["David Nathan"]
        await anna.post("/api/v1/discover/favorite-narrators", json={"name": "David Nathan"})
        assert (await anna.get("/api/v1/discover/favorite-narrators")).json() == ["David Nathan"]

        page = (await anna.get("/api/v1/discover/narrator", params={"name": "David Nathan"})).json()
        assert page["favorite"] is True
        keys = [row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()]
        assert "favorite_narrators" in keys
        # New and announced books only, newest first.
        assert _asins(await _row(anna, "favorite_narrators")) == ["B0SOON0001", "B0NEW00001"]

        deleted = await anna.delete(
            "/api/v1/discover/favorite-narrators", params={"name": "David Nathan"}
        )
        assert deleted.status_code == 204
        assert (await anna.get("/api/v1/discover/favorite-narrators")).json() == []

    async with login("bert") as bert:
        # Favourites are per user.
        assert (await bert.get("/api/v1/discover/favorite-narrators")).json() == []


TASTE_ROWS = {"continue_series", "because_requested", "more_by_author", "more_with_narrator"}


async def test_rows_that_follow_own_requests(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("anna") as anna:
        keys = {row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()}
        assert not keys & TASTE_ROWS
        assert (await _row(anna, "more_by_author"))["items"] == []

        await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00001"})
        keys = {row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()}
        assert keys >= TASTE_ROWS

        series = await _row(anna, "continue_series", language="de")
        author = await _row(anna, "more_by_author", language="de")
        narrator = await _row(anna, "more_with_narrator", language="de")
        similar = await _row(anna, "because_requested", language="de")

        # The volume after the one requested; the omnibus 1-3 is no next volume.
        assert _asins(series) == ["B0RAD00002"]
        assert series["subject"] is None
        assert author["subject"] == "Robert Jordan"
        assert _asins(author)[:3] == ["B0RAD00003", "B0SOON0001", "B0NEW00001"]
        assert narrator["subject"] == "Helmut Krauss"
        assert _asins(narrator) == ["B0RAD00003", "B0RAD00002", "B0RADBOX13"]
        assert similar["subject"] == "Drohende Schatten"
        for row in (author, narrator, similar):
            assert "B0RAD00001" not in _asins(row)

        # On a tie the newest request decides; requested books never come back.
        await anna.post("/api/v1/wishes", json={"edition_asin": NEW.provider_id})
        await anna.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})
        narrator = await _row(anna, "more_with_narrator", language="de")
        series = await _row(anna, "continue_series", language="de")
        similar = await _row(anna, "because_requested", language="de")

        assert narrator["subject"] == "Helmut Krauss"
        assert _asins(narrator) == ["B0RAD00003", "B0RADBOX13"]
        assert _asins(series) == ["B0RAD00003"]
        assert similar["subject"] == "Die Jagd beginnt"
        assert {"B0RAD00001", "B0RAD00002", "B0NEW00001"}.isdisjoint(_asins(similar))
        # Only the language asked for.
        assert (await _row(anna, "more_by_author", language="en"))["items"] == []

    async with login("bert") as bert:
        # The taste is per user.
        keys = {row["key"] for row in (await bert.get("/api/v1/discover/rows")).json()}
        assert not keys & TASTE_ROWS
        assert (await _row(bert, "continue_series", language="de"))["items"] == []


async def test_taste_leaves_out_cancelled_requests_and_people_who_are_none(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    drama = edition(
        "B0DRAMA001",
        "Hörspiel",
        authors=("Anna Autorin",),
        narrators=("Ensemble", "Stefan Kaminski"),
        kind=EditionKind.AUDIO_DRAMA,
    )
    metadata.editions[drama.provider_id] = drama
    async with login("anna") as anna:
        await anna.post("/api/v1/wishes", json={"edition_asin": drama.provider_id})
        wish = (await anna.post("/api/v1/wishes", json={"edition_asin": OLD.provider_id})).json()
        response = await anna.delete(f"/api/v1/wishes/{wish['id']}")
        assert response.status_code == 200, response.text

        author = await _row(anna, "more_by_author", language="de")
        narrator = await _row(anna, "more_with_narrator", language="de")

    # The cancelled request for a Robert Jordan book counts for nothing.
    assert author["subject"] == "Anna Autorin"
    # "Ensemble" names no person.
    assert narrator["subject"] == "Stefan Kaminski"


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


def _heard(item: str, progress: float, minutes_ago: int) -> ListeningProgress:
    return ListeningProgress(
        library_item_id=item,
        progress=progress,
        is_finished=progress >= 1,
        last_update=datetime.now(UTC) - timedelta(minutes=minutes_ago),
    )


async def test_rows_follow_what_was_heard_in_audiobookshelf(
    app: FastAPI,
    client: httpx.AsyncClient,
    login: Login,
    metadata: FakeMetadata,
    audiobookshelf: FakeLibraryTarget,
) -> None:
    # Both books are in the library (requested by the admin, which is no taste of Anna's).
    for asin, item in (("B0RAD00001", "li-rad-1"), (NEW.provider_id, "li-new")):
        await client.post("/api/v1/wishes", json={"edition_asin": asin})
        await _own(app, asin, path=f"Bücher/{asin}", abs_item_id=item)
    audiobookshelf.progress["abs-anna"] = [
        _heard("li-new", 0.02, 5),  # only a peek
        _heard("li-rad-1", 0.3, 60),
        _heard("li-not-in-audioarr", 1.0, 120),
    ]

    async with login("anna") as anna:
        keys = {row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()}
        assert not keys & TASTE_ROWS
        await _link(app, "anna", "abs-anna")
        keys = {row["key"] for row in (await anna.get("/api/v1/discover/rows")).json()}
        assert keys >= TASTE_ROWS

        series = await _row(anna, "continue_series", language="de")
        author = await _row(anna, "more_by_author", language="de")
        narrator = await _row(anna, "more_with_narrator", language="de")
        similar = await _row(anna, "because_requested", language="de")

    # Volume 1 was heard: on to volume 2. The peek at David Nathan's book counts for nothing.
    assert _asins(series) == ["B0RAD00002"]
    assert author["subject"] == "Robert Jordan"
    assert narrator["subject"] == "Helmut Krauss"
    for row in (author, narrator):
        assert "B0RAD00001" not in _asins(row)
    # Nothing requested, so nothing similar to a request.
    assert similar["items"] == []
    assert similar["subject"] is None
    # One read of the history for all four rows.
    assert audiobookshelf.progress_calls == ["abs-anna"]


async def test_rows_without_audiobookshelf_follow_the_requests(
    app: FastAPI,
    login: Login,
    metadata: FakeMetadata,
    audiobookshelf: FakeLibraryTarget,
) -> None:
    audiobookshelf.unreachable = True
    async with login("anna") as anna:
        await _link(app, "anna", "abs-anna")
        await anna.post("/api/v1/wishes", json={"edition_asin": NEW.provider_id})

        narrator = await _row(anna, "more_with_narrator", language="de")
        series = await _row(anna, "continue_series", language="de")

        assert narrator["subject"] == "David Nathan"
        assert series["items"] == []
        # Audiobookshelf failed once and is not asked again on every row.
        assert audiobookshelf.progress_calls == ["abs-anna"]


async def test_api_key_has_no_taste(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00001"})

    keys = {row["key"] for row in (await client.get("/api/v1/discover/rows")).json()}
    assert not keys & TASTE_ROWS
    assert (await _row(client, "continue_series"))["items"] == []


async def test_api_key_has_no_favourites(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    response = await client.post(
        "/api/v1/discover/favorite-narrators", json={"name": "David Nathan"}
    )

    assert response.status_code == 409
    assert (await client.get("/api/v1/discover/favorite-narrators")).json() == []
    assert (await _row(client, "favorite_narrators"))["items"] == []


async def test_provider_failure_is_a_bad_gateway(app: FastAPI, client: httpx.AsyncClient) -> None:
    from tests.fakes import DownMetadata

    app.dependency_overrides[get_metadata] = lambda: DownMetadata()

    response = await client.get("/api/v1/discover/rows/popular")

    assert response.status_code == 502
    # Rows from the database still work.
    assert (await client.get("/api/v1/discover/rows/recently_added")).status_code == 200


# --- detail pages -------------------------------------------------------------------------

HOERSPIEL = edition(
    "B0RAD0002H",
    "Die Jagd beginnt (Hörspiel)",
    series=(("Das Rad der Zeit", "2", "B0WOTDE000"),),
    kind=EditionKind.AUDIO_DRAMA,
    narrators=("Ensemble",),
)


async def test_book_page_lists_editions_and_similar_titles(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    for extra in (RAD_2_ABRIDGED, HOERSPIEL):
        metadata.editions[extra.provider_id] = extra
    await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD00002"})

    response = await client.get("/api/v1/discover/books/B0RAD00002")

    assert response.status_code == 200, response.text
    page = response.json()
    assert page["book"]["asin"] == "B0RAD00002"
    assert page["book"]["wish"]["status"] == "pending"
    # This one first, then the audio drama, the abridged one last.
    assert [hit["asin"] for hit in page["editions"]] == ["B0RAD00002", "B0RAD0002H", "B0RAD0002K"]
    # Same book, so the other editions show the wish too.
    assert all(hit["wish"] is not None for hit in page["editions"])
    assert all(hit["progress"]["stage"] == "searching" for hit in page["editions"])
    similar = [hit["asin"] for hit in page["similar"]]
    assert "B0RAD00001" in similar
    assert not set(similar) & {"B0RAD00002", "B0RAD0002H", "B0RAD0002K"}
    assert (await client.get("/api/v1/discover/books/B0UNKNOWN0")).status_code == 404


async def test_author_page_groups_by_series(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    metadata.editions["B0STAND002"] = _dated(edition("B0STAND002", "Ein Einzelband"), -1)

    page = (await client.get("/api/v1/discover/author", params={"name": "robert jordan"})).json()

    assert page["name"] == "robert jordan"
    (series,) = page["series"]
    assert series["name"] == "Das Rad der Zeit"
    assert [book["asin"] for book in series["books"]] == [
        "B0RAD00001",
        "B0RADBOX13",
        "B0RAD00002",
        "B0RAD00003",
    ]
    assert "B0STAND002" in [book["asin"] for book in page["standalone"]]
    assert page["complete"] is True


async def test_author_page_shows_each_book_once_with_its_state(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    """Audible lists the abridged volume 2 as well. The page shows the volume once, and since
    the library holds it, as owned, although AudioARR knows it under the other ASIN."""
    metadata.editions["B0RAD0002K"] = RAD_2_ABRIDGED
    wish = (await client.post("/api/v1/wishes", json={"edition_asin": "B0RAD0002K"})).json()
    await client.delete(f"/api/v1/wishes/{wish['id']}")
    await _own(app, "B0RAD0002K", path="Rad/02")

    page = (await client.get("/api/v1/discover/author", params={"name": "Robert Jordan"})).json()

    (series,) = page["series"]
    books = {book["asin"]: book for book in series["books"]}
    assert list(books) == ["B0RAD00001", "B0RADBOX13", "B0RAD00002", "B0RAD00003"]
    assert books["B0RAD00002"]["owned"] is True
    assert books["B0RAD00001"]["owned"] is False


async def test_people_search(client: httpx.AsyncClient, metadata: FakeMetadata) -> None:
    narrators = (
        await client.get("/api/v1/discover/people", params={"q": "nathan", "kind": "narrator"})
    ).json()
    authors = (await client.get("/api/v1/discover/people", params={"q": "Jordan"})).json()

    assert narrators[0]["name"] == "David Nathan"
    assert narrators[0]["books"] == 3
    assert narrators[0]["complete"] is False
    assert authors[0]["name"] == "Robert Jordan"
    # Every book of the author in German, as the author page lists them.
    assert authors[0]["books"] == 8
    assert authors[0]["complete"] is True


async def test_series_wish_leaves_out_deselected_volumes(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    response = await client.post(
        "/api/v1/wishes", json={"series_asin": "B0WOTDE000", "skip_asins": ["B0RAD00002"]}
    )

    assert response.status_code == 201, response.text
    titles = [volume["book"]["title"] for volume in response.json()["volumes"]]
    assert titles == ["Drohende Schatten", "Die Hoffnung des Drachen"]


async def test_series_wish_with_nothing_selected_is_refused(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    everything = ["B0RAD00001", "B0RAD00002", "B0RAD00003"]
    response = await client.post(
        "/api/v1/wishes", json={"series_asin": "B0WOTDE000", "skip_asins": everything}
    )

    assert response.status_code == 422
    assert "Kein fehlender Band" in response.text
    assert (await client.get("/api/v1/wishes")).json() == []
    bad = await client.post(
        "/api/v1/wishes", json={"edition_asin": "B0RAD00001", "skip_asins": ["B0RAD00002"]}
    )
    assert bad.status_code == 422


WIND_DE = edition(
    "B0WINDDE01",
    "Der Name des Windes",
    authors=("Patrick Rothfuss",),
    narrators=("Stefan Kaminski",),
)
WIND_EN = edition(
    "B0WINDEN01",
    "The Name of the Wind",
    authors=("Patrick Rothfuss",),
    language=Language.EN,
    narrators=("Nick Podehl",),
)
WIND_EN_SHORT = edition(
    "B0WINDEN02",
    "The Name of the Wind",
    authors=("Patrick Rothfuss",),
    language=Language.EN,
    narrators=("Rupert Degas",),
    abridged=True,
    runtime_minutes=400,
)
DUNE_DE = edition("B0DUNEDE01", "Dune", authors=("Frank Herbert",), narrators=("Simon Jäger",))
DUNE_EN = edition(
    "B0DUNEEN01",
    "Dune",
    authors=("Frank Herbert",),
    language=Language.EN,
    narrators=("Scott Brick",),
)


async def test_the_other_language_of_a_book_with_the_same_title(
    client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    for extra in (DUNE_DE, DUNE_EN):
        metadata.editions[extra.provider_id] = extra

    response = await client.get("/api/v1/discover/books/B0DUNEDE01/other-language")

    assert response.status_code == 200, response.text
    found = response.json()
    assert (found["language"], found["sure"]) == ("en", True)
    assert found["book"]["asin"] == "B0DUNEEN01"
    assert found["book"]["narrators"] == ["Scott Brick"]
    assert [hit["asin"] for hit in found["editions"]] == ["B0DUNEEN01"]
    back = (await client.get("/api/v1/discover/books/B0DUNEEN01/other-language")).json()
    assert (back["language"], back["book"]["asin"]) == ("de", "B0DUNEDE01")


async def test_the_other_language_is_named_by_the_model_and_kept(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    for extra in (WIND_DE, WIND_EN, WIND_EN_SHORT):
        metadata.editions[extra.provider_id] = extra
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    fake = FakeAiClient.json(
        {
            "found": True,
            "title": "The Name of the Wind",
            "author": "Patrick Rothfuss",
            "same_volume": True,
            "confidence": "high",
            "reason": "Das Original der deutschen Übersetzung.",
        }
    )
    app.state.ai.client_factory = lambda _settings: fake

    first = (await client.get("/api/v1/discover/books/B0WINDDE01/other-language")).json()
    second = (await client.get("/api/v1/discover/books/B0WINDDE01/other-language")).json()

    # Not by title and author alone: the person asking looks at the book first.
    assert (first["sure"], first["book"]["title"]) == (False, "The Name of the Wind")
    # Its productions come along: narrator and version are chosen among them.
    assert [hit["asin"] for hit in first["editions"]] == ["B0WINDEN01", "B0WINDEN02"]
    assert second == first
    assert len(fake.asked) == 1


async def test_one_person_asks_the_model_about_so_many_books_a_day(
    app: FastAPI,
    client: httpx.AsyncClient,
    metadata: FakeMetadata,
    login: Login,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(other_language, "MODEL_LOOKUPS_PER_DAY", 2)
    books = [
        edition(f"B0MANY000{n}", f"Ein Buch Nummer {n}", authors=("Patrick Rothfuss",))
        for n in range(4)
    ]
    for book in books:
        metadata.editions[book.provider_id] = book
    await app.state.settings_store.update(
        "ai", {"provider": "anthropic", "anthropic_api_key": "sk-ant-test-key-123456"}
    )
    unknown = answer(
        {"found": False, "same_volume": False, "confidence": "low", "reason": "Unbekannt."}
    )
    fake = FakeAiClient(unknown, unknown, unknown)
    app.state.ai.client_factory = lambda _settings: fake

    async with login("anna") as anna:
        for book in books[:3]:
            response = await anna.get(f"/api/v1/discover/books/{book.asin}/other-language")
            assert response.status_code == 200
    assert len(fake.asked) == 2
    # Not kept: an admin asking about the third book still gets the model's word.
    await client.get(f"/api/v1/discover/books/{books[2].asin}/other-language")
    assert len(fake.asked) == 3


async def test_no_other_language_without_a_counterpart(
    client: httpx.AsyncClient, metadata: FakeMetadata, login: Login
) -> None:
    metadata.editions[WIND_DE.provider_id] = WIND_DE

    # No language model set up, and no English book with this title.
    found = (await client.get("/api/v1/discover/books/B0WINDDE01/other-language")).json()

    assert found == {"language": "en", "book": None, "editions": [], "sure": False}
    assert (await client.get("/api/v1/discover/books/B0UNKNOWN0/other-language")).status_code == 404
    async with login("anna") as anna:
        allowed = await anna.get("/api/v1/discover/books/B0WINDDE01/other-language")
        assert allowed.status_code == 200


async def test_the_book_page_says_what_a_wish_falls_back_to(
    app: FastAPI, client: httpx.AsyncClient, metadata: FakeMetadata
) -> None:
    metadata.editions[ENGLISH.provider_id] = ENGLISH
    before = (await client.get("/api/v1/discover/books/B0RAD00002")).json()
    await app.state.settings_store.update("general", {"fallback_language": "en"})

    german = (await client.get("/api/v1/discover/books/B0RAD00002")).json()
    english = (await client.get("/api/v1/discover/books/B0ENG00001")).json()

    assert before["fallback_language"] is None
    assert german["fallback_language"] == "en"
    # Only a book in the preferred language falls back.
    assert english["fallback_language"] is None


async def test_the_book_page_follows_the_own_fallback_language(
    client: httpx.AsyncClient, login: Login, metadata: FakeMetadata
) -> None:
    async with login("anna") as anna:
        changed = await anna.patch("/api/v1/users/me", json={"fallback_language": "en"})
        assert changed.status_code == 200

        own = (await anna.get("/api/v1/discover/books/B0RAD00002")).json()

    general = (await client.get("/api/v1/discover/books/B0RAD00002")).json()
    assert own["fallback_language"] == "en"
    assert general["fallback_language"] is None
