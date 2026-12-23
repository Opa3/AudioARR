"""The weekly summary: when it is due, what is in it for whom, and how it is sent."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.history import record
from audioarr.core.notifications.personal import (
    DEFAULTS,
    SummaryChoice,
    Way,
    save_preferences,
)
from audioarr.core.notifications.push import ensure_vapid_keys
from audioarr.core.notifications.summary import (
    ADMINS,
    Reader,
    Stuck,
    StuckState,
    Summary,
    Waiting,
    build_summary,
    next_slot,
    reader_of,
    render,
)
from audioarr.core.questions import ask_question
from audioarr.core.settings import AppSettings, SettingsStore, Weekday
from audioarr.core.wishes import wish_book
from audioarr.db.models import (
    Book,
    FallbackState,
    Job,
    LibraryItem,
    NotificationCursor,
    NotificationDelivery,
    NotificationPreference,
    ProblemReport,
    ProblemReportMessage,
    PushSubscription,
    QuestionReason,
    ReportReason,
    User,
    Wish,
    WishFollower,
    WishStatus,
)
from audioarr.integrations.metadata.base import EditionMetadata
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.registry import JobContext
from audioarr.jobs.summary import (
    SUMMARY_CHECK,
    SUMMARY_SEND,
    Skipped,
    SummaryFailedError,
    SummaryRunner,
)

from ..fakes import EYE, RAD_1, RAD_2, RAD_3, STANDALONE
from .test_personal import AUTH, P256DH, FakeMailer, FakePush
from .test_runner import FakeNotifier

type Sessions = async_sessionmaker[AsyncSession]

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 11, 23, 7, 0, tzinfo=UTC)
"""A Monday, 08:00 in Berlin."""


# --- When ---------------------------------------------------------------------------------


def test_the_next_slot_is_the_next_such_weekday_and_time() -> None:
    sunday_evening = datetime(2026, 11, 22, 20, 0, tzinfo=UTC)

    assert next_slot(sunday_evening, Weekday.MONDAY, "08:00", BERLIN) == NOW
    # Exactly at the time: this one is over, the next is a week away.
    assert next_slot(NOW, Weekday.MONDAY, "08:00", BERLIN) == NOW + timedelta(days=7)
    # Later on the same day.
    assert next_slot(NOW, Weekday.MONDAY, "18:30", BERLIN) == datetime(
        2026, 11, 23, 17, 30, tzinfo=UTC
    )
    assert next_slot(NOW, Weekday.SUNDAY, "09:00", BERLIN) == datetime(
        2026, 11, 29, 8, 0, tzinfo=UTC
    )


def test_the_time_is_meant_in_local_time_also_across_the_clock_change() -> None:
    # Summer time starts on 2027-03-28 in Berlin: 08:00 is 07:00 UTC before, 06:00 UTC after.
    before = datetime(2027, 3, 22, 7, 0, tzinfo=UTC)

    assert next_slot(before, Weekday.MONDAY, "08:00", BERLIN) == datetime(
        2027, 3, 29, 6, 0, tzinfo=UTC
    )


# --- What is in it ------------------------------------------------------------------------


class Library:
    """Writes books, wishes and what happened to them into the database."""

    def __init__(self, session_factory: Sessions) -> None:
        self._sessions = session_factory

    async def user(self, login: str, *, role: str = "user", email: str | None = None) -> int:
        async with self._sessions() as session:
            user = User(login=login, role=role, email=email)
            session.add(user)
            await session.commit()
            return user.id

    async def wish(
        self,
        edition: EditionMetadata,
        *,
        by: str | None,
        status: WishStatus = WishStatus.SEARCHING,
        days_old: float = 0,
        arrived_days_ago: float | None = None,
    ) -> int:
        """A wish for ``edition``; ``arrived_days_ago`` also writes that it came in."""
        async with self._sessions() as session:
            added = await add_edition(session, edition)
            book = await session.get_one(Book, added.book_id)
            wish = await wish_book(session, book, requested_by=by)
            wish.status = status
            wish.created_at = NOW - timedelta(days=days_old)
            if arrived_days_ago is not None:
                wish.status = WishStatus.FULFILLED
                event = record(session, "import.completed", "da", wish_id=wish.id, book_id=book.id)
                event.occurred_at = NOW - timedelta(days=arrived_days_ago)
            await session.commit()
            return wish.id

    async def change(self, wish_id: int, **values: object) -> None:
        async with self._sessions() as session:
            wish = await session.get_one(Wish, wish_id)
            for name, value in values.items():
                setattr(wish, name, value)
            await session.commit()

    async def report(self, *, by: str, answered_by: str | None = None) -> int:
        async with self._sessions() as session:
            report = ProblemReport(title="Ein Buch", reason=ReportReason.OTHER, reported_by=by)
            report.messages.append(ProblemReportMessage(author=by, text="kaputt"))
            if answered_by:
                report.messages.append(
                    ProblemReportMessage(author=answered_by, from_admin=True, text="schaue ich an")
                )
            session.add(report)
            await session.commit()
            return report.id


@pytest.fixture
def library(session_factory: Sessions) -> Library:
    return Library(session_factory)


def _person(login: str, user_id: int, **rights: bool) -> Reader:
    return Reader(
        login=login,
        user_id=user_id,
        admin=rights.get("admin", False),
        approves=rights.get("approves", False),
        issues=rights.get("issues", False),
    )


async def _summary(session_factory: Sessions, reader: Reader) -> Summary:
    async with session_factory() as session:
        return await build_summary(session, reader, now=NOW)


async def test_a_person_sees_their_own_new_books_first(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    await library.wish(RAD_2, by="opa", arrived_days_ago=1)
    await library.wish(RAD_3, by="oma", arrived_days_ago=9)  # before this week

    summary = await _summary(session_factory, _person("oma", oma))

    assert summary.arrived == ("Drohende Schatten",)
    assert summary.library == ("Die Jagd beginnt",)
    assert summary.stuck == ()
    assert summary.waiting.total == 0
    assert not summary.empty


async def test_a_followed_request_counts_as_the_own(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")
    wish_id = await library.wish(RAD_2, by="opa", arrived_days_ago=1)
    async with session_factory() as session:
        session.add(WishFollower(wish_id=wish_id, user_id=oma, notify=True))
        await session.commit()

    summary = await _summary(session_factory, _person("oma", oma))

    assert summary.arrived == ("Die Jagd beginnt",)
    assert summary.library == ()


async def test_a_better_release_of_a_book_that_was_there_is_not_new(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")
    wish_id = await library.wish(RAD_2, by=None, arrived_days_ago=1)
    async with session_factory() as session:
        item = LibraryItem(path="Robert Jordan/Das Rad der Zeit/2 - Die Jagd beginnt")
        session.add(item)
        await session.flush()
        (await session.get_one(Wish, wish_id)).replaces_item_id = item.id
        await session.commit()

    assert (await _summary(session_factory, _person("oma", oma))).empty
    assert (await _summary(session_factory, ADMINS)).empty


async def test_a_book_found_in_the_library_and_taken_back_is_not_new(
    library: Library, session_factory: Sessions
) -> None:
    oma = await library.user("oma")
    wish_id = await library.wish(RAD_2, by="oma", arrived_days_ago=1)
    # "Ja, jetzt hören" taken back: the request searches again.
    await library.change(wish_id, status=WishStatus.PENDING)

    assert (await _summary(session_factory, _person("oma", oma))).arrived == ()
    assert (await _summary(session_factory, ADMINS)).library == ()


async def test_what_counts_as_stuck_for_a_person(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")
    await library.wish(RAD_1, by="oma", status=WishStatus.NOT_FOUND, days_old=12)
    await library.wish(RAD_2, by="oma", status=WishStatus.SEARCHING, days_old=3)  # too fresh
    await library.wish(RAD_3, by="oma", status=WishStatus.AWAITING_APPROVAL, days_old=3)
    await library.wish(EYE, by="oma", status=WishStatus.NEEDS_ATTENTION, days_old=1)
    await library.wish(STANDALONE, by="opa", status=WishStatus.NOT_FOUND, days_old=30)

    summary = await _summary(session_factory, _person("oma", oma))

    assert summary.stuck == (
        Stuck("Drohende Schatten", StuckState.SEARCHING, 12, "oma"),
        Stuck("Die Hoffnung des Drachen", StuckState.APPROVAL, 3, "oma"),
        Stuck("The Eye of the World", StuckState.PROBLEM, 1, "oma"),
    )
    assert summary.arrived == summary.library == ()


async def test_admins_see_everything_and_what_waits_for_them(
    session_factory: Sessions, library: Library
) -> None:
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    await library.wish(RAD_2, by="opa", status=WishStatus.DOWNLOADING, days_old=8)
    await library.wish(RAD_3, by="oma", status=WishStatus.AWAITING_APPROVAL, days_old=3)
    await library.wish(EYE, by="oma", status=WishStatus.FAILED, days_old=20)
    suggested = await library.wish(STANDALONE, by="opa", status=WishStatus.NOT_FOUND, days_old=1)
    async with session_factory() as session:
        other = await add_edition(session, RAD_1)
        await session.commit()
    await library.change(
        suggested, fallback_state=FallbackState.SUGGESTED, fallback_book_id=other.book_id
    )
    await library.report(by="oma")

    summary = await _summary(session_factory, ADMINS)

    assert summary.arrived == ("Drohende Schatten",)
    assert summary.library == ()
    # What waits for a decision of theirs is counted there, not listed as stuck.
    assert summary.stuck == (Stuck("Die Jagd beginnt", StuckState.DOWNLOADING, 8, "opa"),)
    assert summary.waiting == Waiting(approvals=1, attention=1, reports=1, fallbacks=1)


async def test_approvers_and_people_who_handle_reports_see_only_their_part(
    session_factory: Sessions, library: Library
) -> None:
    tom = await library.user("tom")
    await library.wish(RAD_3, by="oma", status=WishStatus.AWAITING_APPROVAL, days_old=3)
    await library.wish(EYE, by="oma", status=WishStatus.FAILED, days_old=20)
    await library.report(by="oma")

    approver = await _summary(session_factory, _person("tom", tom, approves=True))
    helper = await _summary(session_factory, _person("tom", tom, issues=True))

    assert approver.waiting == Waiting(approvals=1)
    assert helper.waiting == Waiting(reports=1)
    assert approver.stuck == helper.stuck == ()


async def test_an_answer_to_the_own_report_waits_for_the_reporter(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")
    await library.report(by="oma", answered_by="admin")
    await library.report(by="oma")  # no answer yet
    await library.report(by="opa", answered_by="admin")

    summary = await _summary(session_factory, _person("oma", oma))

    assert summary.waiting == Waiting(replies=1)


async def test_a_question_about_the_own_request_waits_for_the_person(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")
    await library.user("opa")
    asked = await library.wish(RAD_1, by="oma", status=WishStatus.NOT_FOUND, days_old=40)
    moved_on = await library.wish(RAD_2, by="oma", status=WishStatus.NOT_FOUND, days_old=40)
    others = await library.wish(RAD_3, by="opa", status=WishStatus.NOT_FOUND, days_old=40)
    async with session_factory() as session:
        for wish_id in (asked, moved_on, others):
            wish = await session.get_one(Wish, wish_id)
            await ask_question(
                session, wish, QuestionReason.LONG_NOT_FOUND, by=None, params={"days": 40}, now=NOW
            )
        await session.commit()
    # Downloading since: the question lost its reason, the request counts as stuck again.
    await library.change(moved_on, status=WishStatus.DOWNLOADING)

    summary = await _summary(session_factory, _person("oma", oma))
    admins = await _summary(session_factory, ADMINS)

    # It waits for her answer, it does not hang.
    assert summary.waiting == Waiting(questions=1)
    assert summary.stuck == (Stuck("Die Jagd beginnt", StuckState.DOWNLOADING, 40, "oma"),)
    # For the admins neither waits: the people who asked answer.
    assert admins.waiting == Waiting()
    assert admins.stuck == summary.stuck


async def test_a_question_nobody_can_answer_leaves_the_request_stuck_for_the_admins(
    session_factory: Sessions, library: Library
) -> None:
    # Made with the API key, and by the chat agent, whose login has no row.
    wish_ids = [
        await library.wish(edition, by=login, status=WishStatus.NOT_FOUND, days_old=40)
        for edition, login in ((RAD_1, "api"), (RAD_2, "hermes"))
    ]
    async with session_factory() as session:
        for wish_id in wish_ids:
            await ask_question(
                session,
                await session.get_one(Wish, wish_id),
                QuestionReason.LONG_NOT_FOUND,
                by=None,
                params={"days": 40},
                now=NOW,
            )
        await session.commit()

    async with session_factory() as session:
        # The chat agent answers while Hermes and its reports are on.
        listening = await build_summary(session, ADMINS, now=NOW, agent="hermes")
        off = await build_summary(session, ADMINS, now=NOW)

    assert [stuck.requested_by for stuck in listening.stuck] == ["api"]
    assert sorted(str(stuck.requested_by) for stuck in off.stuck) == ["api", "hermes"]


async def test_the_rights_of_a_person_come_from_their_role(
    session_factory: Sessions, store: SettingsStore, library: Library
) -> None:
    await library.user("oma")
    await library.user("chef", role="admin")
    async with session_factory() as session:
        oma = await session.scalar(select(User).where(User.login == "oma"))
        chef = await session.scalar(select(User).where(User.login == "chef"))
        assert oma is not None and chef is not None
        reader = reader_of(oma, store.current)
        admin = reader_of(chef, store.current)

    assert (reader.admin, reader.approves, reader.issues, reader.admin_area) == (False,) * 4
    assert (admin.admin, admin.approves, admin.issues, admin.admin_area) == (True,) * 4


# --- Texts --------------------------------------------------------------------------------


def test_the_text_for_a_person() -> None:
    summary = Summary(
        arrived=("Drohende Schatten",),
        library=tuple(f"Buch {number}" for number in range(1, 11)),
        stuck=(
            Stuck("Die Jagd beginnt", StuckState.SEARCHING, 12, "oma"),
            Stuck("Elantris", StuckState.APPROVAL, 3, "oma"),
        ),
        waiting=Waiting(replies=1),
    )

    text = render(
        summary, _person("oma", 1), language="de", base_url="https://audioarr.example.org"
    )
    subject, body = text.mail("oma", "de")

    assert subject == "AudioARR: Deine Wochenübersicht"
    assert body == "\n".join(
        [
            "Hallo oma,",
            "",
            "das hat sich in den letzten sieben Tagen bei AudioARR getan.",
            "",
            "Neu für dich (1):",
            "- Drohende Schatten",
            "",
            "Außerdem neu in der Bibliothek (10):",
            *(f"- Buch {number}" for number in range(1, 9)),
            "- und 2 weitere",
            "",
            "Hängt noch (2):",
            "- Die Jagd beginnt: seit 12 Tagen offen, noch nichts Passendes gefunden",
            "- Elantris: wartet seit 3 Tagen auf Freigabe",
            "",
            "Wartet auf dich (1):",
            "- 1 Antwort auf eine deiner Meldungen: https://audioarr.example.org/app/reports",
            "",
            "Zu AudioARR: https://audioarr.example.org/app/requests",
            "",
            "-- ",
            "Diese Nachricht hat AudioARR geschickt.",
            "Die Wochenübersicht stellst du hier ein oder ab: "
            "https://audioarr.example.org/app/profile/notifications",
        ]
    )
    push = text.push()
    assert push.title == "Deine Wochenübersicht"
    assert push.body == (
        "1 Hörbuch neu für dich. 10 weitere neu in der Bibliothek. 2 Anfragen hängen. "
        "1 Sache wartet auf dich."
    )
    assert push.url == "https://audioarr.example.org/app/requests"
    assert push.tag == "audioarr-summary"


def test_the_text_for_the_admins_names_who_asked_and_where_to_decide() -> None:
    summary = Summary(
        arrived=("Drohende Schatten", "Elantris"),
        library=(),
        stuck=(Stuck("Die Jagd beginnt", StuckState.DOWNLOADING, 8, "opa"),),
        waiting=Waiting(approvals=2, attention=1, reports=1, proposals=4, fallbacks=1),
    )

    text = render(summary, ADMINS, language="de", base_url="https://audioarr.example.org")
    notification = text.notification(key="k")

    assert notification.title == "Wochenübersicht"
    assert notification.link == "https://audioarr.example.org/"
    assert notification.category.value == "summary"
    assert notification.event_type == "summary.weekly"
    assert notification.message == "\n".join(
        [
            "Neu in der Bibliothek (2):",
            "- Drohende Schatten",
            "- Elantris",
            "",
            "Hängt noch (1):",
            "- Die Jagd beginnt (von opa): seit 8 Tagen offen, der Download läuft noch",
            "",
            "Wartet auf eine Entscheidung (9):",
            "- 2 Wünsche warten auf Freigabe: https://audioarr.example.org/wishes?view=awaiting",
            "- 1 Wunsch braucht einen Eingriff: https://audioarr.example.org/wishes?view=attention",
            "- 1 Meldung zu einem Hörbuch ist offen: https://audioarr.example.org/reports",
            "- 4 Vorschläge der Bibliotheksprüfung sind offen: "
            "https://audioarr.example.org/library/swipe",
            "- 1 Vorschlag für eine Ausgabe in der Ausweichsprache ist offen: "
            "https://audioarr.example.org/wishes?view=running",
        ]
    )


def test_questions_are_answered_in_the_request_app() -> None:
    summary = Summary(arrived=(), library=(), stuck=(), waiting=Waiting(questions=2, replies=1))

    german = render(
        summary, _person("oma", 1), language="de", base_url="https://audioarr.example.org"
    )
    english = render(summary, _person("oma", 1), language="en", base_url="")

    assert german.body == "\n".join(
        [
            "Wartet auf dich (3):",
            "- 2 Anfragen mit einer Frage an dich: https://audioarr.example.org/app/requests",
            "- 1 Antwort auf eine deiner Meldungen: https://audioarr.example.org/app/reports",
        ]
    )
    assert english.body.splitlines()[1] == "- 2 requests with a question for you"


def test_the_text_in_english_and_without_an_address() -> None:
    summary = Summary(
        arrived=(),
        library=("Elantris",),
        stuck=(Stuck("Dune", StuckState.PROBLEM, 4, "anna"),),
        waiting=Waiting(),
    )

    text = render(summary, _person("anna", 1), language="en", base_url="")
    subject, body = text.mail("anna", "en")

    assert subject == "AudioARR: Your weekly summary"
    assert "New in the library (1):\n- Elantris" in body
    assert "- Dune: does not move on by itself, an admin has to step in" in body
    assert "http" not in body
    assert text.push().body == "1 audiobook new in the library. 1 request is stuck."
    assert text.push().url is None


def test_an_empty_summary_says_so() -> None:
    text = render(
        Summary(arrived=(), library=(), stuck=(), waiting=Waiting()),
        _person("oma", 1),
        language="de",
        base_url="",
    )

    assert text.body == "In den letzten sieben Tagen kam nichts Neues, nichts hängt, nichts wartet."
    assert text.push().body == text.body


# --- Sending ------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Fakes:
    """Stands in for ``Adapters``: Web Push, the mail server and the admin channels."""

    def __init__(self) -> None:
        self.push = FakePush()
        self.mail = FakeMailer()
        self.ntfy_channel = FakeNotifier("ntfy")
        self.matrix_channel = FakeNotifier("Matrix")

    def web_push(self, settings: AppSettings) -> FakePush:
        return self.push

    def mailer(self, settings: object) -> FakeMailer:
        return self.mail

    def ntfy(self, settings: object) -> FakeNotifier:
        return self.ntfy_channel

    def matrix(self, settings: object) -> FakeNotifier:
        return self.matrix_channel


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
def clock() -> Clock:
    return Clock()


@pytest.fixture
def runner(
    session_factory: Sessions, store: SettingsStore, fakes: Fakes, clock: Clock
) -> SummaryRunner:
    queue = JobQueue(session_factory, JobRegistry(), clock=clock)
    summaries = SummaryRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=lambda: cast(Adapters, fakes),
        queue=queue,
        clock=clock,
        zone=lambda: BERLIN,
    )
    summaries.register(queue.registry)
    return summaries


async def _subscribe(
    session_factory: Sessions,
    user_id: int,
    *,
    day: Weekday = Weekday.MONDAY,
    time: str = "08:00",
    now: datetime = NOW - timedelta(days=1),
    way: Way = Way.BOTH,
    language: str = "de",
    devices: int = 1,
) -> None:
    """Switch the summary on, as the profile page does, and sign up devices for push."""
    async with session_factory() as session:
        user = await session.get_one(User, user_id)
        for number in range(devices):
            session.add(
                PushSubscription(
                    user_id=user.id,
                    endpoint=f"https://fcm.googleapis.com/fcm/send/{user.login}-{number}",
                    p256dh=P256DH,
                    auth=AUTH,
                )
            )
        await save_preferences(
            session,
            user,
            events=DEFAULTS.events,
            way=way,
            new_requests=True,
            language=language,
            summary=SummaryChoice(enabled=True, day=day, time=time),
            now=now,
            zone=BERLIN,
        )
        await session.commit()


async def _check(runner: SummaryRunner) -> object:
    return await runner.check(
        JobContext(job_id=1, kind=SUMMARY_CHECK, payload={}, attempt=1, max_attempts=1)
    )


async def _queued(session_factory: Sessions) -> list[dict[str, object]]:
    async with session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == SUMMARY_SEND).order_by(Job.id))
        return [dict(job.payload) for job in jobs]


async def _send(runner: SummaryRunner, payload: dict[str, object], attempt: int = 1) -> object:
    return await runner.send(
        JobContext(job_id=1, kind=SUMMARY_SEND, payload=payload, attempt=attempt, max_attempts=4)
    )


async def _log(session_factory: Sessions) -> list[NotificationDelivery]:
    async with session_factory() as session:
        return list(
            await session.scalars(select(NotificationDelivery).order_by(NotificationDelivery.id))
        )


async def test_switching_the_summary_on_notes_when_the_next_one_is_due(
    session_factory: Sessions, library: Library
) -> None:
    oma = await library.user("oma")

    await _subscribe(session_factory, oma, now=NOW - timedelta(days=1), devices=0)

    async with session_factory() as session:
        row = await session.get_one(NotificationPreference, oma)
        assert (row.summary, row.summary_day, row.summary_time) == (True, "monday", "08:00")
        assert row.summary_next_at == NOW
        # Saving the same again keeps the time that was noted; switching off clears it.
        user = await session.get_one(User, oma)
        choice = SummaryChoice(enabled=True, day=Weekday.MONDAY, time="08:00")
        kept = await save_preferences(
            session,
            user,
            events=DEFAULTS.events,
            way=Way.BOTH,
            new_requests=True,
            language="de",
            summary=choice,
            now=NOW + timedelta(hours=1),
            zone=BERLIN,
        )
        assert kept.summary_next_at == NOW
        untouched = await save_preferences(
            session, user, events=DEFAULTS.events, way=Way.PUSH, new_requests=True, language="de"
        )
        assert untouched.summary == choice
        off = await save_preferences(
            session,
            user,
            events=DEFAULTS.events,
            way=Way.BOTH,
            new_requests=True,
            language="de",
            summary=SummaryChoice(enabled=False),
        )
        assert off.summary_next_at is None and not off.summary.enabled


async def test_a_summary_is_queued_once_when_its_time_has_come(
    runner: SummaryRunner, session_factory: Sessions, library: Library, clock: Clock
) -> None:
    oma = await library.user("oma")
    opa = await library.user("opa")
    await _subscribe(session_factory, oma)
    await _subscribe(session_factory, opa, day=Weekday.FRIDAY)

    clock.now = NOW - timedelta(minutes=3)
    assert await _check(runner) == {"queued": 0}
    clock.now = NOW + timedelta(minutes=2)
    assert await _check(runner) == {"queued": 1}
    clock.now = NOW + timedelta(minutes=7)
    assert await _check(runner) == {"queued": 0}

    [payload] = await _queued(session_factory)
    assert payload["user_id"] == oma
    async with session_factory() as session:
        row = await session.get_one(NotificationPreference, oma)
        assert row.summary_next_at == NOW + timedelta(days=7)


async def test_the_summary_of_the_admins_follows_the_settings(
    runner: SummaryRunner,
    session_factory: Sessions,
    store: SettingsStore,
    clock: Clock,
) -> None:
    clock.now = NOW - timedelta(days=1)
    assert await _check(runner) == {"queued": 0}  # switched off

    await store.update("notifications", {"weekly_summary": True})
    assert await _check(runner) == {"queued": 0}  # switched on: the next Monday is noted
    clock.now = NOW + timedelta(minutes=1)
    assert await _check(runner) == {"queued": 1}
    assert await _check(runner) == {"queued": 0}
    [payload] = await _queued(session_factory)
    assert payload["admins"] is True

    # Moved to a time that is over for this week: nothing is sent for it.
    clock.now = NOW + timedelta(days=1)
    await store.update(
        "notifications", {"weekly_summary_day": "tuesday", "weekly_summary_time": "07:30"}
    )
    assert await _check(runner) == {"queued": 0}
    async with session_factory() as session:
        cursor = await session.get_one(NotificationCursor, "summary")
        assert cursor.checked_at == datetime(2026, 12, 1, 6, 30, tzinfo=UTC)

    await store.update("notifications", {"weekly_summary": False})
    await _check(runner)
    async with session_factory() as session:
        assert await session.get(NotificationCursor, "summary") is None


async def test_a_person_gets_the_summary_by_push_and_mail(
    runner: SummaryRunner, session_factory: Sessions, library: Library, fakes: Fakes
) -> None:
    oma = await library.user("oma", email="oma@example.org")
    await _subscribe(session_factory, oma)
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    await library.wish(RAD_2, by="oma", status=WishStatus.NOT_FOUND, days_old=10)

    result = await _send(runner, {"user_id": oma, "due": NOW.isoformat()})

    assert result == {"sent": 2, "failed": [], "skipped": None}
    [push] = fakes.push.sent
    assert push.message.title == "Deine Wochenübersicht"
    assert push.message.body == "1 Hörbuch neu für dich. 1 Anfrage hängt."
    assert push.topic == "summary"
    [(to, subject, body)] = fakes.mail.mails
    assert to == ["oma@example.org"]
    assert subject == "AudioARR: Deine Wochenübersicht"
    assert "- Die Jagd beginnt: seit 10 Tagen offen, noch nichts Passendes gefunden" in body
    rows = await _log(session_factory)
    assert {(row.channel, row.recipient, row.status) for row in rows} == {
        ("email", "oma", "sent"),
        ("push", "oma:1", "sent"),
    }
    assert {(row.history_id, row.event_type) for row in rows} == {(0, "summary.weekly")}


async def test_nothing_to_report_means_no_message(
    runner: SummaryRunner, session_factory: Sessions, library: Library, fakes: Fakes
) -> None:
    oma = await library.user("oma", email="oma@example.org")
    await _subscribe(session_factory, oma)

    result = await _send(runner, {"user_id": oma, "due": NOW.isoformat()})

    assert result == {"sent": 0, "failed": [], "skipped": Skipped.EMPTY}
    assert fakes.push.sent == [] and fakes.mail.mails == []
    # Asked for by hand, it comes anyway and says so.
    outcome = await runner.send_to_user(oma, force=True)
    assert outcome.sent == 2
    assert "nichts Neues" in fakes.push.sent[0].message.body


async def test_the_way_and_the_language_of_the_person_are_used(
    runner: SummaryRunner, session_factory: Sessions, library: Library, fakes: Fakes
) -> None:
    anna = await library.user("anna", email="anna@example.org")
    await _subscribe(session_factory, anna, way=Way.EMAIL, language="en")
    await library.wish(RAD_1, by="anna", arrived_days_ago=2)

    await _send(runner, {"user_id": anna, "due": NOW.isoformat()})

    assert fakes.push.sent == []
    [(_, subject, body)] = fakes.mail.mails
    assert subject == "AudioARR: Your weekly summary"
    assert body.startswith("Hi anna,")


async def test_without_a_device_and_without_mail_there_is_no_way(
    runner: SummaryRunner, session_factory: Sessions, library: Library, store: SettingsStore
) -> None:
    oma = await library.user("oma", email="oma@example.org")
    await _subscribe(session_factory, oma, devices=0)
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    await store.update("email", {"notify_requesters": False})

    outcome = await runner.send_to_user(oma, due=NOW)

    assert outcome.skipped == Skipped.NO_WAY


async def test_a_retry_only_sends_what_did_not_arrive(
    runner: SummaryRunner,
    session_factory: Sessions,
    library: Library,
    fakes: Fakes,
    clock: Clock,
) -> None:
    oma = await library.user("oma", email="oma@example.org")
    await _subscribe(session_factory, oma)
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    payload: dict[str, object] = {"user_id": oma, "due": NOW.isoformat()}
    clock.now = NOW + timedelta(seconds=5)

    fakes.push.down = True
    with pytest.raises(SummaryFailedError, match="1 von 2"):
        await _send(runner, payload)
    fakes.push.down = False
    clock.now = NOW + timedelta(minutes=1)
    assert await _send(runner, payload, attempt=2) == {"sent": 1, "failed": [], "skipped": None}

    assert len(fakes.mail.mails) == 1
    assert len(fakes.push.sent) == 1
    rows = {row.channel: row for row in await _log(session_factory)}
    assert (rows["push"].status, rows["push"].attempts) == ("sent", 2)
    assert (rows["email"].status, rows["email"].attempts) == ("sent", 1)

    # A week later the same rows are used again, and everything is sent again.
    clock.now = NOW + timedelta(days=7, seconds=5)
    await library.wish(RAD_2, by="oma", arrived_days_ago=-6)  # six days after NOW
    await _send(runner, {"user_id": oma, "due": (NOW + timedelta(days=7)).isoformat()})
    assert len(fakes.mail.mails) == 2 and len(fakes.push.sent) == 2
    rows = {row.channel: row for row in await _log(session_factory)}
    assert len(rows) == 2
    assert (rows["push"].attempts, rows["email"].attempts) == (1, 1)


async def test_a_device_that_is_gone_is_removed(
    runner: SummaryRunner, session_factory: Sessions, library: Library, fakes: Fakes
) -> None:
    oma = await library.user("oma")
    await _subscribe(session_factory, oma, way=Way.PUSH)
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    fakes.push.gone.add("https://fcm.googleapis.com/fcm/send/oma-0")

    result = await _send(runner, {"user_id": oma, "due": NOW.isoformat()})

    assert result == {"sent": 0, "failed": [], "skipped": None}
    async with session_factory() as session:
        assert await session.scalar(select(PushSubscription)) is None
    [row] = await _log(session_factory)
    assert row.status == "gone"


async def test_the_admins_get_theirs_over_every_channel_that_is_on(
    runner: SummaryRunner,
    session_factory: Sessions,
    library: Library,
    store: SettingsStore,
    fakes: Fakes,
) -> None:
    assert (await runner.send_to_admins(due=NOW)).skipped == Skipped.NO_CHANNEL

    await store.update("ntfy", {"enabled": True, "topic": "audioarr"})
    await store.update(
        "matrix",
        {"enabled": True, "homeserver_url": "https://matrix.lan", "room": "!a:lan"},
    )
    assert (await runner.send_to_admins(due=NOW)).skipped == Skipped.EMPTY

    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    await library.wish(RAD_3, by="oma", status=WishStatus.AWAITING_APPROVAL, days_old=3)
    result = await _send(runner, {"admins": True, "due": NOW.isoformat()})

    assert result == {"sent": 2, "failed": [], "skipped": None}
    [message] = fakes.ntfy_channel.sent
    assert fakes.matrix_channel.sent == [message]
    assert message.title == "Wochenübersicht"
    assert message.message.startswith("Neu in der Bibliothek (1):\n- Drohende Schatten")
    assert "- 1 Wunsch wartet auf Freigabe: https://audioarr.example.org/wishes" in message.message
    assert message.link == "https://audioarr.example.org/"
    assert message.key == "audioarr-summary-20261123070000"
    assert {(row.channel, row.recipient) for row in await _log(session_factory)} == {
        ("ntfy", "admins"),
        ("matrix", "admins"),
    }


async def test_the_summary_of_the_admins_goes_where_it_was_chosen(
    runner: SummaryRunner,
    session_factory: Sessions,
    library: Library,
    store: SettingsStore,
    fakes: Fakes,
) -> None:
    await library.wish(RAD_1, by="oma", arrived_days_ago=2)
    await store.update("ntfy", {"enabled": True, "topic": "audioarr", "groups": ["error"]})
    await store.update("admin_push", {"enabled": True})
    # Push is on, but nobody signed up a device.
    assert (await runner.send_to_admins(due=NOW)).skipped == Skipped.NO_CHANNEL

    alex = await library.user("alex", role="admin")
    oma = await library.user("oma")
    for user_id in (alex, oma):
        await _subscribe(session_factory, user_id)
    outcome = await runner.send_to_admins(due=NOW)

    assert outcome.sent == 1
    assert fakes.ntfy_channel.sent == []
    [push] = fakes.push.sent
    assert push.endpoint.endswith("/alex-0")
    assert push.message.title == "Wochenübersicht"
    assert push.message.url == "https://audioarr.example.org/"
    [row] = await _log(session_factory)
    assert (row.channel, row.recipient) == ("push", "admins:alex:1")
