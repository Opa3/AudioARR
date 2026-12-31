"""Start downloads, follow them in the client and clean up after seeding (AP-051, AP-053).

AudioARR shares qBittorrent and SABnzbd with other applications. It only ever looks at its own
category and only at downloads it started itself (rows in ``downloads``). ``downloads.client``
names the client: ``qbittorrent`` for torrents, ``sabnzbd`` for Usenet (AP-048). Each poll
looks at one client.

A finished pack (AP-049, ``core/packs.py``) becomes one import per volume it holds a wish for.

Usenet downloads differ in three ways: nothing is seeded, a failed job (missing articles,
taken down) is removed, blocked and searched again at once, and after the import the job and
its folder are removed when ``sabnzbd.remove_after_import`` is on.

With ``downloads.heal_stalled`` on, a running download without progress for
``heal_after_hours`` is let go of by itself (``_heal``): its release is blocked and the wish
searched again, as if the download had failed.
"""

import asyncio
import logging
import posixpath
import shutil
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.blocklist import block_download
from audioarr.core.crypto import SecretCipher
from audioarr.core.history import record
from audioarr.core.language_fallback import FallbackError, follow_release
from audioarr.core.mam import GrabPlan, MamGuard, SeedProtectionError
from audioarr.core.packs import StoredPack, series_volumes, stored_pack, volume_wishes
from audioarr.core.releases.packs import assign_parts, find_parts
from audioarr.core.seeding import (
    SeedLimits,
    check_seed_risk,
    is_satisfied,
    protect_seeding,
    seed_limits,
)
from audioarr.core.settings import (
    DownloadClientSettings,
    DownloadSettings,
    MamSettings,
    SabnzbdSettings,
)
from audioarr.core.transfers import count_transfer
from audioarr.core.wishes import (
    OPEN_STATUSES,
    close_waiting_imports,
    record_needs_attention,
    refresh_parent,
    set_status,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Download,
    DownloadStage,
    EbookRequest,
    EbookStatus,
    ImportJob,
    ImportStatus,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError
from audioarr.integrations.download_clients.base import (
    AddDownload,
    ConnectionStatus,
    DownloadClient,
    DownloadState,
    DownloadStatus,
    InvalidDownloadIdError,
)
from audioarr.integrations.download_clients.paths import PathMapping, is_inside, to_local_path
from audioarr.integrations.indexers.base import DownloadProtocol

logger = logging.getLogger(__name__)

QBITTORRENT = "qbittorrent"
SABNZBD = "sabnzbd"
CLIENT_NAMES = {QBITTORRENT: "qBittorrent", SABNZBD: "SABnzbd"}
"""``downloads.client`` → the name shown to people."""

type ClientSettings = DownloadClientSettings


@dataclass(frozen=True)
class ClientSetup:
    """What the download code needs to know about one client, from its settings."""

    key: str
    """``downloads.client``."""
    category: str
    save_path: str | None
    """Folder of the category as the client sees it, ``None``: the client decides."""
    mappings: tuple[PathMapping, ...]
    remove_after_import: bool = False
    """Usenet: remove the job and its folder once the book is in the library."""

    @property
    def name(self) -> str:
        return CLIENT_NAMES.get(self.key, self.key)

    @property
    def seeds(self) -> bool:
        """Torrents are seeded; Usenet downloads are done once they are complete."""
        return self.key == QBITTORRENT

    def local(self, path: str) -> str:
        """``path`` as the client reports it, as AudioARR sees it."""
        return to_local_path(path, self.mappings)


def client_setup(settings: ClientSettings) -> ClientSetup:
    mappings = tuple(PathMapping(remote=m.remote, local=m.local) for m in settings.path_mappings)
    if isinstance(settings, SabnzbdSettings):
        return ClientSetup(
            key=SABNZBD,
            category=settings.category.lower(),
            save_path=settings.save_path or None,
            mappings=mappings,
            remove_after_import=settings.remove_after_import,
        )
    return ClientSetup(
        key=QBITTORRENT,
        category=settings.category,
        save_path=settings.save_path or None,
        mappings=mappings,
    )


def folder_in_library(setup: ClientSetup, library_root: str) -> str | None:
    """The client's category folder as AudioARR sees it, if it is the library folder or lies
    in it. A download there would show up in Audiobookshelf before it is checked, and the
    import would take it from inside the library."""
    if not setup.save_path or not library_root.strip():
        return None
    local = setup.local(setup.save_path)
    return local if is_inside(local, library_root) else None


def release_protocol(release: Release | None) -> DownloadProtocol:
    """How a stored release is downloaded. Releases stored before Usenet are torrents."""
    value = (release.attributes or {}).get("protocol") if release is not None else None
    try:
        return DownloadProtocol(value or DownloadProtocol.TORRENT)
    except ValueError:
        return DownloadProtocol.TORRENT


def client_key(protocol: DownloadProtocol) -> str:
    return SABNZBD if protocol is DownloadProtocol.USENET else QBITTORRENT


ACTIVE_STAGES = frozenset(
    {
        DownloadStage.PENDING,
        DownloadStage.QUEUED,
        DownloadStage.DOWNLOADING,
        DownloadStage.STALLED,
        DownloadStage.PAUSED,
        DownloadStage.CHECKING,
    }
)
"""Not complete yet."""

RUNNING_STAGES = frozenset({DownloadStage.DOWNLOADING, DownloadStage.STALLED})
"""Meant to load right now: not waiting in the client's queue, paused or being checked."""

COMPLETE_STAGES = frozenset({DownloadStage.SEEDING, DownloadStage.COMPLETED})
"""Files are final and may be imported."""

UNSETTLED_IMPORTS = frozenset(
    {
        ImportStatus.PENDING,
        ImportStatus.ANALYZING,
        ImportStatus.NEEDS_ATTENTION,
        ImportStatus.IMPORTING,
        ImportStatus.VERIFYING,
        ImportStatus.CONVERTING,
    }
)
"""Imports that still read the files of their download."""

RUNNING_IMPORTS = UNSETTLED_IMPORTS - {ImportStatus.NEEDS_ATTENTION}
"""Imports at work on the files right now. One that waits for a decision is not."""

MISSING_GRACE = timedelta(minutes=10)
"""How long a download may be absent from the client before it counts as gone. qBittorrent
lists nothing for a moment while it starts, and a restart must not block every release."""

UNOBSERVED = timedelta(minutes=15)
"""A download not looked at for longer than this (the client or AudioARR was down) made no
progress that anybody saw: its stall clock starts again, so that a gap is never a standstill."""

_STAGES = {state.value: DownloadStage(state.value) for state in DownloadState}


class GrabError(Exception):
    """A release cannot be downloaded. The message is shown to the user."""


class GrabLimitReachedError(GrabError):
    pass


FOUND_WAITING = "Gefunden, wartet: "
"""How a wish begins to say that a release is there but its download cannot start yet (daily
limit, seed protection, client down). People without admin rights get the hint
``waiting_turn`` from it (core/progress.py)."""


async def grabs_today(session: AsyncSession, now: datetime) -> int:
    """Automatic downloads in the last 24 hours."""
    count = await session.scalar(
        select(func.count())
        .select_from(Download)
        .where(Download.automatic.is_(True), Download.created_at >= now - timedelta(days=1))
    )
    return count or 0


_ENDED_WITHOUT_SUCCESS = frozenset({ImportStatus.FAILED, ImportStatus.CANCELLED})


async def let_go_of_dead_downloads(
    session: AsyncSession, wish: Wish, *, keep_release: int | None = None
) -> None:
    """Detach finished downloads of the wish whose imports all ended without success.

    Nothing comes of them any more, and while one counts as the wish's download, no search
    takes anything else. Its release is blocked, so that the next search does not pick it
    again. The files stay in the client; the download poll removes them like those of any
    download without a wish.
    """
    finished = await session.scalars(
        select(Download).where(
            Download.wish_id == wish.id,
            Download.stage.in_(COMPLETE_STAGES),
            Download.removed_at.is_(None),
        )
    )
    for download in list(finished):
        if download.release_id is not None and download.release_id == keep_release:
            continue
        statuses = set(
            await session.scalars(
                select(ImportJob.status).where(
                    ImportJob.download_id == download.id, ImportJob.wish_id == wish.id
                )
            )
        )
        if not statuses or statuses - _ENDED_WITHOUT_SUCCESS:
            continue
        download.wish_id = None
        await block_download(session, download, "Aus dem Download wurde kein Import")
        record(
            session,
            "download.replaced",
            f"Fertiger Download ohne Import vom Wunsch gelöst: {download.name}",
            wish_id=wish.id,
            book_id=wish.book_id,
            download_id=download.id,
        )
    await session.flush()


async def active_download(session: AsyncSession, wish_id: int) -> Download | None:
    return await session.scalar(
        select(Download)
        .where(Download.wish_id == wish_id, Download.stage.in_(ACTIVE_STAGES | COMPLETE_STAGES))
        .where(Download.removed_at.is_(None))
        .order_by(Download.id.desc())
    )


async def grab(
    session: AsyncSession,
    release: Release,
    wish: Wish,
    client: DownloadClient,
    *,
    cipher: SecretCipher,
    client_settings: ClientSettings,
    download_settings: DownloadSettings,
    automatic: bool,
    by: str | None = None,
    mam: MamGuard | None = None,
    library_root: str = "",
    replace: bool = False,
    now: datetime | None = None,
) -> Download:
    """Hand a release to the download client. Flushes, does not commit.

    ``client`` and ``client_settings`` must be the client for the release's protocol
    (``connections.download_client_for``). ``automatic`` downloads count against
    ``max_grabs_per_day``; a pick by hand does not. ``mam`` protects the MyAnonamouse account
    (UP-21): automatic downloads may be refused (``SeedProtectionError``), and a freeleech
    wedge may be spent. ``library_root``: the library folder; a category folder of the client
    in it is refused. ``replace``: a person picked this release although a finished download of
    the wish waits for a decision about its import; that download is let go (``_retire``)
    once the client has the new one. Never for automatic downloads.

    ``wish.status`` is ``downloading`` afterwards, unless someone withdrew or cancelled the
    wish while the client took the release: then it stays so. The caller commits the returned
    download all the same, so that ``poll_downloads`` removes it again.
    """
    now = now or utcnow()
    setup = client_setup(client_settings)
    needed = client_key(release_protocol(release))
    if needed != setup.key:
        raise GrabError(f"Das Release wird mit {CLIENT_NAMES[needed]} geladen")
    if folder_in_library(setup, library_root) is not None:
        raise GrabError(
            f"Der Ordner der Kategorie in {setup.name} ({setup.save_path}) liegt in der "
            "Bibliothek. Unter Einstellungen → Verbindungen einen Ordner außerhalb eintragen, "
            "etwa im Download-Ordner"
        )
    if wish.status not in OPEN_STATUSES:
        raise GrabError("Der Wunsch ist abgeschlossen")
    if wish.book_id is None:
        raise GrabError("Nur Wünsche für einzelne Bücher werden geladen")
    if release.wish_id != wish.id:
        raise GrabError("Das Release gehört zu einem anderen Wunsch")
    await let_go_of_dead_downloads(session, wish, keep_release=release.id)
    running = await active_download(session, wish.id)
    replaced: Download | None = None
    if running is not None:
        replaced = await _replaceable(session, running, release, replace=replace and not automatic)
    if automatic and await grabs_today(session, now) >= download_settings.max_grabs_per_day:
        raise GrabLimitReachedError(
            f"Tagesgrenze von {download_settings.max_grabs_per_day} automatischen Downloads "
            "erreicht"
        )
    if not release.download_url_encrypted:
        raise GrabError("Das Release hat keinen Download-Link")
    try:
        # A release of the same work in the fallback language: the wish asks for that book now.
        await follow_release(session, wish, release, by=by)
    except FallbackError as exc:
        raise GrabError(str(exc)) from exc
    plan = GrabPlan()
    if mam is not None:
        try:
            plan = await mam.plan(session, release, automatic=automatic, now=now)
        except SeedProtectionError as exc:
            raise SeedProtectionRefusal(str(exc)) from exc

    download, wedged, wedge_note = await hand_to_client(
        session,
        release,
        client,
        cipher=cipher,
        setup=setup,
        download_settings=download_settings,
        plan=plan,
        mam=mam,
        automatic=automatic,
        now=now,
        wish_id=wish.id,
        # A failed download of the wish goes first: the client would take the release for it.
        before_add=lambda: _drop_failed(session, wish, client, setup, now),
    )
    if replaced is not None:
        await _retire(session, replaced, release, wish, client, setup, now, by=by)

    # The client can take a while. A wish withdrawn or cancelled meanwhile stays so: the row
    # above is enough for the download poll to remove the download again.
    if not await set_status(
        session,
        wish,
        WishStatus.DOWNLOADING,
        f"Lädt: {release.title}",
        only_from=OPEN_STATUSES,
    ):
        logger.info("Wish %s was closed while %s took %s", wish.id, setup.name, release.title)
        return download
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)
    pack = stored_pack(release)
    if pack is not None:
        volumes = await series_volumes(session, pack.series_id)
        for other in (await volume_wishes(session, pack, volumes, wish)).values():
            if other.id != wish.id:
                other.status_message = f"Kommt mit dem Sammel-Release: {release.title}"
    wedge = " (mit Freeleech-Wedge)" if wedged else ""
    record(
        session,
        "release.grabbed",
        f"Download gestartet{wedge}: {release.title}{wedge_note}",
        actor=f"user:{by}" if by else "system",
        wish_id=wish.id,
        book_id=wish.book_id,
        download_id=download.id,
        data={
            "release_id": release.id,
            "automatic": automatic,
            "indexer": release.indexer_name,
            "client": setup.key,
            "wedge": wedged,
        },
    )
    await session.flush()
    return download


