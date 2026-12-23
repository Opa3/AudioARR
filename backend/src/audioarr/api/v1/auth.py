"""Login, logout, admin account, API key, and the settings for Keycloak, Audiobookshelf
accounts and the proxy header.

The paths in ``api.security.PUBLIC_API_PATHS`` work without a login, all others need one.
"""

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr import restart
from audioarr.api import backup_upload
from audioarr.api.app_area import ADMIN_LOGIN_PAGE, APP_LOGIN_PAGE, login_page_for, on_app_host
from audioarr.api.deps import AuthDep, CurrentUserDep, SessionDep, SettingsDep
from audioarr.api.roles import for_users
from audioarr.api.security import (
    OIDC_FLOW_COOKIE,
    clear_oidc_flow_cookie,
    clear_session_cookies,
    client_address,
    connection_peer,
    is_secure,
    set_oidc_flow_cookie,
    set_session_cookies,
)
from audioarr.backup import BackupError, schedule_restore
from audioarr.core.auth import (
    AbsForbiddenError,
    AbsUnavailableError,
    Area,
    AuthError,
    AuthMethod,
    AuthService,
    InvalidCredentialsError,
    InvalidInputError,
    InvalidSetupCodeError,
    LoginThrottledError,
    OidcLoginError,
    Principal,
    Role,
    SetupDoneError,
    SetupRequiredError,
)
from audioarr.core.history import record
from audioarr.core.permissions import Permission
from audioarr.core.settings import (
    AbsAccountType,
    AbsLoginSettings,
    InvalidSettingError,
    OidcSettings,
    ProxyAuthSettings,
)
from audioarr.core.users import record_login
from audioarr.db.base import utcnow
from audioarr.integrations.base import ConnectionTestResult
from audioarr.integrations.identity.base import IdentityClaims

logger = logging.getLogger(__name__)
router = APIRouter()

OIDC_CALLBACK_PATH = "/api/v1/auth/oidc/callback"


# ------------------------------------------------------------------------------- models


class UserInfo(BaseModel):
    name: str
    method: AuthMethod
    role: Role
    """``admin``: every permission. ``user``: what ``permissions`` lists."""
    area: Area
    """The web interface for this person: ``admin`` (today's UI) or ``app`` (request app)."""
    role_id: str | None = None
    """Role of AudioARR for Keycloak logins (``/api/v1/roles``), else ``None`` (admin)."""
    permissions: list[Permission] = []
    """``["admin"]`` for admins, else the single permissions (AP-180)."""

    @classmethod
    def of(cls, principal: Principal) -> "UserInfo":
        return cls(
            name=principal.name,
            method=principal.method,
            role=principal.role,
            area=principal.area,
            role_id=principal.role_id,
            permissions=sorted(principal.permissions, key=list(Permission).index),
        )


class LogoutRequest(BaseModel):
    return_to: str | None = Field(default=None, max_length=200)
    """Login page to come back to after the logout at Keycloak, ``/login`` or ``/app/login``."""


class LogoutResult(BaseModel):
    provider_logout_url: str | None = None
    """Send the browser here to log out of Keycloak too (setting ``logout_at_provider``)."""


class OidcLoginInfo(BaseModel):
    enabled: bool
    provider_name: str
    auto_redirect: bool


class AuthStatus(BaseModel):
    authenticated: bool
    user: UserInfo | None
    setup_required: bool
    """No admin account yet: the login page shows the setup form."""
    oidc: OidcLoginInfo
    audiobookshelf: bool = False
    """Audiobookshelf accounts can log in with the form."""
    app_url: str = ""
    """Own address of the request app, empty: it is only under ``/app``."""
    admin_url: str = ""
    """Address of AudioARR from the Keycloak settings, for the link from the request app's own
    address back to the admin area. Empty: not known."""


class SetupRequest(BaseModel):
    setup_code: str = Field(max_length=64)
    username: str = Field(max_length=256)
    password: str = Field(max_length=1024)


