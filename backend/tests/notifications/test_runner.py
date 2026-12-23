import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.history import record
from audioarr.core.settings import (
    EmailSettings,
    MatrixSettings,
    NtfySettings,
    SettingsStore,
    WebhookSettings,
)
from audioarr.core.undo import UNDO_GRACE, note_created, undo_request
from audioarr.core.wishes import NO_OPTIONS, WishOptions, approve_wish, reject_wish, wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    HistoryEvent,
    Job,
    JobStatus,
    LibraryItem,
    NotificationDelivery,
    User,
    Wish,
    WishFollower,
    WishStatus,
)
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.notify.base import Category, Notification
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.notify import (
    JOB_FAILURE_LAG,
    SEND_KIND,
    NotificationFailedError,
    NotificationRunner,
)
from audioarr.jobs.registry import JobContext

from ..fakes import RAD_2

type Sessions = async_sessionmaker[AsyncSession]


class FakeNotifier:
    def __init__(self, name: str) -> None:
        self.name = name
        self.sent: list[Notification] = []
        self.fail = False

    async def send(self, notification: Notification) -> None:
        if self.fail:
            raise IntegrationUnavailableError(f"{self.name}: not reachable")
        self.sent.append(notification)

    async def aclose(self) -> None:
        return None


class FakeMailer:
    def __init__(self) -> None:
        self.mails: list[tuple[list[str], str, str]] = []

    async def send_mail(self, to: list[str], subject: str, body: str) -> None:
        self.mails.append((to, subject, body))


class FakeNotifyAdapters:
    def __init__(self) -> None:
        self.ntfy_channel = FakeNotifier("ntfy")
        self.matrix_channel = FakeNotifier("Matrix")
        self.webhook_channel = FakeNotifier("Webhook")
        self.fake_mailer = FakeMailer()

    def ntfy(self, settings: NtfySettings) -> FakeNotifier:
        if not settings.topic:
            raise NotConfiguredError("ntfy", ["topic"])
        return self.ntfy_channel

    def matrix(self, settings: MatrixSettings) -> FakeNotifier:
        return self.matrix_channel

    def webhook(self, settings: WebhookSettings) -> FakeNotifier:
        return self.webhook_channel

    def mailer(self, settings: EmailSettings) -> FakeMailer:
        if not settings.host:
            raise NotConfiguredError("E-mail", ["host"])
        return self.fake_mailer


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
    await settings_store.update("ntfy", {"enabled": True, "topic": "audioarr"})
    await settings_store.update("notifications", {"link_url": "https://audioarr.example.org/"})
    return settings_store


@pytest.fixture
def adapters() -> FakeNotifyAdapters:
    return FakeNotifyAdapters()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def queue(session_factory: Sessions) -> JobQueue:
    return JobQueue(session_factory, JobRegistry())


@pytest.fixture
async def runner(
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
    queue: JobQueue,
    clock: Clock,
) -> NotificationRunner:
    notifications = NotificationRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        queue=queue,
        clock=clock,
    )
    notifications.register(queue.registry)
    await notifications.collect()  # first run: only remembers where the history ends
    return notifications


async def _event(session_factory: Sessions, event_type: str, message: str, **refs: object) -> int:
    async with session_factory() as session:
        event = record(session, event_type, message, **refs)  # type: ignore[arg-type]
        await session.commit()
        return event.id


async def _queued(session_factory: Sessions) -> list[Job]:
    async with session_factory() as session:
        return list(
            await session.scalars(select(Job).where(Job.kind == SEND_KIND).order_by(Job.id))
        )


async def _send(runner: NotificationRunner, history_id: int) -> object:
    return await runner.send(
        JobContext(
            job_id=1, kind=SEND_KIND, payload={"history_id": history_id}, attempt=1, max_attempts=5
        )
    )


async def _deliveries(session_factory: Sessions) -> list[NotificationDelivery]:
    async with session_factory() as session:
        return list(
            await session.scalars(select(NotificationDelivery).order_by(NotificationDelivery.id))
        )


