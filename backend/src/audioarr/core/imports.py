"""The database side of an import (AP-063, AP-067, flow part of AP-144).

``core.importer`` works on files only. This module decides what the files are according to the
catalog, keeps the state of an ``import_jobs`` row, records the result as a library item and
checks what Audiobookshelf shows afterwards.
"""

import posixpath
import re
from collections.abc import Collection, Iterable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from audioarr.core.blocklist import block_download
from audioarr.core.catalog import rank_editions, remember_folders
from audioarr.core.history import record
from audioarr.core.importer import (
    ImportOutcome,
    ImportPlan,
    ImportProblem,
    ImportTarget,
    ProblemCode,
    SourceAnalysis,
)
from audioarr.core.library.inventory import settle_wishes
from audioarr.core.settings import (
    DownloadClientSettings,
    LibrarySettings,
    QbittorrentSettings,
    SabnzbdSettings,
)
from audioarr.core.types import known_day
from audioarr.core.upgrades import upgrade_after_import
from audioarr.core.wishes import (
    OPEN_STATUSES,
    close_waiting_imports,
    owned_elsewhere,
    refresh_parent,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    AudioFormat,
    Book,
    BookAuthor,
    Download,
    Edition,
    ImportJob,
    ImportStatus,
    LibraryItem,
    SeriesBook,
    Wish,
    WishStatus,
)
from audioarr.integrations.download_clients.paths import PathMapping, to_local_path
from audioarr.integrations.library.base import LibraryItem as ServerItem
from audioarr.integrations.library.base import normalize_rel_path
from audioarr.integrations.metadata.base import Chapter

ACTIVE_IMPORT_STATUSES = frozenset(
    {ImportStatus.PENDING, ImportStatus.ANALYZING, ImportStatus.IMPORTING, ImportStatus.VERIFYING}
)

SOURCE_UNUSABLE = frozenset(
    {
        ProblemCode.SYMLINK,
        ProblemCode.FORBIDDEN_FILE,
        ProblemCode.ARCHIVE,
        ProblemCode.INCOMPLETE_DOWNLOAD,
        ProblemCode.NO_AUDIO,
        ProblemCode.UNREADABLE_AUDIO,
        ProblemCode.VIDEO_CONTENT,
    }
)
"""The download itself is unusable: its release is blocked and the wish searched again."""

SOURCE_OUT_OF_REACH = frozenset({ProblemCode.SOURCE_MISSING, ProblemCode.SOURCE_UNREADABLE})
"""A wrong path or missing permissions say nothing about the release: a person looks, and the
import can be run again."""

