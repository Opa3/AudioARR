"""Fill the catalog from metadata and keep editions, books and series apart per language.

Rules (AP-034):

- A **book** is one volume in one language. Its **editions** are the audio productions of it:
  unabridged or abridged reading, audio drama. The ASIN identifies an edition.
- A new edition belongs to an existing book if it is the same volume: same series (by its
  ASIN) and same position, or, without a series, same title and same first author.
- **Series are kept per language.** A German and an English series are separate rows, even if
  the provider gives them the same name. Linking a translation to its original
  (``original_series_id``) is a manual decision; the provider does not tell.
- The first series a provider lists is the **primary** one: it decides the series folder and
  the volume number. Later imports never change the primary series of a book.
- Only German and English are managed. Editions in other languages are refused.
- The **release day** of a book is the one of the edition that brought it into the catalog. It
  follows the provider while the book is announced or only just out, because publishers move
  release days; older dates and dates corrected by hand stay.
- A volume Audible only plans is a **placeholder** without a real day (``types.is_undated``).
  The real edition comes later under an ASIN of its own and joins the same book as the same
  volume: its release day then takes the place of "no day yet", whichever edition brings it.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.history import record
from audioarr.core.types import UNKNOWN_DAY_FROM, EditionKind, Language, is_undated
from audioarr.db.base import utcnow
from audioarr.db.models import Author, Book, BookAuthor, Edition, QualityProfile, Series, SeriesBook
from audioarr.integrations.metadata.base import EditionMetadata, SeriesMetadata, SeriesRef

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_RANGE = re.compile(r"\d\s*[-\u2013,/&+]\s*\d")


RELEASE_DAY_GRACE = timedelta(days=14)
"""A release day that passed at most this long ago still follows the provider: a move that
was announced on the day itself is noticed a little late."""

POSITION_PATTERN = r"^\d{1,4}([.,]\d{1,2})?(-\d{1,4}([.,]\d{1,2})?)?$"
"""A volume number entered by hand or suggested: ``3``, ``2.5``, ``2,5`` or ``1-3``."""


def clean_position(position: str | None) -> str | None:
    """``position`` in the stored form ("2,5" -> "2.5"), ``None`` when it is not valid."""
    position = (position or "").strip().replace(",", ".")
    return position if re.fullmatch(POSITION_PATTERN, position) else None


class CatalogError(Exception):
    """The metadata cannot be taken into the catalog. The message is shown to the user."""


class UnsupportedLanguageError(CatalogError):
    pass


def position_sort(position: str | None) -> float | None:
    """Numeric position for sorting and gap detection: "1.5" -> 1.5, "1-3" -> 1.0."""
    if not position:
        return None
    match = _NUMBER.search(position)
    return float(match.group().replace(",", ".")) if match else None


def is_omnibus_position(position: str | None) -> bool:
    """``True`` for positions such as "1-3" that stand for several volumes in one product."""
    return bool(position and _RANGE.search(position))


def _clean(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split()))


def _key(text: str) -> str:
    return _clean(text).casefold()


def text_key(text: str) -> str:
    """Form of a name or title for comparing: single spaces, composed Unicode, case folded."""
    return _key(text)


_PARENTHESES = re.compile(r"\([^)]*\)")


def title_parts(title: str) -> tuple[str, str]:
    """Main title and the part after a colon, without parentheses, for comparing."""
    main, _, rest = _PARENTHESES.sub(" ", title).partition(":")
    return text_key(main), text_key(rest)


def same_title(one: str, other: str) -> bool:
    """Same main title; the parts after a colon match or one of them is missing."""
    main, rest = title_parts(one)
    other_main, other_rest = title_parts(other)
    return main == other_main and (rest == other_rest or not rest or not other_rest)


def remember_folders(book: Book, folders: Sequence[str]) -> None:
    """Keep the folder names of a book in the catalog, so the next volume lands next to it.

    Only for the usual layouts (author/series/book, author/book), and only empty fields:
    a name chosen before is never replaced. ``book`` needs its authors and series loaded.
    """
    if not book.author_links:
        return
    primary = next((link for link in book.series_links if link.is_primary), None)
    author = book.author_links[0].author
    if primary is not None and len(folders) == 3:
        author.folder_name = author.folder_name or folders[0]
        primary.series.folder_name = primary.series.folder_name or folders[1]
        book.folder_name = book.folder_name or folders[2]
    elif primary is None and len(folders) == 2:
        author.folder_name = author.folder_name or folders[0]
        book.folder_name = book.folder_name or folders[1]


async def add_edition(
    session: AsyncSession, metadata: EditionMetadata, *, today: date | None = None
) -> Edition:
    """Insert or update an edition and the book, authors and series around it.

    Flushes, does not commit. Calling it again with the same metadata changes nothing.
    A moved release day of an announced book is taken over and written to the history
    (``book.release_moved``); ``today`` decides what counts as announced.
    """
    language = metadata.language
    if language is None:
        raise UnsupportedLanguageError(
            f"„{metadata.title}“ ist weder Deutsch noch Englisch und wird nicht verwaltet"
        )
    asin = metadata.asin or metadata.provider_id

    edition = await _edition_by_asin(session, asin)
    authors = await _authors(session, metadata.authors)
    series_rows = [
        await _series(session, ref, language=language, author=authors[0] if authors else None)
        for ref in metadata.series
    ]

    if edition is not None:
        book = edition.book
    else:
        matched = await _matching_book(session, metadata, language, series_rows, authors)
        if matched is not None:
            book = matched
        else:
            # Empty collections set up front stay loaded after the flush, so the async session
            # never has to lazy-load them.
            book = Book(title=_clean(metadata.title), language=language, series_links=[])
            book.author_links = [
                BookAuthor(author=author, position=index) for index, author in enumerate(authors)
            ]
            session.add(book)
        edition = Edition(book=book, asin=asin, language=language, title=_clean(metadata.title))
        session.add(edition)

    _fill_book(book, metadata)
    before = moved_release_day(book, edition, metadata, today or utcnow().date())
    if before is not None and is_undated(before):
        await _take_name(session, book, metadata)
    if before is not None and metadata.release_date is not None:
        book.release_date = metadata.release_date
        record(
            session,
            "book.release_moved",
            _moved_words(book.title, before, metadata.release_date),
            book_id=book.id,
            data={"before": before.isoformat(), "release_date": metadata.release_date.isoformat()},
        )
    _fill_edition(edition, metadata, language)
    # Series rows need their ids before the links are compared.
    await session.flush()
    _link_series(book, list(zip(metadata.series, series_rows, strict=True)))
    await session.flush()
    return edition


@dataclass(frozen=True)
class OwnBook:
    """A book Audible does not sell, as a person describes it: from the folder names,
    Audiobookshelf or a hit of a book database."""

    title: str
    authors: Sequence[str]
    language: Language
    series: str | None = None
    position: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    cover_url: str | None = None
    source: str | None = None
    """The book database the data came from; ``None``: the folder."""


async def add_own_book(session: AsyncSession, wanted: OwnBook) -> tuple[Book, Edition | None, bool]:
    """The book of the catalog that is ``wanted``, or a new one without ASIN.

    A book is the same as one the catalog has by the rules of ``add_edition``: same series and
    volume, or without a series the same title and first author. Returns the book, the edition
    that holds cover, ISBN and publisher of a new book (``None`` without any), and whether the
    book is new. Flushes, does not commit.
    """
    title = _clean(wanted.title)
    authors = await _authors(session, wanted.authors)
    refs = [SeriesRef(name=wanted.series, position=wanted.position)] if wanted.series else []
    series_rows = [
        await _series(session, ref, language=wanted.language, author=authors[0]) for ref in refs
    ]
    await session.flush()
    described = EditionMetadata(provider="own", provider_id="", title=title, series=refs)
    book = await _matching_book(session, described, wanted.language, series_rows, authors)
    if book is None and refs and not wanted.position and series_rows[0] is not None:
        book = await session.scalar(
            select(Book)
            .join(SeriesBook, SeriesBook.book_id == Book.id)
            .where(SeriesBook.series_id == series_rows[0].id, Book.title == title)
            .options(selectinload(Book.series_links))
            .limit(1)
        )
    if book is not None:
        return book, None, False

    book = Book(title=title, language=wanted.language, series_links=[])
    book.author_links = [
        BookAuthor(author=author, position=index) for index, author in enumerate(authors)
    ]
    session.add(book)
    await session.flush()
    _link_series(book, list(zip(refs, series_rows, strict=True)))
    edition = None
    if wanted.cover_url or wanted.isbn or wanted.publisher:
        edition = Edition(
            book=book,
            title=title,
            language=wanted.language,
            kind=EditionKind.READING,
            narrators=[],
            isbn=wanted.isbn,
            publisher=wanted.publisher,
            cover_url=wanted.cover_url,
            metadata_source=wanted.source,
        )
        session.add(edition)
    await session.flush()
    return book, edition, True


async def add_series(session: AsyncSession, metadata: SeriesMetadata) -> Series:
    """Insert or update a series with all volumes the provider lists.

    Volumes in another language than the series are skipped. Flushes, does not commit.
    """
    language = metadata.language or next(
        (edition.language for edition in metadata.editions if edition.language), None
    )
    if language is None:
        raise UnsupportedLanguageError(
            f"Die Serie „{metadata.name}“ ist weder Deutsch noch Englisch und wird nicht verwaltet"
        )
    for edition in metadata.editions:
        if edition.language is language:
            await add_edition(session, edition)

    series = await session.scalar(
        select(Series).where(Series.audible_id == metadata.provider_id, Series.language == language)
    )
    if series is None:
        # No volume was taken over: still remember the series, so it can be shown and wished.
        ref = SeriesRef(name=metadata.name, provider_id=metadata.provider_id)
        series = await _series(session, ref, language=language, author=None)
        if series is None:
            raise CatalogError(f"Die Serie „{metadata.name}“ hat keinen Band mit Autor")
    if metadata.name and series.name != _clean(metadata.name):
        series.name = _clean(metadata.name)
    await session.flush()
    return series


def rank_editions(
    editions: Iterable[Edition], profile: QualityProfile | None = None
) -> list[Edition]:
    """Editions of one book, best first for the profile.

    Unabridged before abridged (unless the profile does not prefer it), the preferred kind
    (reading or audio drama) first, then the longer runtime. A placeholder of the provider
    (``types.is_undated``) is no production yet and comes last.
    """
    prefer_unabridged = profile.prefer_unabridged if profile else True
    preferred_kind = profile.preferred_kind if profile else None

    def key(edition: Edition) -> tuple[int, int, int, int]:
        placeholder_rank = 1 if is_undated(edition.release_date) else 0
        abridged_rank = 1 if edition.abridged else 0
        if not prefer_unabridged:
            abridged_rank = 0
        kind_rank = 0 if preferred_kind is None or edition.kind is preferred_kind else 1
        return (placeholder_rank, kind_rank, abridged_rank, -(edition.runtime_minutes or 0))

    return sorted(editions, key=key)


def page_asin(editions: Iterable[Edition], pinned: Edition | None = None) -> str | None:
    """The ASIN a book page shows the book with: the pinned edition's, else the best
    edition's (``rank_editions``) that has one."""
    if pinned is not None and pinned.asin:
        return pinned.asin
    return next((edition.asin for edition in rank_editions(editions) if edition.asin), None)


