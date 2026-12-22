"""MyAnonamouse adapter against a simulated site (UP-21). Answers modelled on the JSON that
Prowlarr and other MyAnonamouse tools read; not checked against the real site."""

from typing import Any

import httpx
import pytest

from audioarr.integrations.base import IntegrationAuthError, IntegrationResponseError
from audioarr.integrations.trackers.myanonamouse import MyAnonamouseClient, parse_account
from audioarr.logging import redact

from ...fakes import torrent_file

pytestmark = pytest.mark.integration

SESSION = "abcDEF123%2Bsession-cookie-value"
ACCOUNT: dict[str, Any] = {
    "username": "lesemaus",
    "uid": 230500,
    "classname": "Power User",
    "ratio": 3.12,
    "uploaded": "61.3 GiB",
    "downloaded": "19.6 GiB",
    "uploaded_bytes": 65_820_000_000,
    "downloaded_bytes": 21_045_000_000,
    "seedbonus": 41_250,
    "wedges": 4,
    "vip_until": None,
    "snatch_summary": {
        "leeching": {"name": "Leeching", "count": 1, "size": 1},
        "seedUnsat": {"name": "Seeding, not yet satisfied", "count": 6, "size": 1},
        "inactUnsat": {"name": "Not seeding, not yet satisfied", "count": 1, "size": 1},
        "inactHnr": {"name": "Not seeding, H&R", "count": 0, "size": None},
        "unsat": {"name": "Unsatisfied", "count": 8, "red": False, "size": 1, "limit": 100},
    },
}


class FakeMam:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.account: Any = ACCOUNT
        self.status = 200
        self.html = False
        self.new_session: str | None = None
        self.torrent = torrent_file("Die Jagd beginnt")

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        headers = {}
        if self.new_session:
            headers["set-cookie"] = f"mam_id={self.new_session}; path=/; HttpOnly"
        if self.status != 200:
            return httpx.Response(self.status, text="You are not signed in")
        if self.html:
            return httpx.Response(200, text="<!DOCTYPE html><html>Login</html>")
        if request.url.path == "/jsonLoad.php":
            return httpx.Response(200, json=self.account, headers=headers)
        if request.url.path == "/tor/download.php":
            return httpx.Response(
                200, content=self.torrent, headers={"content-type": "application/x-bittorrent"}
            )
        return httpx.Response(404)


@pytest.fixture
def site() -> FakeMam:
    return FakeMam()


def _client(site: FakeMam) -> MyAnonamouseClient:
    return MyAnonamouseClient(SESSION, transport=httpx.MockTransport(site.handle))


async def test_account_reads_the_snatch_summary(site: FakeMam) -> None:
    async with _client(site) as client:
        account = await client.account()

    assert account.username == "lesemaus"
    assert account.class_name == "Power User"
    assert account.ratio == pytest.approx(3.128, abs=0.001)
    assert (account.bonus_points, account.wedges) == (41_250, 4)
    assert (account.unsatisfied, account.unsatisfied_limit, account.hit_and_runs) == (8, 100, 0)
    request = site.calls[0]
    assert request.url.path == "/jsonLoad.php"
    assert "snatch_summary" in request.url.params
    assert request.headers["cookie"] == f"mam_id={SESSION}"


def test_the_older_shape_without_snatch_summary_is_read_too() -> None:
    old = {key: value for key, value in ACCOUNT.items() if key != "snatch_summary"}
    old.update({"seedUnsat": {"count": 2}, "leeching": {"count": 1}, "inactHnr": {"count": 1}})
    account = parse_account(old)

    assert account.unsatisfied == 3  # no "unsat" group: the parts added up
    assert account.unsatisfied_limit is None
    assert account.hit_and_runs == 1


def test_nothing_downloaded_means_an_infinite_ratio() -> None:
    account = parse_account({**ACCOUNT, "downloaded_bytes": 0, "ratio": "∞"})
    assert account.ratio is None
    assert account.ratio_infinite


@pytest.mark.parametrize("problem", ["forbidden", "html", "no username"])
async def test_an_invalid_session_says_what_to_do(site: FakeMam, problem: str) -> None:
    if problem == "forbidden":
        site.status = 403
    elif problem == "html":
        site.html = True
    else:
        site.account = {"error": "not signed in"}

    async with _client(site) as client:
        with pytest.raises(IntegrationAuthError, match="Sitzung"):
            await client.account()
        result = await client.test()

    assert not result.ok
    assert "Preferences" in result.message


async def test_a_new_session_id_from_the_site_is_kept(site: FakeMam) -> None:
    site.new_session = "renewed-session-cookie-000"
    async with _client(site) as client:
        await client.account()
        assert client.session_id == "renewed-session-cookie-000"
        site.new_session = None
        await client.account()

    assert site.calls[1].headers["cookie"] == "mam_id=renewed-session-cookie-000"
    assert redact("renewed-session-cookie-000") != "renewed-session-cookie-000"


async def test_download_with_wedge_asks_for_personal_freeleech(site: FakeMam) -> None:
    async with _client(site) as client:
        data = await client.download_torrent("123456", wedge=True)
        await client.download_torrent("123457", wedge=False)

    assert data == site.torrent
    assert dict(site.calls[0].url.params) == {"tid": "123456", "fl": "1"}
    assert dict(site.calls[1].url.params) == {"tid": "123457"}


async def test_a_login_page_instead_of_a_torrent_is_a_session_problem(site: FakeMam) -> None:
    site.html = True
    async with _client(site) as client:
        with pytest.raises(IntegrationAuthError):
            await client.download_torrent("123456", wedge=True)


async def test_a_broken_torrent_file_is_refused(site: FakeMam) -> None:
    site.torrent = b"d4:spam4:eggse"
    async with _client(site) as client:
        with pytest.raises(IntegrationResponseError, match="Torrent"):
            await client.download_torrent("123456", wedge=False)


def test_ids_are_checked_before_anything_is_sent(site: FakeMam) -> None:
    with pytest.raises(ValueError, match="session"):
        MyAnonamouseClient("mam_id=x; other=y", transport=httpx.MockTransport(site.handle))


async def test_torrent_ids_must_be_numbers(site: FakeMam) -> None:
    async with _client(site) as client:
        with pytest.raises(ValueError, match="torrent id"):
            await client.download_torrent("1&fl=1", wedge=False)
    assert not site.calls