class TakeoverOut(BaseModel):
    backup: str
    """Name of the uploaded backup in ``/config/backups``."""
    restarting: bool
    """AudioARR restarts now and comes back with the state of the old host. ``false``: restart
    the container to finish."""


SETUP_CODE_HEADER = "X-Setup-Code"


class LoginRequest(BaseModel):
    username: str = Field(max_length=256)
    password: str = Field(max_length=1024)


class PasswordChange(BaseModel):
    current_password: str | None = Field(default=None, max_length=1024)
    """Not needed after a login via Keycloak."""
    new_password: str = Field(max_length=1024)


class ApiKeyCreated(BaseModel):
    api_key: str
    """Shown only in this answer. AudioARR keeps a hash only."""


class OidcView(BaseModel):
    enabled: bool
    issuer_url: str
    client_id: str
    client_secret_set: bool
    provider_name: str
    allowed_groups: list[str]
    admin_groups: list[str]
    """Members are admins, other allowed accounts use the request portal. Empty: all admins."""
    username_claim: str
    public_url: str
    auto_redirect: bool
    logout_at_provider: bool
    redirect_uri: str
    """Enter this in Keycloak as "Valid redirect URI"."""
    app_redirect_uri: str | None = None
    """With an own address of the request app, enter this one in Keycloak too."""


class OidcUpdate(BaseModel):
    """Only the fields that are sent change. ``client_secret``: empty removes it."""

    enabled: bool | None = None
    issuer_url: str | None = None
    client_id: str | None = None
    client_secret: SecretStr | None = None
    provider_name: str | None = None
    allowed_groups: list[str] | None = None
    admin_groups: list[str] | None = None
    username_claim: str | None = None
    public_url: str | None = None
    auto_redirect: bool | None = None
    logout_at_provider: bool | None = None


class AbsLoginView(BaseModel):
    enabled: bool
    admin_types: list[AbsAccountType]
    """Accounts of these types are admins. A type in both lists is admin."""
    user_types: list[AbsAccountType]
    """Accounts of these types use the request portal. Other types may not log in."""
    server_url: str
    """Address from the Audiobookshelf settings. Empty: the login cannot work yet."""


class AbsLoginUpdate(BaseModel):
    """Only the fields that are sent change."""

    enabled: bool | None = None
    admin_types: list[AbsAccountType] | None = None
    user_types: list[AbsAccountType] | None = None


class ProxyAuthView(BaseModel):
    enabled: bool
    trusted_proxies: list[str]
    """Addresses or networks (CIDR). Only requests straight from there may send the header."""
    user_header: str
    groups_header: str
    email_header: str
    allowed_groups: list[str]
    admin_groups: list[str]
    request_peer: str | None
    """Where this request came from, as AudioARR sees it: the proxy, if it went through one."""


class ProxyAuthUpdate(BaseModel):
    """Only the fields that are sent change."""

    enabled: bool | None = None
    trusted_proxies: list[str] | None = None
    user_header: str | None = None
    groups_header: str | None = None
    email_header: str | None = None
    allowed_groups: list[str] | None = None
    admin_groups: list[str] | None = None


class AuthSettingsView(BaseModel):
    admin_username: str
    api_key_set: bool
    oidc: OidcView
    audiobookshelf: AbsLoginView
    proxy: ProxyAuthView


class AuthErrorDetail(BaseModel):
    code: str
    message: str
    field: str | None = None
    retry_after: int | None = None


# ------------------------------------------------------------------------------ helpers


def _status(auth: AuthService, principal: Principal | None) -> AuthStatus:
    oidc = auth.oidc
    return AuthStatus(
        authenticated=principal is not None,
        user=UserInfo.of(principal) if principal else None,
        setup_required=auth.setup_required,
        oidc=OidcLoginInfo(
            enabled=auth.oidc_ready,
            provider_name=oidc.provider_name,
            auto_redirect=auth.oidc_ready and oidc.auto_redirect,
        ),
        audiobookshelf=auth.abs_login_ready,
        app_url=auth.app_url,
        admin_url=oidc.public_url,
    )


