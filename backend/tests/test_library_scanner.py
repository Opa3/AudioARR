import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from audioarr.core.library.scanner import (
    FolderInfo,
    LibraryScanError,
    ScanIssueCode,
    ScannedBook,
    SeriesEntry,
    parse_folder_names,
    parse_language,
    parse_metadata,
    parse_series_text,
    scan_library,
)
from audioarr.core.types import Language

RAD = "Robert Jordan/Das Rad der Zeit/14 - Stadt des Verderbens"
PERCY = "Rick Riordan/Percy Jackson (DE)/01 - Diebe im Olymp"

# metadata.json as Audiobookshelf writes it next to the audio files.
RAD_METADATA = {
    "tags": [],
    "chapters": [
        {"id": 0, "start": 0, "end": 930.2, "title": "Kapitel 1"},
        {"id": 1, "start": 930.2, "end": 1850.9, "title": "Kapitel 2"},
    ],
    "title": "Stadt des Verderbens",
    "subtitle": None,
    "authors": ["Robert Jordan", "Brandon Sanderson"],
    "narrators": ["Helmut Krauss"],
    "series": ["Das Rad der Zeit #14"],
    "genres": ["Fantasy"],
    "publishedYear": "2016",
    "publishedDate": None,
    "publisher": "Ein Verlag",
    "description": "Der vierzehnte Band.",
    "isbn": None,
    "asin": "B000000000",
    "language": "German",
    "explicit": False,
    "abridged": False,
}


def add_book(
    root: Path,
    rel_path: str,
    *,
    audio: list[str] | None = None,
    metadata: Any = None,
    cover: str | None = "cover.jpg",
) -> Path:
    folder = root / rel_path
    folder.mkdir(parents=True)
    for name in audio if audio is not None else ["01.mp3", "02.mp3"]:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"\x00" * 10)
    if metadata is not None:
        text = metadata if isinstance(metadata, str) else json.dumps(metadata, ensure_ascii=False)
        (folder / "metadata.json").write_text(text, encoding="utf-8")
    if cover:
        (folder / cover).write_bytes(b"\xff\xd8\xff")
    return folder


@pytest.fixture
def library(tmp_path: Path) -> Path:
    root = tmp_path / "books"
    root.mkdir()
    add_book(
        root,
        RAD,
        audio=[f"Stadt des Verderbens - {number:03d}.m4a" for number in range(1, 130)],
        metadata=RAD_METADATA,
    )
    add_book(root, PERCY, cover=None)
    add_book(root, "Walter Moers/Die Stadt der Träumenden Bücher", audio=["buch.m4b"])
    return root


def by_path(books: list[ScannedBook]) -> dict[str, ScannedBook]:
    return {book.rel_path: book for book in books}


# --- a typical library layout -------------------------------------------------------


def test_book_in_series_with_129_parts_metadata_and_cover(library: Path) -> None:
    result = scan_library(library)

    book = by_path(result.books)[RAD]
    assert book.audio_file_count == 129
    assert book.audio_formats == ["m4a"]
    assert book.audio_bytes == 1290
    assert book.cover_file == "cover.jpg"
    assert book.folder == FolderInfo(
        author="Robert Jordan",
        series="Das Rad der Zeit",
        series_folder="Das Rad der Zeit",
        sequence="14",
        title="Stadt des Verderbens",
    )
    assert book.metadata is not None
    assert book.metadata.series == [SeriesEntry(name="Das Rad der Zeit", sequence="14")]
    assert book.metadata.narrators == ["Helmut Krauss"]
    assert book.metadata.asin == "B000000000"
    assert book.metadata.published_year == "2016"
    assert book.metadata.abridged is False
    assert book.metadata.chapter_count == 2
    # Combined view: metadata.json wins over the folder names.
    assert book.title == "Stadt des Verderbens"
    assert book.authors == ["Robert Jordan", "Brandon Sanderson"]
    assert book.series == [SeriesEntry(name="Das Rad der Zeit", sequence="14")]
    assert book.language is Language.DE
    assert result.issues == []


def test_series_folder_with_language_suffix_and_no_metadata(library: Path) -> None:
    book = by_path(scan_library(library).books)[PERCY]

    assert book.metadata is None
    assert book.cover_file is None
    assert book.folder.series == "Percy Jackson"
    assert book.folder.series_folder == "Percy Jackson (DE)"
    assert book.folder.language is Language.DE
    assert book.folder.sequence == "1"
    # Without metadata.json everything comes from the folder names.
    assert book.title == "Diebe im Olymp"
    assert book.authors == ["Rick Riordan"]
    assert book.series == [SeriesEntry(name="Percy Jackson", sequence="1")]
    assert book.language is Language.DE


