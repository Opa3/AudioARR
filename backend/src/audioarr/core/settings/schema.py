"""Settings that are edited in the web UI and stored in the database.

One class per section. A field of type ``SecretStr | None`` is a secret: it is encrypted at
rest, masked in logs and never returned by the API. Adding a field or a section needs no
migration, only a default.
"""

import ipaddress
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, ClassVar, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, model_validator

from audioarr.core.permissions import (
    BUILTIN_PERMISSIONS,
    BuiltinRole,
    Permission,
)
from audioarr.core.types import FallbackLanguage, Language
from audioarr.integrations.notify.base import DEFAULT_CATEGORIES, SELECTABLE, Category


def _base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if value and not value.startswith(("http://", "https://")):
        raise ValueError("must start with http:// or https://")
    return value


def _stripped(value: str) -> str:
    return value.strip()


BaseUrl = Annotated[str, AfterValidator(_base_url)]
"""Address of another service, empty while it is not configured."""

TrimmedStr = Annotated[str, AfterValidator(_stripped)]


class SettingsSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    section: ClassVar[str]
    """Prefix of the keys in the ``settings`` table."""

    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {}
    """For every secret that goes to an address from this section the fields that make up the
    address, the host first. With another server in them the secret has to be entered again
    (``core/settings/destinations.py``)."""

    @classmethod
    def secret_fields(cls) -> frozenset[str]:
        return frozenset(
            name
            for name, field in cls.model_fields.items()
            if field.annotation is SecretStr or SecretStr in get_args(field.annotation)
        )

    def public_dump(self) -> dict[str, Any]:
        """The section as the API may show it.

        Secrets are left out. In their place ``<field>_set`` tells whether a value is stored.
        """
        secrets = self.secret_fields()
        public: dict[str, Any] = self.model_dump(mode="json", exclude=set(secrets))
        for name in sorted(secrets):
            public[f"{name}_set"] = getattr(self, name) is not None
        return public


class PathMapping(BaseModel):
    """The same folder, seen by another service and by AudioARR.

    Only needed when the containers mount the media folder in different places.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    remote: str
    """Folder as the other service sees it."""
    local: str
    """The same folder as AudioARR sees it."""


class GeneralSettings(SettingsSection):
    section: ClassVar[str] = "general"

    default_language: Language = Language.DE
    """The preferred language: preselected for new wishes."""
    fallback_language: FallbackLanguage = FallbackLanguage.NONE
    """A wish for a book in ``default_language`` that finds no release takes the same work in
    this language (``core/language_fallback.py``). The same language as ``default_language``
    counts as none."""


FOLDER_PLACEHOLDERS = frozenset(
    {"author", "series", "position", "title", "subtitle", "language", "year", "narrator", "asin"}
)
"""Placeholders allowed in the folder templates of the library."""
FILE_PLACEHOLDERS = FOLDER_PLACEHOLDERS | {"index", "count"}
"""Placeholders allowed in the file name templates. ``index`` is the position in play order."""

_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def template_placeholders(template: str) -> set[str]:
    return set(_PLACEHOLDER.findall(template))


def _check_template(template: str, allowed: frozenset[str]) -> None:
    unknown = template_placeholders(template) - allowed
    if unknown:
        raise ValueError(f"unknown placeholder {{{sorted(unknown)[0]}}}")
    # Only plain {name} placeholders. Anything else with braces (format specs, attribute
    # access) is rejected, the templates are never passed to str.format.
    rest = _PLACEHOLDER.sub("", template)
    if "{" in rest or "}" in rest:
        raise ValueError("braces are only allowed around a placeholder like {title}")


def _folder_template(
    *, required: frozenset[str], forbidden: frozenset[str] = frozenset()
) -> AfterValidator:
    def check(value: str) -> str:
        value = value.strip()
        _check_template(value, FOLDER_PLACEHOLDERS)
        segments = value.split("/")
        if not 1 <= len(segments) <= 3:
            raise ValueError("must have one to three folder levels, e.g. {author}/{title}")
        if any(not segment.strip() or segment.strip() in {".", ".."} for segment in segments):
            raise ValueError("every folder level needs a name")
        found = template_placeholders(value)
        missing = required - found
        if missing:
            raise ValueError(f"must contain {{{sorted(missing)[0]}}}")
        if found & forbidden:
            raise ValueError(f"must not contain {{{sorted(found & forbidden)[0]}}}")
        if "{title}" not in segments[-1]:
            raise ValueError("the last folder level must contain {title}")
        return value

    return AfterValidator(check)


def _file_template(*, required: frozenset[str]) -> AfterValidator:
    def check(value: str) -> str:
        value = value.strip()
        _check_template(value, FILE_PLACEHOLDERS)
        if "/" in value or "\\" in value:
            raise ValueError("a file name must not contain a folder")
        missing = required - template_placeholders(value)
        if missing:
            raise ValueError(f"must contain {{{sorted(missing)[0]}}}")
        return value

    return AfterValidator(check)


def _octal_mode(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"0?[0-7]{3}", value):
        raise ValueError("must be an octal mode like 775")
    return value.removeprefix("0") if len(value) == 4 else value


SeriesFolderTemplate = Annotated[str, _folder_template(required=frozenset({"series", "title"}))]
StandaloneFolderTemplate = Annotated[
    str,
    _folder_template(required=frozenset({"title"}), forbidden=frozenset({"series", "position"})),
]
SingleFileTemplate = Annotated[str, _file_template(required=frozenset({"title"}))]
MultiFileTemplate = Annotated[str, _file_template(required=frozenset({"index"}))]
OctalMode = Annotated[str, AfterValidator(_octal_mode)]


class TransferMode(StrEnum):
    HARDLINK = "hardlink"
    """Hardlink into the library, copy only where a hardlink is impossible."""
    COPY = "copy"
    """Always copy. Needs the space twice, but library and downloads stay independent."""


class LibrarySettings(SettingsSection):
    section: ClassVar[str] = "library"

    root: TrimmedStr = "/data/books"
    """Library folder as AudioARR sees it."""
    series_folder_template: SeriesFolderTemplate = (
        "{author}/{series} ({language})/{position} - {title}"
    )
    standalone_folder_template: StandaloneFolderTemplate = "{author}/{title}"
    single_file_template: SingleFileTemplate = "{title}"
    """Name of the audio file when a book has only one. The extension is kept."""
    multi_file_template: MultiFileTemplate = "{index} - {title}"
    """Name of each audio file when a book has several, in play order."""
    transfer_mode: TransferMode = TransferMode.HARDLINK
    folder_mode: OctalMode = "775"
    """Permissions of folders AudioARR creates in the library."""
    file_mode: OctalMode = "664"
    """Permissions of files AudioARR creates. Hardlinks keep those of the download."""
    auto_match: bool = True
    """Link folders without a book on their own: search Audible by title and author and, with an
    AI provider, let the model judge what the rules leave open. Only certain hits are linked
    (``core/library/automatch.py``). A book Audible does not sell is created with the data of
    the other book databases or of its folder (``core/library/unsold.py``). Nothing is moved
    because of such a link."""
    trash_days: int = Field(default=30, ge=0, le=3650)
    """Days a folder stays in one of the two trash folders of the library before it is deleted
    for good (``core/library/emptying.py``). 0: never, a person empties the trash by hand."""
    auto_sort_new: bool = False
    """Move new book folders (found in the last seven days, not created by AudioARR) to where
    the name templates put them, after each reading of the library (UP-25, AP-254). Only books
    whose identity is certain and nothing speaks against the move; everything else waits on the
    review page."""
    chapters_auto_repair: bool = False
    """After each check of the chapter marks, give books with missing or broken marks the
    chapters of Audible, if their length fits the audio exactly (``docs/kapitel.md``). Only
    the chapters in Audiobookshelf change, never a file; everything else waits on the page."""


class ProwlarrSettings(SettingsSection):
    section: ClassVar[str] = "prowlarr"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {"api_key": ("url",)}

    url: BaseUrl = ""
    api_key: SecretStr | None = None
    indexer_id: TrimmedStr = ""
    """The MyAnonamouse indexer in Prowlarr to search. Empty: the one with the best priority."""
    usenet: bool = False
    """Also search the Usenet indexers of Prowlarr (AP-048). Only takes effect while SABnzbd
    is set up: without a Usenet client a hit could not be downloaded."""


class QbittorrentSettings(SettingsSection):
    section: ClassVar[str] = "qbittorrent"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {
        "password": ("url",),
        "api_key": ("url",),
    }

    url: BaseUrl = ""
    username: TrimmedStr = ""
    password: SecretStr | None = None
    api_key: SecretStr | None = None
    """Alternative to username and password."""
    category: TrimmedStr = "audioarr"
    """AudioARR only ever touches downloads of this category."""
    save_path: TrimmedStr = ""
    """Download folder of the category as qBittorrent sees it. Empty: qBittorrent decides."""
    path_mappings: tuple[PathMapping, ...] = ()


class SabnzbdSettings(SettingsSection):
    """The Usenet download client (AP-048)."""

    section: ClassVar[str] = "sabnzbd"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {"api_key": ("url",)}

    url: BaseUrl = ""
    api_key: SecretStr | None = None
    """The API key of SABnzbd (Config → General), not the NZB key: AudioARR also reads the
    queue and creates its category."""
    category: TrimmedStr = "audioarr"
    """AudioARR only ever touches jobs of this category. SABnzbd writes it in lower case."""
    save_path: TrimmedStr = ""
    """Folder of the category as SABnzbd sees it. Empty: a folder named like the category in
    SABnzbd's folder for completed downloads."""
    path_mappings: tuple[PathMapping, ...] = ()
    remove_after_import: bool = True
    """Once the book is in the library, remove the job from SABnzbd's history and delete its
    folder. Usenet downloads are not seeded, the files are only needed for the import."""

    def configured(self) -> bool:
        return bool(self.url) and self.api_key is not None and bool(self.category)


