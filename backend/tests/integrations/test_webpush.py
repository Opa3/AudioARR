"""Web Push: encryption against RFC 8291, VAPID against RFC 8292, sending."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from audioarr.integrations.base import IntegrationUnavailableError
from audioarr.integrations.notify.webpush import (
    InvalidSubscriptionError,
    PushMessage,
    SubscriptionGoneError,
    VapidKeys,
    WebPushSender,
    b64url_decode,
    b64url_encode,
    check_endpoint,
    check_keys,
    encrypt,
)

# RFC 8291, appendix A.
PLAINTEXT = b"When I grow up, I want to be a watermelon"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
UA_PUBLIC = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
)
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS"
    "6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qu"
    "lcy4a-fN"
)
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc:def"
NOW = datetime(2026, 11, 19, 8, 0, tzinfo=UTC)


def _key(value: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(b64url_decode(value), "big"), ec.SECP256R1())


def _decrypt(body: bytes, ua_private: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """What the browser does (RFC 8291, section 3.4), written down independently."""
    salt, idlen = body[:16], body[20]
    as_public = body[21 : 21 + idlen]
    ciphertext = body[21 + idlen :]
    numbers = ua_private.public_key().public_numbers()
    ua_public = b"\x04" + numbers.x.to_bytes(32, "big") + numbers.y.to_bytes(32, "big")
    shared = ua_private.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
    )
    ikm = HKDF(
        hashes.SHA256(), 32, salt=auth, info=b"WebPush: info\x00" + ua_public + as_public
    ).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt=salt, info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt=salt, info=b"Content-Encoding: nonce\x00").derive(ikm)
    padded = AESGCM(cek).decrypt(nonce, ciphertext, None)
    return padded.rstrip(b"\x00")[:-1]


def test_encryption_matches_the_rfc() -> None:
    body = encrypt(
        PLAINTEXT,
        b64url_decode(UA_PUBLIC),
        b64url_decode(AUTH),
        salt=b64url_decode(SALT),
        server_key=_key(AS_PRIVATE),
    )
    assert b64url_encode(body) == BODY


def test_a_browser_can_read_the_message() -> None:
    browser = ec.generate_private_key(ec.SECP256R1())
    numbers = browser.public_key().public_numbers()
    public = b"\x04" + numbers.x.to_bytes(32, "big") + numbers.y.to_bytes(32, "big")
    auth = b"0123456789abcdef"
    body = encrypt("Grüße „aus“ AudioARR".encode(), public, auth)
    assert _decrypt(body, browser, auth).decode() == "Grüße „aus“ AudioARR"
    assert _decrypt(encrypt(PLAINTEXT, public, auth), browser, auth) == PLAINTEXT


def test_messages_that_do_not_fit_are_refused() -> None:
    with pytest.raises(ValueError, match="too long"):
        encrypt(b"x" * 4000, b64url_decode(UA_PUBLIC), b64url_decode(AUTH))


def test_keys_survive_storing() -> None:
    keys = VapidKeys.generate()
    again = VapidKeys.from_private(keys.private_value)
    assert again.public_key == keys.public_key
    assert len(b64url_decode(keys.public_key)) == 65


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/x",
        "https://updates.push.services.mozilla.com/wpush/v2/x",
        "https://web.push.apple.com/QOx",
        "https://wns2-par02p.notify.windows.com/w/?token=x",
    ],
)
def test_known_push_services_are_accepted(endpoint: str) -> None:
    assert check_endpoint(endpoint) == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/x",
        "https://192.168.1.10/push",
        "https://abs.lan/api",
        "https://fcm.googleapis.com.evil.example/x",
        "https://user:pw@fcm.googleapis.com/x",
        "fcm.googleapis.com/x",
    ],
)
def test_other_addresses_are_refused(endpoint: str) -> None:
    with pytest.raises(InvalidSubscriptionError):
        check_endpoint(endpoint)


def test_broken_keys_are_refused() -> None:
    with pytest.raises(InvalidSubscriptionError):
        check_keys("abc", AUTH)
    with pytest.raises(InvalidSubscriptionError):
        check_keys(UA_PUBLIC, "c2hvcnQ")


async def test_sending_posts_an_encrypted_signed_message() -> None:
    keys = VapidKeys.generate()
    browser = _key(UA_PRIVATE)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201)

    sender = WebPushSender(
        keys, "https://audioarr.example.org", transport=httpx.MockTransport(handler)
    )
    message = PushMessage(title="„Die Jagd“ ist da", body="Jetzt hören", url="https://a/x", tag="t")
    await sender.send(ENDPOINT, UA_PUBLIC, AUTH, message, now=NOW, topic="wish-1")
    await sender.aclose()

    [request] = seen
    assert str(request.url) == ENDPOINT
    assert request.headers["content-encoding"] == "aes128gcm"
    assert request.headers["ttl"] == "86400"
    assert request.headers["urgency"] == "normal"
    assert request.headers["topic"] == "wish-1"
    payload = json.loads(_decrypt(request.content, browser, b64url_decode(AUTH)))
    assert payload == {
        "title": "„Die Jagd“ ist da",
        "body": "Jetzt hören",
        "url": "https://a/x",
        "tag": "t",
    }

    scheme, _, rest = request.headers["authorization"].partition(" ")
    assert scheme == "vapid"
    fields = dict(part.split("=", 1) for part in rest.split(", "))
    assert fields["k"] == keys.public_key
    head, claims, signature = fields["t"].split(".")
    assert json.loads(b64url_decode(claims)) == {
        "aud": "https://fcm.googleapis.com",
        "exp": int(NOW.timestamp()) + 12 * 3600,
        "sub": "https://audioarr.example.org",
    }
    raw = b64url_decode(signature)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    keys.private_key.public_key().verify(
        der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())
    )


@pytest.mark.parametrize("status", [404, 410])
async def test_a_gone_subscription_is_reported(status: int) -> None:
    sender = WebPushSender(
        VapidKeys.generate(),
        "mailto:a@example.org",
        transport=httpx.MockTransport(lambda _: httpx.Response(status)),
    )
    with pytest.raises(SubscriptionGoneError):
        await sender.send(ENDPOINT, UA_PUBLIC, AUTH, PushMessage("t", "b"), now=NOW)


async def test_a_server_error_is_worth_retrying() -> None:
    sender = WebPushSender(
        VapidKeys.generate(),
        "mailto:a@example.org",
        transport=httpx.MockTransport(lambda _: httpx.Response(503)),
    )
    with pytest.raises(IntegrationUnavailableError):
        await sender.send(ENDPOINT, UA_PUBLIC, AUTH, PushMessage("t", "b"), now=NOW)


def test_long_texts_are_shortened() -> None:
    payload = json.loads(PushMessage("t", "x" * 5000).payload())
    assert len(payload["body"]) == 1000
