"""Judging the chapter marks of one book (``core/chapters/check.py``)."""

from audioarr.core.chapters.check import (
    ChapterCode,
    ChapterStatus,
    audio_duration,
    inspect_chapters,
)

from .fakes import HOUR, chapters


def _codes(verdict: object) -> list[ChapterCode]:
    return [finding.code for finding in verdict.findings]  # type: ignore[attr-defined]


def test_real_chapters_are_fine() -> None:
    verdict = inspect_chapters(
        chapters(0, 1800, 3600, 2 * HOUR, names=["Prolog", "Der Auftrag", "Die Reise"]),
        file_durations=[2 * HOUR],
    )

    assert verdict.status is ChapterStatus.OK
    assert verdict.findings == []
    assert verdict.chapter_count == 3
    assert verdict.duration == 2 * HOUR


def test_numbered_chapters_inside_one_file_are_fine() -> None:
    # "Kapitel 1" says nothing, but the marks are real: nothing to repair.
    verdict = inspect_chapters(
        chapters(0, 1800, 3600, names=["Kapitel 1", "Kapitel 2"]), file_durations=[3600]
    )

    assert verdict.status is ChapterStatus.OK


def test_book_without_chapters_is_missing() -> None:
    verdict = inspect_chapters([], file_durations=[10 * HOUR])

    assert verdict.status is ChapterStatus.MISSING
    assert _codes(verdict) == [ChapterCode.NONE]


def test_one_chapter_for_a_whole_book_is_missing() -> None:
    verdict = inspect_chapters(chapters(0, 10 * HOUR), file_durations=[10 * HOUR])

    assert verdict.status is ChapterStatus.MISSING
    assert _codes(verdict) == [ChapterCode.SINGLE]
    assert verdict.findings[0].seconds == 10 * HOUR


def test_short_recording_needs_no_chapters() -> None:
    assert inspect_chapters([], file_durations=[600]).status is ChapterStatus.OK
    assert inspect_chapters(chapters(0, 600), file_durations=[600]).status is ChapterStatus.OK


def test_overlapping_and_unordered_chapters_are_broken() -> None:
    marks = chapters(0, 1800, 3600, 5400)
    marks[1] = marks[1].model_copy(update={"start": 900.0})
    marks[2] = marks[2].model_copy(update={"start": 100.0, "end": 5400.0})

    verdict = inspect_chapters(marks, file_durations=[5400])

    assert verdict.status is ChapterStatus.BROKEN
    assert _codes(verdict) == [ChapterCode.OVERLAP]
    assert verdict.findings[0].count == 2


def test_small_overlap_from_rounding_is_tolerated() -> None:
    marks = chapters(0, 1800, 3600, names=["Prolog", "Ende"])
    marks[1] = marks[1].model_copy(update={"start": 1799.6})

    assert inspect_chapters(marks, file_durations=[3600]).status is ChapterStatus.OK


def test_chapters_behind_the_end_of_the_audio_are_broken() -> None:
    # Marks of a longer recording on a shorter file.
    verdict = inspect_chapters(
        chapters(0, 1800, 3600, 5400, 7200, names=["A", "B", "C", "D"]), file_durations=[3700]
    )

    assert verdict.status is ChapterStatus.BROKEN
    assert _codes(verdict) == [ChapterCode.BEYOND_END]
    assert verdict.findings[0].count == 2


def test_chapters_that_stop_long_before_the_end_are_broken() -> None:
    verdict = inspect_chapters(
        chapters(0, 1800, 3600, names=["Prolog", "Anfang"]), file_durations=[10 * HOUR]
    )

    assert verdict.status is ChapterStatus.BROKEN
    assert _codes(verdict) == [ChapterCode.ENDS_EARLY]
    assert verdict.findings[0].seconds == 9 * HOUR


def test_holes_and_empty_chapters_are_broken() -> None:
    marks = chapters(60, 1800, 3600, 5400, names=["A", "B", "C"])
    marks[1] = marks[1].model_copy(update={"start": 2400.0})
    marks[2] = marks[2].model_copy(update={"start": 5400.0})

    verdict = inspect_chapters(marks, file_durations=[5400])

    assert verdict.status is ChapterStatus.BROKEN
    assert _codes(verdict) == [ChapterCode.EMPTY, ChapterCode.GAP]
    gap = verdict.findings[1]
    # 60 s before the first chapter, 600 s before the second, 1800 s before the third.
    assert (gap.count, gap.seconds) == (3, 2460.0)


def test_file_boundaries_with_empty_names_are_tracks() -> None:
    files = [1800.0, 1750.0, 1900.0]
    marks = chapters(0, 1800, 3550, 5450, names=["Track 01", "Track 02", "Track 03"])

    verdict = inspect_chapters(marks, file_durations=files)

    assert verdict.status is ChapterStatus.TRACKS
    assert _codes(verdict) == [ChapterCode.TRACK_NAMES]
    assert verdict.findings[0].count == 3


def test_the_book_title_in_every_name_does_not_make_it_a_name() -> None:
    files = [1800.0, 1800.0]
    marks = chapters(
        0, 1800, 3600, names=["Stadt des Verderbens - 001", "Stadt des Verderbens - 002"]
    )

    verdict = inspect_chapters(marks, file_durations=files, context=["Stadt des Verderbens"])

    assert verdict.status is ChapterStatus.TRACKS


def test_files_with_real_names_are_fine() -> None:
    files = [1800.0, 1800.0]
    marks = chapters(0, 1800, 3600, names=["01 - Prolog", "02 - Die Reise"])

    assert inspect_chapters(marks, file_durations=files).status is ChapterStatus.OK


def test_audio_duration_prefers_the_files() -> None:
    assert audio_duration([100.0, 200.0], 999.0) == 300.0
    assert audio_duration([100.0, None], 999.0) == 999.0
    assert audio_duration([], None) is None
    assert audio_duration([], 0.0) is None
