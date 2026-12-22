from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.types import EditionKind, Language
from audioarr.db.models import (
    Author,
    Book,
    Download,
    DownloadStage,
    Edition,
    HistoryEvent,
    ImportJob,
    Job,
    LibraryItem,
    Mp3Policy,
    QualityProfile,
    Release,
    Series,
    SeriesBook,
    Wish,
    WishStatus,
)


async def _wheel_of_time(session: AsyncSession) -> tuple[Series, Series]:
    """The case the model exists for: 14 volumes in the original, 37 in German."""
    author = Author(name="Robert Jordan", folder_name="Robert Jordan")
    original = Series(name="The Wheel of Time", language=Language.EN, author=author)
    german = Series(
        name="Das Rad der Zeit",
        language=Language.DE,
        author=author,
        original=original,
        folder_name="Das Rad der Zeit",
    )

    eye = Book(title="The Eye of the World", language=Language.EN, authors=[author])
    original.book_links.append(SeriesBook(book=eye, position="1", position_sort=1.0))

    # Added out of order on purpose, the relationship has to sort them.
    for position, title in [(2, "Die Jagd beginnt"), (1, "Drohende Schatten")]:
        book = Book(title=title, language=Language.DE, authors=[author])
        german.book_links.append(
            SeriesBook(book=book, position=str(position), position_sort=float(position))
        )

    session.add_all([original, german])
    await session.commit()
    return original, german


async def test_series_are_kept_per_language_and_linked(session: AsyncSession) -> None:
    original, german = await _wheel_of_time(session)
    session.expunge_all()

    loaded = (
        await session.scalars(
            select(Series)
            .where(Series.id == german.id)
            .options(
                selectinload(Series.original),
                selectinload(Series.book_links).selectinload(SeriesBook.book),
            )
        )
    ).one()

    assert loaded.language is Language.DE
    assert loaded.original is not None
    assert loaded.original.id == original.id
    assert loaded.original.language is Language.EN
    assert [book.title for book in loaded.books] == ["Drohende Schatten", "Die Jagd beginnt"]
    assert [link.position for link in loaded.book_links] == ["1", "2"]

    translations = await (await session.get_one(Series, original.id)).awaitable_attrs.translations
    assert [series.name for series in translations] == ["Das Rad der Zeit"]


async def test_a_book_can_be_listed_in_several_series(session: AsyncSession) -> None:
    author = Author(name="Brandon Sanderson")
    stormlight = Series(name="The Stormlight Archive", language=Language.EN, author=author)
    cosmere = Series(name="The Cosmere", language=Language.EN, author=author)
    book = Book(title="The Way of Kings", language=Language.EN, authors=[author])
    book.series_links = [
        SeriesBook(series=stormlight, position="1", position_sort=1.0),
        SeriesBook(series=cosmere, position="6", position_sort=6.0, is_primary=False),
    ]
    session.add(book)
    await session.commit()

    primary = (
        await session.scalars(
            select(Series)
            .join(SeriesBook)
            .where(SeriesBook.book_id == book.id, SeriesBook.is_primary)
        )
    ).all()
    assert [series.name for series in primary] == ["The Stormlight Archive"]


async def test_editions_keep_language_kind_and_narrators(session: AsyncSession) -> None:
    author = Author(name="Rick Riordan")
    book = Book(title="Diebe im Olymp", language=Language.DE, authors=[author])
    book.editions = [
        Edition(
            title="Diebe im Olymp",
            language=Language.DE,
            abridged=False,
            narrators=["Marius Clarén"],
            asin="B004V0WGNC",
            runtime_minutes=561,
        ),
        Edition(
            title="Diebe im Olymp (Hörspiel)",
            language=Language.DE,
            kind=EditionKind.AUDIO_DRAMA,
            narrators=["Sprecher eins", "Sprecher zwei"],
        ),
    ]
    session.add(book)
    await session.commit()
    session.expunge_all()

    editions = (await session.scalars(select(Edition).order_by(Edition.id))).all()
    assert [edition.kind for edition in editions] == [
        EditionKind.READING,
        EditionKind.AUDIO_DRAMA,
    ]
    assert editions[0].abridged is False
    assert editions[1].abridged is None
    assert editions[1].narrators == ["Sprecher eins", "Sprecher zwei"]

    # Enums are stored by value, so the database stays readable and stable.
    raw = (await session.execute(text("SELECT language, kind FROM editions ORDER BY id"))).all()
    assert [tuple(row) for row in raw] == [("de", "reading"), ("de", "audio_drama")]