def test_standalone_book_has_no_series(library: Path) -> None:
    book = by_path(scan_library(library).books)["Walter Moers/Die Stadt der Träumenden Bücher"]

    assert book.folder == FolderInfo(author="Walter Moers", title="Die Stadt der Träumenden Bücher")
    assert book.series == []
    assert book.audio_formats == ["m4b"]


def test_books_come_in_natural_order(tmp_path: Path) -> None:
    for folder in ["10 - Zehn", "2 - Zwei", "1 - Eins"]:
        add_book(tmp_path, f"Autor/Serie/{folder}")

    books = scan_library(tmp_path).books

    assert [book.folder.sequence for book in books] == ["1", "2", "10"]


# --- never writes -------------------------------------------------------------------------

_WRITING_EVENTS = frozenset(
    {
        "os.chmod",
        "os.chown",
        "os.link",
        "os.mkdir",
        "os.remove",
        "os.removexattr",
        "os.rename",
        "os.rmdir",
        "os.setxattr",
        "os.symlink",
        "os.truncate",
        "os.utime",
        "shutil.copyfile",
        "shutil.copymode",
        "shutil.copystat",
        "shutil.copytree",
        "shutil.move",
        "shutil.rmtree",
    }
)
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

_watched_root: str | None = None
_violations: list[str] = []


def _audit(event: str, args: tuple[Any, ...]) -> None:
    root = _watched_root
    if root is None:
        return
    paths = [os.fsdecode(arg) for arg in args if isinstance(arg, str | bytes | os.PathLike)]
    if not any(path.startswith(root) for path in paths):
        return
    if event == "open":
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        if flags & _WRITE_FLAGS:
            _violations.append(f"open for writing: {paths[0]}")
    elif event in _WRITING_EVENTS:
        _violations.append(f"{event}: {paths[0]}")


# Audit hooks cannot be removed again, so this one stays installed and only looks while a test
# has set ``_watched_root``.
sys.addaudithook(_audit)


@contextmanager
def no_writes_below(root: Path) -> Iterator[None]:
    """Fail if anything below ``root`` is opened for writing, created, renamed or removed."""
    global _watched_root
    _violations.clear()
    _watched_root = str(root)
    try:
        yield
    finally:
        _watched_root = None
    assert _violations == []


def snapshot(root: Path) -> dict[str, tuple[int, int, int]]:
    """Every entry below ``root`` with its mode, size and modification time."""
    entries = {}
    for path in [root, *root.rglob("*")]:
        info = path.lstat()
        entries[str(path.relative_to(root))] = (info.st_mode, info.st_size, info.st_mtime_ns)
    return entries


def test_the_write_detector_notices_writes(tmp_path: Path) -> None:
    with pytest.raises(AssertionError), no_writes_below(tmp_path):
        (tmp_path / "new.txt").write_text("x")

    with pytest.raises(AssertionError), no_writes_below(tmp_path):
        (tmp_path / "new.txt").rename(tmp_path / "renamed.txt")

    with pytest.raises(AssertionError), no_writes_below(tmp_path):
        (tmp_path / "folder").mkdir()


def test_scan_never_writes(library: Path) -> None:
    add_book(library, "Autor/Kaputt", metadata="{not json")
    add_book(library, "Autor/Mit CDs", audio=["CD1/01.mp3", "CD2/01.mp3"])
    (library / "lose.mp3").write_bytes(b"\x00")
    before = snapshot(library)

    with no_writes_below(library):
        result = scan_library(library)

    assert len(result.books) == 5
    assert snapshot(library) == before


def test_scan_works_on_a_read_only_library(library: Path) -> None:
    paths = [library, *library.rglob("*")]
    for path in paths:
        path.chmod(0o555 if path.is_dir() else 0o444)
    try:
        before = snapshot(library)
        result = scan_library(library)
        assert snapshot(library) == before
    finally:
        for path in paths:
            path.chmod(0o755 if path.is_dir() else 0o644)

    assert len(result.books) == 3
    assert result.issues == []


# --- which folders are books ---------------------------------------------------------------


