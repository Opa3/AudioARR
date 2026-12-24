"""Notifications per person (AP-192): who hears about a history event, how, and with which text.

Like the admin messages, everything starts from the history. For an event about a request the
recipients are the person who requested it (unless they muted it with "notify me") and everyone
who switched "notify me" on. Each of them gets the occasions they chose in their profile, by
Web Push, e-mail or both, in their language. People who approve get a push for every new
request, if they want.

Without an own choice the defaults apply (``DEFAULT_EVENTS``, push and e-mail). Admins without
an own choice keep what they had before AP-192: nothing personal for their own requests, they
hear about everything over the admin channels. E-mails to people still need the switch
``email.notify_requesters``; sending is in ``jobs/notify.py``.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import page_asin
from audioarr.core.notifications.messages import wish_title
from audioarr.core.notifications.summary import next_slot
from audioarr.core.permissions import Permission
from audioarr.core.question_words import question_sentence
from audioarr.core.settings import AppSettings, Weekday, time_of_day
from audioarr.core.users import user_can
from audioarr.db.models import (
    Book,
    HistoryEvent,
    NotificationPreference,
    PushSubscription,
    User,
    Wish,
    WishFollower,
    WishStatus,
)
from audioarr.integrations.notify.webpush import PushMessage


class PersonalEvent(StrEnum):
    """Occasions someone can choose in their profile."""

    APPROVED = "approved"
    REJECTED = "rejected"
    DOWNLOADING = "downloading"
    AVAILABLE = "available"
    PROBLEM_REPLY = "problem_reply"
    """An admin answered or closed a problem report (AP-174)."""
    WATCHLIST = "watchlist"
    """A book on the watchlist came out (AP-182)."""
    QUESTION = "question"
    """A request asks the person something ("Frage an dich", ``core/questions.py``)."""


NEW_REQUEST = "new_request"
"""For people who approve: a request waits for approval. Not an occasion, a switch of its own."""


class Way(StrEnum):
    PUSH = "push"
    EMAIL = "email"
    BOTH = "both"


LANGUAGES = ("de", "en")

EVENT_KINDS: dict[str, PersonalEvent] = {
    "wish.approved": PersonalEvent.APPROVED,
    "wish.rejected": PersonalEvent.REJECTED,
    "release.grabbed": PersonalEvent.DOWNLOADING,
    "import.completed": PersonalEvent.AVAILABLE,
    "wish.found_in_library": PersonalEvent.AVAILABLE,
    "report.replied": PersonalEvent.PROBLEM_REPLY,
    "report.resolved": PersonalEvent.PROBLEM_REPLY,
    "watchlist.released": PersonalEvent.WATCHLIST,
    "wish.asked": PersonalEvent.QUESTION,
    "wish.question_reminded": PersonalEvent.QUESTION,
    "ebook.approved": PersonalEvent.APPROVED,
    "ebook.rejected": PersonalEvent.REJECTED,
    "ebook.grabbed": PersonalEvent.DOWNLOADING,
    "ebook.available": PersonalEvent.AVAILABLE,
}
"""History event → occasion. ``report.*``, ``watchlist.released``, the questions and the e-books
(``core/ebooks/people.py``) carry their recipients in ``data.logins``."""

EBOOK_READY = "ebook.available"
"""An e-book can be read, in Audiobookshelf if ``ebooks.abs_library_id`` is set."""

_LOGINS = frozenset({PersonalEvent.WATCHLIST, PersonalEvent.PROBLEM_REPLY, PersonalEvent.QUESTION})


def answered_already(event: HistoryEvent) -> bool:
    """``True`` for what follows from a question: the person hears about the question, not
    about the rejection under "geht gerade nicht", nor about the approval or the book in the
    library their own answer brought."""
    data = event.data if isinstance(event.data, dict) else {}
    return bool(
        (event.event_type == "wish.rejected" and data.get("question_id"))
        or data.get("by_answer")
        or data.get("by_question")
    )


NEW_REQUEST_EVENTS = frozenset({"wish.created", "wish.awaiting_approval"})
"""``wish.awaiting_approval`` comes with the roles of AP-180; until then ``wish.created`` of a
wish that waits. When both exist for a wish, only the first counts."""

DEFAULT_EVENTS = frozenset(
    {
        PersonalEvent.APPROVED,
        PersonalEvent.REJECTED,
        PersonalEvent.AVAILABLE,
        PersonalEvent.PROBLEM_REPLY,
        PersonalEvent.WATCHLIST,
        PersonalEvent.QUESTION,
    }
)

_TTL = {
    PersonalEvent.DOWNLOADING: timedelta(days=1),
    NEW_REQUEST: timedelta(days=1),
}
_DEFAULT_TTL = timedelta(days=7)


def is_personal(event_type: str) -> bool:
    return event_type in EVENT_KINDS or event_type in NEW_REQUEST_EVENTS


@dataclass(frozen=True, slots=True)
class SummaryChoice:
    """The weekly summary of a person (``core/notifications/summary.py``)."""

    enabled: bool = False
    day: Weekday = Weekday.MONDAY
    time: str = "08:00"
    """``HH:MM`` in the local time of the server."""


@dataclass(frozen=True, slots=True)
class Preferences:
    events: frozenset[PersonalEvent]
    way: Way
    new_requests: bool
    language: str
    stored: bool
    """False: nobody chose yet, these are the defaults."""
    summary: SummaryChoice = SummaryChoice()
    summary_next_at: datetime | None = None
    """When the next weekly summary is due, ``None`` while it is off."""

    @property
    def push(self) -> bool:
        return self.way in (Way.PUSH, Way.BOTH)

    @property
    def email(self) -> bool:
        return self.way in (Way.EMAIL, Way.BOTH)


DEFAULTS = Preferences(
    events=DEFAULT_EVENTS, way=Way.BOTH, new_requests=True, language="de", stored=False
)


def preferences_of(row: NotificationPreference | None) -> Preferences:
    if row is None:
        return DEFAULTS
    known = {event.value for event in PersonalEvent}
    return Preferences(
        events=frozenset(PersonalEvent(event) for event in row.events if event in known),
        way=Way(row.channel) if row.channel in {way.value for way in Way} else Way.BOTH,
        new_requests=row.new_requests,
        language=row.language if row.language in LANGUAGES else "de",
        stored=True,
        summary=summary_choice(row),
        summary_next_at=row.summary_next_at if row.summary else None,
    )


def summary_choice(row: NotificationPreference) -> SummaryChoice:
    """What is stored, with the defaults for anything that cannot be read."""
    try:
        day = Weekday(row.summary_day)
        hour, minute = time_of_day(row.summary_time)
    except ValueError:
        return SummaryChoice(enabled=bool(row.summary))
    return SummaryChoice(enabled=bool(row.summary), day=day, time=f"{hour:02d}:{minute:02d}")


async def load_preferences(
    session: AsyncSession, user_ids: Iterable[int]
) -> dict[int, Preferences]:
    ids = set(user_ids)
    rows = {
        row.user_id: row
        for row in await session.scalars(
            select(NotificationPreference).where(NotificationPreference.user_id.in_(ids))
        )
    }
    return {user_id: preferences_of(rows.get(user_id)) for user_id in ids}


async def save_preferences(
    session: AsyncSession,
    user: User,
    *,
    events: Iterable[PersonalEvent],
    way: Way,
    new_requests: bool,
    language: str,
    summary: SummaryChoice | None = None,
    now: datetime | None = None,
    zone: tzinfo | None = None,
) -> Preferences:
    """``summary``: the weekly summary, ``None`` leaves it as it is. Switching it on or moving
    it needs ``now`` and ``zone``: the next one is due at the next such weekday and time."""
    row = await session.get(NotificationPreference, user.id)
    if row is None:
        row = NotificationPreference(user_id=user.id)
        session.add(row)
    row.events = sorted({event.value for event in events})
    row.channel = way.value
    row.new_requests = new_requests
    row.language = language if language in LANGUAGES else "de"
    if summary is not None:
        before = summary_choice(row) if row.summary else None
        row.summary = summary.enabled
        row.summary_day = summary.day.value
        row.summary_time = summary.time
        if not summary.enabled:
            row.summary_next_at = None
        elif before != summary or row.summary_next_at is None:
            if now is None or zone is None:
                raise ValueError("the weekly summary needs the time and the time zone")
            row.summary_next_at = next_slot(now, summary.day, summary.time, zone)
    await session.flush()
    return preferences_of(row)


async def store_defaults(session: AsyncSession, user: User, *, language: str) -> None:
    """Keep the defaults as an own choice, e.g. when someone signs up a device for push."""
    if await session.get(NotificationPreference, user.id) is None:
        await save_preferences(
            session,
            user,
            events=DEFAULTS.events,
            way=DEFAULTS.way,
            new_requests=DEFAULTS.new_requests,
            language=language,
        )


# --- Who hears about an event -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Recipient:
    user: User
    preferences: Preferences
    kind: PersonalEvent | str
    """The occasion, or ``NEW_REQUEST``."""
    own: bool
    """The request is theirs (and not one they follow)."""
    devices: Sequence[PushSubscription]

    @property
    def push(self) -> bool:
        return self.preferences.push and bool(self.devices)

    @property
    def email(self) -> bool:
        return self.kind != NEW_REQUEST and self.preferences.email and bool(self.user.email)


def root_wish(wish: Wish) -> Wish:
    """The request a person sees: the series wish for a volume. ``parent`` must be loaded."""
    return wish.parent if wish.parent is not None else wish


async def recipients(
    session: AsyncSession,
    event: HistoryEvent,
    wish: Wish | None,
    settings: AppSettings | None = None,
) -> list[Recipient]:
    """Everyone who gets a personal message about ``event``. ``wish.parent`` must be loaded.

    ``settings`` decide with the roles who approves (AP-180); without them only admins.
    """
    if event.event_type in NEW_REQUEST_EVENTS:
        return await _approvers(session, event, wish, settings)
    kind = EVENT_KINDS.get(event.event_type)
    if kind is None or answered_already(event):
        return []
    picked: list[tuple[User, bool]] = []
    logins = event.data.get("logins") if isinstance(event.data, dict) else None
    if kind is PersonalEvent.QUESTION and not logins:
        return []
    if event.event_type.startswith("ebook."):
        picked = await _ebook_people(session, event, logins or [])
    elif kind in _LOGINS and logins:
        names = [str(login) for login in logins]
        users = await session.scalars(select(User).where(User.login.in_(names)))
        picked = [(user, True) for user in users]
    elif wish is not None:
        picked = await _followers(session, root_wish(wish), wish)
    if not picked:
        return []
    preferences = await load_preferences(session, (user.id for user, _ in picked))
    devices = await _devices(session, [user.id for user, _ in picked])
    result = []
    for user, own in picked:
        wanted = preferences[user.id]
        if kind not in wanted.events:
            continue
        recipient = Recipient(user, wanted, kind, own, devices.get(user.id, []))
        if recipient.push or recipient.email:
            result.append(recipient)
    return result


async def _followers(session: AsyncSession, root: Wish, wish: Wish) -> list[tuple[User, bool]]:
    """(user, own) for everyone following ``root``: the requester unless muted, and whoever
    switched "notify me" on. Admins only with an own choice or an explicit switch."""
    switches = {
        row.user_id: row.notify
        for row in await session.scalars(
            select(WishFollower).where(WishFollower.wish_id == root.id)
        )
    }
    requester_login = root.requested_by or wish.requested_by
    requester = (
        await session.scalar(select(User).where(User.login == requester_login))
        if requester_login
        else None
    )
    picked: list[tuple[User, bool]] = []
    if requester is not None and switches.get(requester.id, True):
        explicit = requester.id in switches
        stored = await session.get(NotificationPreference, requester.id) is not None
        if requester.role != "admin" or explicit or stored:
            picked.append((requester, True))
    others = [user_id for user_id, notify in switches.items() if notify]
    if requester is not None:
        others = [user_id for user_id in others if user_id != requester.id]
    if others:
        picked += [
            (user, False) for user in await session.scalars(select(User).where(User.id.in_(others)))
        ]
    return picked


async def _ebook_people(
    session: AsyncSession, event: HistoryEvent, logins: Iterable[object]
) -> list[tuple[User, bool]]:
    """Everyone who asked for the e-book, as for a wish: admins only with an own choice. Whoever
    did it themselves (approved the request, picked the release) needs no message about it."""
    names = {str(login) for login in logins} - {event.actor.removeprefix("user:")}
    owner = event.data.get("requested_by")
    picked = []
    for user in await session.scalars(select(User).where(User.login.in_(names)).order_by(User.id)):
        if user.role != "admin" or await session.get(NotificationPreference, user.id) is not None:
            picked.append((user, user.login == owner))
    return picked


async def _approvers(
    session: AsyncSession, event: HistoryEvent, wish: Wish | None, settings: AppSettings | None
) -> list[Recipient]:
    if (
        wish is None
        or wish.parent_id is not None
        or wish.status is not WishStatus.AWAITING_APPROVAL
    ):
        return []
    if event.event_type == "wish.created":
        later = await session.scalar(
            select(HistoryEvent.id).where(
                HistoryEvent.wish_id == wish.id,
                HistoryEvent.event_type == "wish.awaiting_approval",
            )
        )
        if later is not None:
            return []
    # Admins, and with the roles of AP-180 everyone who may manage requests.
    query = select(User) if settings is not None else select(User).where(User.role == "admin")
    users = [
        user
        for user in await session.scalars(query)
        if user.login != wish.requested_by
        and (settings is None or user_can(user, Permission.MANAGE_REQUESTS, settings))
    ]
    if not users:
        return []
    preferences = await load_preferences(session, (user.id for user in users))
    devices = await _devices(session, [user.id for user in users])
    result = []
    for user in users:
        wanted = preferences[user.id]
        recipient = Recipient(user, wanted, NEW_REQUEST, False, devices.get(user.id, []))
        if wanted.new_requests and recipient.push:
            result.append(recipient)
    return result


async def _devices(
    session: AsyncSession, user_ids: Sequence[int]
) -> dict[int, list[PushSubscription]]:
    devices: dict[int, list[PushSubscription]] = {}
    if not user_ids:
        return devices
    rows = await session.scalars(
        select(PushSubscription)
        .where(PushSubscription.user_id.in_(user_ids))
        .order_by(PushSubscription.id)
    )
    for row in rows:
        devices.setdefault(row.user_id, []).append(row)
    return devices


async def notify_flags(
    session: AsyncSession, user: User | None, wishes: Sequence[Wish]
) -> dict[int, bool]:
    """ "Notify me" of ``user`` for each of ``wishes`` (top wishes), by wish id."""
    if user is None or not wishes:
        return {}
    switches = {
        row.wish_id: row.notify
        for row in await session.scalars(
            select(WishFollower).where(
                WishFollower.user_id == user.id,
                WishFollower.wish_id.in_([wish.id for wish in wishes]),
            )
        )
    }
    return {
        wish.id: switches.get(wish.id, wish.requested_by == user.login and user.role != "admin")
        for wish in wishes
    }


async def set_notify(session: AsyncSession, user: User, wish: Wish, *, notify: bool) -> None:
    row = await session.scalar(
        select(WishFollower).where(WishFollower.wish_id == wish.id, WishFollower.user_id == user.id)
    )
    if row is None:
        session.add(WishFollower(wish_id=wish.id, user_id=user.id, notify=notify))
    else:
        row.notify = notify
    await session.flush()


# --- Texts --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PersonalMessage:
    subject: str
    """Mail subject and push title, without the "AudioARR:" of the mail."""
    text: str
    """The sentence(s) of the mail; the push shows the first paragraph."""
    url: str | None
    """Page in AudioARR the message belongs to."""
    library_url: str | None
    """The book in Audiobookshelf (AP-191), only when it is there."""
    tag: str
    topic: str
    ttl: timedelta

    def mail(self, login: str, language: str, *, profile_url: str | None) -> tuple[str, str]:
        texts = _TEXTS[language if language in _TEXTS else "de"]
        lines = [texts["hello"].format(login=login), "", self.text]
        if self.library_url:
            lines += ["", texts["open_library"].format(url=self.library_url)]
        if self.url:
            lines += ["", self.url]
        lines += ["", "-- ", texts["footer"]]
        if profile_url:
            lines.append(texts["settings"].format(url=profile_url))
        return f"AudioARR: {self.subject}", "\n".join(lines)

    def push(self) -> PushMessage:
        first = self.text.split("\n\n", 1)[0]
        return PushMessage(
            title=self.subject,
            body=first[:1].upper() + first[1:],
            url=self.url,
            tag=self.tag,
        )


_TEXTS: dict[str, dict[str, str]] = {
    "de": {
        "hello": "Hallo {login},",
        "open_library": "In Audiobookshelf öffnen: {url}",
        "footer": "Diese Nachricht hat AudioARR geschickt.",
        "settings": "Welche Nachrichten du bekommst, stellst du hier ein: {url}",
        "approved.subject": "Wunsch freigegeben: „{title}“",
        "approved.own": "dein Wunsch „{title}“ wurde freigegeben. AudioARR sucht jetzt danach.",
        "approved.other": "der Wunsch „{title}“ wurde freigegeben. AudioARR sucht jetzt danach.",
        "rejected.subject": "Wunsch abgelehnt: „{title}“",
        "rejected.own": "dein Wunsch „{title}“ wurde abgelehnt.",
        "rejected.other": "der Wunsch „{title}“ wurde abgelehnt.",
        "reason": "Grund: {reason}",
        "downloading.subject": "Wird geladen: „{title}“",
        "downloading.own": (
            "„{title}“ wird jetzt heruntergeladen und kommt danach nach Audiobookshelf."
        ),
        "available.subject": "„{title}“ ist da",
        "available.own": (
            "dein Wunsch „{title}“ ist jetzt in Audiobookshelf und kann gehört werden."
        ),
        "available.other": "„{title}“ ist jetzt in Audiobookshelf und kann gehört werden.",
        "available.locked": (
            "„{title}“ ist jetzt in der Bibliothek. In Audiobookshelf siehst du es, sobald du es "
            "in AudioARR freischaltest."
        ),
        "ebook_approved.subject": "E-Book freigegeben: „{title}“",
        "ebook_approved.own": (
            "das E-Book „{title}“ wurde freigegeben. AudioARR sucht jetzt danach."
        ),
        "ebook_rejected.subject": "E-Book abgelehnt: „{title}“",
        "ebook_rejected.own": "das E-Book „{title}“ wurde abgelehnt.",
        "ebook_downloading.subject": "E-Book wird geladen: „{title}“",
        "ebook_downloading.own": "das E-Book „{title}“ wird jetzt heruntergeladen.",
        "ebook_available.subject": "E-Book „{title}“ ist da",
        "ebook_available.own": (
            "das E-Book „{title}“ ist jetzt in Audiobookshelf und kann dort gelesen werden."
        ),
        "ebook_available.no_link": "das E-Book „{title}“ ist jetzt da.",
        "problem_reply.subject": "Antwort auf deine Meldung: „{title}“",
        "problem_reply.own": "ein Admin hat auf deine Meldung zu „{title}“ geantwortet.",
        "problem_resolved.subject": "Meldung erledigt: „{title}“",
        "problem_resolved.own": "deine Meldung zu „{title}“ ist erledigt.",
        "watchlist.subject": "Erschienen: „{title}“",
        "watchlist.own": "„{title}“ von deiner Merkliste ist erschienen.",
        "watchlist.requested": "AudioARR besorgt es jetzt.",
        "new_request.subject": "Neue Anfrage: „{title}“",
        "new_request.own": "„{title}“, angefragt von {login}, wartet auf Freigabe.",
        "question.subject": "Frage an dich: „{title}“",
        "question.own": "",
        "question_reminder.subject": "Noch offen: Frage zu „{title}“",
        "question_reminder.own": "",
        "question.answer": "Antworten kannst du mit einem Tippen in AudioARR.",
    },
    "en": {
        "hello": "Hi {login},",
        "open_library": "Open in Audiobookshelf: {url}",
        "footer": "This message was sent by AudioARR.",
        "settings": "Choose which messages you get here: {url}",
        "approved.subject": "Request approved: “{title}”",
        "approved.own": "your request “{title}” was approved. AudioARR is searching for it now.",
        "approved.other": "the request “{title}” was approved. AudioARR is searching for it now.",
        "rejected.subject": "Request declined: “{title}”",
        "rejected.own": "your request “{title}” was declined.",
        "rejected.other": "the request “{title}” was declined.",
        "reason": "Reason: {reason}",
        "downloading.subject": "Downloading: “{title}”",
        "downloading.own": (
            "“{title}” is being downloaded now and goes to Audiobookshelf afterwards."
        ),
        "available.subject": "“{title}” is available",
        "available.own": "your request “{title}” is now in Audiobookshelf, ready to listen to.",
        "available.other": "“{title}” is now in Audiobookshelf, ready to listen to.",
        "available.locked": (
            "“{title}” is now in the library. You will see it in Audiobookshelf once you unlock "
            "it in AudioARR."
        ),
        "ebook_approved.subject": "E-book approved: “{title}”",
        "ebook_approved.own": (
            "the e-book “{title}” was approved. AudioARR is searching for it now."
        ),
        "ebook_rejected.subject": "E-book declined: “{title}”",
        "ebook_rejected.own": "the e-book “{title}” was declined.",
        "ebook_downloading.subject": "Downloading e-book: “{title}”",
        "ebook_downloading.own": "the e-book “{title}” is being downloaded now.",
        "ebook_available.subject": "E-book “{title}” is available",
        "ebook_available.own": (
            "the e-book “{title}” is now in Audiobookshelf, ready to read there."
        ),
        "ebook_available.no_link": "the e-book “{title}” is available now.",
        "problem_reply.subject": "Reply to your report: “{title}”",
        "problem_reply.own": "an admin replied to your report about “{title}”.",
        "problem_resolved.subject": "Report resolved: “{title}”",
        "problem_resolved.own": "your report about “{title}” is resolved.",
        "watchlist.subject": "Released: “{title}”",
        "watchlist.own": "“{title}” from your watchlist is out.",
        "watchlist.requested": "AudioARR is getting it now.",
        "new_request.subject": "New request: “{title}”",
        "new_request.own": "“{title}”, requested by {login}, is waiting for approval.",
        "question.subject": "A question for you: “{title}”",
        "question.own": "",
        "question_reminder.subject": "Still open: a question about “{title}”",
        "question_reminder.own": "",
        "question.answer": "You can answer with one tap in AudioARR.",
    },
}


def request_url(base_url: str, wish: Wish, *, app: bool = False) -> str | None:
    """Page of a request in AudioARR; ``app``: in the request app (AP-183), the only part its
    users can open. There a book wish goes to the page of its book (``/app/books/{asin}``)
    when an edition with an ASIN is known, else to the request. The book with its editions and
    the pinned edition must be loaded."""
    if not base_url:
        return None
    if not app:
        return f"{base_url}/wishes/{wish.id}"
    asin = page_asin(wish.book.editions, wish.edition) if wish.book else None
    return f"{base_url}/app/books/{asin}" if asin else f"{base_url}/app/requests/{wish.id}"


def profile_url(base_url: str) -> str | None:
    return f"{base_url}/app/profile/notifications" if base_url else None


async def event_title(session: AsyncSession, event: HistoryEvent, wish: Wish | None) -> str:
    if wish is not None:
        return wish_title(wish)
    if event.book_id is not None:
        book = await session.get(Book, event.book_id)
        if book is not None:
            return book.title
    return str(event.data.get("title") or "AudioARR")


def personal_message(
    recipient: Recipient,
    event: HistoryEvent,
    wish: Wish | None,
    *,
    title: str,
    base_url: str,
    library_url: str | None = None,
    locked: bool = False,
    report_id: int | None = None,
) -> PersonalMessage:
    """The message for one recipient, in their language.

    ``locked``: the recipient's account in Audiobookshelf does not show the book that is there
    now (``core/library/unlocks.py``); they read how to unlock it instead.

    ``report_id``: the problem report (AP-174) ``wish`` replaces a folder for. Users of the
    request app who follow it only as the reporter cannot open the request; they get the link
    to their report instead.
    """
    texts = _TEXTS[recipient.preferences.language]
    kind = str(recipient.kind)
    text_kind = "problem_resolved" if event.event_type == "report.resolved" else kind
    if event.event_type == "wish.question_reminded":
        text_kind = "question_reminder"
    ebook = event.event_type.startswith("ebook.")
    if ebook:
        text_kind = f"ebook_{kind}"
    own_key = (
        f"{text_kind}.own"
        if recipient.own or f"{text_kind}.other" not in texts
        else f"{text_kind}.other"
    )
    if event.event_type == EBOOK_READY and library_url is None:
        own_key = "ebook_available.no_link"
    elif locked and kind == PersonalEvent.AVAILABLE:
        own_key = "available.locked"
    requester = wish.requested_by if wish is not None and wish.requested_by else ""
    text = texts[own_key].format(title=title, login=requester)
    if kind == PersonalEvent.REJECTED:
        reason = (
            str(event.data.get("reason") or "")
            if ebook
            else (event.message or "").removeprefix("Abgelehnt").lstrip(": ").strip()
        )
        if reason:
            text += "\n\n" + texts["reason"].format(reason=reason)
    elif kind == PersonalEvent.PROBLEM_REPLY:
        reply = str(event.data.get("reply") or "").strip()
        if reply:
            text += "\n\n" + reply
    elif kind == PersonalEvent.WATCHLIST and wish is not None:
        text += " " + texts["watchlist.requested"]
    elif kind == PersonalEvent.QUESTION:
        params = event.data.get("params")
        text = question_sentence(
            str(event.data.get("reason") or "own_question"),
            params if isinstance(params, dict) else {},
            text=event.data.get("text") or None,
            title=title,
            language=recipient.preferences.language,
        )
        text += "\n\n" + texts["question.answer"]
    root = root_wish(wish) if wish is not None else None
    # A request to approve leads into the admin area: approving happens there, and everyone who
    # may approve can open it (approvers see "Wünsche"). Everyone else gets the request app.
    app = recipient.user.role != "admin" and kind != NEW_REQUEST
    url = None
    if wish is not None:
        url = request_url(base_url, wish, app=app)
    if ebook and base_url:
        url = f"{base_url}/app/mine" if app else f"{base_url}/ebooks"
    elif kind == PersonalEvent.PROBLEM_REPLY and base_url and event.data.get("report_id"):
        url = f"{base_url}/app/reports/{event.data['report_id']}"
    elif app and not recipient.own and report_id is not None and base_url:
        url = f"{base_url}/app/reports/{report_id}"
    tag = f"audioarr-wish-{root.id}" if root is not None else f"audioarr-history-{event.id}"
    if ebook:
        tag = f"audioarr-ebook-{event.data.get('ebook_request_id')}"
    if kind == NEW_REQUEST and wish is not None:
        tag = f"audioarr-approve-{wish.id}"
    if kind == PersonalEvent.PROBLEM_REPLY and event.data.get("report_id"):
        tag = f"audioarr-report-{event.data['report_id']}"  # a newer answer replaces the older
    if kind == PersonalEvent.QUESTION and event.data.get("question_id"):
        tag = f"audioarr-question-{event.data['question_id']}"  # the reminder replaces it
    return PersonalMessage(
        subject=texts[f"{text_kind}.subject"].format(title=title),
        text=text,
        url=url,
        library_url=library_url if kind == PersonalEvent.AVAILABLE else None,
        tag=tag,
        topic=tag.removeprefix("audioarr-")[:32],
        ttl=_TTL.get(recipient.kind, _DEFAULT_TTL),
    )