async def test_an_asin_identifies_one_edition(session: AsyncSession) -> None:
    book = Book(title="Daughter of the Deep", language=Language.EN)
    book.editions = [
        Edition(title="Daughter of the Deep", language=Language.EN, asin="B0000000AA"),
        Edition(title="Daughter of the Deep", language=Language.EN, asin="B0000000AA"),
    ]
    session.add(book)

    with pytest.raises(IntegrityError):
        await session.commit()


async def test_unknown_enum_values_are_rejected(session: AsyncSession) -> None:
    session.add(Book(title="Kaputt", language="fr"))

    with pytest.raises(StatementError):
        await session.commit()


async def test_a_wish_targets_either_a_book_or_a_series(session: AsyncSession) -> None:
    _, german = await _wheel_of_time(session)
    series_id = german.id
    book_ids = [link.book_id for link in german.book_links]

    session.add(Wish(language=Language.DE))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()

    session.add(Wish(language=Language.DE, book_id=book_ids[0], series_id=series_id))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()

    series_wish = Wish(language=Language.DE, series_id=series_id, requested_by="alex")
    series_wish.children = [Wish(language=Language.DE, book_id=book_id) for book_id in book_ids]
    session.add(series_wish)
    await session.commit()

    assert series_wish.status is WishStatus.PENDING
    assert await session.scalar(select(func.count()).select_from(Wish)) == 3


async def test_a_default_quality_profile_exists(session: AsyncSession) -> None:
    profile = (await session.scalars(select(QualityProfile))).one()

    assert profile.is_default
    assert profile.prefer_unabridged
    assert profile.formats == ["m4b", "m4a", "mp3"]
    assert profile.mp3_policy is Mp3Policy.KEEP
    assert profile.created_at.tzinfo is UTC


async def test_wish_falls_back_to_the_default_profile_when_its_profile_is_deleted(
    session: AsyncSession,
) -> None:
    profile = QualityProfile(name="Nur M4B", formats=["m4b"])
    book = Book(title="Daughter of the Deep", language=Language.EN)
    wish = Wish(book=book, language=Language.EN, quality_profile=profile)
    session.add(wish)
    await session.commit()

    await session.delete(profile)
    await session.commit()
    await session.refresh(wish)

    assert wish.quality_profile_id is None


async def test_workflow_rows_reference_each_other(session: AsyncSession) -> None:
    book = Book(title="Daughter of the Deep", language=Language.EN)
    wish = Wish(book=book, language=Language.EN)
    release = Release(
        wish=wish,
        book=book,
        indexer_id="3",
        indexer_name="MyAnonamouse",
        guid="mam-123",
        title="Rick Riordan - Daughter of the Deep [Unabridged, M4B, English]",
        size_bytes=6 * 1024**3,
        language=Language.EN,
        abridged=False,
        score=120,
    )
    download = Download(
        release=release,
        wish=wish,
        client_id="c0ffee" * 6 + "c0ff",
        name=release.title,
        category="audioarr",
    )
    job = Job(kind="import.run")
    session.add_all([download, job])
    await session.flush()
    import_job = ImportJob(
        download=download, wish=wish, book=book, job_id=job.id, source_path="/data/dl/x"
    )
    item = LibraryItem(
        book=book,
        import_job=import_job,
        path="Rick Riordan/Daughter of the Deep",
        managed=True,
        files=[{"path": "Daughter of the Deep.m4b", "size_bytes": 1}],
        file_count=1,
        abs_item_id="li_abc",
    )
    session.add_all(
        [
            item,
            HistoryEvent(event_type="release.grabbed", actor="job:search.wish", book_id=book.id),
        ]
    )
    await session.commit()

    assert download.stage is DownloadStage.PENDING
    assert download.progress == 0.0
    assert release.rejections == []
    assert release.size_bytes == 6 * 1024**3
    assert item.detected == {}


