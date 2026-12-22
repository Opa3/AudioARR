"""Collection releases: volumes in a name, parts of a download, which part is which volume."""

from dataclasses import replace
from pathlib import Path

import pytest

from audioarr.core.releases import parse_release_name
from audioarr.core.releases.packs import (
    Pack,
    PackPart,
    Volume,
    assign_parts,
    contains,
    find_parts,
    pack_of,
    part_position,
)
from audioarr.core.releases.scoring import ScoringRules, WantedBook, score_pack
from audioarr.core.types import Language
from audioarr.db.models.enums import WishVersion

from .fakes import mam_hit


def _pack(title: str) -> Pack | None:
    return pack_of(title, parse_release_name(title))


@pytest.mark.parametrize(
    ("title", "positions"),
    [
        ("Das Rad der Zeit 1-3 by Robert Jordan [GER / MP3]", ("1", "2", "3")),
        ("Robert Jordan - Das Rad der Zeit Band 4-6 (Hörbuch)", ("4", "5", "6")),
        ("Das Rad der Zeit - Bände 1 bis 3", ("1", "2", "3")),
        ("The Wheel of Time Books 1\u20133 by Robert Jordan [ENG / M4B]", ("1", "2", "3")),
        ("Die Tribute von Panem 1 & 2", ("1", "2")),
        ("Harry Potter Box Set (2019)", ()),
        ("Die Chroniken von Narnia - Gesamtausgabe", ()),
    ],
)
def test_the_volumes_of_a_pack_come_from_its_name(title: str, positions: tuple[str, ...]) -> None:
    assert _pack(title) == Pack(positions)


@pytest.mark.parametrize(
    "title",
    [
        "Die Jagd beginnt by Robert Jordan [GER / MP3]",
        "Die Jagd beginnt CD 1-12",
        "Die Jagd beginnt (2007) 64-96 kbps",
        "Die Jagd beginnt 2019-2020",
        "Kapitel 1-100",
    ],
)
def test_a_single_book_is_no_pack(title: str) -> None:
    assert _pack(title) is None


def test_a_pack_contains_its_range_only() -> None:
    pack = Pack(("1", "2", "3"))
    assert contains(pack, "2") and contains(pack, "02") and contains(pack, "3.0")
    assert not contains(pack, "4") and not contains(pack, None)
    assert not contains(Pack(()), "1")


@pytest.mark.parametrize(
    ("name", "position"),
    [
        ("01 - Drohende Schatten", "1"),
        ("Das Rad der Zeit 02 - Die Jagd beginnt", "2"),
        ("Band 3 - Die Hoffnung des Drachen (2005)", "3"),
        ("Robert Jordan - Das Rad der Zeit 1 - Drohende Schatten", "1"),
        ("WoT Book 3", "3"),
        ("[2] Die Jagd beginnt", "2"),
        ("Die Hoffnung des Drachen", None),
        ("CD 7", None),
        ("CD1", None),
        ("Kapitel 2 - Die Jagd beginnt", None),
        ("Band 2 - CD 3", "2"),
    ],
)
def test_the_position_of_a_part(name: str, position: str | None) -> None:
    assert part_position(name, ["1", "2", "3"]) == position


VOLUMES = [
    Volume(key=11, position="1", title="Drohende Schatten"),
    Volume(key=12, position="2", title="Die Jagd beginnt"),
    Volume(key=13, position="3", title="Die Hoffnung des Drachen"),
]


def test_parts_are_assigned_by_number_or_title() -> None:
    parts = [
        PackPart("01 - Drohende Schatten", "/p/1"),
        PackPart("Die Jagd beginnt", "/p/2"),
        PackPart("Bonus - Interview", "/p/x"),
    ]

    assert assign_parts(parts, VOLUMES) == {11: parts[0], 12: parts[1]}


