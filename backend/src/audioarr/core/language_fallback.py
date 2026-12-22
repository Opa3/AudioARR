"""Preferred language and fallback language of wishes.

``general.default_language`` is the preferred language, ``general.fallback_language`` the one
to fall back to. Whoever asks for a book can have own ones (``users.default_language`` and
``users.fallback_language``, set in the introduction or the profile): those come first for
their wishes (``languages_of``). A wish for a book in the preferred language that finds no
release takes the same work in the fallback language: the search looks for the wished book
first and, without a sure release, for the other one (``core/search.py``,
``jobs/pipeline.py``). The wish changes its book only when a release of the other one is
downloaded; ``preferred_book_id`` keeps what was wished first.

A book is one volume in one language, and Audible does not link a translation with its
original. Which book is the same work is found here (``find_counterpart``):

1. Audible is searched in the fallback language for the title and author of the wished book.
   A hit with nearly the same title by the same author is the same work, as for import lists
   (``core/lists/matching.py``). Such a counterpart is searched without asking.
2. Otherwise the language model names the title in the other language
   (``core/ai/other_language.py``), and Audible is searched for that title. The hit must be by
   the author of the wished book. The model only suggests (``core/ai/guard.py``): this
   counterpart waits at the wish until a person accepts it.

In both cases a volume of a series must carry the same volume number on both sides: German
editions are often split into more volumes than the original.

No fallback for upgrade wishes, wishes with a pinned edition, and books released less than
``NEW_RELEASE_GRACE`` ago (the tracker may not have the preferred edition yet).

The person asking can decide it for one wish (``Wish.fallback_choice``): never fall back, or
fall back to the other language whatever their own languages or the settings say and whatever
language the book has.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.ai.other_language import BookFacts, other_language_title
from audioarr.core.ai.service import AiService
from audioarr.core.catalog import add_edition, is_omnibus_position, position_sort
from audioarr.core.history import record
from audioarr.core.lists.matching import choose, search_query
from audioarr.core.search import FALLBACK_KEY, preferred_book_id
from audioarr.core.settings import GeneralSettings
from audioarr.core.types import FallbackLanguage, Language
from audioarr.core.users import find_user
from audioarr.core.wishes import open_wish_for_book, owned_item
from audioarr.db.models import Book, FallbackState, Release, User, Wish
from audioarr.integrations.metadata.base import EditionMetadata, MetadataProvider

FALLBACK_RECHECK = timedelta(days=30)
"""A counterpart that was not found is looked up again after this long."""
NEW_RELEASE_GRACE = timedelta(days=14)
"""A book this new does not fall back yet."""
SEARCH_LIMIT = 10

ADJECTIVE = {Language.DE: "deutsche", Language.EN: "englische"}
"""For "die englische Ausgabe"."""


class FallbackError(Exception):
    """The fallback cannot be taken or decided. The message is shown to the user."""


@dataclass(frozen=True, slots=True)
class Languages:
    """The language someone prefers and the one their wishes fall back to."""

    preferred: Language
    fallback: Language | None
    """``None``: wishes stay with their book."""


def languages_of(general: GeneralSettings, user: User | None = None) -> Languages:
    """What applies to the wishes of ``user``: each own choice where there is one, else the
    general setting. Without a user the general settings alone.

    The same language twice counts as no fallback. That also holds for someone who only chose
    an own preferred language that happens to be the general fallback language: the general
    setting is not turned around for them.
    """
    preferred = (user.default_language if user else None) or general.default_language
    choice = (user.fallback_language if user else None) or general.fallback_language
    fallback = None if choice is FallbackLanguage.NONE else Language(choice.value)
    return Languages(preferred, None if fallback is preferred else fallback)


async def languages_for(
    session: AsyncSession, general: GeneralSettings, login: str | None
) -> Languages:
    """``languages_of`` for the person with this login, e.g. ``wish.requested_by``. A wish of
    nobody (a list without owner, an older wish) follows the general settings."""
    user = await find_user(session, login) if login else None
    return languages_of(general, user)


def set_own_languages(
    user: User,
    general: GeneralSettings,
    *,
    preferred: Language | None = None,
    change_preferred: bool = False,
    fallback: FallbackLanguage | None = None,
    change_fallback: bool = False,
) -> None:
    """A person changes their own languages (``None``: back to the general setting).

    Whoever makes their fallback language their preferred one, and says nothing about the
    fallback, gets the two swapped: German then English becomes English then German, not
    English twice. That only happens to a fallback language the person chose themselves.
    """
    before = languages_of(general, user)
    if change_preferred:
        user.default_language = preferred
    if change_fallback:
        user.fallback_language = fallback
        return
    now = languages_of(general, user).preferred
    own = user.fallback_language
    if now is not before.preferred and own is not None and own.value == now.value:
        user.fallback_language = FallbackLanguage(before.preferred.value)


def fallback_language(languages: Languages, language: Language) -> Language | None:
    """The language a book in ``language`` falls back to, ``None`` for none."""
    if language is not languages.preferred:
        return None
    return languages.fallback


def chosen_fallback(choice: FallbackLanguage, language: Language) -> Language | None:
    """The language a wish for a book in ``language`` falls back to when the person asking
    chose ``choice`` with the request."""
    if choice is FallbackLanguage.NONE or choice.value == language.value:
        return None
    return Language(choice.value)


def fallback_for(wish: Wish, languages: Languages, today: date) -> Language | None:
    """The language ``wish`` may fall back to now. ``wish.book`` must be loaded. ``languages``
    are those of whoever asked for it (``languages_for``)."""
    book = wish.book
    if book is None or wish.replaces_item_id is not None or wish.edition_id is not None:
        return None
    if wish.preferred_book_id is not None:
        return None  # it has taken the fallback already
    if book.release_date is not None and today - book.release_date < NEW_RELEASE_GRACE:
        return None
    if wish.fallback_choice is not None:
        return chosen_fallback(wish.fallback_choice, book.language)
    return fallback_language(languages, book.language)


def needs_lookup(wish: Wish, now: datetime) -> bool:
    """Whether the counterpart of ``wish`` should be looked up (again)."""
    state = wish.fallback_state
    if state is None:
        return True
    if state is FallbackState.DECLINED:
        return False
    if state is FallbackState.UNKNOWN:
        checked = wish.fallback_checked_at
        return checked is None or now - checked >= FALLBACK_RECHECK
    return wish.fallback_book_id is None  # the book was removed from the catalog


@dataclass(frozen=True)
class Counterpart:
    """The same work in the fallback language, as Audible lists it."""

    edition: EditionMetadata
    sure: bool
    """Found by title and author alone. ``False``: the language model named the title."""
    reason: str


def _positions_fit(position: str | None, edition: EditionMetadata) -> bool:
    """A volume of a series is the same volume on both sides, as far as both name one."""
    other = next((ref.position for ref in edition.series if ref.position), None)
    if not position or not other:
        return True
    if is_omnibus_position(position) or is_omnibus_position(other):
        return position.replace(" ", "") == other.replace(" ", "")
    return position_sort(position) == position_sort(other)


def _same_work(
    title: str,
    authors: Sequence[str],
    position: str | None,
    hits: Sequence[EditionMetadata],
    language: Language,
) -> EditionMetadata | None:
    edition = choose(title, authors, hits, language=language).edition
    if edition is None or not _positions_fit(position, edition):
        return None
    return edition


async def find_counterpart(
    book: Book,
    language: Language,
    metadata: MetadataProvider,
    ai: AiService | None,
    *,
    wish_id: int | None = None,
) -> Counterpart | None:
    """The same work as ``book`` in ``language`` at the metadata provider, or ``None``.

    ``book`` needs its authors and series loaded. Raises ``IntegrationError`` when the provider
    fails and ``AiError`` when the language model does.
    """
    primary = next((link for link in book.series_links if link.is_primary), None)
    facts = BookFacts(
        title=book.title,
        subtitle=book.subtitle,
        authors=tuple(link.author.name for link in book.author_links),
        language=book.language,
        series=primary.series.name if primary is not None else None,
        position=primary.position if primary is not None else None,
    )
    return await counterpart_of(facts, language, metadata, ai, wish_id=wish_id, book_id=book.id)


async def counterpart_of(
    facts: BookFacts,
    language: Language,
    metadata: MetadataProvider,
    ai: AiService | None,
    *,
    wish_id: int | None = None,
    book_id: int | None = None,
) -> Counterpart | None:
    """As ``find_counterpart``, for a book that need not be in the catalog: the request
    dialog asks for the other language of an edition the provider just described."""
    authors = list(facts.authors)
    hits = await metadata.search(
        search_query(facts.title, authors), language=language, limit=SEARCH_LIMIT
    )
    edition = _same_work(facts.title, authors, facts.position, hits, language)
    if edition is not None:
        return Counterpart(edition, sure=True, reason="gleicher Titel und Autor")

    # Without an author nothing but the model's word would tie the two books together.
    if ai is None or not ai.configured or not authors:
        return None
    named = await other_language_title(ai, facts, language, wish_id=wish_id, book_id=book_id)
    if named is None:
        return None
    hits = await metadata.search(
        search_query(named.title, authors), language=language, limit=SEARCH_LIMIT
    )
    edition = _same_work(named.title, authors, facts.position, hits, language)
    if edition is None:
        return None
    return Counterpart(edition, sure=False, reason=named.reason or "Vorschlag der KI")


async def remember_counterpart(
    session: AsyncSession, wish: Wish, counterpart: Counterpart | None, *, now: datetime
) -> Book | None:
    """Keep the result of a lookup at the wish. Flushes, does not commit.

    The edition is taken into the catalog. A sure counterpart is searched from now on, one
    named by the language model waits for a person (``accept_fallback``).
    """
    wish.fallback_checked_at = now
    if counterpart is None:
        wish.fallback_book_id = None
        wish.fallback_state = FallbackState.UNKNOWN
        await session.flush()
        return None
    edition = await add_edition(session, counterpart.edition)
    book = await session.get(Book, edition.book_id)
    if book is None or book.id == wish.book_id:
        wish.fallback_book_id = None
        wish.fallback_state = FallbackState.UNKNOWN
        await session.flush()
        return None
    wish.fallback_book_id = book.id
    wish.fallback_state = FallbackState.READY if counterpart.sure else FallbackState.SUGGESTED
    adjective = ADJECTIVE[book.language]
    if counterpart.sure:
        message = f"Ausweichen möglich auf die {adjective} Ausgabe „{book.title}“"
    else:
        message = f"Vorschlag zum Ausweichen: die {adjective} Ausgabe „{book.title}“"
    record(
        session,
        "wish.fallback_found",
        f"{message} ({counterpart.reason})",
        wish_id=wish.id,
        book_id=wish.book_id,
        data={
            "fallback_book_id": book.id,
            "language": book.language.value,
            "sure": counterpart.sure,
            "reason": counterpart.reason,
        },
    )
    await session.flush()
    return book


async def fallback_obstacle(session: AsyncSession, wish: Wish, book: Book) -> str | None:
    """Why the wish cannot take ``book`` now, as a sentence for the status, or ``None``."""
    edition = f"Die {ADJECTIVE[book.language]} Ausgabe „{book.title}“"
    if await owned_item(session, book.id) is not None:
        return f"{edition} ist schon in der Bibliothek."
    other = await open_wish_for_book(session, book.id)
    if other is not None and other.id != wish.id:
        return f"{edition} ist schon gewünscht."
    return None


def suggestion_note(book: Book) -> str:
    return f"Vorschlag: auf die {ADJECTIVE[book.language]} Ausgabe „{book.title}“ ausweichen."


async def accept_fallback(session: AsyncSession, wish: Wish, *, by: str | None) -> Book:
    """A person accepts the suggested counterpart. Flushes, does not commit. The caller queues
    the search."""
    book = await _suggested(session, wish)
    wish.fallback_state = FallbackState.READY
    record(
        session,
        "wish.fallback_accepted",
        f"Ausweichen auf die {ADJECTIVE[book.language]} Ausgabe „{book.title}“ angenommen",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        data={"fallback_book_id": book.id},
    )
    await session.flush()
    return book


async def decline_fallback(session: AsyncSession, wish: Wish, *, by: str | None) -> None:
    """A person declines the suggested counterpart: the wish stays with its book and is not
    asked again. Flushes, does not commit."""
    book = await _suggested(session, wish)
    wish.fallback_state = FallbackState.DECLINED
    wish.fallback_book_id = None
    note = suggestion_note(book)
    if wish.status_message and note in wish.status_message:
        wish.status_message = wish.status_message.replace(note, "").strip() or None
    record(
        session,
        "wish.fallback_declined",
        f"Ausweichen auf die {ADJECTIVE[book.language]} Ausgabe „{book.title}“ abgelehnt",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        data={"fallback_book_id": book.id},
    )
    await session.flush()


async def _suggested(session: AsyncSession, wish: Wish) -> Book:
    book = (
        await session.get(Book, wish.fallback_book_id)
        if wish.fallback_state is FallbackState.SUGGESTED and wish.fallback_book_id is not None
        else None
    )
    if book is None:
        raise FallbackError("Für diesen Wunsch wartet kein Vorschlag zum Ausweichen")
    return book


def _fallback_tag(release: Release) -> int | None:
    tag = (release.attributes or {}).get(FALLBACK_KEY)
    if isinstance(tag, dict) and isinstance(tag.get("book_id"), int):
        return int(tag["book_id"])
    return None


async def follow_release(
    session: AsyncSession, wish: Wish, release: Release, *, by: str | None = None
) -> None:
    """Before a download: make the wish ask for the book ``release`` was found for.

    A release of the counterpart turns the wish into a wish for that book (the fallback is
    taken). A release of the book wished first turns it back. Flushes, does not commit.
    Raises ``FallbackError``.
    """
    target = _fallback_tag(release)
    if target is None:
        if wish.preferred_book_id is not None:
            await back_to_preferred(session, wish)
        return
    if target == wish.book_id:
        return
    if target != wish.fallback_book_id or wish.fallback_state is FallbackState.DECLINED:
        raise FallbackError(
            "Das Release gehört zu einer Ausgabe, auf die der Wunsch nicht mehr ausweicht. "
            "Bitte neu suchen."
        )
    book = await session.get(Book, target)
    if book is None:
        raise FallbackError("Die Ausgabe zum Ausweichen gibt es nicht mehr")
    obstacle = await fallback_obstacle(session, wish, book)
    if obstacle is not None:
        raise FallbackError(obstacle)
    previous = await session.get(Book, wish.book_id) if wish.book_id is not None else None
    wish.preferred_book_id = preferred_book_id(wish)
    wish.book = book
    wish.language = book.language
    wish.edition_id = None
    wish.fallback_state = FallbackState.READY
    before = (
        f"Kein Release der {ADJECTIVE[previous.language]}n Ausgabe „{previous.title}“ gefunden"
        if previous is not None
        else "Kein Release gefunden"
    )
    record(
        session,
        "wish.fell_back",
        f"{before}, ausgewichen auf die {ADJECTIVE[book.language]} Ausgabe „{book.title}“",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=book.id,
        data={"preferred_book_id": wish.preferred_book_id, "fallback_book_id": book.id},
    )
    await session.flush()


async def back_to_preferred(session: AsyncSession, wish: Wish) -> bool:
    """A wish that took the fallback asks for the book wished first again, for example after
    the download of the other edition failed. Flushes, does not commit.

    Returns ``False`` and leaves the wish with the other edition when the first book is gone
    or has another open wish by now.
    """
    if wish.preferred_book_id is None:
        return False
    book = await session.get(Book, wish.preferred_book_id)
    if book is None:
        return False
    other = await open_wish_for_book(session, book.id)
    if other is not None and other.id != wish.id:
        return False
    wish.book = book
    wish.language = book.language
    wish.edition_id = None
    wish.preferred_book_id = None
    record(
        session,
        "wish.fallback_undone",
        f"Sucht wieder zuerst die {ADJECTIVE[book.language]} Ausgabe „{book.title}“",
        wish_id=wish.id,
        book_id=book.id,
    )
    await session.flush()
    return True


def _actor(login: str | None) -> str:
    return f"user:{login}" if login else "system"
