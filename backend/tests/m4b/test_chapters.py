"""Chapters for the merged M4B (AP-076) and the interface for the AI suggestion (AP-102)."""

import pytest

from audioarr.core.m4b.chapters import (
    ChapterFile,
    ChapterPlan,
    ChapterSource,
    PreparedChapter,
    is_generic_title,
    prepare_chapters,
    rename_chapters,
)
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import Chapter

BOOK = "Stadt des Verderbens"


def _titles(plan: ChapterPlan) -> list[str]:
    return [chapter.title for chapter in plan.chapters]


@pytest.mark.parametrize(
    "title",
    [
        "Track 03",
        "track03",
        "01",
        "CD 2 - Track 14",
        "Teil 1 von 12",
        "Kapitel IV",
        "Teil XIV",
        "Chapter 7",
        "Hörbuch - 012",
        "",
        "   ",
        "01_-_Track_01.mp3",
    ],
)
def test_names_that_say_nothing(title: str) -> None:
    assert is_generic_title(title)


@pytest.mark.parametrize(
    "title",
    ["Prolog", "01 - Der Wolf", "Kapitel 3: Die Flucht", "Epilogue", "Teil 2 - Tar Valon", "Civil"],
)
def test_names_worth_keeping(title: str) -> None:
    assert not is_generic_title(title)


def test_book_title_and_series_do_not_make_a_name_meaningful() -> None:
    context = [BOOK, "Die Chroniken", "Anna Autorin"]

    assert is_generic_title(f"{BOOK} - 001", context=context)
    assert is_generic_title("Die Chroniken 3 - Track 2", context=context)
    assert not is_generic_title(f"{BOOK} - Prolog", context=context)
    assert not is_generic_title(f"{BOOK} - 001")


def test_embedded_chapters_come_first_and_lie_on_one_time_line() -> None:
    files = [
        ChapterFile(
            duration=600,
            name="01.m4a",
            chapters=[
                PreparedChapter(start=0, end=200, title="Prolog"),
                PreparedChapter(start=200, end=600, title="Der Wolf"),
            ],
        ),
        ChapterFile(
            duration=300,
            name="02.m4a",
            chapters=[PreparedChapter(start=0, end=300, title="Die Flucht")],
        ),
    ]

    plan = prepare_chapters(files)

    assert plan.source is ChapterSource.EMBEDDED
    assert [(c.start, c.end, c.title) for c in plan.chapters] == [
        (0, 200, "Prolog"),
        (200, 600, "Der Wolf"),
        (600, 900, "Die Flucht"),
    ]
    assert plan.duration == 900
    assert not plan.all_generic


def test_file_titles_when_nothing_is_embedded() -> None:
    files = [
        ChapterFile(duration=100, name="01.mp3", tag_title="Prolog"),
        ChapterFile(duration=100, name="02 - Der Wolf.mp3"),
        ChapterFile(duration=100, name="03.mp3", tag_title="Track 3"),
    ]

    plan = prepare_chapters(files)

    assert plan.source is ChapterSource.FILES
    assert _titles(plan) == ["Prolog", "02 - Der Wolf", "Kapitel 3"]
    assert [chapter.generic for chapter in plan.chapters] == [False, False, True]


def test_numbered_files_take_the_audible_chapters_if_they_fit() -> None:
    files = [ChapterFile(duration=500, name=f"{BOOK} - {n:03}.mp3") for n in (1, 2)]
    catalog = [
        Chapter(title="Prolog", start_ms=0, length_ms=300_000),
        Chapter(title="Erstes Kapitel", start_ms=300_000, length_ms=690_000),
    ]

    plan = prepare_chapters(files, catalog=catalog, context=[BOOK])

    assert plan.source is ChapterSource.CATALOG
    assert _titles(plan) == ["Prolog", "Erstes Kapitel"]
    # The last chapter ends with the audio, not 10 s before it.
    assert plan.chapters[-1].end == 1000


def test_audible_chapters_of_another_edition_are_ignored() -> None:
    files = [ChapterFile(duration=500, name=f"Track {n}.mp3") for n in (1, 2)]
    catalog = [Chapter(title="Prolog", start_ms=0, length_ms=2_000_000)]

    plan = prepare_chapters(files, catalog=catalog, language=Language.EN)

    assert plan.source is ChapterSource.NUMBERED
    assert _titles(plan) == ["Chapter 1", "Chapter 2"]
    assert plan.all_generic


def test_names_that_differ_only_in_numbers_are_numbered() -> None:
    files = [ChapterFile(duration=60, name=f"Die Jagd {n}.mp3") for n in (1, 2, 3)]

    plan = prepare_chapters(files)

    assert plan.source is ChapterSource.NUMBERED
    assert _titles(plan) == ["Kapitel 1", "Kapitel 2", "Kapitel 3"]


def test_numbered_chapters_keep_the_exact_embedded_boundaries() -> None:
    files = [
        ChapterFile(
            duration=600,
            chapters=[
                PreparedChapter(start=0, end=250, title="Chapter 1"),
                PreparedChapter(start=250, end=600, title="Chapter 2"),
            ],
        )
    ]
    catalog = [Chapter(title="Kapitel 1", start_ms=0, length_ms=600_000)]

    plan = prepare_chapters(files, catalog=catalog)

    assert plan.source is ChapterSource.NUMBERED
    assert [(c.start, c.end) for c in plan.chapters] == [(0, 250), (250, 600)]


def test_no_files_no_chapters() -> None:
    plan = prepare_chapters([])

    assert plan.chapters == []
    assert plan.source is ChapterSource.NUMBERED


def test_titles_are_cleaned() -> None:
    files = [
        ChapterFile(duration=10, tag_title="  Der\tWolf\x00 "),
        ChapterFile(duration=10, tag_title="a" * 300),
    ]

    plan = prepare_chapters(files)

    assert plan.chapters[0].title == "Der Wolf"
    assert len(plan.chapters[1].title) == 200


def test_renaming_keeps_the_timing_and_marks_the_plan_manual() -> None:
    plan = prepare_chapters([ChapterFile(duration=100, name=f"{n}.mp3") for n in (1, 2)])

    renamed = rename_chapters(plan, ["Prolog", " Kapitel 2 "])

    assert renamed.source is ChapterSource.MANUAL
    assert _titles(renamed) == ["Prolog", "Kapitel 2"]
    assert [chapter.generic for chapter in renamed.chapters] == [False, True]
    assert [(c.start, c.end) for c in renamed.chapters] == [(c.start, c.end) for c in plan.chapters]
    # The plan survives the round trip through the database column.
    assert ChapterPlan.model_validate(renamed.model_dump(mode="json")) == renamed


@pytest.mark.parametrize(
    ("titles", "message"),
    [(["Prolog"], "expected 2 chapter names"), (["Prolog", "  "], "chapter 2 has no name")],
)
def test_renaming_needs_one_name_per_chapter(titles: list[str], message: str) -> None:
    plan = prepare_chapters([ChapterFile(duration=100, name=f"{n}.mp3") for n in (1, 2)])

    with pytest.raises(ValueError, match=message):
        rename_chapters(plan, titles)