PROBLEM_TEXT: dict[ProblemCode, str] = {
    ProblemCode.SOURCE_MISSING: "Der Download liegt nicht am gemeldeten Ort",
    ProblemCode.SOURCE_UNREADABLE: "AudioARR darf den Download nicht lesen",
    ProblemCode.SYMLINK: "Der Download enthält Verknüpfungen",
    ProblemCode.FORBIDDEN_FILE: "Der Download enthält ein Programm",
    ProblemCode.ARCHIVE: "Der Download enthält ein Archiv",
    ProblemCode.INCOMPLETE_DOWNLOAD: "Der Download ist unvollständig",
    ProblemCode.UNKNOWN_FILE_TYPE: "Unbekannte Dateiart im Download",
    ProblemCode.NO_AUDIO: "Keine Audiodateien im Download",
    ProblemCode.UNREADABLE_AUDIO: "Audiodatei nicht lesbar",
    ProblemCode.VIDEO_CONTENT: "Der Download enthält ein Video",
    ProblemCode.MIXED_FORMATS: "Audiodateien in verschiedenen Formaten",
    ProblemCode.NESTED_FOLDERS: "Unterordner, vielleicht mehrere Bücher",
    ProblemCode.ORDER_UNCLEAR: "Reihenfolge der Dateien unklar",
    ProblemCode.ORDER_CONFLICT: "Dateinamen und Tags geben verschiedene Reihenfolgen",
    ProblemCode.MISSING_PARTS: "Teile fehlen",
    ProblemCode.DURATION_UNKNOWN: "Laufzeit unbekannt",
    ProblemCode.TITLE_MISSING: "Im Katalog fehlt der Titel",
    ProblemCode.AUTHOR_MISSING: "Im Katalog fehlt der Autor",
    ProblemCode.LANGUAGE_MISSING: "Im Katalog fehlt die Sprache",
    ProblemCode.POSITION_MISSING: "Im Katalog fehlt die Bandnummer",
    ProblemCode.INVALID_NAME: "Aus dem Katalog entsteht kein gültiger Ordnername",
    ProblemCode.UNSAFE_PATH: "Unsicherer Zielpfad",
    ProblemCode.AUTHOR_FOLDER_AMBIGUOUS: "Mehrere Autorenordner kommen infrage",
    ProblemCode.SERIES_FOLDER_AMBIGUOUS: "Mehrere Serienordner kommen infrage",
    ProblemCode.SERIES_LANGUAGE_UNKNOWN: "Sprache des vorhandenen Serienordners unbekannt",
    ProblemCode.SERIES_FOLDER_ELSEWHERE: "Die Serie liegt schon unter einem anderen Autor",
    ProblemCode.TARGET_EXISTS: "Der Zielordner gibt es schon mit anderem Inhalt",
    ProblemCode.DUPLICATE_POSITION: "Die Bandnummer ist in der Serie schon belegt",
    ProblemCode.ALREADY_IN_LIBRARY: "Das Buch ist schon in der Bibliothek",
    ProblemCode.LANGUAGE_MISMATCH: "Die Sprache der Dateien passt nicht zum Katalog",
    ProblemCode.RUNTIME_MISMATCH: "Die Laufzeit weicht stark vom Katalog ab",
    ProblemCode.RUNTIME_DEVIATION: "Die Laufzeit weicht etwas vom Katalog ab",
    ProblemCode.TAGS_DIFFER: "Die Tags der Dateien nennen einen anderen Titel",
    ProblemCode.CHAPTERS_NOT_USED: "Kapitel aus dem Katalog passen nicht",
    ProblemCode.COVER_MISSING: "Kein Cover",
    ProblemCode.COVER_INVALID: "Cover nicht lesbar",
    ProblemCode.COVER_SMALL: "Cover in geringer Auflösung",
    ProblemCode.SOURCE_PERMISSIONS: "Dateien im Download nur für den Besitzer lesbar",
}


AMBIGUOUS_FOLDERS = frozenset(
    {ProblemCode.AUTHOR_FOLDER_AMBIGUOUS, ProblemCode.SERIES_FOLDER_AMBIGUOUS}
)
"""Problems a person solves by choosing one of the folders (``choose_folder``)."""


class ManualImportError(Exception):
    """A folder cannot be imported by hand. The message is shown to the user."""


class ImportDecisionError(Exception):
    """An import cannot be run again as asked. The message is shown to the user."""


def client_list(
    clients: DownloadClientSettings | Sequence[DownloadClientSettings],
) -> list[DownloadClientSettings]:
    if isinstance(clients, QbittorrentSettings | SabnzbdSettings):
        return [clients]
    return list(clients)


def download_roots(clients: DownloadClientSettings | Sequence[DownloadClientSettings]) -> list[str]:
    """Folders a manual import may read from, as AudioARR sees them: the download folder of
    each client (qBittorrent, SABnzbd) and the local side of its path mappings."""
    roots: list[str] = []
    for settings in client_list(clients):
        mappings = [PathMapping(remote=m.remote, local=m.local) for m in settings.path_mappings]
        roots.extend(mapping.local for mapping in mappings)
        if settings.save_path:
            roots.append(to_local_path(settings.save_path, mappings))
    normalized = [posixpath.normpath(root) for root in roots if root.startswith("/")]
    return list(dict.fromkeys(normalized))


