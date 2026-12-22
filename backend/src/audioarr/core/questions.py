"""Questions to the person who asked for a request, instead of a rejection.

A question lies on top of the status of a wish (``WishQuestion``). Two kinds ask:

- An admin, while the wish waits for approval (``ADMIN_REASONS``): "only as an audio drama",
  "another narration", "only in a collection", a question in own words, or "not possible"
  with a reason. "Not possible" rejects the wish underneath; the person may keep the book in
  mind ("Für später merken") or take note ("Okay").
- AudioARR by itself, while it looks for the book (``AUTOMATIC_REASONS``): only abridged,
  only in the other language, comes out later, already in the library in another form, not
  found for a long time. Finding these is the job of the search and of ``jobs/questions.py``.

The person answers with one of two buttons. What an answer does is in ``_apply``: an answer
that lets an admin question go on approves the wish in the name of the admin who asked (see
``docs/portal.md``). Every answer keeps the fields of the
wish from before, so it can be taken back or changed as long as nothing happened since
(``can_change``), for example no download started.

A question goes obsolete when its reason went away before an answer, for example the book was
found after all or an admin approved the wish anyway (``still_open``). Reading code treats such
a question as obsolete at once; ``close_obsolete`` writes it down later.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import rank_editions
from audioarr.core.downloads import ACTIVE_STAGES
from audioarr.core.history import record
from audioarr.core.language_fallback import (
    FallbackError,
    accept_fallback,
    decline_fallback,
    fallback_for,
    fallback_obstacle,
    languages_for,
)
from audioarr.core.packs import covering_download
from audioarr.core.question_state import (
    ADMIN_REASONS,
    SEARCHING_STATUSES,
    answerers,
    date_param,
    iso_date,
    mine,
    still_open,
)
from audioarr.core.question_words import ANSWER_WORDS, LONG_NOT_FOUND_DAYS, REASON_WORDS
from audioarr.core.search import ABRIDGED_KEY, preferred_book_id, release_book_id
from audioarr.core.settings import GeneralSettings
from audioarr.core.types import (
    UNKNOWN_DAY_FROM,
    EditionKind,
    FallbackLanguage,
    Language,
    is_undated,
)
from audioarr.core.watchlist import WatchlistError, add_book, follow_series, unfollow_series
from audioarr.core.wishes import (
    AWAITING_MESSAGE,
    OPEN_STATUSES,
    AlreadyWishedError,
    WishError,
    approve_wish,
    change_awaiting_wish,
    open_wish_for_book,
    owned_elsewhere,
    owned_item,
    refresh_parent,
    reject_wish,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Edition,
    FallbackState,
    HistoryEvent,
    LibraryItem,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    Release,
    Series,
    SeriesFollow,
    User,
    WatchlistItem,
    Wish,
    WishQuestion,
    WishStatus,
    WishVersion,
)

_BOOK_ONLY = frozenset(QuestionReason) - {QuestionReason.OWN_QUESTION, QuestionReason.NOT_POSSIBLE}
"""Reasons about one book: a series wish can only be asked in own words or turned down."""

_SEARCHING = SEARCHING_STATUSES

REMINDER_AFTER = timedelta(days=7)
"""A question nobody answered is brought up once more after this long."""
LONG_NOT_FOUND_AFTER = timedelta(days=LONG_NOT_FOUND_DAYS)
"""Asked whether to keep searching after this long without a release."""
ASK_AGAIN_AFTER = timedelta(days=90)
"""After "keep searching" the same is asked again at the earliest after this long."""
ASKING_SINCE = datetime(2026, 11, 25, tzinfo=UTC)
"""AudioARR asks by itself since this release. ``long_not_found`` is asked at the earliest
``LONG_NOT_FOUND_AFTER`` after this day, so the first update does not ask about every old
request at once. The days in the question still count from the request."""
_SEARCH_FAILED = "Suche fehlgeschlagen"
"""How ``jobs/pipeline.py`` begins the status of a wish whose search failed (indexer error):
then nothing is known about the book."""
_RESTARTED = ("wish.approved", "wish.retried", "release.grabbed")
"""Events after which the search for a wish starts over: approved or tried again by hand, or a
release was downloaded and the download failed later."""
_DECIDED = ("wish.fallback_accepted", "wish.fallback_declined")
"""Someone decided the fallback without answering a question (an admin, the chat agent): for
``long_not_found`` this counts like an answer."""
MAX_ASKED_PER_RUN = 3
"""At most this many new questions per person and run of ``questions.check``; more follow an
hour later."""
MOVED_RELEASE_AHEAD = timedelta(days=14)
"""A release day that moved later is asked about only when the new day is further ahead."""
RELEASE_MOVED_EVENT = "book.release_moved"
IN_LIBRARY_MESSAGE = "Wartet auf eine Antwort: das Buch ist schon in der Bibliothek"
"""Status of a wish whose search waits for the answer to ``in_library``."""
UNDO_WINDOW = timedelta(seconds=30)
"""How long the request app offers "Rückgängig" right after an answer (``undo_until``). Changing
the answer stays possible later, as long as ``can_change`` says so."""
MAX_TEXT = 1000


class QuestionError(Exception):
    """A question cannot be asked, answered or changed. The message is shown as it is."""


class QuestionConflict(QuestionError):
    """The question or the wish is no longer in the state the action needs (HTTP 409)."""


# --- Reading ------------------------------------------------------------------------------


def asked_by_kind(question: WishQuestion) -> str:
    """``admin`` or ``audioarr``: who asked, without the login (never shown in the app)."""
    return "admin" if question.asked_by else "audioarr"


def state_of(question: WishQuestion, wish: Wish, *, today: date) -> QuestionState:
    """The state as the app shows it: an open question without its reason is obsolete."""
    if question.state is QuestionState.OPEN and not still_open(question, wish, today=today):
        return QuestionState.OBSOLETE
    return question.state


def can_change(question: WishQuestion, wish: Wish) -> bool:
    """``True`` while an answer can be taken back or changed: the wish is still where the
    answer left it. A search may have run since, a download not. While a search runs right
    now, it waits: the search still works with the answer. Fields the answer did not touch
    may have changed meanwhile, an admin's edits stay."""
    if question.state is not QuestionState.ANSWERED or not question.undo:
        return False
    if wish.status is WishStatus.SEARCHING:
        return False
    before = question.undo.get("before") or {}
    after = question.undo.get("after") or {}
    if wish.book_id != after.get("book_id") and wish.status is not WishStatus.AWAITING_APPROVAL:
        # The search switched the book, for example to the other language. An admin may
        # change the book while the wish waits for approval; that does not count.
        return False
    moved = before.get("book_id") != after.get("book_id")
    now = _snapshot(wish)
    for name in _FIELDS:
        if moved and name in _WITH_BOOK:
            continue  # what the search found for the other book goes with it
        if before.get(name) != after.get(name) and now[name] != after.get(name):
            return False
    status = WishStatus(str(after.get("status")))
    return wish.status is status or (status in _SEARCHING and wish.status in _SEARCHING)