async def hand_to_client(
    session: AsyncSession,
    release: Release,
    client: DownloadClient,
    *,
    cipher: SecretCipher,
    setup: ClientSetup,
    download_settings: DownloadSettings,
    plan: GrabPlan,
    mam: MamGuard | None,
    automatic: bool,
    now: datetime,
    wish_id: int | None = None,
    before_add: Callable[[], Awaitable[None]] | None = None,
) -> tuple[Download, bool, str]:
    """Give a release to the download client and record it in ``downloads`` (flushed).

    The part of a grab that is the same for audiobooks (``grab``) and e-books
    (``core/ebooks``): seed rules, freeleech wedge, category, the row. The checks before it are
    the caller's. Returns the row, whether a wedge was spent and what to add to the message.
    """
    if not release.download_url_encrypted:
        raise GrabError("Das Release hat keinen Download-Link")
    # Usenet downloads are not seeded.
    limits = seed_limits(release, download_settings) if setup.seeds else SeedLimits(0, None, None)
    category = setup.category
    save_path = setup.save_path
    torrent_file, wedge_note = await _wedge_torrent(release, plan, mam)
    await client.ensure_category(category, save_path)
    if before_add is not None:
        await before_add()
    client_id = await client.add(
        AddDownload(
            source=cipher.decrypt(release.download_url_encrypted),
            torrent_file=torrent_file,
            category=category,
            name=release.title,
            save_path=save_path,
            tags=["audioarr"],
            # qBittorrent stops at the first limit it reaches: a ratio limit before the
            # minimum seed time would end seeding too early (hit and run). It follows then.
            seed_ratio_limit=limits.ratio_limit if limits.required_seconds <= 0 else None,
            seed_time_limit_minutes=limits.time_limit_minutes,
        )
    )

    download = await session.scalar(
        select(Download).where(Download.client == setup.key, Download.client_id == client_id)
    )
    if download is None:
        download = Download(client=setup.key, client_id=client_id)
        session.add(download)
    download.release_id = release.id
    download.wish_id = wish_id
    download.name = release.title
    download.stage = DownloadStage.QUEUED
    download.category = category
    download.size_bytes = release.size_bytes
    download.min_seed_seconds = limits.required_seconds
    download.automatic = automatic
    download.freeleech_wedge = torrent_file is not None
    download.seed_satisfied_at = None
    download.seed_warning = None
    download.seed_warned_at = None
    download.progress = 0.0
    download.progress_changed_at = now
    download.removed_at = None
    download.error = None
    await session.flush()
    return download, torrent_file is not None, wedge_note