def check_manual_source(
    source_path: str,
    qbittorrent: DownloadClientSettings | Sequence[DownloadClientSettings],
    library: LibrarySettings,
) -> str:
    """The normalized path if a manual import may read it, else ``ManualImportError``.

    Only below the download folders, never inside the library. Whether the path exists is
    the analysis' business (``source_missing``).
    """
    if not source_path.startswith("/"):
        raise ManualImportError("Bitte einen absoluten Pfad angeben")
    path = posixpath.normpath(source_path)
    roots = download_roots(qbittorrent)
    if not roots:
        raise ManualImportError(
            "Kein Download-Ordner bekannt: in den Einstellungen von qBittorrent oder SABnzbd "
            "den Speicherort oder eine Pfadzuordnung angeben"
        )
    if not any(_inside(path, root) and path != root for root in roots):
        raise ManualImportError(f"Nur Ordner unterhalb von {', '.join(roots)} sind erlaubt")
    if _inside(path, posixpath.normpath(library.root)):
        raise ManualImportError("Der Ordner liegt schon in der Bibliothek")
    return path


def check_manual_wish(wish: Wish) -> None:
    """A wish an import by hand may fulfil: one book (a volume too), still open."""
    if wish.book_id is None:
        raise ManualImportError("Nur Wünsche für einzelne Bücher")
    if wish.status not in OPEN_STATUSES:
        raise ManualImportError("Der Wunsch ist abgeschlossen")


async def manual_import(
    session: AsyncSession,
    source: str,
    *,
    book: Book,
    by: str,
    wish: Wish | None = None,
    edition: Edition | None = None,
    accept: Collection[ProblemCode] = (),
) -> ImportJob:
    """An import by hand of ``source`` (as ``check_manual_source`` returns it) as ``book``, for
    ``wish`` (``check_manual_wish``). Flushes, does not commit and does not queue it
    (``ImportRunner.enqueue``). ``accept``: only codes that are ``overridable``."""
    refused = sorted(code.value for code in accept if not code.overridable)
    if refused:
        raise ManualImportError(f"Nicht bestätigbar: {', '.join(refused)}")
    job = ImportJob(
        source_path=source,
        wish_id=wish.id if wish else None,
        book_id=book.id,
        edition_id=edition.id if edition else None,
        result={"accept": sorted(code.value for code in accept), "manual": True},
    )
    session.add(job)
    await session.flush()
    record(
        session,
        "import.manual",
        f"Import von Hand: {source}",
        actor=f"user:{by}",
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=book.id,
    )
    return job


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


_RUNTIME_DETAIL = re.compile(r"expected (\d+) min, found (\d+) min")
_LANGUAGE_DETAIL = re.compile(r"tags say (\w+), catalog says (\w+)")


_CHAPTER_DETAIL = re.compile(r"chapters end at (\d+) s, audio is (?:(\d+) s|unknown)")
_DETAILS = {
    "empty": "leere Datei",
    "no audio stream": "keine Tonspur",
    "linked file is readable only by its owner": "die verlinkte Datei kann nur ihr Besitzer lesen",
    "track tags give a different order than the file names": (
        "Tags und Dateinamen ergeben verschiedene Reihenfolgen"
    ),
    "neither file names nor track tags number every file": (
        "weder Dateinamen noch Tags nummerieren jede Datei"
    ),
    "library folder is not absolute": "der Bibliotheksordner ist kein absoluter Pfad",
    "download and library folder overlap": "Download- und Bibliotheksordner überschneiden sich",
    "not readable": "nicht lesbar",
    "link or file instead of a folder": "ein Link oder eine Datei statt eines Ordners",
    "the book to replace contains the target folder": (
        "das zu ersetzende Buch enthält den Zielordner"
    ),
    "the book to replace contains other books": "das zu ersetzende Buch enthält weitere Bücher",
    "folder is not empty": "der Ordner ist nicht leer",
    "catalog cover is no usable image": "das Cover aus dem Katalog ist kein brauchbares Bild",
}


def minutes_text(minutes: int) -> str:
    """``1496`` as ``24 h 56 min``."""
    hours, rest = divmod(max(minutes, 0), 60)
    return f"{hours} h {rest} min" if hours else f"{rest} min"


