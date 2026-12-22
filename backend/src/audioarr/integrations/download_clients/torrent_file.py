"""Work out the info hash of a torrent before it is handed to the download client.

The hash is the identifier the client uses for the download. Knowing it up front means AudioARR
never has to guess which download it just added.

Everything here is pure. Invalid input raises ``ValueError``.
"""

import base64
import binascii
import hashlib
import re
from urllib.parse import parse_qs, urlsplit

_MAX_DEPTH = 100
_HEX_V1 = re.compile(r"[0-9a-fA-F]{40}")
_BASE32_V1 = re.compile(r"[A-Za-z2-7]{32}")
_MULTIHASH_SHA256 = re.compile(r"1220([0-9a-fA-F]{64})")


def is_magnet(source: str) -> bool:
    return source.strip().lower().startswith("magnet:")


def info_hash_from_torrent(data: bytes) -> str:
    """Return the identifier clients use for this torrent file, as lower-case hex.

    That is the SHA-1 info hash for v1 and hybrid torrents and the truncated SHA-256 info hash
    for v2-only torrents.
    """
    try:
        start, end = _dict_spans(data, 0)[b"info"]
        info = _dict_spans(data, start)
    except (ValueError, KeyError) as exc:
        raise ValueError("not a valid torrent file") from exc

    raw_info = data[start:end]
    if b"pieces" not in info and b"meta version" in info:
        return hashlib.sha256(raw_info).hexdigest()[:40]
    return hashlib.sha1(raw_info, usedforsecurity=False).hexdigest()


def info_hash_from_magnet(uri: str) -> str:
    """Return the identifier clients use for this magnet link, as lower-case hex."""
    v1: str | None = None
    v2: str | None = None
    for topic in parse_qs(urlsplit(uri.strip()).query).get("xt", []):
        kind, _, value = topic.rpartition(":")
        if kind.lower() == "urn:btih":
            if _HEX_V1.fullmatch(value):
                v1 = value.lower()
            elif _BASE32_V1.fullmatch(value):
                try:
                    v1 = base64.b32decode(value.upper()).hex()
                except binascii.Error:
                    continue
        elif kind.lower() == "urn:btmh" and (match := _MULTIHASH_SHA256.fullmatch(value)):
            v2 = match.group(1)[:40].lower()

    info_hash = v1 or v2
    if info_hash is None:
        raise ValueError("magnet link without info hash")
    return info_hash


def _dict_spans(data: bytes, pos: int) -> dict[bytes, tuple[int, int]]:
    """Map each key of the bencoded dictionary at ``pos`` to the span of its raw value."""
    if data[pos : pos + 1] != b"d":
        raise ValueError("not a bencoded dictionary")
    pos += 1
    spans: dict[bytes, tuple[int, int]] = {}
    while data[pos : pos + 1] != b"e":
        if not data[pos : pos + 1].isdigit():
            raise ValueError("dictionary key is not a string")
        key_end = _skip(data, pos, 1)
        key = data[data.index(b":", pos) + 1 : key_end]
        value_end = _skip(data, key_end, 1)
        spans[key] = (key_end, value_end)
        pos = value_end
    return spans


def _skip(data: bytes, pos: int, depth: int) -> int:
    """Return the position right after the bencoded value that starts at ``pos``."""
    if depth > _MAX_DEPTH:
        raise ValueError("nested too deeply")
    lead = data[pos : pos + 1]
    if lead == b"i":
        end = data.index(b"e", pos)
        int(data[pos + 1 : end])
        return end + 1
    if lead in (b"l", b"d"):
        pos += 1
        # At the end of the data the slice is empty and the recursive call raises.
        while data[pos : pos + 1] != b"e":
            pos = _skip(data, pos, depth + 1)
        return pos + 1
    if lead.isdigit():
        colon = data.index(b":", pos)
        end = colon + 1 + int(data[pos:colon])
        if end > len(data):
            raise ValueError("string runs past the end")
        return end
    raise ValueError("not bencoded")