async def _wish(
    session_factory: Sessions,
    *,
    requested_by: str | None = None,
    needs_approval: bool = False,
    options: WishOptions = NO_OPTIONS,
) -> int:
    async with session_factory() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get(Book, edition.book_id)
        assert book is not None
        wish = await wish_book(
            session,
            book,
            requested_by=requested_by,
            needs_approval=needs_approval,
            options=options,
        )
        await session.commit()
        return wish.id


async def _user(session_factory: Sessions, login: str, *, email: str | None, role: str) -> None:
    async with session_factory() as session:
        session.add(User(login=login, email=email, role=role))
        await session.commit()


async def test_events_before_the_first_run_are_never_sent(
    session_factory: Sessions, store: SettingsStore, adapters: FakeNotifyAdapters, queue: JobQueue
) -> None:
    await _event(session_factory, "import.failed", "Import fehlgeschlagen: alt")
    notifications = NotificationRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, adapters),
        queue=queue,
    )

    assert await notifications.collect() == 0
    assert await notifications.collect() == 0
    assert await _queued(session_factory) == []


async def test_a_wanted_event_is_queued_once(
    runner: NotificationRunner, session_factory: Sessions
) -> None:
    event_id = await _event(session_factory, "import.failed", "Import fehlgeschlagen: kaputt")
    await _event(session_factory, "wish.cancelled", "Abgebrochen")  # not reported

    assert await runner.collect() == 1
    assert await runner.collect() == 0
    [job] = await _queued(session_factory)
    assert job.payload == {"history_id": event_id}


async def test_a_request_that_can_be_taken_back_is_told_about_later(
    runner: NotificationRunner, session_factory: Sessions
) -> None:
    """``undoable``: the messages about the request wait for ``UNDO_GRACE``; taken back in
    the meantime, its event is gone and nothing is sent."""
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        await note_created(session, wish_id, {"undoable": True})
        await session.commit()
        created = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.created")
        )
        assert created is not None
    failed = await _event(session_factory, "import.failed", "Import fehlgeschlagen: kaputt")

    assert await runner.collect() == 2

    run_at = {job.payload["history_id"]: job.run_at for job in await _queued(session_factory)}
    assert run_at[created.id] == created.occurred_at + UNDO_GRACE
    assert run_at[failed] <= utcnow()
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await undo_request(session, wish, by="oma", now=utcnow())
        await session.commit()
    assert await _send(runner, created.id) == {"skipped": "event gone"}


