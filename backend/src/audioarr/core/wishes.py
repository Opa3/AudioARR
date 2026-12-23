"""Wishes: what someone wants in the library (AP-140, AP-142, AP-143).

A wish asks for one book in one language, or for a series. A series wish gets one child wish
per volume that is neither owned nor wished already. Searching, downloading and importing
work on book wishes only; the status of a series wish follows from its children.

Wishes of portal users (AP-145) start in ``awaiting_approval`` and wait for an admin, who
approves (the search starts) or rejects them. Approval always covers the whole wish, for a
series wish all its volumes. Before that, whoever approves may change the book (another
language or edition), pin an edition or pick a quality profile (AP-181).

With the request a person can say more than the book (``WishOptions``): a note in their own
words, the version (abridged or not), a narrator, and whether the wish may fall back to the
other language. Version and narrator are rules of the search (``core/releases/scoring.py``),
the note is for people. The volumes of a series wish take the rules of the series wish.
"""

from collections.abc import Collection, Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position, same_title, title_parts
from audioarr.core.history import record
from audioarr.core.library.unlocks import UnlockReason, unlock_for
from audioarr.core.types import FallbackLanguage, Language
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    BookAuthor,
    Edition,
    FallbackState,
    ImportJob,
    ImportStatus,
    LibraryItem,
    QualityProfile,
    Series,
    SeriesBook,
    Wish,
    WishStatus,
    WishVersion,
)

OPEN_STATUSES = frozenset(
    {
        WishStatus.AWAITING_APPROVAL,
        WishStatus.PENDING,
        WishStatus.SEARCHING,
        WishStatus.NOT_FOUND,
        WishStatus.DOWNLOADING,
        WishStatus.IMPORTING,
        WishStatus.NEEDS_ATTENTION,
        WishStatus.CONVERTING,
    }
)
"""A wish in one of these states is still being worked on."""

CLOSED_STATUSES = frozenset(WishStatus) - OPEN_STATUSES


class WishError(Exception):
    """A wish cannot be created or changed. The message is shown to the user."""


class AlreadyWishedError(WishError):
    def __init__(self, message: str, wish_id: int, *, portal: str | None = None) -> None:
        super().__init__(message)
        self.wish_id = wish_id
        self.portal = portal or message
        """The message in the words of the request portal."""


class AlreadyOwnedError(WishError):
    def __init__(self, message: str, library_item_id: int) -> None:
        super().__init__(message)
        self.library_item_id = library_item_id


class ProfileNotFoundError(WishError):
    pass


class WishAction(StrEnum):
    """What a person can do with a wish in its current state."""

    SEARCH = "search"
    """Search now (or again)."""
    PICK_RELEASE = "pick_release"
    """Look at the search results and pick one by hand."""
    DECIDE = "decide"
    """An import or the download itself needs a person: the decision on the wish page."""
    RETRY = "retry"
    CANCEL = "cancel"
    """Admins: cancel. Portal users: withdraw the own wish while nothing is downloaded
    (``WITHDRAWABLE``)."""
    APPROVE = "approve"
    REJECT = "reject"
    ACCEPT_FALLBACK = "accept_fallback"
    """Take the suggested edition in the fallback language when the wished one is not found
    (``core/language_fallback.py``)."""
    DECLINE_FALLBACK = "decline_fallback"


AWAITING_MESSAGE = "Wartet auf Freigabe durch einen Admin"

_ACTIONS: dict[WishStatus, tuple[WishAction, ...]] = {
    WishStatus.AWAITING_APPROVAL: (WishAction.APPROVE, WishAction.REJECT, WishAction.CANCEL),
    WishStatus.PENDING: (WishAction.SEARCH, WishAction.CANCEL),
    WishStatus.SEARCHING: (WishAction.CANCEL,),
    WishStatus.NOT_FOUND: (WishAction.SEARCH, WishAction.PICK_RELEASE, WishAction.CANCEL),
    WishStatus.DOWNLOADING: (WishAction.CANCEL,),
    WishStatus.IMPORTING: (WishAction.CANCEL,),
    WishStatus.NEEDS_ATTENTION: (WishAction.DECIDE, WishAction.CANCEL),
    WishStatus.CONVERTING: (),
    WishStatus.FULFILLED: (),
    WishStatus.FAILED: (WishAction.RETRY, WishAction.PICK_RELEASE, WishAction.CANCEL),
    WishStatus.CANCELLED: (WishAction.RETRY,),
    WishStatus.REJECTED: (),
}


