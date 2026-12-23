"""Prowlarr adapter.

Connection test and indexer list use Prowlarr's JSON API. Searching uses the Torznab feed of
each indexer (``/api/v1/indexer/{id}/newznab``), the same endpoint Sonarr and Radarr use.
Unlike the JSON search (``/api/v1/search``) it carries the author, the book title and the
download factor, so freeleech can be told for MyAnonamouse.

AudioARR searches MyAnonamouse only, and only one of its indexers in Prowlarr: the one chosen in
the settings, else the one with the best priority. Several MAM entries (VIP, freeleech, ...)
would ask the same tracker several times, and other trackers are not wanted.

With ``usenet`` switched on (AP-048) it also asks every enabled Usenet indexer of Prowlarr that
offers audio. Their hits carry ``protocol = usenet`` and are downloaded with SABnzbd; the
download link then points to an NZB file. MyAnonamouse files every audiobook under
Audio/Audiobook (3030), so that is the one category asked there. Usenet indexers also file
them under Audio/Other, Audio/Lossless, Audio/MP3 or just Audio, and Prowlarr only returns hits
of the categories asked for: Usenet indexers are asked for all of Audio (3000), and a hit there
is dropped only for Audio/Video (music videos).

The API key is sent as ``X-Api-Key`` header and never as part of a URL. Download links in the
results are Prowlarr proxy links and do contain the key: treat them like a credential.

Prowlarr answers a search with HTTP 429 when it has the indexer disabled after failures (its own
backoff: 1 min, 5, 15, 30 min, 1 h, 3, 6, 12, 24 h, one step more per failure) or when a query
limit set in Prowlarr is reached. The reason is in the error document of the answer; the
messages built from it are German because they are shown as they are.
"""

import logging
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import Any, Literal, Self
from xml.etree import ElementTree

import httpx

from audioarr.core.types import Language
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationError,
    IntegrationRateLimitError,
    IntegrationResponseError,
    ServiceMessage,
)
from audioarr.integrations.http import build_client, request, request_json
from audioarr.integrations.indexers.base import DownloadProtocol, IndexerInfo, ReleaseCandidate
from audioarr.logging import redact, register_secret

logger = logging.getLogger(__name__)

SYSTEM = "Prowlarr"
AUDIOBOOK_CATEGORY = 3030
"""Newznab standard category "Audio/Audiobook"."""
AUDIO_CATEGORY = 3000
"""Newznab standard category "Audio". Prowlarr adds its subcategories to a search for it."""
AUDIO_VIDEO_CATEGORY = 3020
"""Newznab standard category "Audio/Video": music videos, never an audiobook."""
BOOK_CATEGORY = 7000
"""Newznab standard category "Books". Prowlarr adds its subcategories to a search for it."""
_NOT_EBOOKS = frozenset({7010, 7030})
"""Books/Mags and Books/Comics: neither is a book to read."""

_TORZNAB = "{http://torznab.com/schemas/2015/feed}"
_NEWZNAB = "{http://www.newznab.com/DTD/2010/feeds/attributes/}"
_MAM_DEFINITION = "myanonamouse"
_MAM_TITLE_GROUP = re.compile(r"\s*\[(?P<content>[^\[\]]*)\]\s*$")
_MAM_TORRENT_ID = re.compile(r"/t/(\d+)/?$")
_MAM_LANGUAGES = {"GER": Language.DE, "ENG": Language.EN}
_RECENT_FAILURES = re.compile(r"due to recent failures", re.IGNORECASE)
_QUERY_LIMIT = re.compile(
    r"Query Limit of (?P<limit>\d+) in last (?P<hours>\d+) hour", re.IGNORECASE
)
_HEALTH_LEVELS: dict[str, Literal["notice", "warning", "error"]] = {
    "notice": "notice",
    "warning": "warning",
    "error": "error",
}
"""What Prowlarr calls the severity of a health line. ``ok`` has no line to show."""
_FILETYPES = {
    "M4B",
    "M4A",
    "MP3",
    "FLAC",
    "OPUS",
    "OGG",
    "AAC",
    "WMA",
    "WAV",
    "EPUB",
    "MOBI",
    "AZW3",
    "PDF",
}


