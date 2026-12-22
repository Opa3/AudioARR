"""The weekly summary: what is new, what is stuck and what waits for the reader.

One message a week instead of many small ones. A person switches it on in their profile and
chooses weekday and time; it goes the way they chose for their notifications (Web Push, e-mail
or both), in their language. The admins get theirs over the admin channels (settings section
``notifications``). Weekday and time are meant in the local time of the server (``TZ``).

What a summary holds, always for the seven days before it:

- **new**: the books that came into the library. A person sees their own requests first (and
  the ones they follow with "notify me"), the others after. Admins get one list.
- **stuck**: requests that are open for more than a week, that wait for approval for more than
  two days, or that only an admin gets moving again. A person sees their own, admins all.
  Searches for a better release of a book that is there (upgrades) never count.
- **waiting**: what only the reader can move on. Requests to approve (``manage_requests``),
  open problem reports (``manage_issues``), wishes that need a decision, proposals of the
  library check and suggested editions in the fallback language (admins), questions about the
  own requests and answers to the own problem reports (everyone). What an admin finds here is
  left out of "stuck", and so is a request that waits for the answer to a question.

A summary with nothing in it is not sent. Sending is in ``jobs/summary.py``.
"""

import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.library import swipe
from audioarr.core.notifications.messages import wish_title
from audioarr.core.permissions import Permission, has
from audioarr.core.question_state import asked_requests
from audioarr.core.settings import AppSettings, Weekday, time_of_day
from audioarr.core.users import permissions_of
from audioarr.db.models import (
    Book,
    FallbackState,
    HistoryEvent,
    ProblemReport,
    ReportStatus,
    User,
    Wish,
    WishFollower,
    WishStatus,
)
from audioarr.integrations.notify.base import Category, Notification
from audioarr.integrations.notify.webpush import PushMessage

PERIOD = timedelta(days=7)
STUCK_AFTER = timedelta(days=7)
"""An open request counts as stuck once it is this old."""
APPROVAL_STUCK_AFTER = timedelta(days=2)
"""A request waiting for approval counts as stuck once it waits this long."""
TITLES_SHOWN = 8
"""Lines per list in a message; the rest is counted ("and 3 more")."""
PUSH_TTL = timedelta(days=3)

ARRIVED_EVENTS = frozenset({"import.completed", "wish.found_in_library"})
EVENT_TYPE = "summary.weekly"
"""Name of the summary in the delivery log and for webhooks. Not a history event."""

_PROBLEM = (WishStatus.NEEDS_ATTENTION, WishStatus.FAILED)
_FALLBACK_DECISION = (WishStatus.PENDING, WishStatus.NOT_FOUND)
"""As ``core.wishes``: a suggested edition is decided while the wish finds nothing."""


# --- When ---------------------------------------------------------------------------------


def local_zone() -> tzinfo:
    """The time zone weekday and time are meant in: ``TZ``, else what the system uses now."""
    name = os.environ.get("TZ", "").strip().removeprefix(":")
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return datetime.now().astimezone().tzinfo or UTC


def zone_name(zone: tzinfo, now: datetime) -> str:
    """Name of the zone for people, e.g. ``Europe/Berlin``."""
    if isinstance(zone, ZoneInfo):
        return zone.key
    return now.astimezone(zone).tzname() or "UTC"


def next_slot(after: datetime, day: Weekday, at: str, zone: tzinfo) -> datetime:
    """The first ``day`` at ``at`` (``HH:MM`` in ``zone``) that lies after ``after``, in UTC."""
    hour, minute = time_of_day(at)
    local = after.astimezone(zone)
    date = local.date() + timedelta(days=(day.number - local.weekday()) % 7)
    slot = datetime.combine(date, time(hour, minute), tzinfo=zone)
    if slot <= after:
        slot = datetime.combine(date + timedelta(days=7), time(hour, minute), tzinfo=zone)
    return slot.astimezone(UTC)


