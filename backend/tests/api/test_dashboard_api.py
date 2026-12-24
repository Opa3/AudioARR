"""The shared overview: the feed of this app, the merge with Filmarr's, the page
(``docs/gesamtuebersicht.md``)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from audioarr.core.dashboard.feed import Feed, FeedItem, FeedSection
from audioarr.core.dashboard.merge import merge
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Author,
    Book,
    BookAuthor,
    Download,
    DownloadStage,
    LibraryItem,
    ProblemReport,
    ReportReason,
    ReportStatus,
    Series,
    ServiceState,
    Wish,
    WishStatus,
)

from ..fakes import FakeAdapters
from ..integrations.fake_filmarr import (
    FILMARR_KEY,
    FILMARR_PUBLIC_URL,
    FILMARR_URL,
    FakeFilmarr,
)

NOW = utcnow()


async def _book(app: FastAPI, title: str, *authors: str) -> int:
    async with app.state.session_factory() as session:
        book = Book(title=title, language="de")
        book.author_links = [
            BookAuthor(author=Author(name=name), position=index)
            for index, name in enumerate(authors)
        ]
        session.add(book)
        await session.commit()
        return book.id


async def _wish(app: FastAPI, book_id: int, status: WishStatus, **fields: Any) -> int:
    async with app.state.session_factory() as session:
        wish = Wish(book_id=book_id, language="de", status=status, **fields)
        session.add(wish)
        await session.commit()
        return wish.id


async def _feed(client: httpx.AsyncClient, **params: Any) -> dict[str, Any]:
    answer = await client.get("/api/v1/dashboard/feed", params=params)
    assert answer.status_code == 200, answer.text
    body: dict[str, Any] = answer.json()
    return body


# ----------------------------------------------------------------------------- stuck


async def test_the_feed_of_an_empty_installation_is_empty(client: httpx.AsyncClient) -> None:
    body = await _feed(client)

    assert body["app"] == "audioarr"
    assert body["version"]
    for name in ("stuck", "loading", "recent"):
        assert body[name] == {"total": 0, "items": []}


async def test_what_waits_for_a_person_comes_longest_waiting_first(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    approval, attention, failed, mute, reported, resolved = (
        await _book(app, "Eins", "Lena Autorin", "Max Zweiter", "Nina Dritte"),
        await _book(app, "Zwei", "Jonas Autor"),
        await _book(app, "Drei"),
        await _book(app, "Vier"),
        await _book(app, "Fünf", "Mira Autorin"),
        await _book(app, "Sechs"),
    )
    await _wish(
        app,
        approval,
        WishStatus.AWAITING_APPROVAL,
        requested_by="lena",
        created_at=NOW - timedelta(hours=3),
    )
    await _wish(
        app,
        attention,
        WishStatus.NEEDS_ATTENTION,
        status_message="qBittorrent meldet einen Fehler: Platte voll",
        updated_at=NOW - timedelta(days=2),
    )
    await _wish(app, failed, WishStatus.FAILED, updated_at=NOW - timedelta(hours=1))
    await _wish(app, mute, WishStatus.AWAITING_APPROVAL, created_at=NOW - timedelta(minutes=5))
    async with app.state.session_factory() as session:
        author = Author(name="Robert Jordan")
        session.add(author)
        await session.flush()
        stuck_series = Series(name="Das Rad der Zeit", language="de", author_id=author.id)
        session.add(stuck_series)
        await session.flush()
        # A volume counts with its series wish, not on its own.
        series_wish = Wish(
            series_id=stuck_series.id,
            language="de",
            status=WishStatus.NEEDS_ATTENTION,
            updated_at=NOW - timedelta(days=5),
        )
        session.add(series_wish)
        await session.flush()
        session.add(
            Wish(
                book_id=attention,
                language="de",
                status=WishStatus.NEEDS_ATTENTION,
                parent_id=series_wish.id,
            )
        )
        session.add_all(
            [
                ProblemReport(
                    book_id=reported,
                    title="Fünf",
                    reason=ReportReason.CHAPTERS,
                    reported_by="mira",
                    created_at=NOW - timedelta(hours=8),
                ),
                ProblemReport(
                    book_id=resolved,
                    title="Sechs",
                    reason=ReportReason.OTHER,
                    reported_by="lena",
                    status=ReportStatus.RESOLVED,
                ),
            ]
        )
        await session.commit()

    stuck = (await _feed(client, lang="de"))["stuck"]

    assert stuck["total"] == 6
    assert [
        (item["kind"], item["title"], item["subtitle"], item["media"]) for item in stuck["items"]
    ] == [
        ("attention", "Das Rad der Zeit", None, "book"),
        ("attention", "Zwei", "Jonas Autor", "book"),
        ("report", "Fünf", "Mira Autorin", "book"),
        ("approval", "Eins", "Lena Autorin, Max Zweiter u. a.", "book"),
        ("failed", "Drei", None, "book"),
        ("approval", "Vier", None, "book"),
    ]
    texts = [item["text"] for item in stuck["items"]]
    assert texts == [
        "Der Download oder Import braucht eine Entscheidung.",
        "qBittorrent meldet einen Fehler: Platte voll",
        "Gemeldet von mira: Kapitel fehlen oder stimmen nicht.",
        "lena wartet auf die Freigabe.",
        "Es hat nicht geklappt.",
        "Wartet auf die Freigabe.",
    ]
    paths = [item["path"] for item in stuck["items"]]
    assert paths[2].startswith("/reports/")
    assert all(path.startswith("/wishes/") for path in paths if not path.startswith("/reports/"))
    ids = [item["id"] for item in stuck["items"]]
    assert len(set(ids)) == len(ids)


async def test_a_service_that_is_away_is_stuck_too(app: FastAPI, client: httpx.AsyncClient) -> None:
    async with app.state.session_factory() as session:
        for name, reported, refused in (
            ("prowlarr", NOW, False),
            ("qbittorrent", NOW, True),
            ("sabnzbd", None, False),  # one failed check: no outage yet
        ):
            session.add(
                ServiceState(
                    name=name,
                    failing_since=NOW - timedelta(minutes=30 if refused else 40),
                    reported_at=reported,
                    refused=refused,
                    error="kaputt",
                    checked_at=NOW,
                )
            )
        await session.commit()

    stuck = (await _feed(client))["stuck"]

    assert stuck["total"] == 2
    assert [
        (item["id"], item["kind"], item["media"], item["title"], item["text"], item["path"])
        for item in stuck["items"]
    ] == [
        ("service:prowlarr", "service", None, "Prowlarr", "Ist nicht erreichbar.", "/system"),
        (
            "service:qbittorrent",
            "service",
            None,
            "qBittorrent",
            "Lässt AudioARR nicht herein.",
            "/settings/connections#qbittorrent-title",
        ),
    ]


async def test_the_sentences_follow_the_language_asked_for(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    book = await _book(app, "Eins")
    await _wish(app, book, WishStatus.AWAITING_APPROVAL, requested_by="lena")
    async with app.state.session_factory() as session:
        session.add(
            ProblemReport(
                book_id=book,
                title="Eins",
                reason=ReportReason.BROKEN_FILE,
                reported_by="jonas",
            )
        )
        await session.commit()

    english = [item["text"] for item in (await _feed(client, lang="en"))["stuck"]["items"]]
    german = [item["text"] for item in (await _feed(client))["stuck"]["items"]]

    assert sorted(english) == ["Reported by jonas: broken file.", "lena is waiting for approval."]
    assert sorted(german) == ["Gemeldet von jonas: Datei defekt.", "lena wartet auf die Freigabe."]


async def test_a_long_reason_is_cut(app: FastAPI, client: httpx.AsyncClient) -> None:
    book = await _book(app, "Eins")
    await _wish(app, book, WishStatus.FAILED, status_message="x" * 1000)

    [item] = (await _feed(client))["stuck"]["items"]

    assert len(item["text"]) == 300
    assert item["text"].endswith("…")


async def test_the_feed_shows_ten_and_counts_all(app: FastAPI, client: httpx.AsyncClient) -> None:
    for number in range(14):
        book = await _book(app, f"Buch {number:02}")
        await _wish(
            app,
            book,
            WishStatus.AWAITING_APPROVAL,
            requested_by="lena",
            created_at=NOW - timedelta(hours=number + 1),
        )

    stuck = (await _feed(client))["stuck"]

    assert stuck["total"] == 14
    assert len(stuck["items"]) == 10
    assert stuck["items"][0]["title"] == "Buch 13"


# --------------------------------------------------------------------------- loading


async def test_what_loads_comes_furthest_first_with_the_share_that_is_known(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    searching, downloading, slow, importing, converting, done = [
        await _book(app, title)
        for title in ("Sucht", "Lädt weit", "Lädt langsam", "Importiert", "Wandelt um", "Fertig")
    ]
    ids = {
        "searching": await _wish(app, searching, WishStatus.SEARCHING),
        "downloading": await _wish(app, downloading, WishStatus.DOWNLOADING),
        "slow": await _wish(app, slow, WishStatus.DOWNLOADING),
        "importing": await _wish(app, importing, WishStatus.IMPORTING),
        "converting": await _wish(app, converting, WishStatus.CONVERTING),
    }
    await _wish(app, done, WishStatus.FULFILLED)
    await _wish(app, searching, WishStatus.NOT_FOUND)
    async with app.state.session_factory() as session:
        session.add_all(
            [
                Download(
                    wish_id=ids["downloading"],
                    name="a",
                    stage=DownloadStage.DOWNLOADING,
                    progress=0.8,
                    progress_changed_at=utcnow(),
                ),
                Download(
                    wish_id=ids["slow"],
                    name="b",
                    stage=DownloadStage.DOWNLOADING,
                    progress=0.25,
                    progress_changed_at=utcnow(),
                ),
            ]
        )
        await session.commit()

    loading = (await _feed(client))["loading"]

    assert loading["total"] == 5
    assert [(item["title"], item["kind"], item["progress"]) for item in loading["items"]] == [
        ("Wandelt um", "converting", 1.0),
        ("Importiert", "importing", 1.0),
        ("Lädt weit", "downloading", 0.8),
        ("Lädt langsam", "downloading", 0.25),
        ("Sucht", "searching", None),
    ]
    assert all(item["media"] == "book" for item in loading["items"])
    assert loading["items"][0]["path"] == f"/wishes/{ids['converting']}"


async def test_the_cut_of_what_loads_keeps_the_furthest(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    # Twelve that wait for a search have no number; the two downloads are further on and
    # must not be cut off, however the steps are ordered.
    for number in range(12):
        await _wish(app, await _book(app, f"Wartet {number}"), WishStatus.SEARCHING)
    far = await _wish(app, await _book(app, "Fast da"), WishStatus.DOWNLOADING)
    near = await _wish(app, await _book(app, "Gerade angefangen"), WishStatus.DOWNLOADING)
    async with app.state.session_factory() as session:
        session.add_all(
            [
                Download(
                    wish_id=far,
                    name="a",
                    stage=DownloadStage.DOWNLOADING,
                    progress=0.95,
                    progress_changed_at=utcnow(),
                ),
                Download(
                    wish_id=near,
                    name="b",
                    stage=DownloadStage.DOWNLOADING,
                    progress=0.02,
                    progress_changed_at=utcnow(),
                ),
            ]
        )
        await session.commit()

    loading = (await _feed(client))["loading"]

    assert loading["total"] == 14
    assert len(loading["items"]) == 10
    assert [item["title"] for item in loading["items"][:2]] == ["Fast da", "Gerade angefangen"]


async def test_a_download_shows_since_when_it_loads_not_its_last_percent(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    wish = await _wish(
        app,
        await _book(app, "Lädt lange"),
        WishStatus.DOWNLOADING,
        updated_at=NOW - timedelta(minutes=1),
    )
    async with app.state.session_factory() as session:
        session.add(
            Download(
                wish_id=wish,
                name="a",
                stage=DownloadStage.DOWNLOADING,
                progress=0.5,
                progress_changed_at=utcnow(),
                created_at=NOW - timedelta(hours=3),
            )
        )
        await session.commit()

    item = (await _feed(client))["loading"]["items"][0]

    started = datetime.fromisoformat(item["at"])
    assert NOW - started > timedelta(hours=2, minutes=59)


async def test_a_series_that_loads_shows_how_many_volumes_are_there(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    async with app.state.session_factory() as session:
        author = Author(name="Robert Jordan")
        session.add(author)
        await session.flush()
        series = Series(name="Das Rad der Zeit", language="de", author_id=author.id)
        books = [Book(title=f"Band {number}", language="de") for number in (1, 2, 3, 4)]
        session.add_all([series, *books])
        await session.flush()
        parent = Wish(series_id=series.id, language="de", status=WishStatus.DOWNLOADING)
        session.add(parent)
        await session.flush()
        statuses = [
            WishStatus.FULFILLED,
            WishStatus.FULFILLED,
            WishStatus.DOWNLOADING,
            WishStatus.PENDING,
        ]
        session.add_all(
            [
                Wish(book_id=book.id, language="de", status=status, parent_id=parent.id)
                for book, status in zip(books, statuses, strict=True)
            ]
        )
        await session.commit()

    [item] = (await _feed(client, lang="en"))["loading"]["items"]

    assert item["title"] == "Das Rad der Zeit"
    assert item["progress"] == 0.5
    assert item["text"] == "2 of 4 volumes are there."


# ---------------------------------------------------------------------------- recent


async def test_what_is_new_are_the_books_of_the_last_days(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    old, mid, new, newest, gone = [
        await _book(app, title, author)
        for title, author in (
            ("Alt", "A"),
            ("Mitte", "B"),
            ("Neu", "C"),
            ("Neuer: Ein Buch", "D"),
            ("Weg", "E"),
        )
    ]
    async with app.state.session_factory() as session:
        for book_id, days in ((old, 30), (mid, 5), (new, 2), (newest, 1)):
            session.add(
                LibraryItem(
                    book_id=book_id, path=f"Ordner {book_id}", created_at=NOW - timedelta(days=days)
                )
            )
        # The same book in a second folder, a folder that is gone, one without a book.
        session.add(
            LibraryItem(book_id=newest, path="Doppelt", created_at=NOW - timedelta(hours=3))
        )
        session.add(LibraryItem(book_id=gone, path="Weg", created_at=NOW, is_missing=True))
        session.add(LibraryItem(path="Unbekannt", created_at=NOW))
        await session.commit()

    week = (await _feed(client))["recent"]
    two_days = (await _feed(client, days=3))["recent"]
    everything = (await _feed(client, days=60))["recent"]

    assert week["total"] == 3
    assert [(item["title"], item["subtitle"], item["kind"]) for item in week["items"]] == [
        ("Neuer: Ein Buch", "D", "added"),
        ("Neu", "C", "added"),
        ("Mitte", "B", "added"),
    ]
    assert week["items"][0]["path"] == "/library?view=books&q=Neuer%3A+Ein+Buch"
    assert [item["title"] for item in two_days["items"]] == ["Neuer: Ein Buch", "Neu"]
    assert everything["total"] == 4


async def test_a_wrong_language_or_days_is_refused(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/dashboard/feed", params={"lang": "fr"})).status_code == 422
    assert (await client.get("/api/v1/dashboard/feed", params={"days": 0})).status_code == 422
    assert (await client.get("/api/v1/dashboard/feed", params={"days": 61})).status_code == 422


# ----------------------------------------------------------------------------- merge


def _item(item_id: str, at: Any, *, progress: float | None = None, path: str = "/x") -> FeedItem:
    return FeedItem(id=item_id, kind="k", title=item_id, at=at, progress=progress, path=path)


def _merge_feed(app: str, **sections: list[FeedItem]) -> Feed:
    def section(name: str) -> FeedSection:
        items = sections.get(name, [])
        return FeedSection(total=len(items), items=items)

    return Feed(
        app=app,
        version="1",
        stuck=section("stuck"),
        loading=section("loading"),
        recent=section("recent"),
    )


def test_merge_orders_each_column_and_marks_where_an_item_comes_from() -> None:
    own = _merge_feed(
        "audioarr",
        stuck=[_item("own-new", NOW - timedelta(hours=1))],
        loading=[_item("own-slow", NOW, progress=0.1), _item("own-none", NOW)],
        recent=[_item("own-old", NOW - timedelta(days=3), path="/library?q=A")],
    )
    other = _merge_feed(
        "filmarr",
        stuck=[_item("other-old", NOW - timedelta(days=2), path="/problems")],
        loading=[_item("other-far", NOW, progress=0.9)],
        recent=[_item("other-new", NOW - timedelta(hours=1), path="/titles/3")],
    )

    stuck, loading, recent = merge(own, other, other_url="https://f.test/")

    assert [item.id for item in stuck.items] == ["other-old", "own-new"]
    assert [item.id for item in loading.items] == ["other-far", "own-slow", "own-none"]
    assert [item.id for item in recent.items] == ["other-new", "own-old"]
    assert [(item.app, item.external, item.href) for item in stuck.items] == [
        ("filmarr", True, "https://f.test/problems"),
        ("audioarr", False, "/x"),
    ]


def test_merge_without_the_other_app_and_with_more_than_a_column_holds() -> None:
    own = _merge_feed(
        "audioarr", recent=[_item(f"t{n}", NOW - timedelta(hours=n)) for n in range(20)]
    )
    own.recent.total = 57

    _, _, recent = merge(own, None, other_url=None)

    assert recent.total == 57
    assert len(recent.items) == 12
    assert recent.items[0].id == "t0"
    assert all(not item.external for item in recent.items)


def test_a_path_of_the_feed_stays_inside_the_other_app() -> None:
    for path in ("/titles/1", "/library?view=books&q=Dune", "/"):
        assert _item("a", NOW, path=path).path == path

    for path in ("@evil.example/x", ".evil.example", "//evil.example", "titles/1", "/a\\b", ""):
        with pytest.raises(ValueError, match="one slash"):
            _item("a", NOW, path=path)


def test_the_feed_of_the_other_app_is_limited_not_trusted() -> None:
    long = _item("x" * 500, NOW)
    assert len(long.id) == 120

    cut = FeedItem(id="a", kind="k", title="t" * 900, text="s" * 900, at=NOW, path="/x")
    assert len(cut.title) == 300
    assert cut.text is not None and len(cut.text) == 600

    assert _item("a", NOW, progress=1.7).progress == 1.0
    assert _item("a", NOW, progress=-3).progress == 0.0

    # A time without a zone is UTC; one that no clock shows is a mistake of the sender.
    assert _item("a", datetime(2026, 12, 1, 12, 0)).at == datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    for at in (datetime(1, 1, 1), datetime(1969, 12, 31, tzinfo=UTC), datetime(2100, 1, 1)):
        with pytest.raises(ValueError, match="between 1970 and 2100"):
            _item("a", at)

    too_many = {"total": 101, "items": [_item(str(n), NOW).model_dump() for n in range(101)]}
    with pytest.raises(ValueError, match="at most 100"):
        FeedSection.model_validate(too_many)
    with pytest.raises(ValueError, match="greater than or equal to 0"):
        FeedSection.model_validate({"total": -1, "items": []})


def test_merge_shows_an_id_that_comes_twice_once() -> None:
    other = _merge_feed(
        "filmarr",
        stuck=[_item("same", NOW), _item("same", NOW - timedelta(days=1)), _item("b", NOW)],
    )

    stuck, _, _ = merge(
        _merge_feed("audioarr", stuck=[_item("same", NOW)]), other, other_url="https://f.test"
    )

    assert sorted((item.app, item.id) for item in stuck.items) == [
        ("audioarr", "same"),
        ("filmarr", "b"),
        ("filmarr", "same"),
    ]
    assert stuck.total == 4


# ----------------------------------------------------------------------------- the page


async def switch_on(app: FastAPI, **changes: Any) -> None:
    await app.state.settings_store.update("dashboard", {"enabled": True, **changes})


async def connect(app: FastAPI, filmarr: FakeFilmarr) -> None:
    adapters = FakeAdapters()
    adapters.fake_filmarr = filmarr
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "filmarr",
        {"url": FILMARR_URL, "api_key": FILMARR_KEY, "public_url": FILMARR_PUBLIC_URL},
    )


def filmarr_feed(**sections: list[dict[str, Any]]) -> dict[str, Any]:
    def section(name: str) -> dict[str, Any]:
        items = sections.get(name, [])
        return {"total": len(items), "items": items}

    return {
        "app": "filmarr",
        "version": "0.2.0",
        "stuck": section("stuck"),
        "loading": section("loading"),
        "recent": section("recent"),
    }


async def test_the_page_is_off_after_the_installation(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    assert app.state.settings_store.current.dashboard.enabled is False

    answer = await client.get("/api/v1/dashboard")
    feed = await client.get("/api/v1/dashboard/feed")

    assert answer.json()["enabled"] is False
    assert answer.json()["other"] is None
    assert answer.json()["stuck"] == {"total": 0, "items": []}
    assert feed.status_code == 200, "the other app reads the feed whatever this app shows"
    assert feed.json()["app"] == "audioarr"


async def test_the_page_puts_both_apps_together(app: FastAPI, client: httpx.AsyncClient) -> None:
    await switch_on(app, new_days=3)
    book = await _book(app, "Eins", "Lena Autorin")
    await _wish(app, book, WishStatus.AWAITING_APPROVAL, requested_by="lena")
    filmarr = FakeFilmarr(
        routes={
            "/api/v1/dashboard/feed": filmarr_feed(
                stuck=[
                    {
                        "id": "problem:4",
                        "media": "movie",
                        "kind": "import_blocked",
                        "title": "Alien",
                        "subtitle": "1979",
                        "text": "Radarr kann den Import nicht abschließen.",
                        "at": (NOW - timedelta(days=2)).isoformat(),
                        "path": "/problems",
                    }
                ]
            )
        }
    )
    await connect(app, filmarr)

    answer = await client.get("/api/v1/dashboard", params={"lang": "en"})

    body = answer.json()
    assert body["enabled"] is True
    assert body["new_days"] == 3
    assert body["other"] == {
        "app": "filmarr",
        "state": "ok",
        "message": None,
        "version": "0.2.0",
        "url": f"{FILMARR_PUBLIC_URL}/",
    }
    assert [(item["app"], item["title"]) for item in body["stuck"]["items"]] == [
        ("filmarr", "Alien"),
        ("audioarr", "Eins"),
    ]
    other = body["stuck"]["items"][0]
    assert other["href"] == f"{FILMARR_PUBLIC_URL}/problems"
    assert other["external"] is True
    own = body["stuck"]["items"][1]
    assert own["external"] is False
    assert own["href"] == own["path"] == f"/wishes/{own['id'].split(':')[1]}"
    assert own["text"] == "lena is waiting for approval."
    request = filmarr.requests[-1]
    assert request.url.params["lang"] == "en"
    assert request.url.params["days"] == "3"
    assert request.headers["x-api-key"] == FILMARR_KEY


@pytest.mark.parametrize(
    ("setup", "state"),
    [
        ("unset", "not_set_up"),
        ("down", "unreachable"),
        ("key", "refused"),
        ("old", "outdated"),
        ("nofeed", "invalid"),
        ("other_app", "invalid"),
        ("garbled", "invalid"),
        ("nested", "invalid"),
        ("date", "invalid"),
    ],
)
async def test_the_page_works_without_the_other_app(
    app: FastAPI, client: httpx.AsyncClient, setup: str, state: str
) -> None:
    await switch_on(app)
    book = await _book(app, "Eins")
    wish = await _wish(app, book, WishStatus.SEARCHING)
    filmarr = FakeFilmarr(routes={"/api/v1/dashboard/feed": {"hello": "world"}})
    if setup != "unset":
        await connect(app, filmarr)
    if setup == "down":
        filmarr.down = True
    if setup == "key":
        await app.state.settings_store.update("filmarr", {"api_key": "wrong-key-0123456789abcdef"})
    if setup == "old":
        filmarr.routes.clear()
    if setup == "other_app":
        filmarr.routes["/api/v1/dashboard/feed"] = filmarr_feed() | {"app": "audioarr"}
    if setup == "garbled":
        # Says it is compressed and is not: reading the answer fails inside httpx.
        filmarr.routes["/api/v1/dashboard/feed"] = httpx.Response(
            200, stream=httpx.ByteStream(b"not gzip"), headers={"content-encoding": "gzip"}
        )
    if setup == "nested":
        filmarr.routes["/api/v1/dashboard/feed"] = httpx.Response(
            200, content=b"[" * 200_000, headers={"content-type": "application/json"}
        )
    if setup == "date":
        broken = {
            "id": "x",
            "kind": "approval",
            "title": "T",
            "at": "0001-01-01T00:00:00",
            "path": "/x",
        }
        filmarr.routes["/api/v1/dashboard/feed"] = filmarr_feed(stuck=[broken])

    answer = await client.get("/api/v1/dashboard")

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["other"]["state"] == state
    assert [item["id"] for item in body["loading"]["items"]] == [f"wish:{wish}"]
    assert body["loading"]["items"][0]["external"] is False


async def test_the_other_app_reads_the_feed_only_with_a_login(
    anonymous_client: httpx.AsyncClient,
) -> None:
    assert (await anonymous_client.get("/api/v1/dashboard/feed")).status_code == 401
    assert (await anonymous_client.get("/api/v1/dashboard")).status_code == 401


async def test_the_switch_and_the_days_are_settings(client: httpx.AsyncClient) -> None:
    saved = await client.patch("/api/v1/settings/dashboard", json={"enabled": True, "new_days": 14})
    refused = await client.patch("/api/v1/settings/dashboard", json={"new_days": 0})

    assert saved.json() == {"enabled": True, "new_days": 14}
    assert refused.status_code == 422
