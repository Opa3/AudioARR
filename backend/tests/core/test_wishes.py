import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition, add_series
from audioarr.core.types import FallbackLanguage, Language
from audioarr.core.wishes import (
    AlreadyOwnedError,
    AlreadyWishedError,
    ProfileNotFoundError,
    WishAction,
    WishOptions,
    add_volume_to_series_wish,
    cancel_wish,
    change_awaiting_wish,
    next_actions,
    owned_elsewhere,
    refresh_parent,
    series_status,
    wish_book,
    wish_series,
)
from audioarr.db.models import Book, HistoryEvent, LibraryItem, Wish, WishStatus, WishVersion
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import RAD_1, RAD_2, RAD_3, edition, rad_der_zeit_series


async def _book(session: AsyncSession, metadata: EditionMetadata = RAD_1) -> Book:
    edition = await add_edition(session, metadata)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    return book


async def test_book_wish_is_saved_with_history(session: AsyncSession) -> None:
    book = await _book(session)

    wish = await wish_book(session, book, requested_by="alex")
    await session.commit()

    assert wish.status is WishStatus.PENDING
    assert wish.language is book.language
    assert wish.requested_by == "alex"
    assert wish.quality_profile_id is None
    event = await session.scalar(select(HistoryEvent).where(HistoryEvent.wish_id == wish.id))
    assert event is not None
    assert (event.event_type, event.actor) == ("wish.created", "user:alex")


async def test_a_book_is_wished_only_once(session: AsyncSession) -> None:
    book = await _book(session)
    first = await wish_book(session, book)

    with pytest.raises(AlreadyWishedError) as error:
        await wish_book(session, book)

    assert error.value.wish_id == first.id


async def test_a_closed_wish_does_not_block_a_new_one(session: AsyncSession) -> None:
    book = await _book(session)
    first = await wish_book(session, book)
    await cancel_wish(session, first)

    second = await wish_book(session, book)

    assert second.id != first.id


async def test_owned_books_are_not_wished(session: AsyncSession) -> None:
    book = await _book(session)
    item = LibraryItem(book_id=book.id, path="Robert Jordan/Das Rad der Zeit (DE)/01 - x")
    session.add(item)
    await session.flush()

    with pytest.raises(AlreadyOwnedError) as error:
        await wish_book(session, book)

    assert error.value.library_item_id == item.id


async def test_missing_folder_does_not_count_as_owned(session: AsyncSession) -> None:
    book = await _book(session)
    session.add(LibraryItem(book_id=book.id, path="gone", is_missing=True))
    await session.flush()

    assert (await wish_book(session, book)).status is WishStatus.PENDING


async def test_another_release_of_the_same_work_counts_as_owned(session: AsyncSession) -> None:
    """An older release with its own ASIN is a book of its own in the catalog."""
    volume = await _book(session, RAD_1)
    old = await _book(session, edition("B0OLDRAD01", "Drohende Schatten (Ungekürzt)"))
    item = LibraryItem(book_id=old.id, path="Robert Jordan/Drohende Schatten")
    session.add(item)
    await session.flush()

    assert await owned_elsewhere(session, [volume]) == {volume.id: item.id}


async def test_other_volumes_with_the_same_main_title_are_not_owned(
    session: AsyncSession,
) -> None:
    def ring(position: str, title: str, asin: str) -> EditionMetadata:
        return edition(
            asin,
            title,
            authors=("J. R. R. Tolkien",),
            series=(("Der Herr der Ringe", position, "S"),),
        )

    first = await _book(session, ring("1", "Der Herr der Ringe: Die Gefährten", "B0RING0001"))
    second = await _book(session, ring("2", "Der Herr der Ringe: Die zwei Türme", "B0RING0002"))
    third = await _book(session, ring("3", "Der Herr der Ringe", "B0RING0003"))
    english = await _book(
        session,
        edition(
            "B0RINGEN01",
            "Der Herr der Ringe: Die Gefährten",
            authors=("J. R. R. Tolkien",),
            language=Language.EN,
        ),
    )
    other_author = await _book(session, edition("B0RINGXX01", "Der Herr der Ringe: Die Gefährten"))
    session.add(LibraryItem(book_id=first.id, path="Tolkien/Der Herr der Ringe/1"))
    await session.flush()

    # Other subtitle, other volume of the same series, other language, other author.
    assert await owned_elsewhere(session, [second, third, english, other_author]) == {}


async def test_unknown_profile_is_refused(session: AsyncSession) -> None:
    book = await _book(session)

    with pytest.raises(ProfileNotFoundError):
        await wish_book(session, book, profile_id=999)