def schedule_signature(day: Weekday, at: str) -> int:
    """Weekday and time as one number, to notice that a schedule was changed."""
    hour, minute = time_of_day(at)
    return day.number * 24 * 60 + hour * 60 + minute


# --- Who reads ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reader:
    """For whom a summary is written, and what they may do."""

    login: str | None
    """``None``: the admins as a group (admin channels)."""
    user_id: int | None
    admin: bool
    """Sees every request and decides on imports and the library."""
    approves: bool
    issues: bool
    """Handles problem reports."""

    @property
    def admin_area(self) -> bool:
        """Works in the admin area (AP-183); everyone else uses the request app."""
        return self.admin or self.approves or self.issues


ADMINS = Reader(login=None, user_id=None, admin=True, approves=True, issues=True)


def reader_of(user: User, settings: AppSettings) -> Reader:
    permissions = permissions_of(user, settings)
    return Reader(
        login=user.login,
        user_id=user.id,
        admin=has(permissions, Permission.ADMIN),
        approves=has(permissions, Permission.MANAGE_REQUESTS),
        issues=has(permissions, Permission.MANAGE_ISSUES),
    )


# --- What is in it ------------------------------------------------------------------------


class StuckState(StrEnum):
    SEARCHING = "searching"
    DOWNLOADING = "downloading"
    IMPORTING = "importing"
    APPROVAL = "approval"
    PROBLEM = "problem"


_STATES: dict[WishStatus, StuckState] = {
    WishStatus.PENDING: StuckState.SEARCHING,
    WishStatus.SEARCHING: StuckState.SEARCHING,
    WishStatus.NOT_FOUND: StuckState.SEARCHING,
    WishStatus.DOWNLOADING: StuckState.DOWNLOADING,
    WishStatus.IMPORTING: StuckState.IMPORTING,
    WishStatus.CONVERTING: StuckState.IMPORTING,
    WishStatus.AWAITING_APPROVAL: StuckState.APPROVAL,
    WishStatus.NEEDS_ATTENTION: StuckState.PROBLEM,
    WishStatus.FAILED: StuckState.PROBLEM,
}


@dataclass(frozen=True, slots=True)
class Stuck:
    title: str
    state: StuckState
    days: int
    """Whole days since it was requested."""
    requested_by: str | None


@dataclass(frozen=True, slots=True)
class Waiting:
    """How many things wait for the reader, by kind. Zero: nothing, or not theirs to do."""

    approvals: int = 0
    attention: int = 0
    reports: int = 0
    proposals: int = 0
    fallbacks: int = 0
    questions: int = 0
    """Own requests with a question that waits for the reader's answer."""
    replies: int = 0

    @property
    def total(self) -> int:
        return (
            self.approvals
            + self.attention
            + self.reports
            + self.proposals
            + self.fallbacks
            + self.questions
            + self.replies
        )


@dataclass(frozen=True, slots=True)
class Summary:
    arrived: tuple[str, ...]
    """Titles that came in for the reader; for admins every book that came in."""
    library: tuple[str, ...]
    """The other books that came into the library. Empty for admins."""
    stuck: tuple[Stuck, ...]
    """The one that is open longest first."""
    waiting: Waiting

    @property
    def empty(self) -> bool:
        return not (self.arrived or self.library or self.stuck or self.waiting.total)


async def build_summary(
    session: AsyncSession,
    reader: Reader,
    *,
    now: datetime,
    period: timedelta = PERIOD,
    agent: str | None = None,
) -> Summary:
    """``agent``: the login the chat agent answers for (``hermes.follow.answering_login``); a
    request whose question nobody can answer any more is stuck for the admins, not waiting."""
    arrived, library = await _arrived(session, reader, since=now - period, until=now)
    today = now.date()
    own = (
        await asked_requests(session, today=today, login=reader.login)
        if reader.login is not None
        else set()
    )
    asked = await asked_requests(session, today=today, agent=agent) if reader.admin else own
    return Summary(
        arrived=arrived,
        library=library,
        stuck=await _stuck(session, reader, now=now, asked=asked),
        waiting=await _waiting(session, reader, questions=len(own)),
    )