def test_disc_folders_belong_to_the_book_above(tmp_path: Path) -> None:
    add_book(
        tmp_path,
        "Autor/Serie/3 - Titel",
        audio=["CD1/01.mp3", "CD1/02.mp3", "CD2/01.mp3", "Disc 3/01.flac"],
    )

    books = scan_library(tmp_path).books

    assert [book.rel_path for book in books] == ["Autor/Serie/3 - Titel"]
    assert books[0].audio_file_count == 4
    assert books[0].audio_formats == ["flac", "mp3"]
    assert books[0].cover_file == "cover.jpg"


def test_sub_folders_of_a_book_are_not_books(tmp_path: Path) -> None:
    add_book(tmp_path, "Autor/Titel", audio=["01.mp3", "Bonus/interview.mp3"])

    books = scan_library(tmp_path).books

    assert [book.rel_path for book in books] == ["Autor/Titel"]
    assert books[0].audio_file_count == 2


def test_book_without_author_folder(tmp_path: Path) -> None:
    add_book(tmp_path, "Nur ein Titel")

    book = scan_library(tmp_path).books[0]

    assert book.folder == FolderInfo(title="Nur ein Titel")
    assert book.authors == []


def test_folders_without_audio_are_not_books(tmp_path: Path) -> None:
    add_book(tmp_path, "Autor/Nur Cover", audio=[])
    (tmp_path / "Autor" / "Leer").mkdir()

    result = scan_library(tmp_path)

    assert result.books == []
    assert result.issues == []


def test_hidden_and_ignored_folders_are_skipped(tmp_path: Path) -> None:
    add_book(tmp_path, ".trash/Autor/Titel")
    add_book(tmp_path, "Autor/.versteckt")
    ignored = add_book(tmp_path, "Autor/Ignoriert")
    (ignored / ".ignore").write_bytes(b"")
    add_book(tmp_path, "Autor/Sichtbar")

    books = scan_library(tmp_path).books

    assert [book.rel_path for book in books] == ["Autor/Sichtbar"]


def test_linked_folders_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    add_book(outside, "Fremd/Titel")
    root = tmp_path / "books"
    add_book(root, "Autor/Titel")
    (root / "Link").symlink_to(outside, target_is_directory=True)
    (root / "Autor" / "Schleife").symlink_to(root, target_is_directory=True)

    books = scan_library(root).books

    assert [book.rel_path for book in books] == ["Autor/Titel"]


def test_cover_selection(tmp_path: Path) -> None:
    folder = add_book(tmp_path, "Autor/Titel", cover="back.png")
    assert scan_library(tmp_path).books[0].cover_file == "back.png"

    (folder / "Cover.JPG").write_bytes(b"\xff\xd8\xff")
    assert scan_library(tmp_path).books[0].cover_file == "Cover.JPG"


# --- problems are reported, not fatal -------------------------------------------------------


def test_audio_file_directly_in_the_library_is_reported(tmp_path: Path) -> None:
    (tmp_path / "lose datei.mp3").write_bytes(b"\x00")
    add_book(tmp_path, "Autor/Titel")

    result = scan_library(tmp_path)

    assert [book.rel_path for book in result.books] == ["Autor/Titel"]
    assert [(issue.code, issue.rel_path) for issue in result.issues] == [
        (ScanIssueCode.LOOSE_AUDIO_FILE, "lose datei.mp3")
    ]


def test_book_below_the_expected_depth_is_reported(tmp_path: Path) -> None:
    add_book(tmp_path, "Regal/Autor/Serie/2 - Titel")

    result = scan_library(tmp_path)

    book = result.books[0]
    # Like Audiobookshelf: the last three folders count.
    assert (book.folder.author, book.folder.series, book.folder.sequence) == ("Autor", "Serie", "2")
    assert [(issue.code, issue.rel_path) for issue in result.issues] == [
        (ScanIssueCode.UNEXPECTED_DEPTH, "Regal/Autor/Serie/2 - Titel")
    ]


@pytest.mark.parametrize(
    ("content", "detail"),
    [
        ("{not json", "not valid JSON"),
        ('["a", "list"]', "not a JSON object"),
        ("", "not valid JSON"),
    ],
)
def test_broken_metadata_file_is_reported_and_the_book_kept(
    tmp_path: Path, content: str, detail: str
) -> None:
    add_book(tmp_path, "Autor/Serie/5 - Titel", metadata=content)

    result = scan_library(tmp_path)

    book = result.books[0]
    assert book.metadata is None
    assert book.title == "Titel"
    assert [(issue.code, issue.rel_path, issue.detail) for issue in result.issues] == [
        (ScanIssueCode.METADATA_UNREADABLE, "Autor/Serie/5 - Titel/metadata.json", detail)
    ]


