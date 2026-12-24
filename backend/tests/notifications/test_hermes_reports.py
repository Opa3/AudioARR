"""What the chat agent hears about the requests it follows (core/hermes, jobs/notify.py)."""

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Self, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.catalog import add_edition, add_series
from audioarr.core.crypto import SecretCipher
from audioarr.core.hermes import NOT_FOUND_EVENT, follow, record_not_found
from audioarr.core.hermes.reports import FOR_AGENT
from audioarr.core.history import record
from audioarr.core.language_fallback import Counterpart, remember_counterpart
from audioarr.core.questions import answer_question, ask_question
from audioarr.core.settings import HermesSettings, SettingsStore
from audioarr.core.types import Language
from audioarr.core.wishes import cancel_wish, reject_wish, wish_book, wish_series
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    DecisionSnooze,
    HermesAccess,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Job,
    LibraryItem,
    NotificationDelivery,
    QuestionAnswer,
    QuestionReason,
    User,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.notify import SEND_KIND, NotificationFailedError, NotificationRunner
from audioarr.jobs.registry import JobContext

from ..fakes import RAD_2, edition, rad_der_zeit_series

type Sessions = async_sessionmaker[AsyncSession]

DUNE_DE = edition("B0DUNEDE01", "Dune", authors=("Frank Herbert",))
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=("Frank Herbert",), language=Language.EN)
TODAY = date(2026, 11, 23)


class FakeAgent:
    """Stands for the webhook of the agent: remembers what was posted."""

    name = "Hermes"

    def __init__(self) -> None:
        self.posted: list[tuple[dict[str, Any], str | None]] = []
        self.fail = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        return None

    async def post(self, payload: dict[str, Any], *, delivery_id: str | None = None) -> None:
        if self.fail:
            raise IntegrationUnavailableError("Hermes: not reachable")
        self.posted.append((dict(payload), delivery_id))


class FakeAgentAdapters:
    def __init__(self) -> None:
        self.agent = FakeAgent()

    def hermes_webhook(self, settings: HermesSettings) -> FakeAgent:
        if not settings.webhook_url:
            raise NotConfiguredError("Hermes", ["webhook_url"])
        return self.agent


class Clock:
    def __init__(self) -> None:
        self.now = utcnow()

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update(
        "hermes",
        {
            "webhook_enabled": True,
            "webhook_url": "http://hermes.test:8644/webhooks/audioarr",
            "webhook_secret": "route-secret",
        },
    )
    await settings_store.update("notifications", {"link_url": "https://audioarr.example.org/"})
    await settings_store.update(
        "audiobookshelf", {"url": "http://abs.test:13378", "public_url": "https://abs.example.org"}
    )
    return settings_store


@pytest.fixture
def adapters() -> FakeAgentAdapters:
    return FakeAgentAdapters()


@pytest.fixture
def queue(session_factory: Sessions) -> JobQueue:
    return JobQueue(session_factory, JobRegistry())


@pytest.fixture
async def runner(
    session_factory: Sessions, store: SettingsStore, adapters: FakeAgentAdapters, queue: JobQueue
) -> NotificationRunner:
    notifications = NotificationRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        queue=queue,
        clock=Clock(),
    )
    notifications.register(queue.registry)
    await notifications.collect()  # first run: only remembers where the history ends
    return notifications


async def _request(
    session_factory: Sessions,
    meta: Any = RAD_2,
    *,
    followed: bool = True,
    status: WishStatus | None = None,
    message: str | None = None,
    needs_approval: bool = False,
) -> int:
    async with session_factory() as session:
        found = await add_edition(session, meta)
        book = await session.get(Book, found.book_id)
        assert book is not None
        wish = await wish_book(session, book, requested_by="hermes", needs_approval=needs_approval)
        if followed:
            await follow(session, wish, by="hermes", created=True)
        if status is not None:
            wish.status = status
            wish.status_message = message
        await session.commit()
        return wish.id


async def _series_request(session_factory: Sessions) -> tuple[int, list[int]]:
    async with session_factory() as session:
        series = await add_series(session, rad_der_zeit_series())
        result = await wish_series(session, series, requested_by="hermes")
        await follow(session, result.wish, by="hermes", created=True)
        await session.commit()
        return result.wish.id, [child.id for child in result.created]


async def _event(
    session_factory: Sessions,
    event_type: str,
    message: str,
    *,
    wish_id: int,
    actor: str = "system",
    data: dict[str, Any] | None = None,
) -> int:
    async with session_factory() as session:
        event = record(session, event_type, message, wish_id=wish_id, actor=actor, data=data)
        await session.commit()
        return event.id


async def _set(session_factory: Sessions, wish_id: int, **values: Any) -> None:
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        for name, value in values.items():
            setattr(wish, name, value)
        await session.commit()


async def _send(runner: NotificationRunner, history_id: int) -> object:
    return await runner.send(
        JobContext(
            job_id=1, kind=SEND_KIND, payload={"history_id": history_id}, attempt=1, max_attempts=5
        )
    )


