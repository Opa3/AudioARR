"""AudioARR's own M4B pipeline (AP-079): the ffmpeg call, moving the files, and the M4B job
with ``engine = ffmpeg``, with real audio files where ffmpeg is installed."""

import asyncio
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.connections import Adapters
from audioarr.core.crypto import SecretCipher
from audioarr.core.importer.ffprobe import ProbeResult, run_ffprobe
from audioarr.core.m4b import ffmpeg
from audioarr.core.m4b.chapters import PreparedChapter
from audioarr.core.m4b.ffmpeg import (
    FfmpegMerger,
    MergeRequest,
    MergeState,
    MergeTags,
    build_command,
    concat_list,
    ffmetadata,
    parse_progress,
)
from audioarr.core.m4b.protect import ProtectionError
from audioarr.core.m4b.rules import MergeMode
from audioarr.core.settings import SettingsStore
from audioarr.db.models import HistoryEvent, LibraryItem, M4bConversion, M4bStatus
from audioarr.integrations.library.base import EncodeOptions
from audioarr.jobs import JobQueue, JobRegistry
from audioarr.jobs.m4b import M4B_CONVERT, M4bRunner
from audioarr.jobs.registry import JobContext, RetryLater

from ..fakes import FakeMetadata
from ..importer.corpus import tools as audio_tools
from .fakes import ITEM, REL, FakeLibraryTools, FakeM4bAdapters, imported_book

type Sessions = async_sessionmaker[AsyncSession]

TAGS = MergeTags(
    title="Die Jagd beginnt",
    authors=["Robert Jordan"],
    narrators=["Helmut Krauss"],
    grouping="Das Rad der Zeit #2",
)
CHAPTERS = [
    PreparedChapter(start=0.0, end=2.0, title="Prolog; = #1"),
    PreparedChapter(start=2.0, end=4.0, title="Kapitel 1"),
    PreparedChapter(start=4.0, end=6.0, title="Kapitel 2"),
]


def _request(
    paths: list[str], mode: MergeMode = MergeMode.ENCODE, cover: str | None = None
) -> MergeRequest:
    return MergeRequest(
        inputs=paths,
        durations=[2.0] * len(paths),
        mode=mode,
        options=EncodeOptions(
            codec="copy" if mode is MergeMode.COPY else "aac", bitrate="64k", channels=1
        ),
        sample_rate=22050,
        chapters=CHAPTERS[: len(paths)],
        tags=TAGS,
        cover=cover,
    )


# --- the files and the call ---------------------------------------------------------------------


def test_ffmetadata_escapes_and_lists_chapters_in_milliseconds() -> None:
    text = ffmetadata(TAGS.model_copy(update={"description": "Zeile 1\nZeile 2"}), CHAPTERS[:1])

    assert text.startswith(";FFMETADATA1\ntitle=Die Jagd beginnt\nartist=Robert Jordan\n")
    assert "composer=Helmut Krauss\n" in text
    assert "grouping=Das Rad der Zeit \\#2\n" in text
    assert "description=Zeile 1\\\nZeile 2\n" in text
    assert "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=2000\ntitle=Prolog\\; \\= \\#1\n" in text


def test_concat_list_quotes_single_quotes() -> None:
    assert concat_list(["/b/It's 1.mp3"]) == "file '/b/It'\\''s 1.mp3'\n"


def test_encode_joins_with_the_concat_filter_and_copy_with_the_demuxer(tmp_path: Path) -> None:
    encode = build_command(_request(["/b/1.mp3", "/b/2.mp3"], cover="/b/cover.jpg"), tmp_path)
    copy = build_command(_request(["/b/1.m4a", "/b/2.m4a"], MergeMode.COPY), tmp_path)

    assert encode.count("-i") == 4  # two files, the metadata, the cover
    graph = encode[encode.index("-filter_complex") + 1]
    assert "[0:a:0]aresample=22050,aformat=sample_fmts=fltp:channel_layouts=mono[a0]" in graph
    assert graph.endswith("[a0][a1]concat=n=2:v=0:a=1[out]")
    assert encode[encode.index("-map_metadata") + 1] == "2"
    assert encode[encode.index("3:v:0") - 1 : encode.index("3:v:0") + 5] == [
        "-map",
        "3:v:0",
        "-c:v",
        "copy",
        "-disposition:v:0",
        "attached_pic",
    ]
    assert encode[encode.index("-c:a") : encode.index("-c:a") + 6] == [
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        "-ac",
        "1",
    ]
    assert ["-f", "concat", "-safe", "0", "-i", str(tmp_path / "files.txt")] == copy[
        copy.index("concat") - 1 : copy.index("concat") + 5
    ]
    assert copy[copy.index("-c:a") + 1] == "copy"
    assert copy[-3:] == ["-f", "mp4", str(tmp_path / "merged.m4b")]


