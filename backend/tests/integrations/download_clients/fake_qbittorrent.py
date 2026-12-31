"""A small stand-in for qBittorrent's WebAPI, to be used with ``httpx.MockTransport``.

It behaves like qBittorrent 5.2 (WebAPI 2.14): port-specific session cookie, 401 for a wrong
login, 403 without a valid session, JSON answer from ``torrents/add``. ``legacy=True`` switches
to the plain-text answers of older versions.

The same handler also plays the indexer that serves torrent files (host ``indexer.test``), so a
test can see what reaches which system.
"""

import hashlib
import json
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx

QBITTORRENT_URL = "http://qbittorrent.test:8081"
INDEXER_URL = "http://indexer.test:9696"
SESSION_COOKIE = "QBT_SID_8081"

FIXTURES = Path(__file__).parent / "fixtures" / "qbittorrent"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def bencode(value: Any) -> bytes:
    if isinstance(value, int):
        return b"i%de" % value
    if isinstance(value, bytes):
        return b"%d:%s" % (len(value), value)
    if isinstance(value, str):
        return bencode(value.encode())
    if isinstance(value, list):
        return b"l" + b"".join(bencode(item) for item in value) + b"e"
    if isinstance(value, dict):
        items = sorted((key.encode(), item) for key, item in value.items())
        return b"d" + b"".join(bencode(key) + bencode(item) for key, item in items) + b"e"
    raise TypeError(type(value))


def make_torrent(name: str = "Die Verwandlung", *, v2_only: bool = False) -> tuple[bytes, str]:
    """Build a torrent file and return it with the identifier qBittorrent gives it."""
    info: dict[str, Any] = {"name": name, "piece length": 16384}
    if v2_only:
        info |= {"meta version": 2, "file tree": {"book.m4b": {"": {"length": 1000}}}}
        info_hash = hashlib.sha256(bencode(info)).hexdigest()[:40]
    else:
        info |= {"length": 1000, "pieces": b"\x00" * 20}
        info_hash = hashlib.sha1(bencode(info), usedforsecurity=False).hexdigest()
    data = bencode({"announce": "http://tracker.test/announce", "info": info})
    return data, info_hash


@dataclass
class Call:
    method: str
    host: str
    path: str
    params: dict[str, str]
    form: dict[str, Any]
    headers: httpx.Headers