def _requester_tag(value: str) -> str:
    value = value.strip()
    if "{name}" not in value:
        raise ValueError("must contain {name}")
    return value


RequesterTag = Annotated[str, Field(max_length=100), AfterValidator(_requester_tag)]
"""The tag text for the people who requested a book, with the placeholder ``{name}``."""

type DownloadClientSettings = QbittorrentSettings | SabnzbdSettings
"""The settings of either download client."""


class AudiobookshelfSettings(SettingsSection):
    section: ClassVar[str] = "audiobookshelf"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {"token": ("url",)}

    url: BaseUrl = ""
    token: SecretStr | None = None
    library_id: TrimmedStr = ""
    """The Audiobookshelf library that shows the library folder."""
    path_mappings: tuple[PathMapping, ...] = ()
    match_after_import: bool = True
    """After the check, let Audiobookshelf match the book at Audible by its ASIN."""
    public_url: BaseUrl = ""
    """Address of Audiobookshelf as users open it in the browser, for the links to a book. The
    connection address is often an internal one. Empty: the connection address."""
    tag_requesters: bool = True
    """Tag each book in Audiobookshelf with the people who requested it (``requester_tag``)."""
    requester_tag: RequesterTag = "Angefragt von {name}"
    """The tag, ``{name}`` is the login of the person (``core/library/request_tags.py``)."""
    only_own_books: bool = False
    """Each linked account sees only the books with its own tag (``core/library/abs_access.py``).
    Needs ``tag_requesters``."""

    @property
    def limits_accounts(self) -> bool:
        """The accounts are limited to their own books: both switches are on."""
        return self.tag_requesters and self.only_own_books


class HardcoverSettings(SettingsSection):
    section: ClassVar[str] = "hardcover"

    enabled: bool = False
    token: SecretStr | None = None


class AuthSettings(SettingsSection):
    """Local admin login, API key and the key that signs the session cookies.

    Managed only through ``/api/v1/auth``, never through the general settings API: the hashes
    and the session key are not something to edit in a form.
    """

    section: ClassVar[str] = "auth"

    admin_username: TrimmedStr = "admin"
    admin_password_hash: SecretStr | None = None
    """scrypt hash of the local admin password. Not set: the first start is not finished."""
    api_key_hash: SecretStr | None = None
    """SHA-256 of the API key. The key itself is shown once, when it is created."""
    session_key: SecretStr | None = None
    """Fernet key for the session cookies. A new one logs out every session."""


def _group_names(values: tuple[str, ...]) -> tuple[str, ...]:
    names = (value.strip().strip("/") for value in values)
    return tuple(dict.fromkeys(name for name in names if name))


class OidcSettings(SettingsSection):
    """Login via Keycloak (any OpenID Connect provider works)."""

    section: ClassVar[str] = "oidc"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {
        "client_secret": ("issuer_url",)
    }

    enabled: bool = False
    issuer_url: BaseUrl = ""
    """For Keycloak ``https://<host>/realms/<realm>``."""
    client_id: TrimmedStr = ""
    client_secret: SecretStr | None = None
    """Empty for a public client. PKCE is used either way."""
    provider_name: TrimmedStr = "Keycloak"
    """Shown on the login button."""
    allowed_groups: Annotated[tuple[str, ...], AfterValidator(_group_names)] = ()
    """Only members of one of these groups may log in (``groups`` claim). Empty: everyone.
    Replaced by the section ``roles`` (AP-180): only used until the roles are saved once."""
    admin_groups: Annotated[tuple[str, ...], AfterValidator(_group_names)] = ()
    """Members of these groups are admins, everyone else who may log in uses the request
    portal. Members of an admin group may always log in. Empty: every login is an admin.
    Replaced by the section ``roles`` like ``allowed_groups``."""
    username_claim: TrimmedStr = "preferred_username"
    public_url: BaseUrl = ""
    """Address of AudioARR in the browser, for the redirect URI. Empty: taken from the request."""
    auto_redirect: bool = False
    """The login page goes straight to the provider. ``/login?local`` still shows the form."""
    logout_at_provider: bool = False
    """Logging out of AudioARR also logs out of Keycloak (RP-initiated logout, AP-180). Needs
    the login pages of AudioARR under "Valid post logout redirect URIs" of the client."""


