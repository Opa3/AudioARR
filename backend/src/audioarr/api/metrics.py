"""Prometheus metrics at ``/metrics`` (docs/betrieb.md#überwachung).

Outside ``/api`` on purpose: scrapers send the API key as ``Authorization: Bearer <key>``,
which every Prometheus-compatible scraper supports, or as ``X-Api-Key``. Without a valid key
the answer is 401, so the counts never leak. ``/healthz`` stays open and lean.
"""

import time

from fastapi import APIRouter, HTTPException, Request
from fastapi import status as http_status
from fastapi.responses import PlainTextResponse

from audioarr.api.security import API_KEY_HEADER
from audioarr.core.auth import AuthService
from audioarr.core.system.metrics import CONTENT_TYPE, Runtime, render_metrics

router = APIRouter(tags=["health"])


def _api_key(request: Request) -> str | None:
    key = request.headers.get(API_KEY_HEADER)
    if key:
        return key.strip()
    scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and credentials.strip():
        return credentials.strip()
    return None


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> PlainTextResponse:
    state = request.app.state
    auth: AuthService = state.auth
    key = _api_key(request)
    if key is None or auth.authenticate_api_key(key) is None:
        raise HTTPException(
            http_status.HTTP_401_UNAUTHORIZED,
            "API key required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    body = await render_metrics(
        state.session_factory,
        state.health,
        Runtime(
            uptime_seconds=time.monotonic() - state.started_at,
            live_connections=state.live.subscribers,
        ),
    )
    return PlainTextResponse(body, media_type=CONTENT_TYPE)