_FALLBACK_DECISION = frozenset({WishStatus.PENDING, WishStatus.NOT_FOUND})
"""A suggested edition in the fallback language is decided while the wish finds nothing."""

WITHDRAWABLE = frozenset(
    {
        WishStatus.AWAITING_APPROVAL,
        WishStatus.PENDING,
        WishStatus.SEARCHING,
        WishStatus.NOT_FOUND,
    }
)
"""Nothing is downloaded yet: the person who asked may withdraw the wish themself."""


def withdrawable(wish: Wish) -> bool:
    """A book or series wish (not a volume) that stands, with every volume, in
    ``WITHDRAWABLE``. The volumes of a series wish must be loaded (``wish.children``)."""
    if wish.parent_id is not None or wish.status not in WITHDRAWABLE:
        return False
    if wish.series_id is None:
        return True
    return all(child.status in WITHDRAWABLE for child in wish.children)


def next_actions(
    wish: Wish, *, admin: bool = True, viewer: str | None = None
) -> tuple[WishAction, ...]:
    """The actions the UI offers for a wish.

    A series wish can only be approved, rejected or cancelled as a whole, and the volumes of a
    series wish waiting for approval offer nothing of their own. Portal users (``admin`` false)
    can only withdraw a wish they asked for themselves (``viewer``, their login), as long as
    nothing is downloaded (``withdrawable``); the wishes of others they may only see. A wish
    with a suggested edition in the fallback language also offers to accept or decline it.
    """
    if not admin:
        own = viewer is not None and wish.requested_by == viewer
        return (WishAction.CANCEL,) if own and withdrawable(wish) else ()
    if wish.status is WishStatus.AWAITING_APPROVAL:
        return _ACTIONS[wish.status] if wish.parent_id is None else ()
    if wish.series_id is not None:
        return (WishAction.CANCEL,) if wish.status in OPEN_STATUSES else ()
    if (
        wish.fallback_state is FallbackState.SUGGESTED
        and wish.fallback_book_id is not None
        and wish.status in _FALLBACK_DECISION
    ):
        return (*_ACTIONS[wish.status], WishAction.ACCEPT_FALLBACK, WishAction.DECLINE_FALLBACK)
    return _ACTIONS[wish.status]


def series_status(children: Iterable[Wish]) -> WishStatus:
    """Status of a series wish, derived from its volumes.

    Problems come first (so they are seen), then work in progress, then the result.
    """
    statuses = {child.status for child in children}
    if not statuses:
        return WishStatus.FULFILLED
    for status in (
        WishStatus.NEEDS_ATTENTION,
        WishStatus.FAILED,
        WishStatus.CONVERTING,
        WishStatus.IMPORTING,
        WishStatus.DOWNLOADING,
        WishStatus.SEARCHING,
        WishStatus.PENDING,
        WishStatus.NOT_FOUND,
        WishStatus.AWAITING_APPROVAL,
    ):
        if status in statuses:
            return status
    if WishStatus.FULFILLED in statuses:
        return WishStatus.FULFILLED
    if WishStatus.REJECTED in statuses:
        return WishStatus.REJECTED
    return WishStatus.CANCELLED


NOTE_MAX_LENGTH = 500
NARRATOR_MAX_LENGTH = 200


@dataclass(frozen=True)
class WishOptions:
    """What the person asking chose beyond the book."""

    note: str | None = None
    """For whoever approves the wish or picks a release by hand."""
    version: WishVersion | None = None
    """Only this version fulfils the wish. ``None``: the quality profile decides."""
    narrator: str | None = None
    """A release that names other narrators is not taken."""
    fallback: FallbackLanguage | None = None
    """The language the wish falls back to, ``none`` for never. ``None``: the person's own
    languages apply, else the setting ``general.fallback_language``."""

    def rules(self) -> dict[str, object]:
        """The columns of a wish that the search reads; volumes take them from their series."""
        return {
            "wanted_version": self.version,
            "wanted_narrator": self.narrator,
            "fallback_choice": self.fallback,
        }


NO_OPTIONS = WishOptions()

_VERSION_WORDS = {
    WishVersion.UNABRIDGED: "nur ungekürzt",
    WishVersion.ABRIDGED: "nur gekürzt",
    WishVersion.ANY: "gekürzt oder ungekürzt",
}
_LANGUAGE_NAMES = {Language.DE: "Deutsch", Language.EN: "Englisch"}


def options_of(wish: Wish) -> WishOptions:
    return WishOptions(
        note=wish.note,
        version=wish.wanted_version,
        narrator=wish.wanted_narrator,
        fallback=wish.fallback_choice,
    )


