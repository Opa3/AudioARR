"""The Audible wishlist ("Merkzettel", AP-203).

Audible has no public API for it. The apps read it from ``api.audible.<domain>/1.0/wishlist``
as a registered device, and AudioARR does the same, the way the Python library ``audible`` by
mkb79 does it (read as reference, not used):

1. ``start_login`` builds the Amazon login of the iPhone app with PKCE. The person opens it in
   their browser and signs in at Amazon; AudioARR never sees the password. The browser ends on
   ``/ap/maplanding`` with ``openid.oa2.authorization_code`` in the address.
2. ``register`` trades the pasted address for a device: an ``adp_token`` and an RSA key that
   sign each request, and a refresh token. They stay encrypted with the list.
3. ``AudibleWishlistSource`` reads the wishlist with signed requests. Its entries carry the ASIN,
   so they need no search (AP-204).
4. ``deregister`` removes the device from the Amazon account again when the list goes.
"""

import base64
import hashlib
import secrets
import string
from collections.abc import Generator, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time
from types import TracebackType
from typing import Any, Self
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.http import build_client, request, request_json
from audioarr.integrations.lists.base import ListEdition, ListEntry
from audioarr.logging import register_secret

SYSTEM = "Audible"

# What the iPhone app says about itself (audible 0.13.1, ``_device.py``).
APP_VERSION = "4.60"
OS_VERSION = "26.2"
SOFTWARE_VERSION = "46000856"
DEVICE_TYPE = "A2CZJZGLK2JJVM"

PAGE_SIZE = 50
MAX_PAGES = 20
"""1000 entries."""
_GROUPS = "contributors,media,product_attrs,product_desc"
_LANGUAGES = {"german": Language.DE, "english": Language.EN}
_ASIN_LENGTH = 10


@dataclass(frozen=True, slots=True)
class Marketplace:
    code: str
    domain: str
    marketplace_id: str

    @property
    def amazon(self) -> str:
        return f"https://www.amazon.{self.domain}"

    @property
    def api(self) -> str:
        """Device registration and tokens."""
        return f"https://api.amazon.{self.domain}"

    @property
    def audible(self) -> str:
        return f"https://api.audible.{self.domain}"


MARKETPLACES: dict[str, Marketplace] = {
    "de": Marketplace("de", "de", "AN7V1F1VY261K"),
    "us": Marketplace("us", "com", "AF2M0KC94RCEA"),
    "uk": Marketplace("uk", "co.uk", "A2I9A3Q2GNFNGQ"),
}


class AudibleLoginError(ValueError):
    """The pasted address or the registration failed. The message is for the UI."""


@dataclass(frozen=True, slots=True)
class AudibleLogin:
    """A login that has started: the address to open and what the registration needs later."""

    url: str
    verifier: str
    serial: str


@dataclass(frozen=True, slots=True)
class AudibleDevice:
    """A registered device. Everything but the names is a secret."""

    serial: str
    adp_token: str
    private_key: str
    refresh_token: str
    device_name: str | None = None
    customer_name: str | None = None

    def to_secret(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_secret(cls, data: Mapping[str, Any]) -> "AudibleDevice":
        try:
            return cls(
                serial=str(data["serial"]),
                adp_token=str(data["adp_token"]),
                private_key=str(data["private_key"]),
                refresh_token=str(data["refresh_token"]),
                device_name=data.get("device_name"),
                customer_name=data.get("customer_name"),
            )
        except KeyError:
            raise AudibleLoginError("Die Verbindung zu Audible ist unvollständig") from None

    def register_secrets(self) -> None:
        for value in (self.adp_token, self.private_key, self.refresh_token):
            register_secret(value)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def device_serial() -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(40))


def client_id(serial: str) -> str:
    return (serial.encode() + f"#{DEVICE_TYPE}".encode()).hex()


def start_login(marketplace: Marketplace) -> AudibleLogin:
    """The Amazon login of the Audible app for a new device, with PKCE."""
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    serial = device_serial()
    params = {
        "openid.oa2.response_type": "code",
        "openid.oa2.code_challenge_method": "S256",
        "openid.oa2.code_challenge": challenge,
        "openid.return_to": f"{marketplace.amazon}/ap/maplanding",
        "openid.assoc_handle": f"amzn_audible_ios_{marketplace.code}",
        "openid.identity": "http://specs.openid.net/auth/2.0/identifier_select",
        "pageId": "amzn_audible_ios",
        "accountStatusPolicy": "P1",
        "openid.claimed_id": "http://specs.openid.net/auth/2.0/identifier_select",
        "openid.mode": "checkid_setup",
        "openid.ns.oa2": "http://www.amazon.com/ap/ext/oauth/2",
        "openid.oa2.client_id": f"device:{client_id(serial)}",
        "openid.ns.pape": "http://specs.openid.net/extensions/pape/1.0",
        "marketPlaceId": marketplace.marketplace_id,
        "openid.oa2.scope": "device_auth_access",
        "forceMobileLayout": "true",
        "openid.ns": "http://specs.openid.net/auth/2.0",
        "openid.pape.max_auth_age": "0",
    }
    url = f"{marketplace.amazon}/ap/signin?{urlencode(params)}"
    return AudibleLogin(url=url, verifier=verifier, serial=serial)