def _redirect_uri(request: Request, auth: AuthService) -> str:
    """Where Keycloak sends the browser back. On the request app's own address that address,
    so the session cookie is set for it."""
    return f"{_base(request, auth)}{OIDC_CALLBACK_PATH}"


def _base(request: Request, auth: AuthService) -> str:
    """Address of AudioARR as the browser uses it for this request."""
    if on_app_host(request, auth.app_url):
        return auth.app_url
    return auth.oidc.public_url or str(request.base_url).rstrip("/")


def _oidc_view(request: Request, auth: AuthService, oidc: OidcSettings) -> OidcView:
    public: dict[str, Any] = oidc.public_dump()
    app_uri = f"{auth.app_url}{OIDC_CALLBACK_PATH}" if auth.app_url else None
    return OidcView(
        **public,
        redirect_uri=f"{oidc.public_url or str(request.base_url).rstrip('/')}{OIDC_CALLBACK_PATH}",
        app_redirect_uri=app_uri,
    )


def _abs_login_view(auth: AuthService, settings: AbsLoginSettings) -> AbsLoginView:
    return AbsLoginView(
        enabled=settings.enabled,
        admin_types=list(settings.admin_types),
        user_types=list(settings.user_types),
        server_url=auth.abs_server_url,
    )


def _proxy_view(request: Request, settings: ProxyAuthSettings) -> ProxyAuthView:
    public: dict[str, Any] = settings.public_dump()
    return ProxyAuthView(**public, request_peer=connection_peer(request))


def _http_error(exc: AuthError) -> HTTPException:
    detail = AuthErrorDetail(code="error", message=str(exc))
    code = status.HTTP_400_BAD_REQUEST
    headers: dict[str, str] | None = None
    if isinstance(exc, InvalidCredentialsError):
        code, detail.code = status.HTTP_401_UNAUTHORIZED, "invalid_credentials"
    elif isinstance(exc, InvalidSetupCodeError):
        code, detail.code = status.HTTP_401_UNAUTHORIZED, "invalid_setup_code"
    elif isinstance(exc, LoginThrottledError):
        code, detail.code = status.HTTP_429_TOO_MANY_REQUESTS, "throttled"
        detail.retry_after = exc.retry_after
        headers = {"Retry-After": str(exc.retry_after)}
    elif isinstance(exc, AbsForbiddenError):
        code, detail.code = status.HTTP_403_FORBIDDEN, "abs_forbidden"
    elif isinstance(exc, AbsUnavailableError):
        code, detail.code = status.HTTP_503_SERVICE_UNAVAILABLE, "abs_unavailable"
    elif isinstance(exc, SetupRequiredError):
        code, detail.code = status.HTTP_409_CONFLICT, "setup_required"
    elif isinstance(exc, SetupDoneError):
        code, detail.code = status.HTTP_409_CONFLICT, "setup_done"
    elif isinstance(exc, InvalidInputError):
        code, detail.code = status.HTTP_422_UNPROCESSABLE_CONTENT, f"invalid_{exc.field}"
        detail.field = exc.field
        detail.message = exc.reason
    return HTTPException(code, detail.model_dump(exclude_none=True), headers=headers)


async def _remember(
    session: AsyncSession, principal: Principal, claims: IdentityClaims | None = None
) -> None:
    """Keep the user in the table ``users`` (portal limits, permissions, notifications)."""
    await record_login(
        session,
        login=principal.name,
        role=principal.role.value,
        email=claims.email if claims else None,
        now=utcnow(),
        role_id=principal.role_id,
        display_name=claims.name if claims else None,
        picture_url=claims.picture if claims else None,
    )
    await session.commit()


