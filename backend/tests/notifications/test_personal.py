"""Notifications per person (AP-192): occasions, ways, languages, devices, "notify me"."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.ebooks.people import ebook_event, follow
from audioarr.core.ebooks.requests import WantedEbook, create_request
from audioarr.core.history import record
from audioarr.core.notifications.personal import (
    PersonalEvent,
    Way,
    notify_flags,
    request_url,
    save_preferences,
    set_notify,
)
from audioarr.core.notifications.push import ensure_vapid_keys, vapid_subject
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.core.types import Language
from audioarr.core.wishes import approve_wish, wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    EbookRequest,
    Edition,
    HistoryEvent,
    NotificationDelivery,
    ProblemReport,
    PushSubscription,
    ReportReason,
    User,
    Wish,
)
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.notify.webpush import PushMessage, SubscriptionGoneError
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.notify import SEND_KIND, NotificationFailedError, NotificationRunner
from audioarr.jobs.registry import JobContext

from ..fakes import RAD_2

type Sessions = async_sessionmaker[AsyncSession]

P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"


@dataclass
class Push:
    endpoint: str
    message: PushMessage
    topic: str | None
    urgency: str = "normal"


@dataclass
class FakePush:
    sent: list[Push] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)
    down: bool = False

    async def send(
        self,
        endpoint: str,
        p256dh: str,
        auth: str,
        message: PushMessage,
        *,
        now: datetime,
        ttl: object = None,
        urgency: str = "normal",
        topic: str | None = None,
    ) -> None:
        if endpoint in self.gone:
            raise SubscriptionGoneError("Web Push: gone (HTTP 410)", status_code=410)
        if self.down:
            raise IntegrationUnavailableError("Web Push: not reachable")
        self.sent.append(Push(endpoint, message, topic, urgency))

    async def aclose(self) -> None:
        return None


class FakeMailer:
    def __init__(self) -> None:
        self.mails: list[tuple[list[str], str, str]] = []

    async def send_mail(self, to: list[str], subject: str, body: str) -> None:
        self.mails.append((to, subject, body))


class Fakes:
    def __init__(self) -> None:
        self.push = FakePush()
        self.mail = FakeMailer()

    def web_push(self, settings: AppSettings) -> FakePush:
        return self.push

    def mailer(self, settings: object) -> FakeMailer:
        return self.mail


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await ensure_vapid_keys(settings_store)
    await settings_store.update("notifications", {"link_url": "https://audioarr.example.org/"})
    await settings_store.update(
        "email", {"notify_requesters": True, "host": "mail.lan", "sender": "a@example.org"}
    )
    return settings_store


@pytest.fixture
def fakes() -> Fakes:
    return Fakes()


@pytest.fixture
async def runner(
    session_factory: Sessions, store: SettingsStore, fakes: Fakes
) -> NotificationRunner:
    queue = JobQueue(session_factory, JobRegistry())
    notifications = NotificationRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, fakes),
        queue=queue,
    )
    notifications.register(queue.registry)
    return notifications


async def _user(
    session_factory: Sessions,
    login: str,
    *,
    role: str = "user",
    email: str | None = None,
    devices: int = 1,
    events: set[PersonalEvent] | None = None,
    way: Way = Way.BOTH,
    language: str = "de",
    new_requests: bool = True,
    keycloak_login: datetime | None = None,
) -> int:
    async with session_factory() as session:
        user = User(login=login, role=role, email=email)
        if keycloak_login is not None:
            user.role_id, user.last_login_at = role, keycloak_login
        session.add(user)
        await session.flush()
        for number in range(devices):
            session.add(
                PushSubscription(
                    user_id=user.id,
                    endpoint=f"https://fcm.googleapis.com/fcm/send/{login}-{number}",
                    p256dh=P256DH,
                    auth=AUTH,
                )
            )
        if events is not None:
            await save_preferences(
                session, user, events=events, way=way, new_requests=new_requests, language=language
            )
        await session.commit()
        return user.id


async def _wish(
    session_factory: Sessions, *, requested_by: str, needs_approval: bool = False
) -> int:
    async with session_factory() as session:
        edition = await add_edition(session, RAD_2)
        book = await session.get_one(Book, edition.book_id)
        wish = await wish_book(
            session, book, requested_by=requested_by, needs_approval=needs_approval
        )
        await session.commit()
        return wish.id


async def _event(
    session_factory: Sessions, event_type: str, message: str = "", **refs: object
) -> int:
    async with session_factory() as session:
        event = record(session, event_type, message, **refs)  # type: ignore[arg-type]
        await session.commit()
        return event.id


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


async def test_the_requester_gets_a_push_and_a_mail_by_default(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma", email="oma@example.org")
    wish_id = await _wish(session_factory, requested_by="oma")
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)

    assert await _send(runner, event_id) == {"sent": 2}

    [push] = fakes.push.sent
    assert push.endpoint == "https://fcm.googleapis.com/fcm/send/oma-0"
    assert push.message.title == "„Die Jagd beginnt“ ist da"
    assert push.message.body.startswith(
        "Dein Wunsch „Die Jagd beginnt“ ist jetzt in Audiobookshelf"
    )
    # Users of the request app can only open its pages: the page of the book.
    assert push.message.url == "https://audioarr.example.org/app/books/B0RAD00002"
    assert push.message.tag == f"audioarr-wish-{wish_id}"
    assert push.topic == f"wish-{wish_id}"
    [(to, subject, body)] = fakes.mail.mails
    assert to == ["oma@example.org"]
    assert subject == "AudioARR: „Die Jagd beginnt“ ist da"
    assert "https://audioarr.example.org/app/profile/notifications" in body
    rows = await _deliveries(session_factory)
    assert {(row.channel, row.status) for row in rows} == {("push", "sent"), ("email", "sent")}
    async with session_factory() as session:
        device = await session.scalar(select(PushSubscription))
        assert device is not None and device.last_success_at is not None


async def test_downloading_is_off_unless_chosen(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    oma = await _user(session_factory, "oma")
    wish_id = await _wish(session_factory, requested_by="oma")
    event_id = await _event(session_factory, "release.grabbed", "geladen", wish_id=wish_id)
    await _send(runner, event_id)
    assert fakes.push.sent == []

    async with session_factory() as session:
        await save_preferences(
            session,
            await session.get_one(User, oma),
            events={PersonalEvent.DOWNLOADING},
            way=Way.PUSH,
            new_requests=False,
            language="de",
        )
        await session.commit()
    event_id = await _event(session_factory, "release.grabbed", "geladen", wish_id=wish_id)
    await _send(runner, event_id)
    [push] = fakes.push.sent
    assert push.message.title == "Wird geladen: „Die Jagd beginnt“"
    assert fakes.mail.mails == []


async def test_english_and_only_by_mail(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(
        session_factory,
        "anna",
        email="anna@example.org",
        events={PersonalEvent.REJECTED},
        way=Way.EMAIL,
        language="en",
    )
    wish_id = await _wish(session_factory, requested_by="anna")
    event_id = await _event(
        session_factory, "wish.rejected", "Abgelehnt: Nur gekürzt", wish_id=wish_id
    )

    await _send(runner, event_id)

    assert fakes.push.sent == []
    [(_, subject, body)] = fakes.mail.mails
    assert subject == "AudioARR: Request declined: “Die Jagd beginnt”"
    assert body.startswith("Hi anna,\n\nyour request “Die Jagd beginnt” was declined.")
    assert "Reason: Nur gekürzt" in body


async def test_notify_me_mutes_the_requester_and_lets_others_follow(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    oma = await _user(session_factory, "oma")
    opa = await _user(session_factory, "opa")
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        await set_notify(session, await session.get_one(User, oma), wish, notify=False)
        await set_notify(session, await session.get_one(User, opa), wish, notify=True)
        await approve_wish(session, wish, by="alex")
        await session.commit()
        flags = await notify_flags(session, await session.get_one(User, oma), [wish])
        assert flags == {wish_id: False}
        flags = await notify_flags(session, await session.get_one(User, opa), [wish])
        assert flags == {wish_id: True}
        event_id = await session.scalar(
            select(HistoryEvent.id).where(HistoryEvent.event_type == "wish.approved")
        )
    assert event_id is not None

    await _send(runner, event_id)

    [push] = fakes.push.sent
    assert push.endpoint.endswith("/opa-0")
    assert push.message.body.startswith("Der Wunsch „Die Jagd beginnt“ wurde freigegeben.")


async def test_admins_hear_nothing_personal_until_they_choose(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", role="admin", email="alex@example.org")
    wish_id = await _wish(session_factory, requested_by="alex")
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)
    await _send(runner, event_id)
    assert fakes.push.sent == [] and fakes.mail.mails == []

    async with session_factory() as session:
        admin = await session.scalar(select(User).where(User.login == "alex"))
        assert admin is not None
        await save_preferences(
            session,
            admin,
            events={PersonalEvent.AVAILABLE},
            way=Way.PUSH,
            new_requests=True,
            language="de",
        )
        await session.commit()
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)
    await _send(runner, event_id)
    assert len(fakes.push.sent) == 1 and fakes.mail.mails == []
    assert fakes.push.sent[0].message.url == f"https://audioarr.example.org/wishes/{wish_id}"


async def test_people_who_approve_get_a_push_for_new_requests(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", role="admin")
    await _user(session_factory, "chef", role="admin", new_requests=False, events=set())
    await _user(session_factory, "oma")
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        [created] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.wish_id == wish_id)
        )

    await _send(runner, created.id)

    [push] = fakes.push.sent
    assert push.endpoint.endswith("/alex-0")
    assert push.message.title == "Neue Anfrage: „Die Jagd beginnt“"
    assert push.message.body == "„Die Jagd beginnt“, angefragt von oma, wartet auf Freigabe."
    assert push.message.url == f"https://audioarr.example.org/wishes/{wish_id}"

    # With the roles of AP-180 the own event counts, and the first one is not sent twice.
    fakes.push.sent.clear()
    await _event(session_factory, "wish.awaiting_approval", "wartet", wish_id=wish_id)
    await _send(runner, created.id)
    assert fakes.push.sent == []


async def test_approvers_by_role_get_new_requests_too(
    runner: NotificationRunner,
    session_factory: Sessions,
    store: SettingsStore,
    fakes: Fakes,
) -> None:
    """With the roles of AP-180: whoever may manage requests approves, admins or not."""
    await store.update(
        "roles",
        {
            "configured": True,
            "mappings": [{"source": "group", "value": "familie", "role": "user"}],
            "default_role": None,
        },
    )
    await _user(session_factory, "alex", role="admin")
    await _user(session_factory, "papa")
    await _user(session_factory, "oma")
    async with session_factory() as session:
        papa = await session.scalar(select(User).where(User.login == "papa"))
        assert papa is not None
        papa.role_id = "approver"
        await session.commit()
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        [created] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.wish_id == wish_id)
        )

    await _send(runner, created.id)

    assert sorted(push.endpoint.rsplit("/", 1)[1] for push in fakes.push.sent) == [
        "alex-0",
        "papa-0",
    ]
    # Approving happens in the admin area, which approvers may open, so they land there too.
    urls = {push.endpoint.rsplit("/", 1)[1]: push.message.url for push in fakes.push.sent}
    assert urls["papa-0"] == f"https://audioarr.example.org/wishes/{wish_id}"


def test_links_lead_book_requests_to_the_book_page() -> None:
    """In the request app the page of the book (``/app/books/{asin}``), with the pinned
    edition first; without an ASIN the request."""
    base = "https://audioarr.example.org"

    def editions() -> list[Edition]:
        """Every book its own editions; the longer one ranks first."""
        return [
            Edition(asin="B0RAD00099", runtime_minutes=600),
            Edition(asin="B0RAD00002", runtime_minutes=900),
        ]

    book = Wish(id=7, book=Book(editions=editions()))
    pinned = editions()
    chosen = Wish(id=8, book=Book(editions=pinned), edition=pinned[0])
    no_asin = Wish(id=9, book=Book(editions=[Edition(asin=None)]))
    series = Wish(id=10, book=None)

    assert request_url(base, book, app=True) == f"{base}/app/books/B0RAD00002"
    assert request_url(base, chosen, app=True) == f"{base}/app/books/B0RAD00099"
    assert request_url(base, no_asin, app=True) == f"{base}/app/requests/9"
    assert request_url(base, series, app=True) == f"{base}/app/requests/10"
    assert request_url(base, book) == f"{base}/wishes/7"
    assert request_url("", book, app=True) is None


async def test_watchlist_and_problem_replies_go_to_the_named_people(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma")
    await _user(session_factory, "opa")
    async with session_factory() as session:
        edition = await add_edition(session, RAD_2)
        book_id = edition.book_id
        await session.commit()
    event_id = await _event(
        session_factory,
        "watchlist.released",
        "erschienen",
        book_id=book_id,
        data={"logins": ["opa"]},
    )

    await _send(runner, event_id)

    [push] = fakes.push.sent
    assert push.endpoint.endswith("/opa-0")
    assert push.message.title == "Erschienen: „Die Jagd beginnt“"


async def test_answers_to_a_problem_report_link_to_the_report(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma")
    async with session_factory() as session:
        edition = await add_edition(session, RAD_2)
        book_id = edition.book_id
        await session.commit()
    replied = await _event(
        session_factory,
        "report.replied",
        "Antwort",
        book_id=book_id,
        data={"report_id": 7, "logins": ["oma"], "reply": "Schaue ich mir an."},
    )
    resolved = await _event(
        session_factory,
        "report.resolved",
        "erledigt",
        book_id=book_id,
        data={"report_id": 7, "logins": ["oma"], "reply": ""},
    )

    await _send(runner, replied)
    await _send(runner, resolved)

    first, second = fakes.push.sent
    assert first.message.title == "Antwort auf deine Meldung: „Die Jagd beginnt“"
    assert first.message.url == "https://audioarr.example.org/app/reports/7"
    assert (
        first.message.body == "Ein Admin hat auf deine Meldung zu „Die Jagd beginnt“ geantwortet."
    )
    assert first.message.tag == second.message.tag == "audioarr-report-7"
    assert second.message.title == "Meldung erledigt: „Die Jagd beginnt“"
    assert second.message.body == "Deine Meldung zu „Die Jagd beginnt“ ist erledigt."


async def test_the_reporter_following_a_replacement_gets_the_link_to_the_report(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    oma = await _user(session_factory, "oma")
    wish_id = await _wish(session_factory, requested_by="alex")
    async with session_factory() as session:
        wish = await session.get_one(Wish, wish_id)
        assert wish.book_id is not None
        report = ProblemReport(
            book_id=wish.book_id,
            title="Die Jagd beginnt",
            reason=ReportReason.BROKEN_FILE,
            reported_by="oma",
            replacement_wish_id=wish_id,
        )
        session.add(report)
        await set_notify(session, await session.get_one(User, oma), wish, notify=True)
        await session.commit()
        report_id = report.id
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)

    await _send(runner, event_id)

    [push] = fakes.push.sent
    assert push.endpoint.endswith("/oma-0")
    assert push.message.url == f"https://audioarr.example.org/app/reports/{report_id}"


async def test_a_device_that_is_gone_is_removed(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma", devices=2)
    fakes.push.gone.add("https://fcm.googleapis.com/fcm/send/oma-0")
    wish_id = await _wish(session_factory, requested_by="oma")
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)

    assert await _send(runner, event_id) == {"sent": 1}

    async with session_factory() as session:
        endpoints = list(await session.scalars(select(PushSubscription.endpoint)))
    assert endpoints == ["https://fcm.googleapis.com/fcm/send/oma-1"]
    rows = await _deliveries(session_factory)
    assert sorted(row.status for row in rows) == ["gone", "sent"]


async def test_an_unreachable_push_service_is_retried(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma")
    fakes.push.down = True
    wish_id = await _wish(session_factory, requested_by="oma")
    event_id = await _event(session_factory, "import.completed", "da", wish_id=wish_id)

    with pytest.raises(NotificationFailedError):
        await _send(runner, event_id)
    async with session_factory() as session:
        device = await session.scalar(select(PushSubscription))
        assert device is not None and device.last_error == "Web Push: not reachable"

    fakes.push.down = False
    assert await _send(runner, event_id) == {"sent": 1}


async def test_the_contact_for_push_services(store: SettingsStore) -> None:
    assert vapid_subject(store.current) == "https://audioarr.example.org"
    await store.update("notifications", {"link_url": "http://audioarr.lan"})
    assert vapid_subject(store.current) == "mailto:a@example.org"
    keys = await ensure_vapid_keys(store)
    assert (await ensure_vapid_keys(store)).public_key == keys.public_key


async def test_a_question_goes_to_the_person_who_asked(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma", email="oma@example.org")
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    data = {
        "question_id": 7,
        "reason": "abridged_only",
        "params": {"runtime_minutes": 360},
        "text": None,
        "logins": ["oma"],
    }
    event_id = await _event(session_factory, "wish.asked", "Rückfrage", wish_id=wish_id, data=data)

    assert await _send(runner, event_id) == {"sent": 2}

    [push] = fakes.push.sent
    assert push.message.title == "Frage an dich: „Die Jagd beginnt“"
    assert push.message.body == (
        "Ungekürzt gibt es „Die Jagd beginnt“ noch nicht. "
        "Ist die gekürzte Fassung (6 Std.) auch okay?"
    )
    assert push.message.tag == "audioarr-question-7"
    [(_, subject, body)] = fakes.mail.mails
    assert subject == "AudioARR: Frage an dich: „Die Jagd beginnt“"
    assert "Antworten kannst du mit einem Tippen in AudioARR." in body

    reminder = await _event(
        session_factory, "wish.question_reminded", "", wish_id=wish_id, data=data
    )
    await _send(runner, reminder)
    assert fakes.push.sent[-1].message.title == "Noch offen: Frage zu „Die Jagd beginnt“"
    assert fakes.push.sent[-1].message.tag == "audioarr-question-7"


async def test_what_follows_from_a_question_sends_nothing_more(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "oma", email="oma@example.org")
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    for event_type, data in (
        ("wish.rejected", {"question_id": 3}),
        ("wish.approved", {"question_id": 3, "by_answer": True}),
        ("wish.found_in_library", {"by_question": 3}),
    ):
        event_id = await _event(session_factory, event_type, "", wish_id=wish_id, data=data)
        await _send(runner, event_id)

    assert fakes.push.sent == []
    assert fakes.mail.mails == []


async def _ebook(
    session_factory: Sessions, *, requested_by: str = "alex", abs_item_id: str | None = None
) -> int:
    async with session_factory() as session:
        request = await create_request(
            session,
            WantedEbook(title="Dune", authors=["Frank Herbert"], language=Language.DE),
            requested_by=requested_by,
            needs_approval=True,
        )
        request.abs_item_id = abs_item_id
        await session.commit()
        return request.id


async def _ebook_event(
    session_factory: Sessions,
    request_id: int,
    event_type: str,
    *,
    by: str | None = None,
    **data: object,
) -> int:
    async with session_factory() as session:
        request = await session.get_one(EbookRequest, request_id)
        event = await ebook_event(session, event_type, "x", request, by=by, data=data)
        await session.commit()
        return event.id


async def test_everyone_who_asked_for_an_ebook_hears_that_it_is_there(
    runner: NotificationRunner, store: SettingsStore, session_factory: Sessions, fakes: Fakes
) -> None:
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.lan", "token": "t", "public_url": "https://books.example.org"},
    )
    await _user(session_factory, "alex", email="alex@example.org")
    await _user(session_factory, "sam", events={PersonalEvent.AVAILABLE}, language="en")
    await _user(session_factory, "kim", events={PersonalEvent.REJECTED})
    request_id = await _ebook(session_factory, abs_item_id="li-1")
    async with session_factory() as session:
        request = await session.get_one(EbookRequest, request_id)
        assert await follow(session, request, "sam")
        assert await follow(session, request, "kim")
        await session.commit()

    await _send(runner, await _ebook_event(session_factory, request_id, "ebook.available"))

    pushes = {push.endpoint.rsplit("/", 1)[1]: push.message for push in fakes.push.sent}
    assert set(pushes) == {"alex-0", "sam-0"}
    assert pushes["alex-0"].title == "E-Book „Dune“ ist da"
    assert pushes["alex-0"].body == (
        "Das E-Book „Dune“ ist jetzt in Audiobookshelf und kann dort gelesen werden."
    )
    assert pushes["alex-0"].url == "https://audioarr.example.org/app/mine"
    assert pushes["alex-0"].tag == f"audioarr-ebook-{request_id}"
    assert pushes["sam-0"].title == "E-book “Dune” is available"
    [(to, subject, body)] = fakes.mail.mails
    assert to == ["alex@example.org"]
    assert subject == "AudioARR: E-Book „Dune“ ist da"
    link = "https://books.example.org/audiobookshelf/item/li-1"
    assert f"In Audiobookshelf öffnen: {link}" in body


async def test_an_ebook_without_an_entry_in_audiobookshelf_promises_no_link(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", email="alex@example.org")
    request_id = await _ebook(session_factory)

    await _send(runner, await _ebook_event(session_factory, request_id, "ebook.available"))

    assert fakes.push.sent[0].message.body == "Das E-Book „Dune“ ist jetzt da."
    assert "Audiobookshelf" not in fakes.mail.mails[0][2]


async def test_the_decision_about_an_ebook_reaches_the_person(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", email="alex@example.org")
    request_id = await _ebook(session_factory)

    for event_type, data in (
        ("ebook.approved", {}),
        ("ebook.grabbed", {"release_id": 1}),
        ("ebook.rejected", {"reason": "Gibt es schon als Hörbuch"}),
    ):
        event_id = await _ebook_event(session_factory, request_id, event_type, by="chef", **data)
        await _send(runner, event_id)

    # "Wird geladen" is off until someone chooses it.
    assert [push.message.title for push in fakes.push.sent] == [
        "E-Book freigegeben: „Dune“",
        "E-Book abgelehnt: „Dune“",
    ]
    assert "Grund: Gibt es schon als Hörbuch" in fakes.mail.mails[1][2]


async def test_nobody_gets_a_message_about_what_they_did_or_as_silent_admin(
    runner: NotificationRunner, session_factory: Sessions, fakes: Fakes
) -> None:
    await _user(session_factory, "alex")
    await _user(session_factory, "chef", role="admin")
    request_id = await _ebook(session_factory)
    async with session_factory() as session:
        await follow(session, await session.get_one(EbookRequest, request_id), "chef")
        await session.commit()

    event_id = await _ebook_event(session_factory, request_id, "ebook.approved", by="alex")
    await _send(runner, event_id)
    assert fakes.push.sent == []

    await _send(runner, await _ebook_event(session_factory, request_id, "ebook.available"))
    assert [push.endpoint.rsplit("/", 1)[1] for push in fakes.push.sent] == ["alex-0"]


# --- Web Push for the admins (section ``admin_push``) -------------------------------------------


async def test_admins_get_their_messages_on_their_devices(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", role="admin", devices=2)
    await _user(session_factory, "oma")
    down = await _event(
        session_factory,
        "service.down",
        "Prowlarr ist nicht erreichbar",
        data={"service": "prowlarr", "state": "down"},
    )
    assert await _send(runner, down) == {"sent": 0}  # off until someone switches it on

    await store.update("admin_push", {"enabled": True})
    assert await _send(runner, down) == {"sent": 2}

    assert [push.endpoint.rsplit("/", 1)[1] for push in fakes.push.sent] == ["alex-0", "alex-1"]
    push = fakes.push.sent[0]
    assert push.message == PushMessage(
        title="Dienst ausgefallen",
        body="Prowlarr ist nicht erreichbar",
        url="/system",
        tag=f"audioarr-history-{down}",
    )
    assert push.urgency == "high"
    assert [row.recipient for row in await _deliveries(session_factory)] == [
        "admins:alex:1",
        "admins:alex:2",
    ]


async def test_an_admin_from_keycloak_hears_only_after_a_recent_login(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore, fakes: Fakes
) -> None:
    """Whoever lost the role in Keycloak never comes back to have it taken away here."""
    await store.update("admin_push", {"enabled": True})
    now = utcnow()
    await _user(session_factory, "alex", role="admin", keycloak_login=now - timedelta(days=29))
    await _user(session_factory, "sam", role="admin", keycloak_login=now - timedelta(days=31))
    failed = await _event(session_factory, "import.failed", "Import fehlgeschlagen")

    await _send(runner, failed)

    assert [push.endpoint.rsplit("/", 1)[1] for push in fakes.push.sent] == ["alex-0"]


async def test_a_device_gets_one_message_about_one_event(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore, fakes: Fakes
) -> None:
    """``alex`` is told about new requests personally; ``chef`` switched that off."""
    await store.update("admin_push", {"enabled": True})
    await _user(session_factory, "alex", role="admin")
    await _user(session_factory, "chef", role="admin", new_requests=False, events=set())
    wish_id = await _wish(session_factory, requested_by="oma", needs_approval=True)
    async with session_factory() as session:
        [created] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.wish_id == wish_id)
        )

    await _send(runner, created.id)

    titles = {push.endpoint.rsplit("/", 1)[1]: push.message.title for push in fakes.push.sent}
    assert titles == {
        "alex-0": "Neue Anfrage: „Die Jagd beginnt“",
        "chef-0": "Wunsch wartet auf Freigabe",
    }


async def test_the_devices_of_the_admins_follow_the_choice_of_the_channel(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", role="admin")
    await store.update("admin_push", {"enabled": True, "groups": ["report"]})
    failed = await _event(session_factory, "import.failed", "Import fehlgeschlagen")
    report = await _event(
        session_factory, "report.created", "Kapitel fehlen", data={"report_id": 4}
    )

    await _send(runner, failed)
    await _send(runner, report)

    [push] = fakes.push.sent
    assert push.message.title == "Problem gemeldet"
    assert push.message.url == "/reports/4"


async def test_a_device_of_an_admin_that_is_gone_is_removed(
    runner: NotificationRunner, session_factory: Sessions, store: SettingsStore, fakes: Fakes
) -> None:
    await _user(session_factory, "alex", role="admin")
    await store.update("admin_push", {"enabled": True})
    fakes.push.gone.add("https://fcm.googleapis.com/fcm/send/alex-0")
    failed = await _event(session_factory, "import.failed", "Import fehlgeschlagen")

    assert await _send(runner, failed) == {"sent": 0}

    async with session_factory() as session:
        assert await session.scalar(select(PushSubscription)) is None
    [row] = await _deliveries(session_factory)
    assert row.status == "gone"