def options_text(options: WishOptions, language: Language) -> str | None:
    """Version, narrator and language choice in words, for the history. ``language``: the
    language of the wished book."""
    words: list[str] = []
    if options.version is not None:
        words.append(_VERSION_WORDS[options.version])
    if options.narrator:
        words.append(f"Sprecher {options.narrator}")
    if options.fallback is FallbackLanguage.NONE:
        words.append(f"nur {_LANGUAGE_NAMES[language]}")
    elif options.fallback is not None and options.fallback.value != language.value:
        words.append(f"sonst {_LANGUAGE_NAMES[Language(options.fallback.value)]}")
    return ", ".join(words) or None


def _options_data(options: WishOptions) -> dict[str, object]:
    data: dict[str, object] = {}
    if options.note:
        data["note"] = options.note
    if options.version is not None:
        data["version"] = options.version.value
    if options.narrator:
        data["narrator"] = options.narrator
    if options.fallback is not None:
        data["fallback_language"] = options.fallback.value
    return data


@dataclass
class SeriesWishResult:
    wish: Wish
    created: list[Wish] = field(default_factory=list)
    """Child wishes created for missing volumes, in reading order."""
    skipped: list[tuple[Book, str]] = field(default_factory=list)
    """Volumes that got no wish, with the reason: ``owned``, ``wished``, ``omnibus``,
    ``no_position``, ``deselected``."""
    unlocked: list[int] = field(default_factory=list)
    """Books unlocked for the person (``core/library/unlocks.py``): volumes that were there
    or that someone else wished, not unlocked for them before."""


async def resolve_profile(session: AsyncSession, profile_id: int | None) -> QualityProfile | None:
    """The given profile, or the default one for ``None``."""
    if profile_id is not None:
        profile = await session.get(QualityProfile, profile_id)
        if profile is None:
            raise ProfileNotFoundError(f"Qualitätsprofil {profile_id} gibt es nicht")
        return profile
    return await session.scalar(
        select(QualityProfile).order_by(QualityProfile.is_default.desc(), QualityProfile.id)
    )


async def owned_item(session: AsyncSession, book_id: int) -> LibraryItem | None:
    return await session.scalar(
        select(LibraryItem)
        .where(LibraryItem.book_id == book_id, LibraryItem.is_missing.is_(False))
        .order_by(LibraryItem.id)
    )


async def owned_elsewhere(session: AsyncSession, books: Sequence[Book]) -> dict[int, int]:
    """Folders holding ``books`` as another book of the catalog, by book id.

    Audible sometimes lists an older release under its own ASIN and series entry; a folder
    linked to that one should not make the volume count as missing. The same work: same
    main title, same language, a shared author, and not two volumes of one series.
    """
    if not books:
        return {}
    wanted = {title_parts(book.title)[0] for book in books}
    present: dict[int, tuple[Book, int]] = {}
    for book, item_id in await session.execute(
        select(Book, LibraryItem.id)
        .join(LibraryItem, LibraryItem.book_id == Book.id)
        .where(LibraryItem.is_missing.is_(False))
        .order_by(LibraryItem.id)
    ):
        if title_parts(book.title)[0] in wanted:
            present.setdefault(book.id, (book, item_id))
    if not present:
        return {}
    ids = {book.id for book in books} | set(present)
    authors: dict[int, set[int]] = {}
    for book_id, author_id in await session.execute(
        select(BookAuthor.book_id, BookAuthor.author_id).where(BookAuthor.book_id.in_(ids))
    ):
        authors.setdefault(book_id, set()).add(author_id)
    positions: dict[int, dict[int, str | None]] = {}
    for book_id, series_id, position in await session.execute(
        select(SeriesBook.book_id, SeriesBook.series_id, SeriesBook.position).where(
            SeriesBook.book_id.in_(ids)
        )
    ):
        positions.setdefault(book_id, {})[series_id] = position

    def other_volume(one: int, other: int) -> bool:
        mine, theirs = positions.get(one, {}), positions.get(other, {})
        return any(mine[series] != theirs[series] for series in mine.keys() & theirs.keys())

    found: dict[int, int] = {}
    for book in books:
        mine = authors.get(book.id, set())
        for other, item_id in present.values():
            if (
                other.language == book.language
                and same_title(book.title, other.title)
                and mine & authors.get(other.id, set())
                and not other_volume(book.id, other.id)
            ):
                found[book.id] = item_id
                break
    return found


async def open_wish_for_book(session: AsyncSession, book_id: int) -> Wish | None:
    return await session.scalar(
        select(Wish)
        .where(Wish.book_id == book_id, Wish.status.in_(OPEN_STATUSES))
        .order_by(Wish.id)
    )