class AbsAccountType(StrEnum):
    """Account types of Audiobookshelf."""

    ROOT = "root"
    ADMIN = "admin"
    USER = "user"
    GUEST = "guest"


class AbsLoginSettings(SettingsSection):
    """Login with an Audiobookshelf account (AP-092).

    The address is the one of the section ``audiobookshelf``. Only accounts with an own password
    in Audiobookshelf can log in this way, not those that log in there via Keycloak. Managed
    through ``/api/v1/auth/audiobookshelf``, like the Keycloak settings.
    """

    section: ClassVar[str] = "abs_login"

    enabled: bool = False
    admin_types: tuple[AbsAccountType, ...] = (AbsAccountType.ROOT, AbsAccountType.ADMIN)
    """Accounts of these types are admins in AudioARR."""
    user_types: tuple[AbsAccountType, ...] = (AbsAccountType.USER,)
    """No longer used (AP-183): users of the request app log in via Keycloak only, so accounts
    of types not in ``admin_types`` may not log in. Kept so stored settings stay valid."""


def _network(value: str) -> str:
    try:
        network = ipaddress.ip_network(value.strip(), strict=False)
    except ValueError:
        raise ValueError(f"{value!r} is not an IP address or network (CIDR)") from None
    if network.prefixlen == 0:
        raise ValueError("a network that contains every address would trust everyone")
    return str(network)


def _networks(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_network(value) for value in values if value.strip()))


_HEADER_NAME = re.compile(r"[A-Za-z0-9-]+")


def _header_name(value: str) -> str:
    value = value.strip()
    if value and not _HEADER_NAME.fullmatch(value):
        raise ValueError("only letters, digits and - are allowed in a header name")
    return value


def _required_header_name(value: str) -> str:
    value = _header_name(value)
    if not value:
        raise ValueError("must not be empty")
    return value


class ProxyAuthSettings(SettingsSection):
    """Login through a header the reverse proxy sets (AP-095), for Authelia, Authentik and
    other proxies with forward auth.

    Only requests that come straight from one of ``trusted_proxies`` count, so nobody else can
    send the header. Managed through ``/api/v1/auth/proxy``, like the Keycloak settings.
    """

    section: ClassVar[str] = "proxy_auth"

    enabled: bool = False
    trusted_proxies: Annotated[tuple[str, ...], AfterValidator(_networks)] = ()
    """Addresses or networks (CIDR) of the reverse proxy, as AudioARR sees them."""
    user_header: Annotated[str, AfterValidator(_required_header_name)] = "Remote-User"
    """Carries the user name. Authelia: ``Remote-User``, Authentik: ``X-authentik-username``."""
    groups_header: Annotated[str, AfterValidator(_header_name)] = "Remote-Groups"
    """Groups, separated by comma or ``|``. Empty: the proxy sends no groups."""
    email_header: Annotated[str, AfterValidator(_header_name)] = "Remote-Email"
    """E-mail address, for messages to people who wished something. Empty: none."""
    allowed_groups: Annotated[tuple[str, ...], AfterValidator(_group_names)] = ()
    """Only members of one of these groups may log in, while ``admin_groups`` is empty.
    Empty: everyone the proxy lets through."""
    admin_groups: Annotated[tuple[str, ...], AfterValidator(_group_names)] = ()
    """Only members of these groups may log in, as admins. Users of the request app log in via
    Keycloak only (AP-183). Empty: every login allowed by ``allowed_groups`` is admin."""


class AiProvider(StrEnum):
    NONE = "none"
    OLLAMA = "ollama"
    """An own Ollama server."""
    OLLAMA_CLOUD = "ollama_cloud"
    """The Ollama subscription at ollama.com, with an API key."""
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    """The Gemini API of Google AI Studio, with an API key (free tier possible)."""
    # OpenAI-compatible APIs (``integrations/ai/openai_compat.py``, ``PRESETS``).
    DEEPSEEK = "deepseek"
    MOONSHOT = "moonshot"
    """Kimi."""
    QWEN = "qwen"
    """Alibaba Cloud Model Studio, international."""
    ZAI = "zai"
    """GLM models of Z.ai."""
    OPENROUTER = "openrouter"
    GROQ = "groq"
    MISTRAL = "mistral"
    XAI = "xai"
    OPENAI = "openai"
    OPENAI_COMPATIBLE = "openai_compatible"
    """Any other OpenAI-compatible address (LiteLLM, vLLM, LM Studio, Together, ...)."""


OPENAI_COMPATIBLE_PROVIDERS = frozenset(
    {
        AiProvider.DEEPSEEK,
        AiProvider.MOONSHOT,
        AiProvider.QWEN,
        AiProvider.ZAI,
        AiProvider.OPENROUTER,
        AiProvider.GROQ,
        AiProvider.MISTRAL,
        AiProvider.XAI,
        AiProvider.OPENAI,
        AiProvider.OPENAI_COMPATIBLE,
    }
)
MAX_FALLBACKS = 3


def _fallbacks(value: tuple[AiProvider, ...]) -> tuple[AiProvider, ...]:
    """Each provider once, without ``none``, at most ``MAX_FALLBACKS``."""
    seen: list[AiProvider] = []
    for provider in value:
        if provider is not AiProvider.NONE and provider not in seen:
            seen.append(provider)
    if len(seen) > MAX_FALLBACKS:
        raise ValueError(f"at most {MAX_FALLBACKS} fallback providers")
    return tuple(seen)


class AiSettings(SettingsSection):
    section: ClassVar[str] = "ai"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {
        "ollama_api_key": ("ollama_url",),
        "openai_compatible_api_key": ("openai_compatible_url",),
    }

    provider: AiProvider = AiProvider.NONE
    ollama_url: BaseUrl = ""
    ollama_api_key: SecretStr | None = None
    ollama_model: TrimmedStr = ""
    ollama_cloud_api_key: SecretStr | None = None
    """API key from https://ollama.com/settings/keys."""
    ollama_cloud_model: TrimmedStr = ""
    """Model name as ollama.com lists it, e.g. ``gpt-oss:120b``."""
    anthropic_api_key: SecretStr | None = None
    """API key from https://platform.claude.com/settings/keys."""
    anthropic_model: TrimmedStr = ""
    """Empty: ``claude-opus-5-5``."""
    gemini_api_key: SecretStr | None = None
    """API key from https://aistudio.google.com/apikey."""
    gemini_model: TrimmedStr = ""
    """Empty: ``gemini-flash-latest`` (Google's alias for the newest Flash model)."""
    deepseek_api_key: SecretStr | None = None
    deepseek_model: TrimmedStr = ""
    """Empty: ``deepseek-chat``."""
    moonshot_api_key: SecretStr | None = None
    moonshot_model: TrimmedStr = ""
    qwen_api_key: SecretStr | None = None
    qwen_model: TrimmedStr = ""
    zai_api_key: SecretStr | None = None
    zai_model: TrimmedStr = ""
    openrouter_api_key: SecretStr | None = None
    openrouter_model: TrimmedStr = ""
    """As OpenRouter names it, e.g. ``deepseek/deepseek-chat``; ``:free`` models cost nothing."""
    groq_api_key: SecretStr | None = None
    groq_model: TrimmedStr = ""
    mistral_api_key: SecretStr | None = None
    mistral_model: TrimmedStr = ""
    xai_api_key: SecretStr | None = None
    xai_model: TrimmedStr = ""
    openai_api_key: SecretStr | None = None
    openai_model: TrimmedStr = ""
    openai_compatible_url: BaseUrl = ""
    """Base address up to ``/v1``; ``/chat/completions`` and ``/models`` follow it."""
    openai_compatible_api_key: SecretStr | None = None
    """Empty for a server without keys (LM Studio, own vLLM)."""
    openai_compatible_model: TrimmedStr = ""

    fallback_providers: Annotated[tuple[AiProvider, ...], AfterValidator(_fallbacks)] = ()
    """Asked in this order when ``provider`` fails (no credit, rate limit, server error, not
    reachable, key rejected). Each needs its own key above."""

    max_tokens_per_day: int | None = Field(default=500_000, ge=1_000, le=100_000_000)
    """Input and output tokens of all AI calls in 24 hours at most. ``None``: no limit."""
    max_cost_per_month_usd: float | None = Field(default=10.0, ge=0.0, le=10_000.0)
    """Estimated cost of all calls in the current month (UTC) at most, for providers with a
    known price (the Claude API). ``None``: no limit."""
    max_output_tokens: int = Field(default=16_000, ge=256, le=64_000)
    """Output tokens of one answer at most, thinking included."""


