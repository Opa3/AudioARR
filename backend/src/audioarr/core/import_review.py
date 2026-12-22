"""Everything a person needs to decide about an import that stopped, in one place.

An import waits for a decision when the files do not fit the catalog (the audio is much
shorter than the book, the language differs, ...). To decide, one has to see both sides: what
the catalog says, what the download holds, which release it came from and how far it is
seeded. ``review`` collects that from the stored plan, the catalog and the download row;
nothing is read from disk.
"""

import posixpath
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core.downloads import COMPLETE_STAGES, release_protocol
from audioarr.core.imports import import_target, load_import
from audioarr.core.seeding import is_satisfied
from audioarr.core.types import Language
from audioarr.db.models import Download, DownloadStage, ImportJob, Release

_FOUND_MINUTES = re.compile(r"found (\d+) min")


class ReviewCatalog(BaseModel):
    """What the catalog says the book is."""

    title: str
    subtitle: str | None
    authors: list[str]
    narrators: list[str]
    series: str | None
    series_position: str | None
    language: Language | None
    runtime_minutes: int | None
    abridged: bool | None
    asin: str | None


class ReviewFound(BaseModel):
    """What the audio files of the download are."""

    files: int
    bytes: int
    duration_seconds: float | None
    formats: list[str]
    bitrate_kbps: int | None
    tag_title: str | None
    tag_language: str | None


class ReviewRelease(BaseModel):
    """The search hit the download came from."""

    id: int
    title: str
    indexer_name: str
    protocol: str
    """``torrent`` or ``usenet``."""
    size_bytes: int | None
    seeders: int | None
    audio_format: str | None
    bitrate_kbps: int | None
    abridged: bool | None
    language: Language | None
    info_url: str | None


class ReviewDownload(BaseModel):
    """The download in the client and how far it is seeded."""

    id: int
    name: str
    client: str
    stage: DownloadStage
    size_bytes: int | None
    ratio: float | None
    seeding_seconds: int | None
    min_seed_seconds: int | None
    seed_satisfied: bool
    """Seeded its minimum time (or has none): taking it away costs nothing."""
    completed_at: datetime | None
    release: ReviewRelease | None


class ImportReview(BaseModel):
    import_id: int
    catalog: ReviewCatalog | None
    found: ReviewFound | None
    runtime_deviation: float | None
    """Found against expected runtime, ``-0.46``: 46 % shorter than the catalog says."""
    download: ReviewDownload | None
    replaceable: bool
    """The download is complete and sits there: another release may replace it."""


async def review(session: AsyncSession, import_job_id: int) -> ImportReview | None:
    """``None`` if the import does not exist."""
    job = await load_import(session, import_job_id)
    if job is None:
        return None
    catalog = _catalog(job)
    found = _found(job)
    deviation = None
    if (
        catalog is not None
        and catalog.runtime_minutes
        and found is not None
        and found.duration_seconds
    ):
        expected = catalog.runtime_minutes * 60
        deviation = round((found.duration_seconds - expected) / expected, 3)
    download = await session.get(Download, job.download_id) if job.download_id else None
    release = (
        await session.get(Release, download.release_id)
        if download is not None and download.release_id
        else None
    )
    return ImportReview(
        import_id=job.id,
        catalog=catalog,
        found=found,
        runtime_deviation=deviation,
        download=_download(download, release),
        replaceable=(
            download is not None
            and download.removed_at is None
            and download.stage in COMPLETE_STAGES
        ),
    )


def _catalog(job: ImportJob) -> ReviewCatalog | None:
    if job.book is None:
        return None
    target = import_target(job)
    return ReviewCatalog(
        title=target.title,
        subtitle=target.subtitle,
        authors=target.authors,
        narrators=target.narrators,
        series=target.series,
        series_position=target.series_position,
        language=target.language,
        runtime_minutes=target.runtime_minutes,
        abridged=target.abridged,
        asin=target.asin,
    )


def _found(job: ImportJob) -> ReviewFound | None:
    plan: dict[str, Any] = (job.result or {}).get("plan") or {}
    stored = plan.get("found")
    if isinstance(stored, dict):
        return ReviewFound(
            files=stored.get("files", 0),
            bytes=stored.get("bytes", 0),
            duration_seconds=stored.get("duration_seconds"),
            formats=list(stored.get("formats") or []),
            bitrate_kbps=stored.get("bitrate_kbps"),
            tag_title=stored.get("tag_title"),
            tag_language=stored.get("tag_language"),
        )
    # A plan stored before ``found`` existed: file names and sizes are there, and the planner
    # wrote the length it found into the detail of a runtime problem.
    files = plan.get("files") or []
    if not files:
        return None
    seconds = None
    for entry in plan.get("problems", []) + plan.get("warnings", []):
        if match := _FOUND_MINUTES.search(str(entry.get("detail", ""))):
            seconds = float(int(match[1]) * 60)
    suffixes = {
        posixpath.splitext(str(entry.get("name", "")))[1].lstrip(".").lower() for entry in files
    }
    return ReviewFound(
        files=len(files),
        bytes=sum(int(entry.get("size", 0)) for entry in files),
        duration_seconds=seconds,
        formats=sorted(suffix for suffix in suffixes if suffix),
        bitrate_kbps=None,
        tag_title=None,
        tag_language=None,
    )


def _download(download: Download | None, release: Release | None) -> ReviewDownload | None:
    if download is None:
        return None
    return ReviewDownload(
        id=download.id,
        name=download.name,
        client=download.client,
        stage=download.stage,
        size_bytes=download.size_bytes,
        ratio=download.ratio,
        seeding_seconds=download.seeding_seconds,
        min_seed_seconds=download.min_seed_seconds,
        seed_satisfied=is_satisfied(download),
        completed_at=download.completed_at,
        release=_release(release),
    )


def _release(release: Release | None) -> ReviewRelease | None:
    if release is None:
        return None
    return ReviewRelease(
        id=release.id,
        title=release.title,
        indexer_name=release.indexer_name,
        protocol=release_protocol(release).value,
        size_bytes=release.size_bytes,
        seeders=release.seeders,
        audio_format=release.audio_format.value if release.audio_format else None,
        bitrate_kbps=release.bitrate_kbps,
        abridged=release.abridged,
        language=release.language,
        info_url=release.info_url,
    )