def _keep_session(
    request: Request, response: Response, auth: AuthService, principal: Principal
) -> None:
    """A new cookie for the caller after the session key changed. The login stays as old as it
    was, so this cannot push back the end of a Keycloak or Audiobookshelf login."""
    session = auth.reissue_session(getattr(request.state, "session", None), principal)
    set_session_cookies(response, auth, session, secure=is_secure(request))


def _login_error_redirect(code: str, *, secure: bool, login_page: str) -> RedirectResponse:
    response = RedirectResponse(f"{login_page}?error=oidc_{code}", status.HTTP_303_SEE_OTHER)
    clear_oidc_flow_cookie(response, secure=secure)
    return response


_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": AuthErrorDetail},
    403: {"model": AuthErrorDetail},
    409: {"model": AuthErrorDetail},
    422: {"model": AuthErrorDetail},
    429: {"model": AuthErrorDetail},
    503: {"model": AuthErrorDetail},
}


# ---------------------------------------------------------------------- public routes


@router.get("/status")
async def auth_status(request: Request, auth: AuthDep) -> AuthStatus:
    """What the login page needs to know. Works without a login."""
    return _status(auth, request.state.principal)


@router.post("/setup", responses=_ERRORS)
async def setup(
    body: SetupRequest, request: Request, response: Response, auth: AuthDep, session: SessionDep
) -> AuthStatus:
    """First start: create the admin account with the setup code from the log."""
    try:
        principal = await auth.setup(
            code=body.setup_code,
            username=body.username,
            password=body.password,
            client=client_address(request),
        )
    except AuthError as exc:
        raise _http_error(exc) from None
    await _remember(session, principal)
    set_session_cookies(response, auth, auth.issue_session(principal), secure=is_secure(request))
    return _status(auth, principal)


