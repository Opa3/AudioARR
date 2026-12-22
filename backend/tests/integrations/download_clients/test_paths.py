import pytest

from audioarr.integrations.download_clients.paths import (
    PathMapping,
    is_inside,
    to_local_path,
    to_remote_path,
)

DOWNLOADS = PathMapping(remote="/downloads", local="/data/downloads/torrents")
AUDIOBOOKS = PathMapping(remote="/downloads/audioarr", local="/mnt/fast/audioarr")


def test_without_mappings_paths_stay_as_they_are() -> None:
    path = "/data/downloads/torrents/audioarr/Die Verwandlung"

    assert to_local_path(path) == path
    assert to_remote_path(path) == path


@pytest.mark.parametrize(
    ("remote", "local"),
    [
        ("/downloads/audioarr/Book", "/data/downloads/torrents/audioarr/Book"),
        ("/downloads/audioarr/Book/01.mp3", "/data/downloads/torrents/audioarr/Book/01.mp3"),
        ("/downloads", "/data/downloads/torrents"),
        ("/downloads/Ä Buch (DE)", "/data/downloads/torrents/Ä Buch (DE)"),
    ],
)
def test_translation_in_both_directions(remote: str, local: str) -> None:
    assert to_local_path(remote, [DOWNLOADS]) == local
    assert to_remote_path(local, [DOWNLOADS]) == remote


def test_paths_outside_of_every_mapping_stay_as_they_are() -> None:
    assert to_local_path("/media/books/Book", [DOWNLOADS]) == "/media/books/Book"
    assert to_remote_path("/config/audioarr.db", [DOWNLOADS]) == "/config/audioarr.db"


def test_prefix_only_matches_whole_folder_names() -> None:
    assert to_local_path("/downloads-old/Book", [DOWNLOADS]) == "/downloads-old/Book"
    assert to_remote_path("/data/downloads/torrents2/Book", [DOWNLOADS]) == (
        "/data/downloads/torrents2/Book"
    )


def test_the_most_specific_mapping_wins_whatever_the_order() -> None:
    for mappings in ([DOWNLOADS, AUDIOBOOKS], [AUDIOBOOKS, DOWNLOADS]):
        assert to_local_path("/downloads/audioarr/Book", mappings) == "/mnt/fast/audioarr/Book"
        assert to_local_path("/downloads/tv/Show", mappings) == "/data/downloads/torrents/tv/Show"
        assert to_remote_path("/mnt/fast/audioarr/Book", mappings) == "/downloads/audioarr/Book"


def test_trailing_and_repeated_slashes_do_not_matter() -> None:
    mapping = PathMapping(remote="/downloads/", local="/data//downloads/torrents/")

    assert to_local_path("/downloads//audioarr/Book/", [mapping]) == (
        "/data/downloads/torrents/audioarr/Book"
    )
    assert to_remote_path("/data/downloads/torrents/", [mapping]) == "/downloads"


def test_root_can_be_mapped() -> None:
    mapping = PathMapping(remote="/", local="/mnt/qbittorrent")

    assert to_local_path("/downloads/Book", [mapping]) == "/mnt/qbittorrent/downloads/Book"
    assert to_local_path("/", [mapping]) == "/mnt/qbittorrent"
    assert to_remote_path("/mnt/qbittorrent/downloads/Book", [mapping]) == "/downloads/Book"
    assert to_remote_path("/mnt/qbittorrent", [mapping]) == "/"


def test_an_empty_prefix_is_ignored() -> None:
    mapping = PathMapping(remote="", local="/data")

    assert to_local_path("/downloads/Book", [mapping]) == "/downloads/Book"
    assert to_remote_path("/somewhere/Book", [PathMapping(remote="/x", local="")]) == (
        "/somewhere/Book"
    )


def test_round_trip() -> None:
    mappings = [DOWNLOADS, AUDIOBOOKS]
    for remote in ("/downloads/audioarr/Book", "/downloads/tv/Show", "/elsewhere/file"):
        assert to_remote_path(to_local_path(remote, mappings), mappings) == remote


@pytest.mark.parametrize(
    ("path", "folder", "inside"),
    [
        ("/data/books", "/data/books", True),
        ("/data/books/", "/data/books", True),
        ("/data//books/usenet", "/data/books/", True),
        ("/data/books-test", "/data/books", False),
        ("/data/downloads/usenet", "/data/books", False),
        ("/data", "/data/books", False),
        ("/data/books", "", False),
    ],
)
def test_is_inside_compares_whole_folder_names(path: str, folder: str, inside: bool) -> None:
    assert is_inside(path, folder) is inside
