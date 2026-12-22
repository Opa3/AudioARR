"""Limit the accounts in Audiobookshelf to the books of their person, as a job.

users.limit_abs:  GET /api/users ──> core.abs_accounts.link_accounts ──> core.library.abs_access
                  ──> GET /api/users/{id} (the account now, what it listened to)
                  ──> book_unlocks, tags of what it listened to (first time: of all its books)
                  ──> GET /api/users/{id} again, PATCH /api/users/{id} (accessAllTags,
                      itemTagsSelected)

Runs at start, every 10 minutes and after the switches or the tag text of Audiobookshelf were
changed. With ``audiobookshelf.only_own_books`` (and ``tag_requesters``) on, each surely linked
account of a person who is not an admin sees only the books with the person's tag; off,
AudioARR takes its tag out of the permissions again. The rules are in
``core/library/abs_access.py``.

The links come first, from the accounts just read (``users.link_abs`` runs only every hour):
an account that is active again gets its link back before AudioARR decides what it sees.
An account is limited only once every book of the person carries the tag: if a tag cannot be
written, the account stays as it is and the next run tries again. Tagging can take a while, so
the account is read again right before its permission is written: a change an admin made
meanwhile is not lost. Once the person of a limited account is linked to another account or to
none ("Kein Konto" in the list of users), AudioARR frees the account it limited first; a
deactivated account loses its link with the deactivation and stays as it is until it is active
again, or gone.
"""

import logging
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters, NotConfiguredError
from audioarr.core.abs_accounts import link_accounts
from audioarr.core.history import record
from audioarr.core.library.abs_access import (
    TagAccess,
    freed,
    limited,
    may_limit,
    owned_tag,
    sure_link,
)
from audioarr.core.library.request_tags import requesters_by_item, tag_text
from audioarr.core.library.unlocks import UnlockReason, unlock
from audioarr.core.settings import AudiobookshelfSettings, SettingsStore
from audioarr.core.users import can_request
from audioarr.db.models import LibraryItem, User
from audioarr.integrations.base import IntegrationError, IntegrationUnavailableError
from audioarr.integrations.library.base import AbsUser, LibraryAccess
from audioarr.jobs.kinds import USERS_LIMIT_ABS
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult
from audioarr.jobs.request_tags import add_tags

logger = logging.getLogger(__name__)

__all__ = ["USERS_LIMIT_ABS", "AccountAccess"]

LIMIT_EVERY = timedelta(minutes=10)


@dataclass(frozen=True, slots=True)
class _Person:
    id: int
    login: str
    admin: bool
    abs_user_id: str | None
    manual: bool
    """An admin set the link by hand (``users.abs_link_manual``)."""
    limited_tag: str | None
    """The tag AudioARR limited the account to so far (``users.abs_limited_tag``)."""
    limited_account: str | None
    """The account AudioARR limited (``users.abs_limited_account``)."""

    @property
    def moved(self) -> bool:
        """AudioARR limited an account the person is no longer linked to."""
        return self.limited_tag is not None and self.limited_account != self.abs_user_id


