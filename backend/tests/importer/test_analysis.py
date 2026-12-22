import errno
import os
from pathlib import Path
from typing import Any

import pytest

from audioarr.core.importer import analysis as analysis_module
from audioarr.core.importer.analysis import analyze
from audioarr.core.importer.ffprobe import (
    FfprobeError,
    FfprobeNotFoundError,
    parse_probe_output,
    run_ffprobe,
)
from audioarr.core.importer.models import FileKind, OrderSource, ProblemCode

from .conftest import JPEG, FakeProbe, audio_result, make_files, unreadable

MP3 = b"ID3\x04\x00\x00" + b"\x00" * 100

# --- interpreting ffprobe ------------------------------------------------------------------

M4B_OUTPUT: dict[str, Any] = {
    "streams": [
        {
            "codec_type": "audio",
            "codec_name": "aac",
            "sample_rate": "44100",
            "channels": 2,
            "bit_rate": "125000",
            "duration": "3600.5",
            "tags": {"language": "eng", "handler_name": "SoundHandler"},
            "disposition": {"attached_pic": 0},
        },
        {"codec_type": "data", "codec_name": "bin_data"},
        {"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}},
    ],
    "chapters": [
        {"start_time": "0.000000", "end_time": "1800.0", "tags": {"title": "Kapitel 1"}},
        {"start_time": "1800.0", "end_time": "3600.5", "tags": {"title": "Kapitel 2"}},
        {"start_time": "5", "end_time": "1"},
    ],
    "format": {
        "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
        "duration": "3600.500000",
        "bit_rate": "128000",
        "tags": {"title": "Stadt des Verderbens", "ARTIST": "Robert Jordan", "album": " "},
    },
}


def test_parse_m4b_with_chapters_and_cover() -> None:
    result = parse_probe_output(M4B_OUTPUT)

    assert result.has_audio and result.has_cover and not result.has_video
    assert result.codec == "aac"
    assert result.duration == 3600.5
    assert result.bitrate == 128000
    assert result.sample_rate == 44100
    assert result.channels == 2
    # Keys in lower case, empty values dropped, the MP4 stream language is not the book's.
    assert result.tags == {"title": "Stadt des Verderbens", "artist": "Robert Jordan"}
    assert [(c.title, c.start, c.end) for c in result.chapters] == [
        ("Kapitel 1", 0.0, 1800.0),
        ("Kapitel 2", 1800.0, 3600.5),
    ]


def test_parse_ogg_keeps_the_tags_of_the_stream() -> None:
    output = {
        "streams": [
            {
                "codec_type": "audio",
                "codec_name": "opus",
                "duration": "10.0",
                "tags": {"TITLE": "Kapitel 1", "LANGUAGE": "deu", "TRACKNUMBER": "1"},
            }
        ],
        "format": {"format_name": "ogg"},
    }
    result = parse_probe_output(output)
    assert result.duration == result.audio_duration == 10.0
    assert result.tags == {"title": "Kapitel 1", "language": "deu", "tracknumber": "1"}


def test_parse_keeps_the_length_of_the_audio_apart_from_the_container() -> None:
    # ffprobe 5.1 counts the chapter track of an MP4 towards the length of the container.
    output = {
        "streams": [
            {"codec_type": "audio", "codec_name": "aac", "duration": "6.0"},
            {"codec_type": "data", "codec_name": "bin_data", "duration": "180.0"},
        ],
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "180.0"},
    }
    result = parse_probe_output(output)
    assert (result.duration, result.audio_duration) == (180.0, 6.0)


def test_parse_recognises_real_video() -> None:
    output = {
        "streams": [
            {"codec_type": "video", "codec_name": "h264"},
            {"codec_type": "audio", "codec_name": "aac"},
        ],
        "format": {"format_name": "mov,mp4", "duration": "N/A"},
    }
    result = parse_probe_output(output)
    assert result.has_video
    assert result.duration is None


def test_parse_tolerates_garbage() -> None:
    result = parse_probe_output({"streams": "nope", "format": [], "chapters": [1, {}]})
    assert not result.has_audio
    assert result.chapters == []


def test_missing_ffprobe_is_a_setup_error(tmp_path: Path) -> None:
    with pytest.raises(FfprobeNotFoundError):
        run_ffprobe(tmp_path / "a.mp3", executable="ffprobe-that-does-not-exist")


# --- analysing a download --------------------------------------------------------------------


def codes(problems: list[Any]) -> list[ProblemCode]:
    return [problem.code for problem in problems]