async def _arrived(
    session: AsyncSession, reader: Reader, *, since: datetime, until: datetime
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    events = (
        await session.execute(
            select(HistoryEvent.book_id, HistoryEvent.wish_id)
            .where(
                HistoryEvent.event_type.in_(ARRIVED_EVENTS),
                HistoryEvent.occurred_at > since,
                HistoryEvent.occurred_at <= until,
                HistoryEvent.book_id.is_not(None),
            )
            .order_by(HistoryEvent.id.desc())
        )
    ).all()
    if not events:
        return (), ()
    wish_ids = {wish_id for _, wish_id in events if wish_id is not None}
    wishes = {
        wish.id: wish
        for wish in await session.scalars(
            select(Wish).where(Wish.id.in_(wish_ids)).options(selectinload(Wish.parent))
        )
    }
    followed: set[int] = set()
    if reader.user_id is not None:
        followed = set(
            await session.scalars(
                select(WishFollower.wish_id).where(
                    WishFollower.user_id == reader.user_id, WishFollower.notify
                )
            )
        )
    own: dict[int, None] = {}
    others: dict[int, None] = {}
    for book_id, wish_id in events:
        if book_id is None:
            continue
        wish = wishes.get(wish_id) if wish_id is not None else None
        if wish is not None and wish.replaces_item_id is not None:
            continue  # a better release of a book that was there already
        if wish is not None and wish.status is not WishStatus.FULFILLED:
            continue  # an answer "Ja, jetzt hören" that was taken back
        mine = reader.admin
        if wish is not None and not mine:
            root = wish.parent if wish.parent is not None else wish
            requester = root.requested_by or wish.requested_by
            mine = root.id in followed or (requester is not None and requester == reader.login)
        (own if mine else others)[book_id] = None
    for book_id in own:
        others.pop(book_id, None)
    titles: dict[int, str] = {}
    for found_id, title in await session.execute(
        select(Book.id, Book.title).where(Book.id.in_([*own, *others]))
    ):
        titles[found_id] = title
    return (
        tuple(titles[book_id] for book_id in own if book_id in titles),
        tuple(titles[book_id] for book_id in others if book_id in titles),
    )


async def _stuck(
    session: AsyncSession, reader: Reader, *, now: datetime, asked: set[int]
) -> tuple[Stuck, ...]:
    """``asked``: requests that wait for the answer to a question, left out."""
    query = (
        select(Wish)
        .where(
            Wish.parent_id.is_(None),
            Wish.replaces_item_id.is_(None),
            Wish.status.in_(tuple(_STATES)),
        )
        .options(selectinload(Wish.book), selectinload(Wish.series))
        .order_by(Wish.created_at, Wish.id)
    )
    if not reader.admin:
        query = query.where(Wish.requested_by == reader.login)
    found = []
    for wish in await session.scalars(query):
        if wish.id in asked:
            continue  # it waits for the person who asked, see "waiting"
        state = _STATES[wish.status]
        age = now - wish.created_at
        if state is StuckState.PROBLEM:
            if reader.admin:
                continue  # theirs to solve: counted under "waiting"
        elif state is StuckState.APPROVAL:
            if reader.approves or age < APPROVAL_STUCK_AFTER:
                continue
        elif age < STUCK_AFTER:
            continue
        found.append(
            Stuck(
                title=wish_title(wish),
                state=state,
                days=max(age.days, 0),
                requested_by=wish.requested_by,
            )
        )
    return tuple(found)


async def _waiting(session: AsyncSession, reader: Reader, *, questions: int) -> Waiting:
    approvals = attention = reports = proposals = fallbacks = replies = 0
    if reader.approves:
        approvals = await _count(
            session,
            select(func.count(Wish.id)).where(
                Wish.parent_id.is_(None), Wish.status == WishStatus.AWAITING_APPROVAL
            ),
        )
    if reader.issues:
        reports = await _count(
            session,
            select(func.count(ProblemReport.id)).where(ProblemReport.status == ReportStatus.OPEN),
        )
    if reader.admin:
        attention = await _count(
            session,
            select(func.count(Wish.id)).where(Wish.parent_id.is_(None), Wish.status.in_(_PROBLEM)),
        )
        proposals = len(await swipe.waiting(session))
        fallbacks = await _count(
            session,
            select(func.count(Wish.id)).where(
                Wish.fallback_state == FallbackState.SUGGESTED,
                Wish.fallback_book_id.is_not(None),
                Wish.status.in_(_FALLBACK_DECISION),
            ),
        )
    if reader.login is not None:
        own = await session.scalars(
            select(ProblemReport)
            .where(
                ProblemReport.reported_by == reader.login,
                ProblemReport.status == ReportStatus.OPEN,
            )
            .options(selectinload(ProblemReport.messages))
        )
        for report in own:
            written = [message for message in report.messages if message.author != "system"]
            if written and written[-1].from_admin and written[-1].author != reader.login:
                replies += 1
    return Waiting(
        approvals=approvals,
        attention=attention,
        reports=reports,
        proposals=proposals,
        fallbacks=fallbacks,
        questions=questions,
        replies=replies,
    )


async def _count(session: AsyncSession, query: Select[int]) -> int:
    return int(await session.scalar(query) or 0)


# --- Texts --------------------------------------------------------------------------------


_TEXTS: dict[str, dict[str, str]] = {
    "de": {
        "subject.own": "Deine Wochenübersicht",
        "subject.admins": "Wochenübersicht",
        "hello": "Hallo {login},",
        "intro": "das hat sich in den letzten sieben Tagen bei AudioARR getan.",
        "arrived.own": "Neu für dich ({count}):",
        "arrived.all": "Neu in der Bibliothek ({count}):",
        "library": "Außerdem neu in der Bibliothek ({count}):",
        "more": "und {count} weitere",
        "stuck": "Hängt noch ({count}):",
        "stuck.searching": "{title}: seit {days} Tagen offen, noch nichts Passendes gefunden",
        "stuck.downloading": "{title}: seit {days} Tagen offen, der Download läuft noch",
        "stuck.importing": "{title}: seit {days} Tagen offen, kommt gerade in die Bibliothek",
        "stuck.approval": "{title}: wartet seit {days} Tagen auf Freigabe",
        "stuck.problem": "{title}: kommt nicht von allein weiter, ein Admin muss eingreifen",
        "by": "{title} (von {login})",
        "waiting.own": "Wartet auf dich ({count}):",
        "waiting.admins": "Wartet auf eine Entscheidung ({count}):",
        "approvals.one": "1 Wunsch wartet auf Freigabe",
        "approvals.many": "{count} Wünsche warten auf Freigabe",
        "attention.one": "1 Wunsch braucht einen Eingriff",
        "attention.many": "{count} Wünsche brauchen einen Eingriff",
        "reports.one": "1 Meldung zu einem Hörbuch ist offen",
        "reports.many": "{count} Meldungen zu Hörbüchern sind offen",
        "proposals.one": "1 Vorschlag der Bibliotheksprüfung ist offen",
        "proposals.many": "{count} Vorschläge der Bibliotheksprüfung sind offen",
        "fallbacks.one": "1 Vorschlag für eine Ausgabe in der Ausweichsprache ist offen",
        "fallbacks.many": "{count} Vorschläge für Ausgaben in der Ausweichsprache sind offen",
        "questions.one": "1 Anfrage mit einer Frage an dich",
        "questions.many": "{count} Anfragen mit einer Frage an dich",
        "replies.one": "1 Antwort auf eine deiner Meldungen",
        "replies.many": "{count} Antworten auf deine Meldungen",
        "open": "Zu AudioARR: {url}",
        "footer": "Diese Nachricht hat AudioARR geschickt.",
        "settings": "Die Wochenübersicht stellst du hier ein oder ab: {url}",
        "short.arrived.own.one": "1 Hörbuch neu für dich",
        "short.arrived.own.many": "{count} Hörbücher neu für dich",
        "short.arrived.all.one": "1 Hörbuch neu in der Bibliothek",
        "short.arrived.all.many": "{count} Hörbücher neu in der Bibliothek",
        "short.library.one": "1 weiteres neu in der Bibliothek",
        "short.library.many": "{count} weitere neu in der Bibliothek",
        "short.stuck.own.one": "1 Anfrage hängt",
        "short.stuck.own.many": "{count} Anfragen hängen",
        "short.stuck.all.one": "1 Wunsch hängt",
        "short.stuck.all.many": "{count} Wünsche hängen",
        "short.waiting.one": "1 Sache wartet auf dich",
        "short.waiting.many": "{count} Sachen warten auf dich",
        "nothing": "In den letzten sieben Tagen kam nichts Neues, nichts hängt, nichts wartet.",
    },
    "en": {
        "subject.own": "Your weekly summary",
        "subject.admins": "Weekly summary",
        "hello": "Hi {login},",
        "intro": "this is what happened on AudioARR in the last seven days.",
        "arrived.own": "New for you ({count}):",
        "arrived.all": "New in the library ({count}):",
        "library": "Also new in the library ({count}):",
        "more": "and {count} more",
        "stuck": "Still stuck ({count}):",
        "stuck.searching": "{title}: open for {days} days, nothing suitable found yet",
        "stuck.downloading": "{title}: open for {days} days, still downloading",
        "stuck.importing": "{title}: open for {days} days, on its way into the library",
        "stuck.approval": "{title}: waiting for approval for {days} days",
        "stuck.problem": "{title}: does not move on by itself, an admin has to step in",
        "by": "{title} (by {login})",
        "waiting.own": "Waiting for you ({count}):",
        "waiting.admins": "Waiting for a decision ({count}):",
        "approvals.one": "1 request is waiting for approval",
        "approvals.many": "{count} requests are waiting for approval",
        "attention.one": "1 request needs a decision",
        "attention.many": "{count} requests need a decision",
        "reports.one": "1 problem report is open",
        "reports.many": "{count} problem reports are open",
        "proposals.one": "1 proposal of the library check is open",
        "proposals.many": "{count} proposals of the library check are open",
        "fallbacks.one": "1 suggested edition in the fallback language is open",
        "fallbacks.many": "{count} suggested editions in the fallback language are open",
        "questions.one": "1 request with a question for you",
        "questions.many": "{count} requests with a question for you",
        "replies.one": "1 reply to one of your reports",
        "replies.many": "{count} replies to your reports",
        "open": "Open AudioARR: {url}",
        "footer": "This message was sent by AudioARR.",
        "settings": "Change or switch off the weekly summary here: {url}",
        "short.arrived.own.one": "1 audiobook new for you",
        "short.arrived.own.many": "{count} audiobooks new for you",
        "short.arrived.all.one": "1 audiobook new in the library",
        "short.arrived.all.many": "{count} audiobooks new in the library",
        "short.library.one": "1 more new in the library",
        "short.library.many": "{count} more new in the library",
        "short.stuck.own.one": "1 request is stuck",
        "short.stuck.own.many": "{count} requests are stuck",
        "short.stuck.all.one": "1 request is stuck",
        "short.stuck.all.many": "{count} requests are stuck",
        "short.waiting.one": "1 thing is waiting for you",
        "short.waiting.many": "{count} things are waiting for you",
        "nothing": "Nothing new in the last seven days, nothing is stuck and nothing is waiting.",
    },
}

_WAITING_PATHS = {
    "approvals": "/wishes?view=awaiting",
    "attention": "/wishes?view=attention",
    "reports": "/reports",
    "proposals": "/library/swipe",
    "fallbacks": "/wishes?view=running",
    "questions": "/app/requests",
    "replies": "/app/reports",
}
"""Where each kind of waiting thing is decided, in the order the message lists them."""


@dataclass(frozen=True, slots=True)
class SummaryText:
    """A summary in words, for one reader in one language."""

    subject: str
    body: str
    """The lists, without greeting and footer."""
    short: str
    """One line, for a push message."""
    url: str | None
    """Where the reader goes on: the admin area or their requests."""
    profile_url: str | None

    def mail(self, login: str, language: str) -> tuple[str, str]:
        texts = _texts(language)
        lines = [texts["hello"].format(login=login), "", texts["intro"], "", self.body]
        if self.url:
            lines += ["", texts["open"].format(url=self.url)]
        lines += ["", "-- ", texts["footer"]]
        if self.profile_url:
            lines.append(texts["settings"].format(url=self.profile_url))
        return f"AudioARR: {self.subject}", "\n".join(lines)

    def push(self) -> PushMessage:
        return PushMessage(
            title=self.subject, body=self.short, url=self.url, tag="audioarr-summary"
        )

    def notification(self, *, waiting: bool, key: str) -> Notification:
        """For the admin channels. Louder when something waits for a decision."""
        return Notification(
            title=self.subject,
            message=self.body,
            category=Category.ATTENTION if waiting else Category.ACTIVITY,
            link=self.url,
            event_type=EVENT_TYPE,
            key=key,
        )


def _texts(language: str) -> dict[str, str]:
    return _TEXTS[language if language in _TEXTS else "de"]


def _counted(texts: dict[str, str], key: str, count: int) -> str:
    return texts[f"{key}.one" if count == 1 else f"{key}.many"].format(count=count)


def _listed(texts: dict[str, str], heading: str, lines: Sequence[str]) -> list[str]:
    shown = [f"- {line}" for line in lines[:TITLES_SHOWN]]
    if len(lines) > TITLES_SHOWN:
        shown.append("- " + texts["more"].format(count=len(lines) - TITLES_SHOWN))
    return [texts[heading].format(count=len(lines)), *shown]


def render(summary: Summary, reader: Reader, *, language: str, base_url: str) -> SummaryText:
    """The summary as text. ``base_url``: address of AudioARR for the links, may be empty."""
    texts = _texts(language)
    group = reader.login is None
    blocks: list[list[str]] = []
    short: list[str] = []

    if summary.arrived:
        scope = "all" if reader.admin else "own"
        blocks.append(_listed(texts, f"arrived.{scope}", summary.arrived))
        short.append(_counted(texts, f"short.arrived.{scope}", len(summary.arrived)))
    if summary.library:
        heading = "library" if summary.arrived else "arrived.all"
        blocks.append(_listed(texts, heading, summary.library))
        key = "short.library" if summary.arrived else "short.arrived.all"
        short.append(_counted(texts, key, len(summary.library)))

    if summary.stuck:
        lines = []
        for item in summary.stuck:
            title = item.title
            if reader.admin and item.requested_by:
                title = texts["by"].format(title=title, login=item.requested_by)
            lines.append(texts[f"stuck.{item.state.value}"].format(title=title, days=item.days))
        blocks.append(_listed(texts, "stuck", lines))
        scope = "all" if reader.admin else "own"
        short.append(_counted(texts, f"short.stuck.{scope}", len(summary.stuck)))

    waiting = summary.waiting
    if waiting.total:
        lines = []
        for kind, path in _WAITING_PATHS.items():
            count = int(getattr(waiting, kind))
            if count:
                line = _counted(texts, kind, count)
                lines.append(f"{line}: {base_url}{path}" if base_url else line)
        heading = "waiting.admins" if group else "waiting.own"
        blocks.append([texts[heading].format(count=waiting.total), *(f"- {x}" for x in lines)])
        short.append(_counted(texts, "short.waiting", waiting.total))

    if not blocks:
        blocks.append([texts["nothing"]])
        short.append(texts["nothing"])
    home = "/" if reader.admin_area else "/app/requests"
    return SummaryText(
        subject=texts["subject.admins" if group else "subject.own"],
        body="\n\n".join("\n".join(block) for block in blocks),
        short=". ".join(short) + ("" if short[-1].endswith(".") else "."),
        url=f"{base_url}{home}" if base_url else None,
        profile_url=f"{base_url}/app/profile/notifications" if base_url else None,
    )
