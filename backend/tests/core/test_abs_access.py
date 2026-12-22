"""Each person sees only their own books in Audiobookshelf (core/library/abs_access.py,
jobs/abs_access.py)."""

from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.library.abs_access import (
    TagAccess,
    freed,
    limited,
    may_limit,
    owned_tag,
    sure_link,
)
from audioarr.core.settings import SettingsStore
from audioarr.core.settings.schema import AudiobookshelfSettings
from audioarr.core.wishes import wish_book
from audioarr.db.models import (
    Book,
    BookUnlock,
    Edition,
    HistoryEvent,
    LibraryItem,
    User,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError, IntegrationUnavailableError
from audioarr.integrations.library.base import AbsUser, ListeningProgress
from audioarr.integrations.library.base import LibraryItem as ShelfItem
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.abs_access import USERS_LIMIT_ABS, AccountAccess
from audioarr.jobs.registry import JobContext

from ..fakes import EYE, RAD_1, FakeAdapters, FakeLibraryTarget

TAG = "Angefragt von anna"

type Sessions = async_sessionmaker[AsyncSession]


def _account(**fields: Any) -> AbsUser:
    return AbsUser(id="usr-anna", username="Anna", **fields)


# --- the rules ------------------------------------------------------------------------------


def test_only_active_accounts_of_users_and_guests_are_limited() -> None:
    assert may_limit(_account())
    assert may_limit(_account(type="guest"))
    assert not may_limit(_account(type="admin"))
    assert not may_limit(_account(type="root"))
    assert not may_limit(_account(is_active=False))


def test_limiting_keeps_the_tags_an_admin_chose() -> None:
    assert limited(_account(), TAG) == TagAccess(all_tags=False, tags=(TAG,))
    assert limited(_account(access_all_tags=False, tags=["Kinder"]), TAG) == TagAccess(
        all_tags=False, tags=("Kinder", TAG)
    )
    # Limited already, or every book except some tags: an admin chose that.
    assert limited(_account(access_all_tags=False, tags=["Kinder", TAG]), TAG) is None
    assert limited(_account(access_all_tags=False, tags_denied=True, tags=["Horror"]), TAG) is None


def test_a_new_tag_text_takes_the_place_of_the_old_one() -> None:
    account = _account(access_all_tags=False, tags=["Kinder", TAG])
    assert limited(account, "Für anna", TAG) == TagAccess(
        all_tags=False, tags=("Kinder", "Für anna")
    )
    assert limited(account, TAG, TAG) is None


def test_freeing_takes_only_the_own_tags_out() -> None:
    assert freed(_account(access_all_tags=False, tags=[TAG]), (TAG, None)) == TagAccess(
        all_tags=True
    )
    assert freed(_account(access_all_tags=False, tags=["Kinder", TAG]), (TAG, TAG)) == TagAccess(
        all_tags=False, tags=("Kinder",)
    )
    assert freed(_account(access_all_tags=False, tags=["Kinder"]), (TAG,)) is None
    assert freed(_account(), (TAG,)) is None
    assert freed(_account(access_all_tags=False, tags_denied=True, tags=[TAG]), (TAG,)) is None


def test_the_tag_to_remember_is_only_what_audioarr_set() -> None:
    change = TagAccess(all_tags=False, tags=(TAG,))
    assert owned_tag(_account(), change, TAG, None) == TAG
    assert owned_tag(_account(), TagAccess(all_tags=True), TAG, TAG) is None
    assert owned_tag(_account(), TagAccess(all_tags=False, tags=("Kinder",)), TAG, TAG) is None
    both = _account(access_all_tags=False, tags=["Kinder", TAG])
    assert owned_tag(both, None, TAG, TAG) == TAG
    # An admin limited the account to the person's tag by hand: AudioARR does not take it over.
    assert owned_tag(both, None, TAG, None) is None
    # The text changed and the account has the new tag already.
    assert owned_tag(both, None, TAG, "Für anna") == TAG
    assert owned_tag(_account(), None, TAG, TAG) is None
    denied = _account(access_all_tags=False, tags_denied=True, tags=[TAG])
    assert owned_tag(denied, None, TAG, TAG) is None


def test_only_a_sure_link_is_limited() -> None:
    account = _account()
    assert sure_link(account, "anna", manual=False, limited_before=False)
    assert sure_link(account, " ANNA ", manual=False, limited_before=False)
    # Linked by the e-mail address alone: maybe someone else's account.
    assert not sure_link(account, "anna.k", manual=False, limited_before=False)
    assert sure_link(account, "anna.k", manual=True, limited_before=False)
    # Renamed in Audiobookshelf since AudioARR limited it.
    assert sure_link(account, "anna.k", manual=False, limited_before=True)
    nameless = AbsUser(id="usr-x", username="")
    assert not sure_link(nameless, "", manual=False, limited_before=False)


def test_the_setting_needs_the_tags() -> None:
    assert AudiobookshelfSettings().only_own_books is False
    assert AudiobookshelfSettings(only_own_books=True).limits_accounts is True
    assert AudiobookshelfSettings(only_own_books=True, tag_requesters=False).limits_accounts is (
        False
    )


# --- the job --------------------------------------------------------------------------------


class Setup:
    def __init__(self, sessions: Sessions, store: SettingsStore, adapters: FakeAdapters) -> None:
        self.sessions = sessions
        self.store = store
        self.adapters = adapters
        self.fake: FakeLibraryTarget = adapters.fake_library
        self.registry = JobRegistry()
        self.queue = JobQueue(sessions, self.registry)
        self.job = AccountAccess(
            session_factory=sessions,
            settings_store=store,
            adapters=cast(Adapters, adapters),
            queue=self.queue,
        )
        self.job.register(self.registry)

    async def run(self, attempt: int = 1) -> dict[str, Any]:
        context = JobContext(
            job_id=1, kind=USERS_LIMIT_ABS, payload={}, attempt=attempt, max_attempts=3
        )
        result = await self.job.run(context)
        assert isinstance(result, dict)
        return result

    def account(
        self, login: str, *, heard: tuple[ListeningProgress, ...] = (), **fields: Any
    ) -> AbsUser:
        """The account of ``login`` in Audiobookshelf, with what it listened to."""
        account = AbsUser(id=f"usr-{login}", username=login.capitalize(), **fields)
        self.fake.accounts.append(account)
        self.fake.progress[account.id] = list(heard)
        return account

    async def person(
        self,
        login: str,
        *,
        role: str = "user",
        linked: str | bool = True,
        manual: bool = False,
        limited_tag: str | None = None,
        limited_account: str | None = None,
    ) -> int:
        """``linked``: to the account ``usr-<login>``, or to the account with this id;
        ``manual``: by hand."""
        account = linked if isinstance(linked, str) else f"usr-{login}" if linked else None
        async with self.sessions() as session:
            user = User(
                login=login,
                role=role,
                abs_user_id=account,
                abs_link_manual=manual,
                abs_limited_tag=limited_tag,
                abs_limited_account=(limited_account or account) if limited_tag else None,
            )
            session.add(user)
            await session.commit()
            return user.id

    async def user(self, login: str) -> User:
        async with self.sessions() as session:
            user = await session.scalar(select(User).where(User.login == login))
            assert user is not None
            return user

    async def change(self, login: str, **fields: Any) -> None:
        async with self.sessions() as session:
            user = await session.scalar(select(User).where(User.login == login))
            assert user is not None
            for name, value in fields.items():
                setattr(user, name, value)
            await session.commit()

    def access(self, account_id: str) -> AbsUser:
        return next(account for account in self.fake.accounts if account.id == account_id)


@pytest.fixture
async def setup(session_factory: Sessions, tmp_path: Path) -> Setup:
    store = SettingsStore(session_factory, SecretCipher.load_or_create(tmp_path / "secret.key"))
    await store.load()
    await store.update(
        "audiobookshelf",
        {
            "url": "http://abs.test",
            "token": "abs-token",
            "library_id": "lib-books",
            "only_own_books": True,
        },
    )
    return Setup(session_factory, store, FakeAdapters())


async def _book(session: AsyncSession, asin: str) -> Book:
    edition = await session.scalar(select(Edition).where(Edition.asin == asin))
    assert edition is not None
    book = await session.get(Book, edition.book_id)
    assert book is not None
    return book


async def _library(setup: Setup) -> tuple[ShelfItem, ShelfItem, int]:
    """Anna asked for "Drohende Schatten"; "Das Auge der Welt" was there before. Returns the
    items in Audiobookshelf and the book of the second."""
    own = setup.fake.show("Robert Jordan/Drohende Schatten", title="Drohende Schatten")
    there = setup.fake.show("Robert Jordan/Das Auge der Welt", title="Das Auge der Welt")
    async with setup.sessions() as session:
        await add_edition(session, RAD_1)
        await add_edition(session, EYE)
        rad_1 = await _book(session, RAD_1.provider_id)
        eye = await _book(session, EYE.provider_id)
        wish = await wish_book(session, rad_1, requested_by="anna")
        wish.status = WishStatus.FULFILLED
        session.add_all(
            [
                LibraryItem(book_id=rad_1.id, path="Robert Jordan/1", abs_item_id=own.id),
                LibraryItem(book_id=eye.id, path="Robert Jordan/0", abs_item_id=there.id),
            ]
        )
        await session.commit()
        return own, there, eye.id


async def test_the_job_runs_at_start_and_every_ten_minutes(setup: Setup) -> None:
    [recurring] = [r for r in setup.registry.recurring if r.kind == USERS_LIMIT_ABS]
    assert recurring.run_at_start is True
    assert recurring.interval.total_seconds() == 10 * 60


async def test_switched_off_or_without_links_nothing_is_asked(setup: Setup) -> None:
    assert await setup.run() == {"accounts": 0}

    await setup.person("anna")
    setup.account("anna")
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    assert await setup.run() == {"accounts": 1, "skipped": "ausgeschaltet"}
    assert setup.fake.access_writes == []


async def test_an_account_sees_only_the_books_of_its_person(setup: Setup) -> None:
    own, there, eye_id = await _library(setup)
    # Listened to before: a book that was there, and one AudioARR knows no book of.
    elsewhere = setup.fake.show("Unsortiert/Ein Buch", title="Ein Buch", tags=["Epic"])
    await setup.person("anna")
    setup.account(
        "anna",
        heard=(
            ListeningProgress(library_item_id=there.id, progress=0.3),
            ListeningProgress(library_item_id=elsewhere.id, progress=1.0, is_finished=True),
        ),
    )

    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 0}
    # Every book first, then the permission.
    assert setup.fake.tag_writes == [
        (own.id, [TAG]),
        (there.id, [TAG]),
        (elsewhere.id, ["Epic", TAG]),
    ]
    assert setup.fake.access_writes == [("usr-anna", False, [TAG])]
    assert (await setup.user("anna")).abs_limited_tag == TAG
    async with setup.sessions() as session:
        unlocks = [(row.book_id, row.reason) for row in await session.scalars(select(BookUnlock))]
        [event] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.event_type == "user.abs_limited")
        )
    assert unlocks == [(eye_id, "listened")]
    assert event.message == f"Audiobookshelf-Konto Anna sieht nur Bücher mit „{TAG}“"
    assert event.data == {"login": "anna", "abs_user_id": "usr-anna"}

    # Nothing to do the second time: the account is read again, its tags are there. The
    # first time it was read twice: before the tags and right before its permission.
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0}
    assert len(setup.fake.access_writes) == 1
    assert len(setup.fake.tag_writes) == 3
    assert setup.fake.progress_calls == ["usr-anna", "usr-anna", "usr-anna"]


