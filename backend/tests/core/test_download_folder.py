"""Existing downloads: what lies in the download folders, for an import by hand (AP-056)."""

import os
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.core import download_folder
from audioarr.core.catalog import add_edition
from audioarr.core.download_folder import (
    FolderError,
    check_folder,
    list_existing,
    listing_roots,
    scan_folder,
)
from audioarr.core.settings import LibrarySettings, PathMapping, QbittorrentSettings
from audioarr.core.wishes import wish_book
from audioarr.db.models import Book, Download, ImportJob, ImportStatus, WishStatus

from ..fakes import EYE, RAD_2


def _settings(tmp_path: Path) -> tuple[QbittorrentSettings, LibrarySettings]:
    torrents = tmp_path / "torrents"
    (torrents / "audioarr").mkdir(parents=True)
    (tmp_path / "books").mkdir()
    qbittorrent = QbittorrentSettings(
        save_path="/downloads/audioarr",
        path_mappings=(PathMapping(remote="/downloads", local=str(torrents)),),
    )
    return qbittorrent, LibrarySettings(root=str(tmp_path / "books"))


def _file(path: Path, size: int = 10) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def test_roots_are_the_outer_download_folders(tmp_path: Path) -> None:
    qbittorrent, _ = _settings(tmp_path)
    other = QbittorrentSettings(
        save_path="/downloads/audioarr",
        path_mappings=(
            PathMapping(remote="/other", local="/srv/other"),
            PathMapping(remote="/downloads", local="/srv/torrents"),
        ),
    )

    # AudioARR's category folder lies in the folder with the older downloads.
    assert listing_roots(qbittorrent) == [str(tmp_path / "torrents")]
    # The folder that holds AudioARR's downloads comes first.
    assert listing_roots(other) == ["/srv/torrents", "/srv/other"]
    assert listing_roots(QbittorrentSettings(save_path="/data/dl")) == ["/data/dl"]
    assert listing_roots(QbittorrentSettings()) == []


def test_only_folders_in_the_download_folders_are_listed(tmp_path: Path) -> None:
    qbittorrent, library = _settings(tmp_path)
    torrents = tmp_path / "torrents"
    (tmp_path / "secret").mkdir()
    (torrents / "escape").symlink_to(tmp_path / "secret")

    roots, root, folder = check_folder(None, qbittorrent, library)
    assert (roots, root, folder) == ([str(torrents)], str(torrents), str(torrents))
    assert check_folder(f"{torrents}/audioarr/", qbittorrent, library)[2] == f"{torrents}/audioarr"

    def refused(path: str) -> str:
        with pytest.raises(FolderError) as caught:
            check_folder(path, qbittorrent, library)
        return str(caught.value)

    assert "Nur Ordner in" in refused(str(tmp_path))
    assert "Nur Ordner in" in refused(f"{torrents}/../secret")
    assert "absoluten Pfad" in refused("torrents")
    assert "führt aus dem Download-Ordner" in refused(f"{torrents}/escape")
    assert "gibt es nicht" in refused(f"{torrents}/gone")
    with pytest.raises(FolderError, match="Kein Download-Ordner"):
        check_folder(None, QbittorrentSettings(), library)
    inside = QbittorrentSettings(path_mappings=(PathMapping(remote="/d", local=str(tmp_path)),))
    with pytest.raises(FolderError, match="in der Bibliothek"):
        check_folder(str(tmp_path / "books"), inside, library)


def test_scan_counts_audio_files_below_each_entry(tmp_path: Path) -> None:
    folder = tmp_path / "torrents"
    _file(folder / "Robert Jordan - Die Jagd beginnt" / "CD1" / "01.mp3", 100)
    _file(folder / "Robert Jordan - Die Jagd beginnt" / "CD2" / "01.mp3", 50)
    _file(folder / "Robert Jordan - Die Jagd beginnt" / "cover.jpg")
    _file(folder / "Ein Einzelband.m4b", 70)
    _file(folder / "notes.txt")
    _file(folder / ".hidden" / "01.mp3")
    _file(folder / "Film.2024.1080p" / "film.mkv")
    (folder / "link").symlink_to(folder / "Robert Jordan - Die Jagd beginnt")
    os.utime(folder / "Ein Einzelband.m4b", (0, 0))

    entries = {entry.name: entry for entry in scan_folder(str(folder))}

    assert list(entries) == [
        "Ein Einzelband.m4b",
        "Film.2024.1080p",
        "Robert Jordan - Die Jagd beginnt",
    ]
    book = entries["Robert Jordan - Die Jagd beginnt"]
    assert (book.is_dir, book.audio_files, book.audio_bytes, book.subfolders) == (True, 2, 150, 2)
    assert book.complete and book.path == f"{folder}/Robert Jordan - Die Jagd beginnt"
    single = entries["Ein Einzelband.m4b"]
    assert (single.is_dir, single.audio_files, single.audio_bytes) == (False, 1, 70)
    assert single.modified_at is not None and single.modified_at.year == 1970
    assert entries["Film.2024.1080p"].audio_files == 0


