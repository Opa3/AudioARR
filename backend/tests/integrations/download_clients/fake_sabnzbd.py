"""A small stand-in for SABnzbd's API, to be used with ``httpx.MockTransport``.

It answers like SABnzbd 4.5: ``version`` without a key, HTTP 403 for a wrong key, the NZB key
only for adding, ``status: false`` from a queue delete of an unknown job, category names in
lower case. ``plain_text_auth=True`` answers a wrong key like older versions (200 and text).

The same handler plays the indexer that serves NZB files (host ``indexer.test``), so a test can
see what reaches which system.
"""

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import httpx

SABNZBD_URL = "http://sabnzbd.test:8080"
INDEXER_URL = "http://indexer.test:9696"
API_KEY = "sab-api-key-0123456789"
NZB_KEY = "sab-nzb-key-0123456789"

NZB = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<!DOCTYPE nzb PUBLIC "-//newzBin//DTD NZB 1.1//EN" "http://www.newzbin.com/DTD/nzb/nzb-1.1.dtd">\n'
    b'<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><file subject="book.m4b"/></nzb>\n'
)


def queue_slot(nzo_id: str, filename: str, **values: Any) -> dict[str, Any]:
    slot = {
        "nzo_id": nzo_id,
        "filename": filename,
        "cat": "audioarr",
        "status": "Downloading",
        "mb": "400.00",
        "mbleft": "100.00",
        "percentage": "75",
        "timeleft": "0:01:40",
    }
    return slot | values


def history_slot(nzo_id: str, name: str, **values: Any) -> dict[str, Any]:
    slot = {
        "nzo_id": nzo_id,
        "name": name,
        "category": "audioarr",
        "status": "Completed",
        "bytes": 419430400,
        "storage": f"/data/downloads/usenet/audioarr/{name}",
        "path": f"/data/downloads/usenet/incomplete/{name}",
        "fail_message": "",
    }
    return slot | values


