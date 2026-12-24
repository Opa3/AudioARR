"""The tools that tell the agent where things stand (core/hermes/status.py)."""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.crypto import SecretCipher
from audioarr.core.hermes import FOLLOW_EVENT, HermesTools
from audioarr.core.settings import SettingsStore
from audioarr.core.system.checks import Check, CheckStatus, HealthReport
from audioarr.core.types import Language
from audioarr.core.wishes import wish_book
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    EbookFollower,
    EbookRequest,
    EbookStatus,
    HermesAccess,
    HistoryEvent,
    LibraryItem,
    ServiceState,
    User,
    Wish,
    WishStatus,
)

from ..fakes import RAD_1, RAD_2, RAD_3, WOT_DE, default_fake, edition, rad_der_zeit_series
from .test_hermes_tools import Searches

type Sessions = async_sessionmaker[AsyncSession]

NOW = datetime.fromisoformat("2026-12-01T12:00:00+00:00")
SAM = "@sam:example.org"
DUNE_DE = edition("B0DUNEDE01", "Dune", authors=("Frank Herbert",))
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=("Frank Herbert",), language=Language.EN)
MESSIAH = edition("B0DUNEDE02", "Der Herr des Wüstenplaneten", authors=("Frank Herbert",))


class Health:
    """Stands for the health checks of the system page."""

    def __init__(self) -> None:
        self.checks: list[Check] = [
            Check("database", CheckStatus.OK, "Datenbank lesbar"),
            Check("prowlarr", CheckStatus.OK, "Version 2.0", version="2.0", checked_at=NOW),
            Check("qbittorrent", CheckStatus.OK, "Version 5.1", version="5.1", checked_at=NOW),
            Check("sabnzbd", CheckStatus.SKIPPED, "Nicht eingerichtet"),
            Check("audiobookshelf", CheckStatus.OK, "Version 2.30", version="2.30"),
            Check("searxng", CheckStatus.SKIPPED, "Websuche ausgeschaltet"),
        ]

    async def __call__(self) -> HealthReport:
        return HealthReport(checked_at=NOW, checks=tuple(self.checks))

    def break_(self, name: str, message: str) -> None:
        self.checks = [
            Check(name, CheckStatus.ERROR, message) if check.name == name else check
            for check in self.checks
        ]


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update(
        "audiobookshelf", {"url": "http://abs.test:13378", "public_url": "https://abs.example.org"}
    )
    return settings_store


@pytest.fixture
def health() -> Health:
    return Health()


@pytest.fixture
def tools(session_factory: Sessions, store: SettingsStore, health: Health) -> HermesTools:
    fake = default_fake()
    return HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: fake,
        enqueue_search=Searches(),
        health=health,
        clock=lambda: NOW,
    )


async def _people(session_factory: Sessions, store: SettingsStore) -> None:
    """The agent tells people apart, and Sam may request."""
    async with session_factory() as session:
        session.add(
            User(
                login="sam",
                display_name="Sam",
                role="user",
                chat_name=SAM,
                hermes_access=HermesAccess.REQUEST,
            )
        )
        await session.commit()
    await store.update("hermes", {"people": True})


async def _wish(
    session_factory: Sessions, meta: Any = RAD_2, by: str = "alex", **values: Any
) -> int:
    async with session_factory() as session:
        found = await add_edition(session, meta)
        book = await session.get(Book, found.book_id)
        assert book is not None
        wish = await wish_book(session, book, requested_by=by)
        for name, value in values.items():
            setattr(wish, name, value)
        await session.commit()
        return wish.id


async def _owned(session_factory: Sessions, meta: Any, *, days_ago: int = 1, **values: Any) -> int:
    async with session_factory() as session:
        found = await add_edition(session, meta)
        item = LibraryItem(
            book_id=found.book_id,
            path=f"{meta.title}/{days_ago}",
            abs_item_id=f"li_{meta.asin}_{days_ago}",
            created_at=NOW - timedelta(days=days_ago),
            **values,
        )
        session.add(item)
        await session.commit()
        assert item.book_id is not None
        return item.book_id


async def _add(session_factory: Sessions, row: Any) -> int:
    async with session_factory() as session:
        session.add(row)
        await session.commit()
        row_id: int = row.id
        return row_id


