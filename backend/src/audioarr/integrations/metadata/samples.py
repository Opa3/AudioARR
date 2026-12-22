"""The sample of an edition: a few minutes of the recording to listen to before requesting.

Audible keeps one MP3 per recording on ``samples.audible.<country>`` and names its address in
the catalog (``sample_url``, response group ``sample``). AudioARR fetches it itself and passes
it on, so the browser of the person listening only ever talks to AudioARR: Audible learns
neither who listens nor where AudioARR runs.

Only addresses on those hosts are fetched (``is_sample_url``), without following redirects, so
a changed or forged catalog answer cannot make AudioARR fetch anything else.
"""

import re
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

import httpx

from audioarr.integrations.http import build_client

MAX_SAMPLE_BYTES = 64 * 1024 * 1024
"""Samples run five minutes and stay below 10 MB. Anything this large is not a sample."""

_SAMPLE_HOST = re.compile(r"samples\.audible\.(?:[a-z]{2,3}|co\.[a-z]{2}|com\.[a-z]{2})")
# One range, as browsers ask for it when they seek: "bytes=0-", "bytes=100-199", "bytes=-500".
_ONE_RANGE = re.compile(r"bytes=(?:\d+-\d*|-\d+)")
_DEFAULT_TYPE = "audio/mpeg"
# What the browser needs to seek and to know how long the sample is.
_PASSED_ON = ("content-length", "content-range", "accept-ranges")
_GONE = frozenset({403, 404, 410})


def is_sample_url(url: str) -> bool:
    """``url`` is an https address on a host where Audible keeps its samples."""
    try:
        parts = urlsplit(url)
        plain = parts.port is None and parts.username is None and parts.password is None
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and plain
        and _SAMPLE_HOST.fullmatch(parts.hostname or "") is not None
    )


class SampleUnavailableError(Exception):
    """The sample cannot be passed on. ``missing``: there is none (any more) at its address."""

    def __init__(self, message: str, *, missing: bool = False) -> None:
        super().__init__(message)
        self.missing = missing


class Sample:
    """The open answer of the sample host: status and headers at once, the audio as it comes.

    ``status`` is 200 (the whole sample), 206 (the part asked for) or 416 (no such part).
    Whoever opens a sample closes it with ``aclose``, also when nothing was read.
    """

    def __init__(self, client: httpx.AsyncClient, response: httpx.Response) -> None:
        self._client = client
        self._response = response
        self.status = response.status_code
        content_type = response.headers.get("content-type", "")
        self.media_type = content_type if content_type.startswith("audio/") else _DEFAULT_TYPE
        self.headers = {
            name: response.headers[name] for name in _PASSED_ON if name in response.headers
        }

    async def chunks(self) -> AsyncIterator[bytes]:
        """The audio as the host sends it. Ends early at ``MAX_SAMPLE_BYTES``."""
        sent = 0
        async for chunk in self._response.aiter_raw():
            sent += len(chunk)
            if sent > MAX_SAMPLE_BYTES:
                return
            yield chunk

    async def aclose(self) -> None:
        await self._response.aclose()
        await self._client.aclose()


class SampleSource:
    """Fetches samples from Audible. Needs no settings; every sample opens its own connection."""

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def open(self, url: str, *, byte_range: str | None = None) -> Sample:
        """Start fetching ``url``, or only the part ``byte_range`` (a ``Range`` header) names.

        A ``byte_range`` that is not one plain range is left out, and the whole sample comes.
        Raises ``SampleUnavailableError``.
        """
        if not is_sample_url(url):
            raise SampleUnavailableError("Audible: not the address of a sample", missing=True)
        # Uncompressed, so the length and the ranges the host names fit what is passed on.
        headers = {"Accept-Encoding": "identity"}
        wanted = (byte_range or "").strip()
        if _ONE_RANGE.fullmatch(wanted):
            headers["Range"] = wanted
        client = build_client("", transport=self._transport)
        try:
            response = await client.send(
                client.build_request("GET", url, headers=headers), stream=True
            )
        except httpx.HTTPError as exc:
            await client.aclose()
            raise SampleUnavailableError(
                f"Audible: sample not reachable ({exc.__class__.__name__})"
            ) from exc
        problem = _problem(response)
        if problem is not None:
            await response.aclose()
            await client.aclose()
            raise problem
        return Sample(client, response)


def _problem(response: httpx.Response) -> SampleUnavailableError | None:
    status = response.status_code
    if status in _GONE:
        return SampleUnavailableError(f"Audible: no sample (HTTP {status})", missing=True)
    if status not in (200, 206, 416):
        return SampleUnavailableError(f"Audible: sample not available (HTTP {status})")
    length = response.headers.get("content-length", "")
    if length.isdecimal() and int(length) > MAX_SAMPLE_BYTES:
        return SampleUnavailableError("Audible: sample is too large")
    return None
