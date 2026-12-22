import errno
import hashlib
import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from audioarr.core.importer.analysis import analyze
from audioarr.core.importer.executor import (
    RECYCLE_FOLDER,
    WORK_FOLDER,
    ImportErrorCode,
    ImportFailedError,
    execute_import,
)
from audioarr.core.importer.models import (
    ImportPlan,
    ImportStatus,
    ImportTarget,
    ProblemCode,
    TransferMethod,
)
from audioarr.core.importer.planner import plan_import
from audioarr.core.library.scanner import SeriesEntry, parse_metadata, scan_library
from audioarr.core.settings.schema import LibrarySettings, TransferMode
from audioarr.core.types import Language

from .conftest import JPEG, FakeProbe, MakeTarget, make_files

RAD = "Robert Jordan/Das Rad der Zeit (DE)/14 - Stadt des Verderbens"
# The keys Audiobookshelf writes (Book.getAbsMetadataJson), in its order.
ABS_KEYS = [
    "tags",
    "chapters",
    "title",
    "subtitle",
    "authors",
    "narrators",
    "series",
    "genres",
    "publishedYear",
    "publishedDate",
    "publisher",
    "description",
    "isbn",
    "asin",
    "language",
    "explicit",
    "abridged",
]


@pytest.fixture
def source(downloads: Path) -> Path:
    folder = make_files(
        downloads / "Rad 14",
        {
            "CD1/01.mp3": b"ID3 one" + b"\x01" * 100,
            "CD1/02.mp3": b"ID3 two" + b"\x02" * 100,
            "CD2/01.mp3": b"ID3 three" + b"\x03" * 100,
            "folder.jpg": JPEG,
            "info.nfo": "Release",
        },
    )
    for path in folder.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    return folder


Planner = Callable[..., ImportPlan]


@pytest.fixture
def make_plan(
    source: Path, library: Path, library_settings: LibrarySettings, rad_target: ImportTarget
) -> Planner:
    def build(
        target: ImportTarget | None = None, settings: LibrarySettings | None = None
    ) -> ImportPlan:
        analysis = analyze(source, probe=FakeProbe())
        return plan_import(
            target or rad_target,
            analysis,
            settings or library_settings,
            scan_library(library),
        )

    return build