def _ebook(title: str = "Der Hobbit", by: str = "alex", **values: Any) -> EbookRequest:
    return EbookRequest(
        requested_by=by,
        title=title,
        authors=["J. R. R. Tolkien"],
        language=Language.DE,
        **{"status": EbookStatus.SEARCHING, **values},
    )


# --- service_status ------------------------------------------------------------------------


async def test_all_services_answer(tools: HermesTools) -> None:
    status = await tools.call("service_status", {})

    assert status["text"] == (
        "Alle verbundenen Dienste sind erreichbar. Nicht eingerichtet: SABnzbd."
    )
    assert [(entry["name"], entry["state"]) for entry in status["services"]] == [
        ("Prowlarr", "ok"),
        ("qBittorrent", "ok"),
        ("Audiobookshelf", "ok"),
    ]
    assert status["services"][0]["version"] == "2.0"
    # SearXNG is an extra: nobody misses it.
    assert status["not_set_up"] == ["SABnzbd"]


async def test_a_service_that_is_down_is_named_with_its_problem_only_for_admins(
    tools: HermesTools, health: Health, session_factory: Sessions, store: SettingsStore
) -> None:
    health.break_("prowlarr", "Prowlarr unter http://prowlarr.test:9696 antwortet nicht")

    status = await tools.call("service_status", {})
    await _people(session_factory, store)
    for_sam = await tools.call("service_status", {"person": SAM})

    assert status["text"] == (
        "2 von 3 Diensten sind erreichbar. Prowlarr ist nicht erreichbar. Prowlarr: Prowlarr "
        "unter http://prowlarr.test:9696 antwortet nicht. Nicht eingerichtet: SABnzbd."
    )
    assert status["services"][0]["state"] == "down"
    assert for_sam["text"] == (
        "2 von 3 Diensten sind erreichbar. Prowlarr ist nicht erreichbar. "
        "Nicht eingerichtet: SABnzbd."
    )
    assert "prowlarr.test" not in str(for_sam)


async def test_a_service_that_is_down_says_since_when(
    tools: HermesTools, health: Health, session_factory: Sessions
) -> None:
    health.break_("prowlarr", "Prowlarr ist nicht erreichbar")
    async with session_factory() as session:
        session.add(
            ServiceState(
                name="prowlarr",
                checked_at=NOW,
                failing_since=NOW - timedelta(hours=2),
                last_ok_at=NOW - timedelta(hours=2, minutes=2),
            )
        )
        await session.commit()

    prowlarr, qbittorrent, *_rest = (await tools.call("service_status", {}))["services"]

    assert prowlarr["since"] == "2026-12-01T10:00:00+00:00"
    assert prowlarr["last_ok_at"] == "2026-12-01T09:58:00+00:00"
    assert "since" not in qbittorrent


async def test_nothing_connected_yet(tools: HermesTools, health: Health) -> None:
    health.checks = [Check("prowlarr", CheckStatus.SKIPPED, "Nicht eingerichtet")]

    status = await tools.call("service_status", {})

    assert status["text"] == "In AudioARR ist noch kein Dienst verbunden."


# --- queue -----------------------------------------------------------------------------------


async def test_the_queue_is_empty(tools: HermesTools) -> None:
    assert await tools.call("queue", {}) == {
        "text": "Gerade lädt nichts.",
        "downloads": [],
        "total": 0,
    }


