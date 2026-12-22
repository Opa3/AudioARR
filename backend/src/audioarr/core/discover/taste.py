"""Rows that follow someone's taste (AP-175, ``docs/entdecken.md``).

The taste of a viewer is what they requested and, if they are linked with an Audiobookshelf
account (AP-173), what they started or finished listening to there, the newest first. From it
come four rows: the next volume of their series, more by the author and more with the narrator
they like most lately, and what the provider finds similar to their newest request. What they
requested or heard never shows up again in these rows.
"""

import logging
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import is_omnibus_position
from audioarr.core.discover.books import position_key, same_work, similar_to, writes
from audioarr.core.discover.rows import RowRequest, book_options, edition_metadata, narrator_books
from audioarr.core.settings import DiscoverRow
from audioarr.core.types import Language, is_undated
from audioarr.db.models import Book, LibraryItem, User, Wish, WishStatus
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.library.base import ListeningProgress
from audioarr.integrations.metadata.base import (
    CatalogBrowser,
    EditionMetadata,
    MetadataProvider,
)

logger = logging.getLogger(__name__)

MAX_TASTE = 100
"""Own requests and heard books looked at, each the newest first; older ones say little."""
RECENT_TASTE = 20
"""The newest of them pick the author and the narrator."""
MIN_PROGRESS = 0.05
"""A book counts as heard from 5 % on, or once it is finished: a peek says nothing."""
_LONG_AGO = datetime.min.replace(tzinfo=UTC)
MAX_SERIES = 6
"""Series asked for their next volume, the ones requested last first."""
_NOT_A_NARRATOR = frozenset(
    {"ensemble", "diverse", "div.", "various", "various narrators", "full cast", "n.n."}
)
"""Credits that name no person; they would win the count for audio dramas."""

TASTE_ROWS = frozenset(
    {
        DiscoverRow.CONTINUE_SERIES,
        DiscoverRow.BECAUSE_REQUESTED,
        DiscoverRow.MORE_BY_AUTHOR,
        DiscoverRow.MORE_WITH_NARRATOR,
    }
)


@dataclass(frozen=True)
class Liked:
    """A book someone requested or listened to, and when."""

    edition: EditionMetadata
    at: datetime
    heard: bool = False
    progress: float | None = None
    """How far they got in Audiobookshelf (0 to 1), for heard books."""
    finished: bool = False


@dataclass(frozen=True)
class Taste:
    """What one viewer requested or heard in one language, the newest first."""

    liked: list[Liked]

    def __bool__(self) -> bool:
        return bool(self.liked)

    @property
    def books(self) -> list[EditionMetadata]:
        """Each book once, the newest first."""
        seen: dict[str, EditionMetadata] = {}
        for entry in self.liked:
            seen.setdefault(entry.edition.provider_id, entry.edition)
        return list(seen.values())

    @property
    def requested(self) -> list[EditionMetadata]:
        return [entry.edition for entry in self.liked if not entry.heard]

    @property
    def recent(self) -> list[EditionMetadata]:
        return self.books[:RECENT_TASTE]

    def knows(self, edition: EditionMetadata) -> bool:
        """``edition`` is one of the books of the taste, in any production."""
        return any(
            edition.provider_id == own.provider_id or same_work(edition, own) for own in self.books
        )

    def new_to(self, editions: Iterable[EditionMetadata]) -> list[EditionMetadata]:
        """``editions`` without the books of the taste, each work once."""
        kept: list[EditionMetadata] = []
        for edition in editions:
            if self.knows(edition) or any(same_work(edition, other) for other in kept):
                continue
            kept.append(edition)
        return kept


@dataclass(frozen=True)
class Suggestion:
    """A row of the taste: the editions and whom or what they follow from."""

    editions: list[EditionMetadata]
    subject: str | None = None
    """The author, narrator or title the row is named after."""


