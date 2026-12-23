"""Books in Audiobookshelf carry the people who requested them: "Angefragt von anna"
(core/library/request_tags.py, jobs/request_tags.py)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition, add_series
from audioarr.core.crypto import SecretCipher
from audioarr.core.library.request_tags import (
    merged_tags,
    requested_books,
    requesters_by_item,
    tag_text,
    wanted_tags,
)
from audioarr.core.library.unlocks import UnlockReason, unlock, unlock_for
from audioarr.core.settings import SettingsStore
from audioarr.core.settings.schema import AudiobookshelfSettings
from audioarr.core.types import Language
from audioarr.core.upgrades import wish_upgrade
from audioarr.core.wishes import wish_book, wish_series
from audioarr.db.models import (
    AudioFormat,
    Book,
    BookUnlock,
    EbookFollower,
    EbookRequest,
    EbookStatus,
    Edition,
    ImportJob,
    Job,
    LibraryItem,
    User,
    Wish,
    WishFollower,
    WishStatus,
)
from audioarr.integrations.library.base import normalize_rel_path
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.kinds import queue_request_tags
from audioarr.jobs.registry import JobContext
from audioarr.jobs.request_tags import LIBRARY_TAG_REQUESTERS, RequesterTags

from ..fakes import EYE, RAD_1, RAD_2, RAD_3, FakeAdapters, rad_der_zeit_series

TEMPLATE = "Angefragt von {name}"


def anyone(user: User) -> bool:
    """``lock`` as while each person sees only their own books, and everyone may request."""
    return True


type Sessions = async_sessionmaker[AsyncSession]


async def _book(session: AsyncSession, asin: str) -> Book:
    edition = await session.scalar(select(Edition).where(Edition.asin == asin))
    assert edition is not None
    book = await session.get(Book, edition.book_id)
    assert book is not None
    return book


async def _users(session: AsyncSession, *logins: str) -> dict[str, User]:
    users = {login: User(login=login) for login in logins}
    session.add_all(users.values())
    await session.flush()
    return users


def _item(book: Book, abs_item_id: str | None, *, missing: bool = False) -> LibraryItem:
    return LibraryItem(
        book_id=book.id,
        path=f"Robert Jordan/{book.title}/{abs_item_id}",
        abs_item_id=abs_item_id,
        is_missing=missing,
    )


async def _fulfilled(session: AsyncSession, book: Book, login: str | None) -> Wish:
    wish = await wish_book(session, book, requested_by=login)
    wish.status = WishStatus.FULFILLED
    await session.flush()
    return wish


# --- the rules ------------------------------------------------------------------------------


def test_the_tag_names_the_login() -> None:
    assert tag_text(TEMPLATE, "anna") == "Angefragt von anna"
    assert tag_text("{name} wollte es ", "ben") == "ben wollte es"


def test_missing_tags_are_appended_and_the_others_kept_as_they_are() -> None:
    assert merged_tags(["Fantasy", " eigene "], {"Angefragt von anna"}) == [
        "Fantasy",
        " eigene ",
        "Angefragt von anna",
    ]
    assert merged_tags(["Angefragt von anna"], {"Angefragt von anna"}) is None
    assert merged_tags([], {"b", "a", ""}) == ["a", "b"]


def test_the_template_needs_the_name() -> None:
    with pytest.raises(ValueError, match="name"):
        AudiobookshelfSettings(requester_tag="Angefragt")
    assert AudiobookshelfSettings(requester_tag="  Von {name} ").requester_tag == "Von {name}"
    assert AudiobookshelfSettings().tag_requesters is True


async def test_a_book_is_tagged_once_it_arrived_for_the_person(session: AsyncSession) -> None:
    await _users(session, "anna", "ben")
    for metadata in (RAD_1, RAD_2, RAD_3):
        await add_edition(session, metadata)
    rad_1, rad_2, rad_3 = [await _book(session, m.provider_id) for m in (RAD_1, RAD_2, RAD_3)]
    await _fulfilled(session, rad_1, "anna")
    # In the library, but the wish does not know yet: the next reading settles it.
    await wish_book(session, rad_2, requested_by="ben")
    await wish_book(session, rad_3, requested_by="anna")  # still searching
    session.add_all([_item(rad_1, "abs-1"), _item(rad_2, "abs-2")])
    await session.flush()

    assert await requesters_by_item(session) == {"abs-1": {"anna"}}
    assert await wanted_tags(session, TEMPLATE) == {"abs-1": {"Angefragt von anna"}}
    assert await wanted_tags(session, TEMPLATE, [rad_2.id, rad_3.id]) == {}
    assert await wanted_tags(session, TEMPLATE, [rad_1.id]) == {"abs-1": {"Angefragt von anna"}}


async def test_followers_count_and_wishes_without_a_person_do_not(session: AsyncSession) -> None:
    users = await _users(session, "anna", "ben", "carl")
    await add_edition(session, RAD_1)
    await add_edition(session, EYE)
    rad_1 = await _book(session, RAD_1.provider_id)
    eye = await _book(session, EYE.provider_id)
    wish = await _fulfilled(session, rad_1, "anna")
    session.add(WishFollower(wish_id=wish.id, user_id=users["ben"].id))
    # Carl followed and switched it off again.
    session.add(WishFollower(wish_id=wish.id, user_id=users["carl"].id, notify=False))
    # The API key ("api") and AudioARR itself (None) are nobody to name, their followers are.
    by_key = await _fulfilled(session, eye, "api")
    session.add_all([_item(rad_1, "abs-1"), _item(eye, "abs-eye")])
    await session.flush()

    assert await wanted_tags(session, TEMPLATE) == {
        "abs-1": {"Angefragt von anna", "Angefragt von ben"}
    }
    by_key.requested_by = None
    session.add(WishFollower(wish_id=by_key.id, user_id=users["carl"].id))
    await session.flush()
    assert (await wanted_tags(session, TEMPLATE))["abs-eye"] == {"Angefragt von carl"}


async def test_while_each_person_sees_only_their_books_a_follower_needs_the_right_to_request(
    session: AsyncSession,
) -> None:
    """Following needs no right to request, and the tag would show the follower the book."""
    users = await _users(session, "anna", "ben")
    await add_edition(session, RAD_1)
    rad_1 = await _book(session, RAD_1.provider_id)
    wish = await _fulfilled(session, rad_1, "anna")
    session.add(WishFollower(wish_id=wish.id, user_id=users["ben"].id))
    session.add(_item(rad_1, "abs-1"))
    await session.flush()

    def only_anna(user: User) -> bool:
        return user.login == "anna"

    both = {"abs-1": {"Angefragt von anna", "Angefragt von ben"}}
    assert await wanted_tags(session, TEMPLATE) == both
    assert await wanted_tags(session, TEMPLATE, lock=anyone) == both
    assert await wanted_tags(session, TEMPLATE, lock=only_anna) == {"abs-1": {"Angefragt von anna"}}
    assert await requested_books(session, "ben", [rad_1.id], lock=only_anna) == set()
    assert await requested_books(session, "ben", [rad_1.id], lock=anyone) == {rad_1.id}


async def test_every_present_item_is_tagged_and_missing_or_unknown_ones_not(
    session: AsyncSession,
) -> None:
    await _users(session, "anna")
    await add_edition(session, RAD_1)
    rad_1 = await _book(session, RAD_1.provider_id)
    await _fulfilled(session, rad_1, "anna")
    session.add_all(
        [
            _item(rad_1, "abs-new"),
            _item(rad_1, "abs-second"),
            _item(rad_1, "abs-gone", missing=True),
            _item(rad_1, None),
        ]
    )
    await session.flush()

    assert set(await wanted_tags(session, TEMPLATE)) == {"abs-new", "abs-second"}


async def test_an_upgrade_tags_nothing_of_its_own(session: AsyncSession) -> None:
    users = await _users(session, "anna", "alex", "ben")
    await add_edition(session, RAD_1)
    rad_1 = await _book(session, RAD_1.provider_id)
    await _fulfilled(session, rad_1, "anna")
    old = _item(rad_1, "abs-old")
    old.audio_format = AudioFormat.MP3
    session.add(old)
    await session.flush()
    # Alex looks for a better release, Ben reported a problem with the book.
    upgrade = await wish_upgrade(session, rad_1, requested_by="alex", item=old)
    session.add(WishFollower(wish_id=upgrade.id, user_id=users["ben"].id))
    await session.flush()
    assert await wanted_tags(session, TEMPLATE) == {"abs-old": {"Angefragt von anna"}}

    # The better release landed in another folder: the import forgets the old item.
    job = ImportJob(wish_id=upgrade.id, book_id=rad_1.id, source_path="/downloads/better")
    session.add(job)
    await session.flush()
    new = _item(rad_1, "abs-new")
    new.import_job_id = job.id
    upgrade.replaces_item = None
    upgrade.status = WishStatus.FULFILLED
    await session.delete(old)
    session.add(new)
    await session.flush()

    assert await wanted_tags(session, TEMPLATE) == {"abs-new": {"Angefragt von anna"}}


async def test_an_import_corrected_to_another_book_tags_who_asked(
    session: AsyncSession,
) -> None:
    await _users(session, "anna")
    for metadata in (RAD_1, RAD_2, RAD_3):
        await add_edition(session, metadata)
    rad_1, rad_2, rad_3 = [await _book(session, m.provider_id) for m in (RAD_1, RAD_2, RAD_3)]
    # Anna asked for volume 2; the files were volume 3, which the import was corrected to.
    wish = await _fulfilled(session, rad_2, "anna")
    job = ImportJob(wish_id=wish.id, book_id=rad_3.id, source_path="/downloads/rad")
    session.add(job)
    await session.flush()
    item = _item(rad_3, "abs-3")
    item.import_job_id = job.id
    session.add(item)
    await session.flush()

    assert await wanted_tags(session, TEMPLATE) == {"abs-3": {"Angefragt von anna"}}
    assert await wanted_tags(session, TEMPLATE, [rad_3.id]) == {"abs-3": {"Angefragt von anna"}}

    # Linked to yet another book by hand: no longer what the import brought.
    item.book_id = rad_1.id
    await session.flush()
    assert await wanted_tags(session, TEMPLATE) == {}


async def test_a_series_request_tags_the_volumes_it_brought_and_unlocks_the_others(
    session: AsyncSession,
) -> None:
    users = await _users(session, "anna", "ben", "carl")
    series = await add_series(session, rad_der_zeit_series(RAD_1, RAD_2, RAD_3))
    rad_1, rad_2, rad_3 = [await _book(session, m.provider_id) for m in (RAD_1, RAD_2, RAD_3)]
    session.add(_item(rad_1, "abs-1"))  # there before the request
    carls = await wish_book(session, rad_3, requested_by="carl")  # wished by Carl before
    await session.flush()
    result = await wish_series(session, series, requested_by="anna")
    assert [child.book_id for child in result.created] == [rad_2.id]
    # The volumes she got no wish for are unlocked for her.
    assert result.unlocked == [rad_1.id, rad_3.id]
    # Ben follows the series, maybe for one volume only: nothing says which.
    session.add(WishFollower(wish_id=result.wish.id, user_id=users["ben"].id))
    # Volume 2 arrived since.
    result.created[0].status = WishStatus.FULFILLED
    session.add(_item(rad_2, "abs-2"))
    await session.flush()

    anna = {"Angefragt von anna"}
    # The tag says who asked; the volume that was there counts while each person sees only
    # their own books.
    assert await wanted_tags(session, TEMPLATE) == {"abs-2": anna}
    assert await wanted_tags(session, TEMPLATE, lock=anyone) == {"abs-1": anna, "abs-2": anna}

    # Carl's volume arrives: it is hers too.
    carls.status = WishStatus.FULFILLED
    session.add(_item(rad_3, "abs-3"))
    await session.flush()
    assert await wanted_tags(session, TEMPLATE, lock=anyone) == {
        "abs-1": anna,
        "abs-2": anna,
        "abs-3": anna | {"Angefragt von carl"},
    }

    # Cancelling the series afterwards takes nothing back.
    result.wish.status = WishStatus.CANCELLED
    await session.flush()
    assert set(await wanted_tags(session, TEMPLATE, lock=anyone)) == {"abs-1", "abs-2", "abs-3"}


async def test_an_unlocked_book_is_tagged_without_a_wish(session: AsyncSession) -> None:
    users = await _users(session, "anna", "ben", "carl")
    await add_edition(session, RAD_1)
    await add_edition(session, EYE)
    rad_1 = await _book(session, RAD_1.provider_id)
    eye = await _book(session, EYE.provider_id)
    await _fulfilled(session, rad_1, "carl")
    session.add_all(
        [_item(rad_1, "abs-1"), _item(eye, "abs-eye"), _item(eye, "abs-gone", missing=True)]
    )
    await session.flush()

    anna = users["anna"].id
    assert await unlock(session, anna, [eye.id, rad_1.id], UnlockReason.BUTTON) == [
        rad_1.id,
        eye.id,
    ]
    # Recorded once, with the first reason.
    assert await unlock(session, anna, [rad_1.id], UnlockReason.SERIES) == []
    assert await unlock_for(session, "ben", [eye.id], UnlockReason.WATCHLIST) == [eye.id]
    # The API key and AudioARR itself are nobody.
    assert await unlock_for(session, "api", [eye.id], UnlockReason.LIST) == []
    assert await unlock_for(session, None, [eye.id], UnlockReason.LIST) == []

    # Only while each person sees only their own books.
    assert await wanted_tags(session, TEMPLATE) == {"abs-1": {"Angefragt von carl"}}
    assert await wanted_tags(session, TEMPLATE, lock=anyone) == {
        "abs-1": {"Angefragt von anna", "Angefragt von carl"},
        "abs-eye": {"Angefragt von anna", "Angefragt von ben"},
    }
    assert await wanted_tags(session, TEMPLATE, [eye.id], lock=anyone) == {
        "abs-eye": {"Angefragt von anna", "Angefragt von ben"}
    }
    rows = await session.scalars(select(BookUnlock).where(BookUnlock.user_id == anna))
    assert {row.book_id: row.reason for row in rows} == {rad_1.id: "button", eye.id: "button"}

    assert await requested_books(session, "anna", [rad_1.id, eye.id], lock=anyone) == {
        rad_1.id,
        eye.id,
    }
    assert await requested_books(session, "ben", [rad_1.id, eye.id], lock=anyone) == {eye.id}
    assert await requested_books(session, "carl", [rad_1.id, eye.id], lock=anyone) == {rad_1.id}
    assert await requested_books(session, "dora", [rad_1.id, eye.id], lock=anyone) == set()
    assert await requested_books(session, "anna", [], lock=anyone) == set()


# --- the job --------------------------------------------------------------------------------


class Setup:
    def __init__(self, sessions: Sessions, store: SettingsStore, adapters: FakeAdapters) -> None:
        self.sessions = sessions
        self.store = store
        self.adapters = adapters
        self.registry = JobRegistry()
        self.queue = JobQueue(sessions, self.registry)
        self.job = RequesterTags(
            session_factory=sessions,
            settings_store=store,
            adapters=cast(Adapters, adapters),
            queue=self.queue,
        )
        self.job.register(self.registry)

    async def run(self, payload: dict[str, Any] | None = None, attempt: int = 1) -> dict[str, Any]:
        context = JobContext(
            job_id=1,
            kind=LIBRARY_TAG_REQUESTERS,
            payload=payload or {},
            attempt=attempt,
            max_attempts=3,
        )
        result = await self.job.run(context)
        assert isinstance(result, dict)
        return result


@pytest.fixture
async def setup(session_factory: Sessions, tmp_path: Path) -> Setup:
    store = SettingsStore(session_factory, SecretCipher.load_or_create(tmp_path / "secret.key"))
    await store.load()
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "abs-token", "library_id": "lib-books"},
    )
    return Setup(session_factory, store, FakeAdapters())


async def _anna_has_rad_1(setup: Setup, abs_item_id: str) -> int:
    async with setup.sessions() as session:
        await _users(session, "anna")
        await add_edition(session, RAD_1)
        rad_1 = await _book(session, RAD_1.provider_id)
        await _fulfilled(session, rad_1, "anna")
        session.add(_item(rad_1, abs_item_id))
        await session.commit()
        return rad_1.id


async def test_the_job_runs_at_start_and_every_half_hour(setup: Setup) -> None:
    [recurring] = [r for r in setup.registry.recurring if r.kind == LIBRARY_TAG_REQUESTERS]
    assert recurring.run_at_start is True
    assert recurring.interval.total_seconds() == 30 * 60


async def test_the_job_adds_the_tag_and_keeps_the_others(setup: Setup) -> None:
    shown = setup.adapters.fake_library.show("x/rad-1", title="Drohende Schatten", tags=["Epic"])
    await _anna_has_rad_1(setup, shown.id)

    assert await setup.run() == {"items": 1, "tagged": 1, "tags_added": 1}
    assert setup.adapters.fake_library.tag_writes == [(shown.id, ["Epic", "Angefragt von anna"])]

    # Nothing to do the second time.
    assert await setup.run() == {"items": 1, "tagged": 0, "tags_added": 0}
    assert len(setup.adapters.fake_library.tag_writes) == 1


async def test_the_job_follows_the_settings(setup: Setup) -> None:
    shown = setup.adapters.fake_library.show("x/rad-1", title="Drohende Schatten")
    await _anna_has_rad_1(setup, shown.id)

    await setup.store.update("audiobookshelf", {"requester_tag": "Für {name}"})
    await setup.run()
    assert setup.adapters.fake_library.tag_writes == [(shown.id, ["Für anna"])]

    await setup.store.update("audiobookshelf", {"tag_requesters": False})
    assert await setup.run() == {"skipped": "ausgeschaltet"}


async def test_the_job_only_looks_at_the_books_it_was_given(setup: Setup) -> None:
    shown = setup.adapters.fake_library.show("x/rad-1", title="Drohende Schatten")
    book_id = await _anna_has_rad_1(setup, shown.id)

    assert await setup.run({"book_ids": [book_id + 1]}) == {
        "items": 0,
        "tagged": 0,
        "tags_added": 0,
    }
    assert (await setup.run({"book_ids": [book_id]}))["tagged"] == 1


async def test_a_tag_added_while_the_job_runs_is_kept(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = setup.adapters.fake_library
    shown = fake.show("x/rad-1", title="Drohende Schatten", tags=["Epic"])
    await _anna_has_rad_1(setup, shown.id)
    read = fake.item_tags

    async def item_tags(item_ids: Sequence[str]) -> dict[str, list[str]]:
        tags = await read(item_ids)
        # Someone adds a tag in Audiobookshelf right after the job looked.
        key = normalize_rel_path("x/rad-1")
        fake.items[key] = fake.items[key].model_copy(update={"tags": ["Epic", "Favorit"]})
        return tags

    monkeypatch.setattr(fake, "item_tags", item_tags)
    assert await setup.run() == {"items": 1, "tagged": 1, "tags_added": 1}
    assert fake.tag_writes == [(shown.id, ["Epic", "Favorit", "Angefragt von anna"])]


async def test_items_audiobookshelf_does_not_know_are_counted(setup: Setup) -> None:
    await _anna_has_rad_1(setup, "abs-deleted")

    assert await setup.run() == {"items": 1, "tagged": 0, "tags_added": 0, "unknown": 1}


async def test_without_audiobookshelf_or_with_it_down_nothing_breaks(setup: Setup) -> None:
    shown = setup.adapters.fake_library.show("x/rad-1", title="Drohende Schatten")
    await _anna_has_rad_1(setup, shown.id)

    setup.adapters.fake_library.unreachable = True
    with pytest.raises(Exception, match="connection refused"):
        await setup.run()
    assert (await setup.run(attempt=3))["skipped"] == "Audiobookshelf: connection refused"

    await setup.store.update("audiobookshelf", {"url": ""})
    assert (await setup.run())["skipped"] == "Audiobookshelf ist nicht eingerichtet"


async def _queued(setup: Setup, book_ids: list[int] | None) -> list[Any]:
    await queue_request_tags(setup.queue, book_ids)
    async with setup.sessions() as session:
        jobs = await session.scalars(
            select(Job).where(Job.kind == LIBRARY_TAG_REQUESTERS).order_by(Job.id)
        )
        return [job.payload for job in jobs]


async def test_every_trigger_queues_a_run(setup: Setup) -> None:
    # A run that is under way may have read the wishes before the change.
    assert await _queued(setup, [3, 1, 3]) == [{"book_ids": [1, 3]}]
    assert await _queued(setup, []) == [{"book_ids": [1, 3]}]
    assert await _queued(setup, [1, 3]) == [{"book_ids": [1, 3]}] * 2
    assert await _queued(setup, None) == [{"book_ids": [1, 3]}] * 2 + [{}]


async def test_the_people_of_an_ebook_get_their_tag_too(session_factory: Sessions) -> None:
    async with session_factory() as session:
        await _users(session, "alex", "sam")
        for number, status in ((1, EbookStatus.DONE), (2, EbookStatus.SEARCHING)):
            session.add(
                EbookRequest(
                    id=number,
                    requested_by="alex",
                    title="Dune",
                    authors=["Frank Herbert"],
                    language=Language.DE,
                    status=status,
                    abs_item_id=f"li-{number}",
                )
            )
        await session.flush()
        session.add(EbookFollower(request_id=1, login="sam"))
        session.add(EbookFollower(request_id=1, login="api-key"))
        await session.flush()

        assert await requesters_by_item(session) == {"li-1": {"alex", "sam"}}
        assert await wanted_tags(session, TEMPLATE, lock=anyone) == {
            "li-1": {"Angefragt von alex", "Angefragt von sam"}
        }
        assert await requesters_by_item(session, [1]) == {}, "asked about audiobooks only"