async def test_nothing_is_queued_without_a_channel(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("ntfy", {"enabled": False})
    await _event(session_factory, "import.failed", "Import fehlgeschlagen")

    assert await runner.collect() == 0


async def test_what_no_channel_chose_is_not_queued(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("ntfy", {"groups": ["service"]})
    await _event(session_factory, "import.failed", "Import fehlgeschlagen")
    await _event(session_factory, "release.grabbed", "Download gestartet")

    assert await runner.collect() == 0

    # A channel that is off counts for nothing, whatever it chose.
    await store.update("matrix", {"enabled": False, "groups": ["error"]})
    await _event(session_factory, "import.failed", "Import fehlgeschlagen")
    assert await runner.collect() == 0


async def test_each_channel_gets_the_groups_it_chose(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
) -> None:
    await store.update("ntfy", {"groups": ["service", "error"]})
    await store.update("matrix", {"enabled": True, "groups": ["available", "error"]})
    down = await _event(
        session_factory,
        "service.down",
        "Prowlarr lässt AudioARR nicht herein",
        data={"service": "prowlarr", "state": "refused"},
    )
    failed = await _event(session_factory, "import.failed", "Import fehlgeschlagen: kein Audio")

    assert await _send(runner, down) == {"sent": 1}
    assert await _send(runner, failed) == {"sent": 2}

    assert [note.title for note in adapters.ntfy_channel.sent] == [
        "Dienst ausgefallen",
        "Import fehlgeschlagen",
    ]
    assert [note.title for note in adapters.matrix_channel.sent] == ["Import fehlgeschlagen"]
    outage = adapters.ntfy_channel.sent[0]
    assert outage.category is Category.SERVICE
    assert outage.link == ("https://audioarr.example.org/settings/connections#prowlarr-title"), (
        "a refused access is put right in the settings"
    )


async def test_a_service_that_does_not_answer_links_to_the_system_page(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeNotifyAdapters
) -> None:
    down = await _event(
        session_factory,
        "service.down",
        "Prowlarr ist nicht erreichbar",
        data={"service": "prowlarr", "state": "down"},
    )

    await _send(runner, down)

    [note] = adapters.ntfy_channel.sent
    assert note.link == "https://audioarr.example.org/system"
    assert note.path == "/system"


async def test_a_download_that_needs_a_person_says_which_book(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeNotifyAdapters
) -> None:
    wish_id = await _wish(session_factory)
    event_id = await _event(
        session_factory,
        "wish.needs_attention",
        "qBittorrent meldet einen Fehler: Platte voll",
        wish_id=wish_id,
    )

    await _send(runner, event_id)

    [note] = adapters.ntfy_channel.sent
    assert note.title == "Wunsch braucht einen Eingriff"
    assert note.message.startswith("„Die Jagd beginnt“: qBittorrent meldet einen Fehler: Platte")
    assert note.category is Category.ATTENTION


async def test_sending_reaches_every_channel_and_is_logged(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
) -> None:
    await store.update("matrix", {"enabled": True})
    wish_id = await _wish(session_factory)
    event_id = await _event(
        session_factory, "import.completed", "In der Bibliothek: Rad", wish_id=wish_id
    )

    assert await _send(runner, event_id) == {"sent": 2}

    [note] = adapters.ntfy_channel.sent
    assert note.title == "Hörbuch verfügbar"
    assert note.message == "In der Bibliothek: Rad"
    assert note.category is Category.AVAILABLE
    assert note.link == f"https://audioarr.example.org/wishes/{wish_id}"
    assert note.key == f"audioarr-history-{event_id}"
    assert adapters.matrix_channel.sent == [note]
    rows = await _deliveries(session_factory)
    assert {(row.channel, row.recipient, row.status) for row in rows} == {
        ("ntfy", "admins", "sent"),
        ("matrix", "admins", "sent"),
    }


async def test_a_retry_only_sends_what_did_not_arrive(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
) -> None:
    await store.update("webhook", {"enabled": True})
    adapters.webhook_channel.fail = True
    event_id = await _event(session_factory, "import.failed", "Import fehlgeschlagen: x")

    with pytest.raises(NotificationFailedError, match="1 von 2"):
        await _send(runner, event_id)
    failed = [row for row in await _deliveries(session_factory) if row.status == "failed"]
    assert [(row.channel, row.error) for row in failed] == [("webhook", "Webhook: not reachable")]

    adapters.webhook_channel.fail = False
    assert await _send(runner, event_id) == {"sent": 1}
    assert len(adapters.ntfy_channel.sent) == 1, "ntfy got it the first time"
    assert len(adapters.webhook_channel.sent) == 1
    rows = await _deliveries(session_factory)
    assert {row.status for row in rows} == {"sent"}
    assert next(row for row in rows if row.channel == "webhook").attempts == 2


async def test_a_channel_that_is_not_filled_in_counts_as_failed(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore
) -> None:
    await store.update("ntfy", {"topic": ""})
    event_id = await _event(session_factory, "import.failed", "kaputt")

    with pytest.raises(NotificationFailedError):
        await _send(runner, event_id)
    [row] = await _deliveries(session_factory)
    assert row.error == "ntfy ist nicht eingerichtet, es fehlt: topic"


async def test_a_wish_awaiting_approval_asks_the_admins(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeNotifyAdapters
) -> None:
    await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.created")
        )
        assert event is not None

    await runner.collect()
    await _send(runner, event.id)

    [note] = adapters.ntfy_channel.sent
    assert note.title == "Wunsch wartet auf Freigabe"
    assert note.category is Category.APPROVAL
    assert note.message.endswith("(von oma)")


async def test_the_note_of_a_request_reaches_the_admins(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeNotifyAdapters
) -> None:
    await _wish(
        session_factory,
        requested_by="oma",
        needs_approval=True,
        options=WishOptions(note="Bitte mit\nRufus Beck.", narrator="Rufus Beck"),
    )
    async with session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.created")
        )
        assert event is not None

    await runner.collect()
    await _send(runner, event.id)

    [note] = adapters.ntfy_channel.sent
    assert note.message == (
        "Gewünscht: Die Jagd beginnt, Sprecher Rufus Beck (von oma). "
        "Hinweis: „Bitte mit Rufus Beck.“"
    )