async def test_series_wish_asks_for_missing_volumes_only(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series())
    owned = await _book(session, RAD_1)
    session.add(LibraryItem(book_id=owned.id, path="Robert Jordan/Das Rad der Zeit (DE)/01"))
    wished = await _book(session, RAD_3)
    await wish_book(session, wished)

    result = await wish_series(session, series, requested_by="alex")
    await session.commit()

    books = [await session.get(Book, child.book_id) for child in result.created]
    assert [book.title for book in books if book] == ["Die Jagd beginnt"]
    assert sorted(reason for _, reason in result.skipped) == ["omnibus", "owned", "wished"]
    assert result.wish.status is WishStatus.PENDING
    assert all(child.parent_id == result.wish.id for child in result.created)


async def test_series_wish_without_missing_volumes_is_fulfilled(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1))
    owned = await _book(session, RAD_1)
    session.add(LibraryItem(book_id=owned.id, path="x"))

    result = await wish_series(session, series)

    assert result.created == []
    assert result.wish.status is WishStatus.FULFILLED
    assert result.wish.fulfilled_at is not None


async def test_series_is_wished_only_once(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2))
    first = await wish_series(session, series)

    with pytest.raises(AlreadyWishedError) as error:
        await wish_series(session, series)

    assert error.value.wish_id == first.wish.id


async def test_cancelling_a_series_cancels_open_volumes(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2))
    result = await wish_series(session, series)
    result.created[0].status = WishStatus.FULFILLED

    await cancel_wish(session, result.wish)
    await session.commit()

    children = (
        await session.scalars(
            select(Wish).where(Wish.parent_id == result.wish.id).order_by(Wish.id)
        )
    ).all()
    assert [child.status for child in children] == [WishStatus.FULFILLED, WishStatus.CANCELLED]
    assert result.wish.status is WishStatus.CANCELLED


async def test_parent_status_follows_the_volumes(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2))
    result = await wish_series(session, series)
    for child in result.created:
        child.status = WishStatus.FULFILLED
    await session.flush()

    await refresh_parent(session, result.wish.id)

    assert result.wish.status is WishStatus.FULFILLED
    assert result.wish.status_message == "2 von 2 Bänden in der Bibliothek"
    # The series arrived with its last volume; a volume open again takes that back.
    assert result.wish.fulfilled_at is not None
    result.created[0].status = WishStatus.DOWNLOADING
    await session.flush()
    await refresh_parent(session, result.wish.id)
    reopened = await session.get_one(Wish, result.wish.id)
    assert (reopened.status, reopened.fulfilled_at) == (WishStatus.DOWNLOADING, None)


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], WishStatus.FULFILLED),
        ([WishStatus.FULFILLED, WishStatus.DOWNLOADING], WishStatus.DOWNLOADING),
        ([WishStatus.NOT_FOUND, WishStatus.NEEDS_ATTENTION], WishStatus.NEEDS_ATTENTION),
        ([WishStatus.NOT_FOUND, WishStatus.FULFILLED], WishStatus.NOT_FOUND),
        ([WishStatus.CANCELLED, WishStatus.FULFILLED], WishStatus.FULFILLED),
        ([WishStatus.CANCELLED], WishStatus.CANCELLED),
        (
            [WishStatus.AWAITING_APPROVAL, WishStatus.AWAITING_APPROVAL],
            WishStatus.AWAITING_APPROVAL,
        ),
        ([WishStatus.AWAITING_APPROVAL, WishStatus.PENDING], WishStatus.PENDING),
        ([WishStatus.REJECTED, WishStatus.CANCELLED], WishStatus.REJECTED),
        ([WishStatus.REJECTED, WishStatus.FULFILLED], WishStatus.FULFILLED),
    ],
)
def test_series_status(statuses: list[WishStatus], expected: WishStatus) -> None:
    children = [Wish(status=status) for status in statuses]
    assert series_status(children) is expected


def test_next_actions() -> None:
    assert next_actions(Wish(book_id=1, status=WishStatus.NOT_FOUND)) == (
        WishAction.SEARCH,
        WishAction.PICK_RELEASE,
        WishAction.CANCEL,
    )
    assert WishAction.DECIDE in next_actions(Wish(book_id=1, status=WishStatus.NEEDS_ATTENTION))
    assert next_actions(Wish(series_id=1, status=WishStatus.DOWNLOADING)) == (WishAction.CANCEL,)
    assert next_actions(Wish(series_id=1, status=WishStatus.FULFILLED)) == ()