async def test_admins_and_accounts_audioarr_may_not_limit_stay_as_they_are(setup: Setup) -> None:
    await setup.person("alex", role="admin")
    setup.account("alex")
    others: dict[str, dict[str, Any]] = {
        "ben": {"type": "admin"},
        "carl": {"type": "root"},
        "dora": {"is_active": False},
        "eva": {"access_all_tags": False, "tags_denied": True, "tags": ["Horror"]},
    }
    for login, fields in others.items():
        await setup.person(login)
        setup.account(login, **fields)

    # Dora's account is deactivated: the links take hers away (core/abs_accounts.py).
    assert await setup.run() == {"accounts": 4, "limited": 0, "freed": 0}
    assert setup.fake.access_writes == []
    # Not even read: none of them is limited.
    assert setup.fake.progress_calls == []


async def test_tags_an_admin_gave_the_account_are_kept(setup: Setup) -> None:
    await setup.person("anna")
    setup.account("anna", access_all_tags=False, tags=["Kinder"])

    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 0}
    assert setup.fake.access_writes == [("usr-anna", False, ["Kinder", TAG])]
    # Sees more than before: the books of the person need no tag first.
    assert setup.fake.tag_writes == []

    await setup.store.update("audiobookshelf", {"only_own_books": False})
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 1}
    assert setup.fake.access_writes[-1] == ("usr-anna", False, ["Kinder"])
    assert (await setup.user("anna")).abs_limited_tag is None
    async with setup.sessions() as session:
        [event] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.event_type == "user.abs_freed")
        )
    assert event.message == (
        "AudioARR schränkt das Audiobookshelf-Konto Anna nicht mehr ein, "
        "es sieht die Bücher mit „Kinder“"
    )


