"""An in-memory Audiobookshelf for the chapter check: books with files and chapters."""

from collections.abc import Sequence
from itertools import pairwise

from audioarr.connections import NotConfiguredError
from audioarr.core.settings import AudiobookshelfSettings
from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.library.base import (
    LibraryAudioFile,
    LibraryChapter,
    LibraryItem,
    LibraryItemDetail,
)
from audioarr.integrations.metadata.base import Chapter, ChapterSet

from ..fakes import FakeAdapters

HOUR = 3600.0


def chapters(*bounds: float, names: Sequence[str] = ()) -> list[LibraryChapter]:
    """Chapters between the given times: ``chapters(0, 60, 120)`` are two."""
    return [
        LibraryChapter(
            start=start, end=end, title=names[index] if index < len(names) else f"Teil {index + 1}"
        )
        for index, (start, end) in enumerate(pairwise(bounds))
    ]


def audible(
    asin: str,
    *lengths: float,
    names: Sequence[str] = (),
    intro: float = 0.0,
    outro: float = 0.0,
    accurate: bool = True,
) -> ChapterSet:
    """Audible's chapters with these lengths in seconds, one after the other."""
    found = []
    offset = 0.0
    for index, length in enumerate(lengths):
        title = names[index] if index < len(names) else f"Kapitel {index + 1}"
        found.append(
            Chapter(title=title, start_ms=round(offset * 1000), length_ms=round(length * 1000))
        )
        offset += length
    return ChapterSet(
        provider_id=asin,
        chapters=found,
        runtime_ms=round(offset * 1000),
        intro_ms=round(intro * 1000),
        outro_ms=round(outro * 1000),
        accurate=accurate,
    )


class FakeChapterTools:
    """The part of ``LibraryTools`` the chapter check uses."""

    name = "Audiobookshelf"

    def __init__(self) -> None:
        self.details: dict[str, LibraryItemDetail] = {}
        self.batches: list[list[str]] = []
        self.written: list[tuple[str, list[LibraryChapter]]] = []
        self.down = False
        self.closed = 0

    def add(
        self,
        item_id: str,
        title: str,
        marks: Sequence[LibraryChapter] = (),
        *,
        files: Sequence[float] = (10 * HOUR,),
        asin: str | None = None,
    ) -> None:
        self.details[item_id] = LibraryItemDetail(
            item=LibraryItem(
                id=item_id,
                library_id="lib-books",
                path=f"/audiobooks/{title}",
                rel_path=title,
                title=title,
                asin=asin,
                duration_seconds=sum(files),
            ),
            audio_files=[
                LibraryAudioFile(index=index, rel_path=f"{index:02}.m4b", duration=length)
                for index, length in enumerate(files, start=1)
            ],
            chapters=list(marks),
        )

    def _check(self) -> None:
        if self.down:
            raise IntegrationUnavailableError("Audiobookshelf: not reachable")

    async def get_item_detail(self, item_id: str) -> LibraryItemDetail | None:
        self._check()
        found = self.details.get(item_id)
        return found.model_copy(deep=True) if found else None

    async def get_item_details(self, item_ids: Sequence[str]) -> list[LibraryItemDetail]:
        self._check()
        self.batches.append(list(item_ids))
        return [
            self.details[item_id].model_copy(deep=True)
            for item_id in item_ids
            if item_id in self.details
        ]

    async def set_chapters(self, item_id: str, chapters: list[LibraryChapter]) -> bool:
        self._check()
        self.written.append((item_id, list(chapters)))
        self.details[item_id] = self.details[item_id].model_copy(
            update={"chapters": list(chapters)}
        )
        return True

    async def aclose(self) -> None:
        self.closed += 1


class FakeChapterAdapters(FakeAdapters):
    def __init__(self, tools: FakeChapterTools) -> None:
        super().__init__()
        self.tools = tools

    def library_tools(self, settings: AudiobookshelfSettings) -> FakeChapterTools:
        if not settings.url or settings.token is None:
            raise NotConfiguredError("Audiobookshelf", ["url", "token"])
        return self.tools
