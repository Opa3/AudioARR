"""The sample of an edition over HTTP: named on the book page, passed on from Audible."""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from starlette.requests import ClientDisconnect
from starlette.types import Message

from audioarr.api.deps import get_samples
from audioarr.api.v1.discover import _PassedOn
from audioarr.integrations.metadata.samples import SampleSource
from tests.fakes import RAD_2, RAD_2_ABRIDGED, FakeMetadata

from .conftest import Login

SAMPLE_URL = "https://samples.audible.de/bk/example/000002/bk_example_000002_sample.mp3"
AUDIO = bytes(range(256)) * 4
BOOK = "/api/v1/discover/books/B0RAD00002"


class Body(httpx.AsyncByteStream):
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for start in range(0, len(self._data), 300):
            yield self._data[start : start + 300]

    async def aclose(self) -> None:
        self.closed = True


class FakeAudible:
    """Stands in for the host of the samples."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[Body] = []
        self.status: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status is not None:
            return self._answer(self.status, b"", {})
        headers = {"Content-Type": "audio/mpeg", "Accept-Ranges": "bytes"}
        wanted = request.headers.get("range")
        if wanted is None:
            return self._answer(200, AUDIO, headers)
        first, _, last = wanted.removeprefix("bytes=").partition("-")
        start, end = int(first), int(last) if last else len(AUDIO) - 1
        headers["Content-Range"] = f"bytes {start}-{end}/{len(AUDIO)}"
        return self._answer(206, AUDIO[start : end + 1], headers)

    def _answer(self, status: int, data: bytes, headers: dict[str, str]) -> httpx.Response:
        body = Body(data)
        self.bodies.append(body)
        return httpx.Response(
            status, stream=body, headers={**headers, "Content-Length": str(len(data))}
        )


@pytest.fixture
def audible(app: FastAPI) -> FakeAudible:
    fake = FakeAudible()
    app.dependency_overrides[get_samples] = lambda: SampleSource(
        transport=httpx.MockTransport(fake)
    )
    return fake


@pytest.fixture
def with_sample(metadata: FakeMetadata) -> FakeMetadata:
    """ "Die Jagd beginnt" has a sample, its abridged edition has none."""
    metadata.editions[RAD_2.provider_id] = RAD_2.model_copy(update={"sample_url": SAMPLE_URL})
    return metadata


async def test_book_page_names_the_editions_with_a_sample(
    client: httpx.AsyncClient, with_sample: FakeMetadata
) -> None:
    page = (await client.get(BOOK)).json()

    assert [hit["asin"] for hit in page["editions"]] == ["B0RAD00002", RAD_2_ABRIDGED.provider_id]
    assert page["samples"] == ["B0RAD00002"]
    # Where Audible keeps it is nobody's business: the browser asks AudioARR.
    assert SAMPLE_URL not in str(page)


async def test_sample_is_passed_on(
    login: Login, with_sample: FakeMetadata, audible: FakeAudible
) -> None:
    async with login("anna") as anna:
        response = await anna.get(f"{BOOK}/sample")

    assert response.status_code == 200, response.text
    assert response.content == AUDIO
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["content-length"] == str(len(AUDIO))
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["cache-control"] == "private, max-age=86400"
    (request,) = audible.requests
    assert str(request.url) == SAMPLE_URL
    # Nothing of the listener reaches Audible.
    assert not {"cookie", "referer", "authorization"} & set(request.headers)
    assert all(body.closed for body in audible.bodies)


async def test_a_part_of_the_sample_is_passed_on(
    client: httpx.AsyncClient, with_sample: FakeMetadata, audible: FakeAudible
) -> None:
    response = await client.get(f"{BOOK}/sample", headers={"Range": "bytes=10-19"})

    assert response.status_code == 206, response.text
    assert response.content == AUDIO[10:20]
    assert response.headers["content-range"] == f"bytes 10-19/{len(AUDIO)}"
    assert response.headers["content-length"] == "10"
    assert audible.requests[0].headers["range"] == "bytes=10-19"
    assert all(body.closed for body in audible.bodies)


async def test_an_edition_without_sample(
    client: httpx.AsyncClient, with_sample: FakeMetadata, audible: FakeAudible
) -> None:
    abridged = await client.get(f"/api/v1/discover/books/{RAD_2_ABRIDGED.provider_id}/sample")
    unknown = await client.get("/api/v1/discover/books/B0UNKNOWN0/sample")

    assert abridged.status_code == 404
    assert unknown.status_code == 404
    assert audible.requests == []


@pytest.mark.parametrize(("status", "passed_on"), [(404, 404), (403, 404), (503, 502), (302, 502)])
async def test_a_sample_audible_does_not_hand_out(
    client: httpx.AsyncClient,
    with_sample: FakeMetadata,
    audible: FakeAudible,
    status: int,
    passed_on: int,
) -> None:
    audible.status = status

    response = await client.get(f"{BOOK}/sample")

    assert response.status_code == passed_on
    assert SAMPLE_URL not in response.text
    assert all(body.closed for body in audible.bodies)


async def test_sample_needs_a_login(
    app: FastAPI, with_sample: FakeMetadata, audible: FakeAudible
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as stranger:
        response = await stranger.get(f"{BOOK}/sample")

    assert response.status_code == 401
    assert audible.requests == []


async def test_audible_is_let_go_when_the_listener_leaves(audible: FakeAudible) -> None:
    sample = await SampleSource(transport=httpx.MockTransport(audible)).open(SAMPLE_URL)
    response = _PassedOn(sample, headers={})
    sent: list[Message] = []

    async def send(message: Message) -> None:
        if message["type"] == "http.response.body":
            raise OSError("connection lost")
        sent.append(message)

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    with pytest.raises(ClientDisconnect):
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)

    assert [message["type"] for message in sent] == ["http.response.start"]
    assert audible.bodies[0].closed