async def test_switched_off_or_made_an_admin_the_account_sees_everything_again(
    setup: Setup,
) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.run()
    assert setup.access("usr-anna").tags == [TAG]

    await setup.change("anna", role="admin")
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 1}
    assert setup.fake.access_writes[-1] == ("usr-anna", True, [])
    assert (await setup.user("anna")).abs_limited_tag is None
    async with setup.sessions() as session:
        [event] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.event_type == "user.abs_freed")
        )
    assert event.message == "Audiobookshelf-Konto Anna sieht wieder alle Bücher"

    await setup.change("anna", role="user")
    assert (await setup.run())["limited"] == 1
    # Without the tags there is no tag to limit to.
    await setup.store.update("audiobookshelf", {"tag_requesters": False})
    assert (await setup.run())["freed"] == 1
    assert setup.access("usr-anna").access_all_tags is True
    assert await setup.run() == {"accounts": 1, "skipped": "ausgeschaltet"}


async def test_a_new_tag_text_swaps_the_tag_once_the_books_carry_it(setup: Setup) -> None:
    own, _, _ = await _library(setup)
    await setup.person("anna", limited_tag=TAG)
    setup.account("anna", access_all_tags=False, tags=["Kinder", TAG])

    await setup.store.update("audiobookshelf", {"requester_tag": "Für {name}"})
    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 0}
    assert setup.fake.tag_writes == [(own.id, ["Für anna"])]
    assert setup.fake.access_writes == [("usr-anna", False, ["Kinder", "Für anna"])]
    assert (await setup.user("anna")).abs_limited_tag == "Für anna"


