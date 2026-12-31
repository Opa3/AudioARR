"""AudioARR's own M4B pipeline with ffmpeg (AP-079), for books Audiobookshelf's encoder does
not manage (``docs/m4b.md``).

Unlike Audiobookshelf it never writes into an existing file:

1. ffmpeg writes the M4B into AudioARR's work folder in the library
   (``.audioarr-m4b/<conversion>/merged.m4b``) with chapters, tags and the cover, and reports
   how far it is (``-progress``).
2. The job checks the new file with ffprobe before anything in the book folder changes.
3. ``finalize`` moves the original audio files into the recycle folder
   (``.audioarr-recycle/m4b-<conversion>/<book folder>/``) and the M4B into the book folder.
   A moved file keeps its data and its inode: a hardlink in the download folder stays as it is,
   and a person can move the originals back until the recycle folder is emptied
   (``core.library.emptying``).

Both hidden folders hold an ``.ignore`` file, so neither Audiobookshelf nor the library reading
looks into them. The file work is blocking: call it with ``asyncio.to_thread``.
"""

import asyncio
import contextlib
import errno
import logging
import os
import shutil
import stat
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict

from audioarr.core.importer.executor import RECYCLE_FOLDER
from audioarr.core.importer.ffprobe import AUDIO_FORMATS, only_local
from audioarr.core.m4b.chapters import PreparedChapter
from audioarr.core.m4b.protect import ProtectionError
from audioarr.core.m4b.rules import MergeMode
from audioarr.integrations.library.base import EncodeOptions

logger = logging.getLogger(__name__)

WORK_FOLDER = ".audioarr-m4b"
IGNORE_FILE = ".ignore"
OUTPUT_NAME = "merged.m4b"
DONE_MARKER = "done"
"""Written next to the output once ffmpeg ended without an error."""
CONCAT_FILE = "files.txt"
METADATA_FILE = "metadata.txt"

MAX_FILTER_INPUTS = 400
"""Up to this many files are joined with the concat filter, which copes with files of different
formats and sample rates. More files go through the concat demuxer (one open file at a time)."""
_STDERR_KEEP = 4000
_COVER_FORMATS = "image2,jpeg_pipe,png_pipe,webp_pipe"
_COVER_NAMES = ("cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.png")
_COVER_SUFFIXES = (".jpg", ".jpeg", ".png")


class FfmpegMissingError(Exception):
    """ffmpeg is not installed."""


class MergeTags(BaseModel):
    """Tags of the merged file, named as Audiobookshelf's own encoder writes them."""

    model_config = ConfigDict(frozen=True)

    title: str
    subtitle: str | None = None
    authors: list[str] = []
    narrators: list[str] = []
    grouping: str | None = None
    """Series and volume, "Das Rad der Zeit #2"."""
    year: str | None = None
    description: str | None = None
    publisher: str | None = None
    genres: list[str] = []

    def entries(self) -> dict[str, str]:
        author = ", ".join(self.authors)
        values = {
            "title": self.title,
            "artist": author,
            "album_artist": author,
            "album": f"{self.title}: {self.subtitle}" if self.subtitle else self.title,
            "genre": "; ".join(self.genres),
            "date": self.year or "",
            "comment": self.description or "",
            "description": self.description or "",
            "composer": ", ".join(self.narrators),
            "copyright": self.publisher or "",
            "grouping": self.grouping or "",
        }
        return {key: value for key, value in values.items() if value}


class MergeRequest(BaseModel):
    """Everything ffmpeg needs for one book."""

    model_config = ConfigDict(frozen=True)

    inputs: list[str]
    """Absolute paths of the audio files, in playback order."""
    durations: list[float | None]
    mode: MergeMode
    options: EncodeOptions
    sample_rate: int = 44100
    """With ``encode``: every file is resampled to this rate before it is joined."""
    chapters: list[PreparedChapter] = []
    tags: MergeTags
    cover: str | None = None

    @property
    def duration(self) -> float | None:
        known = [value for value in self.durations if value]
        return sum(known) if known and len(known) == len(self.durations) else None


@dataclass
class MergeState:
    """What an ffmpeg run is doing, as far as this process knows."""

    running: bool = True
    progress: float | None = 0.0
    error: str | None = None
    done: bool = False


# --- the files ffmpeg reads -------------------------------------------------------------------