async def change_refusal(session: AsyncSession, question: WishQuestion) -> str | None:
    """Why the answer to ``question`` cannot be taken back or changed now, ``None`` when it
    can. Beyond ``can_change``: no newer question is open, nobody else wished the book the
    wish would go back to, and a book kept in mind was not requested on its release yet."""
    wish = question.wish
    if question.state is QuestionState.ANSWERED and wish.status is WishStatus.SEARCHING:
        return "AudioARR sucht gerade danach, gleich geht es wieder"
    if not can_change(question, wish) or question.undo is None:
        return "Das lässt sich nicht mehr ändern"
    newer = await open_question(session, wish.id)
    if newer is not None and newer.id != question.id:
        return "Inzwischen gibt es eine neue Frage dazu"
    undo = question.undo
    before = undo.get("before") or {}
    after = undo.get("after") or {}
    moved = before.get("book_id") != after.get("book_id")
    target = before.get("book_id") if moved else wish.book_id
    if (
        WishStatus(str(before.get("status"))) in OPEN_STATUSES
        and target is not None
        and (moved or wish.status not in OPEN_STATUSES)
    ):
        # The wish opens again, or goes back to its book from before the answer: nobody else
        # may have wished that book meanwhile.
        other = await open_wish_for_book(session, int(target))
        if other is not None and other.id != wish.id:
            return "Für das Buch ist inzwischen eine andere Anfrage offen"
        if moved and await owned_item(session, int(target)) is not None:
            return "Das Buch ist inzwischen in der Bibliothek"
    item = await _kept_item(session, undo)
    if item is not None and item.handled_at is not None:
        return "Das Buch wurde zum Erscheinen schon angefragt"
    return None


async def _kept_item(session: AsyncSession, undo: dict[str, Any]) -> WatchlistItem | None:
    """The watchlist entry "Für später merken" made, if it is still there as it was made."""
    item_id = undo.get("watchlist_item_id")
    if item_id is None:
        return None
    query = select(WatchlistItem).where(WatchlistItem.id == int(item_id))
    if undo.get("watchlist_book_id") is not None:
        query = query.where(WatchlistItem.book_id == int(undo["watchlist_book_id"]))
    if undo.get("watchlist_user_id") is not None:
        query = query.where(WatchlistItem.user_id == int(undo["watchlist_user_id"]))
    return await session.scalar(query)


def undo_until(question: WishQuestion) -> datetime | None:
    if question.state is not QuestionState.ANSWERED or question.answered_at is None:
        return None
    return question.answered_at + UNDO_WINDOW


async def open_question(session: AsyncSession, wish_id: int) -> WishQuestion | None:
    """The open question of a wish, whether or not it still has its reason."""
    return await session.scalar(
        select(WishQuestion)
        .where(WishQuestion.wish_id == wish_id, WishQuestion.state == QuestionState.OPEN)
        .order_by(WishQuestion.id.desc())
        .limit(1)
    )


def question_load_options() -> list[Any]:
    """What output of a question needs: the wish (with its parent), the offer."""
    return [
        selectinload(WishQuestion.wish).selectinload(Wish.parent),
        selectinload(WishQuestion.offer_book),
        selectinload(WishQuestion.offer_edition),
    ]


_mine = mine


async def questions_of(
    session: AsyncSession,
    *,
    login: str | None,
    states: Sequence[QuestionState] | None = None,
    wish_id: int | None = None,
    options: Sequence[Any] | None = None,
) -> list[WishQuestion]:
    """Questions, newest first. ``login``: only about the wishes of this person; ``None``
    for everyone (managers). ``states`` as stored; obsolete ones may still be stored open.
    ``wish_id``: about this wish and, for a series wish, its volumes. ``options``: loader
    options instead of ``question_load_options``."""
    query = select(WishQuestion).options(
        *(options if options is not None else question_load_options())
    )
    if login is not None:
        query = query.where(_mine(login))
    if states is not None:
        query = query.where(WishQuestion.state.in_(list(states)))
    if wish_id is not None:
        volumes = select(Wish.id).where(Wish.parent_id == wish_id)
        query = query.where(or_(WishQuestion.wish_id == wish_id, WishQuestion.wish_id.in_(volumes)))
    return list(await session.scalars(query.order_by(WishQuestion.id.desc())))


async def open_questions_by_wish(
    session: AsyncSession, wishes: Sequence[Wish], *, today: date
) -> dict[int, WishQuestion]:
    """The open question shown with each of ``wishes`` (top wishes), by wish id: its own, or
    the oldest one of its volumes. Questions without their reason are left out."""
    if not wishes:
        return {}
    by_id = {wish.id: wish for wish in wishes}
    rows = await session.scalars(
        select(WishQuestion)
        .join(Wish, WishQuestion.wish_id == Wish.id)
        .where(
            WishQuestion.state == QuestionState.OPEN,
            or_(Wish.id.in_(list(by_id)), Wish.parent_id.in_(list(by_id))),
        )
        .options(*question_load_options())
        .order_by(WishQuestion.id)
    )
    found: dict[int, WishQuestion] = {}
    for question in rows:
        wish = question.wish
        top = wish.id if wish.id in by_id else wish.parent_id
        if top is None or top in found or not still_open(question, wish, today=today):
            continue
        found[top] = question
    return found


async def open_count(session: AsyncSession, login: str, *, today: date) -> int:
    """How many questions wait for ``login`` (the number on "Meine Hörbücher")."""
    rows = await session.scalars(
        select(WishQuestion)
        .where(_mine(login), WishQuestion.state == QuestionState.OPEN)
        .options(selectinload(WishQuestion.wish))
    )
    return sum(still_open(question, question.wish, today=today) for question in rows)


async def asking_wishes(session: AsyncSession, wish_ids: Sequence[int], *, today: date) -> set[int]:
    """Which of ``wish_ids`` have an open question, for ``WishRef.asks_you``: about the wish
    itself, one of its volumes or, for a volume, its series. Questions without their reason
    are left out."""
    ids = set(wish_ids)
    if not ids:
        return set()
    known = await session.execute(select(Wish.id, Wish.parent_id).where(Wish.id.in_(list(ids))))
    parents: dict[int, int | None] = {row.id: row.parent_id for row in known}
    related = ids | {parent for parent in parents.values() if parent is not None}
    rows = await session.scalars(
        select(WishQuestion)
        .join(Wish, WishQuestion.wish_id == Wish.id)
        .where(
            WishQuestion.state == QuestionState.OPEN,
            or_(Wish.id.in_(list(related)), Wish.parent_id.in_(list(ids))),
        )
        .options(selectinload(WishQuestion.wish))
    )
    asked = {question.wish for question in rows if still_open(question, question.wish, today=today)}
    found: set[int] = set()
    for wish in asked:
        found |= {wish.id, wish.parent_id or wish.id} & ids
        found |= {wish_id for wish_id, parent in parents.items() if parent == wish.id}
    return found


# --- Asking -------------------------------------------------------------------------------


