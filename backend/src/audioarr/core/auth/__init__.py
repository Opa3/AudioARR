"""Login: local admin account, API key, session cookies, Keycloak (OpenID Connect),
Audiobookshelf accounts and headers of a reverse proxy.

Details: ``docs/anmeldung.md``.
"""

from audioarr.core.auth.principal import (
    API_KEY_PRINCIPAL_NAME,
    Area,
    AuthMethod,
    Principal,
    Role,
)
from audioarr.core.auth.service import (
    AbsAuthenticator,
    AbsForbiddenError,
    AbsUnavailableError,
    AuthError,
    AuthService,
    InvalidCredentialsError,
    InvalidInputError,
    InvalidSetupCodeError,
    LoginThrottledError,
    OidcLoginError,
    ProviderFactory,
    ProxyLogin,
    SetupDoneError,
    SetupRequiredError,
    safe_next_path,
)
from audioarr.core.auth.throttle import LoginThrottle
from audioarr.core.auth.tokens import Session, TokenCodec

__all__ = [
    "API_KEY_PRINCIPAL_NAME",
    "AbsAuthenticator",
    "AbsForbiddenError",
    "AbsUnavailableError",
    "Area",
    "AuthError",
    "AuthMethod",
    "AuthService",
    "InvalidCredentialsError",
    "InvalidInputError",
    "InvalidSetupCodeError",
    "LoginThrottle",
    "LoginThrottledError",
    "OidcLoginError",
    "Principal",
    "ProviderFactory",
    "ProxyLogin",
    "Role",
    "Session",
    "SetupDoneError",
    "SetupRequiredError",
    "TokenCodec",
    "safe_next_path",
]
