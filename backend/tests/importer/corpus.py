"""Audio test corpus (AP-131): small files in every relevant format, generated with ffmpeg.

The files are sine tones and test images that ffmpeg synthesises, so there is nothing to
license and no binary in the repository. Generating everything takes a few seconds.

Each entry of ``CORPUS`` is one download as it could come out of qBittorrent, together with
what the analysis must find. ``test_audio_corpus.py`` checks the table.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from audioarr.core.importer.models import OrderSource, ProblemCode

REQUIRE_ENV = "AUDIOARR_REQUIRE_FFMPEG"
"""Set in the CI image: there a missing ffmpeg fails the tests instead of skipping them."""


@dataclass(frozen=True)
class Expected:
    order: list[str]
    """Audio files (relative paths) in play order."""
    source: OrderSource
    problems: list[ProblemCode] = field(default_factory=list)
    formats: list[str] = field(default_factory=list)
    codec: str | None = None
    duration: float | None = None
    """Total seconds, compared with a tolerance."""
    chapters: list[str] = field(default_factory=list)
    """Chapter titles of the first file."""
    embedded_cover: bool = False
    tags: dict[str, str] = field(default_factory=dict)
    """Tags the first file must carry."""


CORPUS: dict[str, Expected] = {
    "m4b_with_chapters": Expected(
        order=["Stadt des Verderbens.m4b"],
        source=OrderSource.SINGLE,
        formats=["m4b"],
        codec="aac",
        duration=3.0,
        chapters=["Prolog", "Kapitel 1", "Epilog"],
        embedded_cover=True,
        tags={"title": "Stadt des Verderbens", "artist": "Robert Jordan"},
    ),
    "mp3_on_two_cds": Expected(
        order=["CD1/01 - Kapitel 1.mp3", "CD1/02 - Kapitel 2.mp3", "CD2/01 - Kapitel 3.mp3"],
        source=OrderSource.FILE_NAMES,
        formats=["mp3"],
        codec="mp3",
        duration=3.0,
        tags={"album": "Die Macht des Lichts", "track": "1/2", "disc": "1/2"},
    ),
    "teil_von": Expected(
        order=[f"Hörbuch - Teil {number} von 10.mp3" for number in range(1, 11)],
        source=OrderSource.FILE_NAMES,
        formats=["mp3"],
        duration=5.0,
    ),
    "tags_only": Expected(
        order=["Prolog.mp3", "Mitte.mp3", "Epilog.mp3"],
        source=OrderSource.TAGS,
        formats=["mp3"],
    ),
    "flac": Expected(
        order=["Buch.flac"], source=OrderSource.SINGLE, formats=["flac"], codec="flac", duration=1.0
    ),
    "ogg_vorbis": Expected(
        order=["Buch.ogg"],
        source=OrderSource.SINGLE,
        formats=["ogg"],
        codec="vorbis",
        duration=1.0,
        tags={"title": "Ogg Titel", "language": "deu"},
    ),
    "opus": Expected(
        order=["Buch.opus"], source=OrderSource.SINGLE, formats=["opus"], codec="opus", duration=1.0
    ),
    "m4a_parts": Expected(
        order=["Buch - 001.m4a", "Buch - 002.m4a"],
        source=OrderSource.FILE_NAMES,
        formats=["m4a"],
        codec="aac",
        duration=2.0,
    ),
    "wav": Expected(
        order=["Buch.wav"],
        source=OrderSource.SINGLE,
        formats=["wav"],
        codec="pcm_s16le",
        duration=1.0,
    ),
    "missing_part": Expected(
        order=["Teil 1 von 3.mp3", "Teil 3 von 3.mp3"],
        source=OrderSource.FILE_NAMES,
        problems=[ProblemCode.MISSING_PARTS],
        formats=["mp3"],
    ),
    "broken_file": Expected(
        order=[],
        source=OrderSource.SINGLE,
        problems=[ProblemCode.UNREADABLE_AUDIO],
    ),
    "film": Expected(order=[], source=OrderSource.SINGLE, problems=[ProblemCode.VIDEO_CONTENT]),
    "disguised_program": Expected(
        order=["01.mp3"],
        source=OrderSource.SINGLE,
        problems=[ProblemCode.FORBIDDEN_FILE],
        formats=["mp3"],
    ),
}


def tools() -> tuple[str, str]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        return ffmpeg, ffprobe
    if os.environ.get(REQUIRE_ENV):
        pytest.fail("ffmpeg and ffprobe are required for the audio tests")
    pytest.skip("ffmpeg/ffprobe not installed")


def build_corpus(root: Path, ffmpeg: str) -> None:
    builder = _Builder(root, ffmpeg)
    builder.build()


class _Builder:
    def __init__(self, root: Path, ffmpeg: str) -> None:
        self.root = root
        self.ffmpeg = ffmpeg

    def run(self, *arguments: str) -> None:
        subprocess.run(  # noqa: S603 - fixed arguments, test helper
            [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *arguments],
            check=True,
            capture_output=True,
        )

    def tone(
        self,
        path: Path,
        *,
        seconds: float = 1.0,
        codec: list[str],
        tags: dict[str, str] | None = None,
        rate: int = 16000,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        metadata = [
            part for key, value in (tags or {}).items() for part in ("-metadata", f"{key}={value}")
        ]
        self.run(
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}:sample_rate={rate}",
            *codec,
            *metadata,
            str(path),
        )

    def build(self) -> None:
        root = self.root
        mp3 = ["-c:a", "libmp3lame", "-b:a", "32k"]
        aac = ["-c:a", "aac", "-b:a", "32k"]

        # One M4B with chapters, tags and an embedded cover.
        folder = root / "m4b_with_chapters"
        folder.mkdir(parents=True)
        cover = root / "cover-source.jpg"
        self.run("-f", "lavfi", "-i", "color=c=blue:s=64x64:d=1", "-frames:v", "1", str(cover))
        chapters = root / "chapters.txt"
        chapters.write_text(
            ";FFMETADATA1\ntitle=Stadt des Verderbens\nartist=Robert Jordan\n"
            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Prolog\n"
            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=Kapitel 1\n"
            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=2000\nEND=3000\ntitle=Epilog\n",
            encoding="utf-8",
        )
        self.run(
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=16000",
            "-i", str(chapters), "-i", str(cover),
            "-map", "0:a", "-map", "2:v", "-map_metadata", "1", "-map_chapters", "1",
            *aac, "-c:v", "copy", "-disposition:v:0", "attached_pic",
            "-f", "mp4", str(folder / "Stadt des Verderbens.m4b"),
        )  # fmt: skip

        # MP3 on two CDs with track and disc tags that restart per disc.
        for disc, track, chapter in ((1, 1, 1), (1, 2, 2), (2, 1, 3)):
            self.tone(
                root / f"mp3_on_two_cds/CD{disc}/0{track} - Kapitel {chapter}.mp3",
                codec=mp3,
                tags={
                    "album": "Die Macht des Lichts",
                    "artist": "Robert Jordan",
                    "track": f"{track}/2",
                    "disc": f"{disc}/2",
                    "title": f"Kapitel {chapter}",
                },
            )

        # "Teil N von 10": sorts wrong as plain text (Teil 10 before Teil 2).
        for number in range(1, 11):
            self.tone(root / f"teil_von/Hörbuch - Teil {number} von 10.mp3", seconds=0.5, codec=mp3)

        # No numbers in the names, only in the tags.
        for track, name in enumerate(("Prolog", "Mitte", "Epilog"), start=1):
            self.tone(
                root / f"tags_only/{name}.mp3", seconds=0.5, codec=mp3, tags={"track": str(track)}
            )

        self.tone(root / "flac/Buch.flac", codec=["-c:a", "flac"])
        self.tone(
            root / "ogg_vorbis/Buch.ogg",
            codec=["-c:a", "libvorbis"],
            tags={"title": "Ogg Titel", "language": "deu"},
        )
        self.tone(root / "opus/Buch.opus", codec=["-c:a", "libopus", "-b:a", "24k"], rate=48000)
        for number in (1, 2):
            self.tone(root / f"m4a_parts/Buch - 00{number}.m4a", codec=aac)
        self.tone(root / "wav/Buch.wav", codec=["-c:a", "pcm_s16le"])
        for number in (1, 3):
            self.tone(root / f"missing_part/Teil {number} von 3.mp3", seconds=0.5, codec=mp3)

        broken = root / "broken_file/01.mp3"
        broken.parent.mkdir(parents=True)
        broken.write_bytes(b"\x00\x01\x02 this is no audio " * 64)

        film = root / "film/Folge 1.mp4"
        film.parent.mkdir(parents=True)
        self.run(
            "-f", "lavfi", "-i", "testsrc=duration=1:size=64x48:rate=5",
            "-f", "lavfi", "-i", "sine=duration=1:sample_rate=16000",
            "-c:v", "mpeg4", *aac, "-shortest", str(film),
        )  # fmt: skip

        self.tone(root / "disguised_program/01.mp3", seconds=0.5, codec=mp3)
        (root / "disguised_program/cover.jpg").write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 64)