async def ask_question(
    session: AsyncSession,
    wish: Wish,
    reason: QuestionReason,
    *,
    by: str | None,
    text: str | None = None,
    params: dict[str, Any] | None = None,
    offer_book: Book | None = None,
    offer_edition: Edition | None = None,
    now: datetime | None = None,
) -> WishQuestion:
    """Ask the person who requested ``wish``. Flushes, does not commit.

    ``by``: login of the admin who asks, ``None`` for AudioARR. ``text``: an admin's own words
    (needed for ``own_question``); without it the app words the question from ``reason`` and
    ``params``. ``offer_book``/``offer_edition``: what "yes" switches the wish to.
    """
    now = now or utcnow()
    text = _clean(text)
    if by is None and reason in ADMIN_REASONS:
        raise ValueError(f"{reason} is asked by an admin")
    if by is not None and reason not in ADMIN_REASONS:
        raise QuestionError("Diese Frage stellt AudioARR selbst, wenn es so weit ist")
    if not wish.requested_by:
        raise QuestionError("Den Wunsch hat niemand angefragt, den man fragen könnte")
    if reason in ADMIN_REASONS and (
        wish.parent_id is not None or wish.status is not WishStatus.AWAITING_APPROVAL
    ):
        raise QuestionConflict("Nachfragen geht nur, solange der Wunsch auf Freigabe wartet")
    if reason not in ADMIN_REASONS and wish.status not in _SEARCHING:
        raise QuestionConflict("AudioARR fragt nur, solange es nach dem Buch sucht")
    if reason in _BOOK_ONLY and wish.book_id is None:
        raise QuestionError("Diese Frage passt nur zu einem einzelnen Buch, nicht zu einer Serie")
    if reason is QuestionReason.OWN_QUESTION and text is None:
        raise QuestionError("Bitte schreib dazu, was du fragen willst")
    existing = await open_question(session, wish.id)
    if existing is not None and by is None and still_open(existing, wish, today=now.date()):
        raise QuestionConflict("Zu dem Wunsch ist schon eine Frage offen")
    facts = dict(params or {})
    offer_book, offer_edition = await _check_offer(
        session, wish, reason, offer_book, offer_edition, facts
    )
    if existing is not None:
        # An admin who asks again or turns the wish down replaces the open question; one
        # that lost its reason makes room anyway.
        existing.state = QuestionState.OBSOLETE
        existing.closed_at = now
    question = WishQuestion(
        wish_id=wish.id,
        reason=reason,
        state=QuestionState.OPEN,
        asked_by=by,
        text=text,
        params=facts,
        offer_book_id=offer_book.id if offer_book is not None else None,
        offer_edition_id=offer_edition.id if offer_edition is not None else None,
        asked_at=now,
    )
    session.add(question)
    await session.flush()
    if reason is QuestionReason.NOT_POSSIBLE:
        await reject_wish(session, wish, by=by, reason=text, question_id=question.id)
    record(
        session,
        "wish.asked",
        f"Rückfrage an {wish.requested_by}: {REASON_WORDS[reason]}",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data=_event_data(question, wish),
    )
    await session.flush()
    return question


async def turn_down(session: AsyncSession, wish: Wish, *, by: str, reason: str | None) -> None:
    """Reject ``wish``, which waits for approval. Someone who asked for it gets the question
    "Geht gerade nicht" with ``reason`` instead of a bare rejection; it rejects the wish
    underneath. Flushes, does not commit."""
    if wish.requested_by and wish.parent_id is None and wish.status is WishStatus.AWAITING_APPROVAL:
        await ask_question(session, wish, QuestionReason.NOT_POSSIBLE, by=by, text=reason)
    else:
        await reject_wish(session, wish, by=by, reason=reason)


async def _check_offer(
    session: AsyncSession,
    wish: Wish,
    reason: QuestionReason,
    book: Book | None,
    edition: Edition | None,
    facts: dict[str, Any],
) -> tuple[Book | None, Edition | None]:
    if edition is not None and book is None and edition.book_id != wish.book_id:
        book = await session.get(Book, edition.book_id)
    if reason is QuestionReason.AUDIO_DRAMA_ONLY:
        if edition is None or edition.kind is not EditionKind.AUDIO_DRAMA:
            raise QuestionError("Bitte wähle die Hörspiel-Ausgabe, die AudioARR holen soll")
    elif reason is QuestionReason.OTHER_NARRATOR:
        if edition is not None and edition.book_id != wish.book_id:
            raise QuestionError("Die andere Lesung muss eine Ausgabe desselben Buchs sein")
        if wish.wanted_narrator:
            facts.setdefault("narrator", wish.wanted_narrator)
        if edition is not None and edition.narrators:
            facts.setdefault("offer_narrator", ", ".join(edition.narrators))
    elif reason is QuestionReason.COLLECTION_ONLY:
        if book is None or book.id == wish.book_id:
            raise QuestionError("Bitte wähle die Sammlung, in der es den Band gibt")
    elif reason in (QuestionReason.IN_LIBRARY, QuestionReason.OTHER_LANGUAGE) and book is None:
        raise ValueError(f"{reason} needs the book it offers")
    elif reason not in (QuestionReason.IN_LIBRARY, QuestionReason.OTHER_LANGUAGE):
        book, edition = None, None
    if book is not None:
        facts.setdefault("title", book.title)
        facts.setdefault("language", book.language.value)
        facts.setdefault("wanted_language", wish.language.value)
        facts.setdefault("same_language", book.language is wish.language)
        if reason in ADMIN_REASONS and book.id != wish.book_id:
            owned = await owned_item(session, book.id)
            if owned is not None:
                raise QuestionError(f"„{book.title}“ ist schon in der Bibliothek")
            other = await open_wish_for_book(session, book.id)
            if other is not None and other.id != wish.id:
                raise QuestionError(f"„{book.title}“ ist schon gewünscht")
    return book, edition


# --- Answering ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Answered:
    question: WishQuestion
    to_search: list[int]
    """Book wishes the caller queues a search for."""


async def answer_question(
    session: AsyncSession,
    question: WishQuestion,
    answer: QuestionAnswer,
    *,
    user: User,
    text: str | None = None,
    today: date,
    now: datetime | None = None,
) -> Answered:
    """``user`` answers. Flushes, does not commit. ``question.wish`` must be loaded."""
    wish = question.wish
    if not still_open(question, wish, today=today):
        raise QuestionConflict("Die Frage ist nicht mehr offen")
    to_search = await _answer(session, question, answer, user=user, text=text, now=now)
    _record_answer(session, question, wish, user, changed=False)
    await session.flush()
    return Answered(question, to_search)


async def change_answer(
    session: AsyncSession,
    question: WishQuestion,
    answer: QuestionAnswer,
    *,
    user: User,
    text: str | None = None,
    today: date,
    now: datetime | None = None,
) -> Answered:
    """Answer again: the first answer is taken back, the new one applies. Flushes."""
    wish = question.wish
    if question.state is QuestionState.OPEN:
        return await answer_question(
            session, question, answer, user=user, text=text, today=today, now=now
        )
    if question.answer is answer and _clean(text) == question.answer_text:
        return Answered(question, [])
    await _undo(session, question, user=user, today=today)
    to_search = await _answer(session, question, answer, user=user, text=text, now=now)
    _record_answer(session, question, wish, user, changed=True)
    await session.flush()
    return Answered(question, to_search)


async def undo_answer(
    session: AsyncSession, question: WishQuestion, *, user: User, today: date
) -> Answered:
    """Take an answer back: the wish is as before and the question open again. Flushes."""
    wish = question.wish
    to_search = await _undo(session, question, user=user, today=today)
    record(
        session,
        "wish.answer_undone",
        f"{user.login} hat die Antwort auf eine Rückfrage zurückgenommen",
        actor=_actor(user.login),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={
            "question_id": question.id,
            "reason": question.reason.value,
            "requested_by": wish.requested_by,
        },
    )
    await session.flush()
    return Answered(question, to_search)


async def _answer(
    session: AsyncSession,
    question: WishQuestion,
    answer: QuestionAnswer,
    *,
    user: User,
    text: str | None,
    now: datetime | None,
) -> list[int]:
    wish = question.wish
    text = _clean(text)
    if (
        question.reason is QuestionReason.OWN_QUESTION
        and answer is QuestionAnswer.YES
        and text is None
    ):
        raise QuestionError("Bitte schreib deine Antwort dazu")
    before = _snapshot(wish)
    extras: dict[str, Any] = {}
    to_search = await _apply(session, question, wish, answer, user=user, extras=extras, now=now)
    question.state = QuestionState.ANSWERED
    question.answer = answer
    question.answer_text = text
    question.answered_by = user.login
    question.answered_at = now or utcnow()
    question.closed_at = None
    question.undo = {"before": before, "after": _snapshot(wish), **extras}
    await session.flush()
    return to_search


