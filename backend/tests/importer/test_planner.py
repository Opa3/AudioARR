from pathlib import Path
from typing import Any

import pytest

from audioarr.core.importer.analysis import analyze
from audioarr.core.importer.models import ImportPlan, ImportTarget, ProblemCode, SourceAnalysis
from audioarr.core.importer.planner import plan_import
from audioarr.core.library.scanner import scan_library
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language
from audioarr.integrations.metadata.base import Chapter, EditionMetadata, SeriesRef

from .conftest import JPEG, PNG, FakeProbe, MakeTarget, add_library_book, audio_result, make_files
from .test_images import jpeg, png

MP3 = b"ID3\x04" + b"\x00" * 50
GERMAN = {"language": "German"}


@pytest.fixture
def source(downloads: Path) -> Path:
    return make_files(downloads / "Rad 14", {"01.mp3": MP3, "02.mp3": MP3})


@pytest.fixture
def analysis(source: Path, probe: FakeProbe) -> SourceAnalysis:
    return analyze(source, probe=probe)


def plan(
    target: ImportTarget,
    analysis: SourceAnalysis,
    settings: LibrarySettings,
) -> ImportPlan:
    return plan_import(target, analysis, settings, scan_library(Path(settings.root)))


def codes(items: list[Any]) -> list[ProblemCode]:
    return [item.code for item in items]


# --- folder names ----------------------------------------------------------------------------


def test_new_series_gets_the_language_suffix(
    rad_target: ImportTarget, analysis: SourceAnalysis, library_settings: LibrarySettings
) -> None:
    result = plan(rad_target, analysis, library_settings)

    assert result.problems == []
    assert result.rel_path == "Robert Jordan/Das Rad der Zeit (DE)/14 - Stadt des Verderbens"
    assert result.existing_folders == 0
    assert result.can_import
    assert [f.name for f in result.files] == [
        "01 - Stadt des Verderbens.mp3",
        "02 - Stadt des Verderbens.mp3",
    ]
    assert result.metadata["series"] == ["Das Rad der Zeit #14"]
    assert result.metadata["language"] == "German"
    assert result.folder_mode == 0o775
    assert result.file_mode == 0o664


