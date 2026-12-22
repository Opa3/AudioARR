"""Rules per profile (AP-074), seeding protection (AP-077) and the result check (AP-075)."""

import os
from pathlib import Path

import pytest

from audioarr.core.importer.ffprobe import ProbeResult
from audioarr.core.importer.models import ProbeChapter
from audioarr.core.m4b import protect
from audioarr.core.m4b.rules import MergeMode, ProfileRules, decide, estimated_size
from audioarr.core.m4b.verify import Expected, check_result, duration_matches
from audioarr.db.models import Mp3Policy
from audioarr.integrations.library.base import (
    LibraryAudioFile,
    LibraryChapter,
    LibraryItem,
    LibraryItemDetail,
)


def _files(codec: str, count: int = 2, bitrate: int = 64_000) -> list[LibraryAudioFile]:
    suffix = "m4a" if codec == "aac" else codec
    return [
        LibraryAudioFile(
            index=n,
            rel_path=f"{n:02}.{suffix}",
            codec=codec,
            bitrate=bitrate,
            channels=2,
            size=10_000,
            duration=600,
        )
        for n in range(1, count + 1)
    ]


# --- rules -----------------------------------------------------------------------------------


def test_aac_is_joined_without_encoding() -> None:
    decision = decide(_files("aac", 3), ProfileRules())

    assert decision.merge
    assert decision.mode is MergeMode.COPY
    assert decision.options is not None
    assert decision.options.codec == "copy"


def test_a_profile_that_keeps_single_files() -> None:
    decision = decide(_files("aac"), ProfileRules(convert_to_m4b=False))

    assert not decision.merge
    assert decision.reason == "Das Profil lässt die Dateien einzeln"
    assert decide(_files("aac"), ProfileRules(convert_to_m4b=False), allow_reencode=True).merge


def test_mp3_only_with_the_profile_or_a_person() -> None:
    assert not decide(_files("mp3"), ProfileRules()).merge

    by_profile = decide(_files("mp3", bitrate=96_000), ProfileRules(mp3_policy=Mp3Policy.CONVERT))
    by_person = decide(_files("mp3"), ProfileRules(), allow_reencode=True)

    assert by_profile.mode is MergeMode.ENCODE
    assert by_profile.options is not None
    assert (by_profile.options.codec, by_profile.options.bitrate) == ("aac", "128k")
    assert by_person.merge


def test_mixed_formats_are_encoded() -> None:
    files = [*_files("aac", 1), *_files("mp3", 1)]

    decision = decide(files, ProfileRules(mp3_policy=Mp3Policy.CONVERT))

    assert decision.mode is MergeMode.ENCODE
    assert "AAC/MP3" in decision.reason


@pytest.mark.parametrize(("bitrate", "expected"), [(20_000, "32k"), (320_000, "192k")])
def test_bitrate_is_rounded_up_to_a_step_audiobookshelf_offers(bitrate: int, expected: str) -> None:
    decision = decide(_files("flac", bitrate=bitrate), ProfileRules(), allow_reencode=True)

    assert decision.options is not None
    assert decision.options.bitrate == expected


def test_one_file_or_none_is_left_alone() -> None:
    assert decide(_files("mp3", 1), ProfileRules(), allow_reencode=True).reason == (
        "Nur eine Datei (MP3), nichts zusammenzufügen"
    )
    assert not decide([], ProfileRules()).merge


def test_estimated_size() -> None:
    files = _files("mp3", 2)
    copied = decide(_files("aac", 2), ProfileRules())
    encoded = decide(files, ProfileRules(), allow_reencode=True)

    assert estimated_size(files, copied) == 20_000
    # 1200 s at 64 kbit/s
    assert estimated_size(files, encoded) == 9_600_000


# --- seeding protection ----------------------------------------------------------------------


def _linked(tmp_path: Path) -> tuple[Path, Path]:
    download = tmp_path / "downloads" / "book.m4a"
    library = tmp_path / "books" / "Autor" / "Buch"
    download.parent.mkdir(parents=True)
    library.mkdir(parents=True)
    download.write_bytes(b"seeded data" * 1000)
    os.link(download, library / "book.m4a")
    return download, library


def test_breaking_the_link_leaves_the_download_untouched(tmp_path: Path) -> None:
    download, folder = _linked(tmp_path)
    before = download.stat()
    [file] = protect.locate_files(folder, [LibraryAudioFile(index=1, rel_path="book.m4a")])
    assert file.is_linked

    copy = protect.break_link(file, mode=0o664)

    after = download.stat()
    assert (after.st_ino, after.st_nlink, after.st_mtime_ns) == (
        before.st_ino,
        1,
        before.st_mtime_ns,
    )
    assert copy.ino != before.st_ino
    assert not copy.is_linked
    assert copy.mtime_ns == before.st_mtime_ns
    assert (folder / "book.m4a").read_bytes() == download.read_bytes()
    assert (folder / "book.m4a").stat().st_mode & 0o777 == 0o664
    assert [p.name for p in folder.iterdir()] == ["book.m4a"]
    # Writing into the library file now leaves the download as it was.
    (folder / "book.m4a").write_bytes(b"merged")
    assert download.read_bytes() == b"seeded data" * 1000


def test_a_file_without_other_names_is_not_copied(tmp_path: Path) -> None:
    folder = tmp_path / "book"
    folder.mkdir()
    (folder / "a.mp3").write_bytes(b"x")
    [file] = protect.locate_files(folder, [LibraryAudioFile(index=1, rel_path="a.mp3")])

    assert protect.break_link(file, mode=0o664) is file