async def _apply(
    session: AsyncSession,
    question: WishQuestion,
    wish: Wish,
    answer: QuestionAnswer,
    *,
    user: User,
    extras: dict[str, Any],
    now: datetime | None,
) -> list[int]:
    """What an answer does to the wish. Returns the book wishes to search for."""
    yes = answer is QuestionAnswer.YES
    reason = question.reason
    login = user.login
    try:
        match reason:
            case QuestionReason.ABRIDGED_ONLY:
                wish.wanted_version = WishVersion.ANY if yes else WishVersion.UNABRIDGED
                return _search(wish) if yes else []
            case QuestionReason.OTHER_LANGUAGE:
                if yes:
                    await accept_fallback(session, wish, by=login)
                    return _search(wish)
                await decline_fallback(session, wish, by=login)
                return []
            case QuestionReason.NOT_RELEASED | QuestionReason.LONG_NOT_FOUND:
                if not yes:
                    await _end(session, wish, by=login)
                return []
            case QuestionReason.IN_LIBRARY:
                if yes:
                    await _take_owned(session, question, wish, now=now)
                    return []
                return _search(wish)
            case QuestionReason.AUDIO_DRAMA_ONLY:
                if not yes:
                    await _end(session, wish, by=login)
                    return []
                await change_awaiting_wish(
                    session,
                    wish,
                    book=await _offered(session, question),
                    edition_id=question.offer_edition_id,
                    by=login,
                )
                return await _approve(session, question, wish)
            case QuestionReason.OTHER_NARRATOR:
                if yes:
                    await change_awaiting_wish(
                        session,
                        wish,
                        narrator=None,
                        edition_id=question.offer_edition_id or wish.edition_id,
                        by=login,
                    )
                return await _approve(session, question, wish)
            case QuestionReason.COLLECTION_ONLY:
                if yes:
                    await change_awaiting_wish(
                        session, wish, book=await _offered(session, question), by=login
                    )
                return await _approve(session, question, wish)
            case QuestionReason.OWN_QUESTION:
                return []
            case QuestionReason.NOT_POSSIBLE:
                if yes:
                    await _keep_in_mind(session, wish, user, extras, today=(now or utcnow()).date())
                return []
    except AlreadyWishedError as exc:
        # The person answers in the request app: in its words.
        raise QuestionConflict(exc.portal) from None
    except (WishError, FallbackError, WatchlistError) as exc:
        raise QuestionConflict(str(exc)) from None
    return []


async def _offered(session: AsyncSession, question: WishQuestion) -> Book | None:
    if question.offer_book_id is None:
        return None
    return await session.get(Book, question.offer_book_id)


def _search(wish: Wish) -> list[int]:
    return [wish.id] if wish.book_id is not None and wish.status in _SEARCHING else []


async def _approve(session: AsyncSession, question: WishQuestion, wish: Wish) -> list[int]:
    return await approve_wish(
        session,
        wish,
        by=question.asked_by,
        message="Freigegeben nach der Antwort auf eine Rückfrage",
        data={"question_id": question.id, "by_answer": True},
    )


async def _end(session: AsyncSession, wish: Wish, *, by: str) -> None:
    """End the request because the person said so. A volume counts for its series again."""
    wish.status = WishStatus.CANCELLED
    wish.status_message = "Nach einer Rückfrage beendet"
    record(
        session,
        "wish.cancelled",
        "Nach einer Rückfrage beendet",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={"by_answer": True},
    )
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)
    await session.flush()


async def _take_owned(
    session: AsyncSession, question: WishQuestion, wish: Wish, *, now: datetime | None
) -> None:
    """ "Ja, jetzt hören": the book in the library answers the wish."""
    book = await _offered(session, question)
    owned = await owned_item(session, book.id) if book is not None else None
    if book is None or owned is None:
        raise QuestionConflict("Das Buch ist nicht mehr in der Bibliothek")
    wish.book_id = book.id
    wish.language = book.language
    wish.edition_id = None
    wish.status = WishStatus.FULFILLED
    wish.status_message = f"Schon in der Bibliothek: „{book.title}“"
    wish.fulfilled_at = now or utcnow()
    record(
        session,
        "wish.found_in_library",
        wish.status_message,
        wish_id=wish.id,
        book_id=book.id,
        data={"by_question": question.id, "library_item_id": owned.id},
    )
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)


async def _keep_in_mind(
    session: AsyncSession, wish: Wish, user: User, extras: dict[str, Any], *, today: date
) -> None:
    """ "Für später merken": the book goes on the watchlist, only kept in mind (the release
    day does not request what an admin just turned down), a series is followed."""
    if wish.book_id is not None:
        existing = await session.scalar(
            select(WatchlistItem.id).where(
                WatchlistItem.user_id == user.id, WatchlistItem.book_id == wish.book_id
            )
        )
        book = await session.get(Book, wish.book_id)
        if book is None:
            return
        item = await add_book(session, user, book, request_on_release=False)
        if existing is None:
            extras["watchlist_item_id"] = item.id
            extras["watchlist_book_id"] = book.id
            extras["watchlist_user_id"] = user.id
    elif wish.series_id is not None:
        series = await session.get(Series, wish.series_id)
        if series is None:
            return
        existing = await session.scalar(
            select(SeriesFollow.id).where(
                SeriesFollow.user_id == user.id, SeriesFollow.series_id == series.id
            )
        )
        follow = await follow_series(session, user, series, today=today)
        if existing is None:
            extras["series_follow_id"] = follow.id
            extras["series_id"] = series.id


async def _undo(
    session: AsyncSession, question: WishQuestion, *, user: User, today: date
) -> list[int]:
    wish = question.wish
    refusal = await change_refusal(session, question)
    if refusal is not None or question.undo is None:
        raise QuestionConflict(refusal or "Das lässt sich nicht mehr ändern")
    undo = question.undo
    before = undo.get("before") or {}
    after = undo.get("after") or {}
    status = WishStatus(str(before.get("status")))
    item = await _kept_item(session, undo)
    if item is not None and item.user_id == user.id:
        await session.execute(delete(WatchlistItem).where(WatchlistItem.id == item.id))
    follow_id = undo.get("series_follow_id")
    if follow_id is not None:
        follow = await session.get(SeriesFollow, int(follow_id))
        if (
            follow is not None
            and follow.user_id == user.id
            and follow.series_id == undo.get("series_id", wish.series_id)
        ):
            await unfollow_series(session, user, follow.id, today=today)
    found = wish.status is WishStatus.FULFILLED and status is not WishStatus.FULFILLED
    _restore(wish, before, after)
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)
    question.state = QuestionState.OPEN
    question.answer = None
    question.answer_text = None
    question.answered_by = None
    question.answered_at = None
    question.undo = None
    await session.flush()
    # "Ja, jetzt hören" stopped the search: it goes on.
    return _search(wish) if found else []


_FIELDS = (
    "book_id",
    "language",
    "edition_id",
    "wanted_version",
    "wanted_narrator",
    "fallback_state",
    "fallback_book_id",
    "fallback_choice",
)
"""What an answer may change besides the status. Taking it back restores only those of them
the answer changed; ``can_change`` makes sure nobody changed them since."""
_WITH_BOOK = ("fallback_state", "fallback_book_id", "fallback_checked_at")
"""What belongs to the book of a wish, like ``change_awaiting_wish`` treats it: when an answer
moved the wish to another book, taking it back puts these back together with the book,
whatever the search found for the other book meanwhile."""
_SNAPSHOT = ("status", "status_message", "fulfilled_at", "fallback_checked_at", *_FIELDS)


def _snapshot(wish: Wish) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for name in _SNAPSHOT:
        value = getattr(wish, name)
        if isinstance(value, datetime):
            value = value.isoformat()
        elif hasattr(value, "value"):
            value = value.value
        values[name] = value
    return values


