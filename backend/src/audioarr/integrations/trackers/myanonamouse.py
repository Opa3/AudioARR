"""MyAnonamouse account access (UP-21): read the account, download a torrent with a wedge.

Searching stays with Prowlarr. This adapter is only used when a session of its own (``mam_id``)
is set, and only for two things:

* ``account()``: ``GET /jsonLoad.php?snatch_summary``, the same JSON the site and Prowlarr read.
  Ratio, bonus points, freeleech wedges, unsatisfied torrents with the limit of the class.
* ``download_torrent()``: ``GET /tor/download.php?tid=<id>``. With ``fl=1`` MyAnonamouse spends a
  freeleech wedge on the torrent, which makes it personal freeleech. That is the only way left:
  buying a personal freeleech through ``json/bonusBuy.php`` answers HTTP 410 "Not allowed via
  API" (Prowlarr issue #2673), so AudioARR never spends bonus points.

Facts from Prowlarr's ``MyAnonamouse.cs`` and other MyAnonamouse tools, checked 2026-11-19 but
not against the real site (the cloud sandbox cannot reach it):

* The session goes as cookie ``mam_id``. Sessions are locked to an IP address or an ASN; a
  request from elsewhere gets HTTP 403 or the login page (HTML) instead of JSON.
* MyAnonamouse may answer with a new ``mam_id`` in ``Set-Cookie``. From then on only the new
  one is valid, so it has to be stored (``session_id`` after a request).
* Since 2026-09-23 the counters are under ``snatch_summary``, before they were at the top level.
  Both are read.
"""

import logging
import re
from types import TracebackType
from typing import Any, Self

import httpx
from pydantic import BaseModel

from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationResponseError,
)
from audioarr.integrations.download_clients.torrent_file import info_hash_from_torrent
from audioarr.integrations.http import build_client, request
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

SYSTEM = "MyAnonamouse"
MAM_URL = "https://www.myanonamouse.net"
VIP_CLASSES = frozenset({"VIP", "Elite VIP"})
"""Classes for which VIP torrents are freeleech (as Prowlarr decides it)."""
BONUS_CAP = 99_999
"""Bonus points above this are lost."""

_SESSION_ID = re.compile(r"[A-Za-z0-9%._~+/=-]{8,4096}")
_TORRENT_ID = re.compile(r"\d{1,12}")
_SESSION_INVALID = (
    "MyAnonamouse: Die Sitzung (mam_id) ist abgelaufen, ungültig oder für eine andere Adresse "
    "angelegt. Auf MyAnonamouse unter Preferences → Security eine Sitzung für die Adresse "
    "anlegen, von der AudioARR fragt (oder über den Proxy), und hier eintragen."
)


class MamAccount(BaseModel):
    """What ``jsonLoad.php`` says about the account. ``None``: the answer did not say."""

    username: str
    uid: int | None = None
    class_name: str | None = None
    ratio: float | None = None
    """Upload divided by download. ``None`` also when nothing was downloaded yet (infinite)."""
    uploaded_bytes: int | None = None
    downloaded_bytes: int | None = None
    bonus_points: int | None = None
    wedges: int | None = None
    vip_until: str | None = None
    unsatisfied: int | None = None
    """Torrents that have not seeded their 72 hours yet, downloading ones included."""
    unsatisfied_limit: int | None = None
    """How many unsatisfied torrents the class allows."""
    hit_and_runs: int | None = None
    """Not seeding and past the deadline (``inactHnr``)."""

    @property
    def is_vip(self) -> bool:
        return self.class_name in VIP_CLASSES

    @property
    def ratio_infinite(self) -> bool:
        return self.downloaded_bytes == 0