def _escape(value: str) -> str:
    """ffmetadata needs ``= ; # \\`` and line breaks escaped."""
    escaped = "".join(f"\\{char}" if char in "=;#\\\n" else char for char in value)
    return escaped.replace("\r", "")


def ffmetadata(tags: MergeTags, chapters: Sequence[PreparedChapter]) -> str:
    lines = [";FFMETADATA1"]
    lines += [f"{key}={_escape(value)}" for key, value in tags.entries().items()]
    for chapter in chapters:
        lines += [
            "",
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={round(chapter.start * 1000)}",
            f"END={round(chapter.end * 1000)}",
            f"title={_escape(chapter.title)}",
        ]
    return "\n".join(lines) + "\n"


def concat_list(paths: Sequence[str]) -> str:
    """The concat demuxer's list. A single quote is written as ``'\\''``."""
    return "".join("file '" + path.replace("'", "'\\''") + "'\n" for path in paths)


def _filter_graph(count: int, request: MergeRequest) -> str:
    layout = "mono" if request.options.channels == 1 else "stereo"
    parts = [
        f"[{index}:a:0]aresample={request.sample_rate},"
        f"aformat=sample_fmts=fltp:channel_layouts={layout}[a{index}]"
        for index in range(count)
    ]
    joined = "".join(f"[a{index}]" for index in range(count))
    return ";".join([*parts, f"{joined}concat=n={count}:v=0:a=1[out]"])


def build_command(request: MergeRequest, work: Path, *, ffmpeg: str = "ffmpeg") -> list[str]:
    """The ffmpeg call. ``prepare`` wrote the concat list and the metadata into ``work``."""
    command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-nostats"]
    command += ["-progress", "pipe:1", "-y"]
    use_filter = request.mode is MergeMode.ENCODE and len(request.inputs) <= MAX_FILTER_INPUTS
    if use_filter:
        for path in request.inputs:
            command += [*only_local(AUDIO_FORMATS), "-i", path]
        audio_inputs = len(request.inputs)
    else:
        command += [*only_local(f"concat,{AUDIO_FORMATS}"), "-f", "concat", "-safe", "0"]
        command += ["-i", str(work / CONCAT_FILE)]
        audio_inputs = 1
    metadata_index = audio_inputs
    command += [*only_local("ffmetadata"), "-i", str(work / METADATA_FILE)]
    if request.cover:
        command += [*only_local(_COVER_FORMATS), "-i", request.cover]
    if use_filter:
        command += ["-filter_complex", _filter_graph(audio_inputs, request), "-map", "[out]"]
    else:
        command += ["-map", "0:a:0"]
    if request.cover:
        command += ["-map", f"{metadata_index + 1}:v:0", "-c:v", "copy"]
        command += ["-disposition:v:0", "attached_pic"]
    command += ["-map_metadata", str(metadata_index), "-map_chapters", str(metadata_index)]
    if request.mode is MergeMode.COPY:
        command += ["-c:a", "copy"]
    else:
        command += ["-c:a", "aac", "-b:a", request.options.bitrate]
        command += ["-ac", str(request.options.channels)]
    command += ["-movflags", "+faststart", "-f", "mp4", str(work / OUTPUT_NAME)]
    return command


def parse_progress(line: str, duration: float | None) -> float | None:
    """Percent from one line of ``-progress`` output, ``None`` if the line says nothing."""
    key, _, value = line.strip().partition("=")
    if key == "progress" and value == "end":
        return 100.0
    if key not in {"out_time_us", "out_time_ms"} or not duration:
        return None
    try:
        # Both keys are microseconds (out_time_ms is misnamed in ffmpeg).
        seconds = int(value) / 1_000_000
    except ValueError:
        return None
    return max(0.0, min(99.9, seconds / duration * 100))


# --- folders ------------------------------------------------------------------------------------


def _hidden_folder(library_root: Path, name: str) -> Path:
    folder = library_root / name
    folder.mkdir(mode=0o755, exist_ok=True)
    marker = folder / IGNORE_FILE
    if not marker.exists():
        marker.touch()
    return folder


def work_folder(library_root: Path, conversion_id: int) -> Path:
    return library_root / WORK_FOLDER / str(conversion_id)


def recycle_folder(library_root: Path, conversion_id: int) -> Path:
    return library_root / RECYCLE_FOLDER / f"m4b-{conversion_id}"


