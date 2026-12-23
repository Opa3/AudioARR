"""How large the body of a request may be.

Everything AudioARR takes as JSON is small. Without a limit anyone could send hundreds of
megabytes to the login: read into memory, parsed, and echoed back in the error. The few routes
that take a file read it themselves, piece by piece, and have limits of their own.
"""

import re
from typing import Final

from fastapi import HTTPException, status
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY_BYTES: Final = 1024**2
OWN_LIMIT: Final = re.compile(
    r"/api/v1/(auth/setup/restore|system/backups/upload|lists/\d+/import)"
)
"""Backups (``api.backup_upload``, 2 GB) and the Goodreads export (``api.v1.lists``, 10 MB)."""
_TOO_LARGE: Final = "Die Anfrage ist größer als 1 MB"


class BodyLimitMiddleware:
    """Answers 413 to a body above ``MAX_BODY_BYTES``, with or without ``Content-Length``."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or OWN_LIMIT.fullmatch(scope["path"]):
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            refusal = JSONResponse({"detail": _TOO_LARGE}, status.HTTP_413_CONTENT_TOO_LARGE)
            await refusal(scope, receive, send)
            return
        size = 0

        async def limited() -> Message:
            nonlocal size
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > MAX_BODY_BYTES:
                    # Raised where the body is read; FastAPI passes it on as the answer.
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, _TOO_LARGE)
            return message

        await self.app(scope, limited, send)
