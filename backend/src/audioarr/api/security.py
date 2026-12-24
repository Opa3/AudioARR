"""Central protection of the API: who is calling, and is the caller allowed to.

Every path below ``/api/`` needs a login, except the few in ``PUBLIC_API_PATHS`` that the
login page itself needs. The rest of the site (``/healthz``, the files of the web UI) stays
open: the UI holds no data and asks the API, which answers 401 until someone logs in. New
routers are protected without doing anything.

Three ways to authenticate:

- Header ``X-Api-Key`` (scripts, other services). A wrong key is refused, the request does
  not fall back to a cookie. It does not open ``SIGN_IN_ONLY`` (backups, sign-in settings).
- Session cookie from the login. Changing requests (POST, PUT, PATCH, DELETE) must also send
  the header ``X-CSRF-Token`` with the value of the ``audioarr_csrf`` cookie. Another site
  cannot read that cookie, so it cannot forge such a request.
- Header of a trusted reverse proxy (``proxy_auth``). It opens a session like a login, so the
  same CSRF rule applies: the first request of a browser may only read.

``PeerMiddleware`` and uvicorn's ``ProxyHeadersMiddleware`` run in front of this one (see
``main.create_app``): the first keeps the address the connection really comes from, before
``X-Forwarded-For`` replaces it, because only that address says whether a proxy sent a request.
"""

import hmac
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from audioarr.core.auth import AuthMethod, AuthService, Principal, ProxyLogin, Session
from audioarr.core.auth.tokens import OIDC_FLOW_LIFETIME_SECONDS, SESSION_LIFETIME_SECONDS
from audioarr.core.users import load_overrides, record_login
from audioarr.db.base import utcnow

logger = logging.getLogger(__name__)

SESSION_COOKIE = "audioarr_session"
CSRF_COOKIE = "audioarr_csrf"
OIDC_FLOW_COOKIE = "audioarr_oidc"
OIDC_FLOW_COOKIE_PATH = "/api/v1/auth/oidc"
API_KEY_HEADER = "X-Api-Key"
CSRF_HEADER = "X-CSRF-Token"
KEY_NOT_ENOUGH = "Das geht nur mit einer Anmeldung als Admin, nicht mit dem API-Key"
PEER_SCOPE_KEY = "audioarr.peer"
"""Address the connection comes from, before ``X-Forwarded-For`` is applied."""

PUBLIC_API_PATHS = frozenset(
    {
        "/api/v1/auth/status",
        "/api/v1/auth/setup",
        "/api/v1/auth/setup/restore",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/oidc/login",
        "/api/v1/auth/oidc/callback",
    }
)
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


_ANY_METHOD = _UNSAFE_METHODS | {"GET", "HEAD"}
SIGN_IN_ONLY: tuple[tuple[frozenset[str], re.Pattern[str]], ...] = tuple(
    (methods, re.compile(pattern))
    for methods, pattern in (
        (
            _ANY_METHOD,
            r"/api/v1/auth/(settings|password|sessions/revoke|api-key|oidc|oidc/test"
            r"|audiobookshelf|proxy)",
        ),
        (_ANY_METHOD, r"/api/v1/system/(backups|restore)(/.*)?"),
        (_UNSAFE_METHODS, r"/api/v1/system/update/install"),
        (_UNSAFE_METHODS, r"/api/v1/roles(/.*)?"),
        (_UNSAFE_METHODS, r"/api/v1/hermes/token"),
        (_UNSAFE_METHODS, r"/api/v1/settings/hermes"),
    )
)
"""What the API key does not open. A backup holds every stored secret, the sign-in settings and
the roles decide who is an admin, and the chat agent has a login of its own. They take somebody
who signed in."""


def needs_sign_in(method: str, path: str) -> bool:
    return any(method in methods and pattern.fullmatch(path) for methods, pattern in SIGN_IN_ONLY)