# --- lookups -------------------------------------------------------------------------------


async def known_books(session: AsyncSession, editions: Sequence[EditionMetadata]) -> dict[str, int]:
    """The book of the catalog each edition belongs to, by ASIN. Changes nothing.

    The read-only twin of ``add_edition``, with the same rules: the edition is known by its
    ASIN, or it is another production of a known book (same series and position, or without a
    series same title and first author). A cover therefore says "in the library" or "requested"
    exactly when asking for it would be refused. Editions that would become a new book are
    left out. A handful of queries, however many editions.
    """
    asins = {edition.asin or edition.provider_id for edition in editions}
    if not asins:
        return {}
    found: dict[str, int] = {}
    for asin, known_id in await session.execute(
        select(Edition.asin, Edition.book_id).where(Edition.asin.in_(asins))
    ):
        if asin is not None:
            found[asin] = known_id
    unknown = [
        edition
        for edition in editions
        if (edition.asin or edition.provider_id) not in found and edition.language is not None
    ]
    if not unknown:
        return found

    authors: dict[str, int] = {}
    names = {name for edition in unknown if (name := _first_name(edition.authors))}
    if names:
        for author_id, name in await session.execute(
            select(Author.id, Author.name).where(Author.name.in_(names)).order_by(Author.id)
        ):
            authors.setdefault(name, author_id)

    series_asins = {
        ref.provider_id for edition in unknown for ref in edition.series if ref.provider_id
    }
    filters = []
    if series_asins:
        filters.append(Series.audible_id.in_(series_asins))
    if authors:
        filters.append(Series.author_id.in_(authors.values()))
    by_asin: dict[tuple[str, Language], int] = {}
    by_name: dict[tuple[int, Language, str], int] = {}
    if filters:
        for series in await session.scalars(
            select(Series).where(or_(*filters)).order_by(Series.id)
        ):
            if series.audible_id:
                by_asin.setdefault((series.audible_id, series.language), series.id)
            by_name.setdefault((series.author_id, series.language, _key(series.name)), series.id)

    def series_of(ref: SeriesRef, language: Language, author_id: int | None) -> int | None:
        series_id = by_asin.get((ref.provider_id, language)) if ref.provider_id else None
        if series_id is None and author_id is not None:
            series_id = by_name.get((author_id, language, _key(ref.name)))
        return series_id

    volumes: dict[tuple[int, str], int] = {}
    if by_asin or by_name:
        series_ids = {*by_asin.values(), *by_name.values()}
        for series_id, position, volume_id in await session.execute(
            select(SeriesBook.series_id, SeriesBook.position, SeriesBook.book_id)
            .where(SeriesBook.series_id.in_(series_ids), SeriesBook.position.is_not(None))
            .order_by(SeriesBook.book_id)
        ):
            if position is not None:
                volumes.setdefault((series_id, position), volume_id)

    standalone: dict[tuple[int, Language, str], int] = {}
    if authors and any(not edition.series for edition in unknown):
        in_series = select(SeriesBook.book_id).where(SeriesBook.book_id == Book.id).exists()
        for alone_id, title, book_language, first_id in await session.execute(
            select(Book.id, Book.title, Book.language, BookAuthor.author_id)
            .join(BookAuthor, BookAuthor.book_id == Book.id)
            .where(
                BookAuthor.author_id.in_(authors.values()),
                BookAuthor.position == 0,
                ~in_series,
            )
            .order_by(Book.id)
        ):
            standalone.setdefault((first_id, book_language, _key(title)), alone_id)

    def book_of(edition: EditionMetadata, language: Language) -> int | None:
        name = _first_name(edition.authors)
        author_id = authors.get(name) if name else None
        for ref in edition.series:
            series_id = series_of(ref, language, author_id)
            if series_id is not None and ref.position:
                volume = volumes.get((series_id, ref.position))
                if volume is not None:
                    return volume
        if edition.series or author_id is None:
            return None
        return standalone.get((author_id, language, _key(edition.title)))

    for edition in unknown:
        book_id = book_of(edition, edition.language) if edition.language else None
        if book_id is not None:
            found[edition.asin or edition.provider_id] = book_id
    return found