async def test_an_admins_own_wish_is_only_activity(
    runner: NotificationRunner, session_factory: Sessions, adapters: FakeNotifyAdapters
) -> None:
    await _wish(session_factory, requested_by="alex")
    async with session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.created")
        )
        assert event is not None

    assert await _send(runner, event.id) == {"sent": 0}  # activity is off by default
    assert adapters.ntfy_channel.sent == []


async def test_people_who_wished_get_a_mail(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
) -> None:
    await store.update(
        "email",
        {"notify_requesters": True, "host": "mail.lan", "sender": "audioarr@example.org"},
    )
    await _user(session_factory, "oma", email="oma@example.org", role="user")
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await approve_wish(session, wish, by="alex")
        await session.commit()
    await store.update(
        "audiobookshelf", {"url": "http://abs:13378", "public_url": "https://abs.example.org"}
    )
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        session.add(LibraryItem(book_id=wish.book_id, path="x", abs_item_id="li-jagd"))
        await session.commit()
    await _event(session_factory, "import.completed", "In der Bibliothek", wish_id=wish_id)

    queued = await runner.collect()
    assert queued == 3  # created (attention), approved (mail), completed (admins and mail)
    for job in await _queued(session_factory):
        await _send(runner, job.payload["history_id"])

    mails = adapters.fake_mailer.mails
    assert [(to, subject) for to, subject, _ in mails] == [
        (["oma@example.org"], "AudioARR: Wunsch freigegeben: „Die Jagd beginnt“"),
        (["oma@example.org"], "AudioARR: „Die Jagd beginnt“ ist da"),
    ]
    body = mails[1][2]
    assert body.startswith("Hallo oma,")
    assert "https://audioarr.example.org/app/books/B0RAD00002" in body
    # AP-191: straight to the book in Audiobookshelf.
    assert "In Audiobookshelf öffnen: https://abs.example.org/audiobookshelf/item/li-jagd" in body
    assert "audiobookshelf/item" not in mails[0][2]
    rows = await _deliveries(session_factory)
    assert ("email", "oma") in {(row.channel, row.recipient) for row in rows}


@pytest.mark.parametrize("may_request", [True, False])
async def test_who_cannot_open_the_book_in_audiobookshelf_is_told_to_unlock_it(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
    may_request: bool,
) -> None:
    """Each person sees only their own books: Ben follows Oma's request, but without the right
    to request that does not show it to him (core/library/request_tags.py)."""
    await store.update(
        "email",
        {"notify_requesters": True, "host": "mail.lan", "sender": "audioarr@example.org"},
    )
    await store.update(
        "audiobookshelf",
        {
            "url": "http://abs:13378",
            "public_url": "https://abs.example.org",
            "only_own_books": True,
        },
    )
    await _user(session_factory, "oma", email="oma@example.org", role="user")
    wish_id = await _wish(session_factory, requested_by="oma")
    async with session_factory() as session:
        ben = User(
            login="ben",
            email="ben@example.org",
            role="user",
            abs_limited_tag="Angefragt von ben",
            permission_overrides=None if may_request else {"request": False},
        )
        session.add(ben)
        await session.flush()
        wish = await session.get_one(Wish, wish_id)
        wish.status = WishStatus.FULFILLED
        session.add(WishFollower(wish_id=wish_id, user_id=ben.id))
        session.add(LibraryItem(book_id=wish.book_id, path="x", abs_item_id="li-jagd"))
        await session.commit()
    event_id = await _event(session_factory, "import.completed", "Da", wish_id=wish_id)

    await runner.collect()
    await _send(runner, event_id)

    bodies = {to[0]: body for to, _, body in adapters.fake_mailer.mails}
    link = "In Audiobookshelf öffnen: https://abs.example.org/audiobookshelf/item/li-jagd"
    assert link in bodies["oma@example.org"]
    if may_request:
        assert link in bodies["ben@example.org"]
    else:
        assert "audiobookshelf/item" not in bodies["ben@example.org"]
        assert (
            "„Die Jagd beginnt“ ist jetzt in der Bibliothek. In Audiobookshelf siehst du es, "
            "sobald du es in AudioARR freischaltest."
        ) in bodies["ben@example.org"]


