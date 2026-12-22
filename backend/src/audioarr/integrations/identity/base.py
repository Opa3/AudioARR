"""Interface for login providers (Keycloak via OpenID Connect)."""

from collections.abc import Sequence
from types import TracebackType
from typing import Protocol, Self

from pydantic import BaseModel

from audioarr.integrations.base import ConnectionTestResult, IntegrationResponseError


class IdentityTokenError(IntegrationResponseError):
    """The provider answered, but the ID token does not pass the checks."""


class AuthorizationRequest(BaseModel):
    """Where to send the browser, and what the callback has to check afterwards."""

    url: str
    state: str
    nonce: str
    code_verifier: str


class IdentityClaims(BaseModel):
    """Verified claims from the ID token."""

    subject: str
    username: str
    """Value of the configured claim, falls back to ``email`` and then ``sub``."""
    email: str | None = None
    groups: tuple[str, ...] = ()
    """Group names without a leading ``/`` (Keycloak sends full paths by default)."""
    roles: tuple[str, ...] = ()
    """Realm roles (``realm_access``) and roles of this client (``resource_access``)."""
    name: str | None = None
    """Display name (``name`` claim)."""
    picture: str | None = None
    """Address of the profile picture (``picture`` claim), only ``https://``."""


class IdentityProvider(Protocol):
    name: str

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    async def test(self) -> ConnectionTestResult:
        """Check the issuer address. Reports problems in the result instead of raising."""
        ...

    async def authorization_request(
        self, redirect_uri: str, *, scopes: Sequence[str] = ("openid", "profile", "email")
    ) -> AuthorizationRequest:
        """Build the redirect to the provider, with fresh state, nonce and PKCE verifier."""
        ...

    async def complete(
        self, *, code: str, redirect_uri: str, nonce: str, code_verifier: str
    ) -> IdentityClaims:
        """Exchange the code and verify the ID token (signature, issuer, audience, nonce)."""
        ...

    async def logout_url(self, post_logout_redirect_uri: str) -> str | None:
        """The provider's logout page, which sends the browser back afterwards. ``None`` if
        the provider has none (``end_session_endpoint``)."""
        ...
