"""Build adapters from the settings that are edited in the web UI.

This is the only place that knows which adapter belongs to which settings section, so the
connection tests in the API and the jobs build them the same way.

- The caller owns an adapter it builds and closes it (``async with build_indexer(...) as x``).
- The metadata provider is the exception: it holds a cache and rate limits that all callers
  must share, so the application keeps one instance in ``app.state.metadata``.
- ``transport`` exists for tests and is passed through to the adapter.
"""

from collections.abc import Callable, Sequence

import httpx
import httpx2
from pydantic import SecretStr

from audioarr.core.notifications.push import vapid_keys, vapid_subject
from audioarr.core.settings.schema import (
    OPENAI_COMPATIBLE_PROVIDERS,
    AiProvider,
    AiSettings,
    AppSettings,
    AudiobookshelfSettings,
    EmailSettings,
    FilmarrSettings,
    HardcoverSettings,
    HermesSettings,
    MamSettings,
    MatrixSettings,
    NtfySettings,
    OidcSettings,
    ProwlarrSettings,
    QbittorrentSettings,
    SabnzbdSettings,
    SearxngSettings,
    UpdatesSettings,
    WebhookFormat,
    WebhookSettings,
    email_list,
)
from audioarr.integrations.ai.base import AiClient
from audioarr.integrations.ai.claude import ClaudeClient
from audioarr.integrations.ai.gemini import GeminiClient
from audioarr.integrations.ai.ollama import OLLAMA_CLOUD_URL, OllamaClient
from audioarr.integrations.ai.openai_compat import PRESETS, OpenAiCompatibleClient
from audioarr.integrations.download_clients.base import DownloadClient
from audioarr.integrations.download_clients.qbittorrent import QBittorrentClient
from audioarr.integrations.download_clients.sabnzbd import SabnzbdClient
from audioarr.integrations.filmarr.client import FilmarrClient
from audioarr.integrations.github.releases import REPOSITORY, GithubReleases
from audioarr.integrations.identity.oidc import OidcProvider
from audioarr.integrations.indexers.base import DownloadProtocol, Indexer
from audioarr.integrations.indexers.prowlarr import ProwlarrIndexer
from audioarr.integrations.library.audiobookshelf import AudiobookshelfTarget
from audioarr.integrations.library.base import (
    LibraryAccess,
    LibraryAccounts,
    LibraryTags,
    LibraryTarget,
    LibraryTools,
)
from audioarr.integrations.metadata.audnexus import AudibleRegion, AudnexusProvider
from audioarr.integrations.metadata.books import BookDatabase
from audioarr.integrations.metadata.cache import TTLCache
from audioarr.integrations.metadata.dnb import DnbClient
from audioarr.integrations.metadata.fallback import WithLibraryFallback
from audioarr.integrations.metadata.hardcover import HardcoverClient, shared_limiter
from audioarr.integrations.metadata.ratelimit import RateLimiter
from audioarr.integrations.notify.base import Mailer, Notifier
from audioarr.integrations.notify.hermes import HermesWebhook
from audioarr.integrations.notify.matrix import MatrixNotifier
from audioarr.integrations.notify.ntfy import NtfyNotifier
from audioarr.integrations.notify.smtp import EmailNotifier, SmtpMailer
from audioarr.integrations.notify.webhook import WebhookNotifier
from audioarr.integrations.notify.webpush import WebPushSender
from audioarr.integrations.trackers.myanonamouse import MyAnonamouseClient
from audioarr.integrations.websearch.base import PageFetcher, WebSearch
from audioarr.integrations.websearch.pages import PageReader, Resolver, resolve
from audioarr.integrations.websearch.searxng import SearxngClient


class NotConfiguredError(Exception):
    """A service is needed, but its settings are incomplete.

    ``missing`` names the settings fields (``url``, ``api_key``, ...), never their values.
    """

    def __init__(self, service: str, missing: Sequence[str]) -> None:
        self.service = service
        self.missing = tuple(missing)
        super().__init__(f"{service} ist nicht eingerichtet, es fehlt: {', '.join(self.missing)}")


