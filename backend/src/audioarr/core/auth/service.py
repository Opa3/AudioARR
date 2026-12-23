"""Login logic: local admin, API key, sessions, OpenID Connect (Keycloak), Audiobookshelf
accounts and headers of a reverse proxy.

Everything lives in the settings sections ``auth`` (hashes and the session key, encrypted at
rest), ``oidc``, ``abs_login`` and ``proxy_auth``. No tables: there is one admin account,
sessions are signed cookies.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from audioarr.core.auth.passwords import check_password_policy, hash_password, verify_password
from audioarr.core.auth.principal import API_KEY_PRINCIPAL_NAME, AuthMethod, Principal, Role
from audioarr.core.auth.roles import (
    SESSION_ROLES_MAX_BYTES,
    abs_role,
    groups_for_session,
    keycloak_role,
    names_for_session,
    principal_role,
    proxy_role,
    relevant_names,
)
from audioarr.core.auth.throttle import LoginThrottle
from audioarr.core.auth.tokens import OidcFlow, Session, TokenCodec
from audioarr.core.settings import (
    AbsLoginSettings,
    AuthSettings,
    OidcSettings,
    ProxyAuthSettings,
    RolesSettings,
    SettingsStore,
)
from audioarr.integrations.base import (
    ConnectionTestResult,
    IntegrationAuthError,
    IntegrationError,
    IntegrationRateLimitError,
)
from audioarr.integrations.identity.audiobookshelf import AbsAccount, check_abs_account
from audioarr.integrations.identity.base import (
    IdentityClaims,
    IdentityProvider,
    IdentityTokenError,
)
from audioarr.logging import register_secret

logger = logging.getLogger(__name__)

ProviderFactory = Callable[[OidcSettings], IdentityProvider]
AbsAuthenticator = Callable[[str, str, str], Awaitable[AbsAccount]]
"""Address of Audiobookshelf, user name, password: the account, see ``check_abs_account``."""

RESET_FILE_NAME = "reset-login"
"""Creating ``/config/reset-login`` and restarting removes the admin password."""

_SETUP_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_USERNAME_MAX_LENGTH = 64
_ABS_RETRY_AFTER_DEFAULT = 60
"""Seconds to wait when Audiobookshelf refuses logins without saying for how long."""
_PROXY_NAME_MAX_LENGTH = 255
"""Like the column ``users.login``."""
_GROUP_SEPARATORS = re.compile(r"[,|]")
"""Authelia separates groups with a comma, Authentik with ``|``."""


class AuthError(Exception):
    """Base class. Messages are safe to show and never contain what was typed."""


class InvalidCredentialsError(AuthError):
    def __init__(self) -> None:
        super().__init__("user name or password is wrong")


class LoginThrottledError(AuthError):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__(f"too many failed attempts, try again in {retry_after} s")


class SetupRequiredError(AuthError):
    def __init__(self) -> None:
        super().__init__("the admin account is not set up yet")


class SetupDoneError(AuthError):
    def __init__(self) -> None:
        super().__init__("the admin account is already set up")


class InvalidSetupCodeError(AuthError):
    def __init__(self) -> None:
        super().__init__("the setup code is wrong (see the log of AudioARR)")


class InvalidInputError(AuthError):
    """A new user name or password does not meet the rules. ``field`` names the input."""

    def __init__(self, field: str, reason: str) -> None:
        self.field = field
        self.reason = reason
        super().__init__(f"{field}: {reason}")


class AbsUnavailableError(AuthError):
    """The password is not the local one, and Audiobookshelf cannot be asked."""

    def __init__(self) -> None:
        super().__init__("Audiobookshelf cannot check the login right now")


class AbsForbiddenError(AuthError):
    """Audiobookshelf knows the account, but its type may not log in to AudioARR."""

    def __init__(self) -> None:
        super().__init__("this Audiobookshelf account may not log in to AudioARR")


class OidcLoginError(AuthError):
    """Login via the provider failed. ``code`` goes to the login page as ``?error=oidc_<code>``."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ProxyLogin:
    """Who the reverse proxy says is asking."""

    principal: Principal
    email: str | None