def target_name(folder: Path) -> str:
    """Name of the merged file in the book folder, as Audiobookshelf names it."""
    return f"{folder.name}.m4b"


def find_cover(folder: Path) -> str | None:
    """The cover next to the audio files, if there is one AudioARR may copy into the file."""
    for name in _COVER_NAMES:
        path = folder / name
        if path.is_file() and not path.is_symlink():
            return str(path)
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() in _COVER_SUFFIXES and path.is_file() and not path.is_symlink():
            return str(path)
    return None


def prepare(library_root: Path, conversion_id: int, request: MergeRequest) -> Path:
    """A fresh work folder with the concat list and the metadata. Returns the folder."""
    _hidden_folder(library_root, WORK_FOLDER)
    work = work_folder(library_root, conversion_id)
    discard(work)
    work.mkdir(mode=0o755)
    (work / CONCAT_FILE).write_text(concat_list(request.inputs), encoding="utf-8")
    (work / METADATA_FILE).write_text(ffmetadata(request.tags, request.chapters), encoding="utf-8")
    return work


def discard(work: Path) -> None:
    """Remove a work folder and what ffmpeg left in it."""
    shutil.rmtree(work, ignore_errors=True)


def output_ready(work: Path) -> bool:
    return (work / DONE_MARKER).is_file() and (work / OUTPUT_NAME).is_file()


def _rel_parts(rel_path: str) -> list[str]:
    parts = list(PurePosixPath(rel_path.replace("\\", "/")).parts)
    if not parts or any(part in {"", ".", "..", "/"} for part in parts):
        raise ProtectionError("unsafe_path", f"unusable path: {rel_path!r}")
    return parts


def finalized(folder: Path, originals: Sequence[str], holder: Path) -> bool:
    """Whether ``finalize`` already ran for this book (for a restart in between)."""
    if not (folder / target_name(folder)).is_file():
        return False
    for rel_path in originals:
        parts = _rel_parts(rel_path)
        if folder.joinpath(*parts).exists() and target_name(folder) != rel_path:
            return False
        if not (holder / folder.name).joinpath(*parts).exists():
            return False
    return True


def check_target_free(folder: Path, originals: Sequence[str]) -> None:
    """The merged file needs its name. One of the originals may have it, it moves away first."""
    name = target_name(folder)
    if (folder / name).exists() and name not in originals:
        raise ProtectionError("target_exists", f"{name} already exists in the book folder")


def finalize(*, folder: Path, work: Path, originals: Sequence[str], holder: Path, mode: int) -> str:
    """Originals into the recycle folder, the M4B into the book folder. Returns its name.

    On an error everything moved so far goes back, and the book stays as it was.
    """
    output = work / OUTPUT_NAME
    if not output.is_file():
        raise ProtectionError("missing", "the merged file is missing")
    check_target_free(folder, originals)
    _hidden_folder(holder.parent.parent, RECYCLE_FOLDER)
    keep = holder / folder.name
    moved: list[tuple[Path, Path]] = []
    target = folder / target_name(folder)
    try:
        for rel_path in originals:
            source = folder.joinpath(*_rel_parts(rel_path))
            info = os.lstat(source)
            if not stat.S_ISREG(info.st_mode):
                raise ProtectionError("not_a_file", f"not a regular file: {rel_path}")
            destination = keep.joinpath(*_rel_parts(rel_path))
            destination.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            if destination.exists():
                raise ProtectionError("other_file", f"{rel_path} is in the recycle folder already")
            source.rename(destination)
            moved.append((destination, source))
        _move_into_place(output, target, mode)
    except FileNotFoundError as exc:
        _move_back(moved)
        raise ProtectionError("missing", f"file vanished: {exc.filename}") from exc
    except ProtectionError:
        _move_back(moved)
        raise
    except OSError as exc:
        _move_back(moved)
        if exc.errno == errno.ENOSPC:
            raise ProtectionError("no_space", "the library ran out of space") from exc
        raise ProtectionError("io_error", f"moving the files failed: {exc.strerror}") from exc
    discard(work)
    return target.name


