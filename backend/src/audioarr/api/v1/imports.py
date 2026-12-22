"""Imports: what was brought into the library, decisions on doubtful downloads, imports by
hand (AP-063, AP-144), and existing downloads to import by hand (AP-056)."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from audioarr.api.deps import (
    CurrentUserDep,
    ImportRunnerDep,
    MetadataDep,
    SessionDep,
    SettingsStoreDep,
)
from audioarr.core.catalog import CatalogError, add_edition
from audioarr.core.download_folder import FolderError, Source, list_existing
from audioarr.core.import_review import ImportReview, review
from audioarr.core.importer import ImportProblem, ProblemCode
from audioarr.core.imports import (
    ImportDecisionError,
    ManualImportError,
    check_manual_source,
    check_manual_wish,
    manual_import,
    problem_text,
    restart_import,
)
from audioarr.core.types import Language
from audioarr.db.models import Book, Edition, ImportJob, ImportStatus, Wish
from audioarr.integrations.base import IntegrationError

router = APIRouter()


class ProblemOut(BaseModel):
    code: ProblemCode
    text: str
    """German explanation for the UI."""
    detail: str
    rel_path: str
    overridable: bool
    """May be confirmed with ``accept``."""
    choices: list[str] = Field(default_factory=list)
    """For an ambiguous author or series folder: the folders that come into question."""


class ImportOut(BaseModel):
    id: int
    status: ImportStatus
    wish_id: int | None
    book_id: int | None
    download_id: int | None
    source_path: str
    target: str | None
    """Planned or reached folder, relative to the library folder."""
    problems: list[ProblemOut]
    """Block the import until fixed or, if overridable, accepted."""
    warnings: list[ProblemOut]
    accepted: list[ProblemCode]
    steps: list[dict[str, Any]]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunRequest(BaseModel):
    accept: list[ProblemCode] = Field(default_factory=list)
    """Problems to accept for this import. Only overridable ones are possible."""
    book_id: int | None = None
    """The files are this book instead (wrong match)."""
    edition_id: int | None = None
    """The files are this edition of the book."""


class ManualImport(BaseModel):
    """Import a folder or file from the download folders by hand."""

    source_path: str = Field(min_length=2, max_length=4096)
    """As AudioARR sees it, below qBittorrent's download folder."""
    wish_id: int | None = None
    """The wish this fulfils. Gives the book."""
    book_id: int | None = None
    """The book, if there is no wish."""
    edition_id: int | None = None
    edition_asin: str | None = Field(default=None, min_length=10, max_length=10)
    """An Audible edition from the catalog search: taken into the catalog, gives the book."""
    accept: list[ProblemCode] = Field(default_factory=list)

    @model_validator(mode="after")
    def _book_or_wish(self) -> "ManualImport":
        given = [self.wish_id, self.book_id, self.edition_asin]
        if sum(value is not None for value in given) != 1:
            raise ValueError("exactly one of wish_id, book_id and edition_asin is required")
        if self.edition_asin is not None and self.edition_id is not None:
            raise ValueError("edition_asin gives the edition")
        return self


class ParsedName(BaseModel):
    """What the release parser reads from a name."""

    title: str | None
    authors: list[str]
    series: str | None
    series_position: str | None
    language: Language | None
    format: str | None
    asin: str | None
    foreign_media: str | None
    """``video``, ``comic`` or ``ebook``: not an audiobook."""


class SuggestionOut(BaseModel):
    wish_id: int
    book_id: int
    title: str
    authors: list[str]


class ExistingDownload(BaseModel):
    name: str
    path: str
    """Absolute, as AudioARR sees it: the ``source_path`` of an import."""
    is_dir: bool
    audio_files: int
    audio_bytes: int
    subfolders: int
    """Folders directly inside: many of them means a category or a series to open."""
    complete: bool
    """``False``: too many files to look at all, the counts are too low."""
    modified_at: datetime | None
    parsed: ParsedName
    last_import: ImportOut | None
    """The newest import from exactly this path."""
    download_id: int | None
    """One of AudioARR's own downloads, imported on its own."""
    suggestion: SuggestionOut | None
    """An open wish whose book the name fits. Only a suggestion."""


