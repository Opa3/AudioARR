"""The request app (AP-183): where it lives and how to tell its requests apart.

The request app is part of the same web UI, under the path ``/app``. It can also have an own
address (``portal.app_url``): requests to that host land in the request app, and a login via
Keycloak started there comes back to that host. See ``docs/portal.md``.
"""

from urllib.parse import urlsplit

from starlette.requests import HTTPConnection

APP_PATH = "/app"
APP_LOGIN_PAGE = "/app/login"
ADMIN_LOGIN_PAGE = "/login"

_DEFAULT_PORTS = {"http": 80, "https": 443}


def in_app(path: str | None) -> bool:
    """Whether a path of the web UI belongs to the request app."""
    return bool(path) and (path == APP_PATH or str(path).startswith(f"{APP_PATH}/"))


def _netloc(scheme: str, host: str, port: int | None) -> str:
    host = host.lower().rstrip(".")
    return host if port is None or port == _DEFAULT_PORTS.get(scheme) else f"{host}:{port}"


def app_netloc(app_url: str) -> str | None:
    """Host (and port, if not the default) of the request app's own address."""
    if not app_url:
        return None
    parts = urlsplit(app_url)
    if not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    return _netloc(parts.scheme, parts.hostname, port)


def request_netloc(connection: HTTPConnection, scheme: str) -> str | None:
    """Host the browser asked for (header ``Host``), normalized like ``app_netloc``."""
    raw = connection.headers.get("host", "").strip()
    if not raw:
        return None
    parts = urlsplit(f"//{raw}")
    if not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    return _netloc(scheme, parts.hostname, port)


def on_app_host(connection: HTTPConnection, app_url: str) -> bool:
    """The request came to the request app's own address."""
    wanted = app_netloc(app_url)
    if wanted is None:
        return False
    scheme = urlsplit(app_url).scheme
    return request_netloc(connection, scheme) == wanted


def login_page_for(next_path: str | None, *, app_host: bool) -> str:
    """The login page a failed login goes back to: the request app's or the admin login."""
    return APP_LOGIN_PAGE if app_host or in_app(next_path) else ADMIN_LOGIN_PAGE
