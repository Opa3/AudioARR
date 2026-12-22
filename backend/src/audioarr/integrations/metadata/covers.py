"""Download a cover image for the import. The import itself never goes online."""

import logging

import httpx

from audioarr.integrations.http import build_client

logger = logging.getLogger(__name__)

MAX_COVER_BYTES = 10 * 1024 * 1024
"""Audible covers are well below 1 MB. Anything this large is not a cover."""


async def fetch_cover(
    url: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> bytes | None:
    """The image behind ``url``, or ``None``.

    Only https, only image responses, at most ``MAX_COVER_BYTES``. A missing cover is no
    reason to stop an import, so every failure ends in ``None`` and a log line.
    """
    if not url.startswith("https://"):
        return None
    try:
        async with (
            build_client("", transport=transport) as client,
            client.stream("GET", url) as response,
        ):
            content_type = response.headers.get("content-type", "")
            if response.status_code != 200 or not content_type.startswith("image/"):
                logger.info("No cover from %s (%s)", url, response.status_code)
                return None
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > MAX_COVER_BYTES:
                    logger.info("Cover from %s is too large", url)
                    return None
            return bytes(data)
    except httpx.HTTPError as exc:
        logger.info("No cover from %s: %s", url, exc.__class__.__name__)
        return None
