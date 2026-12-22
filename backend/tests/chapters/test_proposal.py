"""Laying Audible's chapters over the audio of a book (``core/chapters/proposal.py``)."""

from audioarr.core.chapters.proposal import Fit, fit_chapters
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import Chapter, ChapterSet

from .fakes import audible

ASIN = "B0RAD00001"


def test_same_length_fits_exactly() -> None:
    source = audible(ASIN, 600, 1800, 1200, names=["Prolog", "Der Auftrag", "Die Reise"])

    proposal = fit_chapters(source, 3601.5)

    assert proposal.fit is Fit.EXACT
    assert proposal.usable
    assert proposal.asin == ASIN
    assert not proposal.trimmed
    assert proposal.difference == 1.5
    assert proposal.named
    assert [(c.start, c.end, c.title) for c in proposal.chapters] == [
        (0.0, 600.0, "Prolog"),
        (600.0, 2400.0, "Der Auftrag"),
        # The last chapter ends with the audio.
        (2400.0, 3601.5, "Die Reise"),
    ]


def test_audio_without_audibles_clips_shifts_the_chapters() -> None:
    # Audible: 2 s "Audible präsentiert", 5 s at the end. The file from another shop has neither.
    source = audible(ASIN, 602, 1800, 1205, intro=2, outro=5)

    proposal = fit_chapters(source, 3600.0)

    assert proposal.fit is Fit.EXACT
    assert proposal.trimmed
    assert proposal.difference == 0.0
    assert proposal.source_runtime == 3600.0
    assert [(c.start, c.end) for c in proposal.chapters] == [
        (0.0, 600.0),
        (600.0, 2400.0),
        (2400.0, 3600.0),
    ]


def test_roughly_the_same_length_is_only_close() -> None:
    proposal = fit_chapters(audible(ASIN, 600, 1800, 1200), 3620.0)

    assert proposal.fit is Fit.CLOSE
    assert proposal.usable
    assert proposal.difference == 20.0
    assert len(proposal.chapters) == 3


def test_times_audible_does_not_vouch_for_are_only_close() -> None:
    proposal = fit_chapters(audible(ASIN, 600, 1800, 1200, accurate=False), 3600.0)

    assert proposal.fit is Fit.CLOSE
    assert not proposal.accurate


def test_another_length_is_another_recording() -> None:
    proposal = fit_chapters(audible(ASIN, 600, 1800, 1200), 5 * 3600.0)

    assert proposal.fit is Fit.MISMATCH
    assert not proposal.usable
    assert proposal.chapters == []
    assert proposal.difference == 14400.0
    assert proposal.source_runtime == 3600.0


def test_one_chapter_at_audible_is_no_help() -> None:
    assert fit_chapters(audible(ASIN, 3600), 3600.0).fit is Fit.NO_CHAPTERS
    assert fit_chapters(ChapterSet(provider_id=ASIN), 3600.0).fit is Fit.NO_CHAPTERS


def test_shorter_audio_drops_what_lies_behind_its_end() -> None:
    proposal = fit_chapters(audible(ASIN, 600, 1800, 1195, 5), 3590.0)

    assert proposal.fit is Fit.CLOSE
    assert [(c.start, c.end) for c in proposal.chapters] == [
        (0.0, 600.0),
        (600.0, 2400.0),
        (2400.0, 3590.0),
    ]


def test_numbers_only_are_not_names_and_empty_names_are_numbered() -> None:
    source = ChapterSet(
        provider_id=ASIN,
        chapters=[
            Chapter(title="", start_ms=0, length_ms=600_000),
            Chapter(title="Kapitel 2", start_ms=600_000, length_ms=600_000),
        ],
        runtime_ms=1_200_000,
    )

    proposal = fit_chapters(source, 1200.0, language=Language.EN)

    assert [c.title for c in proposal.chapters] == ["Chapter 1", "Kapitel 2"]
    assert not proposal.named


def test_runtime_is_taken_from_the_chapters_if_audible_gives_none() -> None:
    source = audible(ASIN, 600, 600).model_copy(update={"runtime_ms": None})

    assert fit_chapters(source, 1200.0).fit is Fit.EXACT