async def wish_book(
    session: AsyncSession,
    book: Book,
    *,
    profile_id: int | None = None,
    edition_id: int | None = None,
    requested_by: str | None = None,
    needs_approval: bool = False,
    reason: str | None = None,
    created_by: str | None = None,
    options: WishOptions = NO_OPTIONS,
) -> Wish:
    """Create a wish for one book. Flushes, does not commit.

    Refuses books that are owned or already wished. With ``needs_approval`` the wish waits for
    an admin instead of being searched. ``reason`` tells in the history why the system wished
    it, for example through monitoring. ``created_by``: someone asked on behalf of
    ``requested_by`` (AP-181); the wish counts for ``requested_by``. ``options``: what the
    person chose with the request.
    """
    owned = await owned_item(session, book.id)
    if owned is not None:
        raise AlreadyOwnedError(f"„{book.title}“ ist schon in der Bibliothek", owned.id)
    existing = await open_wish_for_book(session, book.id)
    if existing is not None:
        raise AlreadyWishedError(
            f"„{book.title}“ ist schon gewünscht",
            existing.id,
            portal=f"„{book.title}“ ist schon angefragt",
        )
    profile = await resolve_profile(session, profile_id)

    wish = Wish(
        book_id=book.id,
        edition_id=edition_id,
        language=book.language,
        quality_profile_id=profile.id if profile and profile_id is not None else None,
        requested_by=requested_by,
        note=options.note,
        **options.rules(),
        **_initial_status(needs_approval),
    )
    session.add(wish)
    await session.flush()
    chosen = options_text(options, book.language)
    record(
        session,
        "wish.created",
        f"Gewünscht: {book.title}"
        + (f" ({reason})" if reason else "")
        + (f", {chosen}" if chosen else "")
        + _on_behalf(created_by, requested_by),
        actor=_actor(created_by or requested_by),
        wish_id=wish.id,
        book_id=book.id,
        data=_created_data(
            reason=reason, created_by=created_by, requested_by=requested_by, options=options
        ),
    )
    return wish


async def searchable_series_wish(session: AsyncSession, series_id: int) -> Wish | None:
    """The open wish for a whole series that new volumes can join.

    A series wish that waits for an admin does not count: the admin approved what it held.
    """
    return await session.scalar(
        select(Wish)
        .where(
            Wish.series_id == series_id,
            Wish.status.in_(OPEN_STATUSES - {WishStatus.AWAITING_APPROVAL}),
        )
        .order_by(Wish.id)
    )


async def add_volume_to_series_wish(
    session: AsyncSession, parent: Wish, book: Book, *, reason: str | None = None
) -> Wish:
    """Add a volume that appeared later to an open series wish. Flushes, does not commit.

    The caller has checked that the book is neither owned nor wished.
    """
    child = Wish(
        book_id=book.id,
        parent_id=parent.id,
        language=book.language,
        quality_profile_id=parent.quality_profile_id,
        requested_by=parent.requested_by,
        **options_of(parent).rules(),
    )
    session.add(child)
    await session.flush()
    record(
        session,
        "wish.created",
        f"Gewünscht: {book.title}" + (f" ({reason})" if reason else ""),
        actor="system",
        wish_id=child.id,
        book_id=book.id,
        series_id=parent.series_id,
        data={"series_wish_id": parent.id, **({"reason": reason} if reason else {})},
    )
    await refresh_parent(session, parent.id)
    return child


