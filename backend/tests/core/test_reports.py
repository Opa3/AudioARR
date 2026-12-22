"""Problem reports (AP-174): report, talk, resolve, search again."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.reports import (
    ReportError,
    add_message,
    create_report,
    reopen_report,
    reported_release,
    resolve_report,
    search_again,
)
from audioarr.core.search import SearchBudget, best_release, load_wish, search_wish
from audioarr.core.settings import SearchSettings
from audioarr.core.upgrades import done_before_search, is_report_replacement
from audioarr.db.models import (
    AudioFormat,
    Book,
    Download,
    HistoryEvent,
    ImportJob,
    LibraryItem,
    ProblemReport,
    Release,
    ReleaseBlock,
    ReportReason,
    ReportStatus,
    User,
    Wish,
    WishFollower,
    WishStatus,
)

from ..fakes import RAD_2, FakeIndexer, mam_hit

LOADED = "Die Jagd beginnt by Robert Jordan [GER / M4B]"


async def _owned(
    session: AsyncSession, *, loaded: bool = True, audio_format: AudioFormat = AudioFormat.M4B
) -> tuple[Book, LibraryItem]:
    """A book in the library, in M4B (meets the profile). ``loaded``: AudioARR loaded it."""
    edition = await add_edition(session, RAD_2)
    book = await session.get_one(Book, edition.book_id)
    item = LibraryItem(
        path="Robert Jordan/Das Rad der Zeit/02 - Die Jagd beginnt",
        book_id=book.id,
        edition_id=edition.id,
        audio_format=audio_format,
        size_bytes=432_000_000,
        duration_seconds=54_000,
        managed=loaded,
    )
    if loaded:
        wish = Wish(
            book_id=book.id,
            language=book.language,
            status=WishStatus.FULFILLED,
            requested_by="anna",
        )
        session.add(wish)
        await session.flush()
        release = Release(
            wish_id=wish.id,
            book_id=book.id,
            indexer_id="1",
            indexer_name="MyAnonamouse",
            guid=f"mam:{LOADED}",
            title=LOADED,
        )
        session.add(release)
        await session.flush()
        download = Download(
            release_id=release.id, wish_id=wish.id, client_id="ABCDEF", name=release.title
        )
        session.add(download)
        await session.flush()
        job = ImportJob(
            wish_id=wish.id, book_id=book.id, download_id=download.id, source_path="/downloads/x"
        )
        session.add(job)
        await session.flush()
        item.import_job_id = job.id
    session.add(item)
    await session.flush()
    return book, item


async def _events(session: AsyncSession, event_type: str) -> list[HistoryEvent]:
    return list(
        await session.scalars(
            select(HistoryEvent)
            .where(HistoryEvent.event_type == event_type)
            .order_by(HistoryEvent.id)
        )
    )


async def test_a_report_remembers_the_folder_and_tells_the_admins(session: AsyncSession) -> None:
    book, item = await _owned(session)

    report = await create_report(
        session, book, reason=ReportReason.CHAPTERS, text="  Kapitel 3 fehlt ", by="anna"
    )

    assert report.status is ReportStatus.OPEN
    assert (report.library_item_id, report.title, report.text) == (
        item.id,
        "Die Jagd beginnt",
        "Kapitel 3 fehlt",
    )
    [event] = await _events(session, "report.created")
    assert event.message == (
        "Problem gemeldet: Die Jagd beginnt (Kapitel fehlen oder sind falsch, von anna)"
    )
    assert event.data == {"report_id": report.id, "reason": "chapters"}
    assert event.book_id == book.id


async def test_answers_of_admins_reach_the_reporter(session: AsyncSession) -> None:
    book, _ = await _owned(session)
    report = await create_report(session, book, reason=ReportReason.OTHER, text="", by="anna")

    await add_message(session, report, by="anna", text="Hallo?", from_admin=False)
    await add_message(session, report, by="alex", text=" Schaue ich mir an. ", from_admin=True)
    # An admin who reported it themselves gets no message about their own answer.
    own = await create_report(session, book, reason=ReportReason.OTHER, text="", by="alex")
    await add_message(session, own, by="alex", text="Notiz", from_admin=True)

    [replied] = await _events(session, "report.replied")
    assert replied.data == {
        "report_id": report.id,
        "logins": ["anna"],
        "reply": "Schaue ich mir an.",
    }
    [commented] = await _events(session, "report.commented")
    assert commented.data == {"report_id": report.id}
    await session.refresh(report, ["messages"])
    assert [(m.author, m.from_admin, m.text) for m in report.messages] == [
        ("anna", False, "Hallo?"),
        ("alex", True, "Schaue ich mir an."),
    ]


async def test_resolving_and_reopening(session: AsyncSession) -> None:
    book, _ = await _owned(session)
    report = await create_report(session, book, reason=ReportReason.QUALITY, text="", by="anna")

    await resolve_report(session, report, by="alex", text="Neu geladen")
    await resolve_report(session, report, by="alex")  # twice is fine

    assert report.status is ReportStatus.RESOLVED
    assert report.resolved_by == "alex"
    assert report.resolved_at is not None
    [resolved] = await _events(session, "report.resolved")
    assert resolved.data["logins"] == ["anna"]
    assert resolved.data["reply"] == "Neu geladen"

    await reopen_report(session, report, by="anna")
    reopened = await session.get_one(ProblemReport, report.id)
    assert (reopened.status, reopened.resolved_by, reopened.resolved_at) == (
        ReportStatus.OPEN,
        None,
        None,
    )
    assert len(await _events(session, "report.reopened")) == 1

    # The reporter closing their own report is not news for them.
    await resolve_report(session, report, by="anna")
    assert len(await _events(session, "report.resolved")) == 1


async def test_search_again_blocks_the_release_and_wishes_a_replacement(
    session: AsyncSession,
) -> None:
    book, item = await _owned(session)
    session.add(User(login="anna"))
    report = await create_report(
        session, book, reason=ReportReason.BROKEN_FILE, text="bricht ab", by="anna"
    )
    found = await reported_release(session, item)
    assert found is not None
    release, download = found

    wish = await search_again(session, report, by="alex")

    # The item meets the profile (M4B), it is replaced all the same.
    assert wish.replaces_item_id == item.id
    assert wish.requested_by == "alex"
    assert report.replacement_wish_id == wish.id
    assert await is_report_replacement(session, wish.id)
    block = await session.scalar(select(ReleaseBlock))
    assert block is not None
    assert (block.guid, block.info_hash, block.reason) == (
        release.guid,
        "abcdef",
        "Problem gemeldet: kaputte Datei",
    )
    assert block.download_id == download.id
    follower = await session.scalar(select(WishFollower))
    assert follower is not None and follower.wish_id == wish.id and follower.notify
    await session.refresh(report, ["messages"])
    assert report.messages[-1].author == "system"
    assert "Das Release ist gesperrt" in report.messages[-1].text
    [event] = await _events(session, "report.search_again")
    assert event.data == {"report_id": report.id, "blocked": True}
    # The search does not settle it because the folder meets the profile.
    assert await done_before_search(session, wish) is None


async def test_search_again_for_a_folder_audioarr_did_not_load(session: AsyncSession) -> None:
    book, item = await _owned(session, loaded=False)
    report = await create_report(session, book, reason=ReportReason.WRONG_BOOK, text="", by="alex")

    wish = await search_again(session, report, by="alex")

    assert wish.replaces_item_id == item.id
    assert await session.scalar(select(ReleaseBlock)) is None
    # Reported by the admin who searches again: no follower row for them.
    assert await session.scalar(select(WishFollower)) is None
    await session.refresh(report, ["messages"])
    assert report.messages[-1].text.startswith("Neu gesucht: AudioARR sucht ein anderes")


async def test_search_again_needs_the_book_in_the_library(session: AsyncSession) -> None:
    book, item = await _owned(session)
    report = await create_report(session, book, reason=ReportReason.OTHER, text="", by="anna")
    first = await search_again(session, report, by="alex")

    # One open wish per book.
    with pytest.raises(ReportError, match="schon gewünscht"):
        await search_again(session, report, by="alex")

    first.status = WishStatus.CANCELLED
    item.is_missing = True
    with pytest.raises(ReportError, match="nicht in der Bibliothek"):
        await search_again(session, report, by="alex")

    report.book_id = None
    with pytest.raises(ReportError, match="gibt es nicht mehr"):
        await search_again(session, report, by="alex")


async def test_a_replacement_takes_a_release_that_is_not_better(
    session: AsyncSession, tmp_path: Path
) -> None:
    book, _ = await _owned(session)
    report = await create_report(session, book, reason=ReportReason.BROKEN_FILE, text="", by="anna")
    replacement = await search_again(session, report, by="alex")
    await session.commit()
    blocked = mam_hit(LOADED)
    same = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B] neu")
    wish = await load_wish(session, replacement.id)
    assert wish is not None

    releases = await search_wish(
        session,
        wish,
        FakeIndexer({"Die Jagd beginnt Robert Jordan": [blocked, same]}),
        cipher=SecretCipher.load_or_create(tmp_path / "secret.key"),
        settings=SearchSettings(),
        budget=SearchBudget(),
    )

    by_title = {release.title: release for release in releases}
    assert by_title[same.title].rejections == []
    assert by_title[blocked.title].rejections == ["Gesperrt nach einem Fehlversuch"]
    assert best_release(releases) is by_title[same.title]
    reports = list(await session.scalars(select(ProblemReport)))
    assert [r.replacement_wish_id for r in reports] == [replacement.id]
