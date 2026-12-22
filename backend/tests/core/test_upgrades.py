"""Upgrades: a better release replaces a book in the library, by the rules of the profile."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.releases.scoring import ScoringRules
from audioarr.core.search import (
    SearchBudget,
    best_release,
    load_book,
    load_wish,
    probe_upgrade,
    search_wish,
)
from audioarr.core.settings import SearchSettings
from audioarr.core.types import EditionKind
from audioarr.core.upgrades import (
    Cutoff,
    NotOwnedError,
    Obstacle,
    Quality,
    Reason,
    UpgradeNotNeededError,
    below_cutoff,
    cutoff_of,
    done_before_search,
    downloaded_before,
    due_for_check,
    estimated_bitrate,
    is_better,
    meets_profile,
    reasons_below,
    upgradable_books,
    upgrade_after_import,
    upgrade_check,
    wish_upgrade,
)
from audioarr.core.wishes import AlreadyWishedError, wish_book
from audioarr.db.models import (
    AudioFormat,
    Book,
    Download,
    Edition,
    HistoryEvent,
    ImportJob,
    LibraryItem,
    QualityProfile,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.metadata.base import EditionMetadata

from ..fakes import RAD_1, RAD_2, RAD_2_ABRIDGED, FakeIndexer, edition, mam_hit

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
RULES = ScoringRules(formats=(AudioFormat.M4B, AudioFormat.M4A, AudioFormat.MP3))
M4B = Quality(AudioFormat.M4B)
MP3 = Quality(AudioFormat.MP3, bitrate_kbps=64)


def test_better_means_unabridged_then_format_then_bitrate() -> None:
    strict = ScoringRules(formats=RULES.formats, min_bitrate_kbps=96)

    assert is_better(M4B, MP3, RULES)
    assert not is_better(MP3, M4B, RULES)
    assert not is_better(M4B, M4B, RULES)  # strictly better only
    assert is_better(
        Quality(AudioFormat.MP3, abridged=False), Quality(AudioFormat.M4B, True), RULES
    )
    assert is_better(Quality(AudioFormat.MP3, bitrate_kbps=128), MP3, strict)
    assert not is_better(Quality(None), MP3, RULES)  # unknown format: cannot tell
    # A format the profile does not list counts as worst.
    assert is_better(MP3, Quality(AudioFormat.FLAC), RULES)


def test_meeting_the_profile() -> None:
    assert meets_profile(M4B, RULES)
    assert not meets_profile(MP3, RULES)
    assert not meets_profile(Quality(AudioFormat.M4B, abridged=True), RULES)
    assert not meets_profile(Quality(None), RULES)
    assert not meets_profile(
        Quality(AudioFormat.M4B, bitrate_kbps=32), ScoringRules(min_bitrate_kbps=64)
    )


async def _owned(
    session: AsyncSession,
    audio_format: AudioFormat = AudioFormat.MP3,
    *,
    managed: bool = False,
    wish_profile: QualityProfile | None = None,
) -> tuple[Book, LibraryItem]:
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    item = LibraryItem(
        path="Robert Jordan/Das Rad der Zeit/02 - Die Jagd beginnt",
        book_id=book.id,
        edition_id=edition.id,
        audio_format=audio_format,
        size_bytes=432_000_000,
        duration_seconds=54_000,  # 64 kbit/s
        managed=managed,
    )
    if wish_profile is not None:
        wish = Wish(
            book_id=book.id,
            language=book.language,
            quality_profile_id=wish_profile.id,
            status=WishStatus.FULFILLED,
        )
        session.add(wish)
        await session.flush()
        job = ImportJob(wish_id=wish.id, book_id=book.id, source_path="/downloads/x")
        session.add(job)
        await session.flush()
        item.import_job_id = job.id
    session.add(item)
    await session.flush()
    return book, item


async def _profile(session: AsyncSession, name: str, **values: object) -> QualityProfile:
    profile = QualityProfile(name=name, **values)
    session.add(profile)
    await session.flush()
    return profile


async def test_upgrade_wish_for_a_book_below_its_profile(session: AsyncSession) -> None:
    book, item = await _owned(session)

    wish = await wish_upgrade(session, book, requested_by="alex")
    await session.commit()

    assert wish.replaces_item_id == item.id
    assert wish.status is WishStatus.PENDING
    event = await session.scalar(select(HistoryEvent).where(HistoryEvent.wish_id == wish.id))
    assert event is not None
    assert (
        event.message == "Besseres Release gewünscht: Die Jagd beginnt (vorhanden: MP3, 64 kbit/s)"
    )
    assert event.actor == "user:alex"
    # One open wish per book.
    with pytest.raises(AlreadyWishedError):
        await wish_upgrade(session, book)


async def test_no_upgrade_for_what_meets_the_profile_or_is_not_owned(
    session: AsyncSession,
) -> None:
    book, item = await _owned(session, AudioFormat.M4B)
    with pytest.raises(UpgradeNotNeededError) as caught:
        await wish_upgrade(session, book)
    assert caught.value.library_item_id == item.id
    assert "erfüllt das Profil" in str(caught.value)

    item.is_missing = True
    with pytest.raises(NotOwnedError):
        await wish_upgrade(session, book)


async def test_upgrade_uses_the_profile_the_book_was_imported_with(
    session: AsyncSession,
) -> None:
    default = await session.scalar(select(QualityProfile).where(QualityProfile.is_default))
    assert default is not None
    mp3_is_fine = await _profile(session, "MP3 reicht", formats=["mp3", "m4b"])
    book, _ = await _owned(session, wish_profile=mp3_is_fine)

    # MP3 is the best format of that profile: nothing to upgrade.
    with pytest.raises(UpgradeNotNeededError):
        await wish_upgrade(session, book)
    assert await upgradable_books(session) == set()

    # A person may pick another profile.
    wish = await wish_upgrade(session, book, profile_id=default.id)
    assert wish.quality_profile_id == default.id


async def test_upgradable_books(session: AsyncSession) -> None:
    book, item = await _owned(session)

    assert await upgradable_books(session) == {book.id}
    assert await upgradable_books(session, [book.id + 1]) == set()

    item.audio_format = AudioFormat.M4B
    assert await upgradable_books(session, [book.id]) == set()


async def test_after_an_import_only_profiles_that_allow_upgrades_wish_one(
    session: AsyncSession,
) -> None:
    no = await _profile(session, "Ohne Upgrades")
    book, item = await _owned(session, managed=True, wish_profile=no)
    wish = await session.get(Wish, 1)

    assert await upgrade_after_import(session, item, wish, now=NOW) is None

    no.allow_upgrades = True
    upgrade = await upgrade_after_import(session, item, wish, now=NOW)
    assert upgrade is not None
    assert (upgrade.replaces_item_id, upgrade.quality_profile_id) == (item.id, no.id)
    assert upgrade.requested_by is None
    # The search just ran: the next one comes with the weekly upgrade search.
    assert upgrade.last_searched_at == NOW
    event = await session.scalar(select(HistoryEvent).where(HistoryEvent.wish_id == upgrade.id))
    assert event is not None and event.actor == "system"
    assert book.id == upgrade.book_id


async def test_the_existing_library_is_never_upgraded_on_its_own(session: AsyncSession) -> None:
    profile = await _profile(session, "Upgrades", allow_upgrades=True)
    _, item = await _owned(session, managed=False, wish_profile=profile)

    assert await upgrade_after_import(session, item, await session.get(Wish, 1), now=NOW) is None


async def test_done_before_search(session: AsyncSession) -> None:
    book, item = await _owned(session)
    upgrade = await wish_upgrade(session, book)
    assert await done_before_search(session, upgrade) is None

    item.audio_format = AudioFormat.M4B  # replaced by hand in the meantime
    assert await done_before_search(session, upgrade) == (
        "Das Vorhandene erfüllt das Profil jetzt (M4B, 64 kbit/s)"
    )

    item.is_missing = True  # gone: an ordinary wish now
    assert await done_before_search(session, upgrade) is None
    assert upgrade.replaces_item_id is None


async def test_an_ordinary_wish_for_an_owned_book_is_done(session: AsyncSession) -> None:
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    wish = await wish_book(session, book)
    session.add(LibraryItem(path="Robert Jordan/Die Jagd beginnt", book_id=book.id))
    await session.flush()

    assert await done_before_search(session, wish) == (
        "Schon in der Bibliothek: Robert Jordan/Die Jagd beginnt"
    )


async def test_the_search_of_an_upgrade_rejects_what_is_not_better(
    session: AsyncSession, tmp_path: Path
) -> None:
    book, _ = await _owned(session)
    upgrade = await wish_upgrade(session, book)
    await session.commit()
    better = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]")
    same = mam_hit("Die Jagd beginnt by Robert Jordan [GER / MP3]", filetypes=("mp3",))
    wish = await load_wish(session, upgrade.id)
    assert wish is not None

    releases = await search_wish(
        session,
        wish,
        FakeIndexer({"Die Jagd beginnt Robert Jordan": [same, better]}),
        cipher=SecretCipher.load_or_create(tmp_path / "secret.key"),
        settings=SearchSettings(),
        budget=SearchBudget(),
    )

    by_title = {release.title: release for release in releases}
    assert by_title[same.title].rejections == ["Nicht besser als das Vorhandene (MP3, 64 kbit/s)"]
    assert by_title[better.title].rejections == []
    assert best_release(releases) is by_title[better.title]


# --- cutoff: from where on a book is good enough -----------------------------------------


def test_cutoff_format_makes_everything_above_it_good_enough() -> None:
    until_m4a = ScoringRules(formats=RULES.formats, upgrade_until_format=AudioFormat.M4A)
    m4a = Quality(AudioFormat.M4A)

    assert meets_profile(m4a, until_m4a)
    assert meets_profile(M4B, until_m4a)
    assert not meets_profile(MP3, until_m4a)
    assert not meets_profile(m4a, RULES)  # without a cutoff only the first format is
    # Good enough is good enough: M4B is no gain over M4A then.
    assert not is_better(M4B, m4a, until_m4a)
    assert is_better(m4a, MP3, until_m4a)
    assert cutoff_of(until_m4a) == Cutoff(AudioFormat.M4A, None, unabridged=True)


def test_a_cutoff_format_that_left_the_list_does_not_count() -> None:
    rules = ScoringRules(
        formats=(AudioFormat.M4B, AudioFormat.MP3), upgrade_until_format=AudioFormat.M4A
    )

    assert not meets_profile(MP3, rules)
    assert meets_profile(M4B, rules)


def test_cutoff_bitrate_replaces_what_sounds_bad() -> None:
    rules = ScoringRules(formats=RULES.formats, upgrade_until_bitrate_kbps=96)
    low = Quality(AudioFormat.M4B, bitrate_kbps=48)

    assert not meets_profile(low, rules)
    assert reasons_below(low, rules) == (Reason.BITRATE,)
    assert meets_profile(Quality(AudioFormat.M4B, bitrate_kbps=96), rules)
    assert meets_profile(Quality(AudioFormat.M4B), rules)  # unknown is no defect
    assert is_better(Quality(AudioFormat.M4B, bitrate_kbps=128), low, rules)
    # Still below the limit, or nobody knows: no gain worth a download.
    assert not is_better(Quality(AudioFormat.M4B, bitrate_kbps=64), low, rules)
    assert not is_better(Quality(AudioFormat.M4B), low, rules)
    # The cutoff wins over the minimum of the profile.
    wanted = cutoff_of(ScoringRules(min_bitrate_kbps=32, upgrade_until_bitrate_kbps=64))
    assert wanted == Cutoff(AudioFormat.M4B, 64, unabridged=True)


def test_a_release_that_sounds_worse_never_replaces_a_better_sounding_book() -> None:
    rules = ScoringRules(formats=RULES.formats, upgrade_until_bitrate_kbps=64)
    good_mp3 = Quality(AudioFormat.MP3, bitrate_kbps=128)

    assert not is_better(Quality(AudioFormat.M4B, bitrate_kbps=32), good_mp3, rules)
    assert is_better(Quality(AudioFormat.M4B, bitrate_kbps=64), good_mp3, rules)
    assert is_better(Quality(AudioFormat.M4B), good_mp3, rules)


def test_reasons_come_most_important_first() -> None:
    rules = ScoringRules(formats=RULES.formats, upgrade_until_bitrate_kbps=96)

    assert reasons_below(Quality(AudioFormat.MP3, True, 64), rules) == (
        Reason.ABRIDGED,
        Reason.FORMAT,
        Reason.BITRATE,
    )
    assert reasons_below(Quality(AudioFormat.M4B, False, 128), rules) == ()
    assert reasons_below(Quality(None), rules) == (Reason.FORMAT,)


def test_estimated_bitrate() -> None:
    assert estimated_bitrate(432_000_000, 900) == 64
    assert estimated_bitrate(None, 900) is None
    assert estimated_bitrate(432_000_000, None) is None
    assert estimated_bitrate(432_000_000, 0) is None


async def _search(
    session: AsyncSession, tmp_path: Path, wish_id: int, hits: list[object], **options: object
) -> dict[str, Release]:
    wish = await load_wish(session, wish_id)
    assert wish is not None
    releases = await search_wish(
        session,
        wish,
        FakeIndexer({"Die Jagd beginnt Robert Jordan": hits}),  # type: ignore[dict-item]
        cipher=SecretCipher.load_or_create(tmp_path / "secret.key"),
        settings=SearchSettings(),
        budget=SearchBudget(),
        **options,  # type: ignore[arg-type]
    )
    return {release.title: release for release in releases}


async def test_the_bitrate_of_a_release_is_estimated_from_size_and_runtime(
    session: AsyncSession, tmp_path: Path
) -> None:
    profile = await _profile(session, "Klang", upgrade_until_bitrate_kbps=96)
    book, _ = await _owned(session, AudioFormat.M4B, wish_profile=profile)
    assert await upgradable_books(session) == {book.id}  # M4B, but 64 kbit/s
    upgrade = await wish_upgrade(session, book)
    await session.commit()
    # 900 minutes: 432 MB are 64 kbit/s, 864 MB are 128 kbit/s.
    same = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", size_bytes=432_000_000)
    better = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B / neu]", size_bytes=864_000_000)

    found = await _search(session, tmp_path, upgrade.id, [same, better])

    assert found[same.title].rejections == ["Nicht besser als das Vorhandene (M4B, 64 kbit/s)"]
    assert found[better.title].rejections == []
    # The estimate decides, it is not shown as if the release named it.
    assert found[better.title].bitrate_kbps is None


async def test_an_upgrade_never_takes_a_release_downloaded_for_the_book_before(
    session: AsyncSession, tmp_path: Path
) -> None:
    book, _ = await _owned(session)
    better = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]")
    first = Wish(book_id=book.id, language=book.language, status=WishStatus.FULFILLED)
    session.add(first)
    await session.flush()
    release = Release(
        wish_id=first.id,
        indexer_id=better.indexer_id,
        indexer_name=better.indexer_name,
        guid=better.guid,
        title=better.title,
    )
    session.add(release)
    await session.flush()
    session.add(Download(release_id=release.id, wish_id=first.id, name=better.title))
    upgrade = await wish_upgrade(session, book)
    await session.commit()

    assert await downloaded_before(session, book.id) == {(better.indexer_id, better.guid)}
    found = await _search(session, tmp_path, upgrade.id, [better])

    assert found[better.title].wish_id == upgrade.id
    assert found[better.title].rejections == ["Für dieses Buch schon einmal geladen"]


async def test_upgrades_audioarr_asks_for_only_take_what_costs_no_ratio(
    session: AsyncSession, tmp_path: Path
) -> None:
    book, _ = await _owned(session)
    costs = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]")
    free = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B / FL]", freeleech=True)
    own = await wish_upgrade(session, book)  # no requested_by: AudioARR itself
    await session.commit()

    found = await _search(session, tmp_path, own.id, [costs, free], free_upgrades=True)

    assert found[costs.title].rejections == ["Kein Freeleech"]
    assert found[free.title].rejections == []

    # A person's upgrade is not limited, and neither is anything while the switch is off.
    own.requested_by = "alex"
    await session.commit()
    found = await _search(session, tmp_path, own.id, [costs, free], free_upgrades=True)
    assert found[costs.title].rejections == []


async def test_an_abridged_book_is_replaced_by_its_unabridged_edition(
    session: AsyncSession,
) -> None:
    short = await add_edition(session, RAD_2_ABRIDGED)
    full = await add_edition(session, RAD_2)
    assert short.book_id == full.book_id
    book = await session.get(Book, short.book_id)
    assert book is not None
    item = LibraryItem(
        path="Robert Jordan/Die Jagd beginnt (gekürzt)",
        book_id=book.id,
        edition_id=short.id,
        audio_format=AudioFormat.M4B,
    )
    session.add(item)
    await session.flush()

    wish = await wish_upgrade(session, book)

    # Pinned: the import links the new folder to this edition, the book counts as unabridged.
    assert wish.edition_id == full.id
    [entry] = await below_cutoff(session)
    assert (entry.reasons, entry.obstacle) == ((Reason.ABRIDGED,), None)
    assert entry.wish is not None and entry.wish.id == wish.id


# --- the whole library: what is below the cutoff -----------------------------------------


async def _item(
    session: AsyncSession,
    metadata: EditionMetadata,
    path: str,
    audio_format: AudioFormat | None,
    **values: Any,
) -> LibraryItem:
    found = await add_edition(session, metadata)
    item = LibraryItem(
        path=path,
        book_id=found.book_id,
        edition_id=found.id,
        audio_format=audio_format,
        **values,
    )
    session.add(item)
    await session.flush()
    return item


async def test_below_cutoff_lists_one_folder_per_book_with_its_reasons(
    session: AsyncSession,
) -> None:
    mp3 = await _item(session, RAD_1, "Robert Jordan/01 - Drohende Schatten", AudioFormat.MP3)
    await _item(session, RAD_2, "Robert Jordan/02 - Die Jagd beginnt", AudioFormat.M4B)
    # A second folder of the first book does not count twice.
    await _item(session, RAD_1, "Robert Jordan/01 - Drohende Schatten (alt)", AudioFormat.MP3)

    [entry] = await below_cutoff(session)

    assert entry.item.id == mp3.id
    assert (entry.reasons, entry.obstacle, entry.wish) == ((Reason.FORMAT,), None, None)
    assert entry.quality.describe() == "MP3"
    assert entry.target == Cutoff(AudioFormat.M4B, None, unabridged=True)
    assert await below_cutoff(session, [entry.book_id + 100]) == []


async def test_a_book_that_lies_there_twice_is_fine_once_one_folder_is_good(
    session: AsyncSession,
) -> None:
    await _item(session, RAD_1, "Robert Jordan/01 - Drohende Schatten (MP3)", AudioFormat.MP3)
    await _item(session, RAD_1, "Robert Jordan/01 - Drohende Schatten", AudioFormat.M4B)

    assert await below_cutoff(session) == []


async def test_the_automatic_leaves_alone_what_it_cannot_judge(session: AsyncSession) -> None:
    unknown = await _item(session, RAD_1, "Robert Jordan/01 - Drohende Schatten", None)
    flac = await _item(session, RAD_2, "Robert Jordan/02 - Die Jagd beginnt", AudioFormat.FLAC)
    # Abridged, and the catalog knows no unabridged edition: nothing to replace it with.
    short = await _item(
        session,
        edition("B0KURZ0001", "Kurz und gut", abridged=True),
        "Robert Jordan/Kurz und gut",
        AudioFormat.M4B,
    )
    # Abridged reading, the unabridged edition is an audio drama: another thing.
    reading = await _item(
        session,
        edition("B0LESUNG01", "Die Lesung", abridged=True),
        "Robert Jordan/Die Lesung",
        AudioFormat.M4B,
    )
    drama = await add_edition(
        session, edition("B0SPIEL001", "Die Lesung", kind=EditionKind.AUDIO_DRAMA)
    )
    assert drama.book_id == reading.book_id

    found = {entry.item.id: entry for entry in await below_cutoff(session)}

    assert found[unknown.id].obstacle is Obstacle.FORMAT_UNKNOWN
    assert found[flac.id].obstacle is Obstacle.FORMAT_UNKNOWN
    assert found[short.id].obstacle is Obstacle.NO_UNABRIDGED
    assert found[reading.id].obstacle is Obstacle.NO_UNABRIDGED
    assert due_for_check(list(found.values()), now=NOW, recheck=timedelta(days=30)) == []


async def test_due_for_check_takes_the_unseen_first_then_the_longest_ago(
    session: AsyncSession,
) -> None:
    first = await _item(session, RAD_1, "Robert Jordan/01 - Drohende Schatten", AudioFormat.MP3)
    second = await _item(session, RAD_2, "Robert Jordan/02 - Die Jagd beginnt", AudioFormat.MP3)
    third = await _item(
        session, edition("B0RAD00003", "Die Hoffnung"), "Robert Jordan/03", AudioFormat.MP3
    )
    fourth = await _item(
        session, edition("B0RAD00004", "Der Schatten"), "Robert Jordan/04", AudioFormat.MP3
    )
    fifth = await _item(
        session, edition("B0RAD00005", "Das Feuer"), "Robert Jordan/05", AudioFormat.MP3
    )
    (await upgrade_check(session, first.id)).checked_at = NOW - timedelta(days=40)
    (await upgrade_check(session, second.id)).checked_at = NOW - timedelta(days=3)
    (await upgrade_check(session, fourth.id)).skip = True
    book = await session.get(Book, fifth.book_id)
    assert book is not None
    await wish_upgrade(session, book)  # a person already asked

    due = due_for_check(await below_cutoff(session), now=NOW, recheck=timedelta(days=30))

    assert [entry.item.id for entry in due] == [third.id, first.id]


async def test_probe_says_whether_a_better_release_exists_without_a_wish(
    session: AsyncSession,
) -> None:
    book, item = await _owned(session)
    await session.commit()
    loaded = await load_book(session, book.id)
    assert loaded is not None
    item.edition = await session.get(Edition, item.edition_id)
    same = mam_hit("Die Jagd beginnt by Robert Jordan [GER / MP3]", filetypes=("mp3",))
    better = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]")
    other = mam_hit("Etwas ganz anderes by Robert Jordan [GER / M4B]")
    indexer = FakeIndexer({"Die Jagd beginnt Robert Jordan": [same, better, other]})
    budget = SearchBudget()

    async def probe(*, free_only: bool = False) -> tuple[int, int]:
        found = await probe_upgrade(
            session,
            loaded,
            item,
            indexer,
            profile=None,
            settings=SearchSettings(),
            budget=budget,
            free_only=free_only,
        )
        return found.hits, found.better

    assert await probe() == (2, 1)
    # Only what costs no ratio: the better one is not freeleech.
    assert await probe(free_only=True) == (2, 0)
    # Nothing is stored, and every look counts against the search limit.
    assert list(await session.scalars(select(Release))) == []
    assert list(await session.scalars(select(Wish))) == []
    assert budget.remaining(30) == 28
