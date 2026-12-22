"""Fetching the sample of an edition at Audible (``integrations/metadata/samples.py``)."""

from collections.abc import AsyncIterator

import httpx
import pytest

from audioarr.integrations.metadata import samples
from audioarr.integrations.metadata.samples import (
    SampleSource,
    SampleUnavailableError,
    is_sample_url,
)

pytestmark = pytest.mark.integration

URL = "https://samples.audible.de/bk/rhde/002350/bk_rhde_002350_sample.mp3"
AUDIO = bytes(range(256)) * 8


class Body(httpx.AsyncByteStream):
    """An answer that arrives piece by piece, as from a real host."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for start in range(0, len(self._data), 500):
            yield self._data[start : start + 500]

    async def aclose(self) -> None:
        self.closed = True


class FakeHost:
    """Stands in for ``samples.audible.de``: one MP3, served whole or in parts."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[Body] = []
        self.status: int | None = None
        self.error: Exception | None = None
        self.content_type = "audio/mpeg"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.status is not None:
            return self._answer(self.status, b"nope", {})
        headers = {"Content-Type": self.content_type, "Accept-Ranges": "bytes", "ETag": '"abc"'}
        wanted = request.headers.get("range")
        if wanted is None:
            return self._answer(200, AUDIO, headers)
        first, _, last = wanted.removeprefix("bytes=").partition("-")
        start = int(first)
        if start >= len(AUDIO):
            return self._answer(416, b"", {"Content-Range": f"bytes */{len(AUDIO)}"})
        end = min(int(last), len(AUDIO) - 1) if last else len(AUDIO) - 1
        headers["Content-Range"] = f"bytes {start}-{end}/{len(AUDIO)}"
        return self._answer(206, AUDIO[start : end + 1], headers)

    def _answer(self, status: int, data: bytes, headers: dict[str, str]) -> httpx.Response:
        body = Body(data)
        self.bodies.append(body)
        return httpx.Response(
            status, stream=body, headers={**headers, "Content-Length": str(len(data))}
        )


@pytest.fixture
def host() -> FakeHost:
    return FakeHost()


@pytest.fixture
def source(host: FakeHost) -> SampleSource:
    return SampleSource(transport=httpx.MockTransport(host))


async def _read(source: SampleSource, **options: str | None) -> tuple[int, dict[str, str], bytes]:
    sample = await source.open(URL, **options)
    try:
        return sample.status, sample.headers, b"".join([part async for part in sample.chunks()])
    finally:
        await sample.aclose()


@pytest.mark.parametrize(
    "url",
    [
        URL,
        "https://samples.audible.com/bk/aren/001117/bk_aren_001117_sample.mp3",
        "https://samples.audible.co.uk/bk/x/1/bk_x_1_sample.mp3",
        "https://samples.audible.com.au/bk/x/1/bk_x_1_sample.mp3",
    ],
)
def test_addresses_of_samples(url: str) -> None:
    assert is_sample_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://samples.audible.de/bk/x/1/bk_x_1_sample.mp3",  # not https
        "https://samples.audible.de.example.test/sample.mp3",
        "https://example.test/samples.audible.de/sample.mp3",
        "https://samples.audible.de@example.test/sample.mp3",
        "https://user:pw@samples.audible.de/sample.mp3",
        "https://samples.audible.de:8443/sample.mp3",
        "https://samples.audible.de:port/sample.mp3",
        "https://api.audible.de/1.0/catalog/products",
        "https://127.0.0.1/sample.mp3",
        "file:///etc/passwd",
        "",
    ],
)
def test_other_addresses_are_not_samples(url: str) -> None:
    assert not is_sample_url(url)


async def test_the_whole_sample(source: SampleSource, host: FakeHost) -> None:
    status, headers, body = await _read(source)

    assert status == 200
    assert body == AUDIO
    assert headers == {"content-length": str(len(AUDIO)), "accept-ranges": "bytes"}
    assert host.bodies[0].closed
    (request,) = host.requests
    assert str(request.url) == URL
    assert "range" not in request.headers
    # Compressed, the length Audible names would not fit what is passed on.
    assert request.headers["accept-encoding"] == "identity"
    assert request.headers["user-agent"].startswith("AudioARR/")
    assert "referer" not in request.headers
    assert "cookie" not in request.headers


async def test_a_part_of_the_sample(source: SampleSource, host: FakeHost) -> None:
    status, headers, body = await _read(source, byte_range="bytes=100-199")

    assert status == 206
    assert body == AUDIO[100:200]
    assert headers["content-range"] == f"bytes 100-199/{len(AUDIO)}"
    assert headers["content-length"] == "100"
    assert host.requests[0].headers["range"] == "bytes=100-199"


async def test_a_part_that_does_not_exist(source: SampleSource) -> None:
    status, headers, body = await _read(source, byte_range="bytes=999999-")

    assert status == 416
    assert headers["content-range"] == f"bytes */{len(AUDIO)}"
    assert body == b""


@pytest.mark.parametrize("wanted", ["bytes=0-1,5-9", "items=0-5", "bytes=abc", "bytes=-", "  "])
async def test_anything_but_one_plain_range_gets_the_whole_sample(
    source: SampleSource, host: FakeHost, wanted: str
) -> None:
    status, _, body = await _read(source, byte_range=wanted)

    assert (status, body) == (200, AUDIO)
    assert "range" not in host.requests[0].headers


async def test_the_type_is_audio_whatever_the_host_says(
    source: SampleSource, host: FakeHost
) -> None:
    host.content_type = "text/html"

    sample = await source.open(URL)
    await sample.aclose()

    assert sample.media_type == "audio/mpeg"


async def test_only_samples_are_fetched(source: SampleSource, host: FakeHost) -> None:
    with pytest.raises(SampleUnavailableError) as failure:
        await source.open("https://example.test/sample.mp3")

    assert failure.value.missing
    assert host.requests == []


@pytest.mark.parametrize(("status", "missing"), [(404, True), (403, True), (500, False)])
async def test_a_sample_audible_does_not_hand_out(
    source: SampleSource, host: FakeHost, status: int, missing: bool
) -> None:
    host.status = status

    with pytest.raises(SampleUnavailableError) as failure:
        await source.open(URL)

    assert failure.value.missing is missing
    assert URL not in str(failure.value)
    assert host.bodies[0].closed


async def test_a_redirect_is_not_followed(source: SampleSource, host: FakeHost) -> None:
    host.status = 302

    with pytest.raises(SampleUnavailableError):
        await source.open(URL)

    assert len(host.requests) == 1


async def test_audible_not_reachable(source: SampleSource, host: FakeHost) -> None:
    host.error = httpx.ConnectError("no route")

    with pytest.raises(SampleUnavailableError) as failure:
        await source.open(URL)

    assert not failure.value.missing


async def test_something_far_too_large_is_no_sample(
    source: SampleSource, host: FakeHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(samples, "MAX_SAMPLE_BYTES", len(AUDIO) - 1)

    with pytest.raises(SampleUnavailableError):
        await source.open(URL)

    assert host.bodies[0].closed