async def test_an_account_stays_as_it_is_while_a_book_cannot_get_the_tag(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    own, _, _ = await _library(setup)
    await setup.person("anna")
    setup.account("anna")
    await setup.person("ben")
    setup.account("ben")
    write = setup.fake.set_item_tags

    async def broken(item_id: str, tags: Any) -> bool:
        raise IntegrationError("Audiobookshelf: 500 Internal Server Error", status_code=500)

    monkeypatch.setattr(setup.fake, "set_item_tags", broken)
    assert await setup.run() == {"accounts": 2, "limited": 1, "freed": 0, "failed": ["anna"]}
    assert setup.fake.access_writes == [("usr-ben", False, ["Angefragt von ben"])]
    assert (await setup.user("anna")).abs_limited_tag is None

    monkeypatch.setattr(setup.fake, "set_item_tags", write)
    assert (await setup.run())["limited"] == 1
    assert setup.fake.tag_writes == [(own.id, [TAG])]
    assert setup.access("usr-anna").tags == [TAG]


async def test_an_account_whose_link_went_is_freed(setup: Setup) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.run()
    assert setup.access("usr-anna").tags == [TAG]

    # "Kein Konto" in the list of users: AudioARR no longer looks after the account.
    await setup.change("anna", abs_user_id=None, abs_link_manual=True)
    assert await setup.run() == {"accounts": 0, "limited": 0, "freed": 1}
    assert setup.fake.access_writes[-1] == ("usr-anna", True, [])
    anna = await setup.user("anna")
    assert (anna.abs_limited_tag, anna.abs_limited_account) == (None, None)
    async with setup.sessions() as session:
        [event] = await session.scalars(
            select(HistoryEvent).where(HistoryEvent.event_type == "user.abs_freed")
        )
    assert event.message == "Audiobookshelf-Konto Anna sieht wieder alle Bücher"
    assert await setup.run() == {"accounts": 0}

    # Unlinked from an account Audiobookshelf no longer has: only forgotten.
    await setup.person("ben", linked=False, limited_tag="Angefragt von ben", limited_account="x")
    # Linked to an account Audiobookshelf no longer has: the links take that link first, then
    # it is forgotten too.
    await setup.person("carl", limited_tag="Angefragt von carl")
    assert await setup.run() == {"accounts": 0, "limited": 0, "freed": 0}
    assert (await setup.user("ben")).abs_limited_tag is None
    carl = await setup.user("carl")
    assert (carl.abs_user_id, carl.abs_limited_tag) == (None, None)
    assert len(setup.fake.access_writes) == 2


async def test_an_account_linked_to_someone_else_keeps_only_their_tag(setup: Setup) -> None:
    # Anna's account was linked to Ben by hand; it still carries Anna's tag. Ben comes first
    # by id, the account is freed from Anna's tag before it gets his.
    await setup.person("ben", linked="usr-shared", manual=True)
    await setup.person("anna", linked=False, limited_tag=TAG, limited_account="usr-shared")
    setup.fake.accounts.append(
        AbsUser(id="usr-shared", username="Familie", access_all_tags=False, tags=[TAG])
    )
    setup.fake.progress["usr-shared"] = []

    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 1}
    assert setup.fake.access_writes == [
        ("usr-shared", True, []),
        ("usr-shared", False, ["Angefragt von ben"]),
    ]
    ben = await setup.user("ben")
    assert (ben.abs_limited_tag, ben.abs_limited_account) == ("Angefragt von ben", "usr-shared")
    assert (await setup.user("anna")).abs_limited_account is None