async def test_the_queue_shows_what_loads_and_what_is_on_its_way_into_the_library(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    loading = await _wish(session_factory, RAD_1, status=WishStatus.DOWNLOADING)
    importing = await _wish(session_factory, RAD_2, "sam", status=WishStatus.IMPORTING)
    await _add(
        session_factory,
        Download(
            wish_id=loading,
            client="qbittorrent",
            client_id="a" * 40,
            name="Drohende.Schatten-GRP",
            stage=DownloadStage.DOWNLOADING,
            progress=0.456,
            eta_seconds=600,
        ),
    )
    ebook_download = await _add(
        session_factory,
        Download(client="sabnzbd", name="hobbit", stage=DownloadStage.PAUSED, progress=0.1),
    )
    await _add(
        session_factory,
        _ebook(by="sam", status=EbookStatus.DOWNLOADING, download_id=ebook_download),
    )
    # Complete, so it only seeds: nothing of the queue.
    await _add(session_factory, Download(name="fertig", stage=DownloadStage.SEEDING, progress=1.0))

    queue = await tools.call("queue", {})

    assert queue["total"] == 3
    assert queue["text"] == (
        "Downloads: 3. "
        "„Drohende Schatten“ von Robert Jordan lädt (45 %, noch etwa 10 Min.). "
        "„Die Jagd beginnt“ von Robert Jordan ist geladen und wird einsortiert. "
        "„Der Hobbit“ von J. R. R. Tolkien (E-Book) ist angehalten (10 %)."
    )
    first, second, third = queue["downloads"]
    assert (first["request_id"], first["state"], first["client"]) == (
        loading,
        "downloading",
        "qBittorrent",
    )
    assert first["release"] == "Drohende.Schatten-GRP"
    assert (second["request_id"], second["state"]) == (importing, "importing")
    assert (third["kind"], third["state"], third["client"]) == ("ebook", "paused", "SABnzbd")

    short = await tools.call("queue", {"limit": 1})
    assert (short["total"], len(short["downloads"])) == (3, 1)
    assert "Davon hier aufgeführt: 1." in short["text"]

    await _people(session_factory, store)
    sams = await tools.call("queue", {"person": SAM})
    assert sams["text"].startswith("Nur, was Sam angefragt hat. Downloads: 2.")
    assert [entry["title"] for entry in sams["downloads"]] == ["Die Jagd beginnt", "Der Hobbit"]
    assert all("release" not in entry for entry in sams["downloads"])


# --- whats_new -------------------------------------------------------------------------------


async def test_new_books_and_ebooks_newest_first(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    await _owned(session_factory, RAD_1, days_ago=3)
    await _owned(session_factory, RAD_2, days_ago=1)
    await _owned(session_factory, RAD_2, days_ago=2)  # a second copy is no second book
    await _owned(session_factory, RAD_3, days_ago=20)
    await _owned(session_factory, DUNE_DE, days_ago=1, is_missing=True)
    await _add(
        session_factory,
        _ebook(status=EbookStatus.DONE, done_at=NOW - timedelta(days=2)),
    )

    new = await tools.call("whats_new", {})

    assert [entry["title"] for entry in new["titles"]] == [
        "Die Jagd beginnt",
        "Der Hobbit",
        "Drohende Schatten",
    ]
    assert new["text"] == (
        "Neu in den letzten 7 Tagen: „Die Jagd beginnt“ von Robert Jordan; "
        "„Der Hobbit“ von J. R. R. Tolkien (E-Book); „Drohende Schatten“ von Robert Jordan."
    )
    assert new["titles"][0]["library_url"].startswith(
        f"https://abs.example.org/audiobookshelf/item/li_{RAD_2.asin}"
    )
    assert new["titles"][0]["series"] == "Das Rad der Zeit"

    only = await tools.call("whats_new", {"kind": "audiobook", "days": 30, "limit": 1})
    assert (only["total"], [entry["title"] for entry in only["titles"]]) == (
        3,
        ["Die Jagd beginnt"],
    )
    assert only["text"].endswith("Insgesamt sind es 3.")

    # Whoever may only request hears of the own e-books, as in the request app.
    await _people(session_factory, store)
    assert (await tools.call("whats_new", {"kind": "ebook", "person": SAM}))["text"] == (
        "In den letzten 7 Tagen ist nichts Neues in Audiobookshelf angekommen."
    )


# --- whats_coming ----------------------------------------------------------------------------


async def test_what_comes_out_soon(tools: HermesTools, session_factory: Sessions) -> None:
    def due(meta: Any, days: int) -> Any:
        return meta.model_copy(update={"release_date": NOW.date() + timedelta(days=days)})

    volumes = (due(RAD_1, -900), due(RAD_2, 5), due(RAD_3, 40))
    async with session_factory() as session:
        await add_series(session, rad_der_zeit_series(*volumes))
        await session.commit()
    await _owned(session_factory, volumes[0], days_ago=100)
    await _wish(session_factory, due(DUNE_EN, 10))
    nobody = due(MESSIAH, 7)  # nobody asked for it, and nothing of it is in the library
    async with session_factory() as session:
        await add_edition(session, nobody)
        await session.commit()

    coming = await tools.call("whats_coming", {})

    assert [entry["title"] for entry in coming["entries"]] == ["Die Jagd beginnt", "Dune"]
    assert coming["text"] == (
        "In den nächsten 14 Tagen: 6.12. „Die Jagd beginnt“ von Robert Jordan (Serie Das Rad "
        "der Zeit 2); 11.12. „Dune“ von Frank Herbert (angefragt)."
    )
    volume, wished = coming["entries"]
    assert (volume["automatic"], volume["date"]) == (False, "2026-12-06")
    assert (wished["automatic"], wished["language"]) == (True, "en")

    german = await tools.call("whats_coming", {"language": "de", "days": 60})
    assert [entry["title"] for entry in german["entries"]] == [
        "Die Jagd beginnt",
        "Die Hoffnung des Drachen",
    ]
    assert (await tools.call("whats_coming", {"days": 2}))["entries"] == []


# --- get_status ------------------------------------------------------------------------------


async def test_a_title_in_the_library(tools: HermesTools, session_factory: Sessions) -> None:
    await _owned(session_factory, RAD_2)

    status = await tools.call("get_status", {"query": "die jagd beginnt"})

    assert status["result"] == "found"
    assert status["text"] == "„Die Jagd beginnt“ von Robert Jordan ist in Audiobookshelf."
    assert (status["status"], status["followed"]) == ("available", False)
    assert status["library_url"].startswith("https://abs.example.org/audiobookshelf/item/")


async def test_a_requested_title_is_followed_once_the_agent_hears_reports(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    wish_id = await _wish(session_factory, RAD_2, status=WishStatus.NOT_FOUND)

    quiet = await tools.call("get_status", {"query": "Jagd"})
    await store.update("hermes", {"webhook_enabled": True})
    heard = await tools.call("get_status", {"query": "Jagd"})

    sentence = (
        "„Die Jagd beginnt“ von Robert Jordan war noch nicht zu finden, AudioARR sucht "
        "regelmäßig weiter."
    )
    assert (quiet["text"], quiet["followed"]) == (sentence, False)
    assert heard["text"] == f"{sentence} AudioARR meldet sich, sobald es da ist."
    assert heard["followed"] is True
    assert heard["request"]["request_id"] == wish_id
    async with session_factory() as session:
        followed = await session.scalars(
            select(HistoryEvent.wish_id).where(HistoryEvent.event_type == FOLLOW_EVENT)
        )
        assert list(followed) == [wish_id]


async def test_several_titles_are_asked_back(tools: HermesTools, session_factory: Sessions) -> None:
    await _owned(session_factory, DUNE_DE)
    english = await _wish(session_factory, DUNE_EN)

    both = await tools.call("get_status", {"query": "Dune"})
    one = await tools.call("get_status", {"query": "Dune", "language": "en"})

    assert both["result"] == "several"
    assert both["text"].startswith("Zu „Dune“ passt mehreres: ")
    assert {entry["status"] for entry in both["titles"]} == {"available", "searching"}
    assert all(entry["text"] for entry in both["titles"])
    assert (one["result"], one["request"]["request_id"]) == ("found", english)


async def test_a_title_is_found_by_its_author_and_series(
    tools: HermesTools, session_factory: Sessions
) -> None:
    await _owned(session_factory, RAD_1)
    await _owned(session_factory, RAD_2)
    await _owned(session_factory, MESSIAH)

    by_author = await tools.call("get_status", {"query": "Herbert Wüstenplaneten"})
    by_position = await tools.call("get_status", {"query": "Rad der Zeit 2"})

    assert by_author["title"] == "Der Herr des Wüstenplaneten"
    assert by_position["title"] == "Die Jagd beginnt"


async def test_a_series_request_and_an_ebook(tools: HermesTools, session_factory: Sessions) -> None:
    asked = await tools.call("request_audiobook", {"series_asin": WOT_DE})
    await _add(session_factory, _ebook(status=EbookStatus.DOWNLOADING))

    series = await tools.call("get_status", {"query": "Das Rad der Zeit"})
    ebook = await tools.call("get_status", {"query": "Hobbit"})

    assert series["kind"] == "series"
    assert series["request"]["request_id"] == asked["request"]["request_id"]
    assert series["text"] == (
        "„Das Rad der Zeit“ (Serie): 0 von 3 Bänden sind da und 3 werden gesucht."
    )
    assert ebook["text"] == "„Der Hobbit“ von J. R. R. Tolkien (E-Book) lädt."
    assert (ebook["kind"], ebook["status"]) == ("ebook", "downloading")


async def test_an_ebook_several_people_asked_for_is_everyones(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    await _people(session_factory, store)
    download = await _add(
        session_factory,
        Download(client="sabnzbd", name="hobbit", stage=DownloadStage.DOWNLOADING, progress=0.1),
    )
    loading = await _add(
        session_factory, _ebook(status=EbookStatus.DOWNLOADING, download_id=download)
    )
    done = await _add(
        session_factory,
        _ebook(
            "Das Silmarillion",
            status=EbookStatus.DONE,
            done_at=NOW - timedelta(days=1),
            abs_item_id="li_silmarillion",
        ),
    )

    hidden = await tools.call("get_status", {"query": "Hobbit", "person": SAM})
    for request_id in (loading, done):
        await _add(session_factory, EbookFollower(request_id=request_id, login="sam"))
    status = await tools.call("get_status", {"query": "Silmarillion", "person": SAM})
    queue = await tools.call("queue", {"person": SAM})
    new = await tools.call("whats_new", {"person": SAM})

    assert hidden["result"] == "unknown"
    link = "https://abs.example.org/audiobookshelf/item/li_silmarillion"
    assert status["text"].endswith("(E-Book) ist in Audiobookshelf.")
    assert status["library_url"] == link
    assert [entry["title"] for entry in queue["downloads"]] == ["Der Hobbit"]
    assert [entry["library_url"] for entry in new["titles"]] == [link]
    # That Alex asked first is not Sam's to know.
    assert "alex" not in str((status, queue, new))


async def test_a_title_is_found_whatever_its_umlauts_and_capitals(
    tools: HermesTools, session_factory: Sessions
) -> None:
    await _wish(session_factory, MESSIAH)

    status = await tools.call("get_status", {"query": "der herr des WUSTENPLANETEN"})
    listed = await tools.call("list_requests", {"query": "WÜSTEN"})

    assert (status["result"], status["title"]) == ("found", MESSIAH.title)
    assert listed["total"] == 1


async def test_an_unknown_title_points_to_the_search(tools: HermesTools) -> None:
    status = await tools.call("get_status", {"query": "Momo"})

    assert status == {
        "result": "unknown",
        "text": (
            "„Momo“ ist weder in der Bibliothek noch angefragt. Ob es sich anfragen lässt, "
            "zeigt search_audiobooks."
        ),
    }


# --- list_requests ---------------------------------------------------------------------------


async def test_the_list_says_how_many_there_are_and_words_each(
    tools: HermesTools, session_factory: Sessions, store: SettingsStore
) -> None:
    await _wish(session_factory, RAD_1, status=WishStatus.CANCELLED)
    await _wish(session_factory, RAD_2)
    await _wish(session_factory, DUNE_DE, status=WishStatus.AWAITING_APPROVAL)

    listed = await tools.call("list_requests", {"limit": 1})
    await store.update("hermes", {"language": "en"})
    english = await tools.call("list_requests", {"filter": "problems"})

    assert (listed["total"], len(listed["requests"])) == (2, 1)
    assert listed["text"] == (
        "Offene Anfragen: 2. Die neuesten 1: „Dune“ von Frank Herbert wartet auf die Freigabe."
    )
    assert listed["requests"][0]["text"] == "„Dune“ von Frank Herbert wartet auf die Freigabe."
    assert english["text"] == "No request has a problem."
    nothing = await tools.call("list_requests", {"query": "Momo", "filter": "all"})
    assert nothing["text"] == "There is no such request for “Momo”."


async def test_the_words_of_a_waiting_release(
    tools: HermesTools, session_factory: Sessions
) -> None:
    announced = RAD_3.model_copy(update={"release_date": NOW.date() + timedelta(days=35)})
    await _wish(session_factory, announced)

    status = await tools.call("get_status", {"query": "Hoffnung des Drachen"})

    assert status["text"] == (
        "„Die Hoffnung des Drachen“ von Robert Jordan erscheint am 5.1., dann sucht AudioARR "
        "danach."
    )
    async with session_factory() as session:
        [wish] = await session.scalars(select(Wish))
        assert wish.status is WishStatus.PENDING
