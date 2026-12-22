"""The M4B job against a simulated Audiobookshelf that works on real files (UP-07)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.crypto import SecretCipher
from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.core.settings import SettingsStore
from audioarr.db.models import (
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Job,
    LibraryItem,
    M4bConversion,
    M4bStatus,
    Mp3Policy,
    QualityProfile,
)
from audioarr.integrations.library.base import LibraryChapter
from audioarr.integrations.metadata.base import Chapter
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.m4b import M4B_CONVERT, M4B_SWEEP, M4bRequestError, M4bRunner
from audioarr.jobs.registry import JobContext, RetryLater

from ..fakes import FakeMetadata
from .fakes import (
    ITEM,
    M4B_CONTENT,
    PARTS,
    REL,
    FakeLibraryTools,
    FakeM4bAdapters,
    FakeProbe,
    imported_book,
)

type Sessions = async_sessionmaker[AsyncSession]


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class FakeProgress:
    """Audiobookshelf's socket, as far as the job sees it."""

    def __init__(self) -> None:
        self.values: dict[str, float] = {}
        self.watched = 0

    def watch(self) -> None:
        self.watched += 1

    def progress(self, item_id: str) -> float | None:
        return self.values.get(item_id)


@dataclass
class Env:
    sessions: Sessions
    store: SettingsStore
    tools: FakeLibraryTools
    metadata: FakeMetadata
    runner: M4bRunner
    clock: Clock
    library: Path
    downloads: Path
    probe: FakeProbe | None = None
    progress: FakeProgress | None = None

    def prober(self, path: Path) -> ProbeResult:
        assert self.probe is not None
        return self.probe(path)


@pytest.fixture
async def env(session_factory: Sessions, tmp_path: Path) -> Env:
    store = SettingsStore(session_factory, SecretCipher.load_or_create(tmp_path / "secret.key"))
    await store.load()
    library = tmp_path / "books"
    downloads = tmp_path / "downloads"
    library.mkdir()
    downloads.mkdir()
    await store.update("library", {"root": str(library)})
    await store.update(
        "audiobookshelf",
        {"url": "http://abs.test", "token": "abs-token", "library_id": "lib-books"},
    )
    tools = FakeLibraryTools(library)
    metadata = FakeMetadata()
    registry = JobRegistry()
    queue = JobQueue(session_factory, registry)
    clock = Clock()
    holder: dict[str, Env] = {}
    progress = FakeProgress()
    runner = M4bRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, FakeM4bAdapters(tools)),
        metadata=metadata,
        queue=queue,
        prober=lambda path: holder["env"].prober(path),
        progress=progress,
        clock=clock,
    )
    runner.register(registry)
    environment = Env(
        session_factory, store, tools, metadata, runner, clock, library, downloads, None, progress
    )
    holder["env"] = environment
    return environment


def _context(payload: dict[str, Any], kind: str = M4B_CONVERT) -> JobContext:
    return JobContext(job_id=1, kind=kind, payload=payload, attempt=1, max_attempts=5)


async def _imported(
    env: Env,
    files: dict[str, bytes],
    *,
    codec: str = "aac",
    stage: DownloadStage = DownloadStage.SEEDING,
    link: bool = True,
) -> int:
    """A book imported by hardlinks from a download. Returns the import job id."""
    job_id, env.probe = await imported_book(
        env.sessions, env.tools, env.downloads, files, codec=codec, stage=stage, link=link
    )
    return job_id


async def _conversion(env: Env) -> M4bConversion:
    async with env.sessions() as session:
        conversion = await session.scalar(select(M4bConversion).order_by(M4bConversion.id.desc()))
        assert conversion is not None
        return conversion


async def _events(env: Env) -> list[str]:
    async with env.sessions() as session:
        return list(
            await session.scalars(
                select(HistoryEvent.event_type)
                .where(HistoryEvent.event_type.like("m4b.%"))
                .order_by(HistoryEvent.id)
            )
        )


async def _convert(env: Env, payload: dict[str, Any]) -> Any:
    return await env.runner.convert(_context(payload))