_KINDS: dict[str, Any] = {
    "language": Language,
    "wanted_version": WishVersion,
    "fallback_state": FallbackState,
    "fallback_choice": FallbackLanguage,
}


def _restore(wish: Wish, before: dict[str, Any], after: dict[str, Any]) -> None:
    """Put back what the answer changed (``before`` and ``after`` from ``_snapshot``)."""

    def value(name: str) -> Any:
        raw = before.get(name)
        kind = _KINDS.get(name)
        return kind(raw) if kind is not None and raw is not None else raw

    def moment(name: str) -> datetime | None:
        raw = before.get(name)
        return datetime.fromisoformat(raw) if raw else None

    was = WishStatus(before["status"])
    if before.get("status") != after.get("status") or (
        # The answer only searched again, and the search moved the wish since ("Wartet: …",
        # not found): it is as before the answer again.
        wish.status is not was and wish.status in _SEARCHING and was in _SEARCHING
    ):
        wish.status = was
        wish.status_message = before.get("status_message")
        wish.fulfilled_at = moment("fulfilled_at")
    elif before.get("status_message") != after.get("status_message") and (
        wish.status_message == after.get("status_message")
    ):
        wish.status_message = before.get("status_message")
    moved = before.get("book_id") != after.get("book_id")
    for name in _FIELDS:
        if before.get(name) != after.get(name) or (moved and name in _WITH_BOOK):
            setattr(wish, name, value(name))
    if moved:
        wish.fallback_checked_at = moment("fallback_checked_at")


def _record_answer(
    session: AsyncSession, question: WishQuestion, wish: Wish, user: User, *, changed: bool
) -> None:
    answer = question.answer.value if question.answer is not None else None
    words = ANSWER_WORDS[question.reason][question.answer or QuestionAnswer.NO]
    message = "Antwort geändert" if changed else "Antwort auf eine Rückfrage"
    record(
        session,
        "wish.answered",
        f"{message}: {words}" + (f", „{question.answer_text}“" if question.answer_text else ""),
        actor=_actor(user.login),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={
            "question_id": question.id,
            "reason": question.reason.value,
            "answer": answer,
            "text": question.answer_text,
            "changed": changed,
            "requested_by": wish.requested_by,
            "asked_by": asked_by_kind(question),
        },
    )


# --- Admins: change and withdraw ----------------------------------------------------------


async def edit_question(
    session: AsyncSession, question: WishQuestion, *, text: str | None, by: str
) -> None:
    """Change the words of an open question. ``None``: the app words it again. Flushes."""
    if question.state is not QuestionState.OPEN:
        raise QuestionConflict("Die Frage ist nicht mehr offen")
    text = _clean(text)
    if question.reason is QuestionReason.OWN_QUESTION and text is None:
        raise QuestionError("Bitte schreib dazu, was du fragen willst")
    question.text = text
    wish = question.wish
    if question.reason is QuestionReason.NOT_POSSIBLE and wish.status is WishStatus.REJECTED:
        wish.status_message = f"Abgelehnt: {text}" if text else "Abgelehnt"
    record(
        session,
        "wish.question_changed",
        "Rückfrage geändert",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={"question_id": question.id, "reason": question.reason.value},
    )
    await session.flush()


async def withdraw_question(session: AsyncSession, question: WishQuestion, *, by: str) -> None:
    """Take an open question back. Taking back "geht gerade nicht" lets the wish wait for
    approval again. Flushes."""
    if question.state is not QuestionState.OPEN:
        raise QuestionConflict("Die Frage ist nicht mehr offen")
    wish = question.wish
    if question.reason is QuestionReason.NOT_POSSIBLE and wish.status is WishStatus.REJECTED:
        await _reopen_rejected(session, wish)
    question.state = QuestionState.WITHDRAWN
    question.closed_at = utcnow()
    record(
        session,
        "wish.question_withdrawn",
        "Rückfrage zurückgezogen",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={"question_id": question.id, "reason": question.reason.value},
    )
    await session.flush()


async def _reopen_rejected(session: AsyncSession, wish: Wish) -> None:
    """Let a wish turned down with "geht gerade nicht" wait for approval again, unless the book
    or series was wished again or came into the library meanwhile. A volume in that situation
    stays turned down; its series still waits."""
    if wish.book_id is not None:
        if await owned_item(session, wish.book_id) is not None:
            raise QuestionConflict("Das Buch ist inzwischen in der Bibliothek")
        other = await open_wish_for_book(session, wish.book_id)
        if other is not None and other.id != wish.id:
            raise QuestionConflict("Für das Buch ist inzwischen eine andere Anfrage offen")
    elif wish.series_id is not None:
        other = await session.scalar(
            select(Wish).where(
                Wish.series_id == wish.series_id,
                Wish.parent_id.is_(None),
                Wish.status.in_(OPEN_STATUSES),
                Wish.id != wish.id,
            )
        )
        if other is not None:
            raise QuestionConflict("Für die Serie ist inzwischen eine andere Anfrage offen")
    targets = [wish]
    if wish.series_id is not None and wish.book_id is None:
        targets += list(await session.scalars(select(Wish).where(Wish.parent_id == wish.id)))
    for target in targets:
        if target.status is not WishStatus.REJECTED:
            continue
        if target is not wish and target.book_id is not None:
            other = await open_wish_for_book(session, target.book_id)
            if (other is not None and other.id != target.id) or await owned_item(
                session, target.book_id
            ) is not None:
                continue
        target.status = WishStatus.AWAITING_APPROVAL
        target.status_message = AWAITING_MESSAGE


# --- AudioARR asks by itself -------------------------------------------------------------


async def ask_by_itself(
    session: AsyncSession, *, general: GeneralSettings, now: datetime, agent: str | None = None
) -> int:
    """Ask what AudioARR finds out while it looks for a book (``portal.ask_automatically``):
    a release day that moved far later, a book the search found only abridged, a counterpart
    in the other language that only the language model named, and a request not found for
    ``LONG_NOT_FOUND_AFTER``. Only book requests of someone who can answer (``answerers``),
    not volumes of a series and not upgrades. ``general``: the settings the search falls back
    by. ``agent``: the login the chat agent answers for (``hermes.follow.answering_login``).
    Returns how many were asked. Reads first and writes only the questions it asks. Flushes,
    does not commit.

    "Already in the library" is asked by the search itself, before it looks
    (``in_library_pause``)."""
    asked: Counter[str] = Counter()
    due = [
        *await _moved_release_due(session, now=now),
        *await _abridged_only_due(session, general, now=now),
        *await _other_language_due(session, general, now=now),
        *await _long_not_found_due(session, general, now=now),
    ]
    people = await answerers(session, agent=agent) if due else set()
    for wish, reason, offer, params in due:
        login = wish.requested_by
        if login not in people or asked[login] >= MAX_ASKED_PER_RUN:
            continue
        try:
            await ask_question(
                session, wish, reason, by=None, params=params, offer_book=offer, now=now
            )
        except QuestionError:
            continue  # another question waits, or the wish moved on meanwhile
        asked[login] += 1
    return sum(asked.values())


def _asked_by_itself_query() -> Any:
    """Book requests of a person, nothing open to answer, the last search did not fail."""
    return select(Wish).where(
        Wish.requested_by.is_not(None),
        Wish.book_id.is_not(None),
        Wish.parent_id.is_(None),
        Wish.replaces_item_id.is_(None),
        or_(Wish.status_message.is_(None), Wish.status_message.not_like(f"{_SEARCH_FAILED}%")),
        ~exists().where(WishQuestion.wish_id == Wish.id, WishQuestion.state == QuestionState.OPEN),
    )