async def test_a_deactivated_account_stays_as_it_is(setup: Setup) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.run()
    index = setup.fake.accounts.index(setup.access("usr-anna"))

    def active(on: bool) -> None:
        account = setup.fake.accounts[index]
        setup.fake.accounts[index] = account.model_copy(update={"is_active": on})

    active(False)
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    # The links take the link of a deactivated account (core/abs_accounts.py); the account
    # stays as it is.
    assert await setup.run() == {"accounts": 0, "limited": 0, "freed": 0}
    anna = await setup.user("anna")
    assert (anna.abs_user_id, anna.abs_limited_account) == (None, "usr-anna")
    assert len(setup.fake.access_writes) == 1

    # Active again: linked again in the same run, and freed, the setting is off.
    active(True)
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 1}
    assert setup.fake.access_writes[-1] == ("usr-anna", True, [])


async def test_a_moved_link_waits_until_the_old_account_is_freed(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await setup.person("anna", limited_tag=TAG, limited_account="usr-old")
    setup.account("anna")
    setup.fake.accounts.append(
        AbsUser(id="usr-old", username="Alt", access_all_tags=False, tags=[TAG])
    )
    real = setup.fake.set_tag_access

    async def refused(user_id: str, *, all_tags: bool, tags: Any) -> None:
        raise IntegrationError("403 Forbidden")

    monkeypatch.setattr(setup.fake, "set_tag_access", refused)
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0, "failed": ["anna"]}
    assert (await setup.user("anna")).abs_limited_account == "usr-old"
    # Her new account waits until the old one is freed.
    assert setup.fake.progress_calls == ["usr-old"]

    monkeypatch.setattr(setup.fake, "set_tag_access", real)
    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 1}
    assert setup.fake.access_writes == [("usr-old", True, []), ("usr-anna", False, [TAG])]
    assert (await setup.user("anna")).abs_limited_account == "usr-anna"