class ProwlarrIndexer:
    """Implements ``Indexer`` for one Prowlarr instance."""

    name = SYSTEM

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        indexer_id: str = "",
        usenet: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """``indexer_id`` is the MyAnonamouse indexer to search; empty means the best priority.
        ``usenet``: search the Usenet indexers as well."""
        register_secret(api_key)
        self._indexer_id = indexer_id.strip()
        self._usenet = usenet
        self._client = build_client(base_url, headers={"X-Api-Key": api_key}, transport=transport)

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
        version: str | None = None
        try:
            status = await request_json(self._client, "GET", "/api/v1/system/status", system=SYSTEM)
            # Lidarr and Readarr answer on the same path, so the name has to match as well.
            if not isinstance(status, dict) or status.get("appName") != "Prowlarr":
                return ConnectionTestResult(
                    ok=False, message=f"{SYSTEM}: die Adresse antwortet, aber es ist nicht Prowlarr"
                )
            version = str(status["version"]) if status.get("version") else None
            indexers = await self.list_indexers()
            usenet = usenet_indexers(indexers) if self._usenet else []
            try:
                chosen: IndexerInfo | None = choose_indexer(indexers, self._indexer_id)
            except IntegrationResponseError:
                if not usenet:
                    raise
                chosen = None
            disabled_till = await self.disabled_till(chosen) if chosen is not None else None
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc), version=version)
        if chosen is not None and disabled_till is not None:
            return ConnectionTestResult(
                ok=False,
                message=blocked_message(
                    chosen.name,
                    "due to recent failures",
                    disabled_till - datetime.now(UTC),
                    cause=await self.failure_cause(chosen),
                ),
                version=version,
            )
        if chosen is not None:
            message = f'{SYSTEM}: sucht bei MyAnonamouse über "{chosen.name}"'
        else:
            message = f"{SYSTEM}: kein MyAnonamouse-Indexer, sucht nur im Usenet"
        if self._usenet:
            names = ", ".join(f'"{indexer.name}"' for indexer in usenet)
            message += (
                f", Usenet über {names}" if usenet else ", kein Usenet-Indexer bietet Hörbücher"
            )
        return ConnectionTestResult(ok=True, message=message, version=version)

    async def disabled_till(self, indexer: IndexerInfo) -> datetime | None:
        """Until when Prowlarr has ``indexer`` disabled after failures. ``None``: not disabled.

        Reads Prowlarr's indexer status, which asks no tracker. Older Prowlarr versions without
        that endpoint count as "not disabled": the search then says so itself.
        """
        try:
            payload = await request_json(
                self._client, "GET", "/api/v1/indexerstatus", system=SYSTEM
            )
        except IntegrationError:
            return None
        if not isinstance(payload, list):
            return None
        now = datetime.now(UTC)
        for entry in payload:
            if not isinstance(entry, dict) or str(entry.get("indexerId")) != indexer.id:
                continue
            till = _iso_date(entry.get("disabledTill"))
            if till is not None and till > now:
                return till
        return None

    async def failure_cause(self, indexer: IndexerInfo) -> str | None:
        """Why searches on ``indexer`` failed, from the newest warning in Prowlarr's log.

        ``None`` if the log does not say (log database switched off, unknown failure).
        """
        try:
            payload = await request_json(
                self._client,
                "GET",
                "/api/v1/log",
                system=SYSTEM,
                params={
                    "page": "1",
                    "pageSize": "100",
                    "sortKey": "time",
                    "sortDirection": "descending",
                    "level": "warn",
                },
            )
        except IntegrationError:
            return None
        records = payload.get("records") if isinstance(payload, dict) else None
        return failure_cause(records if isinstance(records, list) else [], indexer)

    async def health(self) -> list[ServiceMessage]:
        """The lines of Prowlarr's own health check (System → Status), in its words.

        Prowlarr lists only what is wrong; an entry of type ``ok`` is left out.
        """
        payload = await request_json(self._client, "GET", "/api/v1/health", system=SYSTEM)
        if not isinstance(payload, list):
            raise IntegrationResponseError(f"{SYSTEM}: the health check is not a list")
        return [
            ServiceMessage(
                level=level,
                message=redact(" ".join(str(entry.get("message") or "").split()))[:500],
                wiki_url=str(entry.get("wikiUrl") or "").strip() or None,
            )
            for entry in payload
            if isinstance(entry, dict)
            and (level := _HEALTH_LEVELS.get(str(entry.get("type") or "").lower())) is not None
            and str(entry.get("message") or "").strip()
        ]

    async def list_indexers(self) -> list[IndexerInfo]:
        payload = await request_json(self._client, "GET", "/api/v1/indexer", system=SYSTEM)
        if not isinstance(payload, list):
            raise IntegrationResponseError(f"{SYSTEM}: unerwartete Indexer-Liste")
        return [_parse_indexer(raw) for raw in payload]

    async def search(
        self,
        query: str,
        *,
        indexer_ids: list[str] | None = None,
        limit: int = 100,
    ) -> list[ReleaseCandidate]:
        indexers = await self._select_indexers(indexer_ids)
        limit = max(limit, 1)

        results: list[ReleaseCandidate] = []
        errors: list[IntegrationError] = []
        # One after the other on purpose: trackers such as MyAnonamouse limit request rates.
        for indexer in indexers:
            try:
                results.extend(await self._search_indexer(indexer, query, limit))
            except IntegrationError as exc:
                errors.append(exc)
                logger.warning("Search on indexer %s failed: %s", indexer.name, exc)
        if errors and len(errors) == len(indexers):
            raise errors[0]
        return results

    async def search_ebooks(self, query: str, *, limit: int = 100) -> list[ReleaseCandidate]:
        indexers = ebook_plan(await self.list_indexers(), self._indexer_id, usenet=self._usenet)
        if not indexers:
            raise IntegrationResponseError(f"{SYSTEM}: kein aktiver Indexer bietet E-Books")
        limit = max(limit, 1)
        results: list[ReleaseCandidate] = []
        errors: list[IntegrationError] = []
        for indexer in indexers:
            try:
                results.extend(await self._search_indexer(indexer, query, limit, ebooks=True))
            except IntegrationError as exc:
                errors.append(exc)
                logger.warning("E-book search on indexer %s failed: %s", indexer.name, exc)
        if errors and len(errors) == len(indexers):
            raise errors[0]
        return results

    async def _select_indexers(self, indexer_ids: list[str] | None) -> list[IndexerInfo]:
        known = {indexer.id: indexer for indexer in await self.list_indexers()}
        if indexer_ids is None:
            return search_plan(known.values(), self._indexer_id, usenet=self._usenet)
        missing = [indexer_id for indexer_id in indexer_ids if indexer_id not in known]
        if missing:
            raise IntegrationResponseError(f"{SYSTEM}: unbekannte Indexer-ID {', '.join(missing)}")
        return [known[indexer_id] for indexer_id in dict.fromkeys(indexer_ids)]

    async def _search_indexer(
        self, indexer: IndexerInfo, query: str, limit: int, *, ebooks: bool = False
    ) -> list[ReleaseCandidate]:
        usenet = indexer.protocol == DownloadProtocol.USENET.value
        audio = AUDIO_CATEGORY if usenet else AUDIOBOOK_CATEGORY
        params = {
            "t": "search",
            "cat": str(BOOK_CATEGORY if ebooks else audio),
            "extended": "1",
            "limit": str(limit),
        }
        if query.strip():
            params["q"] = query.strip()

        refusal: dict[str, str | None] = {}

        def refused(response: httpx.Response, retry_after: timedelta | None) -> str:
            refusal["description"] = _error_description(response.text)
            return blocked_message(indexer.name, refusal["description"], retry_after)

        try:
            response = await request(
                self._client,
                "GET",
                f"/api/v1/indexer/{indexer.id}/newznab",
                system=SYSTEM,
                rate_limit_message=refused,
                params=params,
            )
        except IntegrationRateLimitError as exc:
            description = refusal.get("description")
            logger.warning("Prowlarr refuses searches on %s: %s", indexer.name, description)
            if not _RECENT_FAILURES.search(description or ""):
                raise
            cause = await self.failure_cause(indexer)
            if cause is None:
                raise
            raise IntegrationRateLimitError(
                blocked_message(indexer.name, description, exc.retry_after, cause=cause),
                status_code=exc.status_code,
                retry_after=exc.retry_after,
            ) from exc
        candidates = []
        for item in _parse_feed(response.text).iter("item"):
            candidate = _parse_item(item, indexer, ebooks=ebooks)
            if candidate is not None:
                candidates.append(candidate)
        return candidates[:limit]


