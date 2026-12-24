"""Search, follow and file e-book requests (``core/ebooks``, ``docs/ebooks.md``).

``ebooks.search`` searches one request and takes the release that is surely the book.
``ebooks.check`` runs every minute: it files finished downloads, lets go of failed ones,
removes the download of a withdrawn request and queues the next search of those still open.
The downloads themselves are polled with all others (``downloads.poll``).

An e-book in its folder is not told to the people who asked for it before Audiobookshelf shows
it: ``ebooks.check`` asks for a scan of the library chosen for e-books, waits for the entry, gives
it the tags of its people and then writes ``ebook.available``, which becomes their message with
the link. Without such a library they are told right away. ``ebooks.links`` keeps the entries
current: another library, a folder moved by hand, an entry removed.
"""

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from contextlib import aclosing
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import (
    Adapters,
    NotConfiguredError,
    download_client_for,
    search_settings,
)
from audioarr.core.blocklist import block_download
from audioarr.core.crypto import SecretCipher
from audioarr.core.downloads import (
    ACTIVE_STAGES,
    COMPLETE_STAGES,
    FOUND_WAITING,
    SABNZBD,
    GrabError,
    client_setup,
    release_protocol,
)
from audioarr.core.ebooks.covers import EbookCovers, cover_book
from audioarr.core.ebooks.filing import BookFacts, FiledEbook, FilingError, file_ebook
from audioarr.core.ebooks.folder import folder_problem
from audioarr.core.ebooks.people import ebook_event, readers
from audioarr.core.ebooks.releases import find_releases, grab_release, sure_release
from audioarr.core.ebooks.requests import OPEN_STATUSES
from audioarr.core.library.request_tags import tag_text
from audioarr.core.mam import MamGuard
from audioarr.core.search import SearchBudget, SearchLimitReachedError
from audioarr.core.settings import AppSettings, SettingsStore
from audioarr.db.base import utcnow
from audioarr.db.models import Download, DownloadStage, EbookRequest, EbookStatus, Release
from audioarr.integrations.base import (
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationUnavailableError,
)
from audioarr.integrations.indexers.base import DownloadProtocol
from audioarr.integrations.library.base import normalize_rel_path
from audioarr.jobs.kinds import EBOOK_LINKS, queue_request_tags
from audioarr.jobs.queue import JobQueue
from audioarr.jobs.registry import JobContext, JobRegistry, JobResult, RetryLater
from audioarr.jobs.request_tags import add_tags

logger = logging.getLogger(__name__)

EBOOK_SEARCH = "ebooks.search"
EBOOK_CHECK = "ebooks.check"
SEARCH_AGAIN_AFTER = timedelta(hours=6)
"""How often a request that found nothing is searched again."""
SEARCHES_PER_CHECK = 5
"""At most so many searches are queued per run of ``ebooks.check``."""
SCAN_AGAIN_AFTER = timedelta(minutes=4)
"""How often Audiobookshelf is asked to scan while it does not show an e-book. It drops a
request that comes while a scan is running."""
SHOWN_GIVE_UP = timedelta(minutes=15)
"""After this long the people are told without a link, and an admin why there is none."""
ANSWER_GIVE_UP = timedelta(days=1)
"""The same while Audiobookshelf does not answer at all."""
LINKS_EVERY = timedelta(hours=6)
COVERS_PER_CHECK = 50
NOT_SHOWN = (
    "Audiobookshelf zeigt das E-Book nicht. Stimmt die Bibliothek in den Einstellungen unter "
    "E-Books, und sind dort E-Books erlaubt?"
)


async def queue_ebook_search(
    queue: JobQueue, ids: Sequence[int], *, session: AsyncSession | None = None
) -> None:
    """Search these requests soon. A request whose search is queued is not queued twice."""
    for request_id in ids:
        await queue.enqueue(
            EBOOK_SEARCH,
            {"request_id": request_id},
            dedupe_key=f"{EBOOK_SEARCH}:{request_id}",
            session=session,
        )


def download_folders(settings: AppSettings) -> list[str]:
    """The category folders of the download clients as AudioARR sees them."""
    folders = []
    for client_settings in (settings.qbittorrent, settings.sabnzbd):
        setup = client_setup(client_settings)
        if setup.save_path:
            folders.append(setup.local(setup.save_path))
    return folders