class AccountAccess:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        queue: JobQueue,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._queue = queue

    def register(self, registry: JobRegistry) -> None:
        registry.register(USERS_LIMIT_ABS, self.run, max_attempts=3, concurrency=1)
        registry.add_recurring(
            USERS_LIMIT_ABS, USERS_LIMIT_ABS, every=LIMIT_EVERY, run_at_start=True
        )

    async def run(self, context: JobContext) -> JobResult:
        settings = self._store.current.audiobookshelf
        people = await self._people()
        if not people:
            return {"accounts": 0}
        if not settings.limits_accounts and not any(person.limited_tag for person in people):
            return {"accounts": _linked(people), "skipped": "ausgeschaltet"}
        try:
            client = self._adapters.library_access(settings)
        except NotConfiguredError:
            return {"skipped": "Audiobookshelf ist nicht eingerichtet"}

        summary: dict[str, Any] = {"accounts": _linked(people), "limited": 0, "freed": 0}
        failed: list[str] = []
        unsure: list[str] = []
        async with aclosing(client) as target:
            try:
                listed = await target.list_users()
            except IntegrationError as exc:
                if isinstance(exc, IntegrationUnavailableError) and not context.is_last_attempt:
                    raise
                return {**summary, "skipped": f"Audiobookshelf: {exc}"}
            accounts = {account.id: account for account in listed}
            # The links as the accounts are now: an account that is active again gets its link
            # back before it is looked at (users.link_abs runs only every hour).
            async with self._sessions() as session:
                await link_accounts(session, listed)
                await session.commit()
            people = await self._people()
            summary["accounts"] = _linked(people)
            # First the accounts whose link went or moved: an account linked to someone else
            # since must not keep the tag of the person before.
            down = False
            for index, person in enumerate(people):
                if not person.moved:
                    continue
                old = accounts.get(person.limited_account) if person.limited_account else None
                if old is not None and not old.is_active and person.abs_user_id is None:
                    # Deactivated, and the links took the link with it: it stays as it is
                    # until it is active again (and linked again) or gone.
                    continue
                try:
                    if await self._release(target, settings, person, old):
                        summary["freed"] += 1
                except IntegrationError as exc:
                    down = _failed(failed, person, exc)
                    if down:
                        break
                    continue
                people[index] = replace(person, limited_tag=None, limited_account=None)
            for person in () if down else people:
                account = accounts.get(person.abs_user_id) if person.abs_user_id else None
                if account is None or person.moved:
                    # Gone: the account links (users.link_abs) take the link away. Moved and
                    # the old account not freed yet: the next run tries again.
                    continue
                if (
                    settings.limits_accounts
                    and not person.admin
                    and may_limit(account)
                    and not _sure(person, account)
                ):
                    unsure.append(person.login)
                try:
                    done = await self._one(target, settings, person, account)
                except IntegrationError as exc:
                    if _failed(failed, person, exc):
                        break
                    continue
                if done is not None:
                    summary[done] += 1
        if failed:
            summary["failed"] = failed
        if unsure:
            # Linked by the e-mail address alone: AudioARR does not limit them (see
            # core/library/abs_access.py); a link set by hand counts.
            summary["unsure"] = unsure
        if summary["limited"] or summary["freed"]:
            logger.info(
                "Audiobookshelf accounts: %d limited to their books, %d no longer limited",
                summary["limited"],
                summary["freed"],
            )
        return summary

    async def _people(self) -> list[_Person]:
        """Everyone linked to an account, and everyone whose account AudioARR limited."""
        async with self._sessions() as session:
            return [
                _Person(
                    id=user.id,
                    login=user.login,
                    admin=user.role == "admin",
                    abs_user_id=user.abs_user_id,
                    manual=user.abs_link_manual,
                    limited_tag=user.abs_limited_tag,
                    limited_account=user.abs_limited_account,
                )
                for user in await session.scalars(
                    select(User)
                    .where(or_(User.abs_user_id.is_not(None), User.abs_limited_tag.is_not(None)))
                    .order_by(User.id)
                )
            ]

    async def _one(
        self,
        target: LibraryAccess,
        settings: AudiobookshelfSettings,
        person: _Person,
        account: AbsUser,
    ) -> Literal["limited", "freed"] | None:
        """Limit or free one account. Returns what was done, ``None`` if nothing."""
        if not account.is_active:
            return None  # stays as it is, limited or not, until it is active again
        limiting = (
            settings.limits_accounts
            and not person.admin
            and may_limit(account)
            and _sure(person, account)
        )
        if not limiting:
            return "freed" if await self._free(target, settings, person, account) else None
        if account.tags_denied:
            await self._denied(person, account)
            return None
        tag = tag_text(settings.requester_tag, person.login)
        # The account as it is now: an admin may have changed it since the list was read.
        account, heard = await target.account(account.id)
        if not await self._still_limits(person, account):
            return None
        change = limited(account, tag, person.limited_tag)
        every_book = _sees_less(account, change, person, tag)
        await self._tag(target, person, tag, set(heard), every_book=every_book)
        if change is not None:
            # Tagging can take a while: the account right before its permission is written.
            account, _ = await target.account(account.id)
            if not await self._still_limits(person, account):
                return None
            change = limited(account, tag, person.limited_tag)
            if not every_book and _sees_less(account, change, person, tag):
                return None  # opened meanwhile: the next run tags every book first
            if change is not None:
                await self._set(target, person, account, change, tag)
        now = owned_tag(account, change, tag, person.limited_tag)
        if change is not None or now != person.limited_tag:
            await self._remember(person, account, now, change, limiting=True)
        return "limited" if change is not None else None

    async def _still_limits(self, person: _Person, account: AbsUser) -> bool:
        """The account, read again, is still one AudioARR limits. ``False`` also for one an
        admin gave a deny list meanwhile, which ends AudioARR's own limit (``_denied``)."""
        if account.tags_denied:
            await self._denied(person, account)
            return False
        return may_limit(account)  # changed meanwhile otherwise; the next run looks again

    async def _denied(self, person: _Person, account: AbsUser) -> None:
        """The account sees every book except some tags: an admin chose that, AudioARR stays
        out, and a limit it set before is no longer its own."""
        if person.limited_tag is not None:
            await self._remember(person, account, None, None, limiting=True)

    async def _set(
        self, target: LibraryAccess, person: _Person, account: AbsUser, change: TagAccess, tag: str
    ) -> None:
        """Write the limit. The first time, AudioARR notes it before: should the answer get
        lost, it still knows the limit is its own; refused by Audiobookshelf, the note goes
        again. A limit AudioARR noted before stays noted as it is until the answer comes: its
        tag and the current text both count as its own (``_ours``), whichever the account has
        should the answer get lost."""
        first = person.limited_tag is None
        if first:
            await self._note(person.id, tag, account.id)
        try:
            await target.set_tag_access(account.id, all_tags=change.all_tags, tags=change.tags)
        except IntegrationError as exc:
            if first and not isinstance(exc, IntegrationUnavailableError):
                await self._note(person.id, None, None)
            raise

    async def _free(
        self,
        target: LibraryAccess,
        settings: AudiobookshelfSettings,
        person: _Person,
        account: AbsUser,
    ) -> bool:
        """Take AudioARR's tag out of the permission of the account the person is linked to.
        Nothing if AudioARR did not limit it. Returns whether the permission changed."""
        if person.limited_tag is None:
            return False
        account, _ = await target.account(account.id)
        change = freed(account, _ours(settings, person))
        if change is not None:
            await target.set_tag_access(account.id, all_tags=change.all_tags, tags=change.tags)
        await self._remember(person, account, None, change, limiting=False)
        return change is not None

    async def _release(
        self,
        target: LibraryAccess,
        settings: AudiobookshelfSettings,
        person: _Person,
        account: AbsUser | None,
    ) -> bool:
        """Free the account AudioARR limited for ``person`` before they were linked to another
        account or to none, and forget it; also a deactivated one, if the person is linked to
        another account now. Returns whether the permission changed."""
        change = None
        if account is not None:
            account, _ = await target.account(account.id)
            change = freed(account, _ours(settings, person))
            if change is not None:
                await target.set_tag_access(account.id, all_tags=change.all_tags, tags=change.tags)
        await self._remember(person, account, None, change, limiting=False)
        return change is not None

    async def _tag(
        self,
        target: LibraryAccess,
        person: _Person,
        tag: str,
        heard: set[str],
        *,
        every_book: bool,
    ) -> None:
        """What the account started or finished counts as unlocked and carries ``tag``, also
        an item AudioARR knows no book of (a podcast, another library); so it is not lost
        should the tag go missing there.

        ``every_book``: the account is about to see less, so every book of the person gets
        ``tag`` as well, and an ``IntegrationError`` is raised if one does not: the account
        stays as it is. Otherwise a tag that cannot be written waits for the next run."""
        async with self._sessions() as session:
            if heard:
                books = await session.scalars(
                    select(LibraryItem.book_id).where(
                        LibraryItem.abs_item_id.in_(heard), LibraryItem.book_id.is_not(None)
                    )
                )
                await unlock(
                    session,
                    person.id,
                    {book for book in books if book is not None},
                    UnlockReason.LISTENED,
                )
                await session.commit()
            lock = can_request(self._store.current)
            items = (
                {
                    item_id
                    for item_id, logins in (await requesters_by_item(session, lock=lock)).items()
                    if person.login in logins
                }
                if every_book
                else set()
            )
        wanted = {item_id: {tag} for item_id in items | heard}
        if not wanted:
            return
        run = await add_tags(target, wanted)
        if not run.failed:
            return
        if every_book:
            raise IntegrationError(
                f"{len(run.failed)} Bücher ohne den Tag „{tag}“, das Konto bleibt, wie es ist"
            )
        logger.warning(
            "Audiobookshelf: %d heard items of %s without the tag „%s“, next run tries again",
            len(run.failed),
            person.login,
            tag,
        )

    async def _note(self, user_id: int, tag: str | None, account_id: str | None) -> None:
        async with self._sessions() as session:
            user = await session.get(User, user_id)
            if user is None:
                return
            user.abs_limited_tag = tag
            user.abs_limited_account = account_id if tag is not None else None
            await session.commit()

    async def _remember(
        self,
        person: _Person,
        account: AbsUser | None,
        tag: str | None,
        change: TagAccess | None,
        *,
        limiting: bool,
    ) -> None:
        """Keep ``users.abs_limited_tag`` and ``abs_limited_account`` and write the change into
        the history."""
        async with self._sessions() as session:
            user = await session.get(User, person.id)
            if user is None:
                return
            user.abs_limited_tag = tag
            user.abs_limited_account = account.id if tag is not None and account else None
            if account is not None and change is not None:
                name = account.username or account.id
                shown = ", ".join(f"„{other}“" for other in change.tags)
                if limiting:
                    message = f"Audiobookshelf-Konto {name} sieht nur Bücher mit {shown}"
                elif change.all_tags:
                    message = f"Audiobookshelf-Konto {name} sieht wieder alle Bücher"
                else:
                    message = (
                        f"AudioARR schränkt das Audiobookshelf-Konto {name} nicht mehr ein, "
                        f"es sieht die Bücher mit {shown}"
                    )
                record(
                    session,
                    "user.abs_limited" if limiting else "user.abs_freed",
                    message,
                    actor=f"job:{USERS_LIMIT_ABS}",
                    data={"login": person.login, "abs_user_id": account.id},
                )
            await session.commit()


