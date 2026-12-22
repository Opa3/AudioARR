"""Finding books that lie in the library more than once (``core/library/duplicates.py``)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.library.duplicates import (
    DuplicateGroup,
    DuplicateReason,
    Listening,
    SuggestReason,
    blocked,
    find_duplicates,
    group_of,
    keep_all,
    show_again,
    stays_instead,
    suggest,
)
from audioarr.core.releases.scoring import ScoringRules
from audioarr.core.types import Language
from audioarr.db.models import AudioFormat, Book, Edition, LibraryItem, Series, Wish
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import EYE, RAD_1, RAD_2, RAD_2_ABRIDGED, STANDALONE, edition

NOW = datetime(2026, 11, 22, 20, 0, tzinfo=UTC)
RULES = ScoringRules()
POTTER_DE = edition(
    "B0POTTERD1",
    "Harry Potter und der Stein der Weisen",
    authors=("J.K. Rowling",),
    series=(("Harry Potter", "1", "B0SERIESD1"),),
    narrators=("Rufus Beck",),
)
POTTER_EN = edition(
    "B0POTTERE1",
    "Harry Potter and the Philosopher's Stone",
    authors=("J.K. Rowling",),
    series=(("Harry Potter", "1", "B0SERIESE1"),),
    language=Language.EN,
    narrators=("Jim Dale",),
)
POTTER_EN_2 = edition(
    "B0POTTERE2",
    "Harry Potter and the Chamber of Secrets",
    authors=("J.K. Rowling",),
    series=(("Harry Potter", "2", "B0SERIESE1"),),
    language=Language.EN,
    narrators=("Jim Dale",),
)


async def _folder(
    session: AsyncSession,
    path: str,
    metadata: EditionMetadata | None = None,
    *,
    detected: dict[str, Any] | None = None,
    audio_format: AudioFormat | None = AudioFormat.MP3,
    abs_item_id: str | None = None,
    missing: bool = False,
) -> LibraryItem:
    found: Edition | None = None
    if metadata is not None:
        found = await add_edition(session, metadata)
    item = LibraryItem(
        path=path,
        book_id=found.book_id if found else None,
        edition_id=found.id if found else None,
        detected=detected or {},
        audio_format=audio_format,
        file_count=1,
        size_bytes=1000,
        abs_item_id=abs_item_id,
        is_missing=missing,
    )
    session.add(item)
    await session.flush()
    return item


def _paths(groups: list[DuplicateGroup]) -> list[list[str]]:
    return [[member.item.path for member in group.members] for group in groups]


async def test_two_folders_of_one_book_are_a_certain_group(session: AsyncSession) -> None:
    await _folder(session, "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten", RAD_1)
    await _folder(session, "Downloads/Drohende Schatten", RAD_1)
    await _folder(session, "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt", RAD_2)
    await _folder(session, "Weg/Die Jagd beginnt", RAD_2, missing=True)

    groups = await find_duplicates(session)

    assert _paths(groups) == [
        [
            "Downloads/Drohende Schatten",
            "Robert Jordan/Das Rad der Zeit (DE)/01 - Drohende Schatten",
        ]
    ]
    assert groups[0].reasons == (DuplicateReason.SAME_BOOK,)
    assert groups[0].sure
    assert groups[0].members[0].narrators == ("Helmut Krauss",)
    assert groups[0].key == "-".join(str(member.item.id) for member in groups[0].members)


async def test_an_abridged_and_an_unabridged_reading_are_one_book(session: AsyncSession) -> None:
    full = await _folder(session, "Jordan/02 - Die Jagd beginnt", RAD_2)
    short = await _folder(session, "Jordan/02 - Die Jagd beginnt (gekürzt)", RAD_2_ABRIDGED)

    (group,) = await find_duplicates(session)

    assert group.reasons == (DuplicateReason.SAME_BOOK,)
    assert {member.item.id: member.abridged for member in group.members} == {
        full.id: False,
        short.id: True,
    }
    # Same format, nobody listened: the unabridged reading is the better one.
    assert suggest(group, {}, RULES) == (full.id, SuggestReason.QUALITY)
    assert suggest(group, None, RULES) == (full.id, SuggestReason.QUALITY)


async def test_another_release_listed_as_a_book_of_its_own(session: AsyncSession) -> None:
    await _folder(session, "Anna Autorin/Ein Einzelband", STANDALONE)
    other = edition("B0STAND002", "Ein Einzelband: Roman", authors=("Anna Autorin",))
    await _folder(session, "Anna Autorin/Ein Einzelband - Roman", other)
    # The same title by somebody else is another book.
    await _folder(
        session, "Otto Anders/Ein Einzelband", edition("B0STAND003", "Ein Einzelband: Krimi")
    )
    assert len(list(await session.scalars(select(Book)))) == 3

    (group,) = await find_duplicates(session)

    assert group.reasons == (DuplicateReason.OTHER_EDITION,)
    assert not group.sure
    assert _paths([group]) == [
        ["Anna Autorin/Ein Einzelband", "Anna Autorin/Ein Einzelband - Roman"]
    ]


async def test_two_volumes_with_one_title_are_no_duplicates(session: AsyncSession) -> None:
    for position in ("1", "2"):
        await _folder(
            session,
            f"Autor/Saga/0{position} - Das Erbe",
            edition(
                f"B0ERBE000{position}",
                "Das Erbe",
                authors=("Autor",),
                series=(("Saga", position, "B0SAGA0001"),),
            ),
        )

    assert await find_duplicates(session) == []


async def test_the_same_volume_in_german_and_english(session: AsyncSession) -> None:
    german = await _folder(session, "J.K. Rowling/Harry Potter (DE)/01 - Stein", POTTER_DE)
    english = await _folder(session, "J.K. Rowling/Harry Potter (EN)/01 - Stone", POTTER_EN)
    await _folder(session, "J.K. Rowling/Harry Potter (EN)/02 - Chamber", POTTER_EN_2)

    (group,) = await find_duplicates(session)

    assert group.item_ids == {german.id, english.id}
    assert group.reasons == (DuplicateReason.OTHER_LANGUAGE,)
    assert [member.language for member in group.members] == ["de", "en"]
    # Which language stays is a matter of taste, also when only one was listened to.
    listening = {"abs-de": Listening(listeners=2, seconds=3600)}
    german.abs_item_id = "abs-de"
    assert suggest(group, listening, RULES) is None


async def test_translated_series_only_count_when_linked_and_of_one_length(
    session: AsyncSession,
) -> None:
    german = await _folder(session, "Jordan/Das Rad der Zeit (DE)/01", RAD_1)
    english = await _folder(session, "Jordan/The Wheel of Time (EN)/01", EYE)
    assert await find_duplicates(session) == []  # other names, and Audible does not link them

    series = {row.language: row for row in await session.scalars(select(Series))}
    series[Language.DE].original_series_id = series[Language.EN].id
    await session.flush()
    session.expire_all()

    (group,) = await find_duplicates(session)
    assert group.item_ids == {german.id, english.id}
    assert group.reasons == (DuplicateReason.OTHER_LANGUAGE,)

    # The translation was split into more volumes: volume 1 is not volume 1.
    await add_edition(session, RAD_2)
    await session.flush()
    session.expire_all()
    assert await find_duplicates(session) == []


async def test_the_same_work_at_hardcover(session: AsyncSession) -> None:
    await _folder(session, "Jordan/Das Rad der Zeit (DE)/01", RAD_1)
    await _folder(session, "Jordan/The Wheel of Time (EN)/01", EYE)
    for book in await session.scalars(select(Book)):
        book.hardcover_id = "4711"
    await session.flush()
    session.expire_all()

    (group,) = await find_duplicates(session)

    assert group.reasons == (DuplicateReason.OTHER_LANGUAGE,)


async def test_a_folder_without_a_book_named_like_another(session: AsyncSession) -> None:
    await _folder(session, "Anna Autorin/Ein Einzelband", STANDALONE)
    await _folder(
        session,
        "Neu/Ein Einzelband",
        detected={"title": "Ein Einzelband", "authors": ["Autorin, Anna"]},
    )
    # The same title by another author, and another title by the same author.
    await _folder(
        session, "Neu/Otto", detected={"title": "Ein Einzelband", "authors": ["Otto Anders"]}
    )
    await _folder(
        session, "Neu/Zwei", detected={"title": "Ein Zweiteiler", "authors": ["Anna Autorin"]}
    )

    (group,) = await find_duplicates(session)

    assert _paths([group]) == [["Anna Autorin/Ein Einzelband", "Neu/Ein Einzelband"]]
    assert group.reasons == (DuplicateReason.SAME_NAMES,)
    assert not group.sure


async def test_folders_without_a_book_by_series_and_by_asin(session: AsyncSession) -> None:
    def volume(sequence: str, **more: Any) -> dict[str, Any]:
        return {
            "title": f"Band {sequence}",
            "authors": ["Erin Hunter"],
            "series": [{"name": "Warrior Cats", "sequence": sequence}],
            **more,
        }

    await _folder(session, "Erin Hunter/Warrior Cats/01 - In die Wildnis", detected=volume("1"))
    await _folder(session, "Eingang/Warrior Cats 1", detected=volume("01", title="In die Wildnis"))
    await _folder(session, "Erin Hunter/Warrior Cats/02 - Feuer und Eis", detected=volume("2"))
    await _folder(session, "A/Erstes", detected={"title": "Erstes", "asin": "B0GLEICH01"})
    await _folder(session, "B/Anderes", detected={"server": {"asin": "b0gleich01"}})

    groups = await find_duplicates(session)

    assert _paths(groups) == [
        ["A/Erstes", "B/Anderes"],
        ["Eingang/Warrior Cats 1", "Erin Hunter/Warrior Cats/01 - In die Wildnis"],
    ]
    assert {group.reasons for group in groups} == {(DuplicateReason.SAME_NAMES,)}


async def test_keeping_all_hides_a_group_until_another_folder_joins(
    session: AsyncSession,
) -> None:
    one = await _folder(session, "A/Drohende Schatten", RAD_1)
    two = await _folder(session, "B/Drohende Schatten", RAD_1)

    keep_all([one, two], by="alex", now=NOW)
    await session.flush()

    assert await find_duplicates(session) == []
    (kept,) = await find_duplicates(session, kept=True)
    assert kept.kept
    assert kept.item_ids == {one.id, two.id}
    assert one.detected["duplicates"] == {
        "kept_with": [two.id],
        "kept_by": "alex",
        "kept_at": NOW.isoformat(),
    }
    assert await group_of(session, [one.id, two.id]) is not None

    three = await _folder(session, "C/Drohende Schatten", RAD_1)
    (group,) = await find_duplicates(session)
    assert group.item_ids == {one.id, two.id, three.id}

    show_again([one, two])
    await session.flush()
    assert "duplicates" not in one.detected
    assert await find_duplicates(session, kept=True) == []


async def test_group_of_only_knows_folders_that_belong_together(session: AsyncSession) -> None:
    one = await _folder(session, "A/Drohende Schatten", RAD_1)
    two = await _folder(session, "B/Drohende Schatten", RAD_1)
    other = await _folder(session, "B/Die Jagd beginnt", RAD_2)

    assert await group_of(session, [one.id, two.id]) is not None
    assert await group_of(session, [one.id, other.id]) is None
    assert await group_of(session, [one.id]) is None


async def test_the_folder_somebody_listened_to_is_suggested(session: AsyncSession) -> None:
    mp3 = await _folder(session, "A/Drohende Schatten", RAD_1, abs_item_id="abs-mp3")
    m4b = await _folder(
        session, "B/Drohende Schatten", RAD_1, audio_format=AudioFormat.M4B, abs_item_id="abs-m4b"
    )
    (group,) = await find_duplicates(session)

    assert suggest(group, {}, RULES) == (m4b.id, SuggestReason.QUALITY)
    heard = {"abs-mp3": Listening(listeners=1, seconds=600)}
    assert suggest(group, heard, RULES) == (mp3.id, SuggestReason.LISTENED)
    # Both have listeners: whichever goes, somebody loses the place they stopped at.
    heard["abs-m4b"] = Listening(listeners=1, seconds=60)
    assert suggest(group, heard, RULES) is None


async def test_nothing_is_suggested_between_equal_folders(session: AsyncSession) -> None:
    await _folder(session, "A/Drohende Schatten", RAD_1)
    await _folder(session, "B/Drohende Schatten", RAD_1)
    (group,) = await find_duplicates(session)

    assert suggest(group, {}, RULES) is None


async def test_a_folder_an_upgrade_wish_wants_to_replace_is_blocked(
    session: AsyncSession,
) -> None:
    one = await _folder(session, "A/Drohende Schatten", RAD_1)
    two = await _folder(session, "B/Drohende Schatten", RAD_1)
    book = await session.get(Book, one.book_id)
    assert book is not None
    await session.commit()
    assert await blocked(session, [one.id, two.id]) == {}

    session.add(
        Wish(
            book_id=book.id,
            language=Language.DE,
            replaces_item_id=two.id,
            requested_by="alex",
        )
    )
    await session.flush()
    wish = await session.scalar(select(Wish))
    assert wish is not None

    assert await blocked(session, [one.id, two.id]) == {
        two.id: f"Wunsch {wish.id} sucht ein besseres Release für diesen Ordner"
    }


async def test_the_closest_folder_that_stays_stands_for_the_one_in_the_trash(
    session: AsyncSession,
) -> None:
    german = await _folder(session, "A/Harry Potter 1", POTTER_DE)
    again = await _folder(session, "B/Harry Potter 1", POTTER_DE)
    english = await _folder(session, "C/Harry Potter 1", POTTER_EN)
    (group,) = await find_duplicates(session)

    assert stays_instead(group, again.id, [english.id, german.id]) == german.id
    assert stays_instead(group, english.id, [again.id, german.id]) == again.id
