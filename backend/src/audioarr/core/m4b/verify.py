"""Check the merged file (AP-075): one M4B, the right length, chapters, series and volume.

Two views are compared with what was expected: the library server's item (what it plays) and
the file itself, read with ffprobe on AudioARR's side (what any other player sees).
"""

import unicodedata

from pydantic import BaseModel, ConfigDict

from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.integrations.library.base import LibraryItemDetail

DURATION_TOLERANCE_SECONDS = 5.0
DURATION_TOLERANCE_SHARE = 0.005
"""Encoding again may shift the length a little: the larger of 5 s and 0.5 % is accepted."""


class Expected(BaseModel):
    model_config = ConfigDict(frozen=True)

    duration: float | None
    """Sum of the source files, seconds."""
    chapters: int
    title: str | None = None
    series: str | None = None
    position: str | None = None


def _text(value: str | None) -> str:
    return " ".join(unicodedata.normalize("NFC", value or "").casefold().split())


def duration_matches(found: float | None, expected: float | None) -> bool:
    if found is None or expected is None:
        return found is not None
    tolerance = max(DURATION_TOLERANCE_SECONDS, expected * DURATION_TOLERANCE_SHARE)
    return abs(found - expected) <= tolerance


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.1f} min"


def check_result(
    detail: LibraryItemDetail, probe: ProbeResult | None, expected: Expected
) -> list[str]:
    """Problems with the result, in German. Empty: all is well."""
    problems: list[str] = []
    files = detail.audio_files
    if len(files) != 1 or files[0].extension != "m4b":
        names = ", ".join(file.rel_path for file in files[:3]) or "keine"
        problems.append(f"Audiobookshelf zeigt {len(files)} Dateien statt einer M4B ({names})")
        return problems

    if probe is None:
        problems.append("Die M4B ist für AudioARR nicht lesbar")
        return problems

    # The audio, not the container: an MP4 chapter track can make the container longer.
    length = probe.audio_duration if probe.audio_duration is not None else probe.duration
    if not duration_matches(length, expected.duration):
        found = _minutes(length) if length is not None else "unbekannt"
        wanted = _minutes(expected.duration) if expected.duration is not None else "?"
        problems.append(f"Laufzeit {found} statt {wanted}")

    if not probe.chapters:
        problems.append("Die M4B enthält keine Kapitel")
    elif expected.chapters and len(probe.chapters) != expected.chapters:
        problems.append(f"{len(probe.chapters)} Kapitel in der Datei statt {expected.chapters}")
    if not detail.chapters:
        problems.append("Audiobookshelf zeigt keine Kapitel")

    tags = {key.lower(): value for key, value in probe.tags.items()}
    if expected.title and _text(expected.title) not in _text(tags.get("title")):
        problems.append(f"Titel in der Datei: „{tags.get('title') or '-'}“")
    if expected.series:
        grouping = _text(tags.get("grouping"))
        wanted = _text(
            f"{expected.series} #{expected.position}" if expected.position else expected.series
        )
        if wanted not in grouping:
            problems.append(
                f"Serie und Band fehlen in der Datei (gefunden: „{tags.get('grouping') or '-'}“)"
            )
    return problems