def ebook_folder_problem(settings: AppSettings) -> str | None:
    return folder_problem(settings.ebooks.folder, settings.library.root, download_folders(settings))


def ebook_library(settings: AppSettings) -> str | None:
    """The library of Audiobookshelf that shows the e-books, ``None`` without one."""
    server = settings.audiobookshelf
    if not server.url or server.token is None:
        return None
    return settings.ebooks.abs_library_id or None


def shown_item(shown: Mapping[str, str], path: str | None) -> str | None:
    """The entry of an e-book filed at ``path`` among those Audiobookshelf shows
    (``LibraryTarget.list_ebooks``). Its library may start further up than the e-book folder;
    then only an entry that is the only one with this ending counts."""
    if not path:
        return None
    folder = normalize_rel_path(str(PurePosixPath(path.replace("\\", "/")).parent))
    if folder in shown:
        return shown[folder]
    below = [item_id for rel_path, item_id in shown.items() if rel_path.endswith(f"/{folder}")]
    return below[0] if len(below) == 1 else None


class EbookJobs:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        adapters: Callable[[], Adapters],
        cipher: SecretCipher,
        budget: SearchBudget,
        queue: JobQueue,
        mam: MamGuard | None = None,
        covers: Callable[[], EbookCovers] | None = None,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._adapters = adapters
        self._cipher = cipher
        self._budget = budget
        self._queue = queue
        self._mam = mam
        self._covers = covers
        self._scan_asked: datetime | None = None

    def register(self, registry: JobRegistry) -> None:
        registry.register(EBOOK_SEARCH, self.search, max_attempts=4, concurrency=1)
        registry.register(EBOOK_CHECK, self.check, max_attempts=1, concurrency=1)
        registry.register(EBOOK_LINKS, self.links, max_attempts=2, concurrency=1)
        registry.add_recurring(EBOOK_CHECK, EBOOK_CHECK, every=timedelta(minutes=1))
        registry.add_recurring(EBOOK_LINKS, EBOOK_LINKS, every=LINKS_EVERY, run_at_start=True)

    async def search(self, context: JobContext) -> JobResult:
        request_id = int(context.payload["request_id"])
        settings = self._store.current
        if not settings.ebooks.enabled:
            return {"skipped": "off"}
        if self._budget.blocked() is not None:
            return {"skipped": "indexer blocked"}
        await self._budget.pace()
        async with self._sessions() as session:
            request = await session.get(EbookRequest, request_id)
            if request is None or request.status not in (
                EbookStatus.SEARCHING,
                EbookStatus.NOT_FOUND,
            ):
                return {"skipped": True}
            try:
                self._budget.take(settings.search.max_searches_per_hour)
            except SearchLimitReachedError as exc:
                raise RetryLater(timedelta(seconds=exc.retry_after_seconds), str(exc)) from None
            try:
                async with aclosing(self._adapters().indexer(search_settings(settings))) as indexer:
                    releases = await find_releases(session, request, indexer, cipher=self._cipher)
            except NotConfiguredError as exc:
                request.status_message = f"Wartet: {exc}"
                request.searched_at = utcnow()
                await session.commit()
                return {"skipped": "not configured"}
            except IntegrationRateLimitError as exc:
                wait = self._budget.note_blocked(exc)
                await session.rollback()
                raise RetryLater(wait, str(exc)) from None
            except IntegrationError as exc:
                await session.rollback()
                await self._note(session, request_id, str(exc))
                raise
            # Withdrawn or decided while the indexers answered: it stays so.
            await session.commit()
            await session.refresh(request)
            if request.status not in (EbookStatus.SEARCHING, EbookStatus.NOT_FOUND):
                return {"skipped": "closed"}
            best = sure_release(releases)
            if best is None:
                request.status = EbookStatus.NOT_FOUND
                request.status_message = (
                    "Treffer gefunden, aber keiner ist sicher das Buch"
                    if any(not release.rejections for release in releases)
                    else "Noch kein passendes E-Book gefunden"
                )
                await session.commit()
                return {"found": len(releases), "grabbed": False}
            grabbed = await self._grab(session, request, best, settings)
            return {"found": len(releases), "grabbed": grabbed}

    async def _grab(
        self,
        session: AsyncSession,
        request: EbookRequest,
        release: Release,
        settings: AppSettings,
    ) -> bool:
        try:
            client, client_settings = download_client_for(
                self._adapters(), settings, release_protocol(release)
            )
            async with aclosing(client):
                await grab_release(
                    session,
                    request,
                    release,
                    client,
                    cipher=self._cipher,
                    client_settings=client_settings,
                    download_settings=settings.downloads,
                    library_root=settings.library.root,
                    mam=self._mam,
                    automatic=True,
                )
        except (GrabError, NotConfiguredError, IntegrationError) as exc:
            request_id = request.id
            await session.rollback()
            await self._note(session, request_id, f"{FOUND_WAITING}{exc}", EbookStatus.NOT_FOUND)
            return False
        await session.commit()
        return True

    async def _note(
        self,
        session: AsyncSession,
        request_id: int,
        message: str,
        status: EbookStatus | None = None,
    ) -> None:
        request = await session.get(EbookRequest, request_id)
        if request is None or request.status not in (
            EbookStatus.SEARCHING,
            EbookStatus.NOT_FOUND,
        ):
            return
        request.status_message = message
        request.searched_at = utcnow()
        if status is not None:
            request.status = status
        await session.commit()

    # --- the minute run --------------------------------------------------------------------

    async def check(self, context: JobContext) -> JobResult:
        settings = self._store.current
        async with self._sessions() as session:
            filed, failed = await self._follow(session, settings)
            told = await self._announce(session, settings)
            removed = await self._remove_withdrawn(session, settings)
            due: list[int] = []
            if settings.ebooks.enabled:
                due = list(
                    await session.scalars(
                        select(EbookRequest.id)
                        .where(
                            EbookRequest.status.in_((EbookStatus.SEARCHING, EbookStatus.NOT_FOUND)),
                            or_(
                                EbookRequest.searched_at.is_(None),
                                EbookRequest.searched_at < utcnow() - SEARCH_AGAIN_AFTER,
                            ),
                        )
                        .order_by(EbookRequest.searched_at.asc().nulls_first(), EbookRequest.id)
                        .limit(SEARCHES_PER_CHECK)
                    )
                )
        await queue_ebook_search(self._queue, due)
        if settings.ebooks.portrait_covers:
            await self._find_covers()
        return {
            "filed": filed,
            "failed": failed,
            "told": told,
            "removed": removed,
            "queued": len(due),
        }

    async def _follow(self, session: AsyncSession, settings: AppSettings) -> tuple[int, int]:
        rows = list(
            await session.scalars(
                select(EbookRequest)
                .where(EbookRequest.status == EbookStatus.DOWNLOADING)
                .order_by(EbookRequest.id)
            )
        )
        filed = failed = 0
        for request in rows:
            download = (
                await session.get(Download, request.download_id) if request.download_id else None
            )
            stage = download.stage if download else None
            gone = stage in (DownloadStage.MISSING, DownloadStage.REMOVED)
            # Complete, or gone from the client after it was complete: the files may be there.
            if download is not None and (
                stage in COMPLETE_STAGES or (gone and download.completed_at is not None)
            ):
                try:
                    result = await self._file(request, download, settings)
                except (FilingError, OSError) as exc:
                    request.status = EbookStatus.FAILED
                    request.status_message = str(exc)
                    await ebook_event(
                        session, "ebook.failed", f"E-Book nicht abgelegt: {exc}", request
                    )
                    failed += 1
                else:
                    request.status = EbookStatus.DONE
                    request.status_message = None
                    request.path = result.path
                    request.file_format = result.file_format
                    request.done_at = utcnow()
                    await ebook_event(
                        session, "ebook.done", f"E-Book ist da: {request.title}", request
                    )
                    filed += 1
            elif download is not None and stage is DownloadStage.ERROR:
                request.status_message = (
                    f"Der Download-Client meldet einen Fehler: {download.error}"
                )
            elif download is None or stage not in ACTIVE_STAGES:
                if download is not None and stage is DownloadStage.MISSING:
                    await block_download(
                        session, download, "Der Download verschwand aus dem Client"
                    )
                request.status = EbookStatus.NOT_FOUND
                request.status_message = "Der Download ist fehlgeschlagen, es wird weiter gesucht"
                request.download_id = None
                request.searched_at = None
                await ebook_event(
                    session,
                    "ebook.failed",
                    f"E-Book-Download fehlgeschlagen: {request.title}",
                    request,
                )
                failed += 1
            await session.commit()
        return filed, failed

    async def _file(
        self, request: EbookRequest, download: Download, settings: AppSettings
    ) -> FiledEbook:
        problem = ebook_folder_problem(settings)
        if problem is not None:
            raise FilingError(problem)
        setup = client_setup(
            settings.sabnzbd if download.client == SABNZBD else settings.qbittorrent
        )
        reported = download.content_path or download.save_path
        if not reported:
            raise FilingError("Der Download-Client nennt keinen Pfad")
        facts = BookFacts(
            title=request.title,
            authors=list(request.authors),
            series=request.series,
            series_position=request.series_position,
            language=request.language.value,
            year=request.year,
        )
        return await asyncio.to_thread(
            file_ebook,
            Path(setup.local(reported)),
            Path(settings.ebooks.folder),
            facts,
            settings.library,
        )

    async def _find_covers(self) -> None:
        """Upright covers for requests without one, the newest first."""
        if self._covers is None:
            return
        async with self._sessions() as session:
            rows = list(
                await session.scalars(
                    select(EbookRequest)
                    .where(
                        EbookRequest.portrait_url.is_(None),
                        EbookRequest.status.in_(OPEN_STATUSES | {EbookStatus.DONE}),
                    )
                    .order_by(EbookRequest.id.desc())
                    .limit(COVERS_PER_CHECK)
                )
            )
            books = {
                row.id: cover_book(row.title, row.authors, row.language, row.series) for row in rows
            }
        if not books:
            return
        answer = await self._covers().find(list(books.values()))
        found = {
            request_id: url
            for request_id, url in zip(books, answer.urls, strict=True)
            if url is not None
        }
        if not found:
            return
        async with self._sessions() as session:
            for request_id, url in found.items():
                request = await session.get(EbookRequest, request_id)
                if request is not None:
                    request.portrait_url = url
            await session.commit()

    async def _announce(self, session: AsyncSession, settings: AppSettings) -> int:
        """Tell the people of each finished e-book that they can read it, once Audiobookshelf
        shows it (module docstring)."""
        rows = list(
            await session.scalars(
                select(EbookRequest)
                .where(EbookRequest.status == EbookStatus.DONE, EbookRequest.ready_at.is_(None))
                .order_by(EbookRequest.id)
            )
        )
        if not rows:
            return 0
        now = utcnow()
        library_id = ebook_library(settings)
        found: dict[int, str] = {}
        give_up = SHOWN_GIVE_UP
        if library_id is not None:
            try:
                found = await self._find(rows, library_id, settings, now)
            except IntegrationUnavailableError as exc:
                logger.warning("Finished e-books wait for Audiobookshelf: %s", exc)
                give_up = ANSWER_GIVE_UP
            except IntegrationError as exc:
                logger.warning("Finished e-books are not found in Audiobookshelf: %s", exc)
        tagged = await self._tag(session, rows, found, settings)
        told = 0
        for request in rows:
            waited = now - (request.done_at or now)
            item_id = found.get(request.id)
            ready = library_id is None or (item_id is not None and tagged)
            if not ready and waited < give_up:
                continue
            if item_id is not None:
                request.abs_item_id = item_id
            elif library_id is not None:
                request.status_message = NOT_SHOWN
            request.ready_at = now
            await ebook_event(
                session, "ebook.available", f"E-Book kann gelesen werden: {request.title}", request
            )
            told += 1
        await session.commit()
        return told

    async def _find(
        self,
        rows: Sequence[EbookRequest],
        library_id: str,
        settings: AppSettings,
        now: datetime,
    ) -> dict[int, str]:
        """The entries of these e-books in Audiobookshelf, by request. Asks for a scan while
        one is missing."""
        async with aclosing(self._adapters().library_target(settings.audiobookshelf)) as target:
            shown = await target.list_ebooks(library_id)
            found = {
                request.id: item_id
                for request in rows
                if (item_id := shown_item(shown, request.path)) is not None
            }
            asked = self._scan_asked
            fresh = any(
                request.id not in found and (asked is None or (request.done_at or now) > asked)
                for request in rows
            )
            due = asked is None or now - asked >= SCAN_AGAIN_AFTER
            if fresh or (due and len(found) < len(rows)):
                self._scan_asked = now
                try:
                    await target.scan(library_id)
                except IntegrationError as exc:
                    # Its watcher or its own schedule may find the file all the same.
                    logger.warning("Audiobookshelf did not take the request to scan: %s", exc)
        return found

    async def _tag(
        self,
        session: AsyncSession,
        rows: Sequence[EbookRequest],
        found: Mapping[int, str],
        settings: AppSettings,
    ) -> bool:
        """Give the entries the tags of their people, so an account that shows only the own
        books shows this one when the message arrives. ``False``: not all of them got theirs."""
        server = settings.audiobookshelf
        if not found or not server.tag_requesters:
            return True
        people = await readers(session, [request for request in rows if request.id in found])
        wanted: dict[str, set[str]] = {}
        for request_id, logins in people.items():
            tags = {tag_text(server.requester_tag, login) for login in logins}
            wanted.setdefault(found[request_id], set()).update(tags)
        if not wanted:
            return True
        try:
            async with aclosing(self._adapters().library_tags(server)) as target:
                return not (await add_tags(target, wanted)).failed
        except IntegrationError as exc:
            logger.warning("Audiobookshelf: finished e-books without their tags: %s", exc)
            return False

    async def links(self, context: JobContext) -> JobResult:
        """Find the entry of every finished e-book in Audiobookshelf again."""
        if self._covers is not None:
            await self._covers().prune()
        settings = self._store.current
        async with self._sessions() as session:
            rows = list(
                await session.scalars(
                    select(EbookRequest).where(EbookRequest.status == EbookStatus.DONE)
                )
            )
            if not rows:
                return {"ebooks": 0}
            library_id = ebook_library(settings)
            shown: dict[str, str] = {}
            if library_id is not None:
                target = self._adapters().library_target(settings.audiobookshelf)
                async with aclosing(target):
                    shown = await target.list_ebooks(library_id)
            changed = 0
            for request in rows:
                item_id = shown_item(shown, request.path)
                if item_id is not None and request.status_message == NOT_SHOWN:
                    request.status_message = None
                if item_id != request.abs_item_id:
                    request.abs_item_id = item_id
                    changed += 1
            if changed:
                await queue_request_tags(self._queue, session=session)
            await session.commit()
        return {"ebooks": len(rows), "changed": changed}

    async def _remove_withdrawn(self, session: AsyncSession, settings: AppSettings) -> int:
        """The incomplete download of a withdrawn request goes, like that of a cancelled wish.
        A complete one keeps seeding."""
        rows = list(
            await session.execute(
                select(Download)
                .join(EbookRequest, EbookRequest.download_id == Download.id)
                .where(
                    EbookRequest.status == EbookStatus.CANCELLED,
                    Download.removed_at.is_(None),
                    Download.stage.in_(ACTIVE_STAGES),
                )
            )
        )
        removed = 0
        for (download,) in rows:
            protocol = (
                DownloadProtocol.USENET if download.client == SABNZBD else DownloadProtocol.TORRENT
            )
            try:
                client, client_settings = download_client_for(self._adapters(), settings, protocol)
                async with aclosing(client):
                    await client.remove(
                        download.client_id or "",
                        category=client_setup(client_settings).category,
                        delete_files=True,
                    )
            except (NotConfiguredError, IntegrationError) as exc:
                logger.warning("Could not remove the download of a withdrawn e-book: %s", exc)
                continue
            download.stage = DownloadStage.REMOVED
            download.removed_at = utcnow()
            removed += 1
        await session.commit()
        return removed
