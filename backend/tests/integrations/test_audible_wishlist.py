"""The Audible wishlist as a list (AP-203): login, device, signed requests."""

import base64
import hashlib
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from audioarr.core.types import Language
from audioarr.integrations.base import IntegrationAuthError
from audioarr.integrations.lists.audible import (
    MARKETPLACES,
    AudibleDevice,
    AudibleLoginError,
    AudibleWishlistSource,
    authorization_code,
    client_id,
    deregister,
    register,
    sign,
    start_login,
)

DE = MARKETPLACES["de"]
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.TraditionalOpenSSL,
    serialization.NoEncryption(),
).decode()
DEVICE = AudibleDevice(
    serial="S" * 40,
    adp_token="{enc:adp}{key:x}{iv:y}{name:z}{serial:Mg==}",
    private_key=PEM,
    refresh_token="Atnr|refresh",
    device_name="Alex's Audible for iPhone",
    customer_name="Alex",
)


def verify(headers: httpx.Headers, method: str, path: str, body: bytes = b"") -> None:
    signature, stamp = headers["x-adp-signature"].split(":", 1)
    data = f"{method}\n{path}\n{stamp}\n{body.decode()}\n{DEVICE.adp_token}"
    KEY.public_key().verify(
        base64.b64decode(signature), data.encode(), padding.PKCS1v15(), hashes.SHA256()
    )
    assert headers["x-adp-token"] == DEVICE.adp_token
    assert headers["x-adp-alg"] == "SHA256withRSA:1.0"


def test_login_url_is_the_one_of_the_app_with_pkce() -> None:
    login = start_login(DE)
    parts = urlsplit(login.url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://www.amazon.de/ap/signin"
    query = {key: values[0] for key, values in parse_qs(parts.query).items()}
    assert query["openid.oa2.client_id"] == f"device:{client_id(login.serial)}"
    assert bytes.fromhex(client_id(login.serial)).decode() == f"{login.serial}#A2CZJZGLK2JJVM"
    assert len(login.serial) == 40 and login.serial.isalnum()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(login.verifier.encode()).digest())
    assert query["openid.oa2.code_challenge"] == challenge.rstrip(b"=").decode()
    assert query["openid.return_to"] == "https://www.amazon.de/ap/maplanding"
    assert query["openid.assoc_handle"] == "amzn_audible_ios_de"
    assert query["marketPlaceId"] == "AN7V1F1VY261K"
    assert start_login(DE).verifier != login.verifier
    assert start_login(MARKETPLACES["uk"]).url.startswith("https://www.amazon.co.uk/ap/signin?")


def test_authorization_code_from_the_pasted_address() -> None:
    pasted = (
        "https://www.amazon.de/ap/maplanding?openid.assoc_handle=amzn_audible_ios_de"
        "&openid.oa2.authorization_code=ANcodeXYZ&openid.mode=id_res"
    )
    assert authorization_code(f"  {pasted}\n") == "ANcodeXYZ"
    assert authorization_code("openid.oa2.authorization_code=ANabc") == "ANabc"
    with pytest.raises(AudibleLoginError, match="fehlt der Code"):
        authorization_code("https://www.amazon.de/ap/signin?foo=bar")


def test_signature_verifies_with_the_device_key() -> None:
    headers = sign(
        "GET", "/1.0/wishlist?page=0", b"", DEVICE, now=datetime(2026, 11, 19, tzinfo=UTC)
    )
    verify(httpx.Headers(headers), "GET", "/1.0/wishlist?page=0")
    assert headers["x-adp-signature"].endswith(":2026-11-19T00:00:00+00:00Z")


async def test_register_trades_the_code_for_a_device() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.amazon.de/auth/register"
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "response": {
                    "success": {
                        "tokens": {
                            "mac_dms": {"adp_token": "ADP", "device_private_key": PEM},
                            "bearer": {
                                "access_token": "Atna|a",
                                "refresh_token": "Atnr|r",
                                "expires_in": "3600",
                            },
                            "website_cookies": [{"Name": "x", "Value": "y"}],
                        },
                        "extensions": {
                            "device_info": {"device_name": "Alex's Audible for iPhone"},
                            "customer_info": {"name": "Alex", "user_id": "amzn1.account.X"},
                        },
                    }
                }
            },
        )

    login = start_login(DE)
    device = await register(DE, login, "ANcode", transport=httpx.MockTransport(handler))
    assert device.adp_token == "ADP"
    assert device.refresh_token == "Atnr|r"
    assert device.customer_name == "Alex"
    assert device.serial == login.serial
    assert "access_token" not in device.to_secret()
    auth = seen["auth_data"]
    assert isinstance(auth, dict)
    assert auth["authorization_code"] == "ANcode"
    assert auth["code_verifier"] == login.verifier
    assert auth["client_id"] == client_id(login.serial)
    registration = seen["registration_data"]
    assert isinstance(registration, dict)
    assert registration["device_serial"] == login.serial
    assert registration["device_type"] == "A2CZJZGLK2JJVM"


async def test_register_refused_says_to_log_in_again() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(400, json={"response": {}}))
    with pytest.raises(AudibleLoginError, match="noch einmal anmelden"):
        await register(DE, start_login(DE), "old", transport=transport)


def _product(asin: str, title: str, **extra: object) -> dict[str, object]:
    return {
        "asin": asin,
        "title": title,
        "authors": [{"name": "Patrick Rothfuss", "asin": "B001"}],
        "language": "german",
        "product_images": {"500": f"https://m.media-amazon.com/{asin}.jpg"},
        **extra,
    }


async def test_wishlist_pages_are_read_with_signed_requests() -> None:
    first = [_product(f"B0WISH{index:04d}", f"Buch {index}") for index in range(50)]
    second = [
        _product("B0WISH0049", "Buch 49"),
        _product("B0ENGLISH1", "An English Book", language="English"),
        {"asin": "kaputt", "title": "x"},
    ]
    pages = {"0": first, "1": second}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.audible.de"
        verify(request.headers, "GET", request.url.raw_path.decode())
        assert request.url.params["sort_by"] == "-DateAdded"
        return httpx.Response(200, json={"products": pages[request.url.params["page"]]})

    async with AudibleWishlistSource(DE, DEVICE, transport=httpx.MockTransport(handler)) as source:
        entries = await source.entries()
    assert len(entries) == 51
    assert entries[0].asin == "B0WISH0000"
    assert entries[0].external_id == "B0WISH0000"
    assert entries[0].authors == ("Patrick Rothfuss",)
    assert entries[0].url == "https://www.audible.de/pd/B0WISH0000"
    assert entries[0].editions[0].language is Language.DE
    assert entries[-1].editions[0].language is Language.EN


async def test_wishlist_of_a_removed_device_asks_to_connect_again() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(401))
    async with AudibleWishlistSource(DE, DEVICE, transport=transport) as source:
        with pytest.raises(IntegrationAuthError, match="neu mit Audible verbinden"):
            await source.entries()


async def test_deregister_refreshes_the_token_first() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/auth/token":
            form = parse_qs(request.content.decode())
            assert form["source_token"] == ["Atnr|refresh"]
            assert form["requested_token_type"] == ["access_token"]
            return httpx.Response(200, json={"access_token": "Atna|fresh", "expires_in": 3600})
        assert request.headers["x-amz-access-token"] == "Atna|fresh"
        assert json.loads(request.content) == {"deregister_all_existing_accounts": False}
        return httpx.Response(200, json={"response": {"success": {}}})

    await deregister(DE, DEVICE, transport=httpx.MockTransport(handler))
    assert calls == ["/auth/token", "/auth/deregister"]
