"""A small stand-in for GitHub's list of releases, to be used with ``httpx.MockTransport``.

By default it plays a private repository (``private``): without the right token GitHub answers
404 as if it did not exist, a wrong token gets 401. The real repository is public.
``releases`` is what ``GET /repos/{repo}/releases`` returns, newest first.
"""

from dataclasses import dataclass, field
from typing import Any

import httpx

GITHUB_TOKEN = "github_pat_0123456789abcdef0123456789abcdef"


def release(
    version: str,
    *,
    body: str = "",
    name: str | None = None,
    draft: bool = False,
    prerelease: bool = False,
    published_at: str = "2026-12-15T18:58:46Z",
) -> dict[str, Any]:
    """One release as GitHub words it."""
    return {
        "tag_name": f"v{version}",
        "name": name if name is not None else f"AudioARR {version}",
        "body": body,
        "draft": draft,
        "prerelease": prerelease,
        "published_at": published_at,
        "created_at": published_at,
        "html_url": f"https://example.invalid/releases/{version}",
    }


@dataclass
class FakeGithub:
    releases: list[Any] = field(default_factory=list)
    private: bool = True
    """Without the token GitHub shows nothing (404)."""
    status: int | None = None
    """Answer every request with this status."""
    down: bool = False
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if self.status is not None:
            return httpx.Response(self.status, json={"message": "stand-in answer"})
        authorization = request.headers.get("authorization")
        if authorization is not None and authorization != f"Bearer {GITHUB_TOKEN}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if self.private and authorization is None:
            return httpx.Response(404, json={"message": "Not Found"})
        if request.url.path != "/repos/Opa3/AudioARR/releases":
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json=self.releases)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