async def test_without_audiobookshelf_or_with_it_down_nothing_breaks(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await setup.person("anna")
    setup.account("anna")

    async def down() -> list[AbsUser]:
        raise IntegrationUnavailableError("connection refused")

    monkeypatch.setattr(setup.fake, "list_users", down)
    with pytest.raises(IntegrationUnavailableError):
        await setup.run()
    assert (await setup.run(attempt=3))["skipped"] == "Audiobookshelf: connection refused"
    assert setup.fake.access_writes == []

    await setup.store.update("audiobookshelf", {"url": ""})
    assert await setup.run() == {"skipped": "Audiobookshelf ist nicht eingerichtet"}


async def test_audioarr_takes_back_only_the_limit_it_set(setup: Setup) -> None:
    # Limited by hand in Audiobookshelf before: Ben to his own tag, Alex (an admin of
    # AudioARR) to his own tag and "Kinder".
    await setup.person("ben")
    setup.account("ben", access_all_tags=False, tags=["Angefragt von ben"])
    await setup.person("alex", role="admin")
    setup.account("alex", access_all_tags=False, tags=["Angefragt von alex", "Kinder"])
    await setup.person("anna")
    setup.account("anna")

    assert await setup.run() == {"accounts": 3, "limited": 1, "freed": 0}
    assert setup.fake.access_writes == [("usr-anna", False, [TAG])]
    assert (await setup.user("ben")).abs_limited_tag is None
    assert (await setup.user("alex")).abs_limited_tag is None

    # Switched off: only Anna's limit was AudioARR's.
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    assert await setup.run() == {"accounts": 3, "limited": 0, "freed": 1}
    assert setup.fake.access_writes[1:] == [("usr-anna", True, [])]
    assert setup.access("usr-ben").tags == ["Angefragt von ben"]
    assert setup.access("usr-alex").tags == ["Angefragt von alex", "Kinder"]


async def test_an_account_linked_by_its_email_alone_is_left_as_it_is(setup: Setup) -> None:
    # "anna.k" got the account "Anna" by its e-mail address: it may be someone else's.
    await setup.person("anna.k", linked="usr-anna")
    setup.account("anna")

    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0, "unsure": ["anna.k"]}
    assert setup.fake.access_writes == []
    assert setup.fake.progress_calls == []

    # Chosen by hand in the list of users, it counts; renamed later, it still does.
    await setup.change("anna.k", abs_link_manual=True)
    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 0}
    await setup.change("anna.k", abs_link_manual=False)
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0}
    assert setup.access("usr-anna").tags == ["Angefragt von anna.k"]


async def test_the_permission_follows_the_account_as_it_is_now(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.person("ben")
    setup.account("ben")
    real = setup.fake.account

    async def changed_meanwhile(user_id: str) -> Any:
        # After the list was read, an admin set Anna to "Umkehren" and gave Ben "Kinder".
        account, heard = await real(user_id)
        if user_id == "usr-anna":
            fields = {"access_all_tags": False, "tags_denied": True, "tags": ["Horror"]}
        else:
            fields = {"access_all_tags": False, "tags": ["Kinder"]}
        return account.model_copy(update=fields), heard

    monkeypatch.setattr(setup.fake, "account", changed_meanwhile)
    assert await setup.run() == {"accounts": 2, "limited": 1, "freed": 0}
    assert setup.fake.access_writes == [("usr-ben", False, ["Kinder", "Angefragt von ben"])]
    assert (await setup.user("anna")).abs_limited_tag is None


async def test_a_deny_list_set_later_ends_the_own_limit(setup: Setup) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.run()
    index = setup.fake.accounts.index(setup.access("usr-anna"))
    setup.fake.accounts[index] = setup.fake.accounts[index].model_copy(update={"tags_denied": True})

    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0}
    assert (await setup.user("anna")).abs_limited_tag is None
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    assert await setup.run() == {"accounts": 1, "skipped": "ausgeschaltet"}
    assert len(setup.fake.access_writes) == 1


async def test_a_link_moved_off_a_deactivated_account_limits_the_new_one(setup: Setup) -> None:
    await setup.person("anna", limited_tag=TAG, limited_account="usr-old")
    setup.account("anna")
    setup.fake.accounts.append(
        AbsUser(id="usr-old", username="Anna", is_active=False, access_all_tags=False, tags=[TAG])
    )

    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 1}
    assert setup.fake.access_writes == [("usr-old", True, []), ("usr-anna", False, [TAG])]
    anna = await setup.user("anna")
    assert (anna.abs_limited_tag, anna.abs_limited_account) == (TAG, "usr-anna")


