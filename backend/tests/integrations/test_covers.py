import httpx

from audioarr.integrations.metadata.covers import MAX_COVER_BYTES, fetch_cover

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60


def _transport(
    status: int = 200, content_type: str = "image/jpeg", body: bytes = JPEG
) -> tuple[httpx.MockTransport, list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(status, headers={"content-type": content_type}, content=body)

    return httpx.MockTransport(handler), seen


async def test_a_cover_is_downloaded() -> None:
    transport, seen = _transport()

    data = await fetch_cover("https://m.media-amazon.com/images/I/rad2.jpg", transport=transport)

    assert data == JPEG
    assert seen == ["https://m.media-amazon.com/images/I/rad2.jpg"]


async def test_anything_but_an_image_is_no_cover() -> None:
    html, _ = _transport(content_type="text/html", body=b"<html>")
    missing, _ = _transport(status=404)
    huge, _ = _transport(body=b"\x00" * (MAX_COVER_BYTES + 1))
    plain, seen = _transport()

    assert await fetch_cover("https://example.test/a.jpg", transport=html) is None
    assert await fetch_cover("https://example.test/a.jpg", transport=missing) is None
    assert await fetch_cover("https://example.test/a.jpg", transport=huge) is None
    assert await fetch_cover("http://example.test/a.jpg", transport=plain) is None
    assert seen == []


async def test_network_errors_mean_no_cover() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    transport = httpx.MockTransport(fail)

    assert await fetch_cover("https://example.test/a.jpg", transport=transport) is None
