"""Reads public web pages for the research of the AI features (UP-11).

A page address can come from a search result that someone else controls, so the fetcher only
goes to the public internet:

- only ``http`` and ``https`` on the default ports, no user name or password in the address;
- the host name is resolved first and every address must be public (no loopback, private,
  link-local, carrier-grade NAT, multicast or reserved ranges). The request then goes to the
  checked address itself, so a second DNS answer cannot point it elsewhere;
- redirects are followed by hand, at most ``MAX_REDIRECTS``, and each target is checked the
  same way;
- only HTML and plain text, at most ``MAX_BYTES``, within ``TOTAL_TIMEOUT`` seconds.

The result is plain text without scripts, styles and navigation, cut to ``max_chars``.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from html import unescape
from html.parser import HTMLParser
from types import TracebackType
from typing import Self
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from audioarr.integrations.base import (
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    IntegrationUnavailableError,
)
from audioarr.integrations.http import USER_AGENT, retry_after_header
from audioarr.integrations.websearch.base import WebPage

SYSTEM = "Web page"
MAX_REDIRECTS = 3
MAX_BYTES = 1_000_000
TOTAL_TIMEOUT = 20.0
TIMEOUT = httpx.Timeout(15.0, connect=5.0)
PORTS = {"http": 80, "https": 443}
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

type Resolver = Callable[[str, int], Awaitable[list[str]]]
"""Host name and port to IP addresses. Replaceable for tests."""


class PageRefusedError(IntegrationError):
    """The address is not allowed (not public, wrong scheme or port, not a text page)."""


async def resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def is_public(address: str) -> bool:
    """Whether an IP address belongs to the public internet."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            ip = mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