@dataclass
class FakeSabnzbd:
    api_key: str = API_KEY
    nzb_key: str = NZB_KEY
    plain_text_auth: bool = False
    queue: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    categories: dict[str, dict[str, Any]] = field(default_factory=dict)
    servers: list[dict[str, Any]] = field(
        default_factory=lambda: [{"servername": "news.test", "serveractive": True}]
    )
    warnings: list[dict[str, Any]] = field(default_factory=list)
    """What ``mode=warnings`` lists: ``type``, ``text`` and ``time`` (Unix seconds) each."""
    nzbs: dict[str, bytes] = field(default_factory=dict)
    """Files the indexer serves, by path."""
    redirects: dict[str, str] = field(default_factory=dict)
    """Indexer paths that answer with a redirect to another URL."""
    added: list[dict[str, Any]] = field(default_factory=list)
    """Every accepted ``addfile``: its query and the uploaded file."""
    deleted: list[tuple[str, str, dict[str, str]]] = field(default_factory=list)
    """(list, nzo_id, parameters) of every delete."""
    switched: list[tuple[str, str]] = field(default_factory=list)
    """(``pause`` or ``resume``, nzo_id) of every call."""
    requests: list[httpx.Request] = field(default_factory=list)
    next_id: int = 1

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, http_request: httpx.Request) -> httpx.Response:
        self.requests.append(http_request)
        if http_request.url.host == "indexer.test":
            return self._indexer(http_request)
        if http_request.url.path != "/api":
            return httpx.Response(404)
        params = {
            key: values[-1] for key, values in parse_qs(http_request.url.query.decode()).items()
        }
        mode = params.get("mode", "")
        if mode == "version":
            return _json({"version": "4.5.1"})
        key = params.get("apikey")
        if key != self.api_key and not (key == self.nzb_key and mode == "addfile"):
            if self.plain_text_auth:
                return httpx.Response(200, text="API Key Incorrect")
            return httpx.Response(403, text="API Key Incorrect")
        handler = getattr(self, f"_{mode}", None)
        if handler is None:
            return _json({"status": False, "error": "not implemented"})
        result: httpx.Response = handler(params, http_request)
        return result

    # --- API modes ---------------------------------------------------------------------------

    def _queue(self, params: dict[str, str], _: httpx.Request) -> httpx.Response:
        if params.get("name") == "delete":
            nzo_id = params["value"]
            if not any(slot["nzo_id"] == nzo_id for slot in self.queue):
                return _json({"status": False, "nzo_ids": []})
            self.queue = [slot for slot in self.queue if slot["nzo_id"] != nzo_id]
            self.deleted.append(("queue", nzo_id, params))
            return _json({"status": True, "nzo_ids": [nzo_id]})
        if params.get("name") in ("pause", "resume"):
            self.switched.append((params["name"], params["value"]))
            for slot in self.queue:
                if slot["nzo_id"] == params["value"]:
                    slot["status"] = "Paused" if params["name"] == "pause" else "Queued"
            return _json({"status": True, "nzo_ids": [params["value"]]})
        slots = _filter(self.queue, "cat", params)
        return _json({"queue": {"slots": slots, "noofslots": len(slots)}})

    def _history(self, params: dict[str, str], _: httpx.Request) -> httpx.Response:
        if params.get("name") == "delete":
            nzo_id = params["value"]
            self.history = [slot for slot in self.history if slot["nzo_id"] != nzo_id]
            self.deleted.append(("history", nzo_id, params))
            return _json({"status": True})
        slots = _filter(self.history, "category", params)
        return _json({"history": {"slots": slots, "noofslots": len(slots)}})

    def _addfile(self, params: dict[str, str], http_request: httpx.Request) -> httpx.Response:
        body = http_request.read()
        if b'name="name"' not in body or b"<nzb" not in body:
            return _json({"status": False, "nzo_ids": []})
        nzo_id = f"SABnzbd_nzo_fake{self.next_id:04d}"
        self.next_id += 1
        self.added.append({"params": params, "body": body})
        self.queue.append(
            queue_slot(
                nzo_id,
                params.get("nzbname", "upload"),
                cat=params.get("cat", "*").lower(),
                status="Paused" if params.get("priority") == "-2" else "Queued",
            )
        )
        return _json({"status": True, "nzo_ids": [nzo_id]})

    def _get_config(self, params: dict[str, str], _: httpx.Request) -> httpx.Response:
        if not params.get("keyword"):
            return _json({"config": {"categories": list(self.categories.values())}})
        entry = self.categories.get(params["keyword"])
        if entry is None:
            return _json({"config": {}})
        return _json({"config": {"categories": [entry]}})

    def _set_config(self, params: dict[str, str], _: httpx.Request) -> httpx.Response:
        name = params["keyword"].lower()
        self.categories[name] = {"name": name, "dir": params.get("dir", ""), "pp": "", "script": ""}
        return _json({"config": {"categories": [self.categories[name]]}})

    def _warnings(self, _params: dict[str, str], _: httpx.Request) -> httpx.Response:
        return _json({"warnings": self.warnings})

    def _fullstatus(self, _params: dict[str, str], _: httpx.Request) -> httpx.Response:
        return _json({"status": {"servers": self.servers}})

    # --- indexer -----------------------------------------------------------------------------

    def _indexer(self, http_request: httpx.Request) -> httpx.Response:
        path = http_request.url.path
        if path in self.redirects:
            return httpx.Response(302, headers={"location": self.redirects[path]})
        if path in self.nzbs:
            return httpx.Response(200, content=self.nzbs[path])
        return httpx.Response(404)


def _filter(slots: list[dict[str, Any]], key: str, params: dict[str, str]) -> list[dict[str, Any]]:
    wanted = params.get("cat") or params.get("category")
    found = [slot for slot in slots if not wanted or slot[key] == wanted]
    if "nzo_ids" in params:
        ids = set(params["nzo_ids"].split(","))
        found = [slot for slot in found if slot["nzo_id"] in ids]
    return found


def _json(payload: Any) -> httpx.Response:
    return httpx.Response(
        200, content=json.dumps(payload), headers={"content-type": "application/json"}
    )
