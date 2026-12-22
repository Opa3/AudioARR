"""Database side of the M4B conversions: rows, steps, history, catalog details, profile rules."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core import imports
from audioarr.core.history import record
from audioarr.core.importer.abs_metadata import LANGUAGE_NAMES
from audioarr.core.importer.naming import normalize_position
from audioarr.core.m4b.rules import ProfileRules
from audioarr.core.types import Language, known_day
from audioarr.db.base import utcnow
from audioarr.db.models import (
    ACTIVE_M4B_STATUSES,
    Book,
    BookAuthor,
    DownloadStage,
    Edition,
    ImportJob,
    LibraryItem,
    M4bConversion,
    M4bStatus,
    QualityProfile,
    SeriesBook,
    Wish,
)
from audioarr.integrations.library.base import LibraryMetadataUpdate, LibrarySeriesRef

GONE_STAGES = frozenset({DownloadStage.REMOVED, DownloadStage.MISSING})
"""The download client no longer has the torrent: nobody seeds the files any more."""


class SeedState(StrEnum):
    SEEDING = "seeding"
    """The torrent is still in the download client (seeding, paused or stopped)."""
    GONE = "gone"
    """The torrent was removed from the download client."""
    UNKNOWN = "unknown"
    """No download is known (imported by hand or an existing book)."""


class CatalogDetails(BaseModel):
    """What the catalog says about the book, for the item and the check of the result."""

    model_config = ConfigDict(frozen=True)

    title: str
    subtitle: str | None = None
    authors: list[str]
    narrators: list[str]
    series: str | None = None
    position: str | None = None
    language: Language | None = None
    asin: str | None = None
    isbn: str | None = None
    publisher: str | None = None
    year: str | None = None
    description: str | None = None
    abridged: bool | None = None

    @property
    def context(self) -> list[str]:
        """Names that do not make a chapter title meaningful."""
        return [
            text
            for text in (self.title, self.subtitle, self.series, *self.authors, *self.narrators)
            if text
        ]

    def metadata_update(self) -> LibraryMetadataUpdate:
        """Details for the library server before the encode (AP-072).

        Only what the catalog knows: empty values never clear what the server has.
        """
        series = None
        if self.series:
            position = normalize_position(self.position)
            series = [LibrarySeriesRef(name=self.series, sequence=position)]
        return LibraryMetadataUpdate(
            title=self.title,
            subtitle=self.subtitle,
            authors=self.authors or None,
            narrators=self.narrators or None,
            series=series,
            language=LANGUAGE_NAMES.get(self.language) if self.language else None,
            asin=self.asin,
            isbn=self.isbn,
            publisher=self.publisher,
            published_year=self.year,
            description=self.description,
            abridged=self.abridged,
        )


def catalog_details(book: Book, edition: Edition | None) -> CatalogDetails:
    """``book`` needs its authors and series loaded (``load_book``)."""
    primary = next((link for link in book.series_links if link.is_primary), None)
    released = known_day(edition.release_date if edition else None) or known_day(book.release_date)
    return CatalogDetails(
        title=book.title,
        subtitle=book.subtitle,
        authors=[link.author.name for link in book.author_links],
        narrators=list(edition.narrators) if edition else [],
        series=primary.series.name if primary else None,
        position=primary.position if primary else None,
        language=book.language,
        asin=edition.asin if edition else None,
        isbn=edition.isbn if edition else None,
        publisher=edition.publisher if edition else None,
        year=str(released.year) if released else None,
        description=book.description or (edition.description if edition else None),
        abridged=edition.abridged if edition else None,
    )


async def load_book(session: AsyncSession, book_id: int) -> Book | None:
    return await session.scalar(
        select(Book)
        .where(Book.id == book_id)
        .options(
            selectinload(Book.author_links).selectinload(BookAuthor.author),
            selectinload(Book.series_links).selectinload(SeriesBook.series),
            selectinload(Book.editions),
        )
    )


async def load(session: AsyncSession, conversion_id: int) -> M4bConversion | None:
    return await session.scalar(
        select(M4bConversion)
        .where(M4bConversion.id == conversion_id)
        .options(
            selectinload(M4bConversion.library_item).selectinload(LibraryItem.edition),
            selectinload(M4bConversion.import_job).selectinload(ImportJob.download),
        )
        .execution_options(populate_existing=True)
    )


async def details_for(session: AsyncSession, conversion: M4bConversion) -> CatalogDetails | None:
    """Catalog details of the converted book, ``None`` if it is not in the catalog."""
    if conversion.import_job_id is not None:
        job = await imports.load_import(session, conversion.import_job_id)
        if job is not None and job.book is not None:
            return catalog_details(job.book, imports.import_edition(job))
    if conversion.book_id is None:
        return None
    book = await load_book(session, conversion.book_id)
    if book is None:
        return None
    edition = conversion.library_item.edition if conversion.library_item else None
    return catalog_details(book, edition)


async def profile_rules(session: AsyncSession, conversion: M4bConversion) -> ProfileRules:
    """The quality profile of the wish that brought the book, else the default profile."""
    return await rules_for_import(session, conversion.import_job_id)


async def rules_for_import(session: AsyncSession, import_job_id: int | None) -> ProfileRules:
    """The quality profile of the wish behind an import, else the default profile."""
    profile: QualityProfile | None = None
    if import_job_id is not None:
        job = await session.get(ImportJob, import_job_id)
        wish = await session.get(Wish, job.wish_id) if job and job.wish_id else None
        if wish is not None and wish.quality_profile_id is not None:
            profile = await session.get(QualityProfile, wish.quality_profile_id)
    if profile is None:
        profile = await session.scalar(
            select(QualityProfile).order_by(QualityProfile.is_default.desc(), QualityProfile.id)
        )
    if profile is None:
        return ProfileRules()
    return ProfileRules(convert_to_m4b=profile.convert_to_m4b, mp3_policy=profile.mp3_policy)


def seed_state(conversion: M4bConversion) -> SeedState:
    return seed_state_of(conversion.import_job)


def seed_state_of(job: ImportJob | None) -> SeedState:
    """``job`` needs its download loaded."""
    if job is None or job.download is None:
        return SeedState.UNKNOWN
    return SeedState.GONE if job.download.stage in GONE_STAGES else SeedState.SEEDING


def seed_sources(conversion: M4bConversion) -> list[str]:
    """Paths of the audio files in the download folder that the import linked."""
    job = conversion.import_job
    plan = ((job.result or {}).get("plan") or {}) if job else {}
    return [str(entry["source"]) for entry in plan.get("files", []) if entry.get("source")]


async def active_for_item(session: AsyncSession, abs_item_id: str) -> M4bConversion | None:
    return await session.scalar(
        select(M4bConversion)
        .where(
            M4bConversion.abs_item_id == abs_item_id,
            M4bConversion.status.in_(ACTIVE_M4B_STATUSES),
        )
        .order_by(M4bConversion.id.desc())
    )


async def encoding_elsewhere(session: AsyncSession, conversion: M4bConversion) -> bool:
    """Another conversion keeps the library server's encoder busy. Only one at a time."""
    other = await session.scalar(
        select(M4bConversion.id).where(
            M4bConversion.id != conversion.id,
            M4bConversion.status == M4bStatus.ENCODING,
        )
    )
    return other is not None