async def _replaceable(
    session: AsyncSession, running: Download, release: Release, *, replace: bool
) -> Download | None:
    """The running download of the wish if ``release`` may replace it, else ``GrabError``.

    Only a finished download whose import waits for a decision (or ended without success) is
    replaced, and only when the person said so: a download still on its way is left alone, and
    so is one an import is working on.
    """
    complete = running.stage in COMPLETE_STAGES
    if running.release_id == release.id:
        raise GrabError(
            "Dieses Release ist schon geladen und liegt im Download-Ordner. Ob es importiert "
            "wird, entscheidest du bei der Entscheidung zum Import"
            if complete
            else f"Dieses Release lädt gerade ({running.name})"
        )
    if not complete or not replace:
        raise GrabError(
            f"Für diesen Wunsch liegt schon ein fertiger Download bereit ({running.name}). Er "
            "muss erst ersetzt werden"
            if complete
            else f"Für diesen Wunsch läuft schon ein Download ({running.name})"
        )
    busy = await session.scalar(
        select(func.count())
        .select_from(ImportJob)
        .where(ImportJob.download_id == running.id, ImportJob.status.in_(RUNNING_IMPORTS))
    )
    if busy:
        raise GrabError("Der Download wird gerade importiert. Erst danach lässt er sich ersetzen")
    return running