async def test_seeded_aac_files_become_one_m4b_and_the_download_stays_intact(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    first_download = env.downloads / "Die Jagd beginnt" / "01 - Teil 1.m4a"

    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})

    conversion = await _conversion(env)
    assert conversion.status is M4bStatus.ENCODING
    assert conversion.mode == "copy"
    assert env.tools.encodes[0][1].codec == "copy"
    # AP-077: the first library file has its own data now, the download keeps its inode.
    first_library = env.library / REL / "01 - Teil 1.m4a"
    assert first_library.stat().st_nlink == 1
    assert first_download.stat().st_nlink == 1
    assert (env.library / REL / "02 - Teil 2.m4a").stat().st_nlink == 2
    assert env.tools.rescans == [ITEM]
    # AP-072: details and chapters are set before the encoder starts.
    book = env.tools.books[ITEM]
    assert book.metadata is not None
    assert book.metadata.title == "Die Jagd beginnt"
    assert book.metadata.language == "German"
    assert [(ref.name, ref.sequence) for ref in book.metadata.series or []] == [
        ("Das Rad der Zeit", "2")
    ]
    assert [chapter.title for chapter in book.chapters] == ["Kapitel 1", "Kapitel 2", "Kapitel 3"]

    # Still encoding: the job comes back.
    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion.id})

    env.tools.finish_encode(ITEM)
    result = await _convert(env, {"conversion_id": conversion.id})

    assert result == {"status": "completed"}
    conversion = await _conversion(env)
    assert conversion.status is M4bStatus.COMPLETED
    assert conversion.message == "Eine M4B mit 3 Kapiteln: 02 - Die Jagd beginnt.m4b"
    assert first_download.read_bytes() == b"A" * 4000
    assert (env.library / REL / "02 - Die Jagd beginnt.m4b").read_bytes() == M4B_CONTENT
    assert await _events(env) == ["m4b.started", "m4b.completed"]


async def test_a_second_run_of_the_import_hook_does_not_start_twice(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})

    assert len(env.tools.encodes) == 1
    async with env.sessions() as session:
        assert len(list(await session.scalars(select(M4bConversion)))) == 1


async def test_mp3_stays_as_it_is_unless_the_profile_converts(env: Env) -> None:
    job_id = await _imported(env, {"01.mp3": b"ID3" * 100, "02.mp3": b"ID3" * 100}, codec="mp3")

    assert await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM}) == {
        "status": "skipped",
        "reason": "MP3: Umwandeln kodiert neu, das Profil erlaubt es nicht",
    }
    assert env.tools.encodes == []
    assert (env.library / REL / "01.mp3").stat().st_nlink == 2
    assert await _events(env) == []

    async with env.sessions() as session:
        profile = await session.scalar(select(QualityProfile))
        assert profile is not None
        profile.mp3_policy = Mp3Policy.CONVERT
        await session.commit()
    conversion = await _conversion(env)
    async with env.sessions() as session:
        loaded = await session.get(M4bConversion, conversion.id)
        assert loaded is not None
        await env.runner.retry(session, loaded, requested_by="user:alex")
    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion.id})
    assert env.tools.encodes[0][1].codec == "aac"
    assert env.tools.encodes[0][1].bitrate == "64k"


async def test_after_seeding_waits_and_then_needs_no_copy(env: Env) -> None:
    await env.store.update("m4b", {"timing": "after_seeding"})
    job_id = await _imported(env, PARTS)

    assert await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM}) == {
        "status": "waiting"
    }
    assert (await _conversion(env)).status is M4bStatus.WAITING
    assert await env.runner.sweep(_context({}, M4B_SWEEP)) == {"started": 0}

    async with env.sessions() as session:
        download = await session.scalar(select(Download))
        assert download is not None
        download.stage = DownloadStage.REMOVED
        await session.commit()
    assert await env.runner.sweep(_context({}, M4B_SWEEP)) == {"started": 1}
    conversion = await _conversion(env)
    assert conversion.status is M4bStatus.PENDING
    async with env.sessions() as session:
        queued = list(await session.scalars(select(Job.payload).where(Job.kind == M4B_CONVERT)))
    assert {"conversion_id": conversion.id} in queued

    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion.id})
    # The torrent is gone: no copy, the encoder may write into the shared file.
    assert (env.library / REL / "01 - Teil 1.m4a").stat().st_nlink == 2
    assert env.tools.rescans == []
    steps = (await _conversion(env)).steps
    assert any(step["name"] == "protect" and step["status"] == "skipped" for step in steps)


async def test_after_seeding_has_a_latest_date(env: Env) -> None:
    await env.store.update("m4b", {"timing": "after_seeding", "max_wait_days": 30})
    job_id = await _imported(env, PARTS)
    await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    conversion = await _conversion(env)
    assert conversion.wait_until == env.clock.now + timedelta(days=30)

    env.clock.now += timedelta(days=31)
    assert await env.runner.sweep(_context({}, M4B_SWEEP)) == {"started": 1}
    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion.id})
    # Still seeded: with a copy.
    assert (env.library / REL / "01 - Teil 1.m4a").stat().st_nlink == 1