async def _queued(runner: NotificationRunner, session_factory: Sessions) -> list[int]:
    """Read the history once more and return the events queued so far, oldest first.

    Without ``wish.created``: that one is queued for the person who asked, not for the agent.
    """
    await runner.collect()
    async with session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SEND_KIND).order_by(Job.id))
        ids = [int(job.payload["history_id"]) for job in jobs]
        created = set(
            await session.scalars(
                select(HistoryEvent.id).where(HistoryEvent.event_type == "wish.created")
            )
        )
    return [event_id for event_id in ids if event_id not in created]


async def _report(
    runner: NotificationRunner, adapters: FakeAgentAdapters, history_id: int
) -> dict[str, Any] | None:
    """Send the event and return what the agent got for it, if anything."""
    before = len(adapters.agent.posted)
    await _send(runner, history_id)
    posted = adapters.agent.posted[before:]
    assert len(posted) <= 1
    return posted[0][0] if posted else None


async def test_a_finished_request_is_reported_with_the_link_into_the_library(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        session.add(LibraryItem(book_id=wish.book_id, path="Jordan/02", abs_item_id="li_2"))
        wish.status = WishStatus.FULFILLED
        await session.commit()
    event_id = await _event(
        session_factory, "import.completed", "In der Bibliothek", wish_id=wish_id
    )

    assert await _queued(runner, session_factory) == [event_id]
    assert await _send(runner, event_id) == {"sent": 1}

    [(payload, delivery_id)] = adapters.agent.posted
    assert delivery_id == f"audioarr-{event_id}-available"
    assert payload == {
        "source": "audioarr",
        "event_type": "request.available",
        "kind": "available",
        "text": (
            "„Die Jagd beginnt“ ist fertig und liegt in Audiobookshelf. "
            "https://abs.example.org/audiobookshelf/item/li_2"
        ),
        "language": "de",
        "request_id": wish_id,
        "series_request_id": None,
        "title": "Die Jagd beginnt",
        "status": "fulfilled",
        "message": "In der Bibliothek",
        "link": f"https://audioarr.example.org/wishes/{wish_id}",
        "library_url": "https://abs.example.org/audiobookshelf/item/li_2",
    }
    async with session_factory() as session:
        [row] = list(await session.scalars(select(NotificationDelivery)))
        assert (row.channel, row.recipient, row.status) == ("hermes", "agent", "sent")

    assert await _send(runner, event_id) == {"sent": 0}  # a retry sends nothing twice
    assert len(adapters.agent.posted) == 1


@pytest.mark.parametrize(
    ("event_type", "data", "text", "service"),
    [
        (
            "service.down",
            {"service": "prowlarr", "state": "down", "error": "antwortet nicht"},
            "Prowlarr ist nicht erreichbar. https://audioarr.example.org/system",
            {"kind": "prowlarr", "name": "Prowlarr", "state": "down", "problem": "antwortet nicht"},
        ),
        (
            "service.down",
            {"service": "sabnzbd", "state": "refused", "error": "API-Key falsch"},
            "SABnzbd lässt AudioARR nicht herein. "
            "https://audioarr.example.org/settings/connections#sabnzbd-title",
            {
                "kind": "sabnzbd",
                "name": "SABnzbd",
                "state": "refused",
                "problem": "API-Key falsch",
            },
        ),
        (
            "service.up",
            {"service": "prowlarr"},
            "Prowlarr ist wieder erreichbar.",
            {"kind": "prowlarr", "name": "Prowlarr", "state": "ok"},
        ),
    ],
)
async def test_an_outage_is_reported_whatever_the_agent_follows(
    session_factory: Sessions,
    runner: NotificationRunner,
    adapters: FakeAgentAdapters,
    event_type: str,
    data: dict[str, Any],
    text: str,
    service: dict[str, Any],
) -> None:
    since = "2026-12-01T10:00:00+00:00"
    async with session_factory() as session:
        event = record(session, event_type, "Prowlarr", data={**data, "since": since})
        await session.commit()

    assert await runner.collect() == 1
    await _send(runner, event.id)

    [(payload, delivery_id)] = adapters.agent.posted
    assert (payload["event_type"], payload["kind"]) == (event_type, "service")
    assert payload["text"] == text
    assert payload["service"] == {**service, "since": since}
    assert delivery_id == f"audioarr-{event.id}-service"


async def test_requests_the_agent_does_not_follow_stay_quiet(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, followed=False)
    event_id = await _event(
        session_factory, "import.completed", "In der Bibliothek", wish_id=wish_id
    )

    assert await _report(runner, adapters, event_id) is None


async def test_nothing_is_queued_while_the_webhook_is_off(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("hermes", {"webhook_enabled": False})
    wish_id = await _request(session_factory, status=WishStatus.NOT_FOUND)
    await _event(session_factory, "download.failed", "Download fehlgeschlagen", wish_id=wish_id)

    assert await _queued(runner, session_factory) == []
    # "Nothing found" is written down all the same: the recap of the request app reads it.
    async with session_factory() as session:
        assert await session.scalar(
            select(HistoryEvent.id).where(HistoryEvent.event_type == NOT_FOUND_EVENT)
        )


async def test_nothing_found_is_reported_once_and_later_that_it_was_found(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(
        session_factory,
        status=WishStatus.NOT_FOUND,
        message="Kein passendes Release gefunden, es wird später erneut gesucht",
    )

    [event_id] = await _queued(runner, session_factory)
    assert await _queued(runner, session_factory) == [event_id]  # once per request
    report = await _report(runner, adapters, event_id)
    assert report is not None
    assert report["kind"] == "not_found"
    assert report["text"] == (
        "Für „Die Jagd beginnt“ habe ich noch kein passendes Release gefunden. AudioARR sucht "
        "regelmäßig weiter, ich melde mich, sobald es klappt."
    )

    await _set(session_factory, wish_id, status=WishStatus.DOWNLOADING)
    grabbed = await _event(
        session_factory, "release.grabbed", "Download gestartet", wish_id=wish_id
    )
    found = await _report(runner, adapters, grabbed)
    assert found is not None
    assert (found["kind"], found["text"]) == (
        "downloading",
        "Jetzt gefunden: „Die Jagd beginnt“ wird geladen.",
    )


async def test_nothing_found_before_the_agent_followed_is_no_news_for_it(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    # A person's request: "nothing found" is written for the recap, the agent hears nothing.
    wish_id = await _request(
        session_factory,
        followed=False,
        status=WishStatus.NOT_FOUND,
        message="Kein passendes Release gefunden, es wird später erneut gesucht",
    )
    [first] = await _queued(runner, session_factory)
    assert await _report(runner, adapters, first) is None

    # The search runs again and someone asks the agent about it meanwhile.
    await _set(session_factory, wish_id, status=WishStatus.SEARCHING, status_message=None)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await follow(session, wish, by="hermes", created=False)
        await session.commit()
    assert await _queued(runner, session_factory) == [first]

    # Found before it stood without a release again: the agent never heard it was missing.
    await _set(session_factory, wish_id, status=WishStatus.DOWNLOADING)
    grabbed = await _event(
        session_factory, "release.grabbed", "Download gestartet", wish_id=wish_id
    )
    assert await _report(runner, adapters, grabbed) is None
    assert adapters.agent.posted == []


async def test_the_agent_hears_nothing_found_once_it_follows_a_request(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, followed=False, status=WishStatus.NOT_FOUND)
    [first] = await _queued(runner, session_factory)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await follow(session, wish, by="hermes", created=False)
        await session.commit()

    queued = await _queued(runner, session_factory)
    assert queued[0] == first and len(queued) == 2
    report = await _report(runner, adapters, queued[-1])
    assert report is not None and report["kind"] == "not_found"
    assert await _queued(runner, session_factory) == queued  # once


async def test_nothing_found_while_the_webhook_was_off_is_told_once_it_is_on(
    runner: NotificationRunner,
    session_factory: Sessions,
    adapters: FakeAgentAdapters,
    store: SettingsStore,
) -> None:
    await store.update("hermes", {"webhook_enabled": False})
    wish_id = await _request(
        session_factory,
        status=WishStatus.NOT_FOUND,
        message="Kein passendes Release gefunden, es wird später erneut gesucht",
    )
    assert await _queued(runner, session_factory) == []

    await store.update("hermes", {"webhook_enabled": True})
    [event_id] = await _queued(runner, session_factory)
    report = await _report(runner, adapters, event_id)
    assert report is not None and report["kind"] == "not_found"

    await _set(session_factory, wish_id, status=WishStatus.DOWNLOADING)
    grabbed = await _event(
        session_factory, "release.grabbed", "Download gestartet", wish_id=wish_id
    )
    found = await _report(runner, adapters, grabbed)
    assert found is not None and found["kind"] == "downloading"


async def test_a_download_that_starts_right_away_is_no_news(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, status=WishStatus.DOWNLOADING)
    grabbed = await _event(
        session_factory, "release.grabbed", "Download gestartet", wish_id=wish_id
    )

    assert await _report(runner, adapters, grabbed) is None


async def test_another_reason_than_nothing_there_is_passed_on(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    await _request(
        session_factory,
        status=WishStatus.NOT_FOUND,
        message="Suche fehlgeschlagen: Prowlarr antwortet nicht",
    )

    [event_id] = await _queued(runner, session_factory)
    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert report["text"] == (
        "Bei „Die Jagd beginnt“ geht es noch nicht weiter: "
        "Suche fehlgeschlagen: Prowlarr antwortet nicht"
    )


async def test_a_book_that_is_not_out_yet_is_not_missing(session_factory: Sessions) -> None:
    wish_id = await _request(session_factory, status=WishStatus.NOT_FOUND)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None and wish.book_id is not None
        book = await session.get(Book, wish.book_id)
        assert book is not None
        book.release_date = TODAY + timedelta(days=30)
        await session.commit()

    async with session_factory() as session:
        assert await record_not_found(session, today=TODAY, agent=True) == 0
        assert await record_not_found(session, today=TODAY + timedelta(days=31), agent=True) == 1


async def test_a_series_request_reports_missing_volumes_in_one_message(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    series_id, volumes = await _series_request(session_factory)
    await _set(session_factory, volumes[0], status=WishStatus.DOWNLOADING)
    await _set(session_factory, volumes[1], status=WishStatus.NOT_FOUND)

    # The third volume is still being searched.
    assert await _queued(runner, session_factory) == []

    await _set(session_factory, volumes[2], status=WishStatus.NOT_FOUND)
    [event_id] = await _queued(runner, session_factory)
    assert await _queued(runner, session_factory) == [event_id]
    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert report["request_id"] == series_id
    assert report["text"] == (
        "Für 2 von 3 Bänden von „Das Rad der Zeit“ habe ich noch nichts gefunden. "
        "AudioARR sucht regelmäßig weiter."
    )


async def test_a_suggested_edition_becomes_a_question(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await remember_counterpart(
            session,
            wish,
            Counterpart(edition=DUNE_EN, sure=False, reason="Übersetzung"),
            now=utcnow(),
        )
        await session.commit()

    # The question, no "nothing found" next to it.
    [event_id] = await _queued(runner, session_factory)
    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert report["kind"] == "question"
    assert report["text"] == (
        "„Dune“ habe ich in der gewünschten Sprache nicht gefunden. Es gibt die englische "
        f"Ausgabe „Dune“. Soll ich die nehmen? (Anfrage {wish_id})"
    )
    assert report["question"] == {
        "type": "other_language",
        "text": report["text"],
        "offered_title": "Dune",
        "offered_language": "en",
        "answer_with": "answer_language_question",
    }


async def test_a_sure_counterpart_is_no_question(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, DUNE_DE)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await remember_counterpart(
            session, wish, Counterpart(edition=DUNE_EN, sure=True, reason="gleich"), now=utcnow()
        )
        await session.commit()
        event_id = await session.scalar(
            select(HistoryEvent.id).where(HistoryEvent.event_type == "wish.fallback_found")
        )
    assert event_id is not None

    assert await _report(runner, adapters, event_id) is None


async def _suggested(session_factory: Sessions, wish_id: int) -> int:
    """The language model suggests the English edition: its ``wish.fallback_found``."""
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        await remember_counterpart(
            session,
            wish,
            Counterpart(edition=DUNE_EN, sure=False, reason="Übersetzung"),
            now=utcnow(),
        )
        await session.commit()
        event_id = await session.scalar(
            select(HistoryEvent.id).where(
                HistoryEvent.event_type == "wish.fallback_found", HistoryEvent.wish_id == wish_id
            )
        )
    assert event_id is not None
    return event_id


async def test_a_suggested_edition_someone_else_wished_is_a_language_question_all_the_same(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    async with session_factory() as session:
        english = await session.get_one(Book, (await add_edition(session, DUNE_EN)).book_id)
        await wish_book(session, english, requested_by="alex")
        await session.commit()
    found = await _suggested(session_factory, wish_id)

    # A yes waits for the request of alex: then the search takes the edition, or AudioARR
    # asks whether the book in the library will do.
    report = await _report(runner, adapters, found)
    assert report is not None
    assert report["question"]["answer_with"] == "answer_language_question"


async def test_a_language_question_the_agent_did_not_hear_comes_when_audioarr_asks_it(
    runner: NotificationRunner,
    session_factory: Sessions,
    adapters: FakeAgentAdapters,
    store: SettingsStore,
) -> None:
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    found = await _suggested(session_factory, wish_id)
    # The webhook was off when the language model suggested the edition.
    await store.update("hermes", {"webhook_enabled": False})
    assert await _report(runner, adapters, found) is None
    await store.update("hermes", {"webhook_enabled": True})

    question_id, asked = await _ask(
        session_factory, wish_id, QuestionReason.OTHER_LANGUAGE, offer=True
    )
    report = await _report(runner, adapters, asked)

    assert report is not None
    assert report["text"] == (
        "„Dune“ habe ich in der gewünschten Sprache nicht gefunden. Es gibt die englische "
        f"Ausgabe „Dune“. Soll ich die nehmen? (Anfrage {wish_id})"
    )
    assert report["question"]["answer_with"] == "answer_language_question"
    # Heard once: the reminder a week later comes as for every question.
    reminded = await _event(
        session_factory,
        "wish.question_reminded",
        "Erinnert",
        wish_id=wish_id,
        data={"question_id": question_id},
    )
    assert await _report(runner, adapters, reminded) is not None


async def test_a_language_question_the_agent_could_not_be_told_comes_once_when_audioarr_asks(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    found = await _suggested(session_factory, wish_id)
    # The agent cannot be reached when the language model suggests the edition.
    adapters.agent.fail = True
    with pytest.raises(NotificationFailedError):
        await _send(runner, found)
    adapters.agent.fail = False

    _, asked = await _ask(session_factory, wish_id, QuestionReason.OTHER_LANGUAGE, offer=True)
    report = await _report(runner, adapters, asked)

    assert report is not None
    assert report["question"]["answer_with"] == "answer_language_question"
    # The first report gets through later: the agent has the question already.
    assert await _report(runner, adapters, found) is None


async def test_nothing_found_is_written_for_a_person_the_request_app_does_not_ask(
    session_factory: Sessions,
) -> None:
    martian_de = edition("B0MARSDE01", "Der Marsianer", authors=("Andy Weir",))
    martian_en = edition("B0MARSEN01", "The Martian", authors=("Andy Weir",), language=Language.EN)
    async with session_factory() as session:
        session.add(User(login="alex", role="user"))
        wishes = []
        for german, english in ((DUNE_DE, DUNE_EN), (martian_de, martian_en)):
            book = await session.get_one(Book, (await add_edition(session, german)).book_id)
            wish = await wish_book(session, book, requested_by="alex")
            wish.status = WishStatus.NOT_FOUND
            await remember_counterpart(
                session,
                wish,
                Counterpart(edition=english, sure=False, reason="Übersetzung"),
                now=utcnow(),
            )
            wishes.append(wish)
        blocked, asked = wishes
        # anna wished the English Dune: the request app does not ask alex about it.
        await wish_book(
            session, await session.get_one(Book, blocked.fallback_book_id), requested_by="anna"
        )
        # The English Martian it asks about: that question says it.
        await ask_question(
            session,
            asked,
            QuestionReason.OTHER_LANGUAGE,
            by=None,
            offer_book=await session.get_one(Book, asked.fallback_book_id),
        )
        await session.commit()

        assert await record_not_found(session, today=TODAY, agent=True) == 1
        [event] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.event_type == NOT_FOUND_EVENT)
        )
        assert event.wish_id == blocked.id
        assert FOR_AGENT not in event.data


async def test_nothing_found_is_news_when_the_suggested_edition_is_in_the_library(
    session_factory: Sessions,
) -> None:
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    await _suggested(session_factory, wish_id)
    async with session_factory() as session:
        # The question about the other language says it already.
        assert await record_not_found(session, today=TODAY, agent=True) == 0
        # In the library, nobody is asked about the other language: AudioARR asks in_library
        # when it asks by itself, and the request stands as not found otherwise.
        wish = await session.get_one(Wish, wish_id)
        session.add(LibraryItem(book_id=wish.fallback_book_id, path="Frank Herbert/Dune"))
        await session.commit()
        assert await record_not_found(session, today=TODAY, agent=True) == 1


async def test_a_suggested_edition_in_the_library_is_no_language_question(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        owned = await add_edition(session, DUNE_EN)
        session.add(LibraryItem(book_id=owned.book_id, path="Frank Herbert/Dune"))
        await remember_counterpart(
            session,
            wish,
            Counterpart(edition=DUNE_EN, sure=False, reason="Übersetzung"),
            now=utcnow(),
        )
        await session.commit()
        event_id = await session.scalar(
            select(HistoryEvent.id).where(HistoryEvent.event_type == "wish.fallback_found")
        )
    assert event_id is not None

    # The search cannot take it: AudioARR asks whether the book in the library will do.
    assert await _report(runner, adapters, event_id) is None


async def test_taking_the_other_language_is_reported(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, DUNE_EN)
    async with session_factory() as session:
        german = await add_edition(session, DUNE_DE)
        await session.commit()
        preferred_id = german.book_id
    event_id = await _event(
        session_factory,
        "wish.fell_back",
        "ausgewichen",
        wish_id=wish_id,
        data={"preferred_book_id": preferred_id},
    )

    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert (report["kind"], report["text"]) == (
        "other_language",
        "„Dune“ war nicht zu finden, ich lade stattdessen die englische Ausgabe „Dune“.",
    )


async def test_a_problem_names_what_is_wrong_and_where_to_decide(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, status=WishStatus.NEEDS_ATTENTION)
    event_id = await _event(
        session_factory,
        "import.needs_attention",
        "Import braucht eine Entscheidung: zwei Bücher im Ordner",
        wish_id=wish_id,
    )

    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert report["kind"] == "problem"
    assert report["text"] == (
        "Problem bei „Die Jagd beginnt“: Import braucht eine Entscheidung: zwei Bücher im "
        "Ordner. Das braucht eine Entscheidung in AudioARR. "
        f"https://audioarr.example.org/wishes/{wish_id}"
    )


async def test_a_cancellation_is_news_unless_the_agent_did_it(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    by_admin = await _request(session_factory)
    by_agent = await _request(session_factory, DUNE_DE)
    async with session_factory() as session:
        for wish_id, login in ((by_admin, "alex"), (by_agent, "hermes")):
            wish = await session.get(Wish, wish_id)
            assert wish is not None
            await cancel_wish(session, wish, by=login)
        await session.commit()
        events = {
            event.wish_id: event.id
            for event in await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "wish.cancelled")
            )
        }

    report = await _report(runner, adapters, events[by_admin])
    assert report is not None
    assert report["text"] == "Die Anfrage „Die Jagd beginnt“ wurde abgebrochen."
    assert await _report(runner, adapters, events[by_agent]) is None


async def test_a_rejection_carries_its_reason(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, needs_approval=True)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await reject_wish(session, wish, by="alex", reason="gibt es schon als Hörspiel")
        await session.commit()
        event_id = await session.scalar(
            select(HistoryEvent.id).where(HistoryEvent.event_type == "wish.rejected")
        )
    assert event_id is not None

    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert report["text"] == (
        "Die Anfrage „Die Jagd beginnt“ wurde abgelehnt. Grund: gibt es schon als Hörspiel"
    )


async def test_volumes_of_a_followed_series_are_reported_one_by_one(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    series_id, volumes = await _series_request(session_factory)
    done = await _event(
        session_factory, "import.completed", "In der Bibliothek", wish_id=volumes[0]
    )
    cancelled = await _event(session_factory, "wish.cancelled", "Abgebrochen", wish_id=volumes[1])

    report = await _report(runner, adapters, done)
    assert report is not None
    assert (report["request_id"], report["series_request_id"]) == (volumes[0], series_id)
    assert report["text"].startswith("„Drohende Schatten“ ist fertig")
    # Cancelling is told for the whole request only.
    assert await _report(runner, adapters, cancelled) is None


async def test_reports_in_english(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    await store.update("hermes", {"language": "en"})
    wish_id = await _request(session_factory)
    event_id = await _event(
        session_factory, "download.failed", "Download fehlgeschlagen", wish_id=wish_id
    )

    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert report["language"] == "en"
    assert report["text"] == (
        "Problem with “Die Jagd beginnt”: Download fehlgeschlagen "
        f"https://audioarr.example.org/wishes/{wish_id}"
    )


async def test_a_report_that_does_not_arrive_is_tried_again_under_the_same_id(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory)
    event_id = await _event(
        session_factory, "import.failed", "Import fehlgeschlagen", wish_id=wish_id
    )
    adapters.agent.fail = True

    with pytest.raises(NotificationFailedError):
        await _send(runner, event_id)
    async with session_factory() as session:
        [row] = list(await session.scalars(select(NotificationDelivery)))
        assert (row.channel, row.status, row.error) == (
            "hermes",
            "failed",
            "Hermes: not reachable",
        )

    adapters.agent.fail = False
    assert await _send(runner, event_id) == {"sent": 1}
    [(_, delivery_id)] = adapters.agent.posted
    assert delivery_id == f"audioarr-{event_id}-problem"


async def test_without_an_address_the_report_fails_readably(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("hermes", {"webhook_url": ""})
    wish_id = await _request(session_factory)
    event_id = await _event(
        session_factory, "import.failed", "Import fehlgeschlagen", wish_id=wish_id
    )

    with pytest.raises(NotificationFailedError):
        await _send(runner, event_id)
    async with session_factory() as session:
        [row] = list(await session.scalars(select(NotificationDelivery)))
        assert row.status == "failed"
        assert "webhook_url" in (row.error or "")


async def _ask(
    session_factory: Sessions,
    wish_id: int,
    reason: QuestionReason,
    *,
    params: dict[str, Any] | None = None,
    offer: bool = False,
) -> tuple[int, int]:
    """AudioARR asks the person behind the request: the question and its ``wish.asked``."""
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        offer_book = await session.get(Book, wish.fallback_book_id) if offer else None
        question = await ask_question(
            session, wish, reason, by=None, params=params, offer_book=offer_book
        )
        await session.commit()
        event_id = await session.scalar(
            select(HistoryEvent.id).where(
                HistoryEvent.event_type == "wish.asked", HistoryEvent.wish_id == wish_id
            )
        )
        assert event_id is not None
        return question.id, event_id


async def test_a_question_of_audioarr_is_reported_and_once_more_a_week_later(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    wish_id = await _request(session_factory, status=WishStatus.NOT_FOUND)
    question_id, asked = await _ask(session_factory, wish_id, QuestionReason.ABRIDGED_ONLY)

    assert asked in await _queued(runner, session_factory)
    report = await _report(runner, adapters, asked)

    assert report is not None
    assert report["kind"] == "question"
    assert report["text"] == (
        "Ungekürzt gibt es „Die Jagd beginnt“ noch nicht. Ist die gekürzte Fassung auch okay? "
        f"(Anfrage {wish_id})"
    )
    assert report["question"] == {
        "type": "abridged_only",
        "question_id": question_id,
        "text": report["text"],
        "answers": {"yes": "Ja, gekürzt", "no": "Nein, lieber warten"},
        "answer_with": "answer_question",
    }

    reminded = await _event(
        session_factory,
        "wish.question_reminded",
        "Erinnerung",
        wish_id=wish_id,
        data={"question_id": question_id, "reason": "abridged_only"},
    )
    again = await _report(runner, adapters, reminded)
    assert again is not None
    assert again["text"].startswith("Noch offen: Ungekürzt gibt es „Die Jagd beginnt“")

    # Answered in the app before the reminder went out: nothing left to ask.
    reminded_late = await _event(
        session_factory,
        "wish.question_reminded",
        "Erinnerung",
        wish_id=wish_id,
        data={"question_id": question_id, "reason": "abridged_only"},
    )
    async with session_factory() as session:
        question = await session.get_one(WishQuestion, question_id)
        question.wish = await session.get_one(Wish, wish_id)
        await answer_question(
            session,
            question,
            QuestionAnswer.NO,
            user=User(login="hermes", role="user"),
            today=utcnow().date(),
        )
        await session.commit()
    assert await _report(runner, adapters, reminded_late) is None


async def test_a_question_in_english_says_what_the_answers_are(
    runner: NotificationRunner,
    session_factory: Sessions,
    adapters: FakeAgentAdapters,
    store: SettingsStore,
) -> None:
    await store.update("hermes", {"language": "en"})
    wish_id = await _request(session_factory, status=WishStatus.NOT_FOUND)
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        wish.created_at = utcnow() - timedelta(days=40)
        await session.commit()
    _, asked = await _ask(
        session_factory, wish_id, QuestionReason.LONG_NOT_FOUND, params={"days": 40}
    )

    report = await _report(runner, adapters, asked)

    assert report is not None
    assert report["text"] == (
        "We have been looking for “Die Jagd beginnt” for 40 days and cannot find it anywhere. "
        f"Shall we keep searching? (request {wish_id})"
    )
    assert report["question"]["answers"] == {"yes": "Yes, keep searching", "no": "End the request"}


async def test_questions_the_agent_hears_otherwise_or_of_someone_else_stay_quiet(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeAgentAdapters
) -> None:
    # The other language: the agent heard the suggestion already (wish.fallback_found).
    wish_id = await _request(session_factory, DUNE_DE, status=WishStatus.NOT_FOUND)
    found = await _suggested(session_factory, wish_id)
    assert await _report(runner, adapters, found) is not None
    _, language = await _ask(session_factory, wish_id, QuestionReason.OTHER_LANGUAGE, offer=True)
    assert await _report(runner, adapters, language) is None

    # A request of alex the agent follows: alex answers in AudioARR.
    async with session_factory() as session:
        book = await session.get_one(Book, (await add_edition(session, RAD_2)).book_id)
        other = await wish_book(session, book, requested_by="alex")
        other.status = WishStatus.NOT_FOUND
        await follow(session, other, by="hermes", created=False)
        await session.commit()
        other_id = other.id
    _, foreign = await _ask(session_factory, other_id, QuestionReason.ABRIDGED_ONLY)
    assert await _report(runner, adapters, foreign) is None


# --- while the agent decides what waits for an admin (core/hermes/decisions.py) ------------


async def _stopped_import(session_factory: Sessions, wish_id: int) -> tuple[int, int]:
    """An import of the request that stopped at a runtime far off the catalog, and its event."""
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        job = ImportJob(
            source_path="/data/downloads/Die Jagd beginnt",
            status=ImportStatus.NEEDS_ATTENTION,
            wish_id=wish.id,
            book_id=wish.book_id,
            result={
                "plan": {
                    "folders": ["Robert Jordan", "Das Rad der Zeit (DE)", "02 - Die Jagd beginnt"],
                    "problems": [
                        {"code": "runtime_mismatch", "detail": "10 statt 900 Minuten"},
                    ],
                }
            },
        )
        session.add(job)
        await session.flush()
        message = "Import braucht eine Entscheidung: Laufzeit weicht ab"
        wish.status = WishStatus.NEEDS_ATTENTION
        wish.status_message = message
        event = record(
            session, "import.needs_attention", message, wish_id=wish.id, import_job_id=job.id
        )
        await session.commit()
        return job.id, event.id


async def test_a_stopped_import_of_any_request_comes_with_its_options_while_the_agent_decides(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    await store.update("hermes", {"enabled": True, "admin_tools": True})
    wish_id = await _request(session_factory, followed=False)
    job_id, event_id = await _stopped_import(session_factory, wish_id)

    assert await _queued(runner, session_factory) == [event_id]
    report = await _report(runner, adapters, event_id)

    assert report is not None
    assert (report["kind"], report["event_type"]) == ("decision", "request.decision")
    assert report["text"] == (
        "Der Import von „Die Jagd beginnt“ ist angehalten: Die Laufzeit weicht stark vom "
        "Katalog ab (10 statt 900 Minuten). Möglich: trotzdem importieren, stattdessen ein "
        "anderes Release laden, einen Ordner aus den Downloads importieren oder die Anfrage "
        f"abbrechen. (Anfrage {wish_id}) https://audioarr.example.org/wishes/{wish_id}"
    )
    decision = report["decision"]
    assert (decision["reason"], decision["request_id"], decision["import_id"]) == (
        "import",
        wish_id,
        job_id,
    )
    assert decision["details_with"] == "get_decision"
    assert [option["option"] for option in decision["options"]] == [
        "import_anyway",
        "other_release",
        "import_folder",
        "cancel",
    ]
    assert decision["options"][0]["confirms"] == ["runtime_mismatch"]
    [(_, delivery_id)] = adapters.agent.posted
    assert delivery_id == f"audioarr-{event_id}-decision"

    # Decided in the meantime (the import runs again): nothing to tell any more.
    async with session_factory() as session:
        job = await session.get_one(ImportJob, job_id)
        job.status = ImportStatus.PENDING
        await session.commit()
    assert await _report(runner, adapters, event_id) is None


async def test_a_stopped_import_is_a_problem_again_once_the_agent_does_not_decide(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    await store.update("hermes", {"enabled": True, "admin_tools": False})
    quiet = await _request(session_factory, followed=False)
    _, quiet_event = await _stopped_import(session_factory, quiet)
    followed = await _request(session_factory, DUNE_DE)
    _, followed_event = await _stopped_import(session_factory, followed)

    assert await _queued(runner, session_factory) == [quiet_event, followed_event]
    assert await _report(runner, adapters, quiet_event) is None
    report = await _report(runner, adapters, followed_event)
    assert report is not None
    assert report["kind"] == "problem"
    assert "decision" not in report


async def test_a_request_waiting_for_approval_is_told_while_the_agent_decides(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    await store.update("hermes", {"enabled": True, "admin_tools": True})
    async with session_factory() as session:
        book = await session.get_one(Book, (await add_edition(session, RAD_2)).book_id)
        waiting = await wish_book(session, book, requested_by="anna", needs_approval=True)
        other = await session.get_one(Book, (await add_edition(session, DUNE_DE)).book_id)
        approved = await wish_book(session, other, requested_by="alex")
        await session.commit()
        events = {
            event.wish_id: event.id
            for event in await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "wish.created")
            )
        }
    await runner.collect()

    report = await _report(runner, adapters, events[waiting.id])

    assert report is not None
    assert (report["kind"], report["status"]) == ("approval", "awaiting_approval")
    assert report["text"] == (
        "anna wünscht sich „Die Jagd beginnt“. Das wartet auf Freigabe. Möglich: freigeben "
        f"oder ablehnen. (Anfrage {waiting.id}) https://audioarr.example.org/wishes/{waiting.id}"
    )
    assert [option["option"] for option in report["decision"]["options"]] == [
        "approve",
        "reject",
    ]
    assert report["decision"]["options"][0]["with"] == ["decide_request"]
    # A request that needs no approval is no news.
    assert await _report(runner, adapters, events[approved.id]) is None

    await store.update("hermes", {"admin_tools": False})
    assert await _report(runner, adapters, events[waiting.id]) is None


async def test_a_put_off_intervention_comes_again_when_it_still_waits(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    await store.update("hermes", {"enabled": True, "admin_tools": True})
    still = await _request(session_factory, followed=False)
    job_id, _ = await _stopped_import(session_factory, still)
    decided = await _request(session_factory, DUNE_DE, followed=False)
    await _stopped_import(session_factory, decided)
    clock = cast(Clock, runner._clock)
    async with session_factory() as session:
        for wish_id, job in ((still, job_id), (decided, None)):
            session.add(
                DecisionSnooze(
                    case_key=f"request:{wish_id}",
                    wish_id=wish_id,
                    import_job_id=job,
                    reason="import",
                    until=clock.now + timedelta(hours=2),
                    created_by="hermes",
                )
            )
        await session.commit()
    await _set(session_factory, decided, status=WishStatus.FULFILLED)

    async def reminders() -> list[HistoryEvent]:
        await runner.collect()
        async with session_factory() as session:
            return list(
                await session.scalars(
                    select(HistoryEvent).where(HistoryEvent.event_type == "decision.reminder")
                )
            )

    assert await reminders() == []
    clock.now += timedelta(hours=3)
    [event] = await reminders()

    assert event.wish_id == still
    report = await _report(runner, adapters, event.id)
    assert report is not None
    assert report["kind"] == "decision"
    assert report["text"].startswith("Zur Erinnerung: Der Import von „Die Jagd beginnt“")
    async with session_factory() as session:
        assert list(await session.scalars(select(DecisionSnooze))) == []
    assert len(await reminders()) == 1  # once


async def test_with_every_request_reported_only_questions_wait_for_a_followed_one(
    session_factory: Sessions,
    runner: NotificationRunner,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    async def told_not_found() -> list[bool]:
        async with session_factory() as session:
            return [
                bool(event.data.get(FOR_AGENT))
                for event in await session.scalars(
                    select(HistoryEvent)
                    .where(HistoryEvent.event_type == NOT_FOUND_EVENT)
                    .order_by(HistoryEvent.id)
                )
            ]

    before = await _request(session_factory, followed=False)
    await _set(session_factory, before, status=WishStatus.NOT_FOUND, requested_by="sam")
    await _queued(runner, session_factory)
    assert await told_not_found() == [False]

    await store.update("hermes", {"all_requests": True})
    after = await _request(session_factory, DUNE_DE, followed=False)
    await _set(session_factory, after, status=WishStatus.NOT_FOUND, requested_by="sam")
    await _queued(runner, session_factory)

    # What was written before stays as it is: no flood of old news.
    assert await told_not_found() == [False, True]
    done = await _event(session_factory, "import.completed", "Fertig", wish_id=after)
    report = await _report(runner, adapters, done)
    assert report is not None
    assert report["text"].startswith("„Dune“ ist fertig")
    # Whether the other language will do is for the person who asked, not for the room.
    await _set(session_factory, after, status=WishStatus.NOT_FOUND, requested_by="sam")
    question = await _suggested(session_factory, after)
    assert await _report(runner, adapters, question) is None


async def test_what_an_admin_of_the_agent_cancelled_through_it_is_no_news(
    session_factory: Sessions,
    runner: NotificationRunner,
    store: SettingsStore,
    adapters: FakeAgentAdapters,
) -> None:
    async with session_factory() as session:
        session.add(
            User(
                login="alex",
                role="admin",
                chat_name="@alex:example.org",
                hermes_access=HermesAccess.ADMIN,
            )
        )
        await session.commit()
    wish_id = await _request(session_factory)

    async def cancelled(by: str) -> int:
        async with session_factory() as session:
            wish = await session.get(Wish, wish_id)
            assert wish is not None
            wish.status = WishStatus.PENDING
            await cancel_wish(session, wish, by=by)
            await session.commit()
            event = await session.scalar(
                select(HistoryEvent)
                .where(HistoryEvent.event_type == "wish.cancelled")
                .order_by(HistoryEvent.id.desc())
            )
            assert event is not None
            return event.id

    first = await cancelled("alex")
    assert await _report(runner, adapters, first) is not None
    await store.update("hermes", {"people": True})
    assert await _report(runner, adapters, await cancelled("alex")) is None
    assert await _report(runner, adapters, await cancelled("sam")) is not None