SEARXNG_DEFAULT_URL = "http://searxng:8080"


class SearxngSettings(SettingsSection):
    """Web search through an own SearXNG instance (UP-11, ``docs/websuche.md``)."""

    section: ClassVar[str] = "searxng"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {"api_key": ("url",)}

    enabled: bool = False
    url: BaseUrl = SEARXNG_DEFAULT_URL
    """The ``searxng`` service of ``docker/compose.example.yaml``, so switching on is enough."""
    api_key: SecretStr | None = None
    """Only for a proxy in front of SearXNG, sent as ``Authorization: Bearer``. SearXNG itself
    has no keys."""
    max_results: int = Field(default=8, ge=1, le=20)
    """Search results per query that the AI gets to see."""
    max_pages: int = Field(default=3, ge=0, le=10)
    """Web pages the AI may read per task (only addresses from the search results). 0: none,
    the AI sees only titles and snippets."""


class PreferredProtocol(StrEnum):
    TORRENT = "torrent"
    USENET = "usenet"
    NONE = "none"
    """Neither: only the quality decides."""


class SearchSettings(SettingsSection):
    """How wishes are searched and when a release is picked without asking."""

    section: ClassVar[str] = "search"

    automatic: bool = True
    """Download the best release on its own when it is certainly the wanted book. Otherwise
    every hit waits for a pick by hand."""
    interval_hours: int = Field(default=6, ge=1, le=168)
    """Open wishes without a release are searched again after this many hours."""
    max_searches_per_hour: int = Field(default=30, ge=1, le=600)
    """Protects the tracker: searches above this are postponed."""
    min_seeders: int = Field(default=1, ge=0, le=1000)
    prefer_freeleech: bool = True
    freeleech_only: bool = False
    """Seeders and freeleech only apply to torrents."""
    preferred_protocol: PreferredProtocol = PreferredProtocol.TORRENT
    """Which source gets extra points when both Usenet and torrents are searched (AP-048)."""


class DownloadSettings(SettingsSection):
    """Limits for downloads and seeding."""

    section: ClassVar[str] = "downloads"

    max_grabs_per_day: int = Field(default=20, ge=1, le=500)
    """At most this many automatic downloads per day (ratio and tracker limits)."""
    min_seed_hours: int = Field(default=72, ge=0, le=24 * 365)
    """Never remove a download before it seeded this long. MyAnonamouse asks for 72 hours."""
    seed_ratio_limit: float | None = Field(default=None, ge=0.0)
    """Stop seeding at this ratio. ``None``: no limit."""
    seed_time_limit_hours: int | None = Field(default=None, ge=1)
    """Stop seeding after this many hours. ``None``: no limit (seed forever)."""
    remove_when_done: bool = False
    """Remove the torrent from qBittorrent (keeping the files) once a limit is reached and
    the book is in the library."""
    stalled_hours: int = Field(default=24, ge=1, le=24 * 30)
    """A download without progress for this long counts as stuck."""
    heal_stalled: bool = False
    """Let go of a download stuck for ``heal_after_hours`` by itself: block its release and
    search again, with a notification. Off until someone switches it on."""
    heal_after_hours: int = Field(default=48, ge=1, le=24 * 30)
    """How long a running download may make no progress before it is let go of."""


class MamSettings(SettingsSection):
    """Protects ratio and account at MyAnonamouse (UP-21).

    Search stays with Prowlarr. With a session of its own (``session_id``) AudioARR also reads
    the account (ratio, bonus points, wedges, unsatisfied torrents) and can download a torrent
    with a freeleech wedge. Without it, the protection works with AudioARR's own downloads.
    """

    section: ClassVar[str] = "myanonamouse"

    session_id: SecretStr | None = None
    """``mam_id`` of a session made for AudioARR (Preferences, Security). Sessions are locked to
    an IP address or an ASN: the requests must come from there."""
    proxy_url: BaseUrl = ""
    """HTTP proxy for the requests to MyAnonamouse, for example the one of gluetun
    (``http://gluetun:8888``), so they leave through the same VPN as Prowlarr. Empty: direct."""
    keep_seeding: bool = True
    """Start a download again that was stopped before it seeded its minimum time."""
    seed_window_days: int = Field(default=30, ge=1, le=365)
    """MyAnonamouse wants the minimum seed time within this many days of the download."""
    unsatisfied_limit: int = Field(default=50, ge=1, le=1000)
    """Unsatisfied torrents (minimum seed time not reached) the account may have. Only used
    without a session: then the account says it (User 50, Power User 100, VIP 150)."""
    unsatisfied_reserve: int = Field(default=5, ge=0, le=1000)
    """Automatic downloads stop this many below the limit, room for downloads by hand and by
    other programs."""
    min_ratio: float | None = Field(default=1.5, ge=0.0)
    """Below this ratio AudioARR downloads on its own only freeleech (or with a wedge). Needs
    the session. ``None``: no check."""
    wedge_min_size_mb: int | None = Field(default=None, ge=1)
    """Use a freeleech wedge for torrents of this size and more that are not freeleech.
    ``None``: not by size."""
    wedge_when_ratio_low: bool = True
    """Below ``min_ratio`` use a wedge for a torrent that is not freeleech, whatever its size."""
    wedge_reserve: int = Field(default=0, ge=0, le=10000)
    """Always keep this many wedges."""


