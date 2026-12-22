import pytest

from audioarr.core.importer.files import classify, image_type, looks_executable
from audioarr.core.importer.models import FileKind, ImageType, OrderSource, ProblemCode
from audioarr.core.importer.ordering import OrderItem, order_audio_files

PE_HEADER = b"MZ" + b"\x00" * 58 + (64).to_bytes(4, "little") + b"PE\0\0" + b"\x00" * 20

# --- which files are allowed ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "header", "kind"),
    [
        ("01 - Kapitel 1.mp3", b"ID3\x04", FileKind.AUDIO),
        ("Buch.m4b", b"\x00\x00\x00\x20ftypM4B ", FileKind.AUDIO),
        ("Buch.OPUS", b"OggS", FileKind.AUDIO),
        ("cover.jpg", b"\xff\xd8\xff\xe0", FileKind.IMAGE),
        ("folder.PNG", b"\x89PNG\r\n\x1a\n", FileKind.IMAGE),
        ("info.nfo", b"Release info", FileKind.COMPANION),
        ("booklet.pdf", b"%PDF-1.7", FileKind.COMPANION),
        ("playlist.m3u", b"#EXTM3U", FileKind.COMPANION),
        (".DS_Store", b"\x00\x00\x00\x01Bud1", FileKind.IGNORED),
        ("._01.mp3", b"\x00\x05\x16\x07", FileKind.IGNORED),
        ("Thumbs.db", b"\xd0\xcf\x11\xe0", FileKind.IGNORED),
        ("setup.exe", PE_HEADER, FileKind.EXECUTABLE),
        ("Hörbuch.mp3.exe", PE_HEADER, FileKind.EXECUTABLE),
        ("start.bat", b"@echo off", FileKind.EXECUTABLE),
        ("Visit us.url", b"[InternetShortcut]", FileKind.EXECUTABLE),
        ("Kapitel.lnk", b"L\x00\x00\x00", FileKind.EXECUTABLE),
        # Programs that pretend to be something harmless are recognised by their content.
        ("cover.jpg", PE_HEADER, FileKind.EXECUTABLE),
        ("02.mp3", b"\x7fELF\x02\x01\x01", FileKind.EXECUTABLE),
        ("readme.txt", b"#!/bin/sh\nrm -rf ~", FileKind.EXECUTABLE),
        ("Buch.m4a", b"\xcf\xfa\xed\xfe", FileKind.EXECUTABLE),
        ("Buch.zip", b"PK\x03\x04", FileKind.ARCHIVE),
        ("Buch.part1.rar", b"Rar!", FileKind.ARCHIVE),
        ("Buch.r00", b"Rar!", FileKind.ARCHIVE),
        ("Buch.7z.001", b"7z\xbc\xaf", FileKind.ARCHIVE),
        ("03.mp3.!qB", b"ID3", FileKind.INCOMPLETE),
        ("Film.mkv", b"\x1aE\xdf\xa3", FileKind.UNKNOWN),
        ("Folge 1.avi", b"RIFF\x00\x00\x00\x00AVI ", FileKind.UNKNOWN),
    ],
)
def test_classify(name: str, header: bytes, kind: FileKind) -> None:
    assert classify(name, header) is kind


def test_text_that_starts_with_mz_is_no_program() -> None:
    assert not looks_executable(b"MZ is short for Mainz.\n" + b" " * 100)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (b"\xff\xd8\xff\xdb", ImageType.JPEG),
        (b"\x89PNG\r\n\x1a\n\x00", ImageType.PNG),
        (b"RIFF\x10\x00\x00\x00WEBPVP8 ", ImageType.WEBP),
        (b"GIF89a", None),
        (b"", None),
    ],
)
def test_image_type(header: bytes, expected: ImageType | None) -> None:
    assert image_type(header) == expected


# --- play order ------------------------------------------------------------------------------


def names_in_order(paths: list[str], tags: list[dict[str, str]] | None = None) -> list[str]:
    items = [
        OrderItem(rel_path=path, tags=(tags[index] if tags else {}))
        for index, path in enumerate(paths)
    ]
    result = order_audio_files(items)
    return [paths[index] for index in result.order]


def test_numbers_are_compared_as_numbers() -> None:
    paths = [f"Teil {number} von 12.mp3" for number in (10, 1, 12, 2, 11, 3, 4, 5, 6, 7, 8, 9)]
    assert names_in_order(paths) == [f"Teil {number} von 12.mp3" for number in range(1, 13)]


def test_cd_folders_come_in_disc_order() -> None:
    paths = ["CD2/01.mp3", "CD10/01.mp3", "CD1/02.mp3", "CD1/01.mp3", "CD2/02.mp3"]
    assert names_in_order(paths) == [
        "CD1/01.mp3",
        "CD1/02.mp3",
        "CD2/01.mp3",
        "CD2/02.mp3",
        "CD10/01.mp3",
    ]


def test_disc_in_the_file_name() -> None:
    paths = ["Buch CD2 - Track 01.mp3", "Buch CD1 - Track 02.mp3", "Buch CD1 - Track 01.mp3"]
    assert names_in_order(paths) == [
        "Buch CD1 - Track 01.mp3",
        "Buch CD1 - Track 02.mp3",
        "Buch CD2 - Track 01.mp3",
    ]


def test_digits_in_the_title_do_not_count() -> None:
    paths = [
        "Harry Potter 1 - Teil 02.mp3",
        "Harry Potter 1 - Teil 10.mp3",
        "Harry Potter 1 - Teil 01.mp3",
    ]
    paths += [f"Harry Potter 1 - Teil {number:02d}.mp3" for number in range(3, 10)]
    result = names_in_order(paths)
    assert result == [f"Harry Potter 1 - Teil {number:02d}.mp3" for number in range(1, 11)]