async def _retire(
    session: AsyncSession,
    old: Download,
    release: Release,
    wish: Wish,
    client: DownloadClient,
    setup: ClientSetup,
    now: datetime,
    *,
    by: str | None,
) -> None:
    """Let go of the finished download that ``release`` replaces.

    Its imports that wait for a decision end, and its release is blocked: it was the wrong
    one, so the next search must not take it again. Its files go with it, unless that would
    hurt: a torrent not yet seeded for its minimum time (hit and run) and a pack that other
    wishes import from stay in the client. They no longer belong to the wish then, and the
    download poll removes them after seeding like any other.
    """
    jobs = list(await session.scalars(select(ImportJob).where(ImportJob.download_id == old.id)))
    shared = any(job.wish_id != wish.id for job in jobs)
    await close_waiting_imports(session, [wish.id], f"Ersetzt durch {release.title}")
    await block_download(
        session, old, f"Von Hand durch ein anderes Release ersetzt: {release.title}"
    )
    removable = old.client == setup.key and not shared and is_satisfied(old) and old.client_id
    if removable:
        try:
            await client.remove(old.client_id or "", category=setup.category, delete_files=True)
        except IntegrationError as exc:
            logger.warning("Could not remove %s from %s: %s", old.name, setup.name, exc)
            removable = None
    if removable:
        old.stage = DownloadStage.REMOVED
        old.removed_at = now
    else:
        old.wish_id = None
    record(
        session,
        "download.replaced",
        f"Download ersetzt: {old.name} durch {release.title}"
        + (
            ""
            if removable
            else f" ({CLIENT_NAMES.get(old.client, old.client)} behält ihn bis nach dem Seeden)"
        ),
        actor=f"user:{by}" if by else "system",
        wish_id=wish.id,
        book_id=wish.book_id,
        download_id=old.id,
        data={"release_id": release.id, "removed": bool(removable)},
    )
    await session.flush()


class SeedProtectionRefusal(GrabError):
    """The MyAnonamouse account would suffer (UP-21). The download waits."""


async def _wedge_torrent(
    release: Release, plan: GrabPlan, mam: MamGuard | None
) -> tuple[bytes | None, str]:
    """The torrent file with a wedge spent on it, if the plan says so.

    Without the wedge the download goes through Prowlarr as always, unless the wedge was the
    condition for it (ratio below the minimum): then it does not start at all.
    """
    if not plan.use_wedge or mam is None:
        return None, ""
    try:
        return await mam.download_with_wedge(release), ""
    except (IntegrationError, ValueError) as exc:
        if plan.wedge_required:
            raise SeedProtectionRefusal(f"Kein Download ohne Wedge ({plan.reason}): {exc}") from exc
        logger.warning("Freeleech wedge not possible for %s: %s", release.title, exc)
        return None, f". Ohne Wedge, weil: {exc}"


async def _drop_failed(
    session: AsyncSession, wish: Wish, client: DownloadClient, setup: ClientSetup, now: datetime
) -> None:
    """Remove earlier downloads of the wish that ended in an error, files included.

    Otherwise their error would flag the wish again while the new download runs. A broken
    download in the other client stays there (only this client is at hand); AudioARR stops
    following it.
    """
    failed = await session.scalars(
        select(Download).where(
            Download.wish_id == wish.id,
            Download.stage == DownloadStage.ERROR,
            Download.removed_at.is_(None),
        )
    )
    for download in failed:
        if download.client_id and download.client == setup.key:
            await client.remove(download.client_id, category=setup.category, delete_files=True)
        elif download.client_id:
            logger.info(
                "Leaving broken download %s in %s", download.name, CLIENT_NAMES.get(download.client)
            )
        download.stage = DownloadStage.REMOVED
        download.removed_at = now
        reason = f"{CLIENT_NAMES.get(download.client, download.client)} meldete einen Fehler"
        await block_download(
            session, download, f"{reason}: {download.error}" if download.error else reason
        )