def snapshot(root: Path) -> dict[str, tuple[int, int, int, bytes]]:
    """Mode, size, mtime and content of everything below ``root``. Ignores the link count."""
    result: dict[str, tuple[int, int, int, bytes]] = {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        content = path.read_bytes() if stat.S_ISREG(info.st_mode) else b""
        result[str(path.relative_to(root))] = (
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
            content,
        )
    return result


def test_import_with_hardlinks(
    make_plan: Planner, source: Path, library: Path, tmp_path: Path
) -> None:
    plan = make_plan()
    assert plan.problems == []

    outcome = execute_import(plan)

    book = library / RAD
    assert outcome.status is ImportStatus.IMPORTED
    assert outcome.rel_path == RAD
    assert outcome.path == book
    assert outcome.created_folders == [
        "Robert Jordan",
        "Robert Jordan/Das Rad der Zeit (DE)",
    ]
    assert sorted(path.name for path in book.iterdir()) == [
        "01 - Stadt des Verderbens.mp3",
        "02 - Stadt des Verderbens.mp3",
        "03 - Stadt des Verderbens.mp3",
        "cover.jpg",
        "metadata.json",
    ]
    # Audio and cover are the files of the download, not copies.
    assert (book / "01 - Stadt des Verderbens.mp3").samefile(source / "CD1/01.mp3")
    assert (book / "03 - Stadt des Verderbens.mp3").samefile(source / "CD2/01.mp3")
    assert (book / "cover.jpg").samefile(source / "folder.jpg")
    assert [(f.name, f.method) for f in outcome.files] == [
        ("01 - Stadt des Verderbens.mp3", TransferMethod.HARDLINK),
        ("02 - Stadt des Verderbens.mp3", TransferMethod.HARDLINK),
        ("03 - Stadt des Verderbens.mp3", TransferMethod.HARDLINK),
        ("cover.jpg", TransferMethod.HARDLINK),
        ("metadata.json", TransferMethod.WRITTEN),
    ]
    # Permissions: new folders and files from the settings, linked files keep theirs.
    for folder in (
        library / "Robert Jordan",
        library / "Robert Jordan/Das Rad der Zeit (DE)",
        book,
    ):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o775
    assert stat.S_IMODE((book / "metadata.json").stat().st_mode) == 0o664
    assert stat.S_IMODE((book / "01 - Stadt des Verderbens.mp3").stat().st_mode) == 0o644
    # The work folder is empty again and hidden from Audiobookshelf.
    assert sorted(path.name for path in (library / WORK_FOLDER).iterdir()) == [".ignore"]
    assert outcome.warnings == []


def test_metadata_json_in_the_format_of_audiobookshelf(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    from datetime import date

    target = make_target(release_date=date(2016, 5, 3), subtitle="Das Rad der Zeit 14")
    execute_import(make_plan(target))

    data = json.loads((library / RAD / "metadata.json").read_text(encoding="utf-8"))
    assert list(data) == ABS_KEYS
    assert data == {
        "tags": [],
        "chapters": [],
        "title": "Stadt des Verderbens",
        "subtitle": "Das Rad der Zeit 14",
        "authors": ["Robert Jordan", "Brandon Sanderson"],
        "narrators": ["Helmut Krauss"],
        "series": ["Das Rad der Zeit #14"],
        "genres": ["Fantasy"],
        "publishedYear": "2016",
        "publishedDate": None,
        "publisher": "Ein Verlag",
        "description": "Der vierzehnte Band.",
        "isbn": None,
        "asin": "B0TEST0014",
        "language": "German",
        "explicit": False,
        "abridged": False,
    }


def test_metadata_json_names_the_series_without_edition_marker(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    """A series "Das Rad der Zeit [German Edition]" would be another one in Audiobookshelf."""
    execute_import(make_plan(make_target(series="Das Rad der Zeit [German Edition]")))

    [written] = list(library.rglob("metadata.json"))
    data = json.loads(written.read_text(encoding="utf-8"))
    assert data["series"] == ["Das Rad der Zeit #14"]


def test_the_library_scan_sees_the_book_as_intended(make_plan: Planner, library: Path) -> None:
    """What Audiobookshelf will show: series without the folder suffix, the right position."""
    execute_import(make_plan())

    (book,) = scan_library(library).books
    assert book.rel_path == RAD
    assert book.title == "Stadt des Verderbens"
    assert book.authors == ["Robert Jordan", "Brandon Sanderson"]
    assert book.series == [SeriesEntry(name="Das Rad der Zeit", sequence="14")]
    assert book.language is Language.DE
    assert book.cover_file == "cover.jpg"
    assert book.audio_file_count == 3
    raw = json.loads((library / RAD / "metadata.json").read_text(encoding="utf-8"))
    assert parse_metadata(raw).narrators == ["Helmut Krauss"]


def test_second_run_changes_nothing(make_plan: Planner, library: Path) -> None:
    execute_import(make_plan())
    before = snapshot(library)

    plan = make_plan()
    assert plan.target_exists
    assert plan.problems == []
    outcome = execute_import(plan)

    assert outcome.status is ImportStatus.ALREADY_PRESENT
    assert outcome.files == []
    assert snapshot(library) == before


def test_the_download_is_never_changed(make_plan: Planner, source: Path) -> None:
    before = snapshot(source)
    execute_import(make_plan())
    assert snapshot(source) == before


def test_copy_where_a_hardlink_is_impossible(
    make_plan: Planner, source: Path, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_links(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(os, "link", no_links)
    before = snapshot(source)

    outcome = execute_import(make_plan())

    copied = library / RAD / "01 - Stadt des Verderbens.mp3"
    assert not copied.samefile(source / "CD1/01.mp3")
    assert copied.read_bytes() == (source / "CD1/01.mp3").read_bytes()
    assert stat.S_IMODE(copied.stat().st_mode) == 0o664
    assert copied.stat().st_mtime_ns == (source / "CD1/01.mp3").stat().st_mtime_ns
    assert {f.method for f in outcome.files} == {TransferMethod.COPY, TransferMethod.WRITTEN}
    assert snapshot(source) == before


def test_copy_mode_from_the_settings(make_plan: Planner, source: Path, library: Path) -> None:
    settings = LibrarySettings(root=str(library), transfer_mode=TransferMode.COPY, file_mode="640")
    outcome = execute_import(make_plan(settings=settings))
    copied = library / RAD / "02 - Stadt des Verderbens.mp3"
    assert not copied.samefile(source / "CD1/02.mp3")
    assert stat.S_IMODE(copied.stat().st_mode) == 0o640
    assert TransferMethod.HARDLINK not in {f.method for f in outcome.files}

    # A second run recognises the copies by their content.
    assert execute_import(make_plan(settings=settings)).status is ImportStatus.ALREADY_PRESENT


def test_copy_needs_free_space(
    make_plan: Planner, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_statvfs = os.statvfs

    class Full:
        f_bavail = 1
        f_frsize = 4096

    monkeypatch.setattr(os, "statvfs", lambda fd: Full())
    settings = LibrarySettings(root=str(library), transfer_mode=TransferMode.COPY)
    with pytest.raises(ImportFailedError) as caught:
        execute_import(make_plan(settings=settings))
    assert caught.value.code is ImportErrorCode.NO_SPACE
    monkeypatch.setattr(os, "statvfs", real_statvfs)
    assert not (library / "Robert Jordan").exists()


def test_cover_from_the_catalog_is_written(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    outcome = execute_import(make_plan(make_target(cover=JPEG)))
    cover = library / RAD / "cover.jpg"
    assert cover.read_bytes() == JPEG
    assert stat.S_IMODE(cover.stat().st_mode) == 0o664
    assert ("cover.jpg", TransferMethod.WRITTEN) in [(f.name, f.method) for f in outcome.files]


def test_existing_author_folder_is_used_and_kept(make_plan: Planner, library: Path) -> None:
    make_files(library, {"Robert Jordan/Der Drache/01.mp3": b"x"})
    (library / "Robert Jordan").chmod(0o750)
    outcome = execute_import(make_plan())
    assert outcome.created_folders == ["Robert Jordan/Das Rad der Zeit (DE)"]
    assert stat.S_IMODE((library / "Robert Jordan").stat().st_mode) == 0o750


def test_blocked_plan_is_refused(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    make_files(library, {"Robert Jordan/Das Rad der Zeit (DE)/14 - Ein anderer Titel/01.mp3": b"x"})
    plan = make_plan()
    assert [p.code for p in plan.problems] == [ProblemCode.DUPLICATE_POSITION]

    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)
    assert caught.value.code is ImportErrorCode.BLOCKED
    assert [p.code for p in caught.value.problems] == [ProblemCode.DUPLICATE_POSITION]
    assert not (library / RAD).exists()

    # After the user confirmed it, the import goes ahead.
    execute_import(plan, accept={ProblemCode.DUPLICATE_POSITION})
    assert (library / RAD).is_dir()


def test_problems_that_cannot_be_accepted(make_plan: Planner, make_target: MakeTarget) -> None:
    plan = make_plan(make_target(authors=[]))
    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan, accept=set(ProblemCode))
    assert caught.value.code is ImportErrorCode.BLOCKED


def test_folder_that_appeared_after_planning_is_not_touched(
    make_plan: Planner, library: Path
) -> None:
    plan = make_plan()
    make_files(library, {f"{RAD}/fremd.mp3": b"someone else"})
    before = snapshot(library)

    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)

    assert caught.value.code is ImportErrorCode.TARGET_EXISTS
    after = snapshot(library)
    after = {key: value for key, value in after.items() if not key.startswith(WORK_FOLDER)}
    assert after == before


def test_folder_appearing_during_the_move(
    make_plan: Planner, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def taken(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOTEMPTY, "Directory not empty")

    monkeypatch.setattr(os, "rename", taken)
    with pytest.raises(ImportFailedError) as caught:
        execute_import(make_plan())
    assert caught.value.code is ImportErrorCode.TARGET_EXISTS
    # Everything this run created is gone again.
    assert sorted(path.name for path in library.iterdir()) == [WORK_FOLDER]
    assert sorted(path.name for path in (library / WORK_FOLDER).iterdir()) == [".ignore"]


def test_link_planted_in_the_library_is_refused(
    make_plan: Planner, library: Path, tmp_path: Path
) -> None:
    plan = make_plan()
    outside = tmp_path / "outside"
    outside.mkdir()
    (library / "Robert Jordan").symlink_to(outside)

    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)

    assert caught.value.code is ImportErrorCode.UNSAFE_PATH
    assert list(outside.iterdir()) == []


def test_linked_work_folder_is_refused(make_plan: Planner, library: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (library / WORK_FOLDER).symlink_to(outside)
    with pytest.raises(ImportFailedError) as caught:
        execute_import(make_plan())
    assert caught.value.code is ImportErrorCode.UNSAFE_PATH
    assert list(outside.iterdir()) == []


def test_changed_download_stops_the_import(make_plan: Planner, source: Path, library: Path) -> None:
    plan = make_plan()
    (source / "CD2/01.mp3").write_bytes(b"different and longer than before" * 10)

    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)

    assert caught.value.code is ImportErrorCode.SOURCE_CHANGED
    assert sorted(path.name for path in library.iterdir()) == [WORK_FOLDER]


def test_leftovers_of_a_crashed_run_are_cleaned_up(make_plan: Planner, library: Path) -> None:
    plan = make_plan()
    # A crash left a half-built book of the same import in the work folder.
    job = "import-" + hashlib.sha256(plan.rel_path.encode()).hexdigest()[:16]
    crashed = library / WORK_FOLDER / job / "14 - Stadt des Verderbens"
    crashed.mkdir(parents=True)
    (crashed / "01 - Stadt des Verderbens.mp3").write_bytes(b"half")

    assert execute_import(plan).status is ImportStatus.IMPORTED
    assert sorted(path.name for path in (library / WORK_FOLDER).iterdir()) == [".ignore"]
    assert (library / RAD / "01 - Stadt des Verderbens.mp3").read_bytes() != b"half"


def test_failure_after_creating_folders_removes_them(
    make_plan: Planner, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_mkdir = os.mkdir

    def mkdir(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        if path == "Das Rad der Zeit (DE)":
            raise OSError(errno.EIO, "Input/output error")
        real_mkdir(path, mode, dir_fd=dir_fd)

    plan = make_plan()
    monkeypatch.setattr(os, "mkdir", mkdir)
    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)
    assert caught.value.code is ImportErrorCode.IO_ERROR
    # The author folder created a moment before is gone again, the work folder is clean.
    assert sorted(path.name for path in library.iterdir()) == [WORK_FOLDER]
    assert sorted(path.name for path in (library / WORK_FOLDER).iterdir()) == [".ignore"]


def test_readable_only_by_owner_is_a_warning(make_plan: Planner, source: Path) -> None:
    (source / "CD1/01.mp3").chmod(0o600)
    outcome = execute_import(make_plan())
    assert [(w.code, w.rel_path) for w in outcome.warnings] == [
        (ProblemCode.SOURCE_PERMISSIONS, "01 - Stadt des Verderbens.mp3")
    ]
    assert stat.S_IMODE((source / "CD1/01.mp3").stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "folders",
    [["Robert Jordan", ".."], ["..", "x"], [".hidden", "Buch"], ["a/b", "Buch"], []],
)
def test_plans_with_unsafe_names_are_refused(make_plan: Planner, folders: list[str]) -> None:
    plan = make_plan().model_copy(update={"folders": folders})
    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)
    assert caught.value.code is ImportErrorCode.UNSAFE_PATH


# --- upgrades: replace a book in the library -----------------------------------------------


def _recycled(library: Path) -> list[str]:
    bin_folder = library / RECYCLE_FOLDER
    return sorted(
        str(path.relative_to(bin_folder))
        for path in bin_folder.rglob("*")
        if path.is_file() and path.name != ".ignore"
    )


def test_upgrade_replaces_the_book_in_the_same_folder(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    make_files(library, {f"{RAD}/alt.mp3": b"old release", f"{RAD}/cover.jpg": JPEG})
    plan = make_plan(make_target(replaces=RAD))
    assert plan.problems == []

    outcome = execute_import(plan)

    assert outcome.status is ImportStatus.IMPORTED
    assert outcome.recycled is not None
    assert outcome.recycled.startswith(f"{RECYCLE_FOLDER}/")
    assert outcome.recycled.endswith("/14 - Stadt des Verderbens")
    assert not (library / RAD / "alt.mp3").exists()
    assert (library / RAD / "metadata.json").is_file()
    # Nothing is deleted: the old release waits in the recycle folder, hidden from ABS.
    assert (library / outcome.recycled / "alt.mp3").read_bytes() == b"old release"
    assert (library / RECYCLE_FOLDER / ".ignore").is_file()
    # A second run finds the new book in place and changes nothing.
    assert execute_import(plan).status is ImportStatus.ALREADY_PRESENT


def test_upgrade_stays_in_the_folder_of_the_book_it_replaces(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    # Audiobookshelf finds its items by path: in the old folder the item keeps its listening
    # progress. Moving a folder that lies elsewhere is the job of the library check.
    old = "Robert Jordan/Stadt des Verderbens (MP3)"
    make_files(library, {f"{old}/01.mp3": b"old"})
    plan = make_plan(make_target(replaces=old))
    assert [p.code for p in plan.problems] == []
    assert plan.rel_path == old

    outcome = execute_import(plan)

    assert outcome.rel_path == old
    assert not (library / old / "01.mp3").exists()
    assert (library / old / "metadata.json").is_file()
    assert not (library / RAD).exists()
    assert outcome.recycled is not None
    assert _recycled(library) == [f"{outcome.recycled.split('/', 1)[1]}/01.mp3"]


def test_upgrade_of_a_single_file_goes_where_the_templates_put_it(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    old = "Robert Jordan/Stadt des Verderbens.mp3"
    make_files(library, {old: b"old"})
    plan = make_plan(make_target(replaces=old))
    assert [p.code for p in plan.problems] == []

    outcome = execute_import(plan)

    assert outcome.rel_path == RAD
    assert not (library / old).exists()
    assert (library / RAD).is_dir()
    assert outcome.recycled is not None
    assert _recycled(library) == [outcome.recycled.split("/", 1)[1]]


def test_upgrade_never_replaces_a_folder_that_holds_other_books(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    make_files(library, {"Robert Jordan/Sammlung/Anderes Buch/01.mp3": b"other"})

    plan = make_plan(make_target(replaces="Robert Jordan/Sammlung"))

    assert ProblemCode.UNSAFE_PATH in [p.code for p in plan.problems]


def test_without_replaces_the_old_folder_is_a_conflict(make_plan: Planner, library: Path) -> None:
    make_files(library, {f"{RAD}/alt.mp3": b"old release"})

    plan = make_plan()

    assert ProblemCode.TARGET_EXISTS in [p.code for p in plan.problems]


def test_failed_move_puts_the_old_book_back(
    make_plan: Planner, make_target: MakeTarget, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_files(library, {f"{RAD}/alt.mp3": b"old release"})
    plan = make_plan(make_target(replaces=RAD))
    real_rename = os.rename
    failed: list[bool] = []

    def rename(src: Any, dst: Any, **kwargs: Any) -> None:
        # The old book goes to the recycle folder, then the new one fails to take its place.
        if src == dst == "14 - Stadt des Verderbens" and _recycled(library) and not failed:
            failed.append(True)
            raise OSError(errno.EIO, "I/O error")
        real_rename(src, dst, **kwargs)

    monkeypatch.setattr(os, "rename", rename)
    with pytest.raises(ImportFailedError) as caught:
        execute_import(plan)

    assert caught.value.code is ImportErrorCode.IO_ERROR
    assert (library / RAD / "alt.mp3").read_bytes() == b"old release"
    assert _recycled(library) == []


def test_replaced_book_already_gone_is_fine(
    make_plan: Planner, make_target: MakeTarget, library: Path
) -> None:
    outcome = execute_import(make_plan(make_target(replaces="Robert Jordan/Weg")))

    assert outcome.status is ImportStatus.IMPORTED
    assert outcome.recycled is None


@pytest.mark.parametrize("replaces", ["../draußen", ".versteckt/Buch", "Robert Jordan/../x"])
def test_unsafe_path_to_replace_is_refused(
    make_plan: Planner, make_target: MakeTarget, replaces: str
) -> None:
    with pytest.raises(ImportFailedError) as caught:
        execute_import(make_plan(make_target(replaces=replaces)))
    assert caught.value.code is ImportErrorCode.UNSAFE_PATH


def test_target_inside_the_book_to_replace_is_a_problem(
    make_plan: Planner, make_target: MakeTarget
) -> None:
    plan = make_plan(make_target(replaces="Robert Jordan/Das Rad der Zeit (DE)"))

    assert ProblemCode.UNSAFE_PATH in [p.code for p in plan.problems]
