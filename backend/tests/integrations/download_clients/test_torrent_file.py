import base64
import hashlib

import pytest

from audioarr.integrations.download_clients.torrent_file import (
    info_hash_from_magnet,
    info_hash_from_torrent,
    is_magnet,
)

from .fake_qbittorrent import bencode, make_torrent

V1_HEX = "c12fe1c06bba254a9dc9f519b335aa7c1367a88a"
V2_HEX = "d8dd32ac93357c368556af3ac1d95c9d76bd0dff6fa9833ecdac3d53134efabb"


def test_info_hash_of_a_v1_torrent() -> None:
    data, expected = make_torrent()

    assert info_hash_from_torrent(data) == expected
    assert len(expected) == 40


def test_info_hash_ignores_everything_outside_of_the_info_dictionary() -> None:
    info = {"length": 1000, "name": "Book", "piece length": 16384, "pieces": b"\x01" * 20}
    plain = bencode({"info": info})
    decorated = bencode(
        {
            "announce": "http://tracker.test/announce",
            "announce-list": [["http://tracker.test/announce"], ["udp://other.test:1337"]],
            "comment": "4:info is also a string in here",
            "creation date": 1794650000,
            "info": info,
            "url-list": ["http://seed.test/"],
        }
    )

    expected = hashlib.sha1(bencode(info), usedforsecurity=False).hexdigest()
    assert info_hash_from_torrent(plain) == expected
    assert info_hash_from_torrent(decorated) == expected


def test_info_hash_of_a_v2_only_torrent_is_the_truncated_sha256() -> None:
    data, expected = make_torrent(v2_only=True)

    assert info_hash_from_torrent(data) == expected


def test_a_hybrid_torrent_is_identified_by_its_v1_hash() -> None:
    info = {
        "file tree": {"book.m4b": {"": {"length": 1000}}},
        "length": 1000,
        "meta version": 2,
        "name": "Book",
        "piece length": 16384,
        "pieces": b"\x02" * 20,
    }

    assert info_hash_from_torrent(bencode({"info": info})) == (
        hashlib.sha1(bencode(info), usedforsecurity=False).hexdigest()
    )


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"<html>Please log in</html>",
        b'{"error": "not found"}',
        b"d8:announce3:abce",  # no info dictionary
        b"d4:infoi1ee",  # info is not a dictionary
        b"d4:infod4:name4:Book",  # cut off
        b"d4:infod4:name99:Booke",  # string runs past the end
        b"d4:infodi1e4:Bookee",  # key is not a string
        b"li1ei2ee",
        b"d4:info" + b"l" * 500 + b"e" * 500 + b"e",  # nested too deeply
    ],
)
def test_invalid_torrent_files_are_rejected(data: bytes) -> None:
    with pytest.raises(ValueError, match="not a valid torrent file"):
        info_hash_from_torrent(data)


@pytest.mark.parametrize(
    ("magnet", "expected"),
    [
        (f"magnet:?xt=urn:btih:{V1_HEX}", V1_HEX),
        (f"magnet:?xt=urn:btih:{V1_HEX.upper()}&dn=Book&tr=http%3A%2F%2Ftracker.test", V1_HEX),
        (f"magnet:?dn=Book&xt=urn:btih:{base64.b32encode(bytes.fromhex(V1_HEX)).decode()}", V1_HEX),
        (f"magnet:?xt=urn:btmh:1220{V2_HEX}", V2_HEX[:40]),
        (f"magnet:?xt=urn:btmh:1220{V2_HEX}&xt=urn:btih:{V1_HEX}", V1_HEX),
        (f"  MAGNET:?xt=URN:BTIH:{V1_HEX}  ", V1_HEX),
    ],
)
def test_info_hash_of_a_magnet_link(magnet: str, expected: str) -> None:
    assert is_magnet(magnet)
    assert info_hash_from_magnet(magnet) == expected


@pytest.mark.parametrize(
    "magnet",
    [
        "magnet:?dn=Book",
        "magnet:?xt=urn:btih:tooshort",
        "magnet:?xt=urn:sha1:" + V1_HEX,
        "magnet:?xt=urn:btih:" + "1" * 32,  # 1 is not a base32 character
        "http://indexer.test/book.torrent",
    ],
)
def test_magnet_links_without_info_hash_are_rejected(magnet: str) -> None:
    with pytest.raises(ValueError, match="info hash"):
        info_hash_from_magnet(magnet)


def test_urls_are_not_magnet_links() -> None:
    assert not is_magnet("http://indexer.test/download?file=magnet:")