async def _moved_release_due(
    session: AsyncSession, *, now: datetime
) -> list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]]:
    """Requests waiting for a release day (``pending``) that Audible moved later since they
    have their book (``book.release_moved``, ``core/catalog.py``) to a day more than
    ``MOVED_RELEASE_AHEAD`` ahead: does the person still want it then? Later means later than
    the day the request knew (the day before the first move after it got its book: when it
    was made, or when an admin or an answer switched it to another book; ``_holding_since``)
    and than every day it was asked about before, so a day that moved back earlier asks
    nothing. Moves before ``ASKING_SINCE`` count as known, so the update does not ask about
    old ones. Decided from the state on every run: a request that had another question open
    is asked once that one is answered, and a day that moved later and back between two runs
    asks nothing."""
    ahead = now.date() + MOVED_RELEASE_AHEAD
    rows = list(
        await session.scalars(
            _asked_by_itself_query()
            .join(Book, Book.id == Wish.book_id)
            .where(
                Wish.status == WishStatus.PENDING,
                Book.release_date > ahead,
                # No day yet is nothing to ask about: the request simply goes on waiting.
                Book.release_date < UNKNOWN_DAY_FROM,
            )
            .options(selectinload(Wish.book))
            .order_by(Wish.id)
        )
    )
    if not rows:
        return []
    moves: dict[int, list[HistoryEvent]] = {}
    for event in await session.scalars(
        select(HistoryEvent)
        .where(
            HistoryEvent.event_type == RELEASE_MOVED_EVENT,
            HistoryEvent.book_id.in_(sorted({wish.book_id or 0 for wish in rows})),
            HistoryEvent.occurred_at >= ASKING_SINCE,
        )
        .order_by(HistoryEvent.id)
    ):
        moves.setdefault(event.book_id or 0, []).append(event)
    asked: dict[int, list[date]] = {}
    for question in await session.scalars(
        select(WishQuestion).where(
            WishQuestion.wish_id.in_([wish.id for wish in rows]),
            WishQuestion.reason == QuestionReason.NOT_RELEASED,
        )
    ):
        day = _date_param(question, "release_date")
        if day is not None:
            asked.setdefault(question.wish_id, []).append(day)
    holding = await _holding_since(session, rows)
    due: list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]] = []
    for wish in rows:
        book = wish.book
        of_book = moves.get(wish.book_id or 0, [])
        if wish.id not in holding:
            after = [event for event in of_book if event.occurred_at > wish.created_at]
        elif (since := holding[wish.id]) is not None:
            after = [event for event in of_book if event.id > since]
        else:
            continue  # switched to its book without a record: no day it knew to compare with
        # From "no day yet" to a day is no move.
        first = next((event for event in after if not is_undated(_day_before(event))), None)
        known = _day_before(first) if first is not None else None
        if book is None or book.release_date is None or known is None:
            continue
        if book.release_date <= max([known, *asked.get(wish.id, [])]):
            continue
        params = {"release_date": book.release_date.isoformat(), "before": known.isoformat()}
        due.append((wish, QuestionReason.NOT_RELEASED, None, params))
    return due


def _day_before(event: HistoryEvent) -> date | None:
    """The release day a book had before the move ``event`` tells of."""
    return _iso_date((event.data or {}).get("before"))


async def _holding_since(session: AsyncSession, wishes: Sequence[Wish]) -> dict[int, int | None]:
    """Since which history event each of ``wishes`` has the book it has now: the first event
    of the wish that names this book (``wish.created``, or ``wish.changed`` when an admin or an
    answer switched it). A move recorded before is one the request knew: it got the book with
    that day. Back on a book it had before (an answer taken back or changed, the fallback
    undone), the first time counts, so a move while it had another book is not taken as
    known. Only wishes whose events name a book are in the result; ``None`` for a wish whose
    events never name its book (switched without a record), whose moves are then not counted
    at all."""
    books = {wish.id: wish.book_id for wish in wishes}
    first: dict[int, int | None] = {}
    for wish_id, book_id, event_id in await session.execute(
        select(HistoryEvent.wish_id, HistoryEvent.book_id, HistoryEvent.id)
        .where(HistoryEvent.wish_id.in_(list(books)), HistoryEvent.book_id.is_not(None))
        .order_by(HistoryEvent.id)
    ):
        if wish_id is None:
            continue
        if first.get(wish_id) is None:
            first[wish_id] = event_id if book_id == books.get(wish_id) else None
    return first


async def _abridged_only_due(
    session: AsyncSession, general: GeneralSettings, *, now: datetime
) -> list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]]:
    """Requests whose search found the book only abridged: a hit that is certainly the book
    and that only its abridged version turned away (``ABRIDGED_KEY``, ``core/search.py``),
    while neither the request nor the profile allows one. Asked once per request. Not for a
    request pinned to an edition, nor while the search has hits for a person to judge or the
    book comes with a pack another wish downloads. ``params.runtime_minutes``: the length of
    an abridged edition, if the catalog knows one."""
    rows = list(
        await session.scalars(
            _asked_by_itself_query()
            .where(
                Wish.status == WishStatus.NOT_FOUND,
                Wish.wanted_version.is_(None),
                Wish.edition_id.is_(None),
                exists().where(Release.wish_id == Wish.id),
                ~exists().where(
                    WishQuestion.wish_id == Wish.id,
                    WishQuestion.reason == QuestionReason.ABRIDGED_ONLY,
                ),
            )
            .options(selectinload(Wish.book).selectinload(Book.editions))
            .order_by(Wish.id)
        )
    )
    if not rows:
        return []
    flagged: set[int] = set()
    by_id = {wish.id: wish for wish in rows}
    for release in await session.scalars(select(Release).where(Release.wish_id.in_(list(by_id)))):
        wish = by_id[release.wish_id] if release.wish_id is not None else None
        if (
            wish is not None
            and (release.attributes or {}).get(ABRIDGED_KEY) is True
            and release_book_id(release, wish) == wish.book_id
        ):
            flagged.add(wish.id)
    due: list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]] = []
    for wish in rows:
        if wish.id not in flagged or wish.book is None:
            continue
        if await _has_hits(session, wish, general, now.date()):
            continue
        if await _comes_with_pack(session, wish):
            continue
        runtime = next(
            (
                edition.runtime_minutes
                for edition in rank_editions(wish.book.editions)
                if edition.abridged is True and edition.runtime_minutes
            ),
            None,
        )
        params = {"runtime_minutes": runtime} if runtime else {}
        due.append((wish, QuestionReason.ABRIDGED_ONLY, None, params))
    return due


async def _other_language_due(
    session: AsyncSession, general: GeneralSettings, *, now: datetime
) -> list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]]:
    """Requests whose only counterpart is one the language model suggested, asked once per
    counterpart; again ``LONG_NOT_FOUND_AFTER`` after a question that ended unanswered (for
    example ``_moot``). A decided fallback is no longer ``suggested``, so it is not asked about;
    only an undone answer or a new suggestion makes it so again. A sure one is taken
    by the search without asking, as the person chose a fallback language for it. Not when the
    search would not take the counterpart after a "yes": the wished book has hits for a person
    to judge first, the fallback language was turned off or changed since, the counterpart is
    in the library or wished by someone else, or the wished book comes with a pack another
    wish downloads."""
    rows = await session.scalars(
        _asked_by_itself_query()
        .where(
            Wish.status.in_(list(_SEARCHING)),
            Wish.fallback_state == FallbackState.SUGGESTED,
            Wish.fallback_book_id.is_not(None),
            ~exists().where(
                WishQuestion.wish_id == Wish.id,
                WishQuestion.reason == QuestionReason.OTHER_LANGUAGE,
                WishQuestion.offer_book_id == Wish.fallback_book_id,
                or_(
                    WishQuestion.state != QuestionState.OBSOLETE,
                    WishQuestion.closed_at > now - LONG_NOT_FOUND_AFTER,
                ),
            ),
        )
        .options(selectinload(Wish.book))
        .order_by(Wish.id)
    )
    today = now.date()
    due: list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]] = []
    for wish in rows:
        offer = await session.get(Book, wish.fallback_book_id)
        if offer is None or not await _would_fall_back(session, wish, offer, general, today):
            continue
        if await fallback_obstacle(session, wish, offer) is not None:
            continue
        if await _has_hits(session, wish, general, today) or await _comes_with_pack(session, wish):
            continue
        due.append((wish, QuestionReason.OTHER_LANGUAGE, offer, {}))
    return due