async def taste_of(
    session: AsyncSession,
    login: str,
    language: Language,
    heard: Sequence[ListeningProgress] = (),
) -> Taste:
    """The books ``login`` requested in ``language`` (except cancelled and rejected ones) and
    those of ``heard`` that are in the library in that language."""
    wishes = await session.scalars(
        select(Wish)
        .join(Book, Book.id == Wish.book_id)
        .where(
            Wish.requested_by == login,
            Book.language == language,
            Wish.status.not_in((WishStatus.CANCELLED, WishStatus.REJECTED)),
        )
        .options(selectinload(Wish.book).options(*book_options()), selectinload(Wish.edition))
        .order_by(Wish.created_at.desc(), Wish.id.desc())
        .limit(MAX_TASTE)
    )
    liked: dict[str, Liked] = {}
    for wish in wishes:
        if wish.book is None:
            continue
        found = edition_metadata(wish.book, wish.edition)
        if found is not None:
            liked.setdefault(found.provider_id, Liked(found, wish.created_at))
    entries = [*liked.values(), *await _heard(session, heard, language)]
    return Taste(sorted(entries, key=lambda entry: entry.at, reverse=True))


async def _heard(
    session: AsyncSession, progress: Sequence[ListeningProgress], language: Language
) -> list[Liked]:
    """The books of ``progress`` that AudioARR knows from the library, in ``language``."""
    counted = [p for p in progress if p.is_finished or p.progress >= MIN_PROGRESS]
    by_item = {p.library_item_id: p for p in counted[:MAX_TASTE]}
    if not by_item:
        return []
    items = await session.scalars(
        select(LibraryItem)
        .join(Book, Book.id == LibraryItem.book_id)
        .where(LibraryItem.abs_item_id.in_(list(by_item)), Book.language == language)
        .options(
            selectinload(LibraryItem.book).options(*book_options()),
            selectinload(LibraryItem.edition),
        )
    )
    heard: dict[str, Liked] = {}
    for item in items:
        if item.book is None or item.abs_item_id is None:
            continue
        found = edition_metadata(item.book, item.edition)
        if found is not None:
            state = by_item[item.abs_item_id]
            heard.setdefault(
                found.provider_id,
                Liked(
                    found,
                    state.last_update or _LONG_AGO,
                    heard=True,
                    progress=state.progress,
                    finished=state.is_finished,
                ),
            )
    return list(heard.values())


async def has_taste(session: AsyncSession, login: str) -> bool:
    """``login`` requested a book or is linked with Audiobookshelf: worth asking for the rows
    of the taste."""
    linked = await session.scalar(select(User.abs_user_id).where(User.login == login))
    if linked:
        return True
    found = await session.scalar(
        select(Wish.id)
        .where(
            Wish.requested_by == login,
            Wish.book_id.is_not(None),
            Wish.status.not_in((WishStatus.CANCELLED, WishStatus.REJECTED)),
        )
        .limit(1)
    )
    return found is not None


def _favourite(names: Iterable[str]) -> str | None:
    """The name counted most; on a tie the one seen first (the newest request)."""
    counts = Counter(names)
    return counts.most_common(1)[0][0] if counts else None


async def because_requested(browser: CatalogBrowser | None, taste: Taste) -> Suggestion:
    """What the provider finds similar to the newest request."""
    if not taste.requested:
        return Suggestion([])
    newest = taste.requested[0]
    found = await similar_to(browser, newest, exclude=[e.provider_id for e in taste.books])
    return Suggestion(taste.new_to(found), subject=newest.title)


async def more_by_author(
    metadata: MetadataProvider, taste: Taste, language: Language
) -> Suggestion:
    """The author requested most lately, with their other books, newest first."""
    author = _favourite(name for edition in taste.recent for name in edition.authors)
    if author is None:
        return Suggestion([])
    works = await metadata.author_works(author, language=language)
    # Planned volumes without a day come first in a list by release date: not "newest".
    written = (e for e in works if writes(e, author) and not is_undated(e.release_date))
    return Suggestion(taste.new_to(written), subject=author)