def test_metadata_file_with_byte_order_mark(tmp_path: Path) -> None:
    folder = add_book(tmp_path, "Autor/Titel")
    (folder / "metadata.json").write_bytes(b"\xef\xbb\xbf" + b'{"title": "Mit BOM"}')

    result = scan_library(tmp_path)

    assert result.books[0].title == "Mit BOM"
    assert result.issues == []


def test_missing_library_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(LibraryScanError):
        scan_library(tmp_path / "gibt es nicht")

    file = tmp_path / "datei"
    file.write_bytes(b"")
    with pytest.raises(LibraryScanError):
        scan_library(file)


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root can read every folder"
)
def test_unreadable_folder_is_reported(tmp_path: Path) -> None:
    add_book(tmp_path, "Autor/Titel")
    locked = add_book(tmp_path, "Gesperrt/Titel").parent
    locked.chmod(0o000)
    try:
        result = scan_library(tmp_path)
    finally:
        locked.chmod(0o755)

    assert [book.rel_path for book in result.books] == ["Autor/Titel"]
    assert [(issue.code, issue.rel_path) for issue in result.issues] == [
        (ScanIssueCode.DIRECTORY_UNREADABLE, "Gesperrt")
    ]


# --- folder names ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("folder", "sequence", "title"),
    [
        ("14 - Stadt des Verderbens", "14", "Stadt des Verderbens"),
        ("01 - Diebe im Olymp", "1", "Diebe im Olymp"),
        ("007 - Titel", "7", "Titel"),
        ("0 - Prolog", "0", "Prolog"),
        ("3. Der dritte Band", "3", "Der dritte Band"),
        ("1.5 - Zwischenband", "1.5", "Zwischenband"),
        ("02,5 - Zwischenband", "2.5", "Zwischenband"),
        ("Band 4 - Titel", "4", "Titel"),
        ("Vol. 2 - Title", "2", "Title"),
        ("Book 12 - Title", "12", "Title"),
        (f"7 {chr(0x2013)} Halbgeviertstrich", "7", "Halbgeviertstrich"),
        ("9: Doppelpunkt", "9", "Doppelpunkt"),
        # Not a position in the series:
        ("Stadt des Verderbens", None, "Stadt des Verderbens"),
        ("1984 - Ein Jahr", None, "1984 - Ein Jahr"),
        ("11.22.63", None, "11.22.63"),
        ("2001 Odyssee im Weltraum", None, "2001 Odyssee im Weltraum"),
        ("3 Fragezeichen", None, "3 Fragezeichen"),
        ("12-Uhr-Mittags", None, "12-Uhr-Mittags"),
    ],
)
def test_sequence_in_title_folder(folder: str, sequence: str | None, title: str) -> None:
    info = parse_folder_names(("Autor", "Serie", folder))

    assert (info.sequence, info.title) == (sequence, title)


def test_leading_number_is_no_sequence_without_series_folder() -> None:
    info = parse_folder_names(("Autor", "14 - Titel"))

    assert (info.series, info.sequence, info.title) == (None, None, "14 - Titel")


@pytest.mark.parametrize(
    ("folder", "series", "language"),
    [
        ("Percy Jackson (DE)", "Percy Jackson", Language.DE),
        ("Percy Jackson (EN)", "Percy Jackson", Language.EN),
        ("Percy Jackson (de)", "Percy Jackson", Language.DE),
        ("Percy Jackson(EN)", "Percy Jackson", Language.EN),
        ("Das Rad der Zeit", "Das Rad der Zeit", None),
        ("Serie (FR)", "Serie (FR)", None),
        ("Serie (Deluxe)", "Serie (Deluxe)", None),
        ("(DE)", "(DE)", None),
    ],
)
def test_language_suffix_of_series_folder(
    folder: str, series: str, language: Language | None
) -> None:
    info = parse_folder_names(("Autor", folder, "1 - Titel"))

    assert (info.series, info.language, info.series_folder) == (series, language, folder)


