"""Lay the chapters Audible lists for an edition over the audio of a book (``docs/kapitel.md``).

Audible's chapters belong to Audible's own file. They fit a book in the library only if both
have the same length: then it is the same recording. Audible's file starts and ends with a
short clip of its own ("Audible präsentiert ..."); a file from another shop lacks both, so the
chapters are tried with and without them. Pure functions.
"""

from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel, Field

from audioarr.core.m4b.chapters import MAX_TITLE_LENGTH, names_say_nothing, numbered_title
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import ChapterSet

EXACT_TOLERANCE = 3.0
"""Seconds between the audio and Audible's runtime that still count as the same recording."""
CLOSE_TOLERANCE = 30.0
"""Up to here a person may still take the chapters; they can be off by that much."""


class Fit(StrEnum):
    EXACT = "exact"
    """Same length: the chapters can be taken as they are."""
    CLOSE = "close"
    """Nearly the same length, or Audible does not vouch for the times: a person decides."""
    MISMATCH = "mismatch"
    """Another length, so probably another recording. Nothing to take."""
    NO_CHAPTERS = "no_chapters"
    """Audible has no chapters for the edition, or only one."""
    NO_ASIN = "no_asin"
    """Nobody knows which edition at Audible the book is."""
    UNAVAILABLE = "unavailable"
    """The lookup failed. It is tried again with the next check."""


class ProposedChapter(BaseModel):
    start: float
    """Seconds from the start of the book."""
    end: float
    title: str


class Proposal(BaseModel):
    """What Audible offers for one book, already laid over its audio."""

    asin: str | None = None
    fit: Fit
    trimmed: bool = False
    """The chapters are shifted, because the audio lacks Audible's clips at start and end."""
    difference: float | None = None
    """Seconds the audio is longer (positive) or shorter than what the chapters were made for."""
    source_runtime: float | None = None
    """Seconds of audio the chapters were made for, without the clips if ``trimmed``."""
    accurate: bool = True
    named: bool = False
    """At least one chapter has a name that says more than a number."""
    chapters: list[ProposedChapter] = Field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.fit in (Fit.EXACT, Fit.CLOSE) and len(self.chapters) >= 2


def _title(raw: str, index: int, language: Language | None) -> str:
    cleaned = " ".join("".join(c if c.isprintable() else " " for c in raw).split())
    return cleaned[:MAX_TITLE_LENGTH] or numbered_title(index, language)


def fit_chapters(
    source: ChapterSet,
    duration: float,
    *,
    language: Language | None = None,
    context: Sequence[str] = (),
) -> Proposal:
    """The chapters of ``source`` for a book whose audio is ``duration`` seconds long."""
    asin = source.provider_id
    ordered = sorted(
        (chapter for chapter in source.chapters if chapter.length_ms > 0),
        key=lambda chapter: chapter.start_ms,
    )
    if len(ordered) < 2 or duration <= 0:
        return Proposal(asin=asin, fit=Fit.NO_CHAPTERS, accurate=source.accurate)
    runtime = (
        source.runtime_ms / 1000
        if source.runtime_ms
        else max(chapter.start_ms + chapter.length_ms for chapter in ordered) / 1000
    )
    intro, outro = source.intro_ms / 1000, source.outro_ms / 1000
    options = [(False, runtime)]
    if intro + outro > 0 and runtime - intro - outro > 0:
        options.append((True, runtime - intro - outro))
    # On a tie the chapters stay as Audible lists them.
    trimmed, expected = min(options, key=lambda option: abs(duration - option[1]))
    difference = duration - expected
    if abs(difference) <= EXACT_TOLERANCE:
        fit = Fit.EXACT if source.accurate else Fit.CLOSE
    elif abs(difference) <= CLOSE_TOLERANCE:
        fit = Fit.CLOSE
    else:
        fit = Fit.MISMATCH
    proposal = Proposal(
        asin=asin,
        fit=fit,
        trimmed=trimmed,
        difference=round(difference, 1),
        source_runtime=round(expected, 1),
        accurate=source.accurate,
    )
    if fit is Fit.MISMATCH:
        return proposal
    shift = intro if trimmed else 0.0
    starts = [max(0.0, chapter.start_ms / 1000 - shift) for chapter in ordered]
    starts[0] = 0.0
    chapters: list[ProposedChapter] = []
    for index, chapter in enumerate(ordered):
        start = starts[index]
        end = min(starts[index + 1] if index + 1 < len(ordered) else duration, duration)
        # Swallowed by the clip at the start, or behind the end of a slightly shorter audio.
        if end - start <= 0:
            continue
        chapters.append(
            ProposedChapter(
                start=round(start, 3),
                end=round(end, 3),
                title=_title(chapter.title, len(chapters) + 1, language),
            )
        )
    if len(chapters) < 2:
        return proposal.model_copy(update={"fit": Fit.NO_CHAPTERS})
    # The last chapter ends with the audio, so no second is lost or invented.
    chapters[-1] = chapters[-1].model_copy(update={"end": round(duration, 3)})
    named = not names_say_nothing([chapter.title for chapter in chapters], context=context)
    return proposal.model_copy(update={"chapters": chapters, "named": named})