def blocked_message(
    indexer_name: str,
    description: str | None,
    retry_after: timedelta | None,
    *,
    cause: str | None = None,
    now: datetime | None = None,
) -> str:
    """German message for a search Prowlarr refuses (HTTP 429), from its error description.

    ``cause``: why the searches failed (``failure_cause``), for a block after failures.
    """
    now = now or datetime.now(UTC)
    until = _local_time(now + retry_after, now) if retry_after else None
    limit = _QUERY_LIMIT.search(description or "")
    if limit is not None:
        text = (
            f"In Prowlarr ist die Suchgrenze für {indexer_name} erreicht "
            f"({limit['limit']} Suchen in {limit['hours']} Std.)."
        )
        return f"{text} Wieder möglich ab {until}." if until else text
    if _RECENT_FAILURES.search(description or ""):
        when = f" bis {until}" if until else ""
        reason = (
            f"Grund laut Prowlarr: {cause}" if cause else "Den Grund zeigt das Log von Prowlarr."
        )
        return (
            f"Prowlarr hat {indexer_name}{when} gesperrt, weil die letzten Suchen dort "
            f"fehlgeschlagen sind. {reason}"
        )
    text = f"Prowlarr lässt {indexer_name} gerade nicht suchen (HTTP 429)."
    return f"{text} Wieder möglich ab {until}." if until else text