def test_folder_with_disc_folders_cover_and_companions(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(
        downloads / "Rad 14",
        {
            "CD2/01.mp3": MP3,
            "CD1/02.mp3": MP3,
            "CD1/01.mp3": MP3,
            "cover.jpg": JPEG,
            "info.nfo": "Release",
            ".hidden.parts": b"\x00",
            "__MACOSX/._01.mp3": b"\x00",
        },
    )

    result = analyze(source, probe=probe)

    assert result.problems == []
    assert not result.is_single_file
    assert [audio.rel_path for audio in result.audio_files] == [
        "CD1/01.mp3",
        "CD1/02.mp3",
        "CD2/01.mp3",
    ]
    assert [(audio.disc, audio.track) for audio in result.audio_files] == [(1, 1), (1, 2), (2, 1)]
    assert result.order_source is OrderSource.FILE_NAMES
    assert result.total_duration == 180.0
    assert result.formats == ["mp3"]
    assert [image.rel_path for image in result.images] == ["cover.jpg"]
    assert {(f.rel_path, f.kind) for f in result.other_files} == {
        ("info.nfo", FileKind.COMPANION),
        (".hidden.parts", FileKind.IGNORED),
    }
    assert len(probe.calls) == 3


def test_single_file_download(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(downloads, {"Stadt des Verderbens.m4b": MP3}) / "Stadt des Verderbens.m4b"
    result = analyze(source, probe=probe)
    assert result.is_single_file
    assert result.order_source is OrderSource.SINGLE
    assert [audio.format for audio in result.audio_files] == ["m4b"]


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("setup.exe", b"MZ", ProblemCode.FORBIDDEN_FILE),
        ("cover.jpg", b"\x7fELF\x02\x01", ProblemCode.FORBIDDEN_FILE),
        ("Buch.rar", b"Rar!", ProblemCode.ARCHIVE),
        ("02.mp3.!qB", MP3, ProblemCode.INCOMPLETE_DOWNLOAD),
        ("Film.mkv", b"\x1aE\xdf\xa3", ProblemCode.UNKNOWN_FILE_TYPE),
    ],
)
def test_files_that_block_the_import(
    downloads: Path, probe: FakeProbe, name: str, content: bytes, code: ProblemCode
) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3, name: content})
    result = analyze(source, probe=probe)
    assert [(p.code, p.rel_path) for p in result.problems] == [(code, name)]
    assert code.overridable is (code is ProblemCode.UNKNOWN_FILE_TYPE)


def test_links_are_never_followed(downloads: Path, tmp_path: Path, probe: FakeProbe) -> None:
    secret = make_files(tmp_path / "elsewhere", {"secret.mp3": MP3})
    source = make_files(downloads / "book", {"01.mp3": MP3})
    (source / "02.mp3").symlink_to(secret / "secret.mp3")
    (source / "more").symlink_to(secret)

    result = analyze(source, probe=probe)

    assert sorted((p.code, p.rel_path) for p in result.problems) == [
        (ProblemCode.SYMLINK, "02.mp3"),
        (ProblemCode.SYMLINK, "more"),
    ]
    assert [path.name for path in probe.calls] == ["01.mp3"]
    assert not ProblemCode.SYMLINK.overridable


def test_source_that_is_a_link(downloads: Path, tmp_path: Path, probe: FakeProbe) -> None:
    real = make_files(tmp_path / "real", {"01.mp3": MP3})
    (downloads / "book").symlink_to(real)
    assert codes(analyze(downloads / "book", probe=probe).problems) == [ProblemCode.SYMLINK]


def test_missing_source(downloads: Path, probe: FakeProbe) -> None:
    result = analyze(downloads / "gone", probe=probe)
    assert codes(result.problems) == [ProblemCode.SOURCE_MISSING]
    assert result.audio_files == []


def test_unreadable_empty_and_video_files(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(
        downloads / "book",
        {"01.mp3": MP3, "02.mp3": MP3, "03.mp3": b"", "04.mp4": MP3, "05.mp3": MP3},
    )
    probe.set("02.mp3", unreadable())
    probe.set("04.mp4", audio_result(has_video=True))
    probe.set("05.mp3", audio_result(has_audio=False))

    result = analyze(source, probe=probe)

    assert [(p.code, p.rel_path) for p in result.problems] == [
        (ProblemCode.UNREADABLE_AUDIO, "02.mp3"),
        (ProblemCode.UNREADABLE_AUDIO, "03.mp3"),
        (ProblemCode.VIDEO_CONTENT, "04.mp4"),
        (ProblemCode.UNREADABLE_AUDIO, "05.mp3"),
    ]
    assert [audio.rel_path for audio in result.audio_files] == ["01.mp3"]


def test_no_audio_at_all(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(downloads / "book", {"cover.jpg": JPEG, "info.nfo": "x"})
    assert codes(analyze(source, probe=probe).problems) == [ProblemCode.NO_AUDIO]


def test_mixed_formats_and_unknown_duration(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3, "02.m4a": MP3})
    probe.set("02.m4a", audio_result(duration=None))
    result = analyze(source, probe=probe)
    assert codes(result.problems) == [ProblemCode.MIXED_FORMATS]
    assert codes(result.warnings) == [ProblemCode.DURATION_UNKNOWN]
    assert result.total_duration is None


def test_ffprobe_is_required_for_audio(downloads: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3})

    def missing(executable: str = "ffprobe") -> str:
        raise FfprobeNotFoundError("ffprobe not found")

    monkeypatch.setattr(analysis_module, "find_ffprobe", missing)
    with pytest.raises(FfprobeNotFoundError):
        analyze(source)


def test_analysis_never_writes(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3, "cover.jpg": JPEG})
    before = {path: os.lstat(path) for path in source.rglob("*")}
    analyze(source, probe=probe)
    after = {path: os.lstat(path) for path in source.rglob("*")}
    assert {p: (s.st_mtime_ns, s.st_mode, s.st_size) for p, s in before.items()} == {
        p: (s.st_mtime_ns, s.st_mode, s.st_size) for p, s in after.items()
    }


def test_probe_errors_carry_no_full_path(downloads: Path, probe: FakeProbe) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3})
    probe.set("01.mp3", FfprobeError("01.mp3: Invalid data found when processing input"))
    (problem,) = analyze(source, probe=probe).problems
    assert str(downloads) not in problem.detail


def test_a_file_that_may_not_be_read_is_not_a_link(
    downloads: Path, probe: FakeProbe, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = make_files(downloads / "book", {"01.mp3": MP3})
    real_open = os.open

    def denied(path: Any, *args: Any, **kwargs: Any) -> int:
        if str(path).endswith("01.mp3"):
            raise PermissionError(errno.EACCES, "Permission denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", denied)

    result = analyze(source, probe=probe)

    assert codes(result.problems) == [ProblemCode.SOURCE_UNREADABLE]
