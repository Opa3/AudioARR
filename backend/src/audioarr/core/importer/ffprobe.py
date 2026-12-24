"""Read format, duration, tags, chapters and cover of an audio file with ffprobe.

``run_ffprobe`` calls the program, ``parse_probe_output`` turns its JSON into a
``ProbeResult``. The split lets tests check the interpretation without ffprobe installed.

ffprobe only ever gets local files: the path is passed as ``file:<absolute path>`` and every
other protocol is switched off, so a crafted file cannot make it open a URL.
"""

import json
import shutil
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from audioarr.core.importer.models import ProbeChapter

DEFAULT_TIMEOUT = 120.0
"""Seconds per file. Large M4B files take a moment, broken ones should not hang a job."""

_MAX_ERROR_LENGTH = 300
# Still images in a video stream are covers, everything else is real video.
_IMAGE_CODECS = frozenset({"mjpeg", "png", "bmp", "gif", "webp", "tiff", "jpeg2000"})
_TECHNICAL_TAGS = frozenset({"handler_name", "vendor_id", "encoder", "language", "creation_time"})


class FfprobeError(Exception):
    """ffprobe could not read the file."""


class FfprobeNotFoundError(FfprobeError):
    """ffprobe is not installed. A setup problem, not a problem of the download."""


class ProbeResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    format_name: str = ""
    """As ffprobe names the container, e.g. "mov,mp4,m4a,3gp,3g2,mj2" or "mp3"."""
    duration: float | None = None
    audio_duration: float | None = None
    """Length of the audio stream alone. In an MP4 the chapter track counts towards
    ``duration`` with some ffprobe versions (5.1 in Debian bookworm), so a merged file whose
    chapters run past its audio looks as long as the chapters say."""
    bitrate: int | None = None
    codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    chapters: list[ProbeChapter] = Field(default_factory=list)
    has_audio: bool = False
    has_cover: bool = False
    has_video: bool = False
    """A real video stream, not a cover picture."""


AUDIO_FORMATS = (
    "mp3,mov,flac,ogg,aac,wav,w64,asf,matroska,aiff,amr,caf,ape,ac3,eac3,dts,wv,mpeg,mpegts"
)
"""What ffmpeg may take an audio file for. It goes by the content, not by the name, and some
formats (playlists, DASH) are lists of addresses it would fetch."""


def only_local(formats: str) -> list[str]:
    """Options in front of an input: these formats, read from this machine only."""
    return ["-protocol_whitelist", "file", "-format_whitelist", formats]


Prober = Callable[[Path], ProbeResult]
"""Anything that probes one file. ``run_ffprobe`` in production, a fake in tests."""


def find_ffprobe(executable: str = "ffprobe") -> str:
    found = shutil.which(executable)
    if not found:
        raise FfprobeNotFoundError(f"{executable} not found, ffmpeg must be installed")
    return found


def run_ffprobe(
    path: Path, *, executable: str = "ffprobe", timeout: float = DEFAULT_TIMEOUT
) -> ProbeResult:
    """Probe one local file. Raises ``FfprobeError`` if it is not readable as media."""
    program = find_ffprobe(executable)
    command = [
        program,
        "-v",
        "error",
        *only_local(AUDIO_FORMATS),
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        f"file:{Path(path).absolute()}",
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed arguments, the path is a file: URL
            command, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise FfprobeError(f"ffprobe took longer than {timeout:.0f} seconds") from exc
    except OSError as exc:
        raise FfprobeError(f"ffprobe could not be started: {exc.strerror}") from exc
    if completed.returncode != 0:
        raise FfprobeError(_error_text(completed.stderr, path) or "ffprobe failed")
    try:
        data = json.loads(completed.stdout or b"{}")
    except ValueError as exc:
        raise FfprobeError("ffprobe returned invalid JSON") from exc
    if not isinstance(data, dict) or not data.get("format"):
        raise FfprobeError(_error_text(completed.stderr, path) or "not a media file")
    return parse_probe_output(data)


def parse_probe_output(data: Mapping[str, Any]) -> ProbeResult:
    """Interpret the JSON of ``ffprobe -show_format -show_streams -show_chapters``."""
    raw_format = data.get("format")
    fmt: Mapping[str, Any] = raw_format if isinstance(raw_format, Mapping) else {}
    raw_streams = data.get("streams")
    streams = (
        [s for s in raw_streams if isinstance(s, Mapping)] if isinstance(raw_streams, list) else []
    )
    format_name = str(fmt.get("format_name") or "")

    audio_stream: Mapping[str, Any] | None = None
    has_cover = False
    has_video = False
    for stream in streams:
        codec_type = stream.get("codec_type")
        if codec_type == "audio" and audio_stream is None:
            audio_stream = stream
        elif codec_type == "video":
            disposition = stream.get("disposition")
            attached = isinstance(disposition, Mapping) and disposition.get("attached_pic") == 1
            if attached or str(stream.get("codec_name") or "") in _IMAGE_CODECS:
                has_cover = True
            else:
                has_video = True

    tags = _tags(fmt.get("tags"))
    if audio_stream is not None:
        # Ogg and Opus keep their tags on the stream, MP3, MP4 and FLAC on the container. The
        # stream of an MP4 only carries technical values ("SoundHandler", language "und").
        is_ogg = "ogg" in format_name
        for key, value in _tags(audio_stream.get("tags")).items():
            if is_ogg or (not tags and key not in _TECHNICAL_TAGS):
                tags.setdefault(key, value)

    duration = _float(fmt.get("duration"))
    if duration is None and audio_stream is not None:
        duration = _float(audio_stream.get("duration"))

    return ProbeResult(
        format_name=format_name,
        duration=duration,
        audio_duration=_float(audio_stream.get("duration")) if audio_stream else None,
        bitrate=_int(fmt.get("bit_rate"))
        or (_int(audio_stream.get("bit_rate")) if audio_stream else None),
        codec=str(audio_stream.get("codec_name")) if audio_stream else None,
        sample_rate=_int(audio_stream.get("sample_rate")) if audio_stream else None,
        channels=_int(audio_stream.get("channels")) if audio_stream else None,
        tags=tags,
        chapters=_chapters(data.get("chapters")),
        has_audio=audio_stream is not None,
        has_cover=has_cover,
        has_video=has_video,
    )


def _error_text(stderr: bytes, path: Path) -> str:
    text = stderr.decode("utf-8", errors="replace").strip()
    # ffprobe starts its messages with the path. The file name is enough.
    text = text.replace(f"file:{Path(path).absolute()}", Path(path).name)
    text = text.replace(str(Path(path).absolute()), Path(path).name)
    return " ".join(text.split())[:_MAX_ERROR_LENGTH]


def _tags(raw: object) -> dict[str, str]:
    tags: dict[str, str] = {}
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            text = str(value).strip()
            if text:
                tags.setdefault(str(key).strip().lower(), text)
    return tags


def _chapters(raw: object) -> list[ProbeChapter]:
    chapters: list[ProbeChapter] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, Mapping):
            continue
        start = _float(item.get("start_time"))
        end = _float(item.get("end_time"))
        if start is None or end is None or end < start:
            continue
        title = _tags(item.get("tags")).get("title")
        chapters.append(ProbeChapter(title=title, start=start, end=end))
    return chapters


def _float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value))
    except ValueError:
        return None
    return number if number >= 0 and number == number and number != float("inf") else None


def _int(value: object) -> int | None:
    number = _float(value)
    return int(number) if number is not None else None