def build_indexer(
    settings: ProwlarrSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> ProwlarrIndexer:
    missing = [
        name for name, value in (("url", settings.url), ("api_key", settings.api_key)) if not value
    ]
    if missing or settings.api_key is None:
        raise NotConfiguredError("Prowlarr", missing)
    return ProwlarrIndexer(
        settings.url,
        settings.api_key.get_secret_value(),
        indexer_id=settings.indexer_id,
        usenet=settings.usenet,
        transport=transport,
    )


def search_settings(settings: AppSettings) -> ProwlarrSettings:
    """Prowlarr as searches use it: Usenet only while SABnzbd is set up (AP-048).

    A Usenet hit without a Usenet client could never be downloaded, and as the best hit it
    would keep a torrent from being picked.
    """
    if settings.prowlarr.usenet and not settings.sabnzbd.configured():
        return settings.prowlarr.model_copy(update={"usenet": False})
    return settings.prowlarr


def usenet_active(settings: AppSettings) -> bool:
    """Usenet indexers are searched and their hits can be downloaded."""
    return search_settings(settings).usenet


def build_download_client(
    settings: QbittorrentSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> QBittorrentClient:
    """qBittorrent with the API key if one is set, else with username and password.

    Without any credentials the client sends no login: qBittorrent can be set to trust the
    address of AudioARR.
    """
    if not settings.url:
        raise NotConfiguredError("qBittorrent", ["url"])
    if not settings.category:
        raise NotConfiguredError("qBittorrent", ["category"])
    if settings.api_key is not None:
        return QBittorrentClient(
            settings.url, api_key=settings.api_key.get_secret_value(), transport=transport
        )
    if settings.username:
        if settings.password is None:
            raise NotConfiguredError("qBittorrent", ["password"])
        return QBittorrentClient(
            settings.url,
            username=settings.username,
            password=settings.password.get_secret_value(),
            transport=transport,
        )
    return QBittorrentClient(settings.url, transport=transport)


def build_mam_client(
    settings: MamSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> MyAnonamouseClient:
    """The MyAnonamouse account behind the session of AudioARR (UP-21)."""
    if settings.session_id is None:
        raise NotConfiguredError("MyAnonamouse", ["session_id"])
    try:
        return MyAnonamouseClient(
            settings.session_id.get_secret_value(),
            proxy=settings.proxy_url or None,
            transport=transport,
        )
    except ValueError:
        raise NotConfiguredError("MyAnonamouse", ["session_id"]) from None


def build_usenet_client(
    settings: SabnzbdSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> SabnzbdClient:
    missing = [
        name
        for name, value in (
            ("url", settings.url),
            ("api_key", settings.api_key),
            ("category", settings.category),
        )
        if not value
    ]
    if missing or settings.api_key is None:
        raise NotConfiguredError("SABnzbd", missing)
    return SabnzbdClient(settings.url, settings.api_key.get_secret_value(), transport=transport)


def download_client_for(
    adapters: "Adapters", settings: AppSettings, protocol: DownloadProtocol
) -> tuple[DownloadClient, QbittorrentSettings | SabnzbdSettings]:
    """The download client for releases of ``protocol`` and the settings it is used with."""
    if protocol is DownloadProtocol.USENET:
        return adapters.usenet_client(settings.sabnzbd), settings.sabnzbd
    return adapters.download_client(settings.qbittorrent), settings.qbittorrent


def build_library_target(
    settings: AudiobookshelfSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> AudiobookshelfTarget:
    missing = [
        name for name, value in (("url", settings.url), ("token", settings.token)) if not value
    ]
    if missing or settings.token is None:
        raise NotConfiguredError("Audiobookshelf", missing)
    return AudiobookshelfTarget(
        settings.url, settings.token.get_secret_value(), transport=transport
    )


def abs_credentials(settings: AudiobookshelfSettings) -> tuple[str, str] | None:
    """Address and token for Audiobookshelf's socket (``abs_events``), ``None`` if not set."""
    if not settings.url or settings.token is None:
        return None
    token = settings.token.get_secret_value().strip()
    return (settings.url, token) if token else None


def build_hardcover(
    settings: HardcoverSettings,
    *,
    limiter: RateLimiter | None = None,
    cache: TTLCache | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HardcoverClient:
    """Hardcover with the token from the settings. Whether it is switched on is the caller's
    business: the connection test works without."""
    if settings.token is None or not settings.token.get_secret_value().strip():
        raise NotConfiguredError("Hardcover", ["token"])
    return HardcoverClient(
        settings.token.get_secret_value(), limiter=limiter, cache=cache, transport=transport
    )


def build_filmarr(
    settings: FilmarrSettings,
    *,
    timeout: httpx.Timeout | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FilmarrClient:
    """Filmarr with its API key (``docs/filmarr.md``)."""
    if not settings.url or settings.api_key is None:
        missing = [name for name in ("url", "api_key") if not getattr(settings, name)]
        raise NotConfiguredError("Filmarr", missing)
    return FilmarrClient(
        settings.url,
        settings.api_key.get_secret_value(),
        link_url=settings.link_url,
        timeout=timeout,
        transport=transport,
    )


def build_releases(
    settings: UpdatesSettings,
    *,
    timeout: httpx.Timeout | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> GithubReleases:
    """The releases of AudioARR on GitHub, read with the token if there is one
    (``docs/updates.md``). Works without a token for a public repository."""
    return GithubReleases(
        REPOSITORY,
        settings.github_token.get_secret_value() if settings.github_token else None,
        timeout=timeout,
        transport=transport,
    )


def build_metadata_provider(
    *, transport: httpx.AsyncBaseTransport | None = None
) -> AudnexusProvider:
    """Audible for DE and US. Needs no settings; the application keeps one instance."""
    return AudnexusProvider(regions=(AudibleRegion.DE, AudibleRegion.US), transport=transport)


def with_library_fallback(
    primary: AudnexusProvider,
    audiobookshelf: Callable[[], AudiobookshelfSettings],
    adapters: Callable[[], "Adapters"],
) -> WithLibraryFallback:
    """``primary``, and the search of Audiobookshelf when it fails (AP-033).

    Settings and adapters are read at the moment of the fallback, so changed settings apply
    and tests can swap the adapters. Without Audiobookshelf settings there is no fallback.
    """

    def library() -> LibraryTarget | None:
        try:
            return adapters().library_target(audiobookshelf())
        except NotConfiguredError:
            return None

    return WithLibraryFallback(primary, library)


def build_ai_client(
    settings: AiSettings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    claude_transport: httpx2.AsyncBaseTransport | None = None,
) -> OllamaClient | ClaudeClient | GeminiClient | OpenAiCompatibleClient:
    """The language model chosen in ``provider``. Built per use, so changes apply at once.

    The Claude adapter speaks through the Anthropic SDK, which uses ``httpx2``; tests pass its
    transport as ``claude_transport``.
    """
    if settings.provider is AiProvider.OLLAMA:
        if not settings.ollama_url:
            raise NotConfiguredError("Ollama", ["ollama_url"])
        return OllamaClient(
            settings.ollama_url,
            model=settings.ollama_model,
            api_key=(
                settings.ollama_api_key.get_secret_value() if settings.ollama_api_key else None
            ),
            transport=transport,
        )
    if settings.provider is AiProvider.OLLAMA_CLOUD:
        if settings.ollama_cloud_api_key is None:
            raise NotConfiguredError("Ollama Cloud", ["ollama_cloud_api_key"])
        return OllamaClient(
            OLLAMA_CLOUD_URL,
            model=settings.ollama_cloud_model,
            api_key=settings.ollama_cloud_api_key.get_secret_value(),
            cloud=True,
            transport=transport,
        )
    if settings.provider is AiProvider.ANTHROPIC:
        if settings.anthropic_api_key is None:
            raise NotConfiguredError("Claude API", ["anthropic_api_key"])
        return ClaudeClient(
            settings.anthropic_api_key.get_secret_value(),
            model=settings.anthropic_model,
            transport=claude_transport,
            max_retries=0 if claude_transport is not None else 2,
        )
    if settings.provider is AiProvider.GEMINI:
        if settings.gemini_api_key is None:
            raise NotConfiguredError("Google AI Studio", ["gemini_api_key"])
        return GeminiClient(
            settings.gemini_api_key.get_secret_value(),
            model=settings.gemini_model,
            transport=transport,
        )
    if settings.provider in OPENAI_COMPATIBLE_PROVIDERS:
        return _openai_compatible(settings, transport)
    raise NotConfiguredError("AI", ["provider"])


def _openai_compatible(
    settings: AiSettings, transport: httpx.AsyncBaseTransport | None
) -> OpenAiCompatibleClient:
    """DeepSeek, Kimi, OpenRouter, ...: fields ``{provider}_api_key`` and ``{provider}_model``."""
    name = settings.provider.value
    preset = PRESETS[name]
    key: SecretStr | None = getattr(settings, f"{name}_api_key")
    url = ""
    if settings.provider is AiProvider.OPENAI_COMPATIBLE:
        url = settings.openai_compatible_url
        if not url:
            raise NotConfiguredError(preset.name, ["openai_compatible_url"])
    elif key is None:
        raise NotConfiguredError(preset.name, [f"{name}_api_key"])
    return OpenAiCompatibleClient(
        preset,
        api_key=key.get_secret_value() if key else None,
        model=getattr(settings, f"{name}_model"),
        url=url,
        transport=transport,
    )


def build_web_search(
    settings: SearxngSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> SearxngClient:
    """SearXNG at ``url``. ``enabled`` is checked by the features, so the test works before."""
    if not settings.url:
        raise NotConfiguredError("SearXNG", ["url"])
    return SearxngClient(
        settings.url,
        api_key=settings.api_key.get_secret_value() if settings.api_key else None,
        transport=transport,
    )


def build_page_fetcher(
    *, transport: httpx.AsyncBaseTransport | None = None, resolver: Resolver = resolve
) -> PageReader:
    """Reads public web pages. Needs no settings."""
    return PageReader(transport=transport, resolver=resolver)


def build_identity_provider(
    settings: OidcSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> OidcProvider:
    """Keycloak login. Built for each login, so changed settings apply at once."""
    missing = [
        name
        for name, value in (("issuer_url", settings.issuer_url), ("client_id", settings.client_id))
        if not value
    ]
    if missing:
        raise NotConfiguredError(settings.provider_name or "OIDC", missing)
    return OidcProvider(
        settings.issuer_url,
        settings.client_id,
        settings.client_secret.get_secret_value() if settings.client_secret else None,
        name=settings.provider_name or "OIDC",
        username_claim=settings.username_claim or "preferred_username",
        transport=transport,
    )


def build_ntfy(
    settings: NtfySettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> NtfyNotifier:
    missing = [
        name for name, value in (("url", settings.url), ("topic", settings.topic)) if not value
    ]
    if missing:
        raise NotConfiguredError("ntfy", missing)
    return NtfyNotifier(
        settings.url,
        settings.topic,
        token=settings.token.get_secret_value() if settings.token else None,
        transport=transport,
    )


def build_matrix(
    settings: MatrixSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> MatrixNotifier:
    missing = [
        name
        for name, value in (
            ("homeserver_url", settings.homeserver_url),
            ("room", settings.room),
            ("access_token", settings.access_token),
        )
        if not value
    ]
    if missing or settings.access_token is None:
        raise NotConfiguredError("Matrix", missing)
    return MatrixNotifier(
        settings.homeserver_url,
        settings.room,
        settings.access_token.get_secret_value(),
        transport=transport,
    )


def build_webhook(
    settings: WebhookSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> WebhookNotifier:
    url = settings.url.get_secret_value().strip() if settings.url else ""
    if not url:
        raise NotConfiguredError("Webhook", ["url"])
    if not url.startswith(("http://", "https://")):
        raise NotConfiguredError("Webhook", ["url"])
    return WebhookNotifier(
        url, discord=settings.format is WebhookFormat.DISCORD, transport=transport
    )


def build_hermes_webhook(
    settings: HermesSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> HermesWebhook:
    """The webhook of the chat agent. Whether it is switched on is the caller's business: the
    connection test works before."""
    secret = settings.webhook_secret.get_secret_value().strip() if settings.webhook_secret else ""
    missing = [
        name
        for name, value in (("webhook_url", settings.webhook_url), ("webhook_secret", secret))
        if not value
    ]
    if missing:
        raise NotConfiguredError("Hermes", missing)
    return HermesWebhook(settings.webhook_url, secret, transport=transport)


def build_mailer(settings: EmailSettings) -> SmtpMailer:
    """The mail server, for admin mails and mails to people who wished something."""
    missing = [
        name for name, value in (("host", settings.host), ("sender", settings.sender)) if not value
    ]
    if settings.username and settings.password is None:
        missing.append("password")
    if missing:
        raise NotConfiguredError("E-mail", missing)
    return SmtpMailer(
        settings.host,
        settings.port,
        security=settings.security.value,
        sender=settings.sender,
        username=settings.username,
        password=settings.password.get_secret_value() if settings.password else None,
    )


def build_email_notifier(settings: EmailSettings, mailer: Mailer) -> EmailNotifier:
    """Admin messages by mail. Needs the admin addresses on top of the mail server."""
    to = email_list(settings.to)
    if not to:
        raise NotConfiguredError("E-mail", ["to"])
    return EmailNotifier(mailer, to)


def build_web_push(
    settings: AppSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> WebPushSender:
    """Web Push with AudioARR's own keys (AP-192). The keys exist after the first start."""
    keys = vapid_keys(settings)
    if keys is None:
        raise NotConfiguredError("Web Push", ["vapid_private_key"])
    return WebPushSender(keys, vapid_subject(settings), transport=transport)


class Adapters:
    """The adapter factory the application uses (``app.state.adapters``).

    Jobs and API endpoints build adapters through it, so tests can hand in fakes in one place.
    """

    def __init__(self) -> None:
        # Hardcover counts requests per token: all clients share one limit and one cache.
        self._hardcover_limiter = shared_limiter()
        self._hardcover_cache = TTLCache(max_entries=512)

    def indexer(self, settings: ProwlarrSettings) -> Indexer:
        return build_indexer(settings)

    def download_client(self, settings: QbittorrentSettings) -> DownloadClient:
        return build_download_client(settings)

    def usenet_client(self, settings: SabnzbdSettings) -> DownloadClient:
        return build_usenet_client(settings)

    def library_target(self, settings: AudiobookshelfSettings) -> LibraryTarget:
        return build_library_target(settings)

    def dnb(self) -> BookDatabase:
        """The catalog of the German National Library: free, nothing to set up."""
        return DnbClient()

    def mam(self, settings: MamSettings) -> MyAnonamouseClient:
        """The MyAnonamouse account, only with a session of AudioARR's own (UP-21)."""
        return build_mam_client(settings)

    def library_tools(self, settings: AudiobookshelfSettings) -> LibraryTools:
        """Audiobookshelf's tools for M4B: metadata, chapters, encoder (``docs/m4b.md``)."""
        return build_library_target(settings)

    def library_accounts(self, settings: AudiobookshelfSettings) -> LibraryAccounts:
        """The accounts of Audiobookshelf, read with the admin token (AP-173)."""
        return build_library_target(settings)

    def library_tags(self, settings: AudiobookshelfSettings) -> LibraryTags:
        """Tags of books in Audiobookshelf, set with the admin token ("Angefragt von …")."""
        return build_library_target(settings)

    def library_access(self, settings: AudiobookshelfSettings) -> LibraryAccess:
        """Which books the accounts of Audiobookshelf see (``core/library/abs_access.py``)."""
        return build_library_target(settings)

    def ai_client(self, settings: AiSettings) -> AiClient:
        return build_ai_client(settings)

    def web_search(self, settings: SearxngSettings) -> WebSearch:
        return build_web_search(settings)

    def page_fetcher(self) -> PageFetcher:
        return build_page_fetcher()

    def ntfy(self, settings: NtfySettings) -> Notifier:
        return build_ntfy(settings)

    def matrix(self, settings: MatrixSettings) -> Notifier:
        return build_matrix(settings)

    def webhook(self, settings: WebhookSettings) -> Notifier:
        return build_webhook(settings)

    def mailer(self, settings: EmailSettings) -> Mailer:
        return build_mailer(settings)

    def hermes_webhook(self, settings: HermesSettings) -> HermesWebhook:
        return build_hermes_webhook(settings)

    def web_push(self, settings: AppSettings) -> WebPushSender:
        return build_web_push(settings)

    def filmarr(
        self, settings: FilmarrSettings, *, timeout: httpx.Timeout | None = None
    ) -> FilmarrClient:
        """Filmarr, read with its API key. Raises ``NotConfiguredError`` without address or key."""
        return build_filmarr(settings, timeout=timeout)

    def filmarr_or_none(
        self, settings: FilmarrSettings, *, timeout: httpx.Timeout | None = None
    ) -> FilmarrClient | None:
        """Filmarr, or ``None`` while the connection is not set up: for things that only add
        to a page and vanish without Filmarr."""
        return self.filmarr(settings, timeout=timeout) if settings.configured() else None

    def releases(self, settings: UpdatesSettings) -> GithubReleases:
        """The releases of AudioARR on GitHub (``docs/updates.md``)."""
        return build_releases(settings)

    def hardcover(self, settings: HardcoverSettings) -> HardcoverClient:
        return build_hardcover(
            settings, limiter=self._hardcover_limiter, cache=self._hardcover_cache
        )