async def test_what_the_account_listened_to_keeps_its_tag(setup: Setup) -> None:
    unknown = setup.fake.show("Unsortiert/Ein Buch", title="Ein Buch")
    await setup.person("anna")
    setup.account("anna", heard=(ListeningProgress(library_item_id=unknown.id, progress=0.5),))
    await setup.run()
    assert setup.fake.items["Unsortiert/Ein Buch"].tags == [TAG]

    # A "Treffer" in Audiobookshelf replaced the tags; the next run gives the tag back.
    setup.fake.items["Unsortiert/Ein Buch"] = unknown.model_copy(update={"tags": ["Fantasy"]})
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0}
    assert setup.fake.items["Unsortiert/Ein Buch"].tags == ["Fantasy", TAG]

    # AudioARR learned which book the folder holds: it counts as unlocked from then on.
    async with setup.sessions() as session:
        await add_edition(session, EYE)
        eye = await _book(session, EYE.provider_id)
        session.add(LibraryItem(book_id=eye.id, path="Unsortiert/Ein Buch", abs_item_id=unknown.id))
        await session.commit()
    await setup.run()
    async with setup.sessions() as session:
        unlocks = [(row.book_id, row.reason) for row in await session.scalars(select(BookUnlock))]
    assert unlocks == [(eye.id, "listened")]


async def test_a_limit_whose_answer_got_lost_stays_audioarrs(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.person("ben")
    setup.account("ben")
    real = setup.fake.set_tag_access

    async def lost(user_id: str, *, all_tags: bool, tags: Any) -> None:
        if user_id == "usr-ben":
            raise IntegrationError("Audiobookshelf: 400 Bad Request", status_code=400)
        await real(user_id, all_tags=all_tags, tags=tags)
        raise IntegrationUnavailableError("Audiobookshelf: request timed out")

    monkeypatch.setattr(setup.fake, "set_tag_access", lost)
    # Anna's answer got lost: the run stops there, AudioARR still knows the limit is its own.
    assert await setup.run() == {"accounts": 2, "limited": 0, "freed": 0, "failed": ["anna"]}
    anna = await setup.user("anna")
    assert (anna.abs_limited_tag, anna.abs_limited_account) == (TAG, "usr-anna")

    assert await setup.run() == {"accounts": 2, "limited": 0, "freed": 0, "failed": ["ben"]}
    # Refused for Ben: AudioARR did not limit him. Anna's limit is AudioARR's and goes back.
    assert (await setup.user("ben")).abs_limited_tag is None
    monkeypatch.setattr(setup.fake, "set_tag_access", real)
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    assert await setup.run() == {"accounts": 2, "limited": 0, "freed": 1}
    assert setup.access("usr-anna").access_all_tags is True


@pytest.mark.parametrize("landed", [False, True])
async def test_a_new_tag_text_whose_answer_never_came_is_still_taken_back(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, landed: bool
) -> None:
    """``landed``: Audiobookshelf took the new permission, only the answer got lost."""
    await setup.person("anna")
    setup.account("anna")
    await setup.run()
    await setup.store.update("audiobookshelf", {"requester_tag": "Für {name}"})
    real = setup.fake.set_tag_access

    async def lost(user_id: str, *, all_tags: bool, tags: Any) -> None:
        if landed:
            await real(user_id, all_tags=all_tags, tags=tags)
        raise IntegrationUnavailableError("connection refused")

    monkeypatch.setattr(setup.fake, "set_tag_access", lost)
    assert (await setup.run())["failed"] == ["anna"]
    assert setup.access("usr-anna").tags == (["Für anna"] if landed else [TAG])
    # The old text stays noted until the answer comes; the new one counts as AudioARR's too.
    assert (await setup.user("anna")).abs_limited_tag == TAG

    monkeypatch.setattr(setup.fake, "set_tag_access", real)
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 1}
    assert setup.access("usr-anna").access_all_tags is True
    assert (await setup.user("anna")).abs_limited_tag is None