def _first_name(names: Sequence[str]) -> str | None:
    """The author ``add_edition`` takes as the first one: the first name that is not empty."""
    return next((name for name in map(_clean, names) if name), None)


async def _edition_by_asin(session: AsyncSession, asin: str) -> Edition | None:
    return await session.scalar(
        select(Edition)
        .where(Edition.asin == asin)
        .options(selectinload(Edition.book).selectinload(Book.series_links))
    )


async def _authors(session: AsyncSession, names: Sequence[str]) -> list[Author]:
    authors: list[Author] = []
    for raw in names:
        name = _clean(raw)
        if not name or any(_key(author.name) == _key(name) for author in authors):
            continue
        author = await session.scalar(select(Author).where(Author.name == name))
        if author is None:
            author = Author(name=name)
            session.add(author)
        authors.append(author)
    return authors


async def _series(
    session: AsyncSession, ref: SeriesRef, *, language: Language, author: Author | None
) -> Series | None:
    """Find or create the series of ``ref`` in ``language``.

    ``None`` if it is unknown and cannot be created because no author is known.
    """
    series = None
    if ref.provider_id:
        series = await session.scalar(
            select(Series).where(Series.audible_id == ref.provider_id, Series.language == language)
        )
    if series is None and author is not None and author.id is not None:
        candidates = await session.scalars(
            select(Series).where(Series.language == language, Series.author_id == author.id)
        )
        series = next((row for row in candidates if _key(row.name) == _key(ref.name)), None)
        if series is not None and series.audible_id is None and ref.provider_id:
            series.audible_id = ref.provider_id
    if series is None and author is not None:
        series = Series(
            name=_clean(ref.name), language=language, author=author, audible_id=ref.provider_id
        )
        session.add(series)
    return series


