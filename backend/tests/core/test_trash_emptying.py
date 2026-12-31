"""The two trash folders of the library empty themselves (``core.library.emptying``)."""

import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from audioarr.core.library.emptying import empty_trash

from ..importer.conftest import make_files

RECYCLE = ".audioarr-recycle"
TRASH = ".audioarr-papierkorb"
NOW = datetime.now(UTC)
LATER = NOW + timedelta(days=31)
"""Far enough ahead that everything a test creates has been there for over 30 days."""
AUDIO = b"ID3" + b"\x01" * 10


@pytest.fixture
def root(tmp_path: Path) -> Path:
    library = tmp_path / "books"
    library.mkdir()
    return library


def put(root: Path, folder: str) -> Path:
    """A folder with an audio file that is years old, as a rename into the trash keeps it."""
    make_files(root / folder, {"a.mp3": AUDIO})
    old = (NOW - timedelta(days=900)).timestamp()
    os.utime(root / folder / "a.mp3", (old, old))
    os.utime(root / folder, (old, old))
    return root / folder


def ignore(root: Path, folder: str) -> None:
    (root / folder).mkdir(exist_ok=True)
    (root / folder / ".ignore").touch()


def stamp(age: timedelta) -> str:
    return (NOW - age).strftime("%Y%m%d-%H%M%S") + "-0123456789abcdef"


def test_replaced_books_go_thirty_days_after_they_were_replaced(root: Path) -> None:
    ignore(root, RECYCLE)
    old = put(root, f"{RECYCLE}/{stamp(timedelta(days=31))}/Old Book")
    young = put(root, f"{RECYCLE}/{stamp(timedelta(days=29))}/Young Book")

    result = empty_trash(root, days=30, known={}, now=NOW)

    assert not old.parent.exists()
    assert (young / "a.mp3").is_file()
    assert result.removed == [f"{RECYCLE}/{old.parent.name}"]
    assert (root / RECYCLE / ".ignore").is_file()


def test_originals_of_a_conversion_count_from_when_they_came_in(root: Path) -> None:
    """The holder has no date in its name, and the files in it are old."""
    ignore(root, RECYCLE)
    book = put(root, f"{RECYCLE}/m4b-7/Some Book")

    assert empty_trash(root, days=30, known={}, now=NOW).removed == []
    assert (book / "a.mp3").is_file()

    assert empty_trash(root, days=30, known={}, now=LATER).removed == [f"{RECYCLE}/m4b-7"]
    assert not (root / RECYCLE / "m4b-7").exists()


def test_folders_put_away_go_after_the_days_the_database_knows(root: Path) -> None:
    ignore(root, TRASH)
    old = put(root, f"{TRASH}/Author A/Series/Old Book")
    young = put(root, f"{TRASH}/Author B/Young Book")
    known = {
        f"{TRASH}/Author A/Series/Old Book": NOW - timedelta(days=30, minutes=1),
        f"{TRASH}/Author B/Young Book": NOW - timedelta(days=29),
    }

    result = empty_trash(root, days=30, known=known, now=NOW)

    assert not old.exists()
    assert not (root / TRASH / "Author A").exists()  # empty parent folders go too
    assert (young / "a.mp3").is_file()
    assert result.removed == [f"{TRASH}/Author A/Series/Old Book"]
    assert result.gone == []
    assert (root / TRASH / ".ignore").is_file()


def test_a_folder_emptied_by_hand_is_reported_as_gone(root: Path) -> None:
    ignore(root, TRASH)

    result = empty_trash(root, days=30, known={f"{TRASH}/Author/Book": NOW}, now=NOW)

    assert result.gone == [f"{TRASH}/Author/Book"]
    assert result.removed == []


@pytest.mark.parametrize("mounted", [True, False])
def test_nothing_is_reported_gone_without_the_trash_folder(root: Path, mounted: bool) -> None:
    """A library that is not mounted must not lose what "Zurückholen" knows."""
    library = root if mounted else root / "not-mounted"

    result = empty_trash(library, days=30, known={f"{TRASH}/Author/Book": NOW}, now=LATER)

    assert (result.removed, result.gone, result.failed) == ([], [], [])