def step(
    conversion: M4bConversion,
    name: str,
    status: str,
    message: str | None = None,
    now: datetime | None = None,
) -> None:
    """Append to the step log (a new list, so the JSON column notices the change)."""
    entry: dict[str, Any] = {"name": name, "status": status, "at": (now or utcnow()).isoformat()}
    if message:
        entry["message"] = message
    conversion.steps = [*(conversion.steps or []), entry]


def _record(session: AsyncSession, conversion: M4bConversion, event: str, message: str) -> None:
    job = conversion.import_job
    record(
        session,
        event,
        message,
        book_id=conversion.book_id,
        import_job_id=conversion.import_job_id,
        wish_id=job.wish_id if job else None,
        download_id=job.download_id if job else None,
        data={"conversion_id": conversion.id, "rel_path": conversion.rel_path},
    )


def set_status(
    conversion: M4bConversion,
    status: M4bStatus,
    message: str | None,
    *,
    error: str | None = None,
) -> None:
    conversion.status = status
    conversion.message = message
    conversion.error = error
    if status not in ACTIVE_M4B_STATUSES:
        conversion.finished_at = utcnow()
        conversion.progress = None


def finish(
    session: AsyncSession,
    conversion: M4bConversion,
    status: M4bStatus,
    message: str,
    *,
    error: str | None = None,
) -> None:
    """End the conversion and write the history entry ``m4b.<status>``."""
    set_status(conversion, status, message, error=error)
    step(conversion, "m4b", status.value, error or message)
    if status is not M4bStatus.SKIPPED:
        _record(session, conversion, f"m4b.{status.value}", error or message)


def note(session: AsyncSession, conversion: M4bConversion, event: str, message: str) -> None:
    """A history entry without a change of status (e.g. ``m4b.started``)."""
    _record(session, conversion, event, message)


async def create(
    session: AsyncSession,
    *,
    abs_item_id: str,
    import_job: ImportJob | None = None,
    library_item: LibraryItem | None = None,
    requested_by: str = "system",
    allow_reencode: bool = False,
    engine: str | None = None,
) -> M4bConversion:
    if library_item is None and import_job is not None:
        library_item = await session.scalar(
            select(LibraryItem).where(LibraryItem.import_job_id == import_job.id)
        )
    rel_path = library_item.path if library_item else None
    if rel_path is None and import_job is not None:
        rel_path = (import_job.result or {}).get("rel_path")
    conversion = M4bConversion(
        abs_item_id=abs_item_id,
        import_job_id=import_job.id if import_job else None,
        library_item_id=library_item.id if library_item else None,
        book_id=(import_job.book_id if import_job else None)
        or (library_item.book_id if library_item else None),
        rel_path=rel_path,
        status=M4bStatus.PENDING,
        requested_by=requested_by,
        allow_reencode=allow_reencode,
        engine=engine,
        steps=[],
        source_files=[],
        seed_files=[],
    )
    session.add(conversion)
    await session.flush()
    step(conversion, "m4b", "created", f"angelegt von {requested_by}")
    return conversion