_CAUSES = (
    (
        re.compile(r"mam_id expired or invalid|Invalid Credentials|IndexerAuthException", re.I),
        "Die Sitzung bei MyAnonamouse (mam_id) ist abgelaufen oder ungültig. Auf MyAnonamouse "
        "unter Preferences → Security eine neue Sitzung anlegen, die mam_id in Prowlarr "
        "eintragen und den Indexer dort testen.",
    ),
    (
        re.compile(r"Request Limit reached|TooManyRequests", re.I),
        "MyAnonamouse hat zu viele Anfragen gemeldet.",
    ),
    (re.compile(r"Cloudflare", re.I), "MyAnonamouse ist hinter einem Cloudflare-Schutz."),
    (
        re.compile(r"server is (currently )?unavailable|Unable to connect|timeout", re.I),
        "Prowlarr hat MyAnonamouse nicht erreicht (Netz, DNS oder Zeitüberschreitung).",
    ),
)


def failure_cause(records: list[Any], indexer: IndexerInfo) -> str | None:
    """The cause in the newest MyAnonamouse warning of Prowlarr's log (``/api/v1/log``).

    Prowlarr logs a failure with the class name as logger (``MyAnonamouse`` for every MAM
    entry); most messages also name the entry (``Invalid Credentials for <name> [...]``).
    A warning about this entry wins over one about another MAM entry.
    """
    mam = [
        record
        for record in records
        if isinstance(record, dict) and str(record.get("logger", "")).lower() == _MAM_DEFINITION
    ]
    named = [record for record in mam if _names(str(record.get("message", "")), indexer.name)]
    for record in named[:1] or mam[:1]:
        text = " ".join(
            str(record.get(key) or "") for key in ("message", "exceptionType", "exception")
        )
        for pattern, cause in _CAUSES:
            if pattern.search(text):
                return cause
    return None


def _names(message: str, name: str) -> bool:
    """Whether a Prowlarr log message is about the entry ``name`` and not one starting alike."""
    return (
        f"for {name} [" in message
        or f"for {name}." in message
        or f"[{name}]" in message
        or message.startswith(f"{name} ")
    )


def _local_time(when: datetime, now: datetime) -> str:
    """``14:05 Uhr`` today, else ``20.11. 14:05 Uhr``, in the time zone of the container."""
    local = when.astimezone()
    if local.date() == now.astimezone().date():
        return f"{local:%H:%M} Uhr"
    return f"{local:%d.%m. %H:%M} Uhr"


