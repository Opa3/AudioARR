"""A small stand-in for Filmarr's API, to be used with ``httpx.MockTransport``.

It answers like Filmarr 0.2: 401 without the right ``X-Api-Key``, ``/api/v1/system/status``
with the version, and whatever a test puts into ``routes`` (path → JSON or ``httpx.Response``).
"""

from dataclasses import dataclass, field
from typing import Any

import httpx

FILMARR_URL = "http://filmarr.test:8586"
FILMARR_PUBLIC_URL = "https://requests.example.test"
FILMARR_KEY = "filmarr-key-0123456789abcdef"


@dataclass
class FakeFilmarr:
    version: str = "0.2.0"
    routes: dict[str, Any] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    down: bool = False
    """Raise a connection error for every request, like a stopped container."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.headers.get("x-api-key") != FILMARR_KEY:
            return httpx.Response(401, json={"detail": {"code": "auth"}})
        path = request.url.path
        if path == "/api/v1/system/status":
            return httpx.Response(
                200,
                json={
                    "version": self.version,
                    "db_revision": "0011",
                    "started_at": "2026-12-11T06:00:00Z",
                    "uptime_seconds": 60,
                },
            )
        answer = self.routes.get(path)
        if answer is None:
            return httpx.Response(404, json={"detail": "Not Found"})
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json=answer)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
