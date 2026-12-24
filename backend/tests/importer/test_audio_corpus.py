"""The analysis against real files and the real ffprobe (marker ``audio``)."""

import json
from pathlib import Path

import pytest

from audioarr.core.importer.analysis import analyze
from audioarr.core.importer.executor import execute_import
from audioarr.core.importer.ffprobe import FfprobeError, run_ffprobe
from audioarr.core.importer.models import ImportStatus, ImportTarget, SourceAnalysis
from audioarr.core.importer.planner import plan_import
from audioarr.core.library.scanner import SeriesEntry, scan_library
from audioarr.core.settings.schema import LibrarySettings
from audioarr.core.types import Language

from .corpus import CORPUS, Expected, build_corpus, tools

pytestmark = pytest.mark.audio


def test_a_playlist_with_an_audio_name_is_not_followed(tmp_path: Path) -> None:
    """ffmpeg goes by the content: it would fetch the addresses in the file."""
    playlist = tmp_path / "book.mp3"
    playlist.write_text(
        '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
        'mediaPresentationDuration="PT4S" profiles="urn:mpeg:dash:profile:isoff-main:2011">'
        '<Period><AdaptationSet mimeType="audio/mp4"><Representation id="1" bandwidth="64000">'
        "<BaseURL>http://127.0.0.1:9/a.m4a</BaseURL></Representation></AdaptationSet></Period>"
        "</MPD>"
    )

    with pytest.raises(FfprobeError, match="whitelist"):
        run_ffprobe(playlist)


@pytest.fixture(scope="session")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    ffmpeg, _ = tools()
    root = tmp_path_factory.mktemp("corpus")
    build_corpus(root, ffmpeg)
    return root


@pytest.fixture(scope="session")
def analyses(corpus: Path) -> dict[str, SourceAnalysis]:
    _, ffprobe = tools()
    return {name: analyze(corpus / name, ffprobe=ffprobe) for name in CORPUS}


@pytest.mark.parametrize("name", list(CORPUS))
def test_corpus(name: str, analyses: dict[str, SourceAnalysis]) -> None:
    expected: Expected = CORPUS[name]
    result = analyses[name]

    assert [audio.rel_path for audio in result.audio_files] == expected.order
    assert result.order_source is expected.source
    assert [problem.code for problem in result.problems] == expected.problems
    assert result.formats == expected.formats
    if expected.codec:
        assert {audio.codec for audio in result.audio_files} == {expected.codec}
    if expected.duration is not None:
        # MP3 and AAC pad every file to whole frames, up to about 0.1 s.
        tolerance = 0.05 + 0.1 * len(result.audio_files)
        assert result.total_duration == pytest.approx(expected.duration, abs=tolerance)
    if result.audio_files:
        first = result.audio_files[0]
        assert [chapter.title for chapter in first.chapters] == expected.chapters
        assert result.has_embedded_cover is expected.embedded_cover
        assert {key: first.tags.get(key) for key in expected.tags} == expected.tags
        assert all(audio.bitrate and audio.sample_rate for audio in result.audio_files)


def test_m4b_chapter_times(corpus: Path) -> None:
    _, ffprobe = tools()
    result = run_ffprobe(corpus / "m4b_with_chapters/Stadt des Verderbens.m4b", executable=ffprobe)
    assert [(round(c.start, 1), round(c.end, 1)) for c in result.chapters] == [
        (0.0, 1.0),
        (1.0, 2.0),
        (2.0, 3.0),
    ]


def test_import_of_the_cd_release_end_to_end(
    analyses: dict[str, SourceAnalysis], tmp_path: Path
) -> None:
    library = tmp_path / "books"
    library.mkdir()
    target = ImportTarget(
        title="Die Macht des Lichts",
        authors=["Robert Jordan", "Brandon Sanderson"],
        series="Das Rad der Zeit",
        series_position="13",
        language=Language.DE,
        runtime_minutes=1,
    )
    settings = LibrarySettings(root=str(library))
    plan = plan_import(target, analyses["mp3_on_two_cds"], settings, scan_library(library))
    # 3 s of audio against one minute in the catalog: the check works, the user confirms.
    assert [problem.code.value for problem in plan.problems] == ["runtime_mismatch"]

    outcome = execute_import(plan, accept={plan.problems[0].code})

    assert outcome.status is ImportStatus.IMPORTED
    (book,) = scan_library(library).books
    assert book.rel_path == "Robert Jordan/Das Rad der Zeit (DE)/13 - Die Macht des Lichts"
    assert book.series == [SeriesEntry(name="Das Rad der Zeit", sequence="13")]
    assert book.audio_file_count == 3
    # The renamed files play in the same order as the CDs.
    _, ffprobe = tools()
    titles = [
        run_ffprobe(library / book.rel_path / name, executable=ffprobe).tags["title"]
        for name in sorted(path.name for path in (library / book.rel_path).glob("*.mp3"))
    ]
    assert titles == ["Kapitel 1", "Kapitel 2", "Kapitel 3"]
    metadata = json.loads((library / book.rel_path / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["series"] == ["Das Rad der Zeit #13"]