class PortalSettings(SettingsSection):
    """Request portal: wishes of users without admin rights (UP-15)."""

    section: ClassVar[str] = "portal"

    require_approval: bool = True
    """Wishes of portal users wait until an admin approves them. Off: they start at once."""
    auto_approve_sure_match: bool = False
    """A book wish waiting for approval is searched at once. If a release is the book for sure
    (at least ``auto_approve_min_match`` percent), AudioARR approves the wish itself and
    downloads it. Otherwise the wish keeps waiting for an admin. Series wishes always wait."""
    auto_approve_min_match: int = Field(default=100, ge=50, le=100)
    """How sure the match must be, in percent, for ``auto_approve_sure_match``. Below 90 (where
    a hit counts as sure, ``SURE_MATCH``) a wrong book or language gets more likely."""
    ask_automatically: bool = True
    """AudioARR asks the person who asked for a book by itself when it sees a reason while it
    looks for it (``core/questions.py``, ``ask_by_itself``). Off: requests keep waiting and
    searching quietly, as before. What an admin asks ("Nachfragen") is always possible."""
    max_open_wishes: int | None = Field(default=20, ge=1, le=10_000)
    """Open book wishes per portal user (a series counts per volume). ``None``: no limit.
    Each user can have an own value."""
    max_wishes_per_week: int | None = Field(default=10, ge=1, le=10_000)
    """Book wishes per portal user in 7 days. ``None``: no limit."""
    app_url: BaseUrl = ""
    """Own address of the request app (AP-183), for example ``https://hoerbuecher.example.org``.
    Requests to this host land in the request app (``/app``). Empty: the request app is only
    reachable under ``/app`` of the usual address."""


class UpgradeSettings(SettingsSection):
    """Replacing books in the library with better releases on its own (``core/upgrades.py``).

    What counts as better and from where on a book is good enough is in the quality profile.
    """

    section: ClassVar[str] = "upgrades"

    automatic: bool = False
    """Look through the whole library for books below the cutoff of their profile and replace
    them when a better release exists. Off: only books AudioARR imported with a profile that
    allows upgrades, and what a person asks for."""
    books_per_day: int = Field(default=5, ge=1, le=100)
    """How many books the automatic looks up at the indexers per day. Each one costs a search
    at the tracker."""
    recheck_days: int = Field(default=30, ge=7, le=365)
    """A book nothing better was found for is looked up again after this many days."""
    only_free: bool = True
    """Upgrades AudioARR asks for on its own only download what costs no ratio: freeleech
    torrents and Usenet. A book that is there already is no reason to spend ratio. Upgrades a
    person asks for are not limited."""


class RoleDefinition(BaseModel):
    """A role of AudioARR: a name for a set of permissions (AP-180)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
    """Stays the same when the name changes. The built-in roles use ``BuiltinRole``."""
    name: Annotated[TrimmedStr, Field(min_length=1, max_length=64)]
    permissions: tuple[Permission, ...] = ()

    @property
    def builtin(self) -> bool:
        return self.id in BuiltinRole.__members__.values()


class RoleSource(StrEnum):
    GROUP = "group"
    """A group in Keycloak (``groups`` claim, without the leading ``/``)."""
    ROLE = "role"
    """A realm role or a role of the AudioARR client in Keycloak."""


class RoleMapping(BaseModel):
    """Members of this group (or holders of this Keycloak role) get this AudioARR role."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: RoleSource = RoleSource.GROUP
    value: Annotated[str, AfterValidator(lambda value: value.strip().strip("/"))] = Field(
        min_length=1, max_length=255
    )
    role: str
    """``RoleDefinition.id``."""


_BUILTIN_NAMES = {
    BuiltinRole.ADMIN: "Admin",
    BuiltinRole.APPROVER: "Freigeber",
    BuiltinRole.TRUSTED: "Vertrauter Nutzer",
    BuiltinRole.USER: "Nutzer",
    BuiltinRole.GUEST: "Gast",
}

DEFAULT_ROLES: tuple[RoleDefinition, ...] = tuple(
    RoleDefinition(
        id=role.value,
        name=_BUILTIN_NAMES[role],
        permissions=tuple(sorted(BUILTIN_PERMISSIONS[role], key=list(Permission).index)),
    )
    for role in BuiltinRole
)


class RolesSettings(SettingsSection):
    """Roles and where they come from (AP-180). Managed through ``/api/v1/roles``.

    Only Keycloak logins get a role from here: the first mapping that matches the groups or
    Keycloak roles of the account decides, else ``default_role``. Other logins (local admin,
    API key, Audiobookshelf, proxy header) are admins or do not get in (AP-183).

    While ``configured`` is off, the mappings come from the older fields ``oidc.admin_groups``
    and ``oidc.allowed_groups`` (see ``core.auth.roles.effective_roles``), so an update changes
    nothing. Saving the roles once switches it on.
    """

    section: ClassVar[str] = "roles"

    configured: bool = False
    roles: tuple[RoleDefinition, ...] = DEFAULT_ROLES
    mappings: tuple[RoleMapping, ...] = ()
    default_role: str | None = None
    """Role of accounts that match no mapping. ``None``: they do not get in."""

    @model_validator(mode="after")
    def _consistent(self) -> "RolesSettings":
        ids = [role.id for role in self.roles]
        if len(ids) != len(set(ids)):
            raise ValueError("every role needs its own id")
        for builtin in BuiltinRole:
            if builtin.value not in ids:
                raise ValueError(f"the built-in role {builtin.value!r} cannot be removed")
        admin = next(role for role in self.roles if role.id == BuiltinRole.ADMIN)
        if admin.permissions != (Permission.ADMIN,):
            raise ValueError("the role 'admin' always has every permission")
        for role in self.roles:
            if role.id != BuiltinRole.ADMIN and Permission.ADMIN in role.permissions:
                raise ValueError(f"only the role 'admin' has the permission 'admin' ({role.id})")
        known = set(ids)
        for mapping in self.mappings:
            if mapping.role not in known:
                raise ValueError(f"the mapping for {mapping.value!r} names an unknown role")
        if self.default_role is not None and self.default_role not in known:
            raise ValueError("the default role is unknown")
        return self

    def role(self, role_id: str | None) -> RoleDefinition | None:
        return next((role for role in self.roles if role.id == role_id), None)


_EMAIL_ADDRESS = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")


def _email_address(value: str) -> str:
    value = value.strip()
    if value and not _EMAIL_ADDRESS.fullmatch(value):
        raise ValueError("must be an e-mail address like audioarr@example.org")
    return value


def _email_addresses(value: str) -> str:
    addresses = [part.strip() for part in re.split(r"[,;\s]+", value) if part.strip()]
    for address in addresses:
        if not _EMAIL_ADDRESS.fullmatch(address):
            raise ValueError("must be e-mail addresses separated by commas")
    return ", ".join(dict.fromkeys(addresses))


def email_list(value: str) -> list[str]:
    """The addresses of a field like ``EmailSettings.to``."""
    return [part.strip() for part in value.split(",") if part.strip()]


EmailAddress = Annotated[str, AfterValidator(_email_address)]
EmailAddresses = Annotated[str, AfterValidator(_email_addresses)]
"""Several addresses, stored separated by ``", "``."""


class Weekday(StrEnum):
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"
    SUNDAY = "sunday"

    @property
    def number(self) -> int:
        """As ``date.weekday()`` counts: Monday is 0."""
        return list(Weekday).index(self)


