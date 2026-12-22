"""Look at a finished download: which files are there, can they be imported, in which order.

``analyze`` only reads. It walks the download without following links, reads the first bytes
of every file to recognise programs disguised as something else, and runs ffprobe on every
audio file. Everything that speaks against an automatic import ends up in ``problems``.

It blocks on disk and on ffprobe. Call it through ``asyncio.to_thread`` from async code.
"""

import errno
import os
import stat
from functools import partial
from pathlib import Path, PurePosixPath

from audioarr.core.importer.ffprobe import FfprobeError, Prober, find_ffprobe, run_ffprobe
from audioarr.core.importer.files import (
    HEADER_BYTES,
    classify,
    extension,
    image_type,
    is_ignored_folder,
)
from audioarr.core.importer.images import read_image_size
from audioarr.core.importer.models import (
    AudioFile,
    FileKind,
    ImportProblem,
    OrderSource,
    ProblemCode,
    SourceAnalysis,
    SourceFile,
    SourceImage,
)
from audioarr.core.importer.ordering import OrderItem, natural_key, order_audio_files

MAX_DEPTH = 8
"""Deeper folders are not walked. No sane audiobook release nests that deep."""

_REJECTED = {
    FileKind.EXECUTABLE: ProblemCode.FORBIDDEN_FILE,
    FileKind.SPECIAL: ProblemCode.FORBIDDEN_FILE,
    FileKind.SYMLINK: ProblemCode.SYMLINK,
    FileKind.ARCHIVE: ProblemCode.ARCHIVE,
    FileKind.INCOMPLETE: ProblemCode.INCOMPLETE_DOWNLOAD,
    FileKind.UNKNOWN: ProblemCode.UNKNOWN_FILE_TYPE,
}


class _Entry:
    __slots__ = ("header", "kind", "path", "rel_path", "size", "unreadable")

    def __init__(
        self,
        path: Path,
        rel_path: str,
        kind: FileKind,
        size: int,
        header: bytes,
        *,
        unreadable: bool = False,
    ):
        self.unreadable = unreadable
        self.path = path
        self.rel_path = rel_path
        self.kind = kind
        self.size = size
        self.header = header


def analyze(
    source_path: Path, *, probe: Prober | None = None, ffprobe: str = "ffprobe"
) -> SourceAnalysis:
    """Analyse a download: a folder or a single file.

    ``probe`` replaces ffprobe (tests). Raises ``FfprobeNotFoundError`` if ffprobe is needed
    but not installed; problems of the download itself are reported, not raised.
    """
    source = Path(source_path).absolute()
    problems: list[ImportProblem] = []
    entries: list[_Entry] = []

    try:
        info = source.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return _empty(source, ProblemCode.SOURCE_MISSING, problems, detail=str(source))
    except OSError as exc:
        detail = exc.strerror or str(source)
        return _empty(source, ProblemCode.SOURCE_UNREADABLE, problems, detail=detail)
    if stat.S_ISLNK(info.st_mode):
        return _empty(source, ProblemCode.SYMLINK, problems)

    is_single_file = stat.S_ISREG(info.st_mode)
    if is_single_file:
        entries.append(_read_entry(source, source.name, info))
    elif stat.S_ISDIR(info.st_mode):
        _walk(source, "", 0, entries, problems)
    else:
        return _empty(source, ProblemCode.FORBIDDEN_FILE, problems)

    for entry in entries:
        if entry.unreadable:
            problems.append(
                ImportProblem(code=ProblemCode.SOURCE_UNREADABLE, rel_path=entry.rel_path)
            )
    entries = [entry for entry in entries if not entry.unreadable]
    audio_entries = [entry for entry in entries if entry.kind is FileKind.AUDIO]
    if audio_entries and probe is None:
        probe = partial(run_ffprobe, executable=find_ffprobe(ffprobe))

    other_files: list[SourceFile] = []
    images: list[SourceImage] = []
    for entry in entries:
        if entry.kind is FileKind.AUDIO:
            continue
        if entry.kind is FileKind.IMAGE:
            kind = image_type(entry.header)
            pixels = read_image_size(entry.path) if kind is not None else None
            images.append(
                SourceImage(
                    path=entry.path,
                    rel_path=entry.rel_path,
                    size=entry.size,
                    image_type=kind,
                    width=pixels[0] if pixels else None,
                    height=pixels[1] if pixels else None,
                )
            )
            continue
        other_files.append(SourceFile(rel_path=entry.rel_path, kind=entry.kind, size=entry.size))
        code = _REJECTED.get(entry.kind)
        if code is not None:
            problems.append(ImportProblem(code=code, rel_path=entry.rel_path))

    warnings: list[ImportProblem] = []
    audio_files = _probe_all(audio_entries, probe, problems)
    # With files or folders nobody could look into, "no audio" would say nothing.
    if not audio_entries and not any(
        found.code is ProblemCode.SOURCE_UNREADABLE for found in problems
    ):
        problems.append(ImportProblem(code=ProblemCode.NO_AUDIO))

    ordered = order_audio_files(
        [OrderItem(rel_path=audio.rel_path, tags=audio.tags) for audio in audio_files]
    )
    problems.extend(ordered.problems)
    warnings.extend(ordered.warnings)
    audio_files = [
        audio_files[index].model_copy(
            update={"disc": ordered.disc[index], "track": ordered.track[index]}
        )
        for index in ordered.order
    ]

    formats = sorted({audio.format for audio in audio_files})
    if len(formats) > 1:
        problems.append(ImportProblem(code=ProblemCode.MIXED_FORMATS, detail=", ".join(formats)))
    unknown_duration = [audio.rel_path for audio in audio_files if audio.duration is None]
    if unknown_duration:
        warnings.append(
            ImportProblem(code=ProblemCode.DURATION_UNKNOWN, rel_path=unknown_duration[0])
        )

    return SourceAnalysis(
        source=source,
        is_single_file=is_single_file,
        audio_files=audio_files,
        images=sorted(images, key=lambda image: natural_key(image.rel_path)),
        other_files=other_files,
        order_source=ordered.source,
        problems=problems,
        warnings=warnings,
    )


