"""An in-memory Audiobookshelf that works on real files, to test the M4B jobs."""

import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import NotConfiguredError
from audioarr.core.catalog import add_edition
from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.core.importer.models import ProbeChapter
from audioarr.core.settings import AudiobookshelfSettings
from audioarr.db.models import Download, DownloadStage, ImportJob, ImportStatus
from audioarr.db.models import LibraryItem as LibraryRow
from audioarr.integrations.base import ConnectionTestResult, IntegrationUnavailableError
from audioarr.integrations.library.base import (
    EncodeOptions,
    LibraryAudioFile,
    LibraryChapter,
    LibraryItem,
    LibraryItemDetail,
    LibraryMetadataUpdate,
    LibrarySeriesRef,
    LibraryTask,
)

from ..fakes import RAD_2, FakeAdapters

AUDIO_SUFFIXES = (".mp3", ".m4a", ".m4b", ".flac", ".ogg", ".opus")
M4B_CONTENT = b"ftypM4B merged audio"
REL = "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
ITEM = "li_rad2"
PARTS = {
    "01 - Teil 1.m4a": b"A" * 4000,
    "02 - Teil 2.m4a": b"B" * 4000,
    "03 - Teil 3.m4a": b"C" * 4000,
}


@dataclass
class FakeBook:
    rel_path: str
    title: str
    codec: str = "aac"
    duration: float = 600.0
    """Of each original file."""
    parts: int = 1
    bitrate: int = 64_000
    tag_titles: dict[str, str] = field(default_factory=dict)
    embedded: dict[str, list[LibraryChapter]] = field(default_factory=dict)
    chapters: list[LibraryChapter] = field(default_factory=list)
    metadata: LibraryMetadataUpdate | None = None


class FakeLibraryTools:
    """``LibraryTools`` over a library folder on disk.

    ``finish_encode`` does what Audiobookshelf 2.38 does at the end of an encode: it writes the
    M4B into the first audio file (truncating it), renames that file and moves the others away.
    """

    name = "Audiobookshelf"

    def __init__(self, library: Path) -> None:
        self.library = library
        self.books: dict[str, FakeBook] = {}
        self.tasks: list[LibraryTask] = []
        self.encodes: list[tuple[str, EncodeOptions]] = []
        self.rescans: list[str] = []
        self.cancelled: list[str] = []
        self.embedded: list[str] = []
        self.purged = 0
        self.tasks_broken = False
        """``GET /api/tasks`` answers 500, as it may while encoding."""
        self.wrong_ino = False
        self.closed = 0

    def add(self, item_id: str, book: FakeBook) -> FakeBook:
        self.books[item_id] = book
        return book

    def _folder(self, item_id: str) -> Path:
        return self.library / self.books[item_id].rel_path

    def _files(self, item_id: str) -> list[Path]:
        folder = self._folder(item_id)
        return sorted(
            path
            for path in folder.iterdir()
            if path.suffix.lower() in AUDIO_SUFFIXES and not path.name.startswith(".")
        )

    async def get_item_detail(self, item_id: str) -> LibraryItemDetail | None:
        book = self.books.get(item_id)
        if book is None:
            return None
        files = self._files(item_id)
        audio = []
        for index, path in enumerate(files, start=1):
            info = path.stat()
            merged = path.suffix == ".m4b" and len(files) == 1
            audio.append(
                LibraryAudioFile(
                    index=index,
                    ino=str(info.st_ino + (1 if self.wrong_ino else 0)),
                    rel_path=path.name,
                    size=info.st_size,
                    duration=book.duration * (book.parts if merged else 1),
                    bitrate=book.bitrate,
                    codec="aac" if merged else book.codec,
                    channels=2,
                    tag_title=book.tag_titles.get(path.name),
                    chapters=book.embedded.get(path.name, []),
                )
            )
        series = book.metadata.series if book.metadata and book.metadata.series else []
        return LibraryItemDetail(
            item=LibraryItem(
                id=item_id,
                library_id="lib-books",
                path=f"/audiobooks/{book.rel_path}",
                rel_path=book.rel_path,
                title=book.metadata.title if book.metadata and book.metadata.title else book.title,
                series=[LibrarySeriesRef(name=ref.name, sequence=ref.sequence) for ref in series],
            ),
            audio_files=audio,
            chapters=list(book.chapters),
        )

    async def get_item_details(self, item_ids: Sequence[str]) -> list[LibraryItemDetail]:
        found = [await self.get_item_detail(item_id) for item_id in item_ids]
        return [detail for detail in found if detail is not None]

    async def rescan_item(self, item_id: str) -> str:
        self.rescans.append(item_id)
        return "UPDATED"

    async def update_metadata(self, item_id: str, update: LibraryMetadataUpdate) -> bool:
        self.books[item_id].metadata = update
        return True

    async def set_chapters(self, item_id: str, chapters: list[LibraryChapter]) -> bool:
        self.books[item_id].chapters = list(chapters)
        return True

    async def start_m4b_encode(self, item_id: str, options: EncodeOptions) -> None:
        self.encodes.append((item_id, options))
        self.tasks.append(LibraryTask(id=f"task-{item_id}", action="encode-m4b", item_id=item_id))

    def finish_encode(self, item_id: str, *, broken: bool = False) -> None:
        """End the encode like Audiobookshelf. ``broken``: it failed before touching files."""
        self.tasks = [task for task in self.tasks if task.item_id != item_id]
        if broken:
            return
        files = self._files(item_id)
        first = files[0]
        # copyToExisting: open the first original for writing (truncate) and write the M4B.
        with first.open("wb") as target:
            target.write(M4B_CONTENT)
        first.rename(self._folder(item_id) / f"{self._folder(item_id).name}.m4b")
        for other in files[1:]:
            other.unlink()

    async def cancel_m4b_encode(self, item_id: str) -> bool:
        self.cancelled.append(item_id)
        before = len(self.tasks)
        self.tasks = [task for task in self.tasks if task.item_id != item_id]
        return len(self.tasks) < before

    async def list_tasks(self) -> list[LibraryTask]:
        if self.tasks_broken:
            raise IntegrationUnavailableError(
                "Audiobookshelf: server error (HTTP 500)", status_code=500
            )
        return list(self.tasks)

    async def embed_metadata(self, item_id: str, *, force_chapters: bool = True) -> None:
        self.embedded.append(item_id)

    async def purge_item_cache(self) -> None:
        self.purged += 1

    async def test(self) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True, message="Audiobookshelf: connected", version="2.38.0")

    async def aclose(self) -> None:
        self.closed += 1