def test_large_folders_are_cut_short(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(download_folder, "MAX_FILES_PER_ENTRY", 3)
    for number in range(5):
        _file(tmp_path / "Hörbücher" / f"{number:02}.mp3")
    _file(tmp_path / "Klein" / "01.mp3")

    big, small = scan_folder(str(tmp_path))

    assert (big.audio_files, big.complete) == (3, False)
    assert (small.audio_files, small.complete) == (1, True)


async def test_listing_shows_what_audioarr_knows(session: AsyncSession, tmp_path: Path) -> None:
    qbittorrent, library = _settings(tmp_path)
    torrents = tmp_path / "torrents"
    _file(torrents / "Robert Jordan - Die Jagd beginnt (Hörbuch)" / "01.mp3")
    _file(torrents / "The Eye of the World - Robert Jordan [ENG]" / "01.m4b")
    _file(torrents / "Imported" / "01.mp3")
    _file(torrents / "audioarr" / "Mine" / "01.mp3")
    _file(torrents / "Film.2024.1080p.BluRay.x264" / "film.mp4")
    _file(torrents / "Comics" / "ltb.cbz")
    jagd = await add_edition(session, RAD_2)
    book = await session.get(Book, jagd.book_id)
    assert book is not None
    wish = await wish_book(session, book)
    eye = await add_edition(session, EYE)
    eye_book = await session.get(Book, eye.book_id)
    assert eye_book is not None
    eye_wish = await wish_book(session, eye_book)
    eye_wish.status = WishStatus.DOWNLOADING  # something works on it: no suggestion
    session.add(ImportJob(source_path=f"{torrents}/Imported", status=ImportStatus.FAILED))
    session.add(ImportJob(source_path=f"{torrents}/Imported", status=ImportStatus.COMPLETED))
    session.add(Download(name="Mine", content_path="/downloads/audioarr/Mine"))
    await session.flush()

    listing = await list_existing(session, qbittorrent, library)

    assert listing.folder == str(torrents)
    by_name = {source.entry.name: source for source in listing.sources}
    assert list(by_name) == [
        "audioarr",
        "Imported",
        "Robert Jordan - Die Jagd beginnt (Hörbuch)",
        "The Eye of the World - Robert Jordan [ENG]",
    ]
    # The film has audio by its extension, but is a film; the comics have no audio.
    assert listing.hidden == 2
    suggested = by_name["Robert Jordan - Die Jagd beginnt (Hörbuch)"].suggestion
    assert suggested is not None
    assert (suggested.wish_id, suggested.book_id, suggested.title) == (wish.id, book.id, book.title)
    assert by_name["The Eye of the World - Robert Jordan [ENG]"].suggestion is None
    imported = by_name["Imported"].last_import
    assert imported is not None and imported.status is ImportStatus.COMPLETED

    inner = await list_existing(session, qbittorrent, library, f"{torrents}/audioarr")
    [mine] = inner.sources
    assert mine.download_id is not None

    everything = await list_existing(session, qbittorrent, library, everything=True)
    assert len(everything.sources) == 6 and everything.hidden == 0


async def test_a_wish_in_another_language_is_no_suggestion(
    session: AsyncSession, tmp_path: Path
) -> None:
    qbittorrent, library = _settings(tmp_path)
    _file(tmp_path / "torrents" / "Robert Jordan - Die Jagd beginnt [ENG]" / "01.mp3")
    edition = await add_edition(session, RAD_2)
    book = await session.get(Book, edition.book_id)
    assert book is not None
    await wish_book(session, book)
    await session.flush()

    [source] = (await list_existing(session, qbittorrent, library)).sources

    assert source.suggestion is None