def test_existing_series_folder_without_suffix_is_reused_for_german_books(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(
        library,
        "Robert Jordan/Das Rad der Zeit/13 - Die Macht des Lichts",
        metadata={**GERMAN, "series": ["Das Rad der Zeit #13"]},
    )
    result = plan(rad_target, analysis, library_settings)
    assert result.problems == []
    assert result.rel_path == "Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens"
    assert result.existing_folders == 2


def test_series_folder_without_any_language_hint_is_a_question(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Robert Jordan/Das Rad der Zeit/13 - Die Macht des Lichts")
    result = plan(rad_target, analysis, library_settings)
    assert [(p.code, p.rel_path) for p in result.problems] == [
        (ProblemCode.SERIES_LANGUAGE_UNKNOWN, "Robert Jordan/Das Rad der Zeit")
    ]
    # The plan names the folder it would use, so a confirmation is enough.
    assert result.rel_path == "Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens"
    assert result.blocking_problems({ProblemCode.SERIES_LANGUAGE_UNKNOWN}) == []


def test_catalog_folder_names_settle_the_question(
    make_target: MakeTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Robert Jordan/Das Rad der Zeit/13 - Die Macht des Lichts")
    target = make_target(series_folder="Das Rad der Zeit", book_folder="14 - Stadt des Verderbens")
    result = plan(target, analysis, library_settings)
    assert result.problems == []
    assert result.rel_path == "Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens"


@pytest.mark.parametrize(
    ("existing", "metadata"),
    [
        ("Robert Jordan/Das Rad der Zeit (EN)/13 - Towers of Midnight", None),
        ("Robert Jordan/Das Rad der Zeit/13 - Towers of Midnight", {"language": "English"}),
    ],
)
def test_series_folder_in_another_language_is_left_alone(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
    existing: str,
    metadata: dict[str, str] | None,
) -> None:
    add_library_book(library, existing, metadata=metadata)
    result = plan(rad_target, analysis, library_settings)
    assert result.problems == []
    assert result.rel_path == "Robert Jordan/Das Rad der Zeit (DE)/14 - Stadt des Verderbens"
    assert result.existing_folders == 1


def test_series_found_by_the_books_in_it(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(
        library,
        "Robert Jordan/Rad der Zeit/13 - Die Macht des Lichts",
        metadata={**GERMAN, "series": ["Das Rad der Zeit #13"]},
    )
    result = plan(rad_target, analysis, library_settings)
    assert result.rel_path == "Robert Jordan/Rad der Zeit/14 - Stadt des Verderbens"


@pytest.mark.parametrize(
    "folder", ["Jordan, Robert", "robert jordan", "Robert Jordan, Brandon Sanderson"]
)
def test_author_folder_spelled_differently_is_reused(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
    folder: str,
) -> None:
    add_library_book(library, f"{folder}/Der Drache")
    result = plan(rad_target, analysis, library_settings)
    assert result.folders[0] == folder
    assert result.existing_folders == 1


def test_author_folder_found_by_the_books_in_it(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "R. Jordan/Der Drache", metadata={"authors": ["Robert Jordan"]})
    assert plan(rad_target, analysis, library_settings).folders[0] == "R. Jordan"


def test_two_possible_author_folders_are_a_problem(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Jordan, Robert/Der Drache")
    add_library_book(library, "Robert  Jordan/Die Jagd")
    result = plan(rad_target, analysis, library_settings)
    assert codes(result.problems) == [ProblemCode.AUTHOR_FOLDER_AMBIGUOUS]
    assert not ProblemCode.AUTHOR_FOLDER_AMBIGUOUS.overridable
    # The folders to choose from, each whole: a name may hold the comma that joins them.
    [problem] = result.problems
    assert problem.choices == ("Jordan, Robert", "Robert  Jordan")
    assert problem.detail == "Jordan, Robert, Robert  Jordan"
    assert "choices" in problem.model_dump()
    assert "choices" not in result.problems[0].model_copy(update={"choices": ()}).model_dump()


def test_co_author_folder_is_used_if_the_first_author_has_none(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Brandon Sanderson/Elantris")
    assert plan(rad_target, analysis, library_settings).folders[0] == "Brandon Sanderson"


def test_series_under_another_author_is_mentioned(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(
        library,
        "Brandon Sanderson/Das Rad der Zeit (DE)/13 - Die Macht des Lichts",
    )
    add_library_book(library, "Robert Jordan/Der Drache")
    result = plan(rad_target, analysis, library_settings)
    assert result.folders[0] == "Robert Jordan"
    assert [(w.code, w.detail) for w in result.warnings] == [
        (ProblemCode.SERIES_FOLDER_ELSEWHERE, "Brandon Sanderson/Das Rad der Zeit (DE)")
    ]


@pytest.mark.parametrize(
    ("siblings", "expected"),
    [
        (["1 - Diebe im Olymp"], "2 - Im Bann des Zyklopen"),
        (["01 - Diebe im Olymp"], "02 - Im Bann des Zyklopen"),
        (["001 - Diebe im Olymp"], "002 - Im Bann des Zyklopen"),
        ([], "02 - Im Bann des Zyklopen"),
    ],
)
def test_position_follows_the_style_of_the_series_folder(
    make_target: MakeTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
    siblings: list[str],
    expected: str,
) -> None:
    for name in siblings:
        add_library_book(library, f"Rick Riordan/Percy Jackson (DE)/{name}")
    target = make_target(
        title="Im Bann des Zyklopen",
        authors=["Rick Riordan"],
        series="Percy Jackson",
        series_position="2",
        asin=None,
    )
    assert plan(target, analysis, library_settings).folders[-1] == expected


def test_standalone_book(
    make_target: MakeTarget, analysis: SourceAnalysis, library_settings: LibrarySettings
) -> None:
    target = make_target(
        title="Die Stadt der Träumenden Bücher",
        authors=["Walter Moers"],
        series=None,
        series_position=None,
    )
    result = plan(target, analysis, library_settings)
    assert result.problems == []
    assert result.rel_path == "Walter Moers/Die Stadt der Träumenden Bücher"
    assert result.metadata["series"] == []


def test_names_are_made_safe(
    make_target: MakeTarget, analysis: SourceAnalysis, library_settings: LibrarySettings
) -> None:
    target = make_target(title="Star Wars: Thrawn / Teil 1?", series=None, series_position=None)
    result = plan(target, analysis, library_settings)
    assert result.folders[-1] == "Star Wars - Thrawn - Teil 1"
    assert result.files[0].name == "01 - Star Wars - Thrawn - Teil 1.mp3"
    # metadata.json keeps the real title.
    assert result.metadata["title"] == "Star Wars: Thrawn / Teil 1?"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"title": " "}, ProblemCode.TITLE_MISSING),
        ({"authors": []}, ProblemCode.AUTHOR_MISSING),
        ({"language": None}, ProblemCode.LANGUAGE_MISSING),
        ({"series_position": None}, ProblemCode.POSITION_MISSING),
    ],
)
def test_missing_catalog_data(
    make_target: MakeTarget,
    analysis: SourceAnalysis,
    library_settings: LibrarySettings,
    changes: dict[str, Any],
    code: ProblemCode,
) -> None:
    result = plan(make_target(**changes), analysis, library_settings)
    assert code in codes(result.problems)
    assert not result.can_import


def test_custom_templates(
    rad_target: ImportTarget, analysis: SourceAnalysis, library: Path
) -> None:
    settings = LibrarySettings(
        root=str(library),
        series_folder_template="{author}/{series}/{title} (Band {position})",
        multi_file_template="{title} - Teil {index} von {count}",
    )
    result = plan(rad_target, analysis, settings)
    assert result.rel_path == "Robert Jordan/Das Rad der Zeit/Stadt des Verderbens (Band 14)"
    assert [f.name for f in result.files] == [
        "Stadt des Verderbens - Teil 01 von 2.mp3",
        "Stadt des Verderbens - Teil 02 von 2.mp3",
    ]


# --- conflicts -------------------------------------------------------------------------------


def test_position_already_taken(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Robert Jordan/Das Rad der Zeit (DE)/14 - Ein anderer Titel")
    result = plan(rad_target, analysis, library_settings)
    assert [(p.code, p.rel_path) for p in result.problems] == [
        (
            ProblemCode.DUPLICATE_POSITION,
            "Robert Jordan/Das Rad der Zeit (DE)/14 - Ein anderer Titel",
        )
    ]


def test_book_already_in_the_library_under_another_name(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Sonstiges/Rad 14", metadata={"asin": "b0test0014"})
    result = plan(rad_target, analysis, library_settings)
    assert [(p.code, p.rel_path) for p in result.problems] == [
        (ProblemCode.ALREADY_IN_LIBRARY, "Sonstiges/Rad 14")
    ]


def test_same_title_by_another_author_is_no_duplicate(
    make_target: MakeTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(library, "Jemand Anders/Stadt des Verderbens")
    result = plan(make_target(asin=None), analysis, library_settings)
    assert result.problems == []


def test_target_folder_with_other_content(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(
        library,
        "Robert Jordan/Das Rad der Zeit (DE)/14 - Stadt des Verderbens",
        audio=["a.mp3", "b.mp3", "c.mp3"],
    )
    result = plan(rad_target, analysis, library_settings)
    assert codes(result.problems) == [ProblemCode.TARGET_EXISTS]
    assert not ProblemCode.TARGET_EXISTS.overridable


def test_target_folder_from_an_earlier_run(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    add_library_book(
        library,
        "Robert Jordan/Das Rad der Zeit (DE)/14 - Stadt des Verderbens",
        audio=["01 - Stadt des Verderbens.mp3", "02 - Stadt des Verderbens.mp3"],
        audio_bytes=MP3,
        metadata={"asin": "B0TEST0014", **GERMAN},
    )
    result = plan(rad_target, analysis, library_settings)
    assert result.problems == []
    assert result.target_exists


def test_non_empty_folder_without_audio_is_in_the_way(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
) -> None:
    make_files(
        library, {"Robert Jordan/Das Rad der Zeit (DE)/14 - Stadt des Verderbens/x.txt": "x"}
    )
    assert codes(plan(rad_target, analysis, library_settings).problems) == [
        ProblemCode.TARGET_EXISTS
    ]


def test_linked_folder_in_the_library_is_unsafe(
    rad_target: ImportTarget,
    analysis: SourceAnalysis,
    library: Path,
    library_settings: LibrarySettings,
    tmp_path: Path,
) -> None:
    (tmp_path / "elsewhere").mkdir()
    (library / "Robert Jordan").symlink_to(tmp_path / "elsewhere")
    result = plan(rad_target, analysis, library_settings)
    assert [(p.code, p.rel_path) for p in result.problems] == [
        (ProblemCode.UNSAFE_PATH, "Robert Jordan")
    ]


def test_download_inside_the_library_is_unsafe(
    rad_target: ImportTarget, library: Path, library_settings: LibrarySettings, probe: FakeProbe
) -> None:
    source = make_files(library / "incoming", {"01.mp3": MP3})
    result = plan(rad_target, analyze(source, probe=probe), library_settings)
    assert ProblemCode.UNSAFE_PATH in codes(result.problems)


def test_scan_of_another_library_is_a_programming_error(
    rad_target: ImportTarget, analysis: SourceAnalysis, library: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="another library"):
        plan_import(rad_target, analysis, LibrarySettings(root=str(library)), scan_library(other))


# --- checks against the audio ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("minutes", "problem", "warning"),
    [
        (2, None, None),
        (3, ProblemCode.RUNTIME_MISMATCH, None),
        (2.2, None, ProblemCode.RUNTIME_DEVIATION),
    ],
)
def test_runtime_is_compared_with_the_catalog(
    make_target: MakeTarget,
    source: Path,
    library_settings: LibrarySettings,
    minutes: float,
    problem: ProblemCode | None,
    warning: ProblemCode | None,
) -> None:
    analysis = analyze(source, probe=FakeProbe(audio_result(60 * minutes / 2)))
    result = plan(make_target(runtime_minutes=2), analysis, library_settings)
    assert codes(result.problems) == ([problem] if problem else [])
    assert ProblemCode.RUNTIME_DEVIATION in codes(result.warnings) if warning else True


def test_language_in_the_tags_must_fit(
    rad_target: ImportTarget, source: Path, library_settings: LibrarySettings
) -> None:
    analysis = analyze(source, probe=FakeProbe(audio_result(tags={"language": "eng"})))
    result = plan(rad_target, analysis, library_settings)
    assert [(p.code, p.detail) for p in result.problems] == [
        (ProblemCode.LANGUAGE_MISMATCH, "tags say en, catalog says de")
    ]


def test_the_plan_keeps_what_the_files_are(
    rad_target: ImportTarget, source: Path, library_settings: LibrarySettings
) -> None:
    probe = FakeProbe(audio_result(1800, tags={"language": "ger", "album": "Stadt des Verderbens"}))
    result = plan(rad_target, analyze(source, probe=probe), library_settings)

    found = result.found
    assert found is not None
    assert (found.files, found.formats, found.duration_seconds) == (2, ["mp3"], 3600.0)
    assert found.bytes == 2 * len(MP3)
    assert (found.tag_title, found.tag_language) == ("Stadt des Verderbens", "de")
    assert found.bitrate_kbps == round(2 * len(MP3) * 8 / 3600 / 1000)


def test_album_tag_of_another_book_is_a_warning(
    rad_target: ImportTarget, source: Path, library_settings: LibrarySettings
) -> None:
    analysis = analyze(source, probe=FakeProbe(audio_result(tags={"album": "Der Herr der Ringe"})))
    assert codes(plan(rad_target, analysis, library_settings).warnings) == [ProblemCode.TAGS_DIFFER]


# --- chapters and cover ----------------------------------------------------------------------

CHAPTERS = [
    Chapter(title="Prolog", start_ms=0, length_ms=50_000),
    Chapter(title="", start_ms=50_000, length_ms=70_000),
]


def test_catalog_chapters_are_used_if_they_fit(
    make_target: MakeTarget, analysis: SourceAnalysis, library_settings: LibrarySettings
) -> None:
    result = plan(make_target(chapters=CHAPTERS), analysis, library_settings)
    assert result.metadata["chapters"] == [
        {"id": 0, "start": 0.0, "end": 50.0, "title": "Prolog"},
        {"id": 1, "start": 50.0, "end": 120.0, "title": "Kapitel 2"},
    ]


def test_catalog_chapters_that_do_not_fit_are_dropped(
    make_target: MakeTarget, source: Path, library_settings: LibrarySettings
) -> None:
    analysis = analyze(source, probe=FakeProbe(audio_result(90.0)))
    result = plan(make_target(chapters=CHAPTERS), analysis, library_settings)
    assert result.metadata["chapters"] == []
    assert [(w.code, w.detail) for w in result.warnings] == [
        (ProblemCode.CHAPTERS_NOT_USED, "chapters end at 120 s, audio is 180 s")
    ]


def test_embedded_chapters_win(
    make_target: MakeTarget, downloads: Path, library_settings: LibrarySettings
) -> None:
    from audioarr.core.importer.models import ProbeChapter

    source = make_files(downloads / "m4b", {"Buch.m4b": MP3}) / "Buch.m4b"
    probe = FakeProbe(
        audio_result(
            120.0, chapters=[ProbeChapter(start=0, end=60), ProbeChapter(start=60, end=120)]
        )
    )
    result = plan(make_target(chapters=CHAPTERS), analyze(source, probe=probe), library_settings)
    assert result.metadata["chapters"] == []
    assert result.warnings == []
    assert [f.name for f in result.files] == ["Stadt des Verderbens.m4b"]


def test_cover_from_the_catalog(
    make_target: MakeTarget, analysis: SourceAnalysis, library_settings: LibrarySettings
) -> None:
    result = plan(make_target(cover=JPEG), analysis, library_settings)
    assert result.cover is not None
    assert (result.cover.name, result.cover.data, result.cover.source) == ("cover.jpg", JPEG, None)


def test_cover_from_the_download_keeps_its_type(
    rad_target: ImportTarget,
    downloads: Path,
    probe: FakeProbe,
    library_settings: LibrarySettings,
) -> None:
    source = make_files(
        downloads / "book", {"01.mp3": MP3, "back.jpg": JPEG, "Folder.jpg": PNG, "fake.jpg": b"no"}
    )
    result = plan(rad_target, analyze(source, probe=probe), library_settings)
    assert result.cover is not None
    assert result.cover.name == "cover.png"
    assert result.cover.source == source / "Folder.jpg"


def test_without_cover_a_warning(
    make_target: MakeTarget, source: Path, library_settings: LibrarySettings
) -> None:
    analysis = analyze(source, probe=FakeProbe(audio_result(has_cover=False)))
    result = plan(make_target(cover=b"not an image"), analysis, library_settings)
    assert result.cover is None
    assert codes(result.warnings) == [ProblemCode.COVER_INVALID, ProblemCode.COVER_MISSING]


def test_a_small_catalog_cover_gives_way_to_a_larger_one_in_the_download(
    make_target: MakeTarget, downloads: Path, probe: FakeProbe, library_settings: LibrarySettings
) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3, "cover.jpg": jpeg(1400, 1400)})
    analysis = analyze(source, probe=probe)

    small = plan(make_target(cover=png(300, 300)), analysis, library_settings)
    assert small.cover is not None
    assert (small.cover.source, small.cover.width) == (source / "cover.jpg", 1400)
    assert small.warnings == []

    large = plan(make_target(cover=png(1024, 1024)), analysis, library_settings)
    assert large.cover is not None and large.cover.from_catalog
    assert (large.cover.width, large.cover.height) == (1024, 1024)


def test_a_small_cover_is_a_warning(
    make_target: MakeTarget,
    source: Path,
    analysis: SourceAnalysis,
    library_settings: LibrarySettings,
) -> None:
    result = plan(make_target(cover=png(240, 240)), analysis, library_settings)

    assert result.cover is not None and result.cover.from_catalog
    assert codes(result.warnings) == [ProblemCode.COVER_SMALL]
    assert result.warnings[0].detail == "240x240"


def test_target_from_provider_metadata() -> None:
    edition = EditionMetadata(
        provider="audible",
        provider_id="B0TEST0014",
        title="Stadt des Verderbens",
        authors=["Robert Jordan"],
        series=[SeriesRef(name="Das Rad der Zeit", position="14")],
        language=Language.DE,
        runtime_minutes=1500,
        asin="B0TEST0014",
    )
    target = ImportTarget.from_edition(edition, cover=JPEG, author_folder="Robert Jordan")
    assert (target.series, target.series_position, target.runtime_minutes) == (
        "Das Rad der Zeit",
        "14",
        1500,
    )
    assert target.author_folder == "Robert Jordan"
    assert target.cover == JPEG


def test_plan_survives_a_round_trip_through_json(
    make_target: MakeTarget, analysis: SourceAnalysis, library_settings: LibrarySettings
) -> None:
    result = plan(make_target(cover=JPEG, chapters=CHAPTERS), analysis, library_settings)
    assert ImportPlan.model_validate_json(result.model_dump_json()) == result
