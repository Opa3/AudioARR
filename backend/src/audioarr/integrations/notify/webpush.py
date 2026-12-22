"""Web Push to browsers and the installed app (AP-192), without a third-party service.

AudioARR sends each message straight to the push service of the browser that subscribed
(Google, Mozilla, Apple, Microsoft). Three standards:

- RFC 8030: one ``POST`` to the subscription's endpoint, with ``TTL`` and ``Urgency``.
- RFC 8292 (VAPID): a JWT signed with AudioARR's own P-256 key proves who sends. The key pair
  is created at the first start (``core/notifications/push.py``).
- RFC 8291: the payload is encrypted for the browser (ECDH with its ``p256dh`` key, its
  ``auth`` secret, AES-128-GCM in one ``aes128gcm`` record, RFC 8188), so the push service
  cannot read it.

Endpoints come from the browser of a logged-in person. So that nobody can make AudioARR post
to an address of their choosing, only the hosts of the known push services are accepted
(``PUSH_SERVICE_HOSTS``).
"""

import base64
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, hmac
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from audioarr.integrations.base import IntegrationError, IntegrationResponseError
from audioarr.integrations.http import build_client, request

SYSTEM = "Web Push"
RECORD_SIZE = 4096
"""Size of the one record. Push services accept at least 4096 bytes of body."""
MAX_PLAINTEXT = RECORD_SIZE - 86 - 17
"""Header (86), padding delimiter (1) and the GCM tag (16) leave this much for the payload."""
JWT_LIFETIME = timedelta(hours=12)
"""RFC 8292 allows at most 24 hours."""
PUSH_SERVICE_HOSTS = (
    "fcm.googleapis.com",
    "android.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)
"""Hosts (and their subdomains) a subscription may point to: Chrome, Edge (also FCM),
Firefox, Safari and the installed app on iOS, legacy Edge."""

type Urgency = Literal["very-low", "low", "normal", "high"]


class InvalidSubscriptionError(ValueError):
    """The browser's subscription is unusable: wrong endpoint or keys."""


class SubscriptionGoneError(IntegrationError):
    """The push service no longer knows the subscription (HTTP 404 or 410): delete it."""


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    numbers = key.public_numbers()
    return b"\x04" + numbers.x.to_bytes(32, "big") + numbers.y.to_bytes(32, "big")


def _hmac_sha256(key: bytes, data: bytes) -> bytes:
    mac = hmac.HMAC(key, hashes.SHA256())
    mac.update(data)
    return mac.finalize()


@dataclass(frozen=True, slots=True)
class VapidKeys:
    """AudioARR's key pair for VAPID. The browser gets ``public_key`` as
    ``applicationServerKey`` and only accepts messages signed with the matching private key."""

    private_key: ec.EllipticCurvePrivateKey

    @classmethod
    def generate(cls) -> "VapidKeys":
        return cls(ec.generate_private_key(ec.SECP256R1()))

    @classmethod
    def from_private(cls, encoded: str) -> "VapidKeys":
        """From the 32 bytes of the private value, base64url (as ``private_value`` gives it)."""
        value = int.from_bytes(b64url_decode(encoded), "big")
        return cls(ec.derive_private_key(value, ec.SECP256R1()))

    @property
    def private_value(self) -> str:
        return b64url_encode(self.private_key.private_numbers().private_value.to_bytes(32, "big"))

    @property
    def public_key(self) -> str:
        """Uncompressed point (65 bytes), base64url: what ``pushManager.subscribe`` takes."""
        return b64url_encode(_public_bytes(self.private_key.public_key()))


def check_endpoint(endpoint: str) -> str:
    """The endpoint if it is an HTTPS address of a known push service."""
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        raise InvalidSubscriptionError("Push-Adresse muss eine HTTPS-Adresse sein")
    if not any(host == known or host.endswith("." + known) for known in PUSH_SERVICE_HOSTS):
        raise InvalidSubscriptionError(f"Unbekannter Push-Dienst: {host}")
    return endpoint


def check_keys(p256dh: str, auth: str) -> tuple[bytes, bytes]:
    """The browser's public key (65 bytes) and auth secret (16 bytes), decoded."""
    try:
        public = b64url_decode(p256dh)
        secret = b64url_decode(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
    except ValueError as exc:
        raise InvalidSubscriptionError("Schlüssel der Push-Anmeldung sind ungültig") from exc
    if len(public) != 65 or len(secret) != 16:
        raise InvalidSubscriptionError("Schlüssel der Push-Anmeldung sind ungültig")
    return public, secret


def encrypt(
    plaintext: bytes,
    ua_public: bytes,
    auth_secret: bytes,
    *,
    salt: bytes | None = None,
    server_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """The request body for one message (RFC 8291 with one ``aes128gcm`` record).

    ``salt`` and ``server_key`` are new for every message; tests pass fixed ones.
    """
    if len(plaintext) > MAX_PLAINTEXT:
        raise ValueError(f"Push message too long ({len(plaintext)} > {MAX_PLAINTEXT} bytes)")
    salt = salt if salt is not None else os.urandom(16)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _public_bytes(server_key.public_key())
    browser_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    ecdh_secret = server_key.exchange(ec.ECDH(), browser_key)

    prk_key = _hmac_sha256(auth_secret, ecdh_secret)
    key_info = b"WebPush: info\x00" + ua_public + as_public
    ikm = _hmac_sha256(prk_key, key_info + b"\x01")
    prk = _hmac_sha256(salt, ikm)
    cek = _hmac_sha256(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac_sha256(prk, b"Content-Encoding: nonce\x00\x01")[:12]

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + ciphertext


def vapid_authorization(endpoint: str, keys: VapidKeys, subject: str, *, now: datetime) -> str:
    """``Authorization`` header for the push service of ``endpoint`` (RFC 8292)."""
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "exp": int((now + JWT_LIFETIME).timestamp()),
        "sub": subject,
    }
    header = {"typ": "JWT", "alg": "ES256"}
    signing_input = ".".join(
        b64url_encode(json.dumps(part, separators=(",", ":")).encode()) for part in (header, claims)
    )
    der = keys.private_key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    signature = b64url_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={signing_input}.{signature}, k={keys.public_key}"


@dataclass(frozen=True, slots=True)
class PushMessage:
    """What the service worker shows (``frontend/src/lib/push/worker.ts``)."""

    title: str
    body: str
    url: str | None = None
    """Page that opens on a click."""
    tag: str | None = None
    """A newer message with the same tag replaces the older one on the device."""

    def payload(self) -> bytes:
        body = self.body if len(self.body) <= 1000 else self.body[:999] + "…"
        data = {"title": self.title[:200], "body": body, "url": self.url, "tag": self.tag}
        return json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False).encode()


class WebPushSender:
    """Sends messages with AudioARR's VAPID keys. The caller closes it."""

    name = "Web Push"

    def __init__(
        self,
        keys: VapidKeys,
        subject: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._keys = keys
        self._subject = subject
        self._client = build_client("", transport=transport)

    async def send(
        self,
        endpoint: str,
        p256dh: str,
        auth: str,
        message: PushMessage,
        *,
        now: datetime,
        ttl: timedelta = timedelta(days=1),
        urgency: Urgency = "normal",
        topic: str | None = None,
    ) -> None:
        """Raises ``SubscriptionGoneError`` when the subscription is gone,
        ``InvalidSubscriptionError`` for one that is unusable, ``IntegrationError`` else."""
        check_endpoint(endpoint)
        ua_public, auth_secret = check_keys(p256dh, auth)
        body = encrypt(message.payload(), ua_public, auth_secret)
        headers = {
            "TTL": str(int(ttl.total_seconds())),
            "Urgency": urgency,
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "Authorization": vapid_authorization(endpoint, self._keys, self._subject, now=now),
        }
        if topic:
            headers["Topic"] = topic[:32]
        try:
            await request(
                self._client, "POST", endpoint, system=SYSTEM, content=body, headers=headers
            )
        except IntegrationResponseError as exc:
            if exc.status_code in (404, 410):
                raise SubscriptionGoneError(
                    f"{SYSTEM}: Gerät ist nicht mehr angemeldet (HTTP {exc.status_code})",
                    status_code=exc.status_code,
                ) from exc
            raise

    async def aclose(self) -> None:
        await self._client.aclose()
