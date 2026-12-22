"""Width and height of cover images, read from their first bytes."""

from pathlib import Path

import pytest

from audioarr.core.importer.images import image_size, read_image_size


def jpeg(width: int, height: int, *, exif: int = 14) -> bytes:
    """A JPEG start: an APP1 block of ``exif`` bytes, then the frame header."""
    app = b"\xff\xe1" + (exif + 2).to_bytes(2) + b"\x00" * exif
    frame = b"\xff\xc2" + (17).to_bytes(2) + b"\x08" + height.to_bytes(2) + width.to_bytes(2)
    return b"\xff\xd8\xff\xff" + app[1:] + frame + b"\x03" + b"\x00" * 9 + b"\xff\xda"


def png(width: int, height: int) -> bytes:
    header = width.to_bytes(4) + height.to_bytes(4) + b"\x08\x02\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4) + b"IHDR" + header + b"\x00" * 4


def _riff(chunk: bytes, body: bytes) -> bytes:
    return b"RIFF" + (len(body) + 12).to_bytes(4, "little") + b"WEBP" + chunk + body


@pytest.mark.parametrize(
    ("data", "size"),
    [
        (jpeg(2400, 2400), (2400, 2400)),
        (jpeg(500, 498, exif=60_000), (500, 498)),
        (png(1400, 1400), (1400, 1400)),
        (
            _riff(
                b"VP8X", b"\x00" * 8 + (2999).to_bytes(3, "little") + (1999).to_bytes(3, "little")
            ),
            (3000, 2000),
        ),
        (
            _riff(
                b"VP8 ",
                b"\x00" * 4 + b"\x00\x00\x00\x9d\x01\x2a" + (640).to_bytes(2, "little") * 2,
            ),
            (640, 640),
        ),
        (
            _riff(b"VP8L", b"\x00" * 4 + b"\x2f" + ((799) | (599 << 14)).to_bytes(4, "little")),
            (800, 600),
        ),
    ],
)
def test_the_size_of_an_image(data: bytes, size: tuple[int, int]) -> None:
    assert image_size(data) == size


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not an image",
        b"\xff\xd8\xff\xe0" + b"\x00" * 60,
        jpeg(800, 800)[:28],
        png(0, 10),
        b"\xff\xd8\xff\xda\x00\x02",
    ],
)
def test_unknown_sizes(data: bytes) -> None:
    assert image_size(data) is None


def test_the_size_of_an_image_file(tmp_path: Path) -> None:
    image = tmp_path / "cover.jpg"
    image.write_bytes(jpeg(1200, 1200))
    link = tmp_path / "link.jpg"
    link.symlink_to(image)

    assert read_image_size(image) == (1200, 1200)
    assert read_image_size(link) is None
    assert read_image_size(tmp_path / "missing.jpg") is None