async def wish_series(
    session: AsyncSession,
    series: Series,
    *,
    profile_id: int | None = None,
    requested_by: str | None = None,
    needs_approval: bool = False,
    skip_book_ids: Collection[int] = (),
    created_by: str | None = None,
    options: WishOptions = NO_OPTIONS,
) -> SeriesWishResult:
    """Wish every missing volume of a series. Flushes, does not commit.

    Owned and already wished volumes are skipped, as are omnibus editions ("1-3") and volumes
    without a position. Refuses a series that is already wished as a whole. With
    ``needs_approval`` the series wish and its volumes wait for an admin. ``skip_book_ids``
    leaves out volumes someone deselected (like seasons in Seerr); if that leaves none of the
    missing ones, nothing is wished. ``created_by`` as for ``wish_book``. ``options``: the
    note stays with the series wish, version, narrator and language choice go to every volume.
    """
    existing = await session.scalar(
        select(Wish).where(Wish.series_id == series.id, Wish.status.in_(OPEN_STATUSES))
    )
    if existing is not None:
        raise AlreadyWishedError(
            f"Die Serie „{series.name}“ ist schon gewünscht",
            existing.id,
            portal=f"Die Serie „{series.name}“ ist schon angefragt",
        )
    profile = await resolve_profile(session, profile_id)
    links: Sequence[SeriesBook] = (
        await session.scalars(
            select(SeriesBook)
            .where(SeriesBook.series_id == series.id)
            .options(selectinload(SeriesBook.book))
            .order_by(SeriesBook.position_sort.is_(None), SeriesBook.position_sort)
        )
    ).all()
    # A volume present as another release (own ASIN, own series entry at Audible) is owned.
    elsewhere = await owned_elsewhere(session, [link.book for link in links])

    parent = Wish(
        series_id=series.id,
        language=series.language,
        quality_profile_id=profile.id if profile and profile_id is not None else None,
        requested_by=requested_by,
        note=options.note,
        **options.rules(),
    )
    session.add(parent)
    await session.flush()
    result = SeriesWishResult(wish=parent)

    for link in links:
        book = link.book
        if book.id in skip_book_ids:
            result.skipped.append((book, "deselected"))
        elif link.position is None:
            result.skipped.append((book, "no_position"))
        elif is_omnibus_position(link.position):
            result.skipped.append((book, "omnibus"))
        elif book.id in elsewhere or await owned_item(session, book.id) is not None:
            result.skipped.append((book, "owned"))
        elif await open_wish_for_book(session, book.id) is not None:
            result.skipped.append((book, "wished"))
        else:
            child = Wish(
                book_id=book.id,
                parent_id=parent.id,
                language=book.language,
                quality_profile_id=parent.quality_profile_id,
                requested_by=requested_by,
                **options.rules(),
                **_initial_status(needs_approval),
            )
            session.add(child)
            result.created.append(child)
    await session.flush()
    if not result.created and any(reason == "deselected" for _, reason in result.skipped):
        raise WishError("Kein fehlender Band ausgewählt")
    result.unlocked = await _unlock_skipped(session, result, elsewhere, requested_by)

    parent.status = series_status(result.created)
    if needs_approval:
        parent.status_message = AWAITING_MESSAGE
    if not result.created:
        parent.status_message = "Alle Bände sind schon vorhanden oder gewünscht"
        parent.status = WishStatus.FULFILLED
        parent.fulfilled_at = utcnow()
    chosen = options_text(options, series.language)
    record(
        session,
        "wish.created",
        f"Serie gewünscht: {series.name} ({len(result.created)} Bände)"
        + (f", {chosen}" if chosen else "")
        + _on_behalf(created_by, requested_by),
        actor=_actor(created_by or requested_by),
        wish_id=parent.id,
        series_id=series.id,
        data={
            "volumes": [child.id for child in result.created],
            **(
                _created_data(created_by=created_by, requested_by=requested_by, options=options)
                or {}
            ),
        },
    )
    return result


async def _unlock_skipped(
    session: AsyncSession,
    result: SeriesWishResult,
    elsewhere: dict[int, int],
    requested_by: str | None,
) -> list[int]:
    """The volumes a series request skipped because they are there or someone else wished
    them are unlocked for the person (``core/library/unlocks.py``): with
    ``audiobookshelf.only_own_books`` their account sees them, now or once they arrive.
    Returns the books not unlocked for them before."""
    skipped = {book.id for book, reason in result.skipped if reason in ("owned", "wished")}
    items = [elsewhere[book_id] for book_id in skipped if book_id in elsewhere]
    if items:
        # There as another book of the catalog: that book is the one in the library.
        present = await session.scalars(
            select(LibraryItem.book_id).where(
                LibraryItem.id.in_(items), LibraryItem.book_id.is_not(None)
            )
        )
        skipped |= {book_id for book_id in present if book_id is not None}
    return await unlock_for(session, requested_by, skipped, UnlockReason.SERIES)


async def cancel_wish(session: AsyncSession, wish: Wish, *, by: str | None = None) -> None:
    """Cancel a wish and, for a series wish, all its open volumes. Flushes, does not commit.

    Running downloads are not touched here; the download handling sees the cancelled wish.
    The history keeps where the wish stood (``data.from``, for the volumes it cancelled
    ``data.volumes_from``), so that ``core.undo.restore_wish`` can put it back.
    """
    targets = [wish]
    if wish.series_id is not None:
        targets += list(await session.scalars(select(Wish).where(Wish.parent_id == wish.id)))
    before: dict[str, object] = {"from": wish.status.value}
    volumes_from: dict[str, str] = {}
    for target in targets:
        if target.status in OPEN_STATUSES:
            if target is not wish:
                volumes_from[str(target.id)] = target.status.value
            target.status = WishStatus.CANCELLED
            target.status_message = "Abgebrochen"
    if volumes_from:
        before["volumes_from"] = volumes_from
    record(
        session,
        "wish.cancelled",
        "Wunsch abgebrochen",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data=before,
    )
    await close_waiting_imports(
        session,
        [target.id for target in targets if target.status is WishStatus.CANCELLED],
        "Der Wunsch wurde abgebrochen",
    )
    await session.flush()