@dataclass
class PollResult:
    updated: int = 0
    completed: list[int] = field(default_factory=list)
    """Downloads whose files became final: an import job was created for each."""
    imports: list[int] = field(default_factory=list)
    """The import jobs created for them (``import_jobs.id``)."""
    failed: list[int] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)
    unseen: list[int] = field(default_factory=list)
    """Downloads the client does not show right now, still within ``MISSING_GRACE``."""
    errors: list[int] = field(default_factory=list)
    """Downloads skipped because the client refused their id: they stay as they were."""
    healed: list[int] = field(default_factory=list)
    """Wishes whose stuck download was let go of (``downloads.heal_stalled``): they are
    searched again."""


async def poll_downloads(
    session: AsyncSession,
    client: DownloadClient,
    *,
    client_settings: ClientSettings,
    settings: DownloadSettings,
    mam: MamSettings | None = None,
    connection: ConnectionStatus = ConnectionStatus.CONNECTED,
    library_root: str | None = None,
    now: datetime | None = None,
) -> PollResult:
    """Bring the tracked downloads of one client up to date with one request to it.

    Flushes, does not commit. Creates an import job (status ``pending``) for every download
    that just became complete. ``connection`` is what the client says about its network: while
    it is disconnected, running downloads are not counted as stalled. ``library_root``: a
    Usenet folder inside the library is never deleted.
    """
    now = now or utcnow()
    mam = mam or MamSettings()
    setup = client_setup(client_settings)
    category = setup.category
    result = PollResult()
    downloads: Sequence[Download] = (
        await session.scalars(
            select(Download).where(
                Download.client == setup.key,
                Download.removed_at.is_(None),
                Download.stage.in_(ACTIVE_STAGES | COMPLETE_STAGES | {DownloadStage.ERROR}),
                Download.client_id.is_not(None),
            )
        )
    ).all()
    if not downloads:
        return result
    statuses = {status.client_id: status for status in await client.list(category=category)}
    # Not in the category any more (the setting changed, or someone moved them): followed
    # where they are now, instead of being taken for gone.
    strays = [d.client_id for d in downloads if d.client_id and d.client_id not in statuses]
    elsewhere = await client.find(strays) if strays else {}

    for download in downloads:
        try:
            wish = await session.get(Wish, download.wish_id) if download.wish_id else None
            status = statuses.get(download.client_id or "")
            moved = None
            if status is None and (found := elsewhere.get(download.client_id or "")) is not None:
                status, moved = found, found.category or ""
            here = category if moved is None else moved
            result.updated += 1
            away = (
                download.last_checked_at is not None and now - download.last_checked_at > UNOBSERVED
            )
            download.last_checked_at = now
            if status is None:
                # qBittorrent lists nothing for a moment while it starts: wait before giving up.
                download.missing_since = download.missing_since or now
                if now - download.missing_since < MISSING_GRACE:
                    result.unseen.append(download.id)
                    continue
                await _missing(session, download, wish, setup)
                if setup.seeds:
                    await check_seed_risk(session, download, mam, now)
                result.failed.append(download.id)
                continue
            download.missing_since = None

            was_complete = download.stage in COMPLETE_STAGES
            _apply_status(download, status, now, away=away)
            await count_transfer(session, download, status, category=here, now=now)

            cancelled = wish is not None and wish.status is WishStatus.CANCELLED
            if cancelled and not was_complete and download.stage not in COMPLETE_STAGES:
                # Nothing to seed yet: the incomplete files in AudioARR's own folder go too.
                # A download that was moved away stays where it is.
                if moved is None:
                    await client.remove(
                        download.client_id or "", category=category, delete_files=True
                    )
                download.stage = DownloadStage.REMOVED
                download.removed_at = now
                result.removed.append(download.id)
                continue

            if download.stage is DownloadStage.ERROR and not setup.seeds:
                await _usenet_failed(session, client, download, wish, setup, now)
                result.failed.append(download.id)
                continue
            if download.stage is DownloadStage.ERROR:
                if wish is not None and wish.status is WishStatus.DOWNLOADING:
                    wish.status = WishStatus.NEEDS_ATTENTION
                    wish.status_message = f"{setup.name} meldet einen Fehler: {download.error}"
                    record_needs_attention(
                        session, wish, wish.status_message, download_id=download.id
                    )
                    await _parent(session, wish)
                result.failed.append(download.id)
            elif download.stage in COMPLETE_STAGES and not was_complete:
                download.completed_at = download.completed_at or now
                # A download that belongs to no wish (let go of, ``_heal``) is only seeded.
                started = (
                    await _start_import(session, download, wish, setup) if download.wish_id else []
                )
                if started:
                    result.completed.append(download.id)
                    result.imports.extend(job.id for job in started)
            elif download.stage in ACTIVE_STAGES and connection is ConnectionStatus.DISCONNECTED:
                _offline(download, wish, setup, now)
            elif download.stage in ACTIVE_STAGES:
                _check_stalled(download, wish, settings, now)
                if (
                    wish is not None
                    and moved is None
                    and await _heal(session, client, download, wish, setup, settings, now)
                ):
                    result.healed.append(wish.id)
                    continue
                if download.stage is DownloadStage.REMOVED:
                    # Removed, but the wish was cancelled at the same moment: nothing to search.
                    result.removed.append(download.id)
                    continue

            if setup.seeds and here:
                release = (
                    await session.get(Release, download.release_id) if download.release_id else None
                )
                await protect_seeding(
                    session,
                    download,
                    status,
                    client,
                    category=here,
                    release=release,
                    settings=settings,
                    mam=mam,
                    now=now,
                )

            if download.stage not in COMPLETE_STAGES:
                continue
            if moved is not None:
                # Whoever moved it may want to keep it: it is never removed from there.
                continue
            if setup.seeds and await _done_seeding(session, download, settings):
                await client.remove(download.client_id or "", category=category, delete_files=True)
                download.stage = DownloadStage.REMOVED
                download.removed_at = now
                record(
                    session,
                    "download.removed",
                    f"Nach dem Seeden entfernt: {download.name}",
                    download_id=download.id,
                    wish_id=download.wish_id,
                )
                result.removed.append(download.id)
            elif (
                not setup.seeds and setup.remove_after_import and await _imported(session, download)
            ):
                await client.remove(download.client_id or "", category=category, delete_files=True)
                kept = await _delete_folder(download, setup, library_root)
                download.stage = DownloadStage.REMOVED
                download.removed_at = now
                record(
                    session,
                    "download.removed",
                    f"Nach dem Import aus {setup.name} entfernt: {download.name}",
                    download_id=download.id,
                    wish_id=download.wish_id,
                    data={"kept_folder": kept} if kept else None,
                )
                result.removed.append(download.id)
        except InvalidDownloadIdError as exc:
            # One download with an id the client cannot know must not stop the others (and the
            # imports they bring): leave it as it is, say so and go on.
            logger.warning(
                "Download %s (%s) skipped, %s: %s", download.id, download.name, setup.name, exc
            )
            result.errors.append(download.id)
    await session.flush()
    return result