async def _matching_book(
    session: AsyncSession,
    metadata: EditionMetadata,
    language: Language,
    series_rows: Sequence[Series | None],
    authors: Sequence[Author],
) -> Book | None:
    for ref, series in zip(metadata.series, series_rows, strict=True):
        if series is None or series.id is None or not ref.position:
            continue
        link = await session.scalar(
            select(SeriesBook)
            .where(SeriesBook.series_id == series.id, SeriesBook.position == ref.position)
            .options(selectinload(SeriesBook.book).selectinload(Book.series_links))
        )
        if link is not None:
            return link.book

    if metadata.series or not authors or authors[0].id is None:
        return None
    candidates = await session.scalars(
        select(Book)
        .join(BookAuthor, BookAuthor.book_id == Book.id)
        .where(
            Book.language == language,
            BookAuthor.author_id == authors[0].id,
            BookAuthor.position == 0,
        )
        .options(selectinload(Book.series_links))
    )
    title = _key(metadata.title)
    return next(
        (book for book in candidates if _key(book.title) == title and not book.series_links),
        None,
    )


# --- filling -------------------------------------------------------------------------------


async def _take_name(session: AsyncSession, book: Book, metadata: EditionMetadata) -> None:
    """Name ``book`` after the edition that comes out instead of after its placeholder.

    A placeholder often carries the title of the original ("A Parade of Horribles" in the
    German series), which no German release would be found with. A title corrected by hand
    stays.
    """
    placeholders = await session.scalars(
        select(Edition.title).where(
            Edition.book_id == book.id, Edition.release_date >= UNKNOWN_DAY_FROM
        )
    )
    if book.id is None or _key(book.title) not in {_key(title) for title in placeholders}:
        return
    book.title = _clean(metadata.title)
    book.subtitle = _clean(metadata.subtitle) if metadata.subtitle else None
    if metadata.description:
        book.description = metadata.description