def test_very_many_files_go_through_the_demuxer(tmp_path: Path) -> None:
    paths = [f"/b/{index}.mp3" for index in range(ffmpeg.MAX_FILTER_INPUTS + 1)]

    command = build_command(_request(paths), tmp_path)

    assert "-filter_complex" not in command
    assert command.count("-i") == 2


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("out_time_us=3000000", 50.0),
        ("out_time_ms=6000000", 99.9),
        ("progress=end", 100.0),
        ("out_time_us=N/A", None),
        ("bitrate=64.0kbits/s", None),
    ],
)
def test_progress_lines(line: str, expected: float | None) -> None:
    assert parse_progress(line, 6.0) == expected


# --- moving the files ---------------------------------------------------------------------------


def _book(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Library root, book folder (linked to a download), work folder with a result, recycle."""
    root = tmp_path / "books"
    folder = root / "Autor" / "Buch"
    folder.mkdir(parents=True)
    download = tmp_path / "downloads" / "Buch"
    download.mkdir(parents=True)
    for name in ("1.mp3", "2.mp3"):
        (download / name).write_bytes(name.encode() * 100)
        os.link(download / name, folder / name)
    (folder / "cover.jpg").write_bytes(b"jpeg")
    work = ffmpeg.work_folder(root, 7)
    work.mkdir(parents=True)
    (work / ffmpeg.OUTPUT_NAME).write_bytes(b"merged")
    return root, folder, work, ffmpeg.recycle_folder(root, 7)


def test_finalize_moves_the_originals_and_keeps_the_download(tmp_path: Path) -> None:
    root, folder, work, holder = _book(tmp_path)
    download = tmp_path / "downloads" / "Buch"
    inode = (download / "1.mp3").stat().st_ino

    name = ffmpeg.finalize(
        folder=folder, work=work, originals=["1.mp3", "2.mp3"], holder=holder, mode=0o664
    )

    assert name == "Buch.m4b"
    assert sorted(path.name for path in folder.iterdir()) == ["Buch.m4b", "cover.jpg"]
    assert (folder / "Buch.m4b").read_bytes() == b"merged"
    assert (folder / "Buch.m4b").stat().st_mode & 0o777 == 0o664
    kept = holder / "Buch" / "1.mp3"
    assert kept.stat().st_ino == inode == (download / "1.mp3").stat().st_ino
    assert (download / "1.mp3").read_bytes() == b"1.mp3" * 100
    assert (root / ".audioarr-recycle" / ".ignore").is_file()
    assert not work.exists()
    assert ffmpeg.finalized(folder, ["1.mp3", "2.mp3"], holder)


def test_finalize_puts_everything_back_on_a_problem(tmp_path: Path) -> None:
    _, folder, work, holder = _book(tmp_path)
    (holder / "Buch").mkdir(parents=True)
    (holder / "Buch" / "2.mp3").write_bytes(b"older")

    with pytest.raises(ProtectionError) as caught:
        ffmpeg.finalize(
            folder=folder, work=work, originals=["1.mp3", "2.mp3"], holder=holder, mode=0o664
        )

    assert caught.value.code == "other_file"
    assert sorted(path.name for path in folder.iterdir()) == ["1.mp3", "2.mp3", "cover.jpg"]
    assert not ffmpeg.finalized(folder, ["1.mp3", "2.mp3"], holder)


def test_an_existing_m4b_with_the_folder_name_is_not_replaced(tmp_path: Path) -> None:
    _, folder, _, _ = _book(tmp_path)
    (folder / "Buch.m4b").write_bytes(b"someone else's")

    with pytest.raises(ProtectionError) as caught:
        ffmpeg.check_target_free(folder, ["1.mp3", "2.mp3"])

    assert caught.value.code == "target_exists"
    ffmpeg.check_target_free(folder, ["Buch.m4b", "2.mp3"])


def test_the_cover_next_to_the_files_is_found(tmp_path: Path) -> None:
    _, folder, _, _ = _book(tmp_path)

    assert ffmpeg.find_cover(folder) == str(folder / "cover.jpg")


# --- real ffmpeg ----------------------------------------------------------------------------------


def _tone(path: Path, *, rate: int, codec: list[str], seconds: float = 2.0) -> bytes:
    executable, _ = audio_tools()
    tone = f"sine=frequency=440:duration={seconds}:sample_rate={rate}"
    subprocess.run(  # noqa: S603 - fixed arguments, test helper
        [
            executable,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            tone,
            *codec,
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path.read_bytes()


MP3 = ["-c:a", "libmp3lame", "-b:a", "32k"]
AAC = ["-c:a", "aac", "-b:a", "32k"]


async def _until_done(merger: FfmpegMerger, key: int) -> MergeState:
    for _ in range(600):
        state = merger.state(key)
        if state is not None and not state.running:
            return state
        await asyncio.sleep(0.05)
    raise AssertionError("ffmpeg did not finish")


async def test_mp3_with_different_sample_rates_become_one_m4b(tmp_path: Path) -> None:
    sources = tmp_path / "src"
    sources.mkdir()
    paths = []
    for index, rate in enumerate((16000, 22050, 16000), start=1):
        _tone(sources / f"{index}.mp3", rate=rate, codec=MP3)
        paths.append(str(sources / f"{index}.mp3"))
    request = _request(paths)
    root = tmp_path / "books"
    root.mkdir()
    work = ffmpeg.prepare(root, 3, request)
    merger = FfmpegMerger()

    merger.start(3, request, work)
    state = await _until_done(merger, 3)

    assert state.done and state.progress == 100.0, state.error
    assert ffmpeg.output_ready(work)
    probe = run_ffprobe(work / ffmpeg.OUTPUT_NAME)
    assert probe.codec == "aac" and probe.channels == 1 and probe.sample_rate == 22050
    assert probe.duration is not None and abs(probe.duration - 6.0) < 0.2
    assert [chapter.title for chapter in probe.chapters] == [c.title for c in CHAPTERS]
    assert probe.tags["grouping"] == "Das Rad der Zeit #2"
    assert probe.tags["composer"] == "Helmut Krauss"
    assert (root / ".audioarr-m4b" / ".ignore").is_file()


async def test_a_broken_input_is_reported_with_ffmpegs_words(tmp_path: Path) -> None:
    audio_tools()
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"not audio at all")
    request = _request([str(broken), str(broken)])
    root = tmp_path / "books"
    root.mkdir()
    merger = FfmpegMerger()

    merger.start(4, request, ffmpeg.prepare(root, 4, request))
    state = await _until_done(merger, 4)

    assert not state.done and state.error
    assert not ffmpeg.output_ready(ffmpeg.work_folder(root, 4))


# --- the M4B job with engine = ffmpeg ------------------------------------------------------------


@dataclass
class Env:
    sessions: Sessions
    store: SettingsStore
    tools: FakeLibraryTools
    runner: M4bRunner
    merger: FfmpegMerger
    library: Path
    downloads: Path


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
    await store.update("m4b", {"engine": "ffmpeg"})
    tools = FakeLibraryTools(library)
    registry = JobRegistry()
    merger = FfmpegMerger()
    runner = M4bRunner(
        session_factory=session_factory,
        settings_store=store,
        adapters=cast(Adapters, FakeM4bAdapters(tools)),
        metadata=FakeMetadata(),
        queue=JobQueue(session_factory, registry),
        prober=run_ffprobe,
        merger=merger,
    )
    runner.register(registry)
    return Env(session_factory, store, tools, runner, merger, library, downloads)


def _context(payload: dict[str, Any]) -> JobContext:
    return JobContext(job_id=1, kind=M4B_CONVERT, payload=payload, attempt=1, max_attempts=5)


async def _conversion(env: Env) -> M4bConversion:
    async with env.sessions() as session:
        conversion = await session.scalar(select(M4bConversion).order_by(M4bConversion.id.desc()))
        assert conversion is not None
        return conversion


async def _real_book(env: Env, tmp_path: Path, codec: list[str], suffix: str) -> int:
    parts = {}
    scratch = tmp_path / "tones"
    scratch.mkdir(exist_ok=True)
    for index in (1, 2, 3):
        parts[f"0{index} - Teil {index}{suffix}"] = _tone(
            scratch / f"{index}{suffix}", rate=16000, codec=codec
        )
    job_id, _ = await imported_book(
        env.sessions,
        env.tools,
        env.downloads,
        parts,
        codec="aac" if suffix == ".m4a" else "mp3",
    )
    env.tools.books[ITEM].duration = 2.0
    return job_id


async def _run_to_the_end(env: Env, conversion_id: int) -> dict[str, Any]:
    await _until_done(env.merger, conversion_id)
    result = await env.runner.convert(_context({"conversion_id": conversion_id}))
    return dict(result or {})


async def test_seeded_aac_becomes_one_m4b_without_touching_the_download(
    env: Env, tmp_path: Path
) -> None:
    audio_tools()
    job_id = await _real_book(env, tmp_path, AAC, ".m4a")
    download = env.downloads / "Die Jagd beginnt"
    before = {path.name: (path.stat().st_ino, path.read_bytes()) for path in download.iterdir()}

    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"import_job_id": job_id, "abs_item_id": ITEM}))
    conversion = await _conversion(env)
    assert (conversion.status, conversion.engine, conversion.mode) == (
        M4bStatus.ENCODING,
        "ffmpeg",
        "copy",
    )
    assert not any(step["name"] == "protect" for step in conversion.steps)

    result = await _run_to_the_end(env, conversion.id)

    assert result["status"] == "completed", (await _conversion(env)).error
    folder = env.library / REL
    assert [path.name for path in folder.iterdir()] == ["02 - Die Jagd beginnt.m4b"]
    kept = env.library / ".audioarr-recycle" / f"m4b-{conversion.id}" / folder.name
    assert sorted(path.name for path in kept.iterdir()) == sorted(before)
    after = {path.name: (path.stat().st_ino, path.read_bytes()) for path in download.iterdir()}
    assert after == before
    probe = run_ffprobe(folder / "02 - Die Jagd beginnt.m4b")
    assert probe.tags["grouping"] == "Das Rad der Zeit #2"
    assert len(probe.chapters) == 3
    assert len(env.tools.books[ITEM].chapters) == 3
    async with env.sessions() as session:
        item = await session.scalar(select(LibraryItem).where(LibraryItem.abs_item_id == ITEM))
        assert item is not None and item.file_count == 1
        events = list(await session.scalars(select(HistoryEvent.event_type)))
    assert "m4b.completed" in events
    assert env.tools.encodes == []


async def test_mp3_is_encoded_when_allowed_and_backups_purged_if_wanted(
    env: Env, tmp_path: Path
) -> None:
    audio_tools()
    await env.store.update("m4b", {"purge_backups": True})
    await _real_book(env, tmp_path, MP3, ".mp3")
    async with env.sessions() as session:
        item = await session.scalar(select(LibraryItem).where(LibraryItem.abs_item_id == ITEM))
        assert item is not None
        conversion = await env.runner.start(
            session, item, requested_by="user:admin", allow_reencode=True
        )

    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"conversion_id": conversion.id}))
    assert (await _conversion(env)).mode == "encode"
    result = await _run_to_the_end(env, conversion.id)

    assert result["status"] == "completed", (await _conversion(env)).error
    assert not ffmpeg.recycle_folder(env.library, conversion.id).exists()
    probe = run_ffprobe(env.library / REL / "02 - Die Jagd beginnt.m4b")
    assert probe.codec == "aac" and probe.sample_rate == 16000


def _container_counts_chapters(path: Path) -> ProbeResult:
    """ffprobe as in Debian bookworm (5.1): the MP4 chapter track counts towards the length."""
    probe = run_ffprobe(path)
    ends = [chapter.end for chapter in probe.chapters]
    return probe.model_copy(update={"duration": max([probe.duration or 0.0, *ends])})


async def test_a_wrong_result_never_replaces_the_files(env: Env, tmp_path: Path) -> None:
    audio_tools()
    job_id = await _real_book(env, tmp_path, AAC, ".m4a")
    env.tools.books[ITEM].duration = 60.0  # Audiobookshelf says the parts are much longer.
    # The chapters then run to 3 min, past the audio; the container must not hide that.
    env.runner._probe = _container_counts_chapters

    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"import_job_id": job_id, "abs_item_id": ITEM}))
    result = await _run_to_the_end(env, (await _conversion(env)).id)

    assert result["status"] == "failed"
    conversion = await _conversion(env)
    assert conversion.error is not None and "statt 3.0 min" in conversion.error
    assert len(list((env.library / REL).glob("*.m4a"))) == 3
    assert not ffmpeg.work_folder(env.library, conversion.id).exists()


def _interrupted(work: Path) -> None:
    """What a stopped ffmpeg leaves: no done marker. The tiny test book can be encoded before
    the cancel arrives, on a slow runner too, and a finished output is rightly taken as it is."""
    (work / ffmpeg.DONE_MARKER).unlink(missing_ok=True)


async def test_after_a_restart_ffmpeg_starts_again(env: Env, tmp_path: Path) -> None:
    audio_tools()
    job_id = await _real_book(env, tmp_path, AAC, ".m4a")
    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"import_job_id": job_id, "abs_item_id": ITEM}))
    conversion = await _conversion(env)
    await env.merger.cancel(conversion.id)  # AudioARR stopped while ffmpeg ran.
    _interrupted(ffmpeg.work_folder(env.library, conversion.id))

    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"conversion_id": conversion.id}))

    restarted = await _conversion(env)
    assert restarted.status is M4bStatus.PENDING
    assert restarted.steps[-1]["status"] == "restarted"
    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"conversion_id": conversion.id}))
    result = await _run_to_the_end(env, conversion.id)
    assert result["status"] == "completed"


async def test_cancel_stops_ffmpeg_and_leaves_the_book(env: Env, tmp_path: Path) -> None:
    audio_tools()
    job_id = await _real_book(env, tmp_path, AAC, ".m4a")
    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"import_job_id": job_id, "abs_item_id": ITEM}))
    conversion = await _conversion(env)

    async with env.sessions() as session:
        await env.runner.cancel(session, conversion, requested_by="user:admin")

    assert (await _conversion(env)).status is M4bStatus.CANCELLED
    assert env.merger.state(conversion.id) is None
    assert not ffmpeg.work_folder(env.library, conversion.id).exists()
    assert len(list((env.library / REL).glob("*.m4a"))) == 3


async def test_audiobookshelf_failing_falls_back_to_ffmpeg(env: Env, tmp_path: Path) -> None:
    audio_tools()
    await env.store.update("m4b", {"engine": "audiobookshelf"})
    job_id = await _real_book(env, tmp_path, AAC, ".m4a")
    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"import_job_id": job_id, "abs_item_id": ITEM}))
    conversion = await _conversion(env)
    assert conversion.engine == "audiobookshelf"
    env.tools.finish_encode(ITEM, broken=True)  # The task vanished, the files are as before.

    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"conversion_id": conversion.id}))
    fallen_back = await _conversion(env)
    assert (fallen_back.status, fallen_back.engine) == (M4bStatus.PENDING, "ffmpeg")
    with pytest.raises(RetryLater):
        await env.runner.convert(_context({"conversion_id": conversion.id}))
    result = await _run_to_the_end(env, conversion.id)

    assert result["status"] == "completed", (await _conversion(env)).error
    async with env.sessions() as session:
        events = list(await session.scalars(select(HistoryEvent.event_type)))
    assert "m4b.fallback" in events
    download = env.downloads / "Die Jagd beginnt"
    assert sorted(path.name for path in download.iterdir()) == [
        "01 - Teil 1.m4a",
        "02 - Teil 2.m4a",
        "03 - Teil 3.m4a",
    ]