class MyAnonamouseClient:
    """The account behind one ``mam_id`` session."""

    name = SYSTEM

    def __init__(
        self,
        session_id: str,
        *,
        base_url: str = MAM_URL,
        proxy: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        session_id = session_id.strip()
        if not _SESSION_ID.fullmatch(session_id):
            raise ValueError("Not a MyAnonamouse session id")
        register_secret(session_id)
        self._session_id = session_id
        self._client = build_client(
            base_url,
            headers={
                "Accept": "application/json, text/plain, */*",
                "Origin": MAM_URL,
                "Referer": f"{MAM_URL}/",
            },
            transport=transport,
            proxy=proxy,
        )

    @property
    def session_id(self) -> str:
        """The session to use from now on: MyAnonamouse may have sent a new one."""
        return self._session_id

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

    async def test(self) -> ConnectionTestResult:
        try:
            account = await self.account()
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        parts = [f'{SYSTEM}: angemeldet als "{account.username}"']
        if account.class_name:
            parts.append(f"Klasse {account.class_name}")
        if account.unsatisfied is not None and account.unsatisfied_limit is not None:
            parts.append(f"{account.unsatisfied} von {account.unsatisfied_limit} unbefriedigt")
        if account.wedges is not None:
            parts.append(f"{account.wedges} Wedges")
        return ConnectionTestResult(ok=True, message=", ".join(parts))

    async def account(self) -> MamAccount:
        response = await self._get("/jsonLoad.php", params={"snatch_summary": ""})
        try:
            payload = response.json()
        except ValueError:
            # The login page instead of JSON: the session is not valid here.
            raise IntegrationAuthError(_SESSION_INVALID) from None
        return parse_account(payload)

    async def download_torrent(self, torrent_id: str, *, wedge: bool) -> bytes:
        """The torrent file. ``wedge``: spend a freeleech wedge on it (personal freeleech)."""
        if not _TORRENT_ID.fullmatch(torrent_id):
            raise ValueError("Not a MyAnonamouse torrent id")
        params = {"tid": torrent_id}
        if wedge:
            params["fl"] = "1"
        response = await self._get("/tor/download.php", params=params)
        content = response.content
        if content.lstrip()[:1] == b"<":
            raise IntegrationAuthError(_SESSION_INVALID)
        try:
            info_hash_from_torrent(content)
        except ValueError:
            raise IntegrationResponseError(f"{SYSTEM}: keine gültige Torrent-Datei") from None
        return content

    async def _get(self, path: str, *, params: dict[str, str]) -> httpx.Response:
        try:
            response = await request(
                self._client,
                "GET",
                path,
                system=SYSTEM,
                params=params,
                headers={"Cookie": f"mam_id={self._session_id}"},
            )
        except IntegrationAuthError as exc:
            raise IntegrationAuthError(_SESSION_INVALID, status_code=exc.status_code) from exc
        renewed = response.cookies.get("mam_id")
        # The client keeps no cookies of its own: the session goes as header, always the newest.
        self._client.cookies.clear()
        if renewed and renewed != self._session_id and _SESSION_ID.fullmatch(renewed):
            register_secret(renewed)
            self._session_id = renewed
            logger.info("MyAnonamouse sent a new session id")
        return response


def parse_account(payload: Any) -> MamAccount:
    """Read the answer of ``jsonLoad.php?snatch_summary``, old and new shape."""
    if not isinstance(payload, dict) or not payload.get("username"):
        raise IntegrationAuthError(_SESSION_INVALID)
    summary = payload.get("snatch_summary")
    if not isinstance(summary, dict):
        summary = {}

    def group(name: str) -> dict[str, Any] | None:
        value = summary.get(name, payload.get(name))
        return value if isinstance(value, dict) else None

    def count(name: str) -> int | None:
        found = group(name)
        return _int(found.get("count")) if found else None

    unsat = group("unsat")
    unsatisfied = _int(unsat.get("count")) if unsat else None
    if unsatisfied is None:
        parts = [count(name) for name in ("leeching", "seedUnsat", "inactUnsat")]
        known = [part for part in parts if part is not None]
        unsatisfied = sum(known) if known else None

    uploaded = _int(payload.get("uploaded_bytes"))
    downloaded = _int(payload.get("downloaded_bytes"))
    if uploaded is not None and downloaded:
        ratio: float | None = round(uploaded / downloaded, 3)
    elif downloaded == 0:
        ratio = None
    else:
        ratio = _float(payload.get("ratio"))
    return MamAccount(
        username=str(payload["username"]),
        uid=_int(payload.get("uid")),
        class_name=str(payload["classname"]) if payload.get("classname") else None,
        ratio=ratio,
        uploaded_bytes=uploaded,
        downloaded_bytes=downloaded,
        bonus_points=_int(payload.get("seedbonus")),
        wedges=_int(payload.get("wedges")),
        vip_until=str(payload["vip_until"]) if payload.get("vip_until") else None,
        unsatisfied=unsatisfied,
        unsatisfied_limit=_int(unsat.get("limit")) if unsat else None,
        hit_and_runs=count("inactHnr"),
    )


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        return int(cleaned) if cleaned.isdigit() else None
    return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "").strip())
        except ValueError:
            return None
    return None