def detail_text(problem: ImportProblem) -> str:
    """The data of a problem in German. The importer words some of them in English."""
    runtime = _RUNTIME_DETAIL.fullmatch(problem.detail)
    if runtime and problem.code in (ProblemCode.RUNTIME_MISMATCH, ProblemCode.RUNTIME_DEVIATION):
        expected, found = int(runtime[1]), int(runtime[2])
        return f"Katalog {minutes_text(expected)}, Download {minutes_text(found)}"
    language = _LANGUAGE_DETAIL.fullmatch(problem.detail)
    if language and problem.code is ProblemCode.LANGUAGE_MISMATCH:
        return f"Tags: {language[1]}, Katalog: {language[2]}"
    chapters = _CHAPTER_DETAIL.fullmatch(problem.detail)
    if chapters and problem.code is ProblemCode.CHAPTERS_NOT_USED:
        audio = f"{chapters[2]} s" if chapters[2] else "unbekannt"
        return f"Kapitel bis {chapters[1]} s, Ton {audio}"
    words = _DETAILS.get(problem.detail)
    if words:
        return f"{problem.rel_path}: {words}" if problem.rel_path else words
    return problem.detail or problem.rel_path


def problem_text(problem: ImportProblem) -> str:
    text = PROBLEM_TEXT.get(problem.code, problem.code.value)
    where = detail_text(problem)
    return f"{text} ({where})" if where else text


async def load_import(session: AsyncSession, import_job_id: int) -> ImportJob | None:
    """An import job with everything ``import_target`` needs."""
    return await session.scalar(
        select(ImportJob)
        .where(ImportJob.id == import_job_id)
        .options(
            selectinload(ImportJob.book).options(
                selectinload(Book.author_links).selectinload(BookAuthor.author),
                selectinload(Book.series_links).selectinload(SeriesBook.series),
                selectinload(Book.editions),
            ),
            selectinload(ImportJob.edition),
            selectinload(ImportJob.wish).options(
                selectinload(Wish.edition),
                selectinload(Wish.quality_profile),
                selectinload(Wish.replaces_item),
            ),
        )
        .execution_options(populate_existing=True)
    )


def import_edition(job: ImportJob) -> Edition | None:
    """The edition the files are: set on the job, pinned by the wish, else the best one."""
    if job.edition is not None:
        return job.edition
    if job.wish is not None and job.wish.edition is not None:
        return job.wish.edition
    if job.book is None or not job.book.editions:
        return None
    profile = job.wish.quality_profile if job.wish is not None else None
    return rank_editions(job.book.editions, profile)[0]


def import_target(
    job: ImportJob, *, cover: bytes | None = None, chapters: Iterable[Chapter] = ()
) -> ImportTarget:
    """What the files are according to the catalog. ``job`` must come from ``load_import``."""
    book = job.book
    if book is None:
        raise ValueError("the import job has no book")
    edition = import_edition(job)
    primary = next((link for link in book.series_links if link.is_primary), None)
    authors = [link.author for link in book.author_links]
    replaced = _replaced(job)
    return ImportTarget(
        title=book.title,
        subtitle=book.subtitle,
        authors=[author.name for author in authors],
        narrators=list(edition.narrators) if edition else [],
        series=primary.series.name if primary else None,
        series_position=primary.position if primary else None,
        language=book.language,
        asin=edition.asin if edition else None,
        isbn=edition.isbn if edition else None,
        publisher=edition.publisher if edition else None,
        release_date=known_day(edition.release_date if edition else None)
        or known_day(book.release_date),
        description=book.description or (edition.description if edition else None),
        abridged=edition.abridged if edition else None,
        runtime_minutes=edition.runtime_minutes if edition else None,
        cover_url=edition.cover_url if edition else None,
        cover=cover,
        chapters=list(chapters),
        author_folder=authors[0].folder_name if authors else None,
        series_folder=primary.series.folder_name if primary else None,
        book_folder=book.folder_name,
        replaces=replaced.path if replaced is not None else None,
    )


def _replaced(job: ImportJob) -> LibraryItem | None:
    """The library item an upgrade wish replaces, if it is still there."""
    item = job.wish.replaces_item if job.wish is not None else None
    if item is None or item.is_missing:
        return None
    return item


def accepted(job: ImportJob) -> set[ProblemCode]:
    """Problem codes a person confirmed for this import."""
    codes = (job.result or {}).get("accept", [])
    return {ProblemCode(code) for code in codes if code in ProblemCode}