async def test_a_rejection_mail_names_the_reason(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
) -> None:
    await store.update(
        "email", {"notify_requesters": True, "host": "mail.lan", "sender": "a@example.org"}
    )
    await _user(session_factory, "oma", email="oma@example.org", role="user")
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        await reject_wish(session, wish, by="alex", reason="Gibt es nur gekürzt")
        await session.commit()
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.rejected")
        )
        assert event is not None

    await _send(runner, event.id)

    [(_, subject, body)] = adapters.fake_mailer.mails
    assert subject == "AudioARR: Wunsch abgelehnt: „Die Jagd beginnt“"
    assert "Grund: Gibt es nur gekürzt" in body


@pytest.mark.parametrize(
    ("email", "role"), [(None, "user"), ("alex@example.org", "admin")], ids=["no-mail", "admin"]
)
async def test_no_mail_without_address_or_to_admins(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    adapters: FakeNotifyAdapters,
    email: str | None,
    role: str,
) -> None:
    await store.update(
        "email", {"notify_requesters": True, "host": "mail.lan", "sender": "a@example.org"}
    )
    await _user(session_factory, "someone", email=email, role=role)
    wish_id = await _wish(session_factory, requested_by="someone")
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)

    await _send(runner, event_id)

    assert adapters.fake_mailer.mails == []


async def test_failed_jobs_become_history_events(
    runner: NotificationRunner, session_factory: Sessions, clock: Clock
) -> None:
    finished = clock.now + timedelta(seconds=1)
    async with session_factory() as session:
        session.add_all(
            [
                Job(
                    kind="library.sync",
                    status=JobStatus.FAILED,
                    attempts=3,
                    last_error="Audiobookshelf: not reachable",
                    finished_at=finished,
                ),
                Job(kind=SEND_KIND, status=JobStatus.FAILED, attempts=5, finished_at=finished),
                Job(kind="search.wish", status=JobStatus.SUCCEEDED, finished_at=finished),
            ]
        )
        await session.commit()

    await runner.collect()
    async with session_factory() as session:
        assert (
            await session.scalar(
                select(HistoryEvent).where(HistoryEvent.event_type == "job.failed")
            )
            is None
        ), "too fresh: the worker may still be writing"

    clock.now += JOB_FAILURE_LAG + timedelta(seconds=2)
    await runner.collect()
    await runner.collect()

    async with session_factory() as session:
        events = (
            await session.scalars(
                select(HistoryEvent).where(HistoryEvent.event_type == "job.failed")
            )
        ).all()
    [event] = events
    assert event.message == (
        "Aufgabe library.sync ist nach 3 Versuchen fehlgeschlagen: Audiobookshelf: not reachable"
    )
    assert event.data["kind"] == "library.sync"
    jobs = await _queued(session_factory)
    assert [job.payload for job in jobs if job.status is JobStatus.QUEUED] == [
        {"history_id": event.id}
    ]


async def test_stopping_lets_a_running_pass_finish(
    runner: NotificationRunner, session_factory: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelled inside its write, a pass would leave the database locked (CI of #59)."""
    inside = asyncio.Event()
    finished: list[bool] = []
    collect = runner.collect

    async def slow_collect() -> int:
        inside.set()
        await asyncio.sleep(0.05)
        queued = await collect()
        finished.append(True)
        return queued

    monkeypatch.setattr(runner, "collect", slow_collect)
    await runner.start()
    await inside.wait()
    await runner.stop()

    assert finished == [True]
    async with session_factory() as session:
        record(session, "test.after_stop", "Danach schreiben", actor="system")
        await asyncio.wait_for(session.commit(), 2)