def authorization_code(pasted: str) -> str:
    """The code from the address the browser shows after the Amazon login."""
    text = pasted.strip()
    query = urlsplit(text).query if "://" in text else text.lstrip("?")
    codes = parse_qs(query).get("openid.oa2.authorization_code", [])
    code = next(iter(codes), "").strip()
    if not code:
        raise AudibleLoginError(
            "In der Adresse fehlt der Code. Bitte die ganze Adresse aus der Adresszeile kopieren, "
            "nachdem Amazon nach der Anmeldung auf eine leere Seite oder „Seite nicht gefunden“ "
            "geleitet hat."
        )
    register_secret(code)
    return code


def _registration_body(login: AudibleLogin, code: str, marketplace: Marketplace) -> dict[str, Any]:
    return {
        "requested_token_type": [
            "bearer",
            "mac_dms",
            "website_cookies",
            "store_authentication_cookie",
        ],
        "cookies": {"website_cookies": [], "domain": f".amazon.{marketplace.domain}"},
        "registration_data": {
            "domain": "Device",
            "app_version": APP_VERSION,
            "device_serial": login.serial,
            "device_type": DEVICE_TYPE,
            # Shown in the device list of the Amazon account, e.g. "Alex's Audible for iPhone".
            "device_name": (
                "%FIRST_NAME%%FIRST_NAME_POSSESSIVE_STRING%%DUPE_STRATEGY_1ST%Audible for iPhone"
            ),
            "os_version": OS_VERSION,
            "software_version": SOFTWARE_VERSION,
            "device_model": "iPhone",
            "app_name": "Audible",
        },
        "auth_data": {
            "client_id": client_id(login.serial),
            "authorization_code": code,
            "code_verifier": login.verifier,
            "code_algorithm": "SHA-256",
            "client_domain": "DeviceLegacy",
        },
        "requested_extensions": ["device_info", "customer_info"],
    }