def stored_problems(job: ImportJob) -> list[ImportProblem]:
    """The problems the import stopped with, from its stored plan."""
    plan: dict[str, Any] = (job.result or {}).get("plan") or {}
    return [ImportProblem.model_validate(entry) for entry in plan.get("problems", [])]


def restart_import(
    session: AsyncSession,
    job: ImportJob,
    *,
    by: str,
    accept: Collection[ProblemCode] = (),
    book: Book | None = None,
    edition: Edition | None = None,
    note: str | None = None,
) -> list[str]:
    """Let an import that stopped or failed run again. Returns every code accepted so far.
    Does not queue it (``ImportRunner.enqueue``) and does not commit.

    ``accept`` adds to what was accepted before, only codes that are ``overridable``.
    ``book``/``edition`` say what the files are instead (wrong match); ``edition`` alone is
    another edition of the same book. ``note`` adds what else was decided to the history.
    """
    if job.status in ACTIVE_IMPORT_STATUSES or job.status is ImportStatus.COMPLETED:
        raise ImportDecisionError("Der Import läuft oder ist abgeschlossen")
    refused = sorted(code.value for code in accept if not code.overridable)
    if refused:
        raise ImportDecisionError(f"Nicht bestätigbar: {', '.join(refused)}")
    if book is not None:
        job.book_id = book.id
        job.edition_id = edition.id if edition else None
    elif edition is not None:
        job.edition_id = edition.id
    result = job.result or {}
    codes = sorted({*result.get("accept", []), *(code.value for code in accept)})
    job.result = {**result, "accept": codes}
    job.status = ImportStatus.PENDING
    job.error = None
    job.finished_at = None
    message = "Import erneut gestartet"
    if note:
        message += f", {note}"
    if codes:
        message += f", bestätigt: {', '.join(codes)}"
    record(
        session,
        "import.retried",
        message,
        actor=f"user:{by}",
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=job.book_id,
        data={"accept": codes, **({"note": note} if note else {})},
    )
    return codes


def folder_choices(job: ImportJob) -> dict[ProblemCode, tuple[str, ...]]:
    """The folders an import offers that stopped at an ambiguous author or series folder, per
    problem. A plan stored before the choices were kept offers none: running the import again
    plans anew and keeps them."""
    return {
        problem.code: problem.choices
        for problem in stored_problems(job)
        if problem.code in AMBIGUOUS_FOLDERS and problem.choices
    }


def choose_folder(job: ImportJob, folder: str) -> str:
    """Put the book into ``folder``, one of the ``folder_choices`` of ``job``: its author (the
    first one) or its series keeps it as folder name, so the next books land there as well.
    Returns what was chosen, in words for the history. ``job`` from ``load_import``."""
    choices = folder_choices(job)
    book = job.book
    code = next((code for code, names in choices.items() if folder in names), None)
    if code is ProblemCode.AUTHOR_FOLDER_AMBIGUOUS and book is not None and book.author_links:
        book.author_links[0].author.folder_name = folder
        return f"Autorenordner „{folder}“ gewählt"
    primary = next((link for link in book.series_links if link.is_primary), None) if book else None
    if code is ProblemCode.SERIES_FOLDER_AMBIGUOUS and primary is not None:
        primary.series.folder_name = folder
        return f"Serienordner „{folder}“ gewählt"
    offered = [f"„{name}“" for names in choices.values() for name in names]
    if not offered:
        raise ImportDecisionError("Der Import bietet keine Ordner zur Wahl an")
    raise ImportDecisionError(f"„{folder}“ steht nicht zur Wahl, nur {', '.join(offered)}")


def step(
    job: ImportJob, name: str, status: str, message: str | None = None, now: datetime | None = None
) -> None:
    """Append to the step log. A new list, so that the JSON column notices the change."""
    entry: dict[str, Any] = {"name": name, "status": status, "at": (now or utcnow()).isoformat()}
    if message:
        entry["message"] = message
    job.steps = [*(job.steps or []), entry]


def _stored_plan(plan: ImportPlan) -> dict[str, Any]:
    """The plan for ``import_jobs.result``, without the cover image itself (megabytes)."""
    return plan.model_dump(mode="json", exclude={"cover": {"data"}})