def test_unclear_parts_are_left_out() -> None:
    contradicting = PackPart("02 - Drohende Schatten", "/p/a")
    twice = [PackPart("Band 3 (Teil A)", "/p/b"), PackPart("Band 3 (Teil B)", "/p/c")]

    assert assign_parts([contradicting, *twice], VOLUMES) == {}


def _file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def test_parts_of_a_download(tmp_path: Path) -> None:
    root = tmp_path / "Das Rad der Zeit 1-3"
    _file(root / "Das Rad der Zeit 1-3" / "01 - Drohende Schatten" / "CD1" / "01.mp3")
    _file(root / "Das Rad der Zeit 1-3" / "02 - Die Jagd beginnt" / "01.mp3")
    _file(root / "Das Rad der Zeit 1-3" / "03 - Die Hoffnung des Drachen.m4b")
    _file(root / "Das Rad der Zeit 1-3" / "Scans" / "cover.jpg")
    _file(root / "Das Rad der Zeit 1-3" / ".hidden" / "01.mp3")
    inner = root / "Das Rad der Zeit 1-3"

    parts = find_parts(str(root), 3)

    assert parts == [
        PackPart("01 - Drohende Schatten", str(inner / "01 - Drohende Schatten")),
        PackPart("02 - Die Jagd beginnt", str(inner / "02 - Die Jagd beginnt")),
        PackPart("03 - Die Hoffnung des Drachen", str(inner / "03 - Die Hoffnung des Drachen.m4b")),
    ]
    assert find_parts(str(tmp_path / "missing"), 3) == []


def test_more_loose_files_than_volumes_are_tracks(tmp_path: Path) -> None:
    for number in range(1, 13):
        _file(tmp_path / "Das Rad der Zeit 1-3" / f"{number:02d}.mp3")

    assert find_parts(str(tmp_path), 3) == []


WANTED = WantedBook(
    title="Die Jagd beginnt",
    authors=("Robert Jordan",),
    language=Language.DE,
    series="Das Rad der Zeit",
    position="2",
    runtime_minutes=900,
)


def _score(title: str, positions: tuple[str, ...]) -> tuple[bool, float, list[str]]:
    hit = mam_hit(title, size_bytes=1_500_000_000)
    result = score_pack(hit, parse_release_name(title), WANTED, ScoringRules(), positions)
    return result.sure, result.confidence, result.rejections


def test_a_pack_with_the_volume_is_sure() -> None:
    sure, confidence, rejections = _score(
        "Das Rad der Zeit 1-3 by Robert Jordan [GER / M4B]", ("1", "2", "3")
    )
    assert (sure, confidence, rejections) == (True, 1.0, [])


def test_a_pack_without_the_volume_or_of_another_series_is_rejected() -> None:
    assert _score("Das Rad der Zeit 4-6 by Robert Jordan [GER / M4B]", ("4", "5", "6"))[2] == [
        "Band 2 ist nicht enthalten (Bände 4 bis 6)"
    ]
    assert "Andere Serie" in _score("Die Tribute von Panem 1-3 [GER / M4B]", ("1", "2", "3"))[2]


def test_a_pack_with_unknown_volumes_is_never_sure() -> None:
    sure, confidence, rejections = _score("Das Rad der Zeit Box Set by Robert Jordan [GER]", ())
    assert (sure, rejections) == (False, [])
    assert confidence == 0.6


def test_an_abridged_pack_is_measured_for_all_its_volumes() -> None:
    """ "Ja, gekürzt" on a question: an abridged pack of 14 volumes is as big as 14 abridged
    volumes, not as one."""
    title = "Das Rad der Zeit 1-14 gekürzt by Robert Jordan [GER / M4B]"
    either = replace(WANTED, version=WishVersion.ANY, abridged_runtime_minutes=300)
    hit = mam_hit(title, size_bytes=5_000_000_000)
    positions = tuple(str(number) for number in range(1, 15))

    result = score_pack(hit, parse_release_name(title), either, ScoringRules(), positions)

    assert result.accepted, result.rejections