def test_next_actions_while_awaiting_approval() -> None:
    book = Wish(book_id=1, status=WishStatus.AWAITING_APPROVAL, requested_by="anna")
    series = Wish(series_id=1, status=WishStatus.AWAITING_APPROVAL, requested_by="anna")
    volume = Wish(book_id=1, parent_id=7, status=WishStatus.AWAITING_APPROVAL, requested_by="anna")
    approve_reject_cancel = (WishAction.APPROVE, WishAction.REJECT, WishAction.CANCEL)

    assert next_actions(book) == approve_reject_cancel
    assert next_actions(series) == approve_reject_cancel
    assert next_actions(volume) == ()
    assert next_actions(Wish(book_id=1, status=WishStatus.REJECTED)) == ()
    # Portal users can only withdraw their own request, and only while nothing is downloaded.
    assert next_actions(book, admin=False, viewer="anna") == (WishAction.CANCEL,)
    assert next_actions(series, admin=False, viewer="anna") == (WishAction.CANCEL,)
    assert next_actions(volume, admin=False, viewer="anna") == ()
    failed = Wish(book_id=1, status=WishStatus.FAILED, requested_by="anna")
    assert next_actions(failed, admin=False, viewer="anna") == ()
    # The requests of others they may only see (``view_requests``).
    assert next_actions(book, admin=False, viewer="bert") == ()
    assert next_actions(book, admin=False) == ()


CHOSEN = WishOptions(
    note="Bitte die neue Übersetzung.",
    version=WishVersion.UNABRIDGED,
    narrator="Helmut Krauss",
    fallback=FallbackLanguage.EN,
)


async def test_a_book_wish_keeps_what_was_chosen_with_it(session: AsyncSession) -> None:
    book = await _book(session)

    wish = await wish_book(session, book, requested_by="anna", options=CHOSEN)
    await session.commit()

    assert wish.note == "Bitte die neue Übersetzung."
    assert wish.wanted_version is WishVersion.UNABRIDGED
    assert wish.wanted_narrator == "Helmut Krauss"
    assert wish.fallback_choice is FallbackLanguage.EN
    event = await session.scalar(select(HistoryEvent).where(HistoryEvent.wish_id == wish.id))
    assert event is not None
    # The rules in words; the note is the person's own and stays in the data.
    assert event.message == (
        "Gewünscht: Drohende Schatten, nur ungekürzt, Sprecher Helmut Krauss, sonst Englisch"
    )
    assert event.data["options"] == {
        "note": "Bitte die neue Übersetzung.",
        "version": "unabridged",
        "narrator": "Helmut Krauss",
        "fallback_language": "en",
    }


async def test_a_wish_without_choices_reads_as_before(session: AsyncSession) -> None:
    book = await _book(session)

    wish = await wish_book(session, book, options=WishOptions(fallback=FallbackLanguage.NONE))
    plain = await wish_book(session, await _book(session, RAD_2))

    events = {
        event.wish_id: event
        for event in await session.scalars(select(HistoryEvent).order_by(HistoryEvent.id))
    }
    assert events[wish.id].message == "Gewünscht: Drohende Schatten, nur Deutsch"
    assert events[plain.id].message == "Gewünscht: Die Jagd beginnt"
    assert events[plain.id].data is None or "options" not in events[plain.id].data


async def test_the_volumes_of_a_series_wish_take_its_rules(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2))

    result = await wish_series(session, series, requested_by="anna", options=CHOSEN)
    later = await add_volume_to_series_wish(session, result.wish, await _book(session, RAD_3))
    await session.commit()

    assert result.wish.note == "Bitte die neue Übersetzung."
    for volume in (*result.created, later):
        # What the search reads goes to every volume, the note stays with the series.
        assert volume.note is None
        assert volume.wanted_version is WishVersion.UNABRIDGED
        assert volume.wanted_narrator == "Helmut Krauss"
        assert volume.fallback_choice is FallbackLanguage.EN


async def test_version_and_narrator_change_before_approval(session: AsyncSession) -> None:
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2))
    result = await wish_series(session, series, needs_approval=True, options=CHOSEN)

    changes = await change_awaiting_wish(
        session, result.wish, version=WishVersion.ABRIDGED, narrator=None, by="alex"
    )
    unchanged = await change_awaiting_wish(
        session, result.wish, version=WishVersion.ABRIDGED, by="alex"
    )

    assert changes == ["Fassung: nur gekürzt", "Sprecher: keine Vorgabe"]
    assert unchanged == []
    for wish in (result.wish, *result.created):
        assert wish.wanted_version is WishVersion.ABRIDGED
        assert wish.wanted_narrator is None
    # The person's own words are not for others to change.
    assert result.wish.note == "Bitte die neue Übersetzung."


async def test_another_book_drops_the_wished_narrator(session: AsyncSession) -> None:
    wish = await wish_book(session, await _book(session), needs_approval=True, options=CHOSEN)
    english = await _book(
        session, edition("B0EYE00001", "The Eye of the World", language=Language.EN)
    )

    changes = await change_awaiting_wish(session, wish, book=english, by="alex")

    assert changes == ["Buch „The Eye of the World“ (en)", "Sprecher: keine Vorgabe"]
    assert wish.wanted_narrator is None
    assert wish.wanted_version is WishVersion.UNABRIDGED