async def _usenet_failed(
    session: AsyncSession,
    client: DownloadClient,
    download: Download,
    wish: Wish | None,
    setup: ClientSetup,
    now: datetime,
) -> None:
    """A Usenet job failed (missing articles, taken down, broken archive). The release is
    worthless: remove the job with its files, block the release, search again."""
    error = download.error or "ohne Angabe eines Grundes"
    await client.remove(download.client_id or "", category=setup.category, delete_files=True)
    download.stage = DownloadStage.REMOVED
    download.removed_at = now
    await block_download(session, download, f"{setup.name} meldete einen Fehler: {error}")
    if wish is not None and wish.status is WishStatus.DOWNLOADING:
        wish.status = WishStatus.NOT_FOUND
        wish.status_message = (
            f"Download in {setup.name} fehlgeschlagen ({error}). Das Release ist gesperrt, "
            "es wird erneut gesucht."
        )
        await _parent(session, wish)
    record(
        session,
        "download.failed",
        f"In {setup.name} fehlgeschlagen: {download.name}",
        download_id=download.id,
        wish_id=download.wish_id,
        data={"error": download.error},
    )


async def _imported(session: AsyncSession, download: Download) -> bool:
    """The book is in the library and no import of the download still reads its files."""
    if await _ebook_waiting(session, download):
        return False
    return _settled(download, await _import_statuses(session, download))


async def _ebook_waiting(session: AsyncSession, download: Download) -> bool:
    """An e-book request still has to file this download: its files must stay."""
    if download.wish_id is not None:
        return False
    waiting = await session.scalar(
        select(EbookRequest.id)
        .where(
            EbookRequest.download_id == download.id,
            EbookRequest.status.in_((EbookStatus.DOWNLOADING, EbookStatus.FAILED)),
        )
        .limit(1)
    )
    return waiting is not None


async def _import_statuses(session: AsyncSession, download: Download) -> set[ImportStatus]:
    return set(
        await session.scalars(select(ImportJob.status).where(ImportJob.download_id == download.id))
    )


def _settled(download: Download, statuses: set[ImportStatus]) -> bool:
    """No import still reads the files, and either one brought the book in, or the download
    belongs to no wish any more: let go of after its imports ended (``_retire``), or while it
    was stuck (``_heal``), so that nothing imports it."""
    if statuses & UNSETTLED_IMPORTS:
        return False
    return ImportStatus.COMPLETED in statuses or download.wish_id is None


async def _delete_folder(
    download: Download, setup: ClientSetup, library_root: str | None
) -> str | None:
    """Delete the folder of a finished Usenet job, which SABnzbd keeps when its job is deleted.

    Only a job folder directly inside the category folder, never the category folder itself,
    nothing inside the library. Returns the folder if it was left in place.
    """
    if not download.content_path:
        return None
    path = posixpath.normpath(setup.local(download.content_path))
    if not usenet_job_folder(path, setup, library_root):
        logger.warning("Not deleting %s: not a job folder of category %s", path, setup.category)
        return path
    try:
        await asyncio.to_thread(_remove_tree, path)
    except OSError as exc:
        logger.warning("Could not delete %s: %s", path, exc)
        return path
    return None


def usenet_job_folder(path: str, setup: ClientSetup, library_root: str | None) -> bool:
    """Whether ``path`` (as AudioARR sees it) is a job folder in the category's folder."""
    parts = [part for part in path.split("/") if part]
    if not path.startswith("/") or len(parts) < 3:
        return False
    if library_root:
        library = posixpath.normpath(library_root)
        if _inside(path, library) or _inside(library, path):
            return False
    parent = posixpath.dirname(path)
    if setup.save_path:
        return parent == posixpath.normpath(setup.local(setup.save_path))
    # SABnzbd's own default for the category: a folder named like it.
    return posixpath.basename(parent).lower() == setup.category.lower()


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _remove_tree(path: str) -> None:
    target = Path(path)
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)