def _set_result(job: ImportJob, **values: Any) -> None:
    job.result = {**(job.result or {}), **values}


async def _set_wish(
    session: AsyncSession, job: ImportJob, status: WishStatus, message: str
) -> None:
    wish = await session.get(Wish, job.wish_id) if job.wish_id else None
    if wish is None or wish.status not in OPEN_STATUSES:
        return
    wish.status = status
    wish.status_message = message
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)


async def start_analysis(session: AsyncSession, job: ImportJob) -> None:
    job.status = ImportStatus.ANALYZING
    job.started_at = job.started_at or utcnow()
    job.error = None
    step(job, "analyze", "started")
    await _set_wish(session, job, WishStatus.IMPORTING, "Download wird geprüft")


async def stop_for_problems(
    session: AsyncSession, job: ImportJob, plan: ImportPlan, blocking: list[ImportProblem]
) -> bool:
    """The plan cannot be carried out as it is. Returns ``True`` if the wish is searched again.

    A download that is unusable in itself (program, archive, no audio) blocks its release and
    the wish goes back to the search. Anything else waits for a person.
    """
    _set_result(job, plan=_stored_plan(plan))
    texts = "; ".join(problem_text(problem) for problem in blocking)
    codes = {problem.code for problem in blocking}
    if codes & SOURCE_UNUSABLE and not codes & SOURCE_OUT_OF_REACH:
        job.status = ImportStatus.FAILED
        job.error = texts
        job.finished_at = utcnow()
        step(job, "plan", "failed", texts)
        download = await session.get(Download, job.download_id) if job.download_id else None
        if download is not None:
            await block_download(session, download, f"Download unbrauchbar: {texts}")
        await _set_wish(
            session,
            job,
            WishStatus.NOT_FOUND,
            f"Download unbrauchbar ({texts}). Das Release ist gesperrt, es wird erneut gesucht.",
        )
        record(
            session,
            "import.rejected",
            f"Download unbrauchbar: {texts}",
            import_job_id=job.id,
            wish_id=job.wish_id,
            book_id=job.book_id,
            download_id=job.download_id,
            data={"problems": [problem.code.value for problem in blocking]},
        )
        return True
    job.status = ImportStatus.NEEDS_ATTENTION
    step(job, "plan", "needs_attention", texts)
    await _set_wish(
        session, job, WishStatus.NEEDS_ATTENTION, f"Import braucht eine Entscheidung: {texts}"
    )
    record(
        session,
        "import.needs_attention",
        f"Import braucht eine Entscheidung: {texts}",
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=job.book_id,
        data={"problems": [problem.code.value for problem in blocking]},
    )
    return False


async def present_at_target(
    session: AsyncSession, job: ImportJob, plan: ImportPlan, blocking: Sequence[ImportProblem]
) -> LibraryItem | None:
    """The book's library item in the very folder the import would fill, if it is there.

    The planner only sees a folder with other files in it (``target_exists``), which nothing
    can be imported into. If that folder holds this book, also as another Audible edition of it
    (``owned_elsewhere``: Audible lists some books twice, and a list of someone's Audible
    library may carry the other ASIN), the download is not needed and nobody has anything to
    decide. Not for an upgrade, which replaces on purpose, and not when an edition or a
    narrator was asked for: then the edition there may be the reason for the wish.
    """
    book = job.book
    if book is None or not any(p.code is ProblemCode.TARGET_EXISTS for p in blocking):
        return None
    wish = job.wish
    if job.edition_id is not None or (
        wish is not None
        and (
            wish.replaces_item_id is not None
            or wish.edition_id is not None
            or bool(wish.wanted_narrator)
        )
    ):
        return None
    items = list(
        await session.scalars(
            select(LibraryItem).where(
                LibraryItem.book_id == book.id, LibraryItem.is_missing.is_(False)
            )
        )
    )
    elsewhere = (await owned_elsewhere(session, [book])).get(book.id)
    if elsewhere is not None:
        other = await session.get(LibraryItem, elsewhere)
        if other is not None:
            items.append(other)
    target = normalize_rel_path(plan.rel_path)
    return next((item for item in items if normalize_rel_path(item.path) == target), None)