class FakeM4bAdapters(FakeAdapters):
    def __init__(self, tools: FakeLibraryTools) -> None:
        super().__init__()
        self.tools = tools

    def library_tools(self, settings: AudiobookshelfSettings) -> FakeLibraryTools:
        if not settings.url or settings.token is None:
            raise NotConfiguredError("Audiobookshelf", ["url", "token"])
        return self.tools

    def library_target(self, settings: AudiobookshelfSettings) -> FakeLibraryTools:  # type: ignore[override]
        if not settings.url or settings.token is None:
            raise NotConfiguredError("Audiobookshelf", ["url", "token"])
        return self.tools


class FakeProbe:
    """ffprobe of the merged file: what the fake Audiobookshelf embedded."""

    def __init__(self, tools: FakeLibraryTools, item_id: str, *, files: int) -> None:
        self.tools = tools
        self.item_id = item_id
        self.files = files
        self.duration_offset = 0.0
        self.calls: list[Path] = []

    def __call__(self, path: Path) -> ProbeResult:
        self.calls.append(path)
        book = self.tools.books[self.item_id]
        tags: dict[str, str] = {}
        if book.metadata is not None:
            tags["title"] = book.metadata.title or book.title
            if book.metadata.series:
                ref = book.metadata.series[0]
                tags["grouping"] = f"{ref.name} #{ref.sequence}" if ref.sequence else ref.name
        else:
            tags["title"] = book.title
        return ProbeResult(
            format_name="mov,mp4,m4a,3gp,3g2,mj2",
            duration=book.duration * self.files + self.duration_offset,
            codec="aac",
            tags=tags,
            chapters=[
                ProbeChapter(title=chapter.title, start=chapter.start, end=chapter.end)
                for chapter in book.chapters
            ],
            has_audio=True,
        )


async def imported_book(
    sessions: async_sessionmaker[AsyncSession],
    tools: FakeLibraryTools,
    downloads: Path,
    files: dict[str, bytes],
    *,
    codec: str = "aac",
    stage: DownloadStage = DownloadStage.SEEDING,
    link: bool = True,
) -> tuple[int, FakeProbe]:
    """Book 2 of "Das Rad der Zeit", imported by hardlinks from a download.

    Returns the import job id and an ffprobe stand-in for the merged file.
    """
    source = downloads / "Die Jagd beginnt"
    source.mkdir()
    target = tools.library / REL
    target.mkdir(parents=True)
    plan_files = []
    for name, content in files.items():
        (source / name).write_bytes(content)
        if link:
            os.link(source / name, target / name)
        else:
            (target / name).write_bytes(content)
        plan_files.append({"source": str(source / name), "name": name, "size": len(content)})
    async with sessions() as session:
        edition = await add_edition(session, RAD_2)
        download = Download(name="Die Jagd beginnt", stage=stage)
        session.add(download)
        await session.flush()
        job = ImportJob(
            download_id=download.id,
            book_id=edition.book_id,
            edition_id=edition.id,
            source_path=str(source),
            status=ImportStatus.COMPLETED,
            result={"rel_path": REL, "plan": {"files": plan_files}},
        )
        session.add(job)
        await session.flush()
        session.add(
            LibraryRow(
                path=REL,
                managed=True,
                import_job_id=job.id,
                book_id=edition.book_id,
                abs_item_id=ITEM,
            )
        )
        await session.commit()
        job_id = job.id
    tools.add(ITEM, FakeBook(REL, "Die Jagd beginnt", codec=codec, parts=len(files)))
    return job_id, FakeProbe(tools, ITEM, files=len(files))