def _apply_status(
    download: Download, status: DownloadStatus, now: datetime, *, away: bool = False
) -> None:
    """Take over what the client says. ``away``: nobody looked at the download for a long time
    (``UNOBSERVED``)."""
    stage = _STAGES.get(status.state.value, DownloadStage.ERROR)
    starts = stage in RUNNING_STAGES and download.stage not in RUNNING_STAGES
    if status.progress != download.progress or starts or away:
        # Waiting in the client's queue or paused is no standstill: the clock for a stuck
        # download starts again when it starts to load. Neither is a gap in which the client
        # was down or AudioARR did not look: whatever happened then, nobody saw it.
        download.progress_changed_at = now
    download.stage = stage
    download.progress = status.progress
    download.eta_seconds = status.eta_seconds if download.stage in ACTIVE_STAGES else None
    download.size_bytes = status.size_bytes or download.size_bytes
    download.save_path = status.save_path
    download.content_path = status.content_path
    download.ratio = status.ratio
    download.seeding_seconds = status.seeding_seconds
    download.error = status.error if download.stage is DownloadStage.ERROR else None


async def _missing(
    session: AsyncSession, download: Download, wish: Wish | None, setup: ClientSetup
) -> None:
    """The download is gone from the client although AudioARR did not remove it."""
    was_complete = download.stage in COMPLETE_STAGES
    download.stage = DownloadStage.MISSING
    if was_complete or download.wish_id is None:
        # The files were final; the import may already have them. Nothing to search again.
        # Or no wish waits for it any more (``_heal``): its release is blocked already.
        return
    await block_download(
        session, download, f"Der Download verschwand aus {setup.name}, bevor er fertig war"
    )
    if wish is not None and wish.status is WishStatus.DOWNLOADING:
        wish.status = WishStatus.NOT_FOUND
        wish.status_message = (
            f"Der Download ist aus {setup.name} verschwunden. Das Release ist gesperrt, "
            "es wird erneut gesucht."
        )
        await _parent(session, wish)
    record(
        session,
        "download.missing",
        f"Aus {setup.name} verschwunden: {download.name}",
        download_id=download.id,
        wish_id=download.wish_id,
    )


def _offline(download: Download, wish: Wish | None, setup: ClientSetup, now: datetime) -> None:
    """The client has no network. Waiting for it is no sign of a bad release."""
    # The stall clock stops while the client is offline.
    download.progress_changed_at = now
    if wish is not None and wish.status is WishStatus.DOWNLOADING:
        reason = "keine Verbindung (VPN getrennt?)" if setup.seeds else "keinen News-Server"
        wish.status_message = (
            f"Wartet: {setup.name} hat {reason}. "
            f"Stand {int(download.progress * 100)} %: {download.name}"
        )


def _check_stalled(
    download: Download, wish: Wish | None, settings: DownloadSettings, now: datetime
) -> None:
    since = download.progress_changed_at or download.created_at
    stuck = since is not None and now - since >= timedelta(hours=settings.stalled_hours)
    if wish is None or wish.status is not WishStatus.DOWNLOADING:
        return
    percent = int(download.progress * 100)
    if download.stage is DownloadStage.QUEUED:
        wish.status_message = f"Wartet in der Warteschlange ({percent} %): {download.name}"
    elif download.stage is DownloadStage.PAUSED:
        wish.status_message = f"Pausiert ({percent} %): {download.name}"
    elif stuck:
        wish.status_message = (
            f"Hängt bei {percent} % seit über {settings.stalled_hours} Stunden: {download.name}"
        )
    else:
        wish.status_message = f"Lädt ({percent} %): {download.name}"


async def _heal(
    session: AsyncSession,
    client: DownloadClient,
    download: Download,
    wish: Wish,
    setup: ClientSetup,
    settings: DownloadSettings,
    now: datetime,
) -> bool:
    """Let go of a download that made no progress for ``heal_after_hours`` while it was meant
    to load (``downloads.heal_stalled``). Returns whether it did.

    Its release is blocked and the wish searched again, as after a failed download; after
    ``MAX_FAILED_ATTEMPTS`` blocked releases a person picks the next one. The files go with it,
    except those of a torrent that has to be seeded (MyAnonamouse) and already holds data:
    removing it would count as a hit and run. That torrent stays in qBittorrent, belongs to no
    wish any more, is never imported, and is removed after seeding if it ever finishes.

    Only a wish that still loads is touched: one a person cancelled meanwhile stays cancelled.
    A client that refuses the removal leaves everything as it was; the next poll tries again.
    """
    if not settings.heal_stalled or wish.status is not WishStatus.DOWNLOADING:
        return False
    if download.stage not in RUNNING_STAGES:
        return False
    since = download.progress_changed_at or download.created_at
    hours = settings.heal_after_hours
    if since is None or now - since < timedelta(hours=hours):
        return False
    percent = int(download.progress * 100)
    keep = setup.seeds and (download.min_seed_seconds or 0) > 0 and download.progress > 0
    if not keep:
        try:
            await client.remove(
                download.client_id or "", category=setup.category, delete_files=True
            )
        except IntegrationError as exc:
            logger.warning(
                "Could not remove the stuck %s from %s: %s", download.name, setup.name, exc
            )
            return False
        download.stage = DownloadStage.REMOVED
        download.removed_at = now
    # One statement compares and sets: a wish cancelled while the client was asked stays so.
    if not await set_status(
        session,
        wish,
        WishStatus.NOT_FOUND,
        f"Der Download hing über {hours} Stunden bei {percent} %. Das Release ist gesperrt, "
        "es wird erneut gesucht.",
        only_from={WishStatus.DOWNLOADING},
    ):
        return False
    if keep:
        download.wish_id = None
    await block_download(
        session, download, f"Hing über {hours} Stunden bei {percent} % ohne Fortschritt"
    )
    await _parent(session, wish)
    kept = (
        f" ({setup.name} behält ihn wegen der Seed-Pflicht; fertig wird er nach dem Seeden "
        "entfernt, sonst bitte von Hand löschen)"
        if keep
        else ""
    )
    record(
        session,
        "download.healed",
        f"Hängender Download ersetzt: {download.name}, über {hours} Stunden bei {percent} %"
        f"{kept}. Es wird erneut gesucht.",
        wish_id=wish.id,
        book_id=wish.book_id,
        download_id=download.id,
        data={"client": setup.key, "progress": percent, "hours": hours, "kept": keep},
    )
    return True