@router.post(
    "/setup/restore",
    status_code=status.HTTP_202_ACCEPTED,
    responses={**_ERRORS, 413: {"model": AuthErrorDetail}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def setup_from_backup(
    request: Request, auth: AuthDep, settings: SettingsDep, session: SessionDep
) -> TakeoverOut:
    """First start on a new host (AP-233): take over a move package or full backup of another
    AudioARR instead of creating an admin account.

    The file is the request body. Headers: ``X-Setup-Code`` (the code from the log, as for
    ``/setup``), ``X-Backup-Password`` and ``X-Backup-Filename`` (percent-encoded). The code is
    checked before the body is read. AudioARR checks the file, plans the restore and restarts;
    afterwards log in with an account of the old host. 409 ``setup_done`` once an admin
    account exists.
    """
    try:
        await auth.check_setup_code(
            code=backup_upload.header_value(request, SETUP_CODE_HEADER) or "",
            client=client_address(request),
        )
    except AuthError as exc:
        raise _http_error(exc) from None
    backup = await backup_upload.store(request, settings)
    try:
        await asyncio.to_thread(schedule_restore, settings, backup.name)
    except BackupError as exc:  # pragma: no cover - store() checked the same
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    record(
        session,
        "system.restore_planned",
        f"Übernahme von {backup.name} beim ersten Start geplant",
        actor="setup",
        data={"backup": backup.name, "version": backup.version},
    )
    await session.commit()
    logger.warning("Backup %s taken over at the first start, restoring it", backup.name)
    return TakeoverOut(backup=backup.name, restarting=restart.request())


@router.post("/login", responses=_ERRORS)
async def login(
    body: LoginRequest, request: Request, response: Response, auth: AuthDep, session: SessionDep
) -> AuthStatus:
    try:
        principal = await auth.login(
            username=body.username, password=body.password, client=client_address(request)
        )
    except AuthError as exc:
        raise _http_error(exc) from None
    await _remember(session, principal)
    set_session_cookies(response, auth, auth.issue_session(principal), secure=is_secure(request))
    return _status(auth, principal)


@router.post("/logout")
async def logout(
    request: Request, response: Response, auth: AuthDep, body: LogoutRequest | None = None
) -> LogoutResult:
    """Ends the session of this browser. Works without a login, so it never fails.

    After a Keycloak login, and with ``oidc.logout_at_provider``, the answer names the logout
    page of Keycloak, which sends the browser back to ``return_to`` afterwards.
    """
    principal: Principal | None = getattr(request.state, "principal", None)
    clear_session_cookies(response, secure=is_secure(request))
    if principal is None or principal.method is not AuthMethod.OIDC:
        return LogoutResult()
    if not auth.oidc.logout_at_provider:
        return LogoutResult()
    page = APP_LOGIN_PAGE if body and body.return_to == APP_LOGIN_PAGE else ADMIN_LOGIN_PAGE
    return LogoutResult(provider_logout_url=await auth.oidc_logout_url(_base(request, auth) + page))


@router.get("/oidc/login", response_class=RedirectResponse, status_code=status.HTTP_303_SEE_OTHER)
async def oidc_login(
    request: Request,
    auth: AuthDep,
    next_path: Annotated[str | None, Query(alias="next", max_length=2048)] = None,
) -> RedirectResponse:
    """Sends the browser to Keycloak."""
    secure = is_secure(request)
    login_page = login_page_for(next_path, app_host=on_app_host(request, auth.app_url))
    try:
        url, flow = await auth.start_oidc(
            redirect_uri=_redirect_uri(request, auth), next_path=next_path
        )
    except OidcLoginError as exc:
        return _login_error_redirect(exc.code, secure=secure, login_page=login_page)
    response = RedirectResponse(url, status.HTTP_303_SEE_OTHER)
    set_oidc_flow_cookie(response, flow, secure=secure)
    return response


@router.get(
    "/oidc/callback", response_class=RedirectResponse, status_code=status.HTTP_303_SEE_OTHER
)
async def oidc_callback(
    request: Request,
    auth: AuthDep,
    session: SessionDep,
    code: Annotated[str | None, Query(max_length=4096)] = None,
    state: Annotated[str | None, Query(max_length=1024)] = None,
    error: Annotated[str | None, Query(max_length=256)] = None,
) -> RedirectResponse:
    """Keycloak sends the browser back here."""
    secure = is_secure(request)
    flow_token = request.cookies.get(OIDC_FLOW_COOKIE)
    login_page = login_page_for(
        auth.oidc_flow_next_path(flow_token), app_host=on_app_host(request, auth.app_url)
    )
    if error is not None:
        return _login_error_redirect(
            "denied" if error == "access_denied" else "provider",
            secure=secure,
            login_page=login_page,
        )
    if not code or not state:
        return _login_error_redirect("state", secure=secure, login_page=login_page)
    try:
        principal, next_path, claims = await auth.finish_oidc(
            code=code,
            state=state,
            flow_token=flow_token,
            redirect_uri=_redirect_uri(request, auth),
        )
    except OidcLoginError as exc:
        return _login_error_redirect(exc.code, secure=secure, login_page=login_page)
    await _remember(session, principal, claims)
    response = RedirectResponse(next_path, status.HTTP_303_SEE_OTHER)
    clear_oidc_flow_cookie(response, secure=secure)
    set_session_cookies(response, auth, auth.issue_session(principal), secure=secure)
    return response


# ------------------------------------------------------------------- protected routes


@router.get("/me")
@for_users
async def me(user: CurrentUserDep) -> UserInfo:
    return UserInfo.of(user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT, responses=_ERRORS)
async def change_password(
    body: PasswordChange, request: Request, response: Response, user: CurrentUserDep, auth: AuthDep
) -> None:
    """New admin password. Logs out every session, except the one making this request."""
    try:
        await auth.change_password(
            user,
            current_password=body.current_password,
            new_password=body.new_password,
            client=client_address(request),
        )
    except AuthError as exc:
        raise _http_error(exc) from None
    if user.method is not AuthMethod.API_KEY:
        _keep_session(request, response, auth, user)


@router.post("/sessions/revoke", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_sessions(
    request: Request, response: Response, user: CurrentUserDep, auth: AuthDep
) -> None:
    """Log out everywhere, except the session making this request."""
    await auth.revoke_sessions()
    if user.method is not AuthMethod.API_KEY:
        _keep_session(request, response, auth, user)


@router.post("/api-key", status_code=status.HTTP_201_CREATED)
async def create_api_key(_user: CurrentUserDep, auth: AuthDep) -> ApiKeyCreated:
    """Create a new API key. The old one stops working at once."""
    return ApiKeyCreated(api_key=await auth.create_api_key())


@router.delete("/api-key", status_code=status.HTTP_204_NO_CONTENT)
async def delete_api_key(_user: CurrentUserDep, auth: AuthDep) -> None:
    await auth.delete_api_key()


@router.get("/settings")
async def auth_settings(request: Request, _user: CurrentUserDep, auth: AuthDep) -> AuthSettingsView:
    return AuthSettingsView(
        admin_username=auth.admin_username,
        api_key_set=auth.api_key_set,
        oidc=_oidc_view(request, auth, auth.oidc),
        audiobookshelf=_abs_login_view(auth, auth.abs_login),
        proxy=_proxy_view(request, auth.proxy_auth),
    )


@router.patch("/oidc", responses={422: {"model": dict[str, str]}})
async def update_oidc(
    body: OidcUpdate, request: Request, _user: CurrentUserDep, auth: AuthDep
) -> OidcView:
    changes = body.model_dump(exclude_unset=True)
    if "client_secret" in body.model_fields_set:
        secret = body.client_secret
        changes["client_secret"] = secret.get_secret_value() if secret else None
    for name in ("allowed_groups", "admin_groups"):
        if changes.get(name) is not None:
            changes[name] = tuple(changes[name])
    changes = {
        key: value for key, value in changes.items() if value is not None or key == "client_secret"
    }
    try:
        updated = await auth.update_oidc(changes)
    except InvalidSettingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors) from None
    return _oidc_view(request, auth, updated)


@router.post("/oidc/test")
async def test_oidc(_user: CurrentUserDep, auth: AuthDep) -> ConnectionTestResult:
    """Checks the saved settings: issuer reachable, metadata and signing keys readable."""
    return await auth.test_oidc()


@router.patch("/audiobookshelf", responses={422: {"model": dict[str, str]}})
async def update_abs_login(
    body: AbsLoginUpdate, _user: CurrentUserDep, auth: AuthDep
) -> AbsLoginView:
    """Login with Audiobookshelf accounts. Takes effect at once, also for open sessions."""
    changes: dict[str, Any] = {
        key: tuple(value) if isinstance(value, list) else value
        for key, value in body.model_dump(exclude_unset=True).items()
        if value is not None
    }
    try:
        updated = await auth.update_abs_login(changes)
    except InvalidSettingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors) from None
    return _abs_login_view(auth, updated)


@router.patch("/proxy", responses={422: {"model": dict[str, str]}})
async def update_proxy_auth(
    body: ProxyAuthUpdate, request: Request, _user: CurrentUserDep, auth: AuthDep
) -> ProxyAuthView:
    """Login via the header of a reverse proxy. Takes effect with the next request."""
    changes: dict[str, Any] = {
        key: tuple(value) if isinstance(value, list) else value
        for key, value in body.model_dump(exclude_unset=True).items()
        if value is not None
    }
    current = auth.proxy_auth
    if changes.get("enabled", current.enabled) and not changes.get(
        "trusted_proxies", current.trusted_proxies
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"trusted_proxies": "at least one address of the proxy is needed"},
        )
    try:
        updated = await auth.update_proxy_auth(changes)
    except InvalidSettingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors) from None
    return _proxy_view(request, updated)