async def close_waiting_imports(
    session: AsyncSession, wish_ids: Collection[int], message: str, *, keep: int | None = None
) -> list[int]:
    """End the imports of these wishes that wait for a decision. Returns their ids.

    Once a wish is settled otherwise (cancelled, or the book came into the library another
    way), nobody decides about such an import any more, and it would wait under "Importe"
    for good. ``keep``: the import that settled the wish. The download is left alone; it
    seeds as before. "Erneut ausführen" still works on an ended import.
    """
    if not wish_ids:
        return []
    jobs = [
        job
        for job in await session.scalars(
            select(ImportJob).where(
                ImportJob.wish_id.in_(list(wish_ids)),
                ImportJob.status == ImportStatus.NEEDS_ATTENTION,
            )
        )
        if job.id != keep
    ]
    now = utcnow()
    for job in jobs:
        job.status = ImportStatus.CANCELLED
        job.error = message
        job.finished_at = now
        entry = {"name": "plan", "status": "cancelled", "at": now.isoformat(), "message": message}
        # A new list, so that the JSON column notices the change.
        job.steps = [*(job.steps or []), entry]
    return [job.id for job in jobs]


RETRYABLE = frozenset({WishStatus.FAILED, WishStatus.CANCELLED})


async def retry_wish(session: AsyncSession, wish: Wish, *, by: str | None = None) -> None:
    """Open a failed or cancelled book wish again. Flushes, does not commit.

    The caller queues the search. Refused if the book came into the library or another wish
    for it is open in the meantime.
    """
    if wish.book_id is None:
        raise WishError("Nur Wünsche für einzelne Bücher lassen sich erneut versuchen")
    if wish.status not in RETRYABLE:
        raise WishError("Nur fehlgeschlagene oder abgebrochene Wünsche lassen sich wiederholen")
    owned = await owned_item(session, wish.book_id)
    if owned is not None:
        raise AlreadyOwnedError("Das Buch ist inzwischen in der Bibliothek", owned.id)
    other = await open_wish_for_book(session, wish.book_id)
    if other is not None and other.id != wish.id:
        raise AlreadyWishedError("Für das Buch ist schon ein anderer Wunsch offen", other.id)
    wish.status = WishStatus.PENDING
    wish.status_message = "Erneut versucht, wartet auf die Suche"
    if wish.parent_id is not None:
        parent = await session.get(Wish, wish.parent_id)
        if parent is not None and parent.status is WishStatus.CANCELLED:
            # The series wish counts its volumes again once one of them is open.
            parent.status = WishStatus.PENDING
        await refresh_parent(session, wish.parent_id)
    record(
        session,
        "wish.retried",
        "Wunsch erneut versucht",
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
    )
    await session.flush()


class NotAwaitingApprovalError(WishError):
    pass


def _check_awaiting(wish: Wish) -> None:
    if wish.parent_id is not None:
        raise WishError("Die Bände eines Serienwunschs werden mit der Serie freigegeben")
    if wish.status is not WishStatus.AWAITING_APPROVAL:
        raise NotAwaitingApprovalError("Der Wunsch wartet nicht auf eine Freigabe")


async def _with_children(session: AsyncSession, wish: Wish) -> list[Wish]:
    if wish.series_id is None:
        return [wish]
    return [wish, *await session.scalars(select(Wish).where(Wish.parent_id == wish.id))]


async def approve_wish(
    session: AsyncSession,
    wish: Wish,
    *,
    by: str | None,
    message: str = "Wunsch freigegeben",
    data: dict[str, object] | None = None,
) -> list[int]:
    """Approve a wish of a portal user. Flushes, does not commit.

    Returns the book wishes to search for; the caller queues the searches. For a series wish
    these are all volumes that were waiting. ``by`` ``None``: AudioARR approved it itself
    (``core.auto_approval``), ``message`` and ``data`` say why in the history.
    """
    _check_awaiting(wish)
    to_search: list[int] = []
    for target in await _with_children(session, wish):
        if target.status is WishStatus.AWAITING_APPROVAL:
            target.status = WishStatus.PENDING
            target.status_message = "Freigegeben, wartet auf die Suche"
            if target.book_id is not None:
                to_search.append(target.id)
    if wish.series_id is not None:
        await refresh_parent(session, wish.id)
        wish.status_message = "Freigegeben"
    record(
        session,
        "wish.approved",
        message,
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={"requested_by": wish.requested_by, **(data or {})},
    )
    await session.flush()
    return to_search