async def _start_import(
    session: AsyncSession,
    download: Download,
    wish: Wish | None,
    setup: ClientSetup,
) -> list[ImportJob]:
    existing = await session.scalar(
        select(ImportJob).where(
            ImportJob.download_id == download.id,
            ImportJob.status.not_in({ImportStatus.FAILED, ImportStatus.CANCELLED}),
        )
    )
    if existing is not None:
        return []
    if wish is not None and wish.status is WishStatus.CANCELLED:
        return []
    # The path as AudioARR sees it, not as the client reports it.
    source = setup.local(download.content_path or download.save_path or "")
    release = await session.get(Release, download.release_id) if download.release_id else None
    pack = stored_pack(release)
    if pack is not None and wish is not None and wish.book_id is not None:
        return await _start_pack_imports(session, download, wish, pack, source)
    job = ImportJob(
        download_id=download.id,
        wish_id=download.wish_id,
        book_id=wish.book_id if wish else None,
        edition_id=wish.edition_id if wish else None,
        source_path=source,
    )
    session.add(job)
    await session.flush()
    if wish is not None and wish.status in OPEN_STATUSES:
        wish.status = WishStatus.IMPORTING
        wish.status_message = f"Download fertig, wird importiert: {download.name}"
        await _parent(session, wish)
    record(
        session,
        "download.completed",
        f"Download fertig: {download.name}",
        download_id=download.id,
        wish_id=download.wish_id,
        import_job_id=job.id,
    )
    return [job]


async def _start_pack_imports(
    session: AsyncSession, download: Download, wish: Wish, pack: StoredPack, source: str
) -> list[ImportJob]:
    """One import per wished volume of a finished pack. The wish that downloaded it needs a
    person if its volume is not found; the other volumes are searched again as before."""
    volumes = await series_volumes(session, pack.series_id)
    # Without a range in the name, the series says how many volumes the pack may have.
    count = len(pack.positions) or len(volumes)
    parts = await asyncio.to_thread(find_parts, source, count)
    wishes = await volume_wishes(session, pack, volumes, wish)
    assigned = assign_parts(parts, [volume for volume in volumes if volume.key in wishes])
    jobs = []
    for book_id, target in sorted(wishes.items(), key=lambda item: item[1].id):
        part = assigned.get(book_id)
        if part is None:
            if target.id == wish.id:
                target.status = WishStatus.NEEDS_ATTENTION
                target.status_message = (
                    f"Der Band ist im Sammel-Release {download.name} nicht zu erkennen. "
                    "Bitte von Hand importieren oder ein anderes Release wählen."
                )
                record_needs_attention(
                    session, target, target.status_message, download_id=download.id
                )
                await _parent(session, target)
            continue
        job = ImportJob(
            download_id=download.id,
            wish_id=target.id,
            book_id=book_id,
            edition_id=target.edition_id,
            source_path=part.path,
        )
        session.add(job)
        await session.flush()
        jobs.append(job)
        target.status = WishStatus.IMPORTING
        target.status_message = f"Aus dem Sammel-Release {download.name}: {part.name}"
        await _parent(session, target)
    record(
        session,
        "download.completed",
        f"Sammel-Release fertig: {download.name}, {len(jobs)} von {len(parts)} Teilen "
        "werden importiert",
        download_id=download.id,
        wish_id=download.wish_id,
        data={
            "pack": {
                "parts": [part.name for part in parts],
                "imports": {str(job.wish_id): job.source_path for job in jobs},
            }
        },
    )
    return jobs


async def _done_seeding(
    session: AsyncSession, download: Download, settings: DownloadSettings
) -> bool:
    """Remove only if allowed, seeded long enough, a limit is reached and the book is in."""
    if not settings.remove_when_done:
        return False
    seeded = download.seeding_seconds or 0
    if seeded < (download.min_seed_seconds or 0):
        return False
    ratio_limit = settings.seed_ratio_limit
    ratio_reached = ratio_limit is not None and (download.ratio or 0.0) >= ratio_limit
    time_reached = (
        settings.seed_time_limit_hours is not None
        and seeded >= settings.seed_time_limit_hours * 3600
    )
    if not (ratio_reached or time_reached):
        return False
    if await _ebook_waiting(session, download):
        return False
    # A pack has several imports: all of them have to be settled.
    return _settled(download, await _import_statuses(session, download))


async def _parent(session: AsyncSession, wish: Wish) -> None:
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)
