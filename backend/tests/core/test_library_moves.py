"""Moving book folders inside the library: dry run and rename (UP-25)."""

import errno
import os
import stat
from pathlib import Path

import pytest

from audioarr.core.library import moves
from audioarr.core.library.moves import (
    MoveCode,
    MoveError,
    MoveWarning,
    execute_move,
    plan_moves,
)


def book(root: Path, rel_path: str, *files: str) -> Path:
    folder = root / rel_path
    folder.mkdir(parents=True)
    for name in files or ("01.mp3",):
        (folder / name).write_bytes(b"audio")
    return folder


def codes(step: moves.MoveStep) -> list[str]:
    return [note.code.value for note in step.problems]


# --- dry run -------------------------------------------------------------------------------


def test_plan_lists_the_folders_to_create(tmp_path: Path) -> None:
    book(tmp_path, "Unsortiert/Der Hobbit", "01.mp3", "02.mp3")

    [step] = plan_moves(tmp_path, [(1, "Unsortiert/Der Hobbit", "J. R. R. Tolkien/Der Hobbit")])

    assert step.can_move
    assert step.create == ["J. R. R. Tolkien"]
    assert step.files == 2
    assert step.linked_files == 0
    assert not step.warnings
    # Nothing changed.
    assert not (tmp_path / "J. R. R. Tolkien").exists()


def test_plan_warns_about_hardlinks_and_keeps_them_allowed(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "01.mp3").write_bytes(b"audio")
    root = tmp_path / "books"
    folder = book(root, "Tolkien/Hobbit", "cover.jpg")
    os.link(downloads / "01.mp3", folder / "01.mp3")

    [step] = plan_moves(root, [(1, "Tolkien/Hobbit", "J. R. R. Tolkien/Der Hobbit")])

    assert step.can_move
    assert step.linked_files == 1
    assert [note.code for note in step.warnings] == [MoveWarning.LINKED_FILES]


def test_plan_refuses_an_existing_target(tmp_path: Path) -> None:
    book(tmp_path, "Tolkien/Hobbit")
    book(tmp_path, "Tolkien/Der Hobbit")

    [step] = plan_moves(tmp_path, [(1, "Tolkien/Hobbit", "Tolkien/Der Hobbit")])

    assert codes(step) == ["target_exists"]


def test_plan_refuses_missing_and_linked_sources(tmp_path: Path) -> None:
    real = book(tmp_path, "Tolkien/Hobbit")
    (tmp_path / "Link").symlink_to(real)

    missing, linked = plan_moves(
        tmp_path,
        [(1, "Tolkien/Weg", "Tolkien/Der Weg"), (2, "Link", "Tolkien/Link")],
    )

    assert codes(missing) == ["source_missing"]
    assert codes(linked) == ["unsafe_path"]


def test_plan_refuses_a_target_through_a_link_or_file(tmp_path: Path) -> None:
    book(tmp_path, "Unsortiert/Hobbit")
    elsewhere = tmp_path.parent / f"{tmp_path.name}-elsewhere"
    elsewhere.mkdir()
    (tmp_path / "Tolkien").symlink_to(elsewhere)
    (tmp_path / "Datei").write_text("x")

    via_link, via_file = plan_moves(
        tmp_path,
        [(1, "Unsortiert/Hobbit", "Tolkien/Hobbit"), (2, "Unsortiert/Hobbit", "Datei/Hobbit")],
    )

    assert codes(via_link) == ["unsafe_path"]
    assert codes(via_file) == ["unsafe_path"]


def test_plan_refuses_bad_names_and_targets_inside_the_book(tmp_path: Path) -> None:
    book(tmp_path, "Tolkien/Hobbit")

    dots, inside, same = plan_moves(
        tmp_path,
        [
            (1, "Tolkien/Hobbit", "../Hobbit"),
            (2, "Tolkien/Hobbit", "Tolkien/Hobbit/Hobbit"),
            (3, "Tolkien/Hobbit", "Tolkien/Hobbit"),
        ],
    )

    assert codes(dots) == ["unsafe_path"]
    assert codes(inside) == ["unsafe_path"]
    assert codes(same) == ["not_proposed"]


def test_plan_refuses_two_books_with_the_same_target(tmp_path: Path) -> None:
    book(tmp_path, "A/Hobbit")
    book(tmp_path, "B/Hobbit")

    first, second = plan_moves(
        tmp_path, [(1, "A/Hobbit", "Tolkien/Hobbit"), (2, "B/Hobbit", "tolkien/hobbit")]
    )

    assert first.can_move
    assert codes(second) == ["duplicate_target"]
    assert second.problems[0].detail == "A/Hobbit"


@pytest.mark.skipif(os.geteuid() == 0, reason="root may change every folder")
def test_plan_refuses_folders_audioarr_may_not_change(tmp_path: Path) -> None:
    book(tmp_path, "Tolkien/Hobbit")
    (tmp_path / "Tolkien").chmod(0o555)
    try:
        [step] = plan_moves(tmp_path, [(1, "Tolkien/Hobbit", "Tolkien/Der Hobbit")])
    finally:
        (tmp_path / "Tolkien").chmod(0o755)

    assert codes(step) == ["no_permission"]
    assert "Tolkien" in step.problems[0].detail


# --- moving --------------------------------------------------------------------------------