async def reject_wish(
    session: AsyncSession,
    wish: Wish,
    *,
    by: str | None,
    reason: str | None = None,
    question_id: int | None = None,
) -> None:
    """Turn a wish of a portal user down, with an optional reason. Flushes, does not commit.

    ``question_id``: the question "geht gerade nicht" that says so to the person
    (``core/questions.py``); its own message replaces the one of the rejection.
    """
    _check_awaiting(wish)
    message = f"Abgelehnt: {reason}" if reason else "Abgelehnt"
    for target in await _with_children(session, wish):
        if target.status is WishStatus.AWAITING_APPROVAL:
            target.status = WishStatus.REJECTED
            target.status_message = message
    record(
        session,
        "wish.rejected",
        message,
        actor=_actor(by),
        wish_id=wish.id,
        book_id=wish.book_id,
        series_id=wish.series_id,
        data={"requested_by": wish.requested_by}
        | ({"question_id": question_id} if question_id is not None else {}),
    )
    await session.flush()


def record_needs_attention(
    session: AsyncSession, wish: Wish, reason: str, *, download_id: int | None = None
) -> None:
    """Tell the admins that the wish does not go on without a person. For what no other event
    reports; a stopped import has its own (``import.needs_attention``)."""
    record(session, "wish.needs_attention", reason, wish_id=wish.id, download_id=download_id)


async def set_status(
    session: AsyncSession,
    wish: Wish,
    status: WishStatus,
    message: str | None,
    *,
    only_from: Collection[WishStatus],
) -> bool:
    """Set the status of ``wish``, but only if it still stands in ``only_from``: one statement
    compares and sets. Work that takes a while, such as a search or handing a release to the
    download client, so never overwrites what a person did meanwhile, such as withdrawing the
    wish (lost update). Flushes. Does not touch the series wish (``refresh_parent``).

    ``False``: not set; ``wish`` then carries the status it has now (a wish that is gone keeps
    what it had).
    """
    values: dict[str, object] = {"status": status, "status_message": message}
    if status is WishStatus.FULFILLED:
        values["fulfilled_at"] = utcnow()
    result = await session.execute(
        update(Wish)
        .where(Wish.id == wish.id, Wish.status.in_(only_from))
        .values(values)
        .execution_options(synchronize_session=False)
    )
    changed = getattr(result, "rowcount", 0) == 1
    # Neither in this session nor at the next flush may the old status come back.
    with suppress(InvalidRequestError):
        await session.refresh(wish, ["status", "status_message", "fulfilled_at", "updated_at"])
    return changed


async def refresh_parent(session: AsyncSession, parent_id: int) -> None:
    """Recompute the status of a series wish after one of its volumes changed."""
    parent = await session.get(Wish, parent_id)
    if parent is None or parent.status in (WishStatus.CANCELLED, WishStatus.REJECTED):
        return
    children = list(await session.scalars(select(Wish).where(Wish.parent_id == parent_id)))
    status = series_status(children)
    if status is not parent.status:
        parent.status = status
        done = sum(child.status is WishStatus.FULFILLED for child in children)
        parent.status_message = f"{done} von {len(children)} Bänden in der Bibliothek"
        # Arrived when its last volume did; open again, it has not arrived.
        parent.fulfilled_at = utcnow() if status is WishStatus.FULFILLED else None


def _on_behalf(created_by: str | None, requested_by: str | None) -> str:
    if created_by and requested_by and created_by != requested_by:
        return f", im Namen von {requested_by}"
    return ""


def _created_data(
    *,
    reason: str | None = None,
    created_by: str | None,
    requested_by: str | None,
    options: WishOptions = NO_OPTIONS,
) -> dict[str, object] | None:
    data: dict[str, object] = {}
    if reason:
        data["reason"] = reason
    if created_by and requested_by and created_by != requested_by:
        data["requested_for"] = requested_by
    chosen = _options_data(options)
    if chosen:
        data["options"] = chosen
    return data or None


class Keep(Enum):
    """Leave a field of a wish as it is (``change_awaiting_wish``)."""

    KEEP = "keep"


