"""Serve the built web UI (single-page app) from the backend."""

import logging
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from audioarr.api.app_area import APP_PATH, in_app, on_app_host

logger = logging.getLogger(__name__)

SPA_FALLBACK = "index.html"
_NO_FALLBACK_PREFIXES = ("api/", "healthz")


class SpaStaticFiles(StaticFiles):
    """Static files with a fallback to the app shell for client-side routes.

    On the request app's own address (``portal.app_url``) every page outside ``/app`` sends
    the browser to ``/app`` (AP-183). Files (scripts, styles, icons) are served as usual.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            # Unknown API paths must stay JSON 404s instead of returning the HTML shell.
            if exc.status_code != 404 or path.startswith(_NO_FALLBACK_PREFIXES):
                raise
            if _outside_app_on_app_host(path, scope):
                return RedirectResponse(APP_PATH, status_code=307)
            return await super().get_response(SPA_FALLBACK, scope)


def _outside_app_on_app_host(path: str, scope: Scope) -> bool:
    store = getattr(scope["app"].state, "settings_store", None)
    if store is None:  # pragma: no cover - only while the application starts
        return False
    app_url: str = store.current.portal.app_url
    return bool(app_url) and not in_app(f"/{path}") and on_app_host(HTTPConnection(scope), app_url)


def mount_spa(app: FastAPI, static_dir: Path) -> None:
    if not (static_dir / SPA_FALLBACK).is_file():
        logger.warning("No web UI found in %s, serving the API only", static_dir)
        return
    app.mount("/", SpaStaticFiles(directory=static_dir), name="ui")