async def register(
    marketplace: Marketplace,
    login: AudibleLogin,
    code: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AudibleDevice:
    """Register AudioARR as a device of the Amazon account that just logged in."""
    register_secret(login.verifier)
    async with build_client(marketplace.api, transport=transport) as client:
        try:
            data = await request_json(
                client,
                "POST",
                "/auth/register",
                system=SYSTEM,
                json=_registration_body(login, code, marketplace),
            )
        except IntegrationResponseError as exc:
            if exc.status_code in (400, 401, 403):
                raise AudibleLoginError(
                    "Amazon hat die Anmeldung nicht angenommen. Der Code gilt nur kurz und nur "
                    "einmal: bitte noch einmal anmelden."
                ) from None
            raise
        except IntegrationAuthError:
            raise AudibleLoginError(
                "Amazon hat die Anmeldung abgelehnt: bitte noch einmal anmelden."
            ) from None
    try:
        success = data["response"]["success"]
        tokens = success["tokens"]
        device = AudibleDevice(
            serial=login.serial,
            adp_token=str(tokens["mac_dms"]["adp_token"]),
            private_key=str(tokens["mac_dms"]["device_private_key"]),
            refresh_token=str(tokens["bearer"]["refresh_token"]),
            device_name=_text((success.get("extensions") or {}).get("device_info"), "device_name"),
            customer_name=_text((success.get("extensions") or {}).get("customer_info"), "name"),
        )
    except (KeyError, TypeError):
        raise IntegrationResponseError(
            "Audible: die Antwort zur Anmeldung ist unvollständig"
        ) from None
    device.register_secrets()
    return device


def _text(data: Any, key: str) -> str | None:
    if not isinstance(data, Mapping):
        return None
    value = data.get(key)
    return str(value)[:200] if value else None


async def deregister(
    marketplace: Marketplace,
    device: AudibleDevice,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Remove the device from the Amazon account. Needs a fresh access token first."""
    device.register_secrets()
    async with build_client(marketplace.api, transport=transport) as client:
        token = await request_json(
            client,
            "POST",
            "/auth/token",
            system=SYSTEM,
            data={
                "app_name": "Audible",
                "app_version": APP_VERSION,
                "source_token": device.refresh_token,
                "requested_token_type": "access_token",
                "source_token_type": "refresh_token",
            },
        )
        access = token.get("access_token") if isinstance(token, Mapping) else None
        if not access:
            raise IntegrationResponseError("Audible: kein Zugriffstoken zum Abmelden")
        register_secret(str(access))
        await request(
            client,
            "POST",
            "/auth/deregister",
            system=SYSTEM,
            json={"deregister_all_existing_accounts": False},
            headers={"x-amz-access-token": str(access)},
        )


def sign(
    method: str, path: str, body: bytes, device: AudibleDevice, *, now: datetime | None = None
) -> dict[str, str]:
    """The headers that make a request one of the registered device.

    The date is written like the reference library does (``isoformat`` plus ``Z``).
    """
    stamp = (now or datetime.now(UTC)).isoformat("T") + "Z"
    data = f"{method}\n{path}\n{stamp}\n{body.decode('utf-8')}\n{device.adp_token}"
    key = serialization.load_pem_private_key(device.private_key.encode(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise IntegrationResponseError("Audible: der Geräteschlüssel ist kein RSA-Schlüssel")
    signature = key.sign(data.encode(), padding.PKCS1v15(), hashes.SHA256())
    return {
        "x-adp-token": device.adp_token,
        "x-adp-alg": "SHA256withRSA:1.0",
        "x-adp-signature": f"{base64.b64encode(signature).decode()}:{stamp}",
    }


class _DeviceAuth(httpx.Auth):
    requires_request_body = True

    def __init__(self, device: AudibleDevice) -> None:
        self._device = device

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        request.headers.update(
            sign(request.method, request.url.raw_path.decode(), request.content, self._device)
        )
        yield request


class AudibleWishlistSource:
    """Reads the wishlist of a registered device, newest first."""

    name = SYSTEM

    def __init__(
        self,
        marketplace: Marketplace,
        device: AudibleDevice,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        device.register_secrets()
        self._marketplace = marketplace
        self._auth = _DeviceAuth(device)
        self._client = build_client(marketplace.audible, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def entries(self) -> list[ListEntry]:
        found: dict[str, ListEntry] = {}
        for page in range(MAX_PAGES):
            products = await self._page(page)
            entries = (_entry(product, self._marketplace) for product in products)
            new = [entry for entry in entries if entry and entry.external_id not in found]
            for entry in new:
                found[entry.external_id] = entry
            if len(products) < PAGE_SIZE or not new:
                break
        return list(found.values())

    async def _page(self, page: int) -> list[Mapping[str, Any]]:
        try:
            data = await request_json(
                self._client,
                "GET",
                "/1.0/wishlist",
                system=SYSTEM,
                params={
                    "num_results": PAGE_SIZE,
                    "page": page,
                    "response_groups": _GROUPS,
                    "sort_by": "-DateAdded",
                },
                auth=self._auth,
            )
        except IntegrationAuthError as exc:
            raise IntegrationAuthError(
                "Audible: Die Verbindung gilt nicht mehr (Gerät in Amazon entfernt?). Bitte die "
                "Liste neu mit Audible verbinden.",
                status_code=exc.status_code,
            ) from None
        products = data.get("products") if isinstance(data, Mapping) else None
        if not isinstance(products, list):
            raise IntegrationResponseError("Audible: Antwort zur Wunschliste ohne Produkte")
        return [product for product in products if isinstance(product, Mapping)]


def _entry(product: Mapping[str, Any], marketplace: Marketplace) -> ListEntry | None:
    asin = str(product.get("asin") or "").strip().upper()
    title = str(product.get("title") or "").strip()
    if len(asin) != _ASIN_LENGTH or not asin.isalnum() or not title:
        return None
    language = _LANGUAGES.get(str(product.get("language") or "").casefold())
    images = product.get("product_images")
    cover = None
    if isinstance(images, Mapping):
        cover = next((str(url) for url in images.values() if url), None)
    return ListEntry(
        external_id=asin,
        title=title[:500],
        authors=tuple(_names(product.get("authors"))),
        asin=asin,
        editions=(ListEdition(asin=asin, language=language),),
        added_at=_added(product),
        url=f"https://www.audible.{marketplace.domain}/pd/{asin}",
        cover_url=cover,
    )


def _names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names = [str(item.get("name")).strip() for item in value if isinstance(item, Mapping)]
    return [name for name in names if name and name != "None"][:5]


def _added(product: Mapping[str, Any]) -> datetime | None:
    for key in ("added_timestamp", "date_added"):
        value = product.get(key)
        if not value:
            continue
        try:
            when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            try:
                day = date.fromisoformat(str(value)[:10])
            except ValueError:
                continue
            when = datetime.combine(day, time(12), tzinfo=UTC)
        return when if when.tzinfo else when.replace(tzinfo=UTC)
    return None