class PageReader:
    """Implements ``PageFetcher``."""

    def __init__(
        self,
        *,
        resolver: Resolver = resolve,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._resolve = resolver
        self._client = httpx.AsyncClient(
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
                "Accept-Language": "de,en;q=0.8",
            },
            timeout=TIMEOUT,
            transport=transport,
            follow_redirects=False,
            # A pooled TLS connection to one address must not serve another host name.
            limits=httpx.Limits(max_keepalive_connections=0),
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(self, url: str, *, max_chars: int = 12_000) -> WebPage:
        try:
            async with asyncio.timeout(TOTAL_TIMEOUT):
                final_url, content_type, body, cut = await self._get(url)
        except TimeoutError as exc:
            raise IntegrationUnavailableError(f"{SYSTEM}: hat zu lange gebraucht") from exc
        text = _decode(body, content_type)
        if _media_type(content_type) == "text/plain":
            title, content = "", _plain(text)
        else:
            title, content = html_to_text(text)
        truncated = cut or len(content) > max_chars
        return WebPage(
            url=final_url,
            title=title or final_url,
            text=_cut(content, max_chars),
            truncated=truncated,
        )

    async def _get(self, url: str) -> tuple[str, str, bytes, bool]:
        """Address after redirects, media type, body (at most ``MAX_BYTES``), whether it was cut."""
        for _ in range(MAX_REDIRECTS + 1):
            target, headers, extensions = await self._pinned(url)
            send = self._client.build_request("GET", target, headers=headers, extensions=extensions)
            try:
                response = await self._client.send(send, stream=True)
            except httpx.TimeoutException as exc:
                raise IntegrationUnavailableError(
                    f"{SYSTEM}: keine Antwort (Zeitüberschreitung)"
                ) from exc
            except httpx.TransportError as exc:
                raise IntegrationUnavailableError(f"{SYSTEM}: nicht erreichbar") from exc
            try:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise IntegrationResponseError(f"{SYSTEM}: Weiterleitung ohne Ziel")
                    url = urljoin(url, location)
                    continue
                _check(response)
                content_type = _media_type(response.headers.get("content-type"))
                if content_type not in TEXT_TYPES:
                    raise PageRefusedError(
                        f"{SYSTEM}: not a text page ({content_type or 'no type'})"
                    )
                body, cut = await _read(response)
                return url, response.headers.get("content-type", ""), body, cut
            finally:
                await response.aclose()
        raise IntegrationResponseError(f"{SYSTEM}: mehr als {MAX_REDIRECTS} Weiterleitungen")

    async def _pinned(self, url: str) -> tuple[str, dict[str, str], dict[str, str]]:
        """The address with its host replaced by the checked IP, plus Host header and TLS name."""
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in PORTS:
            raise PageRefusedError(f"{SYSTEM}: only http and https addresses")
        if parts.username or parts.password:
            raise PageRefusedError(f"{SYSTEM}: addresses with a login are not read")
        try:
            port = parts.port or PORTS[scheme]
        except ValueError as exc:
            raise PageRefusedError(f"{SYSTEM}: invalid address") from exc
        host = parts.hostname
        if not host or port != PORTS[scheme]:
            raise PageRefusedError(f"{SYSTEM}: only addresses on the default ports")
        try:
            addresses = [host] if _is_ip(host) else await self._resolve(host, port)
        except OSError as exc:
            raise IntegrationUnavailableError(f"{SYSTEM}: Rechnername nicht gefunden") from exc
        if not addresses or not all(is_public(address) for address in addresses):
            raise PageRefusedError(f"{SYSTEM}: address in a local or reserved network")
        address = addresses[0]
        netloc = f"[{address}]:{port}" if ":" in address else f"{address}:{port}"
        target = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
        extensions = {"sni_hostname": host} if scheme == "https" else {}
        return target, {"Host": host}, extensions


def _check(response: httpx.Response) -> None:
    status = response.status_code
    if status == 429:
        raise IntegrationRateLimitError(
            f"{SYSTEM}: zu viele Anfragen (HTTP 429)",
            status_code=status,
            retry_after=retry_after_header(response.headers.get("retry-after")),
        )
    if status >= 500:
        raise IntegrationUnavailableError(
            f"{SYSTEM}: Serverfehler (HTTP {status})", status_code=status
        )
    if status >= 300:
        raise IntegrationResponseError(f"{SYSTEM}: HTTP {status}", status_code=status)


async def _read(response: httpx.Response) -> tuple[bytes, bool]:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            return bytes(body[:MAX_BYTES]), True
    return bytes(body), False


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _media_type(header: str | None) -> str:
    return (header or "").split(";", 1)[0].strip().lower()


_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?([\w.:-]+)""", re.IGNORECASE)


def _decode(body: bytes, content_type: str) -> str:
    charset = None
    match = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type, re.IGNORECASE)
    if match:
        charset = match.group(1)
    else:
        meta = _META_CHARSET.search(body[:4096])
        if meta:
            charset = meta.group(1).decode("ascii", "ignore")
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


# --- HTML to text ---------------------------------------------------------------------------

SKIPPED = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "iframe",
        "object",
        "canvas",
        "nav",
        "footer",
        "aside",
        "form",
        "button",
        "select",
        "dialog",
    }
)
BLOCKS = frozenset(
    {
        "address",
        "article",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tr",
        "ul",
    }
)
CELLS = frozenset({"td", "th"})
VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title: list[str] = []
        self._skip: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip:
            if tag == self._skip[-1] and tag not in VOID:
                self._skip.append(tag)
            return
        if tag in SKIPPED or any(name == "hidden" for name, _ in attrs):
            if tag not in VOID:
                self._skip.append(tag)
            return
        if tag == "title":
            self._in_title = True
        elif tag in BLOCKS:
            self.parts.append("\n")
        elif tag in CELLS:
            self.parts.append(" | ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._skip and tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._skip:
            if tag == self._skip[-1]:
                self._skip.pop()
            return
        if tag == "title":
            self._in_title = False
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        (self.title if self._in_title else self.parts).append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """Title and readable text of an HTML page."""
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    title = " ".join(unescape("".join(parser.title)).split())
    return title, _plain("".join(parser.parts))


def _plain(text: str) -> str:
    """Whitespace collapsed within lines, no empty lines."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _cut(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    space = cut.rfind(" ")
    if space > max_chars * 0.8:
        cut = cut[:space]
    return cut.rstrip() + " …"