async def _would_fall_back(
    session: AsyncSession, wish: Wish, offer: Book, general: GeneralSettings, today: date
) -> bool:
    """``True`` while the search would look for ``offer`` once the person says yes
    (``jobs/pipeline.py``). ``wish.book`` must be loaded."""
    languages = await languages_for(session, general, wish.requested_by)
    return fallback_for(wish, languages, today) is offer.language


async def _long_not_found_due(
    session: AsyncSession, general: GeneralSettings, *, now: datetime
) -> list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]]:
    """Requests searched for ``LONG_NOT_FOUND_AFTER`` without finding anything
    (``_searched_since``), and not before ``ASKING_SINCE`` and the last answer about them
    (``_DECIDED`` included). Not while the search has hits for a person to pick, a release it
    may not load by itself or could not hand to the download client, while the search itself
    fails, or while the book comes with a pack another wish downloads. Asked again at the
    earliest ``ASK_AGAIN_AFTER`` after the last such question, or ``LONG_NOT_FOUND_AFTER``
    after one was asked or lost its reason unanswered (``_moot``). Leaves out in one query
    what was asked or decided lately, so the hourly run stays cheap with many old requests."""
    cutoff = now - LONG_NOT_FOUND_AFTER
    if cutoff < ASKING_SINCE:
        return []
    recent = now - ASK_AGAIN_AFTER
    rows = await session.scalars(
        _asked_by_itself_query()
        .where(
            Wish.status == WishStatus.NOT_FOUND,
            Wish.created_at <= cutoff,
            ~exists().where(
                WishQuestion.wish_id == Wish.id,
                or_(
                    WishQuestion.answered_at > cutoff,
                    (WishQuestion.reason == QuestionReason.LONG_NOT_FOUND)
                    & or_(
                        WishQuestion.asked_at > cutoff,
                        WishQuestion.closed_at > cutoff,
                        (WishQuestion.state != QuestionState.OBSOLETE)
                        & or_(WishQuestion.asked_at >= recent, WishQuestion.answered_at >= recent),
                    ),
                ),
            ),
            ~exists().where(
                HistoryEvent.wish_id == Wish.id,
                HistoryEvent.event_type.in_([*_RESTARTED, *_DECIDED]),
                HistoryEvent.occurred_at > cutoff,
            ),
        )
        .options(selectinload(Wish.book))
        .order_by(Wish.id)
    )
    due: list[tuple[Wish, QuestionReason, Book | None, dict[str, Any]]] = []
    for wish in rows:
        released = wish.book.release_date if wish.book is not None else None
        if released is not None and _midnight(released) > cutoff:
            continue
        if await _has_hits(session, wish, general, now.date()):
            continue
        if await _comes_with_pack(session, wish):
            continue
        since = await _searched_since(session, wish)
        due.append((wish, QuestionReason.LONG_NOT_FOUND, None, {"days": (now - since).days}))
    return due


async def _has_hits(
    session: AsyncSession, wish: Wish, general: GeneralSettings, today: date
) -> bool:
    """``True`` when a search found a release that no rule rejects and the search would take:
    one of the wished book, or of the counterpart the person agreed to while the search still
    looks for it."""
    books = {wish.book_id, preferred_book_id(wish)}
    if await _takes_counterpart(session, wish, general, today):
        books.add(wish.fallback_book_id)
    releases = await session.scalars(
        select(Release).where(
            Release.wish_id == wish.id,
            func.coalesce(func.json_array_length(Release.rejections), 0) == 0,
        )
    )
    return any(release_book_id(release, wish) in books for release in releases)


async def _takes_counterpart(
    session: AsyncSession, wish: Wish, general: GeneralSettings, today: date
) -> bool:
    """``True`` while the search looks for the counterpart the person agreed to (``ready``),
    as ``jobs/pipeline.py`` decides it."""
    if wish.fallback_state is not FallbackState.READY or wish.fallback_book_id is None:
        return False
    offer = await session.get(Book, wish.fallback_book_id)
    return (
        offer is not None
        and await _would_fall_back(session, wish, offer, general, today)
        and await fallback_obstacle(session, wish, offer) is None
    )


async def _comes_with_pack(session: AsyncSession, wish: Wish) -> bool:
    """``True`` while another wish downloads a pack that holds the book of ``wish``."""
    return await covering_download(session, wish, ACTIVE_STAGES) is not None


async def _searched_since(session: AsyncSession, wish: Wish) -> datetime:
    """Since when AudioARR looks for the book of ``wish`` without a break: the request, its
    release day, or the last restart (``_RESTARTED``)."""
    moments = [wish.created_at]
    restarted = await session.scalar(
        select(func.max(HistoryEvent.occurred_at)).where(
            HistoryEvent.wish_id == wish.id, HistoryEvent.event_type.in_(_RESTARTED)
        )
    )
    if restarted is not None:
        moments.append(restarted)
    released = wish.book.release_date if wish.book is not None else None
    if released is not None:
        moments.append(_midnight(released))
    return max(moments)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


# --- The search asks first ---------------------------------------------------------------


def waits_for_answer(*, agent: str | None) -> ColumnElement[bool]:
    """SQL: the search of a wish waits for the answer to ``in_library`` (``in_library_pause``):
    the question is open and someone can answer it (``answerers``, ``agent`` as there).
    ``search.missing`` leaves such wishes out, so they do not take the places of the others;
    once the question ends without an answer they are due as before."""
    can_answer: ColumnElement[bool] = Wish.requested_by.in_(select(User.login))
    if agent:
        can_answer = can_answer | (Wish.requested_by == agent)
    waiting = exists().where(
        WishQuestion.wish_id == Wish.id,
        WishQuestion.state == QuestionState.OPEN,
        WishQuestion.reason == QuestionReason.IN_LIBRARY,
    )
    return waiting & can_answer