async def test_an_account_active_again_is_linked_again_before_it_is_looked_at(
    setup: Setup,
) -> None:
    await setup.person("anna")
    setup.account("anna")
    await setup.run()
    index = setup.fake.accounts.index(setup.access("usr-anna"))

    def active(on: bool) -> None:
        account = setup.fake.accounts[index]
        setup.fake.accounts[index] = account.model_copy(update={"is_active": on})

    active(False)
    assert await setup.run() == {"accounts": 0, "limited": 0, "freed": 0}
    # Active again: linked again in the same run, and it stays limited. Not opened in between.
    active(True)
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0}
    assert setup.fake.access_writes == [("usr-anna", False, [TAG])]
    anna = await setup.user("anna")
    assert (anna.abs_user_id, anna.abs_limited_tag, anna.abs_limited_account) == (
        "usr-anna",
        TAG,
        "usr-anna",
    )


@pytest.mark.parametrize(
    ("meanwhile", "writes", "noted"),
    [
        # "Umkehren": AudioARR stays out.
        ({"access_all_tags": False, "tags_denied": True, "tags": ["Horror"]}, [], None),
        # "Kinder": the tag of the person joins it, and only that tag is AudioARR's.
        (
            {"access_all_tags": False, "tags": ["Kinder"]},
            [("usr-anna", False, ["Kinder", TAG])],
            TAG,
        ),
    ],
)
async def test_a_change_an_admin_makes_while_the_books_get_the_tag_is_kept(
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
    meanwhile: dict[str, Any],
    writes: list[tuple[str, bool, list[str]]],
    noted: str | None,
) -> None:
    await _library(setup)
    await setup.person("anna")
    setup.account("anna")
    real = setup.fake.set_item_tags

    async def admin_meanwhile(item_id: str, tags: Any) -> bool:
        index = setup.fake.accounts.index(setup.access("usr-anna"))
        setup.fake.accounts[index] = setup.fake.accounts[index].model_copy(update=meanwhile)
        return await real(item_id, tags)

    monkeypatch.setattr(setup.fake, "set_item_tags", admin_meanwhile)
    await setup.run()
    assert setup.fake.access_writes == writes
    assert (await setup.user("anna")).abs_limited_tag == noted

    monkeypatch.setattr(setup.fake, "set_item_tags", real)
    await setup.store.update("audiobookshelf", {"only_own_books": False})
    await setup.run()
    account = setup.access("usr-anna")
    assert (account.access_all_tags, account.tags) == (False, meanwhile["tags"])


async def test_an_account_opened_while_its_heard_books_get_the_tag_waits(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An admin limited the account to "Kinder"; the tag of the person would only join it.
    Opened meanwhile, the account would see less afterwards: every book of the person gets the
    tag first, in the next run."""
    own, there, _ = await _library(setup)
    await setup.person("anna")
    setup.account(
        "anna",
        heard=(ListeningProgress(library_item_id=there.id, progress=0.5),),
        access_all_tags=False,
        tags=["Kinder"],
    )
    real = setup.fake.set_item_tags

    async def opened_meanwhile(item_id: str, tags: Any) -> bool:
        index = setup.fake.accounts.index(setup.access("usr-anna"))
        setup.fake.accounts[index] = setup.fake.accounts[index].model_copy(
            update={"access_all_tags": True, "tags": []}
        )
        return await real(item_id, tags)

    monkeypatch.setattr(setup.fake, "set_item_tags", opened_meanwhile)
    assert await setup.run() == {"accounts": 1, "limited": 0, "freed": 0}
    assert setup.fake.access_writes == []
    assert setup.fake.tag_writes == [(there.id, [TAG])]

    monkeypatch.setattr(setup.fake, "set_item_tags", real)
    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 0}
    assert setup.fake.tag_writes[-1] == (own.id, [TAG])
    assert setup.fake.access_writes == [("usr-anna", False, [TAG])]


async def test_a_podcast_the_account_listened_to_keeps_its_tag(setup: Setup) -> None:
    """The permission counts in every library: a podcast the person listens to stays."""
    podcast = setup.fake.show("Podcasts/Ein Podcast", title="Ein Podcast", library_id="lib-pod")
    await setup.person("anna")
    setup.account("anna")
    setup.fake.podcasts_heard["usr-anna"] = [podcast.id]

    assert await setup.run() == {"accounts": 1, "limited": 1, "freed": 0}
    assert setup.fake.tag_writes == [(podcast.id, [TAG])]
    async with setup.sessions() as session:
        assert list(await session.scalars(select(BookUnlock))) == []
