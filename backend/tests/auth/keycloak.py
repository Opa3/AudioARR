"""A simulated Keycloak realm for the login tests (authorization code flow with PKCE)."""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://kc.test/realms/home"
CLIENT_ID = "audioarr"
CLIENT_SECRET = "kc-client-secret-for-tests-0123456789"


@dataclass
class _Grant:
    redirect_uri: str
    nonce: str
    code_challenge: str


@dataclass
class FakeKeycloak:
    """Answers like Keycloak. Change ``claims`` or the switches to provoke errors."""

    claims: dict[str, Any] = field(
        default_factory=lambda: {
            "sub": "c0ffee00-0000-4000-8000-000000000001",
            "preferred_username": "alex",
            "email": "alex@example.test",
            "groups": ["/audioarr", "/family"],
        }
    )
    issuer_in_metadata: str = ISSUER
    issuer_in_token: str = ISSUER
    audience: str | list[str] = CLIENT_ID
    expires_in: int = 300
    algorithm: str = "RS256"
    nonce_override: str | None = None
    sign_with_other_key: bool = False
    auth_methods: tuple[str, ...] = ("client_secret_basic", "client_secret_post")
    token_requests: list[httpx.Request] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-key-1"
        self._grants: dict[str, _Grant] = {}

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def authorize(self, authorization_url: str) -> tuple[str, str]:
        """What the browser does at Keycloak: returns ``(code, state)`` for the callback."""
        query = {
            key: values[0] for key, values in parse_qs(urlsplit(authorization_url).query).items()
        }
        assert authorization_url.startswith(f"{ISSUER}/protocol/openid-connect/auth?")
        assert query["response_type"] == "code"
        assert query["client_id"] == CLIENT_ID
        assert query["code_challenge_method"] == "S256"
        assert "openid" in query["scope"].split()
        code = secrets.token_urlsafe(16)
        self._grants[code] = _Grant(
            redirect_uri=query["redirect_uri"],
            nonce=query["nonce"],
            code_challenge=query["code_challenge"],
        )
        return code, query["state"]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/realms/home/.well-known/openid-configuration":
            return httpx.Response(200, json=self._metadata())
        if path == "/realms/home/protocol/openid-connect/certs":
            public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            encryption_key = {**public, "kid": "enc-key", "use": "enc", "alg": "RSA-OAEP"}
            return httpx.Response(
                200,
                json={
                    "keys": [
                        encryption_key,
                        {**public, "kid": self.kid, "use": "sig", "alg": "RS256"},
                    ]
                },
            )
        if path == "/realms/home/protocol/openid-connect/token":
            self.token_requests.append(request)
            return self._token(request)
        return httpx.Response(404)

    def _metadata(self) -> dict[str, Any]:
        base = f"{ISSUER}/protocol/openid-connect"
        return {
            "issuer": self.issuer_in_metadata,
            "authorization_endpoint": f"{base}/auth",
            "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/certs",
            "end_session_endpoint": f"{base}/logout",
            "id_token_signing_alg_values_supported": ["RS256", "HS256", "none"],
            "token_endpoint_auth_methods_supported": list(self.auth_methods),
        }

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        if not self._client_authenticated(request, form):
            return httpx.Response(401, json={"error": "invalid_client"})
        grant = self._grants.pop(form.get("code", ""), None)
        if grant is None or form.get("redirect_uri") != grant.redirect_uri:
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(
            b"="
        )
        if challenge.decode() != grant.code_challenge:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "PKCE"})
        return httpx.Response(
            200,
            json={
                "access_token": "kc-access-token-for-tests",
                "token_type": "Bearer",
                "id_token": self.id_token(nonce=self.nonce_override or grant.nonce),
            },
        )

    def _client_authenticated(self, request: httpx.Request, form: dict[str, str]) -> bool:
        header = request.headers.get("authorization", "")
        if header.startswith("Basic "):
            user, _, password = base64.b64decode(header[6:]).decode().partition(":")
            return (user, password) == (CLIENT_ID, CLIENT_SECRET)
        return form.get("client_id") == CLIENT_ID and form.get("client_secret") in (
            None,
            CLIENT_SECRET,
        )

    def id_token(self, *, nonce: str) -> str:
        now = int(time.time())
        payload = {
            "iss": self.issuer_in_token,
            "aud": self.audience,
            "iat": now,
            "exp": now + self.expires_in,
            "nonce": nonce,
            **self.claims,
        }
        if self.algorithm == "HS256":
            return jwt.encode(payload, CLIENT_SECRET, algorithm="HS256", headers={"kid": self.kid})
        if self.algorithm == "none":
            header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "kid": self.kid}).encode())
            body = base64.urlsafe_b64encode(json.dumps(payload).encode())
            return f"{header.rstrip(b'=').decode()}.{body.rstrip(b'=').decode()}."
        key = self.other_key if self.sign_with_other_key else self.key
        return jwt.encode(payload, key, algorithm="RS256", headers={"kid": self.kid})
