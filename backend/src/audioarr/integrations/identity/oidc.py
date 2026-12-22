"""OpenID Connect login (authorization code flow with PKCE), written against Keycloak.

The ID token comes straight from the token endpoint and is still verified completely:
signature against the provider's JWKS, issuer, audience, expiry and nonce. Only asymmetric
signature algorithms are accepted, so a token signed with the client secret or with ``none``
is refused.
"""

import base64
import hashlib
import hmac
import logging
import secrets
from collections.abc import Sequence
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, ValidationError

from audioarr.integrations.base import ConnectionTestResult, IntegrationError
from audioarr.integrations.http import build_client, request_json
from audioarr.integrations.identity.base import (
    AuthorizationRequest,
    IdentityClaims,
    IdentityTokenError,
)
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

_ASYMMETRIC_ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
_CLOCK_SKEW_SECONDS = 60


class ProviderMetadata(BaseModel):
    """The part of ``/.well-known/openid-configuration`` that AudioARR uses."""

    model_config = ConfigDict(extra="ignore")

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    end_session_endpoint: str | None = None
    id_token_signing_alg_values_supported: tuple[str, ...] = ("RS256",)
    token_endpoint_auth_methods_supported: tuple[str, ...] = ("client_secret_basic",)


class OidcProvider:
    """Implements ``IdentityProvider`` for one OpenID Connect client."""

    def __init__(
        self,
        issuer_url: str,
        client_id: str,
        client_secret: str | None = None,
        *,
        name: str = "Keycloak",
        username_claim: str = "preferred_username",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self._issuer = issuer_url.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._username_claim = username_claim
        register_secret(client_secret)
        self._client = build_client(self._issuer, transport=transport)
        self._metadata: ProviderMetadata | None = None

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
            metadata = await self.metadata()
            await self._signing_keys(metadata)
        except IntegrationError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        return ConnectionTestResult(ok=True, message=f"{self.name}: {metadata.issuer}")

    async def metadata(self) -> ProviderMetadata:
        if self._metadata is None:
            payload = await request_json(
                self._client,
                "GET",
                f"{self._issuer}/.well-known/openid-configuration",
                system=self.name,
            )
            try:
                metadata = ProviderMetadata.model_validate(payload)
            except ValidationError:
                raise IdentityTokenError(
                    f"{self.name}: the address answers, but it is not an OpenID Connect issuer"
                ) from None
            if metadata.issuer.rstrip("/") != self._issuer:
                # Required by the specification: tokens name the issuer from the metadata.
                raise IdentityTokenError(
                    f"{self.name}: the issuer reports a different address ({metadata.issuer})"
                )
            self._metadata = metadata
        return self._metadata

    async def authorization_request(
        self, redirect_uri: str, *, scopes: Sequence[str] = ("openid", "profile", "email")
    ) -> AuthorizationRequest:
        metadata = await self.metadata()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        code_verifier = secrets.token_urlsafe(64)
        challenge = _b64url(hashlib.sha256(code_verifier.encode("ascii")).digest())
        url = httpx.URL(metadata.authorization_endpoint).copy_merge_params(
            {
                "response_type": "code",
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(scopes),
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return AuthorizationRequest(
            url=str(url), state=state, nonce=nonce, code_verifier=code_verifier
        )

    async def logout_url(self, post_logout_redirect_uri: str) -> str | None:
        """Keycloak 18 and newer need ``client_id`` (or an ID token) for the way back; the
        address must be listed under "Valid post logout redirect URIs" of the client."""
        metadata = await self.metadata()
        if not metadata.end_session_endpoint:
            return None
        url = httpx.URL(metadata.end_session_endpoint).copy_merge_params(
            {"client_id": self._client_id, "post_logout_redirect_uri": post_logout_redirect_uri}
        )
        return str(url)

    async def complete(
        self, *, code: str, redirect_uri: str, nonce: str, code_verifier: str
    ) -> IdentityClaims:
        metadata = await self.metadata()
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
        auth: httpx.BasicAuth | None = None
        if self._client_secret is None:
            form["client_id"] = self._client_id
        elif "client_secret_basic" in metadata.token_endpoint_auth_methods_supported:
            # RFC 6749 2.3.1: both parts are form-encoded before they go into the header.
            auth = httpx.BasicAuth(
                quote(self._client_id, safe=""), quote(self._client_secret, safe="")
            )
        else:
            form["client_id"] = self._client_id
            form["client_secret"] = self._client_secret

        tokens = await request_json(
            self._client,
            "POST",
            metadata.token_endpoint,
            system=self.name,
            data=form,
            auth=auth,
            headers={"Accept": "application/json"},
        )
        id_token = tokens.get("id_token") if isinstance(tokens, dict) else None
        if not isinstance(id_token, str):
            raise IdentityTokenError(f"{self.name}: the token response has no ID token")
        register_secret(id_token)
        access_token = tokens.get("access_token")
        if isinstance(access_token, str):
            register_secret(access_token)

        claims = await self._verify(metadata, id_token)
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise IdentityTokenError(f"{self.name}: the ID token belongs to another login")
        return self._identity(claims)

    async def _signing_keys(self, metadata: ProviderMetadata) -> list[jwt.PyJWK]:
        payload = await request_json(self._client, "GET", metadata.jwks_uri, system=self.name)
        raw_keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(raw_keys, list):
            raise IdentityTokenError(f"{self.name}: the key set (JWKS) is not readable")
        keys: list[jwt.PyJWK] = []
        for raw in raw_keys:
            if not isinstance(raw, dict) or raw.get("use", "sig") != "sig":
                continue
            try:
                key = jwt.PyJWK(raw)
            except jwt.PyJWTError:
                continue  # encryption keys and algorithms PyJWT does not know
            if key.algorithm_name in _ASYMMETRIC_ALGORITHMS:
                keys.append(key)
        if not keys:
            raise IdentityTokenError(f"{self.name}: the key set (JWKS) has no signing key")
        return keys

    async def _verify(self, metadata: ProviderMetadata, id_token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError:
            raise IdentityTokenError(f"{self.name}: the ID token is not readable") from None
        algorithm = header.get("alg")
        allowed = _ASYMMETRIC_ALGORITHMS.intersection(
            metadata.id_token_signing_alg_values_supported
        )
        if algorithm not in allowed:
            raise IdentityTokenError(f"{self.name}: ID token signed with {algorithm!r}")

        keys = await self._signing_keys(metadata)
        kid = header.get("kid")
        candidates = [key for key in keys if kid is None or key.key_id == kid]
        if not candidates:
            raise IdentityTokenError(f"{self.name}: the ID token was signed with an unknown key")

        for key in candidates:
            try:
                claims: dict[str, Any] = jwt.decode(
                    id_token,
                    key=key,
                    algorithms=[algorithm],
                    audience=self._client_id,
                    issuer=metadata.issuer,
                    leeway=_CLOCK_SKEW_SECONDS,
                    options={"require": ["exp", "iat", "iss", "aud", "sub"]},
                )
            except jwt.InvalidSignatureError:
                continue
            except jwt.PyJWTError as exc:
                raise IdentityTokenError(f"{self.name}: ID token refused ({exc})") from None
            break
        else:
            raise IdentityTokenError(f"{self.name}: the signature of the ID token is wrong")

        audience = claims["aud"]
        azp = claims.get("azp")
        if (isinstance(audience, list) and len(audience) > 1 and azp is None) or (
            azp is not None and azp != self._client_id
        ):
            raise IdentityTokenError(f"{self.name}: the ID token was issued to another client")
        return claims

    def _identity(self, claims: dict[str, Any]) -> IdentityClaims:
        email = claims.get("email") if isinstance(claims.get("email"), str) else None
        username = next(
            (
                value.strip()
                for value in (claims.get(self._username_claim), email, claims["sub"])
                if isinstance(value, str) and value.strip()
            ),
            str(claims["sub"]),
        )
        raw_groups = claims.get("groups")
        groups: tuple[str, ...] = ()
        if isinstance(raw_groups, list):
            groups = tuple(
                group.strip("/") for group in raw_groups if isinstance(group, str) and group
            )
        return IdentityClaims(
            subject=str(claims["sub"]),
            username=username,
            email=email,
            groups=groups,
            roles=self._roles(claims),
            name=_text(claims.get("name"), 255),
            picture=_picture(claims.get("picture")),
        )

    def _roles(self, claims: dict[str, Any]) -> tuple[str, ...]:
        """Keycloak puts realm roles under ``realm_access`` and client roles under
        ``resource_access.<client>``; both only reach the ID token with the mapper option
        "Add to ID token"."""
        found: list[str] = []
        realm = claims.get("realm_access")
        if isinstance(realm, dict):
            found += _role_names(realm.get("roles"))
        resources = claims.get("resource_access")
        client = resources.get(self._client_id) if isinstance(resources, dict) else None
        if isinstance(client, dict):
            found += _role_names(client.get("roles"))
        return tuple(dict.fromkeys(found))


def _role_names(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [role.strip() for role in raw if isinstance(role, str) and role.strip()]


def _text(raw: object, max_length: int) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()[:max_length]


def _picture(raw: object) -> str | None:
    """Only ``https://`` addresses of a sane length, so the page loads nothing odd."""
    if isinstance(raw, str) and raw.startswith("https://") and len(raw) <= 1000:
        return raw
    return None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")