async def in_library_pause(
    session: AsyncSession, wish: Wish, *, ask: bool, now: datetime, agent: str | None = None
) -> WishQuestion | None:
    """The question ``in_library`` that holds the search of ``wish`` back, asked now if
    needed: the book is in the library in another form, so AudioARR asks before it loads
    something the person may have already (``jobs/pipeline.py``). ``None``: search.

    Another form is another book of the catalog in the same language that is the same work
    (``owned_elsewhere``: Audible lists the edition apart), or the counterpart in the other
    language the search knows (``wish.fallback_book_id``). No lookup of its own. ``ask``:
    ``portal.ask_automatically``; an open question holds the search back either way. Only book
    requests of someone who can answer (``answerers``, ``agent`` as there), not volumes of a
    series and not upgrades; each book is offered once. Flushes, does not commit.
    ``wish.book`` must be loaded. A question nobody can answer any more (the chat agent was
    turned off) does not hold the search back: it would wait for ever."""
    today = now.date()
    login = wish.requested_by
    answerable = bool(login) and (
        login == agent or bool(await session.scalar(select(exists().where(User.login == login))))
    )
    question = await open_question(session, wish.id)
    if question is not None and still_open(question, wish, today=today):
        if question.reason is not QuestionReason.IN_LIBRARY:
            return None  # another question waits; it does not stop the search
        if question.offer_book_id is not None and await owned_item(session, question.offer_book_id):
            return question if answerable else None
        question.state = QuestionState.OBSOLETE  # the book left the library meanwhile
        question.closed_at = now
        await session.flush()
    if (
        not ask
        or not answerable
        or wish.parent_id is not None
        or wish.book is None
        or wish.replaces_item_id is not None
        or wish.status not in _SEARCHING
    ):
        return None
    offered = set(
        await session.scalars(
            select(WishQuestion.offer_book_id).where(
                WishQuestion.wish_id == wish.id,
                WishQuestion.reason == QuestionReason.IN_LIBRARY,
            )
        )
    )
    for book, item in await _owned_forms(session, wish):
        if book.id in offered:
            continue
        try:
            return await ask_question(
                session,
                wish,
                QuestionReason.IN_LIBRARY,
                by=None,
                params={"library_item_id": item.id},
                offer_book=book,
                now=now,
            )
        except QuestionError:
            return None
    return None


async def _owned_forms(session: AsyncSession, wish: Wish) -> list[tuple[Book, LibraryItem]]:
    """Books in the library that are the book of ``wish`` in another form, the same language
    first; not the counterpart the person declined. ``wish.book`` must be loaded."""
    found: list[tuple[Book, LibraryItem]] = []
    book = wish.book
    if book is None:
        return found
    for item_id in (await owned_elsewhere(session, [book])).values():
        item = await session.get(LibraryItem, item_id)
        other = await session.get(Book, item.book_id) if item is not None else None
        if item is not None and other is not None and other.id != book.id:
            found.append((other, item))
    if (
        wish.fallback_book_id is not None
        and wish.fallback_book_id != book.id
        # The person said no to that edition already.
        and wish.fallback_state is not FallbackState.DECLINED
    ):
        other = await session.get(Book, wish.fallback_book_id)
        item = await owned_item(session, wish.fallback_book_id)
        if other is not None and item is not None:
            found.append((other, item))
    return found


# --- Jobs ---------------------------------------------------------------------------------


async def close_obsolete(
    session: AsyncSession, *, now: datetime, general: GeneralSettings | None = None
) -> int:
    """Write down that open questions lost their reason. Returns how many. Flushes.
    ``general``: also close what AudioARR asked by itself when the search moved on, as
    ``_moot`` says."""
    rows = await session.scalars(
        select(WishQuestion)
        .where(WishQuestion.state == QuestionState.OPEN)
        .options(selectinload(WishQuestion.wish).selectinload(Wish.book))
    )
    closed = 0
    for question in rows:
        if (
            not still_open(question, question.wish, today=now.date())
            or await _offer_taken(session, question)
            or (general is not None and await _moot(session, question, general, now))
        ):
            question.state = QuestionState.OBSOLETE
            question.closed_at = now
            closed += 1
    await session.flush()
    return closed


async def _moot(
    session: AsyncSession, question: WishQuestion, general: GeneralSettings, now: datetime
) -> bool:
    """``True`` when a question AudioARR asked by itself would not be asked now: the search
    found something to judge or load meanwhile (also unabridged after ``abridged_only``), the
    book comes with a pack of another wish, (``other_language``) the search would no longer
    fall back to the counterpart offered, or (``not_released``) the release day moved again.
    ``question.wish.book`` must be loaded."""
    reason = question.reason
    if reason is QuestionReason.NOT_RELEASED:
        book = question.wish.book
        return book is None or book.release_date != _date_param(question, "release_date")
    if reason not in (
        QuestionReason.LONG_NOT_FOUND,
        QuestionReason.OTHER_LANGUAGE,
        QuestionReason.ABRIDGED_ONLY,
    ):
        return False
    wish, today = question.wish, now.date()
    if await _has_hits(session, wish, general, today) or await _comes_with_pack(session, wish):
        return True
    if reason is not QuestionReason.OTHER_LANGUAGE or question.offer_book_id is None:
        return False
    offer = await session.get(Book, question.offer_book_id)
    return offer is None or not await _would_fall_back(session, wish, offer, general, today)


async def _offer_taken(session: AsyncSession, question: WishQuestion) -> bool:
    """``True`` when the other book offered was wished by someone else or came into the library
    since: "yes" could not switch the wish to it, or the search would not take the counterpart
    in the other language, any more. For ``in_library``: the book offered left the library."""
    wish = question.wish
    book_id = question.offer_book_id
    if question.reason is QuestionReason.IN_LIBRARY:
        return book_id is not None and await owned_item(session, book_id) is None
    if (
        question.reason
        not in (
            QuestionReason.COLLECTION_ONLY,
            QuestionReason.AUDIO_DRAMA_ONLY,
            QuestionReason.OTHER_LANGUAGE,
        )
        or book_id is None
        or book_id == wish.book_id
    ):
        return False
    if await owned_item(session, book_id) is not None:
        return True
    other = await open_wish_for_book(session, book_id)
    return other is not None and other.id != wish.id


async def remind_due(session: AsyncSession, *, now: datetime) -> int:
    """Bring up once more what waits for an answer since ``REMINDER_AFTER``. Flushes."""
    rows = await session.scalars(
        select(WishQuestion)
        .where(
            WishQuestion.state == QuestionState.OPEN,
            WishQuestion.reminder_sent_at.is_(None),
            WishQuestion.asked_at <= now - REMINDER_AFTER,
            WishQuestion.reason != QuestionReason.NOT_POSSIBLE,
        )
        .options(selectinload(WishQuestion.wish))
    )
    reminded = 0
    for question in rows:
        wish = question.wish
        if not still_open(question, wish, today=now.date()):
            continue
        question.reminder_sent_at = now
        record(
            session,
            "wish.question_reminded",
            f"Erinnerung an die Rückfrage an {wish.requested_by}",
            wish_id=wish.id,
            book_id=wish.book_id,
            series_id=wish.series_id,
            data={**_event_data(question, wish), "reminder": True},
        )
        reminded += 1
    await session.flush()
    return reminded


async def asked_before(
    session: AsyncSession, wish_id: int, reason: QuestionReason, *, since: datetime | None = None
) -> bool:
    """``True`` if ``wish_id`` was asked ``reason`` before (any state; ``since``: not
    earlier). AudioARR asks the same only once, ``long_not_found`` again after a while."""
    query = select(func.count(WishQuestion.id)).where(
        WishQuestion.wish_id == wish_id, WishQuestion.reason == reason
    )
    if since is not None:
        query = query.where(or_(WishQuestion.answered_at >= since, WishQuestion.asked_at >= since))
    return bool(await session.scalar(query))


_date_param = date_param
_iso_date = iso_date


def _event_data(question: WishQuestion, wish: Wish) -> dict[str, Any]:
    """What the history keeps of a question: enough for push, mail and chat to word it."""
    return {
        "question_id": question.id,
        "reason": question.reason.value,
        "asked_by": asked_by_kind(question),
        "params": dict(question.params or {}),
        "text": question.text,
        "logins": [wish.requested_by] if wish.requested_by else [],
        "requested_by": wish.requested_by,
    }


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise QuestionError(f"Höchstens {MAX_TEXT} Zeichen")
    return text or None


def _actor(login: str | None) -> str:
    return f"user:{login}" if login else "system"