async def settle_as_present(
    session: AsyncSession, job: ImportJob, plan: ImportPlan, item: LibraryItem
) -> None:
    """End an import whose book is in its target folder already, and fulfil its wish."""
    message = f"Schon in der Bibliothek: {item.path}"
    _set_result(job, plan=_stored_plan(plan))
    job.status = ImportStatus.CANCELLED
    job.error = message
    job.finished_at = utcnow()
    step(job, "plan", "cancelled", message)
    wish = await session.get(Wish, job.wish_id) if job.wish_id else None
    if wish is None or wish.status not in OPEN_STATUSES:
        return
    wish.status = WishStatus.FULFILLED
    wish.status_message = message
    wish.fulfilled_at = job.finished_at
    if wish.parent_id is not None:
        await refresh_parent(session, wish.parent_id)
    record(
        session,
        "wish.found_in_library",
        message,
        import_job_id=job.id,
        wish_id=wish.id,
        book_id=job.book_id,
        download_id=job.download_id,
        data={"rel_path": item.path, "library_item_id": item.id},
    )
    await close_waiting_imports(session, [wish.id], message, keep=job.id)


def start_transfer(job: ImportJob, plan: ImportPlan) -> None:
    _set_result(job, plan=_stored_plan(plan))
    job.status = ImportStatus.IMPORTING
    step(job, "analyze", "done")
    step(job, "transfer", "started", plan.rel_path)


async def fail(session: AsyncSession, job: ImportJob, message: str) -> None:
    job.status = ImportStatus.FAILED
    job.error = message
    job.finished_at = utcnow()
    step(job, "import", "failed", message)
    await _set_wish(session, job, WishStatus.NEEDS_ATTENTION, f"Import fehlgeschlagen: {message}")
    record(
        session,
        "import.failed",
        f"Import fehlgeschlagen: {message}",
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=job.book_id,
        download_id=job.download_id,
    )


async def record_outcome(
    session: AsyncSession,
    job: ImportJob,
    plan: ImportPlan,
    outcome: ImportOutcome,
    analysis: SourceAnalysis,
) -> LibraryItem:
    """The files are in the library: remember the folder and wait for Audiobookshelf.

    For an upgrade the replaced item is forgotten if it was in another folder; in the same
    folder its row is reused.
    """
    replaced = _replaced(job)
    if replaced is not None and replaced.path != outcome.rel_path:
        record(
            session,
            "import.replaced",
            f"Ersetzt: {replaced.path}"
            + (f", die alte Fassung liegt in {outcome.recycled}" if outcome.recycled else ""),
            import_job_id=job.id,
            wish_id=job.wish_id,
            book_id=job.book_id,
            data={"replaced": replaced.path, "recycled": outcome.recycled},
        )
        if job.wish is not None:
            job.wish.replaces_item = None
        await session.delete(replaced)
        await session.flush()
    elif replaced is not None and outcome.recycled:
        record(
            session,
            "import.replaced",
            f"Ersetzt: {replaced.path}, die alte Fassung liegt in {outcome.recycled}",
            import_job_id=job.id,
            wish_id=job.wish_id,
            book_id=job.book_id,
            data={"replaced": replaced.path, "recycled": outcome.recycled},
        )
    item = await session.scalar(select(LibraryItem).where(LibraryItem.path == outcome.rel_path))
    if item is None:
        item = LibraryItem(path=outcome.rel_path)
        session.add(item)
    edition = import_edition(job)
    item.book_id = job.book_id
    item.edition_id = edition.id if edition else None
    item.import_job_id = job.id
    item.managed = True
    item.is_missing = False
    names = [planned.name for planned in plan.files]
    item.files = [
        {"path": name, "size": audio.size, "duration": audio.duration, "format": audio.format}
        for name, audio in zip(names, analysis.audio_files, strict=False)
    ]
    item.file_count = len(names)
    item.size_bytes = sum(audio.size for audio in analysis.audio_files)
    item.duration_seconds = analysis.total_duration
    formats = {audio.format for audio in analysis.audio_files}
    item.audio_format = (
        AudioFormat(formats.pop()) if len(formats) == 1 and _known_format(formats) else None
    )
    item.language = job.book.language if job.book else None
    item.last_scanned_at = utcnow()

    _remember_folders(job, plan)
    _set_result(
        job,
        rel_path=outcome.rel_path,
        outcome=outcome.status.value,
        files=[file.model_dump(mode="json") for file in outcome.files],
        warnings=[problem.model_dump(mode="json") for problem in outcome.warnings],
    )
    job.status = ImportStatus.VERIFYING
    step(job, "transfer", "done", outcome.status.value)
    await _set_wish(
        session, job, WishStatus.IMPORTING, "Im Bibliotheksordner, Audiobookshelf wird geprüft"
    )
    await session.flush()
    record(
        session,
        "import.transferred",
        f"In die Bibliothek gelegt: {outcome.rel_path}",
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=job.book_id,
        download_id=job.download_id,
        data={"rel_path": outcome.rel_path, "status": outcome.status.value},
    )
    return item