def _linked(people: list[_Person]) -> int:
    return sum(1 for person in people if person.abs_user_id)


def _sees_less(account: AbsUser, change: TagAccess | None, person: _Person, tag: str) -> bool:
    """``change`` hides books the account sees now: every book of the person needs ``tag``
    first. Not so when an admin limited the account and the tag only joins theirs."""
    return change is not None and (
        account.access_all_tags or (person.limited_tag is not None and person.limited_tag != tag)
    )


def _ours(settings: AudiobookshelfSettings, person: _Person) -> tuple[str, ...]:
    """The tags AudioARR counts as its own in the permission of the account it limited: the
    one it noted, and the text it limits to now, which may have reached Audiobookshelf while
    the note did not (``_set``)."""
    if person.limited_tag is None:
        return ()
    return (person.limited_tag, tag_text(settings.requester_tag, person.login))


def _sure(person: _Person, account: AbsUser) -> bool:
    """The link of ``person`` to ``account`` is sure (``core/library/abs_access.py``)."""
    return sure_link(
        account,
        person.login,
        manual=person.manual,
        limited_before=person.limited_tag is not None and person.limited_account == account.id,
    )


def _failed(failed: list[str], person: _Person, exc: IntegrationError) -> bool:
    """Note that the account of ``person`` failed. ``True`` when Audiobookshelf cannot be
    reached and the run stops."""
    logger.warning("Audiobookshelf account of %s: %s", person.login, exc)
    failed.append(person.login)
    return isinstance(exc, IntegrationUnavailableError)