async def test_manual_timing_starts_nothing_on_its_own(env: Env) -> None:
    await env.store.update("m4b", {"timing": "manual"})
    job_id = await _imported(env, PARTS)

    assert await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM}) == {"skipped": True}
    async with env.sessions() as session:
        assert await session.scalar(select(M4bConversion)) is None
        item = await session.scalar(select(LibraryItem))
        assert item is not None
        conversion = await env.runner.start(session, item, requested_by="user:alex")
    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion.id})
    assert (env.library / REL / "01 - Teil 1.m4a").stat().st_nlink == 1


async def test_a_changed_download_file_is_reported(env: Env) -> None:
    """If the copy were missing, the encoder would overwrite the seeded file: alarm."""
    await env.store.update("m4b", {"always_copy": False})
    job_id = await _imported(env, PARTS, stage=DownloadStage.REMOVED)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    conversion = await _conversion(env)
    env.tools.finish_encode(ITEM)

    assert (await _convert(env, {"conversion_id": conversion.id}))["status"] == "failed"
    conversion = await _conversion(env)
    assert conversion.error is not None
    assert conversion.error.startswith(
        "Dateien im Download-Ordner haben sich verändert: 01 - Teil 1.m4a"
    )
    assert "m4b.seed_changed" in await _events(env)


async def test_a_failed_encode_leaves_the_multi_file_book(env: Env) -> None:
    await env.store.update("m4b", {"ffmpeg_fallback": False})
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    env.tools.finish_encode(ITEM, broken=True)

    result = await _convert(env, {"conversion_id": (await _conversion(env)).id})

    assert result["status"] == "failed"
    conversion = await _conversion(env)
    assert conversion.message == "Nicht umgewandelt, das Buch bleibt als Mehrdatei-Buch"
    assert conversion.error is not None and "3 Dateien statt einer M4B" in conversion.error
    assert len(list((env.library / REL).glob("*.m4a"))) == 3
    async with env.sessions() as session:
        job = await session.get(ImportJob, job_id)
        assert job is not None and job.status is ImportStatus.COMPLETED


async def test_a_wrong_length_fails_the_check(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    env.tools.finish_encode(ITEM)
    assert env.probe is not None
    env.probe.duration_offset = -120.0

    await _convert(env, {"conversion_id": (await _conversion(env)).id})

    conversion = await _conversion(env)
    assert conversion.status is M4bStatus.FAILED
    assert conversion.message == "Die M4B hat Mängel, bitte prüfen"
    assert conversion.error == "Laufzeit 28.0 min statt 30.0 min"


async def test_audiobookshelf_must_see_the_same_files(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    env.tools.wrong_ino = True

    result = await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})

    assert result["status"] == "failed"
    assert "unterschiedliche Dateien" in result["error"]
    assert env.tools.encodes == []
    assert (env.library / REL / "01 - Teil 1.m4a").stat().st_nlink == 2


async def test_one_encode_at_a_time(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    env.tools.tasks_broken = True
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    assert env.tools.encodes == []
    assert (await _conversion(env)).message == "Wartet, bis eine andere Umwandlung fertig ist"


async def test_a_task_list_that_fails_while_encoding_is_survived(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    conversion_id = (await _conversion(env)).id
    env.tools.tasks_broken = True
    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion_id})

    env.tools.finish_encode(ITEM)
    assert await _convert(env, {"conversion_id": conversion_id}) == {"status": "completed"}


async def test_an_endless_encode_is_cancelled(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    env.clock.now += timedelta(hours=7)

    assert await _convert(env, {"conversion_id": (await _conversion(env)).id}) == {
        "status": "failed"
    }
    assert env.tools.cancelled == [ITEM]
    assert (await _conversion(env)).error == "Die Umwandlung lief länger als 6 Stunden"


async def test_generic_chapters_wait_for_a_review_if_wanted(env: Env) -> None:
    await env.store.update("m4b", {"review_generic_chapters": True})
    job_id = await _imported(env, PARTS)

    assert await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM}) == {
        "status": "review"
    }
    conversion = await _conversion(env)
    assert conversion.status is M4bStatus.REVIEW
    assert env.tools.encodes == []

    async with env.sessions() as session:
        loaded = await session.get(M4bConversion, conversion.id)
        assert loaded is not None
        with pytest.raises(M4bRequestError):
            await env.runner.rename_chapters(session, loaded, ["Prolog"], requested_by="user:e")
        await env.runner.rename_chapters(
            session, loaded, ["Prolog", "Die Jagd", "Epilog"], requested_by="user:alex"
        )
    assert (await _conversion(env)).status is M4bStatus.PENDING
    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": conversion.id})
    assert [chapter.title for chapter in env.tools.books[ITEM].chapters] == [
        "Prolog",
        "Die Jagd",
        "Epilog",
    ]