def _empty(
    source: Path, code: ProblemCode, problems: list[ImportProblem], *, detail: str = ""
) -> SourceAnalysis:
    problems.append(ImportProblem(code=code, detail=detail))
    return SourceAnalysis(
        source=source,
        is_single_file=False,
        audio_files=[],
        order_source=OrderSource.SINGLE,
        problems=problems,
    )


def _walk(
    directory: Path,
    rel_dir: str,
    depth: int,
    entries: list[_Entry],
    problems: list[ImportProblem],
) -> None:
    try:
        with os.scandir(directory) as iterator:
            children = sorted(iterator, key=lambda item: natural_key(item.name))
    except OSError as exc:
        code = (
            ProblemCode.SOURCE_MISSING
            if isinstance(exc, FileNotFoundError)
            else ProblemCode.SOURCE_UNREADABLE
        )
        problems.append(ImportProblem(code=code, rel_path=rel_dir, detail=exc.strerror or ""))
        return

    for child in children:
        rel_path = f"{rel_dir}/{child.name}" if rel_dir else child.name
        try:
            info = child.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError:
            problems.append(ImportProblem(code=ProblemCode.SOURCE_UNREADABLE, rel_path=rel_path))
            continue
        if stat.S_ISLNK(info.st_mode):
            # Links are never followed: they could point anywhere, also into the library.
            entries.append(_Entry(Path(child.path), rel_path, FileKind.SYMLINK, 0, b""))
        elif stat.S_ISDIR(info.st_mode):
            if is_ignored_folder(child.name):
                continue
            if depth + 1 >= MAX_DEPTH:
                problems.append(ImportProblem(code=ProblemCode.NESTED_FOLDERS, rel_path=rel_path))
                continue
            _walk(Path(child.path), rel_path, depth + 1, entries, problems)
        elif stat.S_ISREG(info.st_mode):
            entries.append(_read_entry(Path(child.path), rel_path, info))
        else:
            entries.append(_Entry(Path(child.path), rel_path, FileKind.SPECIAL, 0, b""))


def _read_entry(path: Path, rel_path: str, info: os.stat_result) -> _Entry:
    name = PurePosixPath(rel_path).name
    header = b""
    if classify(name, b"") is not FileKind.IGNORED:
        try:
            # O_NOFOLLOW: if the file was swapped for a link since the listing, refuse it.
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                return _Entry(path, rel_path, FileKind.SYMLINK, info.st_size, b"")
            kind = classify(name, b"")
            return _Entry(path, rel_path, kind, info.st_size, b"", unreadable=True)
        try:
            header = os.read(fd, HEADER_BYTES)
        except OSError:
            header = b""
        finally:
            os.close(fd)
    return _Entry(path, rel_path, classify(name, header), info.st_size, header)


def _probe_all(
    entries: list[_Entry], probe: Prober | None, problems: list[ImportProblem]
) -> list[AudioFile]:
    audio_files: list[AudioFile] = []
    for entry in entries:
        if probe is None:  # pragma: no cover - set whenever there are audio entries
            break
        if entry.size == 0:
            problems.append(
                ImportProblem(
                    code=ProblemCode.UNREADABLE_AUDIO, rel_path=entry.rel_path, detail="empty"
                )
            )
            continue
        try:
            result = probe(entry.path)
        except FfprobeError as exc:
            problems.append(
                ImportProblem(
                    code=ProblemCode.UNREADABLE_AUDIO, rel_path=entry.rel_path, detail=str(exc)
                )
            )
            continue
        if result.has_video:
            problems.append(ImportProblem(code=ProblemCode.VIDEO_CONTENT, rel_path=entry.rel_path))
            continue
        if not result.has_audio:
            problems.append(
                ImportProblem(
                    code=ProblemCode.UNREADABLE_AUDIO,
                    rel_path=entry.rel_path,
                    detail="no audio stream",
                )
            )
            continue
        audio_files.append(
            AudioFile(
                path=entry.path,
                rel_path=entry.rel_path,
                size=entry.size,
                format=extension(entry.rel_path).removeprefix("."),
                codec=result.codec,
                duration=result.duration,
                bitrate=result.bitrate,
                sample_rate=result.sample_rate,
                channels=result.channels,
                tags=result.tags,
                chapters=result.chapters,
                has_embedded_cover=result.has_cover,
            )
        )
    return audio_files