def test_audiobookshelf_must_see_the_same_inode(tmp_path: Path) -> None:
    _, folder = _linked(tmp_path)
    ino = (folder / "book.m4a").stat().st_ino
    files = [LibraryAudioFile(index=1, rel_path="book.m4a", ino=str(ino + 1))]

    with pytest.raises(protect.ProtectionError) as error:
        protect.locate_files(folder, files)

    assert error.value.code == "other_file"


@pytest.mark.parametrize(
    ("rel_path", "code"), [("missing.mp3", "missing"), ("../book.m4a", "unsafe_path")]
)
def test_files_outside_or_missing_are_refused(tmp_path: Path, rel_path: str, code: str) -> None:
    _, folder = _linked(tmp_path)

    with pytest.raises(protect.ProtectionError) as error:
        protect.locate_files(folder, [LibraryAudioFile(index=1, rel_path=rel_path)])

    assert error.value.code == code


def test_a_book_folder_behind_a_link_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "books"
    (root / "Echt").mkdir(parents=True)
    (root / "Verweis").symlink_to(root / "Echt")

    assert protect.book_folder(root, "Echt") == (root / "Echt").resolve()
    for rel_path, code in [("Verweis", "unsafe_path"), ("Fehlt", "missing"), ("..", "unsafe_path")]:
        with pytest.raises(protect.ProtectionError) as error:
            protect.book_folder(root, rel_path)
        assert error.value.code == code


def test_not_enough_space(tmp_path: Path) -> None:
    with pytest.raises(protect.ProtectionError) as error:
        protect.check_space(tmp_path, 2**62)

    assert error.value.code == "no_space"


def test_snapshot_reports_changes_but_not_removals(tmp_path: Path) -> None:
    kept, changed, removed = (tmp_path / name for name in ("kept", "changed", "removed"))
    for path in (kept, changed, removed):
        path.write_bytes(b"data")
    states = protect.snapshot([kept, changed, removed, tmp_path / "never"])
    assert len(states) == 3

    changed.write_bytes(b"other data")
    removed.unlink()

    assert protect.changed_files(states) == [str(changed)]


def test_embedding_only_into_files_that_share_nothing(tmp_path: Path) -> None:
    download, folder = _linked(tmp_path)
    alone = tmp_path / "alone.m4b"
    alone.write_bytes(b"m4b")

    assert protect.can_embed([alone])
    assert not protect.can_embed([folder / "book.m4a"])
    assert not protect.can_embed([tmp_path / "missing.m4b"])
    download.unlink()
    assert protect.can_embed([folder / "book.m4a"])


# --- result check ----------------------------------------------------------------------------


def _detail(*names: str, chapters: int = 2) -> LibraryItemDetail:
    return LibraryItemDetail(
        item=LibraryItem(id="li", library_id="lib", path="/books/x", title="Die Jagd beginnt"),
        audio_files=[LibraryAudioFile(index=n, rel_path=name) for n, name in enumerate(names)],
        chapters=[LibraryChapter(start=n, end=n + 1, title=f"K{n}") for n in range(chapters)],
    )


def _probe(
    duration: float = 1200, chapters: int = 2, tags: dict[str, str] | None = None
) -> ProbeResult:
    return ProbeResult(
        duration=duration,
        tags=tags or {},
        chapters=[ProbeChapter(start=n, end=n + 1, title=f"K{n}") for n in range(chapters)],
    )


EXPECTED = Expected(
    duration=1200, chapters=2, title="Die Jagd beginnt", series="Das Rad der Zeit", position="2"
)
GOOD_TAGS = {"title": "Die Jagd beginnt", "grouping": "Das Rad der Zeit #2"}


def test_a_good_result() -> None:
    assert check_result(_detail("Buch.m4b"), _probe(tags=GOOD_TAGS), EXPECTED) == []


def test_still_several_files() -> None:
    problems = check_result(_detail("01.mp3", "02.mp3"), _probe(), EXPECTED)

    assert problems == ["Audiobookshelf zeigt 2 Dateien statt einer M4B (01.mp3, 02.mp3)"]


def test_every_problem_is_named() -> None:
    problems = check_result(
        _detail("Buch.m4b", chapters=0),
        _probe(
            duration=900,
            chapters=1,
            tags={"title": "Anderes Buch", "grouping": "Das Rad der Zeit #3"},
        ),
        EXPECTED,
    )

    assert problems == [
        "Laufzeit 15.0 min statt 20.0 min",
        "1 Kapitel in der Datei statt 2",
        "Audiobookshelf zeigt keine Kapitel",
        "Titel in der Datei: „Anderes Buch“",
        "Serie und Band fehlen in der Datei (gefunden: „Das Rad der Zeit #3“)",
    ]


def test_the_length_is_that_of_the_audio_not_of_the_chapter_track() -> None:
    # ffprobe 5.1 counts an MP4 chapter track that runs past the audio towards the container.
    probe = _probe(duration=1200, tags=GOOD_TAGS).model_copy(update={"audio_duration": 900.0})

    assert check_result(_detail("Buch.m4b"), probe, EXPECTED) == [
        "Laufzeit 15.0 min statt 20.0 min"
    ]


def test_an_unreadable_file() -> None:
    assert check_result(_detail("Buch.m4b"), None, EXPECTED) == [
        "Die M4B ist für AudioARR nicht lesbar"
    ]


@pytest.mark.parametrize(
    ("found", "expected", "ok"),
    [
        (1204.9, 1200, True),
        (1207, 1200, False),
        (36_150, 36_000, True),
        (36_200, 36_000, False),
        (100, None, True),
        (None, 100, False),
    ],
)
def test_duration_tolerance(found: float | None, expected: float | None, ok: bool) -> None:
    assert duration_matches(found, expected) is ok