async def test_catalog_chapters_are_used_when_they_fit(env: Env) -> None:
    env.metadata.get_chapters = _chapters  # type: ignore[method-assign]
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})

    assert [chapter.title for chapter in env.tools.books[ITEM].chapters] == [
        "Prolog",
        "Der Schatten",
    ]


async def _chapters(provider_id: str, *, language: Any = None) -> list[Chapter]:
    return [
        Chapter(title="Prolog", start_ms=0, length_ms=600_000),
        Chapter(title="Der Schatten", start_ms=600_000, length_ms=1_200_000),
    ]


async def test_new_names_after_the_merge_are_embedded_into_the_unlinked_m4b(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    env.tools.finish_encode(ITEM)
    await _convert(env, {"conversion_id": (await _conversion(env)).id})

    async with env.sessions() as session:
        loaded = await session.get(M4bConversion, (await _conversion(env)).id)
        assert loaded is not None and loaded.status is M4bStatus.COMPLETED
        await env.runner.rename_chapters(
            session, loaded, ["Eins", "Zwei", "Drei"], requested_by="user:alex"
        )

    assert [chapter.title for chapter in env.tools.books[ITEM].chapters] == ["Eins", "Zwei", "Drei"]
    assert env.tools.embedded == [ITEM]


async def test_cancel_while_encoding(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    async with env.sessions() as session:
        loaded = await session.get(M4bConversion, (await _conversion(env)).id)
        assert loaded is not None
        await env.runner.cancel(session, loaded, requested_by="user:alex")

    assert env.tools.cancelled == [ITEM]
    assert (await _conversion(env)).status is M4bStatus.CANCELLED
    assert await _events(env) == ["m4b.started", "m4b.cancelled"]


async def test_backups_are_purged_only_if_wanted(env: Env) -> None:
    await env.store.update("m4b", {"purge_backups": True})
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    env.tools.finish_encode(ITEM)
    await _convert(env, {"conversion_id": (await _conversion(env)).id})

    assert env.tools.purged == 1


async def test_without_audiobookshelf_nothing_happens(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    await env.store.update("audiobookshelf", {"url": ""})

    await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})

    conversion = await _conversion(env)
    assert conversion.status is M4bStatus.FAILED
    assert conversion.message == "Audiobookshelf ist nicht eingerichtet"


async def test_prepared_chapters_are_kept_with_embedded_ones(env: Env) -> None:
    job_id = await _imported(env, PARTS)
    env.tools.books[ITEM].embedded = {
        "01 - Teil 1.m4a": [
            LibraryChapter(start=0, end=300, title="Prolog"),
            LibraryChapter(start=300, end=600, title="Der Wolf"),
        ]
    }
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})

    assert [chapter.title for chapter in env.tools.books[ITEM].chapters] == [
        "Prolog",
        "Der Wolf",
        "Kapitel 3",
        "Kapitel 4",
    ]


async def test_the_percentage_comes_from_audiobookshelfs_socket(env: Env) -> None:
    assert env.progress is not None
    job_id = await _imported(env, PARTS)
    with pytest.raises(RetryLater):
        await _convert(env, {"import_job_id": job_id, "abs_item_id": ITEM})
    assert env.progress.watched == 1
    env.progress.values[ITEM] = 42.04

    with pytest.raises(RetryLater):
        await _convert(env, {"conversion_id": (await _conversion(env)).id})

    conversion = await _conversion(env)
    assert conversion.progress == 42.0
    assert env.progress.watched == 2
    env.progress.values[ITEM] = 55.55
    assert env.runner.live_progress(conversion) == 55.5
    env.tools.finish_encode(ITEM)
    await _convert(env, {"conversion_id": conversion.id})
    finished = await _conversion(env)
    assert finished.status is M4bStatus.COMPLETED
    assert env.runner.live_progress(finished) is None