def safe_next_path(value: str | None) -> str:
    """Only paths on this site, so a login link cannot send anyone elsewhere."""
    if (
        not value
        or not value.startswith("/")
        or value.startswith(("//", "/\\"))
        or any(char in value for char in "\\\r\n\t")
        or value.startswith("/api/")
    ):
        return "/"
    return value


class AuthService:
    def __init__(
        self,
        store: SettingsStore,
        provider_factory: ProviderFactory,
        *,
        config_dir: Path | None = None,
        throttle: LoginThrottle | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self.provider_factory = provider_factory
        """Builds the login provider from the settings. Tests replace it to simulate Keycloak."""
        self.abs_authenticator: AbsAuthenticator = _check_abs_account
        """Asks Audiobookshelf about a user name and password. Tests replace it."""
        self._config_dir = config_dir
        self._throttle = throttle or LoginThrottle()
        self._clock = clock
        # One password check at a time: bounds memory (scrypt) and keeps the throttle exact.
        self._password_lock = asyncio.Lock()
        # The same for checks at Audiobookshelf, separately, so a slow Audiobookshelf does not
        # hold up the local login.
        self._abs_lock = asyncio.Lock()
        self._setup_code: str | None = None
        self._codec: TokenCodec | None = None
        self._codec_key: str | None = None

    # ------------------------------------------------------------------------------ start

    async def start(self) -> None:
        """Run once after the settings are loaded."""
        if self._config_dir is not None:
            await self._apply_reset_file(self._config_dir / RESET_FILE_NAME)
        if self._auth.session_key is None:
            await self._store.update("auth", {"session_key": TokenCodec.generate_key()})
        if self.setup_required:
            self._setup_code = _new_setup_code()
            logger.warning(
                "No admin account is set up yet. Open AudioARR in the browser and enter this "
                "setup code: %s",
                format_setup_code(self._setup_code),
            )

    async def _apply_reset_file(self, path: Path) -> None:
        try:
            await asyncio.to_thread(path.unlink)
        except FileNotFoundError:
            return
        except OSError:
            logger.error("%s exists but cannot be deleted, the login is NOT reset", path)
            return
        await self._store.update(
            "auth", {"admin_password_hash": None, "session_key": TokenCodec.generate_key()}
        )
        logger.warning("Login reset via %s: the admin account has to be set up again", path)

    # ---------------------------------------------------------------------------- state

    @property
    def _auth(self) -> AuthSettings:
        return self._store.current.auth

    @property
    def setup_required(self) -> bool:
        return self._auth.admin_password_hash is None

    @property
    def admin_username(self) -> str:
        return self._auth.admin_username

    @property
    def api_key_set(self) -> bool:
        return self._auth.api_key_hash is not None

    @property
    def oidc(self) -> OidcSettings:
        return self._store.current.oidc

    @property
    def oidc_ready(self) -> bool:
        oidc = self.oidc
        return oidc.enabled and bool(oidc.issuer_url and oidc.client_id)

    @property
    def abs_login(self) -> AbsLoginSettings:
        return self._store.current.abs_login

    @property
    def abs_server_url(self) -> str:
        return self._store.current.audiobookshelf.url

    @property
    def abs_login_ready(self) -> bool:
        """Login with Audiobookshelf accounts switched on, and Audiobookshelf has an address."""
        return self.abs_login.enabled and bool(self.abs_server_url)

    @property
    def proxy_auth(self) -> ProxyAuthSettings:
        return self._store.current.proxy_auth

    @property
    def roles(self) -> RolesSettings:
        """The roles section as saved; ``core.auth.roles.effective_roles`` for what applies."""
        return self._store.current.roles

    @property
    def app_url(self) -> str:
        """Own address of the request app (``portal.app_url``), empty if there is none."""
        return self._store.current.portal.app_url

    @property
    def codec(self) -> TokenCodec:
        key = self._auth.session_key
        if key is None:
            raise RuntimeError("AuthService.start() has not run")
        plain = key.get_secret_value()
        if self._codec is None or plain != self._codec_key:
            self._codec = TokenCodec(plain, clock=self._clock)
            self._codec_key = plain
        return self._codec

    # ------------------------------------------------------------------- local account

    async def setup(self, *, code: str, username: str, password: str, client: str) -> Principal:
        username = _check_username(username)
        _check_new_password(password)
        async with self._password_lock:
            self._check_throttle(client)
            if not self.setup_required:
                raise SetupDoneError
            expected = self._setup_code or ""
            if not expected or not hmac.compare_digest(_normalize_code(code), expected):
                self._throttle.record_failure(client)
                raise InvalidSetupCodeError
            password_hash = await asyncio.to_thread(hash_password, password)
            await self._store.update(
                "auth", {"admin_username": username, "admin_password_hash": password_hash}
            )
            self._setup_code = None
            self._throttle.record_success(client)
        logger.info("Admin account %s set up", username)
        return Principal(name=username, method=AuthMethod.LOCAL, role=Role.ADMIN)

    async def check_setup_code(self, *, code: str, client: str) -> None:
        """For taking over a backup at the first start (AP-233): the same checks as ``setup``
        (no admin account yet, the code from the log, the throttle), without creating one."""
        async with self._password_lock:
            self._check_throttle(client)
            if not self.setup_required:
                raise SetupDoneError
            expected = self._setup_code or ""
            if not expected or not hmac.compare_digest(_normalize_code(code), expected):
                self._throttle.record_failure(client)
                raise InvalidSetupCodeError
            self._throttle.record_success(client)

    async def login(self, *, username: str, password: str, client: str) -> Principal:
        """The local admin account first, then, if switched on, Audiobookshelf."""
        async with self._password_lock:
            self._check_throttle(client)
            auth = self._auth
            if auth.admin_password_hash is None:
                raise SetupRequiredError
            # Always verify, also for a wrong user name, so the timing reveals nothing.
            password_ok = await asyncio.to_thread(
                verify_password, password, auth.admin_password_hash.get_secret_value()
            )
            user_ok = hmac.compare_digest(
                username.strip().casefold().encode("utf-8"),
                auth.admin_username.casefold().encode("utf-8"),
            )
            local_ok = password_ok and user_ok
            if local_ok:
                self._throttle.record_success(client)
            elif not self.abs_login_ready:
                self._throttle.record_failure(client)
                logger.warning("Failed login from %s", client)
                raise InvalidCredentialsError
        if not local_ok:
            return await self._login_audiobookshelf(username, password, client)
        logger.info("Login: %s from %s", auth.admin_username, client)
        return Principal(name=auth.admin_username, method=AuthMethod.LOCAL, role=Role.ADMIN)

    async def _login_audiobookshelf(self, username: str, password: str, client: str) -> Principal:
        """Ask Audiobookshelf. Every outcome except a login counts as a failed attempt, also
        when Audiobookshelf cannot be asked: the local password was wrong after all."""
        async with self._abs_lock:
            self._check_throttle(client)
            try:
                account = await self.abs_authenticator(
                    self.abs_server_url, username.strip(), password
                )
            except IntegrationAuthError:
                self._throttle.record_failure(client)
                logger.warning("Failed login from %s", client)
                raise InvalidCredentialsError from None
            except IntegrationRateLimitError as exc:
                self._throttle.record_failure(client)
                logger.warning("Audiobookshelf refuses logins from AudioARR for now: %s", exc)
                wait = exc.retry_after
                raise LoginThrottledError(
                    int(wait.total_seconds()) if wait else _ABS_RETRY_AFTER_DEFAULT
                ) from None
            except IntegrationError as exc:
                self._throttle.record_failure(client)
                logger.warning("Login with Audiobookshelf not possible: %s", exc)
                raise AbsUnavailableError from None
            role = abs_role(account.type, self.abs_login) if account.active else None
            if role is None:
                logger.warning(
                    "Login with Audiobookshelf refused for %s: account type %s may not log in",
                    account.username,
                    account.type,
                )
                raise AbsForbiddenError
            self._throttle.record_success(client)
        logger.info("Login with Audiobookshelf: %s (%s) from %s", account.username, role, client)
        return Principal(
            name=account.username,
            method=AuthMethod.AUDIOBOOKSHELF,
            role=role,
            groups=(account.type,),
        )

    async def change_password(
        self,
        principal: Principal,
        *,
        current_password: str | None,
        new_password: str,
        client: str,
    ) -> None:
        """Set a new admin password and log out every session.

        The current password is required, except after a login via Keycloak: that way an
        admin who forgot the local password can set a new one.
        """
        _check_new_password(new_password)
        async with self._password_lock:
            self._check_throttle(client)
            stored = self._auth.admin_password_hash
            if stored is None:
                raise SetupRequiredError
            if principal.method is not AuthMethod.OIDC:
                ok = current_password is not None and await asyncio.to_thread(
                    verify_password, current_password, stored.get_secret_value()
                )
                if not ok:
                    self._throttle.record_failure(client)
                    raise InvalidCredentialsError
            password_hash = await asyncio.to_thread(hash_password, new_password)
            await self._store.update(
                "auth",
                {"admin_password_hash": password_hash, "session_key": TokenCodec.generate_key()},
            )
        logger.info("Admin password changed by %s, all sessions logged out", principal.name)

    # -------------------------------------------------------------------------- API key

    async def create_api_key(self) -> str:
        """A new key, returned only this once. The old one stops working."""
        key = secrets.token_urlsafe(32)
        register_secret(key)
        await self._store.update("auth", {"api_key_hash": _api_key_hash(key)})
        logger.info("New API key created")
        return key

    async def delete_api_key(self) -> None:
        await self._store.update("auth", {"api_key_hash": None})
        logger.info("API key deleted")

    def authenticate_api_key(self, key: str) -> Principal | None:
        stored = self._auth.api_key_hash
        if stored is None or not key:
            return None
        if not hmac.compare_digest(_api_key_hash(key), stored.get_secret_value()):
            return None
        register_secret(key)
        return Principal(name=API_KEY_PRINCIPAL_NAME, method=AuthMethod.API_KEY, role=Role.ADMIN)

    # ------------------------------------------------------------------------- sessions

    def issue_session(self, principal: Principal) -> Session:
        return self.codec.issue_session(principal)

    def renew_session(self, session: Session) -> Session:
        return self.codec.issue_session(
            session.principal,
            csrf_token=session.csrf_token,
            logged_in_at=session.logged_in_at,
        )

    def reissue_session(self, session: Session | None, principal: Principal) -> Session:
        """A cookie under a new key and CSRF token for the login of ``session``."""
        logged_in_at = None if session is None else session.logged_in_at
        return self.codec.issue_session(principal, logged_in_at=logged_in_at)

    def replace_session(self, session: Session, principal: Principal) -> Session:
        """Another principal in the same browser: the CSRF token stays."""
        return self.codec.issue_session(principal, csrf_token=session.csrf_token)

    def encode_session(self, session: Session) -> str:
        return self.codec.encode_session(session)

    def read_session(self, token: str) -> Session | None:
        """The session in the cookie, with the role under the current settings.

        A Keycloak login gets its role from its groups and Keycloak roles on every request, so
        a change of the roles or their mappings applies at once. The same for an Audiobookshelf
        login and its account type. ``None`` if the session is invalid or its account may no
        longer log in. Overrides of single permissions per user come from the database, see
        ``core.users.with_overrides``.
        """
        session = self.codec.decode_session(token)
        if session is None:
            return None
        principal = session.principal
        if principal.method is AuthMethod.OIDC:
            keycloak = self.keycloak_principal(principal)
            return None if keycloak is None else replace(session, principal=keycloak)
        if principal.method is AuthMethod.AUDIOBOOKSHELF:
            account_type = principal.groups[0] if principal.groups else None
            role = abs_role(account_type, self.abs_login)
        elif principal.method is AuthMethod.PROXY:
            proxy = self.proxy_auth
            role = proxy_role(principal.groups or (), proxy) if proxy.enabled else None
        else:
            return session
        if role is None:
            return None
        if role is not session.principal.role:
            session = replace(session, principal=replace(session.principal, role=role))
        return session

    def keycloak_principal(self, principal: Principal) -> Principal | None:
        """``principal`` with role and permissions under the current roles, ``None``: it may
        not log in any more."""
        role = keycloak_role(principal.groups, principal.idp_roles, self.roles, self.oidc)
        if role is None:
            return None
        permissions = frozenset(role.permissions)
        return replace(
            principal, role=principal_role(permissions), role_id=role.id, grants=permissions
        )

    async def revoke_sessions(self) -> None:
        """Log out everywhere: a new key makes every existing session cookie invalid."""
        await self._store.update("auth", {"session_key": TokenCodec.generate_key()})
        logger.info("All sessions logged out")

    # ------------------------------------------------------------------------------ OIDC

    async def start_oidc(self, *, redirect_uri: str, next_path: str | None) -> tuple[str, str]:
        """URL of the provider's login page and the value of the flow cookie."""
        oidc = self._require_oidc()
        try:
            async with self.provider_factory(oidc) as provider:
                request = await provider.authorization_request(redirect_uri)
        except IntegrationError as exc:
            logger.warning("Login via %s not possible: %s", oidc.provider_name, exc)
            raise OidcLoginError("unavailable", str(exc)) from None
        flow = OidcFlow(
            state=request.state,
            nonce=request.nonce,
            code_verifier=request.code_verifier,
            next_path=safe_next_path(next_path),
        )
        return request.url, self.codec.encode_oidc_flow(flow)

    def oidc_flow_next_path(self, flow_token: str | None) -> str | None:
        """Where a login via the provider was meant to continue, also when it failed."""
        flow = self.codec.decode_oidc_flow(flow_token) if flow_token else None
        return flow.next_path if flow else None

    async def finish_oidc(
        self, *, code: str, state: str, flow_token: str | None, redirect_uri: str
    ) -> tuple[Principal, str, IdentityClaims]:
        """The logged-in user, the path to continue on and what Keycloak says about them."""
        oidc = self._require_oidc()
        flow = self.codec.decode_oidc_flow(flow_token) if flow_token else None
        if flow is None or not hmac.compare_digest(flow.state.encode(), state.encode()):
            raise OidcLoginError("state", "the login took too long or was started elsewhere")
        try:
            async with self.provider_factory(oidc) as provider:
                claims = await provider.complete(
                    code=code,
                    redirect_uri=redirect_uri,
                    nonce=flow.nonce,
                    code_verifier=flow.code_verifier,
                )
        except IdentityTokenError as exc:
            logger.warning("Login via %s refused: %s", oidc.provider_name, exc)
            raise OidcLoginError("token", str(exc)) from None
        except IntegrationError as exc:
            logger.warning("Login via %s failed: %s", oidc.provider_name, exc)
            raise OidcLoginError("unavailable", str(exc)) from None

        groups, idp_roles = relevant_names(self.roles, oidc)
        principal = self.keycloak_principal(
            Principal(
                name=claims.username,
                method=AuthMethod.OIDC,
                role=Role.USER,
                groups=names_for_session(claims.groups, groups),
                idp_roles=names_for_session(
                    claims.roles, idp_roles, max_bytes=SESSION_ROLES_MAX_BYTES
                ),
            )
        )
        if principal is None:
            logger.warning(
                "Login via %s refused for %s: no group or role maps to a role of AudioARR",
                oidc.provider_name,
                claims.username,
            )
            raise OidcLoginError("forbidden", "not a member of an allowed group")
        logger.info("Login via %s: %s (%s)", oidc.provider_name, claims.username, principal.role_id)
        return principal, flow.next_path, claims

    async def oidc_logout_url(self, post_logout_redirect_uri: str) -> str | None:
        """Where the browser logs out at the provider too (RP-initiated logout), ``None`` if
        the provider has no such page or cannot be reached."""
        if not self.oidc_ready:
            return None
        try:
            async with self.provider_factory(self.oidc) as provider:
                return await provider.logout_url(post_logout_redirect_uri)
        except IntegrationError as exc:
            logger.info("No logout at %s: %s", self.oidc.provider_name, exc)
            return None

    async def update_oidc(self, changes: Mapping[str, Any]) -> OidcSettings:
        updated = await self._store.update("oidc", changes)
        assert isinstance(updated, OidcSettings)  # noqa: S101 - narrows the type for mypy
        return updated

    async def test_oidc(self) -> ConnectionTestResult:
        oidc = self.oidc
        missing = [name for name in ("issuer_url", "client_id") if not getattr(oidc, name)]
        if missing:
            return ConnectionTestResult(
                ok=False, message=f"{oidc.provider_name}: es fehlt {', '.join(missing)}"
            )
        async with self.provider_factory(oidc) as provider:
            return await provider.test()

    async def update_abs_login(self, changes: Mapping[str, Any]) -> AbsLoginSettings:
        updated = await self._store.update("abs_login", changes)
        assert isinstance(updated, AbsLoginSettings)  # noqa: S101 - narrows the type for mypy
        return updated

    def _require_oidc(self) -> OidcSettings:
        if not self.oidc_ready:
            raise OidcLoginError("disabled", "login via OpenID Connect is not set up")
        return self.oidc

    # ----------------------------------------------------------------------- proxy header

    def proxy_login(self, peer: str | None, headers: Mapping[str, str]) -> ProxyLogin | None:
        """The user the reverse proxy names, if the request comes straight from a trusted proxy.

        ``peer`` is the address the connection comes from, before ``X-Forwarded-For`` is
        applied. ``headers`` must look up names case-insensitively (Starlette's ``Headers``).
        ``None``: switched off, another sender, no or an unusable header, or not allowed in.
        """
        proxy = self.proxy_auth
        if not proxy.enabled or not peer or not _trusted(peer, proxy.trusted_proxies):
            return None
        name = (headers.get(proxy.user_header) or "").strip()
        if not name or len(name) > _PROXY_NAME_MAX_LENGTH or not name.isprintable():
            return None
        groups: tuple[str, ...] = ()
        if proxy.groups_header:
            raw = headers.get(proxy.groups_header) or ""
            parts = (part.strip().strip("/") for part in _GROUP_SEPARATORS.split(raw))
            groups = tuple(dict.fromkeys(part for part in parts if part))
        role = proxy_role(groups, proxy)
        if role is None:
            logger.debug("Proxy login refused for %s: not in an admin or allowed group", name)
            return None
        email = None
        if proxy.email_header:
            email = (headers.get(proxy.email_header) or "").strip() or None
        principal = Principal(
            name=name,
            method=AuthMethod.PROXY,
            role=role,
            groups=groups_for_session(groups, proxy),
        )
        return ProxyLogin(principal=principal, email=email)

    async def update_proxy_auth(self, changes: Mapping[str, Any]) -> ProxyAuthSettings:
        updated = await self._store.update("proxy_auth", changes)
        assert isinstance(updated, ProxyAuthSettings)  # noqa: S101 - narrows the type for mypy
        return updated

    # ---------------------------------------------------------------------------- helpers

    def _check_throttle(self, client: str) -> None:
        retry_after = self._throttle.retry_after(client)
        if retry_after is not None:
            raise LoginThrottledError(retry_after)


@lru_cache(maxsize=32)
def _networks(
    trusted: tuple[str, ...],
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    return tuple(ipaddress.ip_network(value, strict=False) for value in trusted)


def _trusted(peer: str, trusted: tuple[str, ...]) -> bool:
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in _networks(trusted))


async def _check_abs_account(base_url: str, username: str, password: str) -> AbsAccount:
    return await check_abs_account(base_url, username, password)


def _api_key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _new_setup_code() -> str:
    return "".join(secrets.choice(_SETUP_CODE_ALPHABET) for _ in range(12))


def _normalize_code(code: str) -> str:
    return "".join(char for char in code.upper() if char.isalnum())


def format_setup_code(code: str) -> str:
    return "-".join(code[index : index + 4] for index in range(0, len(code), 4))


def _check_username(username: str) -> str:
    username = username.strip()
    if not username:
        raise InvalidInputError("username", "must not be empty")
    if len(username) > _USERNAME_MAX_LENGTH:
        raise InvalidInputError("username", f"at most {_USERNAME_MAX_LENGTH} characters")
    if any(not char.isprintable() for char in username):
        raise InvalidInputError("username", "must not contain control characters")
    return username


def _check_new_password(password: str) -> None:
    try:
        check_password_policy(password)
    except ValueError as exc:
        raise InvalidInputError("password", str(exc)) from None