class ExistingDownloads(BaseModel):
    roots: list[str]
    root: str
    folder: str
    entries: list[ExistingDownload]
    hidden: int
    """Entries without audio files or not audiobooks, listed with ``everything``."""
    complete: bool
    """``False``: the folder holds too many files, some counts are too low."""


def _problems(raw: list[dict[str, Any]]) -> list[ProblemOut]:
    out = []
    for entry in raw:
        problem = ImportProblem.model_validate(entry)
        out.append(
            ProblemOut(
                code=problem.code,
                text=problem_text(problem),
                detail=problem.detail,
                rel_path=problem.rel_path,
                overridable=problem.code.overridable,
                choices=list(problem.choices),
            )
        )
    return out


def import_out(job: ImportJob) -> ImportOut:
    result = job.result or {}
    plan = result.get("plan") or {}
    folders = plan.get("folders") or []
    return ImportOut(
        id=job.id,
        status=job.status,
        wish_id=job.wish_id,
        book_id=job.book_id,
        download_id=job.download_id,
        source_path=job.source_path,
        target=result.get("rel_path") or ("/".join(folders) if folders else None),
        problems=_problems(plan.get("problems", [])),
        warnings=_problems(result.get("warnings") or plan.get("warnings", [])),
        accepted=[ProblemCode(code) for code in result.get("accept", []) if code in ProblemCode],
        steps=list(job.steps or []),
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _existing(source: Source) -> ExistingDownload:
    entry, parsed, suggestion = source.entry, source.parsed, source.suggestion
    return ExistingDownload(
        name=entry.name,
        path=entry.path,
        is_dir=entry.is_dir,
        audio_files=entry.audio_files,
        audio_bytes=entry.audio_bytes,
        subfolders=entry.subfolders,
        complete=entry.complete,
        modified_at=entry.modified_at,
        parsed=ParsedName(
            title=parsed.title,
            authors=list(parsed.authors),
            series=parsed.series,
            series_position=parsed.series_position,
            language=parsed.language,
            format=parsed.format.value if parsed.format else None,
            asin=parsed.asin,
            foreign_media=parsed.foreign_media.value if parsed.foreign_media else None,
        ),
        last_import=import_out(source.last_import) if source.last_import else None,
        download_id=source.download_id,
        suggestion=SuggestionOut(
            wish_id=suggestion.wish_id,
            book_id=suggestion.book_id,
            title=suggestion.title,
            authors=list(suggestion.authors),
        )
        if suggestion
        else None,
    )


def _not_overridable(accept: list[ProblemCode]) -> None:
    refused = sorted(code.value for code in accept if not code.overridable)
    if refused:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Nicht bestätigbar: {', '.join(refused)}")


async def _book_and_edition(
    session: SessionDep, book_id: int, edition_id: int | None
) -> tuple[Book, Edition | None]:
    book = await session.get(Book, book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Buch {book_id} gibt es nicht")
    if edition_id is None:
        return book, None
    edition = await session.get(Edition, edition_id)
    if edition is None or edition.book_id != book.id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Ausgabe gehört nicht zu diesem Buch"
        )
    return book, edition


async def _load(session: SessionDep, import_id: int) -> ImportJob:
    job = await session.get(ImportJob, import_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Import {import_id} gibt es nicht")
    return job


@router.get("")
async def list_imports(
    session: SessionDep,
    status_filter: Annotated[list[ImportStatus] | None, Query(alias="status")] = None,
    wish_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ImportOut]:
    """Newest first. ``status=needs_attention`` lists what waits for a decision."""
    query = select(ImportJob)
    if status_filter:
        query = query.where(ImportJob.status.in_(status_filter))
    if wish_id is not None:
        query = query.where(ImportJob.wish_id == wish_id)
    query = query.order_by(ImportJob.created_at.desc(), ImportJob.id.desc())
    return [import_out(job) for job in await session.scalars(query.limit(limit).offset(offset))]


@router.get(
    "/existing",
    responses={status.HTTP_409_CONFLICT: {"description": "folder not allowed or missing"}},
)
async def existing_downloads(
    session: SessionDep,
    store: SettingsStoreDep,
    path: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
    everything: bool = False,
) -> ExistingDownloads:
    """What lies in a download folder, to import by hand (AP-056). Reads, changes nothing.

    ``path``: a folder in a download folder, else the first download folder. Without
    ``everything`` only entries with audio files that are not films, comics or e-books.
    """
    settings = store.current
    try:
        listing = await list_existing(
            session,
            (settings.qbittorrent, settings.sabnzbd),
            settings.library,
            path,
            everything=everything,
        )
    except FolderError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return ExistingDownloads(
        roots=listing.roots,
        root=listing.root,
        folder=listing.folder,
        entries=[_existing(source) for source in listing.sources],
        hidden=listing.hidden,
        complete=listing.complete,
    )


@router.get("/{import_id}")
async def get_import(import_id: int, session: SessionDep) -> ImportOut:
    return import_out(await _load(session, import_id))


@router.get("/{import_id}/review")
async def review_import(import_id: int, session: SessionDep) -> ImportReview:
    """What a person needs to decide about an import: the catalog and the download side by
    side, the release it came from, how far it is seeded. Reads, changes nothing."""
    found = await review(session, import_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Import {import_id} gibt es nicht")
    return found


@router.post(
    "/{import_id}/run",
    responses={status.HTTP_409_CONFLICT: {"description": "running, done, or not overridable"}},
)
async def run_again(
    import_id: int,
    session: SessionDep,
    runner: ImportRunnerDep,
    user: CurrentUserDep,
    body: RunRequest | None = None,
) -> ImportOut:
    """Run the import again, for example after fixing the catalog or accepting problems.

    ``accept`` adds to what was accepted before. Codes that cannot be accepted are refused.
    ``book_id``/``edition_id`` correct what the files are.
    """
    job = await _load(session, import_id)
    accept = body.accept if body else []
    book: Book | None = None
    edition: Edition | None = None
    try:
        if body is not None and body.book_id is not None:
            book, edition = await _book_and_edition(session, body.book_id, body.edition_id)
        elif body is not None and body.edition_id is not None and job.book_id is not None:
            _, edition = await _book_and_edition(session, job.book_id, body.edition_id)
        restart_import(session, job, by=user.name, accept=accept, book=book, edition=edition)
    except ImportDecisionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    await runner.enqueue([job.id], session=session)
    await session.commit()
    return import_out(job)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_409_CONFLICT: {"description": "path not allowed or wish closed"}},
)
async def import_by_hand(
    body: ManualImport,
    session: SessionDep,
    store: SettingsStoreDep,
    runner: ImportRunnerDep,
    metadata: MetadataDep,
    user: CurrentUserDep,
) -> ImportOut:
    """Import a folder from the download folders as a given book. Runs in the background.

    Open wishes for the book are fulfilled when the import is done.
    """
    _not_overridable(body.accept)
    settings = store.current
    try:
        source = check_manual_source(
            body.source_path, (settings.qbittorrent, settings.sabnzbd), settings.library
        )
    except ManualImportError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    wish = None
    if body.wish_id is not None:
        wish = await session.get(Wish, body.wish_id)
        if wish is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Wunsch {body.wish_id} gibt es nicht")
        try:
            check_manual_wish(wish)
        except ManualImportError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    edition_id = body.edition_id
    if body.edition_asin is not None:
        try:
            found = await metadata.get_edition(body.edition_asin.upper())
        except IntegrationError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
        if found is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"Audible kennt {body.edition_asin} nicht"
            )
        try:
            added = await add_edition(session, found)
        except CatalogError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
        book_id, edition_id = added.book_id, added.id
    else:
        # The validator guarantees one of them, and a wish here always has a book.
        book_id = wish.book_id if wish is not None and wish.book_id else body.book_id or 0
    book, edition = await _book_and_edition(session, book_id, edition_id)
    job = await manual_import(
        session, source, book=book, by=user.name, wish=wish, edition=edition, accept=body.accept
    )
    await runner.enqueue([job.id], session=session)
    await session.commit()
    return import_out(job)