_TIME_OF_DAY = re.compile(r"(\d{1,2})[:.](\d{2})")


def time_of_day(value: str) -> tuple[int, int]:
    """Hour and minute of a time like ``08:00``. Raises ``ValueError`` for anything else."""
    match = _TIME_OF_DAY.fullmatch(value.strip())
    if match is None or int(match[1]) > 23 or int(match[2]) > 59:
        raise ValueError("must be a time of day like 08:00")
    return int(match[1]), int(match[2])


def _time_of_day(value: str) -> str:
    hour, minute = time_of_day(value)
    return f"{hour:02d}:{minute:02d}"


TimeOfDay = Annotated[str, AfterValidator(_time_of_day)]
"""A time of day as ``HH:MM``, in the local time of the server (``TZ``)."""


def _groups(value: tuple[Category, ...]) -> tuple[Category, ...]:
    if Category.TEST in value:
        raise ValueError("'test' is not a group to choose")
    return tuple(group for group in SELECTABLE if group in value)


Groups = Annotated[tuple[Category, ...], AfterValidator(_groups)]
"""What a channel reports, without repeats and in the order of ``SELECTABLE``."""


class ChannelSettings(SettingsSection):
    """What every channel of the admins has (AP-120)."""

    enabled: bool = False
    """Send the messages to the admins over this channel."""
    groups: Groups = DEFAULT_CATEGORIES
    """What the channel reports (the table "Was wohin geht" in the settings)."""


class NotificationSettings(SettingsSection):
    """What applies to all channels of the admins (AP-120). Which channel reports what is in
    ``groups`` of the channel."""

    section: ClassVar[str] = "notifications"

    link_url: BaseUrl = ""
    """Address of AudioARR in the browser, for links in the messages. Empty: the public
    address from the Keycloak settings, if there is one."""
    weekly_summary: bool = False
    """Once a week one message over the admin channels that chose the group ``summary``: what
    came into the library, which wishes are stuck and what waits for a decision
    (``core/notifications/summary.py``). People switch on their own summary in their
    profile."""
    weekly_summary_day: Weekday = Weekday.MONDAY
    weekly_summary_time: TimeOfDay = "08:00"


class AdminPushSettings(ChannelSettings):
    """Web Push as a channel of the admins: to every device an admin signed up in the profile
    or on the page of the notifications. The key pair is in the section ``push``."""

    section: ClassVar[str] = "admin_push"


class NtfySettings(ChannelSettings):
    section: ClassVar[str] = "ntfy"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {"token": ("url",)}

    url: BaseUrl = "https://ntfy.sh"
    topic: TrimmedStr = ""
    token: SecretStr | None = None
    """Access token for a protected topic. Empty for a public topic."""


class MatrixSettings(ChannelSettings):
    section: ClassVar[str] = "matrix"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {
        "access_token": ("homeserver_url",)
    }

    homeserver_url: BaseUrl = ""
    """For example ``https://matrix.example.org``."""
    room: TrimmedStr = ""
    """Room ID (``!abc:example.org``) or alias (``#audioarr:example.org``). The account of the
    token must have joined the room."""
    access_token: SecretStr | None = None
    """Access token of the account that posts (best a bot account of its own)."""


class WebhookFormat(StrEnum):
    JSON = "json"
    """AudioARR's own JSON (event, title, message, link)."""
    DISCORD = "discord"
    """A Discord webhook: the message as ``content``."""


class WebhookSettings(ChannelSettings):
    section: ClassVar[str] = "webhook"

    url: SecretStr | None = None
    """Address the message is posted to. Secret, because webhook addresses (Discord) contain
    their token."""
    format: WebhookFormat = WebhookFormat.JSON


class SmtpSecurity(StrEnum):
    STARTTLS = "starttls"
    """Plain connection that switches to TLS, usually port 587."""
    TLS = "tls"
    """TLS from the start, usually port 465."""
    NONE = "none"
    """No encryption, only for a mail server in the own network."""


class EmailSettings(ChannelSettings):
    """Mail server for messages to the admins (``enabled``: by e-mail to ``to``) and to the
    people who wished something."""

    section: ClassVar[str] = "email"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {
        "password": ("host", "port", "security")
    }

    notify_requesters: bool = False
    """Tell portal users by e-mail when their wish is approved, rejected or in the library
    (AP-152). Uses the address Keycloak knows for them."""
    host: TrimmedStr = ""
    port: int = Field(default=587, ge=1, le=65535)
    security: SmtpSecurity = SmtpSecurity.STARTTLS
    username: TrimmedStr = ""
    """Empty: the server accepts mail without a login."""
    password: SecretStr | None = None
    sender: EmailAddress = ""
    """Sender address, for example ``audioarr@example.org``."""
    to: EmailAddresses = ""
    """Admin addresses for the messages, separated by commas."""


class M4bTiming(StrEnum):
    """When a book is merged into one M4B after the import (UP-07)."""

    AFTER_IMPORT = "after_import"
    """Right after the import. While the files are seeded, the first one is copied first."""
    AFTER_SEEDING = "after_seeding"
    """Only once the download is no longer in the download client. Needs no copy."""
    MANUAL = "manual"
    """Never on its own, only on request."""


class M4bEngine(StrEnum):
    """What merges the files into one M4B (UP-07)."""

    AUDIOBOOKSHELF = "audiobookshelf"
    """Audiobookshelf's own encoder. Writes the result into the first file, so a linked first
    file is copied before (``docs/m4b.md``)."""
    FFMPEG = "ffmpeg"
    """AudioARR's own ffmpeg pipeline (AP-079): writes a new file and moves the originals to the
    recycle folder, never into an existing file."""


class M4bSettings(SettingsSection):
    """Merging multi-file books into one M4B with Audiobookshelf's encoder (``docs/m4b.md``).

    Whether a book is merged at all is the quality profile's decision (``convert_to_m4b`` for
    AAC, ``mp3_policy`` for MP3). This section says when, and how careful.
    """

    section: ClassVar[str] = "m4b"

    timing: M4bTiming = M4bTiming.AFTER_IMPORT
    max_wait_days: int | None = Field(default=None, ge=1, le=3650)
    """With ``after_seeding``: merge after this many days at the latest, even if the download is
    still seeded (then with a copy of the first file). ``None``: wait as long as it takes."""
    always_copy: bool = False
    """Copy the first file even when no torrent uses it any more, so the files in the download
    folder are never changed. Off: the copy is only made while the download is seeded."""
    review_generic_chapters: bool = False
    """Wait for a person when the chapters only have names like "Kapitel 3" or "Track 03"."""
    max_hours: int = Field(default=6, ge=1, le=48)
    """Give up and cancel an encode that runs longer than this."""
    purge_backups: bool = False
    """After a checked merge, delete the encoder's backups in Audiobookshelf's /metadata
    folder. That cache holds the backups of all books, also those merged by hand. With the own
    pipeline: the originals of this book in the recycle folder."""
    engine: M4bEngine = M4bEngine.AUDIOBOOKSHELF
    """What merges by default. A conversion started by hand may choose the other one."""
    ffmpeg_fallback: bool = True
    """If Audiobookshelf's encoder fails before it touched the files, try once more with the own
    ffmpeg pipeline."""