def test_trailing_number_like_the_real_library() -> None:
    paths = [f"Stadt des Verderbens - {number:03d}.m4a" for number in (3, 1, 129, 2)]
    paths += [f"Stadt des Verderbens - {number:03d}.m4a" for number in range(4, 129)]
    result = order_audio_files([OrderItem(rel_path=path) for path in paths])
    assert result.source is OrderSource.FILE_NAMES
    assert result.problems == []
    assert [paths[index] for index in result.order][:3] == [
        "Stadt des Verderbens - 001.m4a",
        "Stadt des Verderbens - 002.m4a",
        "Stadt des Verderbens - 003.m4a",
    ]


def test_disc_and_track_in_front() -> None:
    assert names_in_order(["2-01 Titel.mp3", "1-02 Titel.mp3", "1-01 Titel.mp3"]) == [
        "1-01 Titel.mp3",
        "1-02 Titel.mp3",
        "2-01 Titel.mp3",
    ]


def test_tags_are_the_fallback_when_names_have_no_numbers() -> None:
    paths = ["Prolog.mp3", "Der Anfang.mp3", "Epilog.mp3"]
    tags = [{"track": "1/3"}, {"track": "2/3"}, {"track": "3/3"}]
    result = order_audio_files(
        [OrderItem(rel_path=path, tags=tag) for path, tag in zip(paths, tags, strict=True)]
    )
    assert result.source is OrderSource.TAGS
    assert result.order == [0, 1, 2]
    assert result.problems == []


def test_no_numbers_anywhere_is_a_problem() -> None:
    result = order_audio_files(
        [OrderItem(rel_path=name) for name in ["Prolog.mp3", "Mitte.mp3", "Epilog.mp3"]]
    )
    assert result.source is OrderSource.NATURAL
    assert [problem.code for problem in result.problems] == [ProblemCode.ORDER_UNCLEAR]


def test_tags_that_contradict_the_names_are_a_problem() -> None:
    paths = ["01.mp3", "02.mp3", "03.mp3"]
    tags = [{"track": "3"}, {"track": "1"}, {"track": "2"}]
    result = order_audio_files(
        [OrderItem(rel_path=path, tags=tag) for path, tag in zip(paths, tags, strict=True)]
    )
    assert result.source is OrderSource.FILE_NAMES
    assert result.order == [0, 1, 2]
    assert [problem.code for problem in result.problems] == [ProblemCode.ORDER_CONFLICT]


def test_tags_that_restart_per_disc_agree_with_cd_folders() -> None:
    paths = ["CD1/01.mp3", "CD1/02.mp3", "CD2/01.mp3"]
    tags = [{"track": "1", "disc": "1"}, {"track": "2", "disc": "1"}, {"track": "1", "disc": "2"}]
    result = order_audio_files(
        [OrderItem(rel_path=path, tags=tag) for path, tag in zip(paths, tags, strict=True)]
    )
    assert result.problems == []
    assert result.disc == [1, 1, 2]


@pytest.mark.parametrize(
    ("paths", "detail"),
    [
        (["Teil 1 von 4.mp3", "Teil 2 von 4.mp3", "Teil 4 von 4.mp3"], "3"),
        (["Teil 1 von 4.mp3", "Teil 2 von 4.mp3", "Teil 3 von 4.mp3"], "4"),
        (["03.mp3", "04.mp3"], "1, 2"),
        (["CD1/01.mp3", "CD1/03.mp3", "CD2/01.mp3", "CD2/02.mp3"], "disc 1: 2"),
    ],
)
def test_gaps_are_missing_parts(paths: list[str], detail: str) -> None:
    result = order_audio_files([OrderItem(rel_path=path) for path in paths])
    assert [(problem.code, problem.detail) for problem in result.problems] == [
        (ProblemCode.MISSING_PARTS, detail)
    ]


def test_numbering_straight_through_the_discs_has_no_gap() -> None:
    paths = ["CD1/01.mp3", "CD1/02.mp3", "CD2/03.mp3", "CD2/04.mp3"]
    result = order_audio_files([OrderItem(rel_path=path) for path in paths])
    assert result.problems == []
    assert result.order == [0, 1, 2, 3]


def test_numbering_may_start_at_zero() -> None:
    result = order_audio_files([OrderItem(rel_path=f"{n:02d}.mp3") for n in range(3)])
    assert result.problems == []


@pytest.mark.parametrize("folder", ["Teil", "teil ", "Part-", "Disk "])
def test_folders_named_part_are_discs_like_cd_folders(folder: str) -> None:
    """A long book in two halves ("Teil 1", "Teil 2") is one book, not several."""
    paths = [f"{folder}1/01.mp3", f"{folder}1/02.mp3", f"{folder}2/01.mp3", f"{folder}2/02.mp3"]
    result = order_audio_files([OrderItem(rel_path=path) for path in reversed(paths)])
    assert result.problems == []
    assert [result.disc[index] for index in result.order] == [1, 1, 2, 2]


def test_sub_folders_that_are_no_discs_are_a_problem() -> None:
    paths = ["Band 1/01.mp3", "Band 1/02.mp3", "Band 2/01.mp3"]
    result = order_audio_files([OrderItem(rel_path=path) for path in paths])
    assert [problem.code for problem in result.problems] == [ProblemCode.NESTED_FOLDERS]
    # The order still follows the folders, so a user who confirms gets it right.
    assert result.order == [0, 1, 2]


def test_single_file() -> None:
    result = order_audio_files([OrderItem(rel_path="Buch.m4b")])
    assert result.source is OrderSource.SINGLE
    assert result.order == [0]
