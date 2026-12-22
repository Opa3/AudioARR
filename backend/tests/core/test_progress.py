"""Where a request stands (AP-190) and the links to Audiobookshelf (AP-191)."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.downloads import FOUND_WAITING
from audioarr.core.library.links import author_link, series_link, web_base
from audioarr.core.progress import (
    Hint,
    RequestProgress,
    Stage,
    VolumeCounts,
    request_progress,
    series_progress,
)
from audioarr.core.settings import AppSettings, AudiobookshelfSettings
from audioarr.core.wishes import wish_series
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Author,
    Book,
    Download,
    DownloadStage,
    ImportJob,
    LibraryItem,
    Series,
    Wish,
    WishStatus,
)
from audioarr.db.models.m4b import M4bConversion, M4bStatus

from ..fakes import RAD_1, RAD_2, RAD_3, rad_der_zeit_series

NOW = utcnow()
ABS = AudiobookshelfSettings(url="http://abs.internal:13378", public_url="https://abs.example.org")


def _settings(
    url: str = "http://abs.internal:13378", public_url: str = "https://abs.example.org"
) -> AppSettings:
    return AppSettings(audiobookshelf=AudiobookshelfSettings(url=url, public_url=public_url))


async def _wish(session: AsyncSession, status: WishStatus, **values: object) -> Wish:
    edition = await add_edition(session, RAD_2)
    book = await session.get_one(Book, edition.book_id)
    wish = Wish(book_id=book.id, language=book.language, status=status, **values)
    session.add(wish)
    await session.flush()
    return wish


async def _progress(
    session: AsyncSession, wish: Wish, settings: AppSettings | None = None
) -> RequestProgress:
    loaded = await session.scalar(
        select(Wish)
        .where(Wish.id == wish.id)
        .options(
            selectinload(Wish.book),
            selectinload(Wish.series),
            selectinload(Wish.children).selectinload(Wish.book),
        )
        .execution_options(populate_existing=True)
    )
    assert loaded is not None
    found = await request_progress(session, [loaded], settings=settings or _settings(), now=NOW)
    return found[wish.id]


# --- stages of a book request -------------------------------------------------------------


async def test_waiting_for_approval(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.AWAITING_APPROVAL)

    assert await _progress(session, wish) == RequestProgress(stage=Stage.AWAITING_APPROVAL)


async def test_not_found_says_when_it_is_searched_again(session: AsyncSession) -> None:
    searched = NOW - timedelta(hours=2)
    wish = await _wish(session, WishStatus.NOT_FOUND, last_searched_at=searched)

    progress = await _progress(session, wish)

    assert progress.stage is Stage.SEARCHING
    assert progress.hint is Hint.NOT_FOUND
    # Default interval: 6 hours.
    assert progress.next_search_at == searched + timedelta(hours=6)


async def test_overdue_search_has_no_time(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.NOT_FOUND, last_searched_at=NOW - timedelta(days=2))

    progress = await _progress(session, wish)

    assert (progress.hint, progress.next_search_at) == (Hint.NOT_FOUND, None)


async def test_upgrade_wishes_are_searched_weekly(session: AsyncSession) -> None:
    searched = NOW - timedelta(days=1)
    wish = await _wish(session, WishStatus.NOT_FOUND, last_searched_at=searched)
    item = LibraryItem(book_id=wish.book_id, path="Robert Jordan/x")
    session.add(item)
    await session.flush()
    wish.replaces_item_id = item.id

    progress = await _progress(session, wish)

    assert progress.next_search_at == searched + timedelta(days=7)


async def test_announced_book_waits_for_its_release(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.PENDING)
    book = await session.get_one(Book, wish.book_id)
    book.release_date = NOW.date() + timedelta(days=30)

    progress = await _progress(session, wish)

    assert progress.stage is Stage.SEARCHING
    assert progress.hint is Hint.WAITING_FOR_RELEASE
    assert progress.release_date == book.release_date


async def test_downloading_with_percent_and_remaining_time(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.DOWNLOADING)
    session.add(
        Download(
            wish_id=wish.id,
            name="Robert Jordan - Die Jagd beginnt [MAM] m4b",
            stage=DownloadStage.DOWNLOADING,
            progress=0.426,
            eta_seconds=600,
            progress_changed_at=NOW - timedelta(seconds=5),
        )
    )
    await session.flush()

    progress = await _progress(session, wish)

    assert progress == RequestProgress(stage=Stage.DOWNLOADING, percent=42, eta_seconds=600)


async def test_a_download_without_progress_is_stalled(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.DOWNLOADING)
    session.add(
        Download(
            wish_id=wish.id,
            name="x",
            stage=DownloadStage.DOWNLOADING,
            progress=0.5,
            eta_seconds=8_640_000,
            progress_changed_at=NOW - timedelta(hours=1),
        )
    )
    await session.flush()

    progress = await _progress(session, wish)

    assert (progress.stage, progress.hint, progress.percent) == (
        Stage.DOWNLOADING,
        Hint.STALLED,
        50,
    )
    assert progress.eta_seconds is None


async def test_a_problem_keeps_its_stage(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.NEEDS_ATTENTION)
    session.add(Download(wish_id=wish.id, name="x", stage=DownloadStage.SEEDING, progress=1.0))
    await session.flush()

    progress = await _progress(session, wish)

    assert (progress.stage, progress.hint) == (Stage.IMPORTING, Hint.ADMIN_CHECKING)


async def test_a_failed_search_is_a_problem_while_searching(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.FAILED)

    progress = await _progress(session, wish)

    assert (progress.stage, progress.hint) == (Stage.SEARCHING, Hint.FAILED)


async def test_a_failed_import_is_a_problem_while_importing(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.FAILED)
    session.add(ImportJob(wish_id=wish.id, source_path="/downloads/x"))
    await session.flush()

    progress = await _progress(session, wish)

    assert (progress.stage, progress.hint) == (Stage.IMPORTING, Hint.FAILED)


async def test_m4b_conversion_runs_before_available(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.FULFILLED)
    session.add(
        M4bConversion(
            book_id=wish.book_id, abs_item_id="li-1", status=M4bStatus.ENCODING, progress=37.5
        )
    )
    await session.flush()

    progress = await _progress(session, wish)

    assert progress == RequestProgress(stage=Stage.CONVERTING, percent=37)


async def test_an_m4b_waiting_for_seeding_does_not_hold_back_the_book(
    session: AsyncSession,
) -> None:
    wish = await _wish(session, WishStatus.FULFILLED)
    session.add(M4bConversion(book_id=wish.book_id, abs_item_id="li-1", status=M4bStatus.WAITING))
    await session.flush()

    assert (await _progress(session, wish)).stage is Stage.AVAILABLE


async def test_available_links_to_the_book_in_audiobookshelf(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.FULFILLED)
    session.add(LibraryItem(book_id=wish.book_id, path="old", abs_item_id="li-old"))
    await session.flush()
    session.add(LibraryItem(book_id=wish.book_id, path="gone", abs_item_id="li-x", is_missing=True))
    session.add(LibraryItem(book_id=wish.book_id, path="new", abs_item_id="li-new"))
    await session.flush()

    progress = await _progress(session, wish)

    assert progress.stage is Stage.AVAILABLE
    assert progress.library_url == "https://abs.example.org/audiobookshelf/item/li-new"


async def test_no_link_without_audiobookshelf(session: AsyncSession) -> None:
    wish = await _wish(session, WishStatus.FULFILLED)
    session.add(LibraryItem(book_id=wish.book_id, path="x", abs_item_id="li-1"))
    await session.flush()

    progress = await _progress(session, wish, _settings(url="", public_url=""))

    assert progress == RequestProgress(stage=Stage.AVAILABLE)


# --- series requests ----------------------------------------------------------------------


async def test_series_request_counts_its_volumes(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2, RAD_3))
    result = await wish_series(session, series)
    volumes = {child.book_id: child for child in result.created}
    books = {
        book.title: book.id
        for book in await session.scalars(select(Book).where(Book.id.in_(volumes)))
    }
    volumes[books["Drohende Schatten"]].status = WishStatus.FULFILLED
    volumes[books["Die Jagd beginnt"]].status = WishStatus.DOWNLOADING
    volumes[books["Die Hoffnung des Drachen"]].status = WishStatus.NEEDS_ATTENTION
    session.add(
        LibraryItem(
            book_id=books["Drohende Schatten"],
            path="Robert Jordan/Das Rad der Zeit/01",
            abs_item_id="li-1",
            abs_library_id="lib-books",
            detected={"server": {"series": [{"id": "ser-7", "name": "Das Rad der Zeit"}]}},
        )
    )
    await session.flush()

    progress = await _progress(session, result.wish)

    assert progress.stage is Stage.DOWNLOADING
    assert progress.hint is Hint.ADMIN_CHECKING
    assert progress.volumes == VolumeCounts(total=3, available=1, downloading=1, problems=1)
    assert progress.library_url == (
        "https://abs.example.org/audiobookshelf/library/lib-books/series/ser-7"
    )


def test_series_with_everything_available() -> None:
    volumes = [RequestProgress(stage=Stage.AVAILABLE)] * 2

    progress = series_progress(WishStatus.FULFILLED, volumes, link="https://abs/series")

    assert progress.stage is Stage.AVAILABLE
    assert progress.volumes == VolumeCounts(total=2, available=2)
    assert progress.library_url == "https://abs/series"


def test_series_leaves_out_cancelled_volumes() -> None:
    volumes = [
        RequestProgress(stage=Stage.CANCELLED),
        RequestProgress(stage=Stage.SEARCHING, hint=Hint.NOT_FOUND),
    ]

    progress = series_progress(WishStatus.NOT_FOUND, volumes)

    assert progress.stage is Stage.SEARCHING
    assert progress.volumes == VolumeCounts(total=1, searching=1)
    assert progress.library_url is None


def test_rejected_series() -> None:
    volumes = [RequestProgress(stage=Stage.REJECTED)]

    assert series_progress(WishStatus.REJECTED, volumes).stage is Stage.REJECTED


# --- links --------------------------------------------------------------------------------


def test_web_base_adds_the_router_path() -> None:
    assert web_base(ABS) == "https://abs.example.org/audiobookshelf"
    assert web_base(AudiobookshelfSettings(url="http://abs:13378")) == (
        "http://abs:13378/audiobookshelf"
    )
    # An address with a path is taken as it is.
    assert web_base(AudiobookshelfSettings(public_url="https://home.example.org/abs")) == (
        "https://home.example.org/abs"
    )
    assert web_base(AudiobookshelfSettings(public_url="https://example.org/audiobookshelf/")) == (
        "https://example.org/audiobookshelf"
    )
    assert web_base(AudiobookshelfSettings()) is None


async def test_author_and_series_links_come_from_the_scan(session: AsyncSession) -> None:
    edition = await add_edition(session, RAD_1)
    book = await session.get_one(Book, edition.book_id)
    session.add(
        LibraryItem(
            book_id=book.id,
            path="Robert Jordan/Das Rad der Zeit/01",
            abs_item_id="li-1",
            abs_library_id="lib-books",
            detected={
                "server": {
                    "series": [{"id": "ser-7", "name": "das rad der zeit", "sequence": "1"}],
                    "author_ids": {"Robert Jordan": "aut-3"},
                }
            },
        )
    )
    await session.flush()
    author = await session.scalar(select(Author).where(Author.name == "Robert Jordan"))
    series = await session.scalar(select(Series).where(Series.name == "Das Rad der Zeit"))
    assert author is not None and series is not None

    assert await author_link(session, ABS, author) == (
        "https://abs.example.org/audiobookshelf/author/aut-3"
    )
    assert await series_link(session, ABS, series) == (
        "https://abs.example.org/audiobookshelf/library/lib-books/series/ser-7"
    )


async def test_no_series_link_before_a_scan(session: AsyncSession) -> None:
    edition = await add_edition(session, RAD_1)
    session.add(LibraryItem(book_id=edition.book_id, path="x", abs_item_id="li-1"))
    await session.flush()
    series = await session.scalar(select(Series).where(Series.name == "Das Rad der Zeit"))
    assert series is not None

    assert await series_link(session, ABS, series) is None


@pytest.mark.parametrize(
    ("stage", "hint"),
    [(DownloadStage.QUEUED, Hint.QUEUED), (DownloadStage.PAUSED, Hint.PAUSED)],
)
async def test_waiting_in_the_queue_or_paused_is_no_standstill(
    session: AsyncSession, stage: DownloadStage, hint: Hint
) -> None:
    wish = await _wish(session, WishStatus.DOWNLOADING)
    session.add(
        Download(
            wish_id=wish.id,
            name="x",
            stage=stage,
            progress=0.0,
            progress_changed_at=NOW - timedelta(days=1),
        )
    )
    await session.flush()

    progress = await _progress(session, wish)

    assert (progress.stage, progress.hint) == (Stage.DOWNLOADING, hint)


async def test_a_found_release_that_has_to_wait_says_so(session: AsyncSession) -> None:
    wish = await _wish(
        session, WishStatus.PENDING, status_message=f"{FOUND_WAITING}Tagesgrenze erreicht"
    )

    progress = await _progress(session, wish)

    assert (progress.stage, progress.hint) == (Stage.SEARCHING, Hint.WAITING_TURN)
