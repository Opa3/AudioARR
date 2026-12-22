"""The wish pipeline as jobs: search, pick, download, follow (AP-141, AP-045).

wish created ──> search.wish ──> best release sure? ──> grab ──> downloads.poll
                     │                  │ no                       │ complete
                     │                  └─> not_found, wait       └─> import job
                     └─ search.missing (recurring) searches open wishes again

A wish for an announced book is not searched before its release day (``core/release_days.py``):
it waits, and ``search.missing`` starts the search on that day.

A request waiting for approval is searched once beforehand if ``portal.auto_approve_sure_match``
is on: a sure enough release approves and downloads it (``core.auto_approval``), unless an
admin asked the person something meanwhile (``core/questions.py``).

A wish whose book finds no sure release also searches the same work in the fallback language
(the own one of whoever asked, else ``general.fallback_language``;
``core/language_fallback.py``). A release of that one turns the wish into a wish for the other
edition when it is downloaded.
"""

import logging
from collections.abc import Callable, Collection, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import (
    Adapters,
    NotConfiguredError,
    download_client_for,
    search_settings,
    usenet_active,
)
from audioarr.core.ai.service import AiError, AiService
from audioarr.core.auto_approval import (
    approve_for_match,
    sure_match,
    waiting_message,
    wants_presearch,
)
from audioarr.core.blocklist import MAX_FAILED_ATTEMPTS, failed_attempts
from audioarr.core.catalog import CatalogError
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import (
    ACTIVE_STAGES,
    CLIENT_NAMES,
    COMPLETE_STAGES,
    FOUND_WAITING,
    QBITTORRENT,
    SABNZBD,
    ClientSettings,
    GrabError,
    GrabLimitReachedError,
    SeedProtectionRefusal,
    grab,
    let_go_of_dead_downloads,
    poll_downloads,
    release_protocol,
)
from audioarr.core.hermes.follow import answering_login
from audioarr.core.history import record
from audioarr.core.language_fallback import (
    ADJECTIVE,
    back_to_preferred,
    fallback_for,
    fallback_obstacle,
    find_counterpart,
    languages_for,
    needs_lookup,
    remember_counterpart,
    suggestion_note,
)
from audioarr.core.mam import MamGuard
from audioarr.core.packs import covering_download
from audioarr.core.question_state import still_open
from audioarr.core.questions import (
    IN_LIBRARY_MESSAGE,
    in_library_pause,
    open_question,
    waits_for_answer,
)
from audioarr.core.release_days import WAITING_MESSAGE, days_until_release
from audioarr.core.search import (
    Asked,
    SearchBudget,
    SearchLimitReachedError,
    best_release,
    blocked_wait,
    load_book,
    load_wish,
    release_order,
    releases_for,
    search_fallback,
    search_wish,
)
from audioarr.core.seeding import OFFLINE_WARNING_AFTER, is_mam, unsatisfied_count
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.core.upgrades import UPGRADE_SEARCH_INTERVAL, done_before_search
from audioarr.core.wishes import refresh_parent, set_status
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    Download,
    DownloadStage,
    FallbackState,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import (
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)
from audioarr.integrations.download_clients.base import ConnectionStatus, DownloadClient
from audioarr.integrations.indexers.base import Indexer
from audioarr.integrations.metadata.base import MetadataProvider
from audioarr.jobs.importing import ImportRunner
from audioarr.jobs.kinds import POLL_DOWNLOADS, SEARCH_MISSING, SEARCH_WISH, queue_search
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult, RetryLater

logger = logging.getLogger(__name__)

__all__ = ["POLL_DOWNLOADS", "SEARCH_MISSING", "SEARCH_WISH", "ClientHealth", "WishPipeline"]

SEARCHABLE = frozenset({WishStatus.PENDING, WishStatus.NOT_FOUND, WishStatus.SEARCHING})
_SEARCHED_BEFOREHAND = SEARCHABLE | {WishStatus.AWAITING_APPROVAL}
"""What a search job finds a book wish in: also waiting for approval (``core.auto_approval``)."""
CLIENT_DOWN_NOTICE = timedelta(minutes=5)
"""After this long without the download client, downloading wishes say so."""


