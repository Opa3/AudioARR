"""Having arr install a newer release (core/updates/installer.py, POST /system/update/install)."""

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.config import Settings
from audioarr.core.updates import (
    InstallerBusyError,
    InstallerUnavailableError,
    UpdateInstaller,
)
from audioarr.db.models import HistoryEvent
from tests.fakes import FakeAdapters
from tests.integrations.fake_github import GITHUB_TOKEN, release

URL = "/api/v1/system/update/install"
JOB = {
    "app": "audioarr",
    "id": "0123abcd-4567",
    "old": "0.13.0",
    "new": "0.14.0",
    "state": "rolled_back",
    "step": "rollback",
    "code": "crashed",
    "detail": "sqlite3.OperationalError: no such column",
    "started_at": "2026-12-23T10:00:00Z",
    "finished_at": "2026-12-23T10:02:00Z",
}


class Arr:
    """What arr does with the two folders (src/arrcli/updater.py in Opa3/arr)."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.inbox = folder / "inbox"
        self.inbox.mkdir(parents=True)
        (folder / "status").mkdir()
        self.say(None)

    def say(self, job: dict[str, Any] | None, **more: Any) -> None:
        data = {"protocol": 1, "arr": "0.5.0", "job": job, **more}
        (self.folder / "status" / "status.json").write_text(json.dumps(data))

    def take(self) -> dict[str, Any]:
        file = self.inbox / "request.json"
        found: dict[str, Any] = json.loads(file.read_text())
        file.unlink()
        return found


@pytest.fixture
def arr(tmp_path: Path) -> Arr:
    return Arr(tmp_path / "arr")


@pytest.fixture
def installer(arr: Arr) -> UpdateInstaller:
    return UpdateInstaller(arr.folder)


# --- the two folders ---------------------------------------------------------------------------


def test_by_default_the_folders_are_where_arr_mounts_them() -> None:
    assert Settings().arr_dir == Path("/arr")


def test_without_the_folders_there_is_nobody_to_ask(tmp_path: Path) -> None:
    nobody = UpdateInstaller(tmp_path / "arr")

    assert nobody.state().available is False
    with pytest.raises(InstallerUnavailableError):
        nobody.request("0.14.0")
    assert nobody.withdraw() is False
    assert not (tmp_path / "arr").exists()


def test_the_request_is_what_arr_expects(arr: Arr, installer: UpdateInstaller) -> None:
    request_id = installer.request("0.14.0")

    state = installer.state()
    assert state.waiting_id == request_id and state.waiting_since and state.busy
    assert [file.name for file in arr.inbox.iterdir()] == ["request.json"]
    assert arr.take() == {
        "protocol": 1,
        "id": request_id,
        "action": "update",
        "version": "0.14.0",
    }
    assert 8 <= len(request_id) <= 64 and request_id.isalnum()
    assert installer.state().busy is False


def test_one_request_at_a_time(arr: Arr, installer: UpdateInstaller) -> None:
    installer.request("0.14.0")
    with pytest.raises(InstallerBusyError):
        installer.request("0.14.0")

    assert installer.withdraw() is True
    arr.say({**JOB, "state": "running"})
    with pytest.raises(InstallerBusyError):
        installer.request("0.14.0")
    assert installer.withdraw() is False

    arr.say(JOB)
    installer.request("0.14.0")


def test_what_arr_says_about_the_last_update(arr: Arr, installer: UpdateInstaller) -> None:
    arr.say(JOB)

    state = installer.state()

    assert state.available and state.arr == "0.5.0" and not state.busy
    assert state.job is not None
    assert (state.job.old, state.job.new) == ("0.13.0", "0.14.0")
    assert (state.job.state, state.job.code) == ("rolled_back", "crashed")
    assert state.job.started_at and state.job.started_at.isoformat() == "2026-12-23T10:00:00+00:00"


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", "null", '{"protocol": 2}', '{"protocol": 1, "job"', "[" * 5000],
    ids=lambda text: text[:16] or "empty",
)
def test_a_file_that_is_not_readable_means_nobody_is_there(
    arr: Arr, installer: UpdateInstaller, text: str
) -> None:
    (arr.folder / "status" / "status.json").write_text(text)

    assert installer.state().available is False


@pytest.mark.parametrize(
    "job",
    ["text", [], {}, {**JOB, "state": "exploded"}, {"state": None}],
    ids=str,
)
def test_a_job_it_does_not_know_is_no_job(arr: Arr, installer: UpdateInstaller, job: Any) -> None:
    arr.say(job)

    state = installer.state()

    assert state.available is True and state.job is None


def test_odd_values_are_left_out(arr: Arr, installer: UpdateInstaller) -> None:
    odd = {"id": "<b>", "old": None, "step": "dance", "code": "<script>", "started_at": 5}
    arr.say({**JOB, **odd, "detail": "x" * 9000})

    job = installer.state().job

    assert job is not None
    assert (job.id, job.old, job.step, job.code) == ("", "", "check", "")
    assert job.started_at is None and len(job.detail) == 4000


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_an_inbox_it_may_not_write_to(
    arr: Arr, installer: UpdateInstaller
) -> None:  # pragma: no cover
    arr.inbox.chmod(0o500)

    assert installer.state().available is False


# --- API ---------------------------------------------------------------------------------------


@pytest.fixture
async def ready(app: FastAPI, installer: UpdateInstaller) -> FastAPI:
    fakes = FakeAdapters()
    fakes.fake_github.releases = [release("0.14.0"), release("0.13.0"), release("0.12.0")]
    app.state.update_checker.adapters = fakes
    app.state.update_checker.current = "0.13.0"
    app.state.update_installer = installer
    await app.state.settings_store.update(
        "updates", {"enabled": True, "github_token": GITHUB_TOKEN}
    )
    return app


@pytest.fixture
async def admin(
    ready: FastAPI, anonymous_client: httpx.AsyncClient
) -> AsyncIterator[httpx.AsyncClient]:
    """The first admin, signed in with name and password."""
    body = {"setup_code": ready.state.auth._setup_code, "username": "alex"}
    answer = await anonymous_client.post(
        "/api/v1/auth/setup", json={**body, "password": "a-long-password-for-alex"}
    )
    assert answer.status_code == 200
    anonymous_client.headers["X-CSRF-Token"] = anonymous_client.cookies["audioarr_csrf"]
    yield anonymous_client


async def test_api_an_admin_asks_and_sees_how_far_it_is(
    ready: FastAPI, admin: httpx.AsyncClient, arr: Arr
) -> None:
    before = (await admin.get(URL)).json()
    assert before == {"available": True, "request_id": None, "requested_at": None, "job": None}

    asked = await admin.post(URL, json={"version": "0.14.0"})

    assert asked.status_code == 202
    request_id = asked.json()["request_id"]
    assert (await admin.get(URL)).json()["request_id"] == request_id
    assert (await admin.post(URL, json={"version": "0.14.0"})).status_code == 409

    assert arr.take()["version"] == "0.14.0"
    arr.say({**JOB, "id": request_id, "state": "running", "step": "pull", "code": ""})
    now = (await admin.get(URL)).json()
    assert now["request_id"] is None
    assert (now["job"]["id"], now["job"]["state"], now["job"]["step"]) == (
        request_id,
        "running",
        "pull",
    )
    async with ready.state.session_factory() as session:
        events = (await session.scalars(select(HistoryEvent))).all()
    (event,) = [event for event in events if event.event_type == "system.update"]
    assert event.actor == "user:alex"
    assert "0.13.0" in event.message and "0.14.0" in event.message


@pytest.mark.parametrize("version", ["0.13.0", "0.12.0", "0.99.0", "latest", "", "0.14.0; reboot"])
async def test_api_only_takes_a_newer_release(
    admin: httpx.AsyncClient, arr: Arr, version: str
) -> None:
    answer = await admin.post(URL, json={"version": version})

    assert answer.status_code == 409
    assert list(arr.inbox.iterdir()) == []


async def test_api_the_key_may_look_but_not_ask(
    ready: FastAPI, client: httpx.AsyncClient, arr: Arr
) -> None:
    assert (await client.get(URL)).json()["available"] is True

    answer = await client.post(URL, json={"version": "0.14.0"})

    assert answer.status_code == 403
    assert list(arr.inbox.iterdir()) == []


async def test_api_nobody_without_a_login_or_without_the_csrf_token(
    admin: httpx.AsyncClient, arr: Arr
) -> None:
    del admin.headers["X-CSRF-Token"]
    assert (await admin.post(URL, json={"version": "0.14.0"})).status_code == 403
    admin.cookies.clear()
    assert (await admin.get(URL)).status_code == 401
    assert (await admin.post(URL, json={"version": "0.14.0"})).status_code == 401
    assert (await admin.delete(URL)).status_code == 401
    assert list(arr.inbox.iterdir()) == []


async def test_api_says_what_to_do_without_arr(
    ready: FastAPI, admin: httpx.AsyncClient, tmp_path: Path
) -> None:
    ready.state.update_installer = UpdateInstaller(tmp_path / "nowhere")

    assert (await admin.get(URL)).json()["available"] is False
    answer = await admin.post(URL, json={"version": "0.14.0"})

    assert answer.status_code == 409
    assert "arr updater on" in answer.json()["detail"]
    async with ready.state.session_factory() as session:
        events = (await session.scalars(select(HistoryEvent.event_type))).all()
    assert "system.update" not in events


async def test_api_a_request_can_be_taken_back_until_arr_has_it(
    admin: httpx.AsyncClient, arr: Arr
) -> None:
    await admin.post(URL, json={"version": "0.14.0"})

    assert (await admin.delete(URL)).status_code == 204
    assert list(arr.inbox.iterdir()) == []
    assert (await admin.delete(URL)).status_code == 409


async def test_api_nothing_to_ask_for_while_the_hint_is_off(
    ready: FastAPI, admin: httpx.AsyncClient, arr: Arr
) -> None:
    await ready.state.settings_store.update("updates", {"enabled": False})

    assert (await admin.post(URL, json={"version": "0.14.0"})).status_code == 409
    assert list(arr.inbox.iterdir()) == []