def _error_description(text: str) -> str | None:
    """The description of a Newznab error document, such as Prowlarr's answer to a 429."""
    if "<error" not in text or "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    try:
        root = ElementTree.fromstring(text.strip())  # noqa: S314 - documents with a DTD are refused
    except ElementTree.ParseError:
        return None
    return root.get("description") if root.tag == "error" else None


def _is_usable(indexer: IndexerInfo, protocol: DownloadProtocol = DownloadProtocol.TORRENT) -> bool:
    return indexer.enabled and indexer.protocol == protocol.value and indexer.supports_audiobooks


def is_mam(indexer: IndexerInfo) -> bool:
    return (indexer.definition or "").lower() == _MAM_DEFINITION


def ebook_plan(
    indexers: Iterable[IndexerInfo], chosen_id: str = "", *, usenet: bool = False
) -> list[IndexerInfo]:
    """The indexers an e-book search asks: one MyAnonamouse indexer (the chosen one if it
    offers e-books, else the best priority), then the Usenet indexers if switched on."""

    def offers(protocol: DownloadProtocol) -> list[IndexerInfo]:
        return sorted(
            (
                indexer
                for indexer in known
                if indexer.enabled
                and indexer.protocol == protocol.value
                and indexer.supports_ebooks
            ),
            key=lambda indexer: indexer.priority,
        )

    known = list(indexers)
    mam = [indexer for indexer in offers(DownloadProtocol.TORRENT) if is_mam(indexer)]
    chosen = [indexer for indexer in mam if indexer.id == chosen_id] or mam
    return [*chosen[:1], *(offers(DownloadProtocol.USENET) if usenet else [])]


def mam_indexers(indexers: Iterable[IndexerInfo]) -> list[IndexerInfo]:
    """The MyAnonamouse indexers AudioARR may search, best Prowlarr priority first."""
    return sorted(
        (indexer for indexer in indexers if _is_usable(indexer) and is_mam(indexer)),
        key=lambda indexer: indexer.priority,
    )


def usenet_indexers(indexers: Iterable[IndexerInfo]) -> list[IndexerInfo]:
    """The enabled Usenet indexers that offer audio, best Prowlarr priority first."""
    return sorted(
        (indexer for indexer in indexers if _is_usable(indexer, DownloadProtocol.USENET)),
        key=lambda indexer: indexer.priority,
    )


def search_plan(
    indexers: Iterable[IndexerInfo], chosen_id: str = "", *, usenet: bool = False
) -> list[IndexerInfo]:
    """The indexers one search asks: one MyAnonamouse indexer, then the Usenet indexers.

    Without a usable MyAnonamouse indexer the Usenet indexers are enough; without either the
    error of ``choose_indexer`` stands.
    """
    indexers = list(indexers)
    extra = usenet_indexers(indexers) if usenet else []
    try:
        return [choose_indexer(indexers, chosen_id), *extra]
    except IntegrationResponseError as exc:
        if not extra:
            raise
        logger.warning("Searching Usenet only: %s", exc)
        return extra


def choose_indexer(indexers: Iterable[IndexerInfo], chosen_id: str = "") -> IndexerInfo:
    """The one indexer a search asks: ``chosen_id`` if set, else the best MAM priority."""
    candidates = mam_indexers(indexers)
    if chosen_id:
        for indexer in candidates:
            if indexer.id == chosen_id:
                return indexer
        raise IntegrationResponseError(
            f"{SYSTEM}: der gewählte MyAnonamouse-Indexer {chosen_id} ist weg, abgeschaltet "
            "oder bietet keine Hörbücher"
        )
    if not candidates:
        raise IntegrationResponseError(
            f"{SYSTEM}: kein aktiver MyAnonamouse-Indexer bietet Hörbücher"
        )
    return candidates[0]


def _parse_indexer(raw: Any) -> IndexerInfo:
    if not isinstance(raw, dict) or raw.get("id") is None:
        raise IntegrationResponseError(f"{SYSTEM}: unerwarteter Indexer-Eintrag")
    indexer_id = str(raw["id"])
    definition = raw.get("definitionName")
    protocol = str(raw.get("protocol") or "torrent").lower()
    return IndexerInfo(
        id=indexer_id,
        name=str(raw.get("name") or indexer_id),
        enabled=bool(raw.get("enable", True)),
        protocol=protocol,
        definition=str(definition) if definition else None,
        supports_audiobooks=_has_audiobook_category(
            raw.get("capabilities"), usenet=protocol == DownloadProtocol.USENET.value
        ),
        supports_ebooks=_has_category(raw.get("capabilities"), _is_ebook),
        priority=_priority(raw.get("priority")),
    )