@dataclass(frozen=True)
class ClientHealth:
    """What the last look at a download client found. Kept in memory only."""

    client: str = QBITTORRENT
    """``downloads.client``."""
    reachable: bool = True
    error: str | None = None
    unreachable_since: datetime | None = None
    connection: ConnectionStatus = ConnectionStatus.UNKNOWN
    checked_at: datetime | None = None
    disconnected_since: datetime | None = None
    """qBittorrent is reachable but has no network since then (VPN down)."""
    offline_warned: bool = False
    """The warning about unsatisfied downloads while offline was recorded (UP-21)."""

    @property
    def offline_since(self) -> datetime | None:
        """Since when qBittorrent seeds nothing: not reachable or without network."""
        return self.unreachable_since if not self.reachable else self.disconnected_since


@dataclass(frozen=True)
class _Fallback:
    """What the fallback language means for one search of a wish."""

    book: Book | None = None
    """The same work in the fallback language, to be searched as well."""
    note: str | None = None
    """A sentence for the status of the wish."""


def _duration(span: timedelta) -> str:
    minutes = max(1, int(span.total_seconds() // 60))
    if minutes < 120:
        return f"{minutes} Minuten" if minutes != 1 else "1 Minute"
    return f"{minutes // 60} Stunden"


class WishPipeline:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Adapters,
        cipher: SecretCipher,
        budget: SearchBudget,
        queue: JobQueue,
        imports: ImportRunner | None = None,
        mam: MamGuard | None = None,
        clock: Callable[[], datetime] = utcnow,
        metadata: Callable[[], MetadataProvider] | None = None,
        ai: Callable[[], AiService | None] | None = None,
    ) -> None:
        """``imports``: runs the import of finished downloads. Without it they stay pending.
        ``mam``: protects the MyAnonamouse account before each download (UP-21).
        ``metadata`` and ``ai`` find the same work in the fallback language
        (``core/language_fallback.py``); without ``metadata`` no wish falls back, without
        ``ai`` only books with the same title in both languages do. Both are read late."""
        self._clock = clock
        self._mam = mam
        self._metadata = metadata
        self._ai = ai
        self.client_healths: dict[str, ClientHealth] = {
            QBITTORRENT: ClientHealth(client=QBITTORRENT)
        }
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._cipher = cipher
        self._budget = budget
        self._queue = queue
        self._imports = imports

    @property
    def client_health(self) -> ClientHealth:
        """qBittorrent's health, as ``GET /downloads/client`` has always shown it."""
        return self.client_healths.get(QBITTORRENT) or ClientHealth(client=QBITTORRENT)

    def register(self, registry: JobRegistry) -> None:
        registry.register(SEARCH_WISH, self.search_wish, max_attempts=4, concurrency=1)
        registry.register(SEARCH_MISSING, self.search_missing, max_attempts=1)
        registry.register(POLL_DOWNLOADS, self.poll_downloads, max_attempts=1, concurrency=1)
        registry.add_recurring(
            SEARCH_MISSING, SEARCH_MISSING, every=timedelta(minutes=30), run_at_start=True
        )
        registry.add_recurring(POLL_DOWNLOADS, POLL_DOWNLOADS, every=timedelta(minutes=1))

    async def enqueue_search(
        self,
        wish_ids: Sequence[int],
        *,
        session: AsyncSession | None = None,
        delay: timedelta | None = None,
    ) -> None:
        await queue_search(self._queue, wish_ids, session=session, delay=delay)

    # --- handlers --------------------------------------------------------------------------

    async def search_wish(self, context: JobContext) -> JobResult:
        wish_id = int(context.payload["wish_id"])
        if self._budget.blocked() is None:
            # Outside the session: no transaction stays open while waiting.
            await self._budget.pace()
        settings = self._store.current
        async with self._sessions() as session:
            wish = await load_wish(session, wish_id)
            if wish is None or wish.book_id is None:
                return {"skipped": True}
            # A request waiting for approval is searched once to approve it by itself
            # (core.auto_approval). It keeps waiting meanwhile; errors leave it as it is.
            presearch = wants_presearch(wish, settings)
            if wish.status not in SEARCHABLE and not presearch:
                return {"skipped": True}
            if (
                wish.preferred_book_id is not None
                and not presearch
                and await back_to_preferred(session, wish)
            ):
                # It took the fallback and that download failed: the wished book first again.
                await session.commit()
                wish = await load_wish(session, wish_id, fresh=True)
                if wish is None or wish.book_id is None:
                    return {"skipped": True}
            done = await done_before_search(session, wish)
            if done is not None:
                if await self._set(
                    session, wish, WishStatus.FULFILLED, done, only_from=_SEARCHED_BEFOREHAND
                ):
                    record(session, "wish.settled", done, wish_id=wish.id, book_id=wish.book_id)
                await session.commit()
                return {"skipped": "done", "reason": done}
            if not presearch:
                # Before the search, so that its release does not count as a hit again.
                await let_go_of_dead_downloads(session, wish)
            pack = await covering_download(session, wish, ACTIVE_STAGES)
            if pack is not None:
                if presearch:
                    return {"skipped": "pack", "download_id": pack.id}
                # Another volume downloads a pack with this one in it: no search of its own.
                message = f"Kommt mit dem Sammel-Release: {pack.name}"
                await self._set(session, wish, WishStatus.PENDING, message)
                await session.commit()
                return {"skipped": "pack", "download_id": pack.id}
            if not presearch:
                # The book is in the library in another form: the person decides first.
                paused = await self._pause_for_answer(session, wish, settings)
                if paused is not None:
                    return {"skipped": "asked", "question_id": paused}
            days = days_until_release(wish.book, utcnow().date())
            if days is not None:
                # Not out yet: no tracker can have it. ``search.missing`` starts on the day.
                if not presearch:
                    await self._set(session, wish, WishStatus.PENDING, WAITING_MESSAGE)
                    await session.commit()
                return {"skipped": "announced", "days": days}
            if not presearch and not await self._set(
                session, wish, WishStatus.SEARCHING, "Sucht bei Prowlarr"
            ):
                # Withdrawn, cancelled or taken back meanwhile: it stays so.
                return {"skipped": str(await self._status_now(session, wish) or "gone")}
            await session.commit()

            fallback = _Fallback()
            asked: Asked = {}
            try:
                async with aclosing(self._adapters.indexer(search_settings(settings))) as indexer:
                    releases = await search_wish(
                        session,
                        wish,
                        indexer,
                        cipher=self._cipher,
                        settings=settings.search,
                        budget=self._budget,
                        usenet=usenet_active(settings),
                        # A pack is never approved by itself: no search that costs for it.
                        pack_search=not presearch,
                        asked=asked,
                        free_upgrades=settings.upgrades.only_free,
                    )
                    await session.commit()
                    wished = releases_for(releases, wish, wish.book_id)
                    if not presearch and best_release(wished) is None:
                        fallback, releases = await self._search_fallback(
                            session, wish, indexer, releases, asked
                        )
            except NotConfiguredError as exc:
                if presearch:
                    return {"skipped": "not configured"}
                if await self._set(session, wish, WishStatus.PENDING, f"Wartet: {exc}"):
                    await session.commit()
                return {"skipped": "not configured"}
            except SearchLimitReachedError as exc:
                if not presearch and await self._set(
                    session, wish, WishStatus.PENDING, "Wartet auf die Suchgrenze"
                ):
                    await session.commit()
                raise RetryLater(timedelta(seconds=exc.retry_after_seconds + 1)) from None
            except IntegrationRateLimitError as exc:
                # Prowlarr has the indexer disabled after failures or at its query limit. Asking
                # again earlier only gets the same answer, so the search waits as long as it says.
                # The other searches wait as well without asking (SearchBudget.blocked).
                wait = blocked_wait(exc.retry_after)
                await session.rollback()
                reloaded = None if presearch else await session.get(Wish, wish_id)
                if reloaded is not None and await self._set(
                    session,
                    reloaded,
                    WishStatus.PENDING,
                    f"{exc} Neuer Versuch in {_duration(wait)}.",
                ):
                    await session.commit()
                raise RetryLater(wait + timedelta(seconds=5), "indexer blocked") from None
            except IntegrationError as exc:
                await session.rollback()
                reloaded = None if presearch else await session.get(Wish, wish_id)
                if reloaded is not None and await self._set(
                    session, reloaded, WishStatus.NOT_FOUND, f"Suche fehlgeschlagen: {exc}"
                ):
                    await session.commit()
                raise
            await session.commit()

            if presearch:
                # Someone may have approved, rejected or withdrawn it during the search.
                try:
                    await session.refresh(wish, ["status", "status_message"])
                except InvalidRequestError:
                    return {"skipped": "gone"}
                if wish.status is WishStatus.AWAITING_APPROVAL:
                    wished = releases_for(releases, wish, wish.book_id)
                    return await self._approve_for_match(session, wish, wished)
                if wish.status not in SEARCHABLE:
                    return {"skipped": str(wish.status)}
                # Approved meanwhile: its own search was folded into this one (dedupe key). As
                # after any approval, a book in the library in another form waits for the person.
                paused = await self._pause_for_answer(session, wish, settings)
                if paused is not None:
                    return {"skipped": "asked", "question_id": paused}
            else:
                now_status = await self._status_now(session, wish)
                if now_status not in SEARCHABLE:
                    # Withdrawn or cancelled during the search: it stays so.
                    return {"skipped": str(now_status or "gone")}

            # Hits of the wished book first, then those of the same work in the fallback language.
            wished = releases_for(releases, wish, wish.book_id)
            other = (
                releases_for(releases, wish, fallback.book.id) if fallback.book is not None else []
            )
            accepted = [release for release in wished if not release.rejections]
            best = self._best(wished)
            if best is None and not accepted:
                # Possible hits of the wished book are for a person to judge first.
                best = self._best(other)
            if best is not None and settings.search.automatic:
                failures = await failed_attempts(session, wish.id)
                if failures >= MAX_FAILED_ATTEMPTS:
                    await self._set(
                        session,
                        wish,
                        WishStatus.NEEDS_ATTENTION,
                        f"{failures} Releases sind fehlgeschlagen und gesperrt. "
                        "Bitte das nächste Release von Hand auswählen.",
                    )
                    await session.commit()
                    return {"status": "needs_attention", "failed_attempts": failures}
                return await self._grab(session, wish, best)
            if best is not None and best in other and fallback.book is not None:
                message = (
                    f"Passendes Release der {ADJECTIVE[fallback.book.language]}n Ausgabe "
                    f"„{fallback.book.title}“ gefunden, automatisches Laden ist aus"
                )
            elif best is not None:
                message = "Passendes Release gefunden, automatisches Laden ist aus"
            elif accepted:
                message = (
                    f"{len(accepted)} mögliche Treffer, keiner sicher zugeordnet. "
                    "Bitte von Hand auswählen."
                )
            else:
                message = "Kein passendes Release gefunden, es wird später erneut gesucht"
            if fallback.note is not None and best is None:
                message = f"{message.rstrip('.')}. {fallback.note}"
            if await self._set(session, wish, WishStatus.NOT_FOUND, message) and not accepted:
                # The counterpart the search just found may be in the library: ask now, and
                # wait for the answer instead of searching again later.
                paused = await self._pause_for_answer(session, wish, settings)
                if paused is not None:
                    return {
                        "releases": len(releases),
                        "accepted": 0,
                        "asked": paused,
                    }
            await session.commit()
            return {"releases": len(releases), "accepted": len(accepted)}

    async def _pause_for_answer(
        self, session: AsyncSession, wish: Wish, settings: AppSettings
    ) -> int | None:
        """Ask ``in_library`` if the book is in the library in another form, and let the
        search wait for the answer (``core/questions.py``): status ``pending`` with
        ``IN_LIBRARY_MESSAGE``. Commits then and returns the id of the question.
        ``search.missing`` leaves the wish out while the question waits (``waits_for_answer``)
        instead of picking it again and again before the others. ``None``: nothing to wait
        for, nothing committed."""
        question = await in_library_pause(
            session,
            wish,
            ask=settings.portal.ask_automatically,
            now=utcnow(),
            agent=answering_login(settings.hermes),
        )
        if question is None:
            return None
        await self._set(session, wish, WishStatus.PENDING, IN_LIBRARY_MESSAGE)
        await session.commit()
        return question.id

    def _mam_ratio_low(self) -> bool:
        return self._mam is not None and self._mam.ratio_low()

    def _best(self, releases: Sequence[Release]) -> Release | None:
        """The release to download without asking, among the hits of one book."""
        best = best_release(releases)
        if best is not None and is_mam(best) and not best.freeleech and self._mam_ratio_low():
            # Ratio below the minimum (UP-21): a release that costs no ratio goes first,
            # freeleech or from Usenet.
            cheap = [item for item in releases if item.freeleech or not is_mam(item)]
            best = best_release(cheap) or best
        return best

    async def _search_fallback(
        self,
        session: AsyncSession,
        wish: Wish,
        indexer: Indexer,
        releases: list[Release],
        asked: Asked,
    ) -> tuple[_Fallback, list[Release]]:
        """The wished book has no sure release: look for the same work in the fallback
        language. Never fails the search of the wish: what goes wrong here is tried again with
        the next search."""
        settings = self._store.current
        wish_id = wish.id
        try:
            book, note = await self._counterpart(session, wish)
            if book is None:
                return _Fallback(note=note), releases
            releases = await search_fallback(
                session,
                wish,
                book,
                indexer,
                cipher=self._cipher,
                settings=settings.search,
                budget=self._budget,
                usenet=usenet_active(settings),
                asked=asked,
            )
            await session.commit()
        except (SearchLimitReachedError, IntegrationError, AiError, CatalogError) as exc:
            logger.info("Fallback language of wish %s not searched: %s", wish_id, exc)
            # The rollback expires every loaded object: read the wish and its hits again.
            await session.rollback()
            await load_wish(session, wish_id, fresh=True)
            stored = await session.scalars(select(Release).where(Release.wish_id == wish_id))
            return _Fallback(), sorted(stored, key=release_order)
        edition = f"die {ADJECTIVE[book.language]} Ausgabe „{book.title}“"
        found = releases_for(releases, wish, book.id)
        if best_release(found) is not None:
            note = f"Für {edition} gibt es ein passendes Release."
        elif any(not item.rejections for item in found):
            note = f"Für {edition} gibt es mögliche Treffer, keiner sicher zugeordnet."
        else:
            note = f"Auch {edition} wurde nicht gefunden."
        return _Fallback(book=book, note=note), releases

    async def _counterpart(
        self, session: AsyncSession, wish: Wish
    ) -> tuple[Book | None, str | None]:
        """The book to search as well, or a note for the status of the wish. Looks the
        counterpart up when the wish does not know it yet."""
        settings = self._store.current
        now = self._clock()
        languages = await languages_for(session, settings.general, wish.requested_by)
        language = fallback_for(wish, languages, now.date())
        book = wish.book
        if language is None or book is None or self._metadata is None:
            return None, None
        known = (
            await session.get(Book, wish.fallback_book_id)
            if wish.fallback_book_id is not None
            else None
        )
        if known is not None and known.language is not language:
            # Found for another fallback language than the one set now.
            wish.fallback_book_id = None
            wish.fallback_state = None
            known = None
        if needs_lookup(wish, now):
            ai = self._ai() if self._ai is not None else None
            # Outside a transaction: Audible and the language model can take a while.
            await session.commit()
            counterpart = await find_counterpart(
                book, language, self._metadata(), ai, wish_id=wish.id
            )
            known = await remember_counterpart(session, wish, counterpart, now=now)
            await session.commit()
        if known is None:
            return None, None
        if wish.fallback_state is FallbackState.SUGGESTED:
            return None, suggestion_note(known)
        if wish.fallback_state is not FallbackState.READY:
            return None, None
        obstacle = await fallback_obstacle(session, wish, known)
        if obstacle is not None:
            return None, obstacle
        return await load_book(session, known.id), None

    async def _approve_for_match(
        self, session: AsyncSession, wish: Wish, releases: Sequence[Release]
    ) -> JobResult:
        """After the pre-search: approve and download, or leave the wish to an admin."""
        settings = self._store.current
        portal = settings.portal
        match = sure_match(releases, portal)
        if match is not None and is_mam(match) and not match.freeleech and self._mam_ratio_low():
            # Ratio below the minimum (UP-21): as in the usual search, cheap releases first.
            cheap = [item for item in releases if item.freeleech or not is_mam(item)]
            match = sure_match(cheap, portal) or match
        if match is None:
            wish.status_message = waiting_message(releases, portal)
            await session.commit()
            return {"approved": False, "releases": len(releases)}
        question = await open_question(session, wish.id)
        if question is not None and still_open(question, wish, today=utcnow().date()):
            # An admin asked the person (core/questions.py): their answer decides, not the hit.
            return {"approved": False, "asked": question.id}
        await approve_for_match(session, wish, match, portal)
        # Approved, so it is searched now: as in the search, a book in the library in another
        # form waits for the person first.
        paused = await self._pause_for_answer(session, wish, settings)
        if paused is not None:
            return {"approved": True, "asked": paused}
        await session.commit()
        grabbed = await self._grab(session, wish, match)
        return {"approved": True, **(grabbed or {})}

    async def _status_now(self, session: AsyncSession, wish: Wish) -> WishStatus | None:
        """Read the status again: a person may have withdrawn, cancelled or taken back the
        wish while AudioARR worked on it, and that must not be overwritten (lost update).
        ``None``: the wish is gone."""
        try:
            await session.refresh(wish, ["status"])
        except InvalidRequestError:
            return None
        return wish.status

    async def _grab(self, session: AsyncSession, wish: Wish, release: Release) -> JobResult:
        settings = self._store.current
        wish_id, release_id = wish.id, release.id
        if await self._status_now(session, wish) not in SEARCHABLE:
            return {"grabbed": None, "reason": "withdrawn"}
        try:
            client, client_settings = download_client_for(
                self._adapters, settings, release_protocol(release)
            )
            async with aclosing(client):
                await grab(
                    session,
                    release,
                    wish,
                    client,
                    cipher=self._cipher,
                    client_settings=client_settings,
                    download_settings=settings.downloads,
                    automatic=True,
                    mam=self._mam,
                    library_root=settings.library.root,
                )
        except (GrabError, NotConfiguredError, IntegrationError) as exc:
            await session.rollback()
            # The rollback expired every loaded object: read the wish again.
            reloaded = await session.get(Wish, wish_id)
            if reloaded is not None:
                waits = SeedProtectionRefusal | GrabLimitReachedError | IntegrationUnavailableError
                if isinstance(exc, waits):
                    # Not the release's fault: the account needs time, today's limit is reached or
                    # the client is away. The next search tries again.
                    status, message = WishStatus.PENDING, f"{FOUND_WAITING}{exc}"
                else:
                    status = WishStatus.NOT_FOUND
                    message = f"Passendes Release gefunden, Download nicht möglich: {exc}"
                if await self._set(session, reloaded, status, message):
                    await session.commit()
            if isinstance(exc, IntegrationError):
                raise
            return {"grabbed": None, "reason": str(exc)}
        await session.commit()
        if wish.status is not WishStatus.DOWNLOADING:
            # Withdrawn while the client took the release: the download poll removes it.
            return {"grabbed": None, "reason": "withdrawn"}
        return {"grabbed": release_id}

    async def search_missing(self, _context: JobContext) -> JobResult:
        """Queue a search for open book wishes that were not searched for a while.

        Announced books (release date in the future) wait for their release day: the tracker
        cannot have them yet, and every search counts against its limits. Upgrade wishes are
        searched once a week (``UPGRADE_SEARCH_INTERVAL``).
        """
        if self._budget.blocked() is not None:
            # Prowlarr refuses searches for now; the wishes already waiting are enough.
            return {"queued": 0, "skipped": "indexer blocked"}
        current = self._store.current
        settings = current.search
        now = utcnow()
        cutoff = now - timedelta(hours=settings.interval_hours)
        upgrade_cutoff = now - UPGRADE_SEARCH_INTERVAL
        batch = max(1, settings.max_searches_per_hour // 2)
        due_open = (
            Wish.status.in_(SEARCHABLE)
            # A search that waits for the answer of a person is not due (core/questions.py).
            & ~waits_for_answer(agent=answering_login(current.hermes))
            & (
                (Wish.last_searched_at.is_(None))
                | (Wish.replaces_item_id.is_(None) & (Wish.last_searched_at < cutoff))
                | (Wish.last_searched_at < upgrade_cutoff)
            )
        )
        # Requests waiting for approval are pre-searched once (core.auto_approval), also those
        # from the watchlist and import lists, and those from before the switch was turned on.
        due_presearch = (
            (Wish.status == WishStatus.AWAITING_APPROVAL)
            & Wish.parent_id.is_(None)
            & Wish.replaces_item_id.is_(None)
            & Wish.last_searched_at.is_(None)
        )
        presearch_on = current.portal.auto_approve_sure_match and settings.automatic
        async with self._sessions() as session:
            due = list(
                await session.scalars(
                    select(Wish.id)
                    .join(Book, Book.id == Wish.book_id)
                    .where(
                        # SEARCHING too: a search cut off by a restart is picked up again.
                        # A search that is still running is not queued twice (dedupe key).
                        (due_open | due_presearch) if presearch_on else due_open,
                        Book.release_date.is_(None) | (Book.release_date <= now.date()),
                    )
                    .order_by(Wish.last_searched_at.is_not(None), Wish.last_searched_at, Wish.id)
                    .limit(batch)
                )
            )
        await self.enqueue_search(due)
        return {"queued": len(due)}

    async def poll_downloads(self, _context: JobContext) -> JobResult:
        """Look at every client that has downloads AudioARR follows, one after the other."""
        settings = self._store.current
        clients: tuple[tuple[str, ClientSettings], ...] = (
            (QBITTORRENT, settings.qbittorrent),
            (SABNZBD, settings.sabnzbd),
        )
        results: dict[str, JobResult] = {}
        for key, client_settings in clients:
            results[key] = await self._poll_client(key, client_settings)
        if results[SABNZBD] == {"tracked": 0}:
            # The answer as it was before Usenet, while nothing is downloaded from there.
            return results[QBITTORRENT]
        return results

    async def _poll_client(self, key: str, client_settings: ClientSettings) -> JobResult:
        settings = self._store.current
        async with self._sessions() as session:
            tracked = await session.scalar(
                select(Download.id)
                .where(
                    Download.client == key,
                    Download.removed_at.is_(None),
                    Download.stage.in_(ACTIVE_STAGES | COMPLETE_STAGES | {DownloadStage.ERROR}),
                )
                .limit(1)
            )
            if tracked is None:
                return {"tracked": 0}
            try:
                client: DownloadClient = (
                    self._adapters.usenet_client(settings.sabnzbd)
                    if key == SABNZBD
                    else self._adapters.download_client(settings.qbittorrent)
                )
            except NotConfiguredError:
                return {"skipped": "not configured"}
            now = self._clock()
            try:
                async with aclosing(client):
                    connection = await client.connection_status()
                    result = await poll_downloads(
                        session,
                        client,
                        client_settings=client_settings,
                        settings=settings.downloads,
                        mam=settings.myanonamouse,
                        connection=connection,
                        library_root=settings.library.root,
                        now=now,
                    )
            except IntegrationError as exc:
                await session.rollback()
                return await self._client_unreachable(session, key, str(exc), now)
            self._client_reachable(session, key, connection, now)
            await self._offline_warning(session, key, now)
            if self._imports is not None:
                # Same transaction: an import job row always has its queue job.
                await self._imports.enqueue(result.imports, session=session)
            await session.commit()

            search_again = list(
                await session.scalars(
                    select(Wish.id)
                    .join(Download, Download.wish_id == Wish.id)
                    .where(Download.id.in_(result.failed), Wish.status == WishStatus.NOT_FOUND)
                )
            )
            # A stuck download that was let go of may belong to no wish any more.
            search_again += await session.scalars(
                select(Wish.id).where(
                    Wish.id.in_(result.healed), Wish.status == WishStatus.NOT_FOUND
                )
            )
        await self.enqueue_search(sorted(set(search_again)))
        return {
            "updated": result.updated,
            "completed": len(result.completed),
            "failed": len(result.failed),
            "removed": len(result.removed),
            "unseen": len(result.unseen),
            "errors": len(result.errors),
            "healed": len(result.healed),
            "connection": connection.value,
        }

    def _health(self, key: str) -> ClientHealth:
        return self.client_healths.get(key) or ClientHealth(client=key)

    async def _client_unreachable(
        self, session: AsyncSession, key: str, error: str, now: datetime
    ) -> JobResult:
        """The client does not answer. Downloads keep their state; wishes say why they wait."""
        name = CLIENT_NAMES.get(key, key)
        before = self._health(key)
        since = now if before.reachable else (before.unreachable_since or now)
        if before.reachable:
            record(
                session,
                "download_client.unreachable",
                f"{name} ist nicht erreichbar: {error}",
                data={"client": key},
            )
        self.client_healths[key] = ClientHealth(
            client=key,
            reachable=False,
            error=error,
            unreachable_since=since,
            connection=before.connection,
            checked_at=now,
            offline_warned=before.offline_warned,
        )
        await self._offline_warning(session, key, now)
        if now - since >= CLIENT_DOWN_NOTICE:
            rows = await session.execute(
                select(Wish, Download)
                .join(Download, Download.wish_id == Wish.id)
                .where(
                    Wish.status == WishStatus.DOWNLOADING,
                    Download.client == key,
                    Download.removed_at.is_(None),
                    Download.stage.in_(ACTIVE_STAGES),
                )
            )
            for wish, download in rows:
                wish.status_message = (
                    f"Wartet: {name} ist seit {_duration(now - since)} nicht erreichbar. "
                    f"Letzter Stand {int(download.progress * 100)} %: {download.name}"
                )
        await session.commit()
        logger.warning("%s not reachable: %s", name, error)
        return {"unreachable": error, "since": since.isoformat()}

    def _client_reachable(
        self, session: AsyncSession, key: str, connection: ConnectionStatus, now: datetime
    ) -> None:
        name = CLIENT_NAMES.get(key, key)
        offline = (
            "keine Verbindung zum Netz (VPN getrennt?)"
            if key == QBITTORRENT
            else ("keine Verbindung zum News-Server")
        )
        before = self._health(key)
        if not before.reachable:
            down = now - (before.unreachable_since or now)
            record(
                session,
                "download_client.reachable",
                f"{name} ist wieder erreichbar (war {_duration(down)} nicht erreichbar)",
                data={"client": key},
            )
        if connection is ConnectionStatus.DISCONNECTED and before.connection is not connection:
            record(
                session,
                "download_client.disconnected",
                f"{name} hat {offline}",
                data={"connection": connection.value, "client": key},
            )
        elif (
            before.connection is ConnectionStatus.DISCONNECTED
            and connection is not before.connection
        ):
            reconnected = "zum Netz" if key == QBITTORRENT else "zum News-Server"
            record(
                session,
                "download_client.connected",
                f"{name} hat wieder Verbindung {reconnected}",
                data={"connection": connection.value, "client": key},
            )
        disconnected = connection is ConnectionStatus.DISCONNECTED
        disconnected_since = (before.disconnected_since or now) if disconnected else None
        self.client_healths[key] = ClientHealth(
            client=key,
            reachable=True,
            connection=connection,
            checked_at=now,
            disconnected_since=disconnected_since,
            offline_warned=before.offline_warned and disconnected,
        )

    async def _offline_warning(self, session: AsyncSession, key: str, now: datetime) -> None:
        """Warn once when qBittorrent seeds nothing for hours while downloads still need time.

        MyAnonamouse counts seed time from the announces it sees; while the VPN or qBittorrent
        is down, the 72 hours do not move on (UP-21). Usenet downloads are not seeded.
        """
        if key != QBITTORRENT:
            return
        health = self._health(key)
        since = health.offline_since
        if since is None or health.offline_warned or now - since < OFFLINE_WARNING_AFTER:
            return
        settings = self._store.current.myanonamouse
        waiting = await unsatisfied_count(session, settings, now)
        self.client_healths[key] = replace(health, offline_warned=True)
        if not waiting:
            return
        why = "nicht erreichbar" if not health.reachable else "ohne Netz (VPN getrennt?)"
        record(
            session,
            "seeding.offline",
            f"qBittorrent ist seit {_duration(now - since)} {why}. Downloads von MyAnonamouse "
            f"ohne ihre 72 Stunden: {waiting}. Ihre Seedzeit steht still, die Frist läuft weiter.",
            data={"downloads": waiting},
        )

    async def _set(
        self,
        session: AsyncSession,
        wish: Wish,
        status: WishStatus,
        message: str,
        *,
        only_from: Collection[WishStatus] = SEARCHABLE,
    ) -> bool:
        """Set the status of the wish while it still stands in ``only_from``, as one statement
        (``core.wishes.set_status``): a person who withdrew or cancelled it meanwhile is not
        overwritten. ``False``: not set, the wish stays as that person left it."""
        if not await set_status(session, wish, status, message, only_from=only_from):
            return False
        if wish.parent_id is not None:
            await refresh_parent(session, wish.parent_id)
        return True