async def more_with_narrator(
    browser: CatalogBrowser | None, taste: Taste, language: Language
) -> Suggestion:
    """The narrator requested most lately, with the other books they read, newest first."""
    narrator = _favourite(
        name
        for edition in taste.recent
        for name in edition.narrators
        if " ".join(name.split()).casefold() not in _NOT_A_NARRATOR
    )
    if browser is None or narrator is None:
        return Suggestion([])
    books = await narrator_books(browser, narrator, language)
    return Suggestion(taste.new_to(books), subject=narrator)


def _series_reached(taste: Taste) -> dict[str, float]:
    """Per series (provider id) the highest volume requested, series requested last first."""
    reached: dict[str, float] = {}
    for edition in taste.books:
        for ref in edition.series:
            if ref.provider_id is None or is_omnibus_position(ref.position):
                continue
            position = position_key(ref.position)
            if position == float("inf"):
                continue
            reached[ref.provider_id] = max(reached.get(ref.provider_id, position), position)
    return reached


def next_volume(
    volumes: Sequence[EditionMetadata], series_id: str, reached: float
) -> EditionMetadata | None:
    """The volume of the series with the lowest number above ``reached``; no omnibus."""
    after = []
    for volume in volumes:
        ref = next((r for r in volume.series if r.provider_id == series_id), None)
        if ref is None or is_omnibus_position(ref.position):
            continue
        position = position_key(ref.position)
        if reached < position < float("inf"):
            after.append((position, volume))
    return min(after, key=lambda pair: pair[0])[1] if after else None


async def continue_series(
    metadata: MetadataProvider, taste: Taste, language: Language
) -> Suggestion:
    """For each series requested lately, the volume after the highest one requested.

    Volumes in the library stay in: the next one may be there already, waiting to be heard.
    A volume that is only planned (``types.is_undated``) is left out: nothing to go on with yet.
    A series the provider cannot load is left out.
    """
    found: list[EditionMetadata] = []
    for series_id, reached in list(_series_reached(taste).items())[:MAX_SERIES]:
        try:
            series = await metadata.get_series(series_id, language=language)
        except IntegrationError as exc:
            logger.warning("Series %s not loaded for its next volume: %s", series_id, exc)
            continue
        if series is None:
            continue
        volumes = [
            e for e in series.editions if e.language is language and not is_undated(e.release_date)
        ]
        following = next_volume(volumes, series_id, reached)
        if following is not None and not taste.knows(following):
            found.append(following)
    return Suggestion(found)


async def load_taste_row(
    session: AsyncSession,
    metadata: MetadataProvider,
    request: RowRequest,
    heard: Sequence[ListeningProgress] = (),
) -> Suggestion:
    """One of ``TASTE_ROWS`` for the viewer, at most ``request.limit`` editions.

    ``heard`` is the viewer's listening progress in Audiobookshelf, newest first. Empty for the
    API key, which requests nothing of its own, and for someone who neither requested nor heard
    anything in the language. Raises ``IntegrationError`` when the provider fails.
    """
    viewer, language = request.viewer, request.language
    if viewer.user_id is None:
        return Suggestion([])
    taste = await taste_of(session, viewer.login, language, heard)
    if not taste:
        return Suggestion([])
    browser = metadata if isinstance(metadata, CatalogBrowser) else None
    if request.row is DiscoverRow.CONTINUE_SERIES:
        found = await continue_series(metadata, taste, language)
    elif request.row is DiscoverRow.BECAUSE_REQUESTED:
        found = await because_requested(browser, taste)
    elif request.row is DiscoverRow.MORE_BY_AUTHOR:
        found = await more_by_author(metadata, taste, language)
    else:
        found = await more_with_narrator(browser, taste, language)
    return Suggestion(found.editions[: request.limit], subject=found.subject)