async def test_deleting_a_book_removes_what_only_makes_sense_with_it(
    session: AsyncSession,
) -> None:
    author = Author(name="Rick Riordan")
    book = Book(title="Daughter of the Deep", language=Language.EN, authors=[author])
    book.editions = [Edition(title="Daughter of the Deep", language=Language.EN)]
    wish = Wish(book=book, language=Language.EN)
    release = Release(wish=wish, indexer_id="3", indexer_name="MAM", guid="g", title="t")
    download = Download(release=release, wish=wish, name="t", client_id="hash")
    item = LibraryItem(book=book, path="Rick Riordan/Daughter of the Deep")
    session.add_all([download, item])
    await session.flush()
    event = HistoryEvent(event_type="wish.created", book_id=book.id, wish_id=wish.id)
    session.add(event)
    await session.commit()

    await session.delete(book)
    await session.commit()
    session.expunge_all()

    async def count(model: type) -> int:
        return await session.scalar(select(func.count()).select_from(model)) or 0

    assert await count(Edition) == 0
    assert await count(Wish) == 0
    assert await count(Release) == 0
    assert await count(Author) == 1
    # What happened and what is on disk stays, only the reference is gone.
    kept_download = (await session.scalars(select(Download))).one()
    assert kept_download.wish_id is None
    assert kept_download.release_id is None
    kept_item = (await session.scalars(select(LibraryItem))).one()
    assert kept_item.book_id is None
    kept_event = (await session.scalars(select(HistoryEvent))).one()
    assert kept_event.book_id is None
    assert kept_event.wish_id is None


async def test_an_author_with_series_cannot_be_deleted(session: AsyncSession) -> None:
    original, _ = await _wheel_of_time(session)
    author = await session.get_one(Author, original.author_id)

    with pytest.raises(IntegrityError):
        await session.execute(text("DELETE FROM authors WHERE id = :id"), {"id": author.id})


async def test_one_row_per_download_in_the_client(session: AsyncSession) -> None:
    # Several downloads may wait for the client at the same time (no client id yet) ...
    session.add_all([Download(name="a"), Download(name="b")])
    await session.commit()

    # ... but one torrent is one download.
    session.add_all([Download(name="c", client_id="hash"), Download(name="d", client_id="hash")])
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_timestamps_come_back_timezone_aware(session: AsyncSession) -> None:
    berlin = timezone(timedelta(hours=1))
    wish_time = datetime(2026, 11, 15, 16, 0, tzinfo=berlin)
    book = Book(title="Daughter of the Deep", language=Language.EN)
    wish = Wish(book=book, language=Language.EN, last_searched_at=wish_time)
    session.add(wish)
    await session.commit()
    session.expunge_all()

    loaded = (await session.scalars(select(Wish))).one()

    assert loaded.last_searched_at == wish_time
    assert loaded.last_searched_at is not None
    assert loaded.last_searched_at.tzinfo is UTC
    assert loaded.created_at.tzinfo is UTC
    assert datetime.now(UTC) - loaded.created_at < timedelta(minutes=1)


async def test_naive_timestamps_are_refused(session: AsyncSession) -> None:
    book = Book(title="Daughter of the Deep", language=Language.EN)
    session.add(Wish(book=book, language=Language.EN, fulfilled_at=datetime(2026, 11, 15)))

    with pytest.raises(StatementError):
        await session.commit()