def _known_format(formats: Collection[str]) -> bool:
    return all(value in AudioFormat for value in formats)


def _remember_folders(job: ImportJob, plan: ImportPlan) -> None:
    """Keep the folder names in the catalog, so that the next volume lands next to this one."""
    if job.book is not None:
        remember_folders(job.book, plan.folders)


def check_server_item(target: ImportTarget, found: ServerItem) -> list[str]:
    """What Audiobookshelf shows differently from the catalog. Empty: all is well."""
    differences = []
    if target.series:
        match = next((ref for ref in found.series if _same_text(ref.name, target.series)), None)
        if match is None:
            shown = ", ".join(ref.name for ref in found.series) or "keine"
            differences.append(f"Serie „{target.series}“ fehlt (Audiobookshelf zeigt: {shown})")
        elif not _same_position(match.sequence, target.series_position):
            differences.append(
                f"Band {match.sequence or '?'} statt {target.series_position or '?'}"
            )
    if not _same_text(found.title, target.title):
        differences.append(f"Titel „{found.title}“ statt „{target.title}“")
    return differences


def _same_text(left: str | None, right: str | None) -> bool:
    return (left or "").strip().casefold() == (right or "").strip().casefold()


def _same_position(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return left == right
    try:
        return float(left) == float(right)
    except ValueError:
        return left.strip() == right.strip()


async def complete(
    session: AsyncSession,
    job: ImportJob,
    item: LibraryItem | None,
    *,
    server_item: ServerItem | None,
    message: str,
) -> None:
    """The book is in the library and, if Audiobookshelf is set up, shown in the right place."""
    job.status = ImportStatus.COMPLETED
    job.finished_at = utcnow()
    step(job, "verify", "done", message)
    if item is not None and server_item is not None:
        item.abs_item_id = server_item.id
        item.abs_library_id = server_item.library_id
    wish = await session.get(Wish, job.wish_id) if job.wish_id else None
    if wish is not None and wish.status in OPEN_STATUSES:
        wish.status = WishStatus.FULFILLED
        wish.status_message = message
        wish.fulfilled_at = job.finished_at
        if wish.parent_id is not None:
            await refresh_parent(session, wish.parent_id)
    if wish is not None:
        # An earlier import of the wish that waited for a decision, e.g. before this one by hand.
        await close_waiting_imports(session, [wish.id], message, keep=job.id)
    record(
        session,
        "import.completed",
        message,
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=job.book_id,
        download_id=job.download_id,
        data={"rel_path": item.path if item else None},
    )
    if item is not None:
        # Other wishes for the book, e.g. after an import by hand without a wish.
        await settle_wishes(session, [item])
        await upgrade_after_import(session, item, wish, now=utcnow())


async def verification_failed(session: AsyncSession, job: ImportJob, message: str) -> None:
    job.status = ImportStatus.NEEDS_ATTENTION
    job.error = message
    step(job, "verify", "needs_attention", message)
    await _set_wish(session, job, WishStatus.NEEDS_ATTENTION, message)
    record(
        session,
        "import.needs_attention",
        message,
        import_job_id=job.id,
        wish_id=job.wish_id,
        book_id=job.book_id,
    )