def _priority(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 25


def _has_audiobook_category(capabilities: Any, *, usenet: bool = False) -> bool:
    """Look for the audiobook category in the category tree, for a Usenet indexer for any
    audio category but Audio/Video. Unknown means "probably"."""

    def wanted(category_id: Any) -> bool:
        if usenet:
            return _is_audio(category_id) and category_id != AUDIO_VIDEO_CATEGORY
        return bool(category_id == AUDIOBOOK_CATEGORY)

    return _has_category(capabilities, wanted)


def _is_ebook(category_id: Any) -> bool:
    return (
        isinstance(category_id, int)
        and BOOK_CATEGORY <= category_id < BOOK_CATEGORY + 1000
        and category_id not in _NOT_EBOOKS
    )


def _has_category(capabilities: Any, wanted: Callable[[Any], bool]) -> bool:
    """Whether the category tree of an indexer has a wanted one. Unknown means "probably"."""
    if not isinstance(capabilities, dict) or not isinstance(capabilities.get("categories"), list):
        return True

    def contains(categories: list[Any]) -> bool:
        for category in categories:
            if not isinstance(category, dict):
                continue
            if wanted(category.get("id")):
                return True
            children = category.get("subCategories")
            if isinstance(children, list) and contains(children):
                return True
        return False

    return contains(capabilities["categories"])


def _is_audio(category_id: Any) -> bool:
    """Audio or one of its standard subcategories (3000 to 3999)."""
    return isinstance(category_id, int) and AUDIO_CATEGORY <= category_id < AUDIO_CATEGORY + 1000


def _audiobook_hit(category_ids: Iterable[int], *, usenet: bool) -> bool:
    """Whether a hit's categories allow an audiobook.

    MyAnonamouse: Audio/Audiobook. Usenet: any audio category, also Audio alone; Audio/Video is
    music videos and counts only together with another audio subcategory.
    """
    ids = set(category_ids)
    if AUDIOBOOK_CATEGORY in ids:
        return True
    if not usenet:
        return False
    audio = {category for category in ids if _is_audio(category)}
    return bool(audio - {AUDIO_CATEGORY, AUDIO_VIDEO_CATEGORY}) or audio == {AUDIO_CATEGORY}


def _parse_feed(text: str) -> ElementTree.Element:
    # Entities can only be declared in a DTD. Prowlarr never sends one, so refusing it rules
    # out entity expansion attacks without an extra dependency.
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise IntegrationResponseError(f"{SYSTEM}: das Suchergebnis ist kein gültiger Feed")
    try:
        root = ElementTree.fromstring(text)  # noqa: S314 - documents with a DTD are refused above
    except ElementTree.ParseError as exc:
        raise IntegrationResponseError(
            f"{SYSTEM}: das Suchergebnis ist kein gültiger Feed"
        ) from exc
    if root.tag == "error":
        code = root.get("code") or "?"
        raise IntegrationResponseError(f"{SYSTEM}: die Suche ist fehlgeschlagen (Fehler {code})")
    if root.tag != "rss":
        raise IntegrationResponseError(f"{SYSTEM}: das Suchergebnis ist kein gültiger Feed")
    return root


def _parse_item(
    item: ElementTree.Element, indexer: IndexerInfo, *, ebooks: bool = False
) -> ReleaseCandidate | None:
    title = _text(item, "title")
    guid = _text(item, "guid")
    if not title or not guid:
        return None

    attrs: dict[str, list[str]] = {}
    for element in item:
        if element.tag in (f"{_TORZNAB}attr", f"{_NEWZNAB}attr"):
            name, value = element.get("name"), element.get("value")
            if name and value is not None:
                attrs.setdefault(name.lower(), []).append(value)

    def attr(name: str) -> str | None:
        values = attrs.get(name)
        return values[0].strip() or None if values else None

    usenet = indexer.protocol == DownloadProtocol.USENET.value
    categories = {_int(element.text) for element in item.findall("category")}
    categories |= {_int(value) for value in attrs.get("category", [])}
    category_ids = sorted(category for category in categories if category is not None)
    if category_ids:
        if ebooks:
            if not any(_is_ebook(category) for category in category_ids):
                return None
        elif not _audiobook_hit(category_ids, usenet=usenet):
            return None

    source = item.find("prowlarrindexer")
    enclosure = item.find("enclosure")
    seeders, peers = _int(attr("seeders")), _int(attr("peers"))
    download_factor = _float(attr("downloadvolumefactor"))
    flags = sorted({value.strip().lower() for value in attrs.get("tag", []) if value.strip()})

    attributes: dict[str, Any] = {
        "author": attr("author"),
        "authors": [name.strip() for name in (attr("author") or "").split(",") if name.strip()],
        "book_title": attr("booktitle"),
        "files": _int(attr("files")),
        "info_hash": attr("infohash"),
        "minimum_ratio": _float(attr("minimumratio")),
        "minimum_seed_time_seconds": _int(attr("minimumseedtime")),
        "download_volume_factor": download_factor,
        "upload_volume_factor": _float(attr("uploadvolumefactor")),
        "flags": flags,
    }
    if is_mam(indexer):
        attributes.update(_mam_attributes(title, guid))
    if usenet:
        attributes["group"] = attr("group")
        attributes["poster"] = attr("poster")

    size = _int(_text(item, "size")) or _int(attr("size"))
    if size is None and enclosure is not None:
        size = _int(enclosure.get("length"))
    return ReleaseCandidate(
        indexer_id=(source.get("id") if source is not None else None) or indexer.id,
        indexer_name=(source.text or "").strip() if source is not None else indexer.name,
        guid=guid,
        title=title,
        size_bytes=size,
        download_url=_text(item, "link")
        or (enclosure.get("url") if enclosure is not None else None)
        or None,
        protocol=DownloadProtocol.USENET if usenet else DownloadProtocol.TORRENT,
        info_url=_text(item, "comments"),
        published_at=_date(_text(item, "pubDate")) or _date(attr("usenetdate")),
        seeders=seeders,
        leechers=max(peers - seeders, 0) if seeders is not None and peers is not None else None,
        grabs=_int(attr("grabs")),
        freeleech=download_factor == 0 or "freeleech" in flags,
        categories=category_ids,
        attributes={key: value for key, value in attributes.items() if value not in (None, [])},
    )


def _mam_attributes(title: str, guid: str) -> dict[str, Any]:
    """Read what Prowlarr appends to MyAnonamouse titles: ``... [ENG / M4B] [VIP]``."""
    result: dict[str, Any] = {"source": _MAM_DEFINITION, "vip": False}

    group = _MAM_TITLE_GROUP.search(title)
    if group and group.group("content").strip().upper() == "VIP":
        result["vip"] = True
        group = _MAM_TITLE_GROUP.search(title[: group.start()])
    if group:
        filetypes: list[str] = []
        for flag in group.group("content").split("/"):
            words = [word for word in re.split(r"[\s,]+", flag.strip()) if word]
            if words and all(word.upper() in _FILETYPES for word in words):
                filetypes.extend(word.lower() for word in words)
            elif len(words) == 1 and "language_code" not in result:
                result["language_code"] = words[0].upper()
        if filetypes:
            result["filetypes"] = filetypes
        language = _MAM_LANGUAGES.get(result.get("language_code", ""))
        if language is not None:
            result["language"] = language.value

    torrent_id = _MAM_TORRENT_ID.search(guid)
    if torrent_id:
        result["torrent_id"] = torrent_id.group(1)
    return result


def _text(item: ElementTree.Element, tag: str) -> str | None:
    value = item.findtext(tag)
    return value.strip() or None if value else None


def _int(value: str | None) -> int | None:
    try:
        return int(value.strip()) if value else None
    except ValueError:
        return None


def _float(value: str | None) -> float | None:
    try:
        return float(value.strip()) if value else None
    except ValueError:
        return None


def _iso_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