def test_move_renames_and_keeps_inodes_and_hardlinks(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    seeded = downloads / "01.mp3"
    seeded.write_bytes(b"audio")
    root = tmp_path / "books"
    folder = book(root, "Unsortiert/Der Hobbit", "cover.jpg")
    os.link(seeded, folder / "01.mp3")
    folder_inode = folder.stat().st_ino
    file_inode = (folder / "01.mp3").stat().st_ino

    outcome = execute_move(
        root, "Unsortiert/Der Hobbit", "Tolkien/Mittelerde (de)/1 - Der Hobbit", folder_mode=0o750
    )

    moved = root / "Tolkien/Mittelerde (de)/1 - Der Hobbit"
    assert moved.stat().st_ino == folder_inode
    assert (moved / "01.mp3").stat().st_ino == file_inode == seeded.stat().st_ino
    assert seeded.stat().st_nlink == 2
    assert outcome.created == ["Tolkien", "Tolkien/Mittelerde (de)"]
    assert stat.S_IMODE((root / "Tolkien").stat().st_mode) == 0o750
    # The old author folder was empty afterwards.
    assert outcome.removed == ["Unsortiert"]
    assert not (root / "Unsortiert").exists()


def test_move_keeps_folders_that_still_hold_something(tmp_path: Path) -> None:
    book(tmp_path, "Tolkien/Hobbit")
    book(tmp_path, "Tolkien/Silmarillion")

    outcome = execute_move(tmp_path, "Tolkien/Hobbit", "J. R. R. Tolkien/Hobbit", folder_mode=0o755)

    assert outcome.removed == []
    assert (tmp_path / "Tolkien/Silmarillion").is_dir()


def test_move_within_the_same_folder_keeps_the_parent(tmp_path: Path) -> None:
    book(tmp_path, "Tolkien/Hobbit")

    outcome = execute_move(tmp_path, "Tolkien/Hobbit", "Tolkien/Der Hobbit", folder_mode=0o755)

    assert outcome == moves.MoveOutcome(created=[], removed=[])
    assert (tmp_path / "Tolkien/Der Hobbit/01.mp3").is_file()


def test_move_never_replaces_a_target(tmp_path: Path) -> None:
    book(tmp_path, "A/Hobbit")
    book(tmp_path, "Tolkien/Hobbit", "other.mp3")

    with pytest.raises(MoveError) as caught:
        execute_move(tmp_path, "A/Hobbit", "Tolkien/Hobbit", folder_mode=0o755)

    assert caught.value.code is MoveCode.TARGET_EXISTS
    assert (tmp_path / "A/Hobbit/01.mp3").is_file()
    assert [entry.name for entry in (tmp_path / "Tolkien/Hobbit").iterdir()] == ["other.mp3"]


def test_failed_move_removes_the_folders_it_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book(tmp_path, "A/Hobbit")

    def broken(*_args: object) -> None:
        raise OSError(errno.EIO, "Input/output error", "Hobbit")

    monkeypatch.setattr(moves, "_rename_noreplace", broken)
    with pytest.raises(MoveError) as caught:
        execute_move(tmp_path, "A/Hobbit", "Neu/Reihe/Hobbit", folder_mode=0o755)

    assert caught.value.code is MoveCode.IO_ERROR
    assert not (tmp_path / "Neu").exists()
    assert (tmp_path / "A/Hobbit/01.mp3").is_file()


def test_move_of_a_missing_book_changes_nothing(tmp_path: Path) -> None:
    with pytest.raises(MoveError) as caught:
        execute_move(tmp_path, "A/Weg", "Neu/Reihe/Weg", folder_mode=0o755)

    assert caught.value.code is MoveCode.SOURCE_MISSING
    assert not (tmp_path / "Neu").exists()


def test_move_without_noreplace_checks_right_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(moves, "_renameat2", None)
    book(tmp_path, "A/Hobbit")
    book(tmp_path, "B/Hobbit")

    execute_move(tmp_path, "A/Hobbit", "Tolkien/Hobbit", folder_mode=0o755)
    with pytest.raises(MoveError) as caught:
        execute_move(tmp_path, "B/Hobbit", "Tolkien/Hobbit", folder_mode=0o755)

    assert caught.value.code is MoveCode.TARGET_EXISTS
    assert (tmp_path / "Tolkien/Hobbit").is_dir()
    assert (tmp_path / "B/Hobbit").is_dir()


def test_move_does_not_follow_links_on_the_target_path(tmp_path: Path) -> None:
    root = tmp_path / "books"
    book(root, "A/Hobbit")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "Tolkien").symlink_to(elsewhere)

    with pytest.raises(MoveError) as caught:
        execute_move(root, "A/Hobbit", "Tolkien/Hobbit", folder_mode=0o755)

    assert caught.value.code is MoveCode.UNSAFE_PATH
    assert list(elsewhere.iterdir()) == []
    assert (root / "A/Hobbit").is_dir()


def test_move_refuses_a_linked_book_folder(tmp_path: Path) -> None:
    real = book(tmp_path, "A/Hobbit")
    (tmp_path / "A/Link").symlink_to(real)

    with pytest.raises(MoveError) as caught:
        execute_move(tmp_path, "A/Link", "Tolkien/Link", folder_mode=0o755)

    assert caught.value.code is MoveCode.UNSAFE_PATH
    assert not (tmp_path / "Tolkien").exists()