class DiscoverRow(StrEnum):
    """Rows of covers on the discover page (UP-17, ``docs/entdecken.md``)."""

    CONTINUE_LISTENING = "continue_listening"
    """What the user is listening to in Audiobookshelf, with the next volume of its series.
    Only shown to people linked with an account there."""
    NEW_RELEASES = "new_releases"
    """Best sellers released in the last 90 days, newest first."""
    CONTINUE_SERIES = "continue_series"
    """The next volume of each series the user requested lately (AP-175)."""
    BECAUSE_REQUESTED = "because_requested"
    """Titles similar to the user's newest request."""
    POPULAR = "popular"
    """Best sellers that are out."""
    NEW_IN_SERIES = "new_in_series"
    """New and announced volumes of series that are partly in the library."""
    FAVORITE_NARRATORS = "favorite_narrators"
    """New books of the narrators the user follows. Only shown if there are some."""
    MORE_BY_AUTHOR = "more_by_author"
    """More books by the author the user requested most lately."""
    MORE_WITH_NARRATOR = "more_with_narrator"
    """More books read by the narrator the user requested most lately."""
    RECENT_REQUESTS = "recent_requests"
    """The newest book wishes: admins see all, users their own."""
    RECENTLY_ADDED = "recently_added"
    """Books that arrived in the library last."""
    UPCOMING = "upcoming"
    """Announced best sellers, soonest first."""
    AI_RECOMMENDATIONS = "ai_recommendations"
    """What the language model suggests for the user's taste (UP-27). Only shown with a
    provider set up."""


def _unique_rows(values: tuple[DiscoverRow, ...]) -> tuple[DiscoverRow, ...]:
    return tuple(dict.fromkeys(values))


class DiscoverSettings(SettingsSection):
    """The discover page: which rows it shows, in which order (AP-170)."""

    section: ClassVar[str] = "discover"

    rows: Annotated[tuple[DiscoverRow, ...], AfterValidator(_unique_rows)] = tuple(DiscoverRow)
    """Shown in this order. A row that is not listed is hidden."""

    # The row "Für dich von der KI" (UP-27, ``docs/entdecken.md``).
    ai_count: int = Field(default=12, ge=4, le=30)
    """Suggestions of the language model in the row at most."""
    ai_refresh_days: int = Field(default=7, ge=1, le=90)
    """Suggestions are made anew after this many days: 1 daily, 7 weekly. In the background
    with ``ai_background``, else the next time the person looks."""
    ai_background: bool = True
    """Make the suggestions in the background, so the row shows them at once: for everyone who
    heard or requested something and logged in or opened the discover page in the last 30
    days. Off: only when the person opens the discover page."""
    ai_runs_per_day: int = Field(default=3, ge=1, le=20)
    """Runs per person in 24 hours at most, the renewal after ``ai_refresh_days`` included."""
    ai_web_search: bool = False
    """Let the model see web search results for the books heard last (SearXNG, only titles
    and snippets). More material, more tokens."""


class AdaptationsSettings(SettingsSection):
    """Films and series behind a book (``docs/verfilmungen.md``)."""

    section: ClassVar[str] = "adaptations"

    enabled: bool = False
    """Show on the page of a book which films and series are based on it, from Wikidata. Off:
    AudioARR asks nobody. On: the title and author of a book go to Wikidata when somebody opens
    its page."""


class PushSettings(SettingsSection):
    """AudioARR's own key pair for Web Push (AP-192), created at the first start.

    Managed only by ``core/notifications/push.py``, never through the settings API: a new key
    pair makes every browser subscribe again.
    """

    section: ClassVar[str] = "push"

    vapid_private_key: SecretStr | None = None
    """Private value of the P-256 key, base64url."""
    vapid_public_key: str = ""
    """Public key, base64url, as the browsers get it."""


class HermesLanguage(StrEnum):
    """Language of the messages AudioARR sends to the agent."""

    DE = "de"
    EN = "en"


def _login(value: str) -> str:
    value = value.strip()
    if len(value) > 255:
        raise ValueError("at most 255 characters")
    return value


class HermesSettings(SettingsSection):
    """A chat agent (Hermes Agent, or any other MCP client) that asks for audiobooks on behalf
    of people who write to it, for example over Matrix (``docs/hermes.md``).

    Two directions: the agent calls AudioARR's tools at ``/mcp`` (search, request, status),
    and AudioARR tells the agent's webhook when a request made that way is available, has a
    problem or needs an answer.
    """

    section: ClassVar[str] = "hermes"

    enabled: bool = False
    """Serve the tools at ``/mcp``. Needs an access token (``/api/v1/hermes/token``)."""
    user: Annotated[str, AfterValidator(_login)] = ""
    """Login the requests of the agent count for, so they show up among that person's
    requests. Empty: ``hermes``."""
    language: HermesLanguage = HermesLanguage.DE
    webhook_enabled: bool = False
    """Report back to the agent's webhook."""
    webhook_url: BaseUrl = ""
    """Route of the agent's webhook, for example ``http://hermes:8644/webhooks/audioarr``."""
    webhook_secret: SecretStr | None = None
    """Shared secret of that route. Every message is signed with it (HMAC-SHA256 over
    timestamp and body)."""
    admin_tools: bool = False
    """Decisions through the agent: it may also do what waits for an admin, for every request
    (``core/hermes/decisions.py``): decide imports that stopped, pick releases, import folders
    by hand, approve or reject requests, search again, pause and resume the downloads. Its
    webhook then also hears when an import stops and when a request waits for approval. Whoever
    may write to the agent decides as an admin (with ``people`` only those the users page names
    as admins for the agent), so it is off unless switched on."""
    deletions: bool = False
    """The agent may take an audiobook out of the library (``core/hermes/deletion.py``): its
    folder goes into the trash of the library, after a question that names it. For the same
    people as ``admin_tools``, but a switch of its own."""
    people: bool = False
    """"Personen unterscheiden": every tool asks who wrote, and AudioARR acts for that person as
    the users page allows it (``core/hermes/caller.py``): requests under their own login with
    their own rights and limits, only their own requests in the lists, a clear no for anyone
    else. Off: every message counts as the operator's (``user``)."""
    all_requests: bool = False
    """Report about every request, not only those the agent follows."""


class HermesAccessSettings(SettingsSection):
    """The access token of the agent. Managed only through ``/api/v1/hermes``, never through
    the general settings API: a hash is nothing to edit in a form."""

    section: ClassVar[str] = "hermes_access"

    token_hash: SecretStr | None = None
    """SHA-256 of the token. The token itself is shown once, when it is created."""