@pytest.mark.parametrize(
    "folder",
    [
        "The Lanterns of Tide and Ash A Harbor Cycle Novel.MP",
        "The Lanterns of Tide and Ash A Harbor Cycle Novel.mp3",
        "Serie.M4B (EN)",
        "Serie.zip",
    ],
)
def test_a_series_folder_named_like_a_file_is_no_series(folder: str) -> None:
    info = parse_folder_names(("Nora K. Vale", folder, "03 - Nora K. Vale"))

    assert (info.author, info.series, info.series_folder, info.sequence) == (
        "Nora K. Vale",
        None,
        None,
        None,
    )
    assert info.title == "03 - Nora K. Vale"


@pytest.mark.parametrize("folder", ["Dr. Mp", "Serie MP3", "Vol.1", "Das Rad der Zeit (DE)"])
def test_other_series_folders_stay_series(folder: str) -> None:
    assert parse_folder_names(("Autor", folder, "1 - Titel")).series is not None


def test_narrator_in_curly_braces() -> None:
    info = parse_folder_names(("Autor", "Serie", "2 - Titel {Rufus Beck}"))

    assert (info.sequence, info.title, info.narrator) == ("2", "Titel", "Rufus Beck")


# --- metadata.json ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Das Rad der Zeit #14", SeriesEntry(name="Das Rad der Zeit", sequence="14")),
        ("Serie #1.5", SeriesEntry(name="Serie", sequence="1.5")),
        ("Serie #1-3", SeriesEntry(name="Serie", sequence="1-3")),
        ("Ohne Nummer", SeriesEntry(name="Ohne Nummer")),
        # Same rule as Audiobookshelf: no whitespace and no second "#" in the sequence.
        ("Serie #1 a", SeriesEntry(name="Serie #1 a")),
        ("Serie #1#a", SeriesEntry(name="Serie #1#a")),
        ("Serie#3", SeriesEntry(name="Serie#3")),
        ("  ", None),
    ],
)
def test_series_text(text: str, expected: SeriesEntry | None) -> None:
    assert parse_series_text(text) == expected


def test_metadata_of_old_audiobookshelf_versions_is_nested() -> None:
    metadata = parse_metadata(
        {
            "tags": [],
            "chapters": [{}, {}, {}],
            "metadata": {
                "title": "Alt",
                "authors": ["Autor"],
                "series": ["Serie #2"],
                "language": "de",
            },
        }
    )

    assert metadata.title == "Alt"
    assert metadata.authors == ["Autor"]
    assert metadata.series == [SeriesEntry(name="Serie", sequence="2")]
    assert metadata.chapter_count == 3


def test_metadata_tolerates_odd_values() -> None:
    metadata = parse_metadata(
        {
            "title": "  Titel  ",
            "subtitle": "",
            "authors": ["A", "A", " ", 5, {"name": "B"}, None],
            "narrators": "kein Array",
            "series": ["Serie #1", "Serie #1", {"name": "Objekt", "sequence": 2}, 7, ""],
            "publishedYear": 2016,
            "explicit": "ja",
            "abridged": True,
            "chapters": None,
        }
    )

    assert metadata.title == "Titel"
    assert metadata.subtitle is None
    assert metadata.authors == ["A", "5", "B"]
    assert metadata.narrators == []
    assert metadata.series == [
        SeriesEntry(name="Serie", sequence="1"),
        SeriesEntry(name="Objekt", sequence="2"),
    ]
    assert metadata.published_year == "2016"
    assert metadata.explicit is None
    assert metadata.abridged is True
    assert metadata.chapter_count == 0


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("German", Language.DE),
        ("Deutsch", Language.DE),
        ("de", Language.DE),
        ("de-DE", Language.DE),
        ("ger", Language.DE),
        ("English", Language.EN),
        ("en_US", Language.EN),
        (" ENGLISH ", Language.EN),
        ("Französisch", None),
        ("", None),
        (None, None),
    ],
)
def test_language_text(text: str | None, language: Language | None) -> None:
    assert parse_language(text) is language


def test_language_from_metadata_wins_over_folder_suffix(tmp_path: Path) -> None:
    add_book(tmp_path, "Autor/Serie (DE)/1 - Titel", metadata={"language": "English"})
    add_book(tmp_path, "Autor/Serie (DE)/2 - Titel", metadata={"language": "Klingonisch"})

    first, second = scan_library(tmp_path).books

    assert first.language is Language.EN
    assert second.language is Language.DE