def test_an_older_folder_waits_for_a_younger_one_inside_it(root: Path) -> None:
    ignore(root, TRASH)
    put(root, f"{TRASH}/Author")
    inner = put(root, f"{TRASH}/Author/New Book")
    known = {
        f"{TRASH}/Author": NOW - timedelta(days=40),
        f"{TRASH}/Author/New Book": NOW - timedelta(days=2),
    }

    assert empty_trash(root, days=30, known=known, now=NOW).removed == []
    assert (inner / "a.mp3").is_file()

    later = empty_trash(root, days=30, known=known, now=LATER)

    assert later.removed == [f"{TRASH}/Author/New Book", f"{TRASH}/Author"]
    assert not (root / TRASH / "Author").exists()


def test_a_folder_the_database_does_not_know_counts_from_when_it_came_in(root: Path) -> None:
    ignore(root, TRASH)
    orphan = put(root, f"{TRASH}/Author/Forgotten Book")
    known_book = put(root, f"{TRASH}/Author/Known Book")
    known = {f"{TRASH}/Author/Known Book": NOW + timedelta(days=30)}

    assert empty_trash(root, days=30, known={}, now=NOW).removed == []
    assert (orphan / "a.mp3").is_file()

    result = empty_trash(root, days=30, known=known, now=LATER)

    assert result.removed == [f"{TRASH}/Author/Forgotten Book"]
    assert (known_book / "a.mp3").is_file()


def test_zero_days_keeps_everything(root: Path) -> None:
    ignore(root, RECYCLE)
    book = put(root, f"{RECYCLE}/{stamp(timedelta(days=400))}/Book")

    assert empty_trash(root, days=0, known={}, now=LATER).removed == []
    assert book.is_dir()


def test_links_are_never_followed(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    make_files(outside / "Book", {"a.mp3": AUDIO})
    ignore(root, RECYCLE)
    holder = root / RECYCLE / stamp(timedelta(days=40))
    holder.mkdir()
    (holder / "link").symlink_to(outside)
    (root / TRASH).symlink_to(outside)

    empty_trash(root, days=30, known={f"{TRASH}/Book": NOW}, now=LATER)

    assert not holder.exists()
    assert (outside / "Book/a.mp3").is_file()


def test_a_folder_that_cannot_be_deleted_is_reported_and_the_rest_goes(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ignore(root, RECYCLE)
    stuck = put(root, f"{RECYCLE}/{stamp(timedelta(days=41))}/Stuck Book")
    other = put(root, f"{RECYCLE}/{stamp(timedelta(days=40))}/Other Book")
    real: Any = shutil.rmtree

    def refuse(path: str, *args: Any, **kwargs: Any) -> None:
        if path == stuck.parent.name:
            raise PermissionError(13, "Permission denied", path)
        real(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", refuse)

    result = empty_trash(root, days=30, known={}, now=NOW)

    assert stuck.is_dir()
    assert not other.parent.exists()
    assert [path for path, _reason in result.failed] == [f"{RECYCLE}/{stuck.parent.name}"]


def test_a_folder_that_cannot_be_looked_at_is_not_reported_as_gone(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Zurückholen" must not disappear because of a permission error."""
    ignore(root, TRASH)
    book = put(root, f"{TRASH}/Author/Book")
    real: Any = os.stat

    def refuse(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path in ("Author", "Author/Book"):
            raise PermissionError(13, "Permission denied", path)
        return real(path, *args, **kwargs)

    real_open: Any = os.open

    def refuse_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == "Author":
            raise PermissionError(13, "Permission denied", path)
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refuse)
    monkeypatch.setattr(os, "open", refuse_open)

    result = empty_trash(root, days=30, known={f"{TRASH}/Author/Book": NOW}, now=LATER)

    assert result.gone == []
    assert result.removed == []
    monkeypatch.undo()
    assert (book / "a.mp3").is_file()
