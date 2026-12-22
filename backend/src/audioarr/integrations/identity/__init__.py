"""Login providers: OpenID Connect (Keycloak) and Audiobookshelf accounts."""

from audioarr.integrations.identity.audiobookshelf import AbsAccount, check_abs_account
from audioarr.integrations.identity.base import (
    AuthorizationRequest,
    IdentityClaims,
    IdentityProvider,
    IdentityTokenError,
)
from audioarr.integrations.identity.oidc import OidcProvider, ProviderMetadata

__all__ = [
    "AbsAccount",
    "AuthorizationRequest",
    "IdentityClaims",
    "IdentityProvider",
    "IdentityTokenError",
    "OidcProvider",
    "ProviderMetadata",
    "check_abs_account",
]