class FilmarrSettings(SettingsSection):
    """Filmarr, the sister app for films and series (``docs/filmarr.md``).

    AudioARR only reads from it, with Filmarr's API key: the shared overview of both apps and
    the films that belong to a book.
    """

    section: ClassVar[str] = "filmarr"
    secret_destinations: ClassVar[Mapping[str, tuple[str, ...]]] = {"api_key": ("url",)}

    url: BaseUrl = ""
    """How AudioARR reaches Filmarr, for example ``http://filmarr:8586``."""
    api_key: SecretStr | None = None
    """Filmarr's API key (Filmarr: Einstellungen → Anmeldung → API-Key)."""
    public_url: BaseUrl = ""
    """Address of Filmarr as people open it in the browser, for links into Filmarr. Empty: the
    connection address."""
    share_settings: bool = False
    """Let Filmarr fetch the access data this app has for the language model, the notification
    channels and the download services, so they are entered once (``docs/einstellungen-teilen.md``).
    Off after the installation: the values leave this app in plain text, and only for Filmarr's
    API key."""
    films_in_suggestions: bool = False
    """Let the row "Für dich von der KI" also go by the films and series the person watched in
    Filmarr (``docs/vorschlaege-gemeinsam.md``). Off after the installation: the titles go to the
    language model, and Filmarr hands out what a person watched to this app's request."""

    def configured(self) -> bool:
        return bool(self.url) and self.api_key is not None

    @property
    def link_url(self) -> str:
        """Base of every link into Filmarr, without a slash at the end."""
        return (self.public_url or self.url).rstrip("/")


class DashboardSettings(SettingsSection):
    """The shared overview of AudioARR and Filmarr (``docs/gesamtuebersicht.md``): whether this
    app shows the page, and how far back "Neu" reaches. Edited in the web UI (Einstellungen →
    Verbindungen)."""

    section: ClassVar[str] = "dashboard"

    enabled: bool = False
    """Show the page "Gesamtübersicht" in the navigation. Off after the installation. The
    feed Filmarr reads (``/api/v1/dashboard/feed``) works either way."""
    new_days: int = Field(default=7, ge=1, le=60)
    """"Neu" shows what arrived in this many days."""


class SettingsSearchSettings(SettingsSection):
    """The search in the settings (``docs/einstellungen.md#suche-in-den-einstellungen``). The
    search of this app's own settings is always there; this section only decides whether it also
    looks into the settings of the other app. Edited in the web UI (Einstellungen → Verbindungen).
    """

    section: ClassVar[str] = "settings_search"

    other_app: bool = False
    """Also search the settings of Filmarr, with a link to the hit there. Off after the
    installation (new features start off). Needs the connection to Filmarr.
    The index Filmarr reads (``/api/v1/settings-search/index``) works either way."""


class EbookSettings(SettingsSection):
    """E-books people ask for besides audiobooks (``core/ebooks``, ``docs/ebooks.md``)."""

    section: ClassVar[str] = "ebooks"

    enabled: bool = False
    """Offer e-books in the request app. Off after the installation (new features start off)."""
    folder: TrimmedStr = ""
    """Folder the e-books are filed into, as AudioARR sees it. A folder of its own: not the
    audiobook library and not inside it. Audiobookshelf can show it as a second library."""
    abs_library_id: TrimmedStr = ""
    """The Audiobookshelf library that shows ``folder``. With it, AudioARR has the library read
    after each e-book and links to the book there. Empty: no link."""
    portrait_covers: bool = True
    """Look up the upright cover of an e-book at Apple Books (``core/ebooks/covers.py``). The
    catalog only has the square cover of the audiobook."""


class UpdatesSettings(SettingsSection):
    """The hint that a newer release of AudioARR is out (``docs/updates.md``). Edited in the web
    UI (Einstellungen → Verbindungen)."""

    section: ClassVar[str] = "updates"

    enabled: bool = False
    """Ask GitHub for the releases and show a hint when a newer one exists. Off after the
    installation (new features start off): nothing is asked."""
    github_token: SecretStr | None = None
    """Optional: a public repository needs none. For a private one, a GitHub token that may
    read it (fine-grained, "Contents: Read-only")."""


class AppSettings(BaseModel):
    """All sections. To add one, add a field here: its name must equal ``section``."""

    model_config = ConfigDict(frozen=True)

    general: GeneralSettings = Field(default_factory=GeneralSettings)
    library: LibrarySettings = Field(default_factory=LibrarySettings)
    prowlarr: ProwlarrSettings = Field(default_factory=ProwlarrSettings)
    qbittorrent: QbittorrentSettings = Field(default_factory=QbittorrentSettings)
    sabnzbd: SabnzbdSettings = Field(default_factory=SabnzbdSettings)
    audiobookshelf: AudiobookshelfSettings = Field(default_factory=AudiobookshelfSettings)
    hardcover: HardcoverSettings = Field(default_factory=HardcoverSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    oidc: OidcSettings = Field(default_factory=OidcSettings)
    abs_login: AbsLoginSettings = Field(default_factory=AbsLoginSettings)
    proxy_auth: ProxyAuthSettings = Field(default_factory=ProxyAuthSettings)
    ai: AiSettings = Field(default_factory=AiSettings)
    searxng: SearxngSettings = Field(default_factory=SearxngSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    downloads: DownloadSettings = Field(default_factory=DownloadSettings)
    myanonamouse: MamSettings = Field(default_factory=MamSettings)
    portal: PortalSettings = Field(default_factory=PortalSettings)
    upgrades: UpgradeSettings = Field(default_factory=UpgradeSettings)
    roles: RolesSettings = Field(default_factory=RolesSettings)
    notifications: NotificationSettings = Field(default_factory=NotificationSettings)
    admin_push: AdminPushSettings = Field(default_factory=AdminPushSettings)
    ntfy: NtfySettings = Field(default_factory=NtfySettings)
    matrix: MatrixSettings = Field(default_factory=MatrixSettings)
    webhook: WebhookSettings = Field(default_factory=WebhookSettings)
    email: EmailSettings = Field(default_factory=EmailSettings)
    m4b: M4bSettings = Field(default_factory=M4bSettings)
    discover: DiscoverSettings = Field(default_factory=DiscoverSettings)
    push: PushSettings = Field(default_factory=PushSettings)
    hermes: HermesSettings = Field(default_factory=HermesSettings)
    hermes_access: HermesAccessSettings = Field(default_factory=HermesAccessSettings)
    adaptations: AdaptationsSettings = Field(default_factory=AdaptationsSettings)
    filmarr: FilmarrSettings = Field(default_factory=FilmarrSettings)
    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)
    settings_search: SettingsSearchSettings = Field(default_factory=SettingsSearchSettings)
    updates: UpdatesSettings = Field(default_factory=UpdatesSettings)
    ebooks: EbookSettings = Field(default_factory=EbookSettings)

    def sections(self) -> dict[str, SettingsSection]:
        return {name: getattr(self, name) for name in type(self).model_fields}


def section_classes() -> dict[str, type[SettingsSection]]:
    classes: dict[str, type[SettingsSection]] = {}
    for name, field in AppSettings.model_fields.items():
        section_class = field.annotation
        if not (isinstance(section_class, type) and issubclass(section_class, SettingsSection)):
            raise TypeError(f"AppSettings.{name} is not a settings section")
        if section_class.section != name:
            raise TypeError(f"AppSettings.{name} must be named {section_class.section!r}")
        classes[name] = section_class
    return classes
