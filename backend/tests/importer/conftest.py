import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from audioarr.core.importer.ffprobe import FfprobeError, ProbeResult
from audioarr.core.importer.models import ImportTarget
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 60


class FakeProbe:
    """Stands in for ffprobe. Results per file name, a default for everything else."""

    def __init__(self, default: ProbeResult | None = None) -> None:
        self.default = default or audio_result()
        self.results: dict[str, ProbeResult | Exception] = {}
        self.calls: list[Path] = []

    def __call__(self, path: Path) -> ProbeResult:
        self.calls.append(path)
        result = self.results.get(path.name, self.default)
        if isinstance(result, Exception):
            raise result
        return result

    def set(self, name: str, result: ProbeResult | Exception) -> None:
        self.results[name] = result


def audio_result(
    duration: float | None = 60.0, *, tags: dict[str, str] | None = None, **fields: Any
) -> ProbeResult:
    values: dict[str, Any] = {
        "format_name": "mp3",
        "duration": duration,
        "bitrate": 64000,
        "codec": "mp3",
        "sample_rate": 44100,
        "channels": 2,
        "has_audio": True,
        "has_cover": True,
        "tags": tags or {},
    }
    values.update(fields)
    return ProbeResult(**values)


def unreadable(message: str = "Invalid data found when processing input") -> FfprobeError:
    return FfprobeError(message)


def make_files(root: Path, files: dict[str, bytes | str]) -> Path:
    """Create ``files`` (relative path -> content) below ``root``."""
    for rel_path, content in files.items():
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_bytes(content)
    return root


def add_library_book(
    root: Path,
    rel_path: str,
    *,
    audio: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
    audio_bytes: bytes = b"\x00" * 10,
) -> Path:
    folder = root / rel_path
    folder.mkdir(parents=True)
    for name in audio if audio is not None else ["01.mp3"]:
        (folder / name).write_bytes(audio_bytes)
    if metadata is not None:
        (folder / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    return folder


@pytest.fixture
def downloads(tmp_path: Path) -> Path:
    folder = tmp_path / "downloads"
    folder.mkdir()
    return folder


@pytest.fixture
def library(tmp_path: Path) -> Path:
    folder = tmp_path / "books"
    folder.mkdir()
    return folder


@pytest.fixture
def library_settings(library: Path) -> LibrarySettings:
    return LibrarySettings(root=str(library))


@pytest.fixture
def probe() -> FakeProbe:
    return FakeProbe()


@pytest.fixture
def rad_target() -> ImportTarget:
    return ImportTarget(
        title="Stadt des Verderbens",
        authors=["Robert Jordan", "Brandon Sanderson"],
        narrators=["Helmut Krauss"],
        series="Das Rad der Zeit",
        series_position="14",
        language=Language.DE,
        asin="B0TEST0014",
        publisher="Ein Verlag",
        description="Der vierzehnte Band.",
        genres=["Fantasy"],
        abridged=False,
    )


MakeTarget = Callable[..., ImportTarget]


@pytest.fixture
def make_target(rad_target: ImportTarget) -> MakeTarget:
    def build(**changes: Any) -> ImportTarget:
        return rad_target.model_copy(update=changes)

    return build