KEEP: Literal[Keep.KEEP] = Keep.KEEP


async def change_awaiting_wish(
    session: AsyncSession,
    wish: Wish,
    *,
    book: Book | None = None,
    edition_id: int | Literal[Keep.KEEP] | None = KEEP,
    profile_id: int | Literal[Keep.KEEP] | None = KEEP,
    version: WishVersion | Literal[Keep.KEEP] | None = KEEP,
    narrator: str | Literal[Keep.KEEP] | None = KEEP,
    by: str | None,
) -> list[str]:
    """Change a wish before it is approved (AP-181). Flushes, does not commit.

    ``book``: the wish asks for this book instead, for example the same work in the other
    language; the pinned edition goes unless ``edition_id`` names one. ``edition_id``: pin
    this edition of the book, ``None`` for any edition. ``profile_id``: quality profile,
    ``None`` for the default one. ``version`` and ``narrator``: what the person chose with the
    request, ``None`` for no rule. Profile, version and narrator of a series wish also change
    for its waiting volumes; a series wish can change nothing else. Returns what changed, in
    words; the history records it.
    """
    _check_awaiting(wish)
    is_series = wish.series_id is not None
    if is_series and (book is not None or edition_id is not KEEP):
        raise WishError(
            "Bei einem Serienwunsch lassen sich nur Qualitätsprofil, Fassung und Sprecher ändern"
        )
    changes: list[str] = []
    if book is not None and book.id != wish.book_id:
        owned = await owned_item(session, book.id)
        if owned is not None:
            raise AlreadyOwnedError(f"„{book.title}“ ist schon in der Bibliothek", owned.id)
        existing = await open_wish_for_book(session, book.id)
        if existing is not None and existing.id != wish.id:
            raise AlreadyWishedError(
                f"„{book.title}“ ist schon gewünscht",
                existing.id,
                portal=f"„{book.title}“ ist schon angefragt",
            )
        wish.book_id = book.id
        wish.language = book.language
        wish.edition_id = None
        # What was found for the other book says nothing about this one.
        wish.fallback_book_id = None
        wish.fallback_state = None
        wish.fallback_checked_at = None
        if wish.wanted_narrator is not None and narrator is KEEP:
            # Another book, above all in the other language, is read by other people.
            narrator = None
        changes.append(f"Buch „{book.title}“ ({book.language.value})")
    if edition_id is not KEEP:
        if edition_id is not None:
            edition = await session.get(Edition, edition_id)
            if edition is None or edition.book_id != wish.book_id:
                raise WishError(f"Ausgabe {edition_id} gehört nicht zu diesem Buch")
            if wish.edition_id != edition.id:
                changes.append(f"nur die Ausgabe „{edition.title}“")
        elif wish.edition_id is not None:
            changes.append("jede passende Ausgabe")
        wish.edition_id = edition_id
    if profile_id is not KEEP:
        profile = await resolve_profile(session, profile_id)
        value = profile.id if profile is not None and profile_id is not None else None
        if value != wish.quality_profile_id:
            name = profile.name if profile is not None and value is not None else "Standard"
            changes.append(f"Qualitätsprofil „{name}“")
        for target in await _with_children(session, wish):
            if target.status is WishStatus.AWAITING_APPROVAL:
                target.quality_profile_id = value
    if version is not KEEP and version is not wish.wanted_version:
        changes.append(f"Fassung: {_VERSION_WORDS[version] if version else 'keine Vorgabe'}")
        for target in await _with_children(session, wish):
            if target.status is WishStatus.AWAITING_APPROVAL:
                target.wanted_version = version
    if narrator is not KEEP and (narrator or None) != wish.wanted_narrator:
        changes.append(f"Sprecher: {narrator or 'keine Vorgabe'}")
        for target in await _with_children(session, wish):
            if target.status is WishStatus.AWAITING_APPROVAL:
                target.wanted_narrator = narrator or None
    if changes:
        record(
            session,
            "wish.changed",
            "Vor der Freigabe geändert: " + ", ".join(changes),
            actor=_actor(by),
            wish_id=wish.id,
            book_id=wish.book_id,
            series_id=wish.series_id,
            data={"changes": changes, "requested_by": wish.requested_by},
        )
    await session.flush()
    return changes


def _actor(login: str | None) -> str:
    return f"user:{login}" if login else "system"


def _initial_status(needs_approval: bool) -> dict[str, object]:
    if needs_approval:
        return {"status": WishStatus.AWAITING_APPROVAL, "status_message": AWAITING_MESSAGE}
    return {}