@dataclass
class FakeQBittorrent:
    username: str = "admin"
    password: str = "correct-horse"
    api_key: str = "qbt_0123456789abcdefghijklmnopqr"
    legacy: bool = False
    ignore_category_filter: bool = False

    torrents: list[dict[str, Any]] = field(
        default_factory=lambda: load_fixture("torrents_info.json")
    )
    categories: dict[str, dict[str, str]] = field(
        default_factory=lambda: load_fixture("categories.json")
    )
    connection_status: str = "connected"
    sources: dict[str, httpx.Response] = field(default_factory=dict)
    """Answers of the indexer, by path."""

    sessions: set[str] = field(default_factory=set)
    calls: list[Call] = field(default_factory=list)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def expire_sessions(self) -> None:
        self.sessions.clear()

    def calls_to(self, path: str) -> list[Call]:
        return [call for call in self.calls if call.path == path]

    def torrent(self, info_hash: str) -> dict[str, Any] | None:
        return next((item for item in self.torrents if item["hash"] == info_hash), None)

    # --- request handling -------------------------------------------------------------------

    def _handle(self, request: httpx.Request) -> httpx.Response:
        call = Call(
            method=request.method,
            host=request.url.host,
            path=request.url.path,
            params=dict(request.url.params),
            form=_form(request),
            headers=request.headers,
        )
        self.calls.append(call)

        if call.host == "indexer.test":
            return self.sources.get(call.path, httpx.Response(404))
        if call.path == "/api/v2/auth/login":
            return self._login(call)
        if not self._authorized(request):
            return httpx.Response(403, text="Forbidden")

        handler = {
            "/api/v2/app/version": lambda _: httpx.Response(200, text="v5.2.4"),
            "/api/v2/app/webapiVersion": lambda _: httpx.Response(200, text="2.14.1"),
            "/api/v2/torrents/categories": lambda _: httpx.Response(200, json=self.categories),
            "/api/v2/torrents/createCategory": self._create_category,
            "/api/v2/torrents/editCategory": self._edit_category,
            "/api/v2/torrents/info": self._info,
            "/api/v2/torrents/add": self._add,
            "/api/v2/torrents/delete": self._delete,
            "/api/v2/torrents/setShareLimits": self._share_limits,
            "/api/v2/torrents/start" if not self.legacy else "/api/v2/torrents/resume": (
                self._start
            ),
            "/api/v2/torrents/stop" if not self.legacy else "/api/v2/torrents/pause": self._stop,
            "/api/v2/transfer/info": self._transfer_info,
        }.get(call.path)
        if handler is None:
            return httpx.Response(404, text="Endpoint does not exist")
        return handler(call)

    def _authorized(self, request: httpx.Request) -> bool:
        if request.headers.get("authorization") == f"Bearer {self.api_key}":
            return not self.legacy
        cookies = dict(
            part.strip().split("=", 1)
            for part in request.headers.get("cookie", "").split(";")
            if "=" in part
        )
        return cookies.get(SESSION_COOKIE) in self.sessions

    def _login(self, call: Call) -> httpx.Response:
        if (call.form.get("username"), call.form.get("password")) != (
            self.username,
            self.password,
        ):
            return httpx.Response(200, text="Fails.") if self.legacy else httpx.Response(401)
        session = f"session-{len(self.calls_to('/api/v2/auth/login')):04d}-token"
        self.sessions.add(session)
        return httpx.Response(
            200,
            text="Ok.",
            headers={"set-cookie": f"{SESSION_COOKIE}={session}; HttpOnly; path=/"},
        )

    def _create_category(self, call: Call) -> httpx.Response:
        name = call.form["category"]
        if not name or name in self.categories:
            return httpx.Response(409)
        self.categories[name] = {"name": name, "savePath": call.form.get("savePath", "")}
        return httpx.Response(200)

    def _edit_category(self, call: Call) -> httpx.Response:
        name = call.form["category"]
        if name not in self.categories:
            return httpx.Response(409)
        self.categories[name]["savePath"] = call.form["savePath"]
        return httpx.Response(200)

    def _transfer_info(self, call: Call) -> httpx.Response:
        return httpx.Response(
            200, json={"connection_status": self.connection_status, "dht_nodes": 0}
        )

    def _info(self, call: Call) -> httpx.Response:
        torrents = self.torrents
        if "category" in call.params and not self.ignore_category_filter:
            torrents = [item for item in torrents if item["category"] == call.params["category"]]
        if "hashes" in call.params:
            wanted = call.params["hashes"].split("|")
            torrents = [item for item in torrents if item["hash"] in wanted]
        return httpx.Response(200, json=torrents)

    def _add(self, call: Call) -> httpx.Response:
        form = call.form
        if "torrents" in form:
            data: bytes = form["torrents"]
            if b"4:info" not in data:
                return self._add_result(None)
            # The test torrents end with the info dictionary.
            raw_info = data[data.index(b"4:info") + 6 : -1]
            if b"6:pieces" in raw_info:
                info_hash = hashlib.sha1(raw_info, usedforsecurity=False).hexdigest()
            else:
                info_hash = hashlib.sha256(raw_info).hexdigest()[:40]
        else:
            info_hash = form["urls"].split("urn:btih:")[1][:40].lower()

        if self.torrent(info_hash) is not None:
            return self._add_result(None)

        category = form.get("category", "")
        save_path = form.get("savepath") or self.categories.get(category, {}).get("savePath")
        self.torrents.append(
            {
                "hash": info_hash,
                "name": info_hash,
                "state": "stoppedDL" if form.get("stopped") == "true" else "downloading",
                "progress": 0,
                "category": category,
                "save_path": save_path or "/data/downloads/torrents",
                "tags": form.get("tags", ""),
            }
        )
        return self._add_result(info_hash)

    def _add_result(self, info_hash: str | None) -> httpx.Response:
        if self.legacy:
            return httpx.Response(200, text="Ok." if info_hash else "Fails.")
        return httpx.Response(
            200 if info_hash else 409,
            json={
                "success_count": 1 if info_hash else 0,
                "pending_count": 0,
                "failure_count": 0 if info_hash else 1,
                "added_torrent_ids": [info_hash] if info_hash else [],
            },
        )

    def _share_limits(self, call: Call) -> httpx.Response:
        form = call.form
        # All of these are required: shareLimitAction since qBittorrent 5.2, shareLimitsMode
        # since 5.3. Older versions ignore what they do not know.
        required = {"ratioLimit", "seedingTimeLimit", "inactiveSeedingTimeLimit"}
        if not required | {"shareLimitAction", "shareLimitsMode"} <= set(form):
            return httpx.Response(400)
        for item in self.torrents:
            if item["hash"] in form["hashes"].split("|"):
                item["ratio_limit"] = float(form["ratioLimit"])
                item["seeding_time_limit"] = int(form["seedingTimeLimit"])
        return httpx.Response(200)

    def _start(self, call: Call) -> httpx.Response:
        for item in self.torrents:
            if item["hash"] in call.form["hashes"].split("|") and item["state"] == "stoppedUP":
                item["state"] = "uploading"
        return httpx.Response(200)

    def _stop(self, call: Call) -> httpx.Response:
        for item in self.torrents:
            if item["hash"] in call.form["hashes"].split("|"):
                item["state"] = "stoppedUP" if item["progress"] >= 1 else "stoppedDL"
        return httpx.Response(200)

    def _delete(self, call: Call) -> httpx.Response:
        hashes = call.form["hashes"]
        if hashes == "all":
            self.torrents.clear()
        else:
            self.torrents = [
                item for item in self.torrents if item["hash"] not in hashes.split("|")
            ]
        return httpx.Response(200)


def _form(request: httpx.Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/x-www-form-urlencoded"):
        parsed = parse_qs(request.content.decode(), keep_blank_values=True)
        return {key: values[0] for key, values in parsed.items()}
    if content_type.startswith("multipart/form-data"):
        message = BytesParser(policy=policy.HTTP).parsebytes(
            b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + request.content
        )
        form: dict[str, Any] = {}
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            payload = part.get_payload(decode=True)
            assert isinstance(name, str)
            assert isinstance(payload, bytes)
            form[name] = payload if part.get_filename() else payload.decode()
        return form
    return {}