def is_protected(path: str) -> bool:
    return (path == "/api" or path.startswith("/api/")) and path not in PUBLIC_API_PATHS


def client_address(connection: HTTPConnection) -> str:
    """Address of the browser. Behind a reverse proxy see ``FORWARDED_ALLOW_IPS``."""
    return connection.client.host if connection.client else "unknown"


def connection_peer(connection: HTTPConnection) -> str | None:
    """The address the connection comes from, see ``PeerMiddleware``."""
    peer = connection.scope.get(PEER_SCOPE_KEY)
    return peer if isinstance(peer, str) else None


class PeerMiddleware:
    """Keeps the address of the connection before ``X-Forwarded-For`` replaces it.

    Has to run before uvicorn's ``ProxyHeadersMiddleware``, so ``main.create_app`` adds both
    and the server runs without its own (``proxy_headers=False``).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            client = scope.get("client")
            scope[PEER_SCOPE_KEY] = client[0] if client else None
        await self.app(scope, receive, send)


def is_secure(connection: HTTPConnection) -> bool:
    return connection.url.scheme in ("https", "wss")


def set_session_cookies(
    response: Response, auth: AuthService, session: Session, *, secure: bool
) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        auth.encode_session(session),
        max_age=SESSION_LIFETIME_SECONDS,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    # Readable by the UI on purpose (double submit), worthless without the session cookie.
    response.set_cookie(
        CSRF_COOKIE,
        session.csrf_token,
        max_age=SESSION_LIFETIME_SECONDS,
        path="/",
        secure=secure,
        httponly=False,
        samesite="lax",
    )


def clear_session_cookies(response: Response, *, secure: bool) -> None:
    for name, httponly in ((SESSION_COOKIE, True), (CSRF_COOKIE, False)):
        response.delete_cookie(name, path="/", secure=secure, httponly=httponly, samesite="lax")


def set_oidc_flow_cookie(response: Response, value: str, *, secure: bool) -> None:
    response.set_cookie(
        OIDC_FLOW_COOKIE,
        value,
        max_age=OIDC_FLOW_LIFETIME_SECONDS,
        path=OIDC_FLOW_COOKIE_PATH,
        secure=secure,
        httponly=True,
        samesite="lax",
    )


def clear_oidc_flow_cookie(response: Response, *, secure: bool) -> None:
    response.delete_cookie(
        OIDC_FLOW_COOKIE, path=OIDC_FLOW_COOKIE_PATH, secure=secure, httponly=True, samesite="lax"
    )


class AuthMiddleware:
    """Puts ``principal`` and ``session`` into ``request.state`` and enforces the login."""

    def __init__(self, app: ASGIApp, *, clock: Callable[[], float] = time.time) -> None:
        self.app = app
        self._clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        if not (path == "/api" or path.startswith("/api/")):
            await self.app(scope, receive, send)
            return

        auth: AuthService | None = getattr(scope["app"].state, "auth", None)
        if auth is None:  # pragma: no cover - only while the application starts
            await self._refuse(scope, receive, send, 503, "starting")
            return

        connection = HTTPConnection(scope)
        state = scope.setdefault("state", {})
        principal: Principal | None = None
        session: Session | None = None
        stale_cookie = False
        fresh = False

        api_key = connection.headers.get(API_KEY_HEADER)
        if api_key is not None:
            principal = auth.authenticate_api_key(api_key.strip())
            if principal is None and is_protected(path):
                await self._refuse(scope, receive, send, 401, "invalid API key")
                return
        else:
            token = connection.cookies.get(SESSION_COOKIE)
            if token:
                session = auth.read_session(token)
                principal = session.principal if session else None
                stale_cookie = session is None
            proxied = auth.proxy_login(connection_peer(connection), connection.headers)
            if proxied is not None and _proxy_takes_over(principal, proxied.principal):
                session = (
                    auth.issue_session(proxied.principal)
                    if session is None
                    else auth.replace_session(session, proxied.principal)
                )
                principal = proxied.principal
                fresh, stale_cookie = True, False
                await _remember(scope, proxied)

        if principal is not None and principal.grants is not None and not principal.is_admin:
            # Single permissions granted or taken away per user (AP-180) live in the database.
            principal = await load_overrides(scope["app"].state.session_factory, principal)
        state["principal"] = principal
        state["session"] = session

        if is_protected(path):
            if principal is None:
                await self._refuse(scope, receive, send, 401, "not logged in", clear=stale_cookie)
                return
            if principal.method is AuthMethod.API_KEY and needs_sign_in(
                scope.get("method", "GET"), path
            ):
                await self._refuse(scope, receive, send, 403, KEY_NOT_ENOUGH)
                return
            if session is not None and not _csrf_ok(scope, connection, session):
                await self._refuse(scope, receive, send, 403, "CSRF token missing or wrong")
                return
            # Portal users: only /api/v1 routes marked with @for_users (api.roles), so
            # neither /api/docs nor /api/openapi.json.
            if not principal.is_admin and not path.startswith("/api/v1/"):
                await self._refuse(scope, receive, send, 403, "Nur für Admins")
                return

        cookie_session: Session | None = None
        if fresh:
            cookie_session = session
        elif session is not None and session.needs_renewal(self._clock()):
            cookie_session = auth.renew_session(session)
        if not (cookie_session or stale_cookie) or scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        extra = Response()
        if cookie_session is not None:
            set_session_cookies(extra, auth, cookie_session, secure=is_secure(connection))
        else:
            clear_session_cookies(extra, secure=is_secure(connection))
        cookie_headers = [value for key, value in extra.raw_headers if key == b"set-cookie"]

        async def send_with_cookies(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # The endpoint may have set the session itself (login, logout): that wins.
                already = any(
                    value.startswith(f"{SESSION_COOKIE}=")
                    for value in headers.getlist("set-cookie")
                )
                if not already:
                    for value in cookie_headers:
                        headers.append("set-cookie", value.decode("latin-1"))
            await send(message)

        await self.app(scope, receive, send_with_cookies)

    async def _refuse(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        status: int,
        detail: str,
        *,
        clear: bool = False,
    ) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        response = JSONResponse({"detail": detail}, status_code=status)
        if clear:
            clear_session_cookies(response, secure=is_secure(HTTPConnection(scope)))
        await response(scope, receive, send)


def _proxy_takes_over(current: Principal | None, proxied: Principal) -> bool:
    """A new session for the proxy's user: nobody logged in yet, or the proxy now names
    someone else or other groups. A login with the form or via Keycloak stays."""
    if current is None:
        return True
    if current.method is not AuthMethod.PROXY:
        return False
    return (current.name, current.groups) != (proxied.name, proxied.groups)


async def _remember(scope: Scope, login: ProxyLogin) -> None:
    """Keep the user in the table ``users``, as a login with the form does."""
    factory = getattr(scope["app"].state, "session_factory", None)
    if factory is None:  # pragma: no cover - only while the application starts
        return
    principal = login.principal
    try:
        async with factory() as db:
            await record_login(
                db, login=principal.name, role=principal.role.value, email=login.email, now=utcnow()
            )
            await db.commit()
    except Exception:  # the login itself does not depend on the table
        logger.exception("Login of %s via the proxy not recorded", principal.name)
    else:
        logger.info("Login via the proxy: %s (%s)", principal.name, principal.role)


def _csrf_ok(scope: Scope, connection: HTTPConnection, session: Session) -> bool:
    method: Any = scope.get("method", "GET")
    if method not in _UNSAFE_METHODS:
        return True
    if connection.headers.get("sec-fetch-site") == "cross-site":
        return False
    sent = connection.headers.get(CSRF_HEADER, "")
    return bool(sent) and hmac.compare_digest(sent.encode(), session.csrf_token.encode())