def _move_into_place(output: Path, target: Path, mode: int) -> None:
    output.chmod(mode)
    try:
        output.rename(target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        # The work folder is on another file system than the book: copy, then rename.
        temp = target.with_name(f".{target.name}.audioarr-copy")
        shutil.copyfile(output, temp)
        temp.chmod(mode)
        temp.rename(target)
        output.unlink()


def _move_back(moved: Sequence[tuple[Path, Path]]) -> None:
    for destination, source in reversed(moved):
        try:
            destination.rename(source)
        except OSError:  # pragma: no cover - logged, a person has to look
            logger.exception("Could not move %s back to %s", destination, source)


def remove_backup(holder: Path) -> None:
    """Delete the originals of one book from the recycle folder (setting ``purge_backups``)."""
    shutil.rmtree(holder, ignore_errors=True)


# --- running ffmpeg -----------------------------------------------------------------------------


def find_ffmpeg(executable: str = "ffmpeg") -> str:
    found = shutil.which(executable)
    if not found:
        raise FfmpegMissingError(f"{executable} not found")
    return found


@dataclass
class _Run:
    state: MergeState
    task: asyncio.Task[None] | None = None
    process: asyncio.subprocess.Process | None = None
    stderr: list[str] = field(default_factory=list)


class FfmpegMerger:
    """Runs ffmpeg for one book at a time per conversion, in the background.

    The M4B job starts a run and looks at its state every 30 seconds, the same way it watches
    Audiobookshelf's encoder. After a restart of AudioARR the run is gone; the job then sees the
    finished output (``output_ready``) or starts again.
    """

    def __init__(self, executable: str = "ffmpeg") -> None:
        self._executable = executable
        self._runs: dict[int, _Run] = {}

    def available(self) -> bool:
        try:
            find_ffmpeg(self._executable)
        except FfmpegMissingError:
            return False
        return True

    def start(self, key: int, request: MergeRequest, work: Path) -> None:
        """Start ffmpeg for conversion ``key``. ``prepare`` made ``work`` before."""
        executable = find_ffmpeg(self._executable)
        command = build_command(request, work, ffmpeg=executable)
        run = _Run(state=MergeState())
        self._runs[key] = run
        run.task = asyncio.create_task(self._run(run, command, work, request.duration))

    def state(self, key: int) -> MergeState | None:
        run = self._runs.get(key)
        return run.state if run else None

    def progress(self, key: int) -> float | None:
        run = self._runs.get(key)
        return run.state.progress if run and run.state.running else None

    def forget(self, key: int) -> None:
        """The job took the result; the state is not needed any more."""
        run = self._runs.get(key)
        if run is not None and not run.state.running:
            del self._runs[key]

    async def cancel(self, key: int) -> bool:
        run = self._runs.pop(key, None)
        if run is None or run.task is None:
            return False
        run.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await run.task
        return True

    async def aclose(self) -> None:
        for key in list(self._runs):
            await self.cancel(key)

    async def _run(self, run: _Run, command: list[str], work: Path, duration: float | None) -> None:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            run.state = MergeState(running=False, progress=None, error=f"ffmpeg: {exc}")
            return
        run.process = process
        try:
            await asyncio.gather(
                self._read_progress(run, process, duration), self._read_errors(run, process)
            )
            code = await process.wait()
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            with contextlib.suppress(Exception):
                await process.wait()
            run.state = MergeState(running=False, progress=None, error="abgebrochen")
            raise
        if code == 0:
            await asyncio.to_thread((work / DONE_MARKER).touch)
            run.state = MergeState(running=False, progress=100.0, done=True)
        else:
            message = "".join(run.stderr).strip()[-_STDERR_KEEP:] or f"exit code {code}"
            run.state = MergeState(running=False, progress=None, error=message)

    @staticmethod
    async def _read_progress(
        run: _Run, process: asyncio.subprocess.Process, duration: float | None
    ) -> None:
        if process.stdout is None:  # pragma: no cover - always a pipe
            return
        async for raw in process.stdout:
            percent = parse_progress(raw.decode("utf-8", "replace"), duration)
            if percent is not None:
                run.state.progress = round(percent, 1)

    @staticmethod
    async def _read_errors(run: _Run, process: asyncio.subprocess.Process) -> None:
        if process.stderr is None:  # pragma: no cover - always a pipe
            return
        async for raw in process.stderr:
            run.stderr.append(raw.decode("utf-8", "replace"))
            if sum(len(part) for part in run.stderr) > _STDERR_KEEP * 2:
                del run.stderr[: len(run.stderr) // 2]