def _fill_book(book: Book, metadata: EditionMetadata) -> None:
    """Fill gaps only: what is already there may have been corrected by hand."""
    if book.subtitle is None and metadata.subtitle:
        book.subtitle = _clean(metadata.subtitle)
    if book.description is None and metadata.description:
        book.description = metadata.description
    if book.release_date is None and metadata.release_date:
        book.release_date = metadata.release_date


def moved_release_day(
    book: Book, edition: Edition, metadata: EditionMetadata, today: date
) -> date | None:
    """The release day the book had, if the provider moved it and the book follows.

    ``edition`` as stored, before it is filled from ``metadata``. The book follows while its
    day is the one this edition gave it (a day corrected by hand, or the day of another
    edition, stays) and it is announced or out for less than ``RELEASE_DAY_GRACE``. The date
    of a placeholder gives way to the real day of any edition: the edition that comes out has
    another ASIN than the placeholder that announced it.
    """
    known, new = book.release_date, metadata.release_date
    if known is None or new is None or new == known:
        return None
    if is_undated(known):
        return None if is_undated(new) else known
    if edition.release_date != known or known < today - RELEASE_DAY_GRACE:
        return None
    return known


def _moved_words(title: str, before: date, after: date) -> str:
    """The history line of a moved release day; the date of a placeholder is never named."""
    if is_undated(before):
        return f"Erscheinungstag von „{title}“ steht fest: {after:%d.%m.%Y}"
    if is_undated(after):
        return f"Erscheinungstag von „{title}“ ist wieder offen, war {before:%d.%m.%Y}"
    return f"Erscheinungstag von „{title}“ verschoben: {before:%d.%m.%Y} → {after:%d.%m.%Y}"


def _fill_edition(edition: Edition, metadata: EditionMetadata, language: Language) -> None:
    """The provider owns edition rows: they are refreshed on every import."""
    edition.title = _clean(metadata.title)
    edition.subtitle = _clean(metadata.subtitle) if metadata.subtitle else None
    edition.language = language
    edition.abridged = metadata.abridged
    edition.kind = metadata.kind or EditionKind.READING
    edition.narrators = [_clean(name) for name in metadata.narrators if name.strip()]
    edition.runtime_minutes = metadata.runtime_minutes
    edition.release_date = metadata.release_date
    edition.publisher = metadata.publisher
    edition.description = metadata.description
    edition.cover_url = metadata.cover_url
    edition.isbn = metadata.isbn
    edition.metadata_source = metadata.provider
    series = [ref.model_dump(mode="json") for ref in metadata.series]
    edition.extra = {**(edition.extra or {}), "authors": list(metadata.authors), "series": series}


def _link_series(book: Book, pairs: Sequence[tuple[SeriesRef, Series | None]]) -> None:
    has_primary = any(link.is_primary for link in book.series_links)
    for ref, series in pairs:
        if series is None:
            continue
        link = next((link for link in book.series_links if link.series_id == series.id), None)
        if link is None:
            link = SeriesBook(series_id=series.id, is_primary=not has_primary)
            book.series_links.append(link)
            has_primary = True
        if ref.position and not link.position_locked:
            link.position = ref.position
            link.position_sort = position_sort(ref.position)
