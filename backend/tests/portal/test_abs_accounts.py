"""Link people with their Audiobookshelf accounts (AP-173): the rules, the job and the API."""

from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.connections import Adapters
from audioarr.core.abs_accounts import (
    abs_user_id_for,
    best_account,
    clear_manual,
    link_accounts,
    set_link,
)
from audioarr.db.models import HistoryEvent, User
from audioarr.integrations.library.base import AbsUser
from audioarr.jobs.accounts import LINK_ABS, AccountLinks
from tests.fakes import FakeAdapters, FakeLibraryTarget

from .conftest import Login

ROOT = AbsUser(id="root", username="root", type="root")
ANNA = AbsUser(id="abs-anna", username="Anna", email="anna@example.test", has_openid_link=True)
ANNA_LOCAL = AbsUser(id="abs-anna-2", username="anna")
BEN = AbsUser(id="abs-ben", username="benjamin", email="ben@example.test")
GAST = AbsUser(id="abs-gast", username="gast", is_active=False)


def _user(login: str, *, email: str | None = None, user_id: int | None = None) -> User:
    return User(id=user_id, login=login, email=email)


async def _users(session: AsyncSession, *users: User) -> list[User]:
    session.add_all(users)
    await session.flush()
    return list(users)


# --- the rules ----------------------------------------------------------------------------


def test_the_same_name_wins_and_an_openid_account_first() -> None:
    anna = _user("anna", email="ben@example.test")

    assert best_account(anna, [BEN, ANNA_LOCAL, ANNA]) == ANNA
    assert best_account(anna, [BEN, ANNA_LOCAL]) == ANNA_LOCAL


def test_an_address_counts_only_when_one_account_has_it() -> None:
    ben = _user("ben", email="Ben@Example.test")
    twin = AbsUser(id="abs-twin", username="b", email="ben@example.test")

    assert best_account(ben, [BEN]) == BEN
    assert best_account(ben, [BEN, twin]) is None
    assert best_account(_user("ben"), [BEN]) is None


def test_deactivated_accounts_are_never_linked() -> None:
    assert best_account(_user("gast"), [GAST]) is None


async def test_link_by_name_then_by_address(session: AsyncSession) -> None:
    anna, ben, carl = await _users(
        session,
        _user("anna"),
        _user("ben", email="ben@example.test"),
        _user("carl", email="carl@example.test"),
    )

    result = await link_accounts(session, [ROOT, ANNA, BEN, GAST])

    assert result.as_dict() == {"linked": ["anna", "ben"], "unlinked": [], "accounts": 4}
    assert (anna.abs_user_id, anna.abs_username) == ("abs-anna", "Anna")
    assert (ben.abs_user_id, ben.abs_username) == ("abs-ben", "benjamin")
    assert carl.abs_user_id is None
    events = list(await session.scalars(select(HistoryEvent).order_by(HistoryEvent.id)))
    assert [event.message for event in events] == [
        "anna mit Audiobookshelf-Konto „Anna“ verknüpft (automatisch)",
        "ben mit Audiobookshelf-Konto „benjamin“ verknüpft (automatisch)",
    ]
    assert events[0].data == {"login": "anna", "abs_user_id": "abs-anna"}

    again = await link_accounts(session, [ROOT, ANNA, BEN, GAST])
    assert again.linked == again.unlinked == []
    assert await abs_user_id_for(session, "anna") == "abs-anna"
    assert await abs_user_id_for(session, "carl") is None
    assert await abs_user_id_for(session, "nobody") is None


async def test_a_name_beats_an_address_of_someone_else(session: AsyncSession) -> None:
    # ben's address is on the account "benjamin", but there is a benjamin in AudioARR too.
    ben, benjamin = await _users(session, _user("ben", email="ben@example.test"), _user("benjamin"))

    await link_accounts(session, [BEN])

    assert benjamin.abs_user_id == "abs-ben"
    assert ben.abs_user_id is None


async def test_one_account_belongs_to_one_person(session: AsyncSession) -> None:
    first, second = await _users(
        session, _user("anna", email="a@example.test"), _user("Anna", email="a@example.test")
    )

    await link_accounts(session, [ANNA])

    assert first.abs_user_id == "abs-anna"
    assert second.abs_user_id is None


async def test_links_follow_renamed_gone_and_deactivated_accounts(session: AsyncSession) -> None:
    anna, ben = await _users(session, _user("anna"), _user("ben", email="ben@example.test"))
    await link_accounts(session, [ANNA, BEN])

    renamed = ANNA.model_copy(update={"username": "anna.m", "has_openid_link": False})
    kept = await link_accounts(session, [renamed, BEN])
    assert kept.linked == kept.unlinked == []
    assert (anna.abs_user_id, anna.abs_username) == ("abs-anna", "anna.m")

    deactivated = BEN.model_copy(update={"is_active": False})
    gone = await link_accounts(session, [deactivated])
    assert gone.unlinked == ["anna", "ben"]
    assert anna.abs_user_id is None
    assert ben.abs_username is None
    last = await session.scalar(select(HistoryEvent).order_by(HistoryEvent.id.desc()))
    assert last is not None
    assert last.message == "ben ohne Audiobookshelf-Konto (automatisch)"


async def test_a_link_by_hand_stays(session: AsyncSession) -> None:
    anna, ben = await _users(session, _user("anna"), _user("ben"))
    await set_link(session, anna, BEN, by="alex")
    await set_link(session, ben, None, by="alex")

    result = await link_accounts(session, [ANNA, BEN.model_copy(update={"username": "ben"})])

    # anna keeps the account of ben (with its new name); ben stays without one.
    assert (anna.abs_user_id, anna.abs_username) == ("abs-ben", "ben")
    assert ben.abs_user_id is None
    assert result.linked == result.unlinked == []
    event = await session.scalar(
        select(HistoryEvent).where(HistoryEvent.actor == "user:alex").order_by(HistoryEvent.id)
    )
    assert event is not None
    assert event.message == "anna mit Audiobookshelf-Konto „benjamin“ verknüpft (von Hand)"

    await clear_manual(session, anna, by="alex")
    await clear_manual(session, ben, by="alex")
    assert (anna.abs_user_id, anna.abs_link_manual) == (None, False)
    relinked = await link_accounts(session, [ANNA, BEN.model_copy(update={"username": "ben"})])
    assert relinked.linked == ["anna", "ben"]
    assert [user.abs_user_id for user in (anna, ben)] == ["abs-anna", "abs-ben"]


# --- the job and the API --------------------------------------------------------------------


@pytest.fixture
async def abs_accounts(app: FastAPI) -> FakeLibraryTarget:
    """Audiobookshelf set up and replaced by a fake with root, Anna and the guest."""
    adapters = FakeAdapters()
    adapters.fake_library.accounts = [ROOT, ANNA, GAST]
    app.state.account_links = AccountLinks(
        session_factory=app.state.session_factory,
        settings_store=app.state.settings_store,
        adapters=cast(Adapters, adapters),
        queue=app.state.jobs,
    )
    await app.state.settings_store.update(
        "audiobookshelf", {"url": "http://abs:13378", "token": "abs-secret-token"}
    )
    return adapters.fake_library


async def _row(client: httpx.AsyncClient, login: str) -> dict[str, Any]:
    users = (await client.get("/api/v1/users")).json()
    return next(user for user in users if user["login"] == login)


async def test_the_job_skips_without_audiobookshelf(app: FastAPI) -> None:
    links: AccountLinks = app.state.account_links

    assert app.state.job_registry.get(LINK_ABS) is not None
    assert await links.run(cast(Any, None)) == {"skipped": "Audiobookshelf ist nicht eingerichtet"}


async def test_accounts_are_linked_and_listed(
    client: httpx.AsyncClient, login: Login, abs_accounts: FakeLibraryTarget
) -> None:
    async with login("anna") as anna:
        assert (await anna.get("/api/v1/users/abs-accounts")).status_code == 403
        assert (await anna.post("/api/v1/users/abs-link")).status_code == 403
        assert (await anna.get("/api/v1/users/me")).json()["abs_username"] is None

        run = await client.post("/api/v1/users/abs-link")

        assert run.status_code == 200, run.text
        assert run.json() == {"linked": ["anna"], "unlinked": [], "accounts": 3}
        assert (await anna.get("/api/v1/users/me")).json()["abs_username"] == "Anna"

    row = await _row(client, "anna")
    assert (row["abs_user_id"], row["abs_username"], row["abs_link_manual"]) == (
        "abs-anna",
        "Anna",
        False,
    )
    accounts = (await client.get("/api/v1/users/abs-accounts")).json()
    assert [(a["username"], a["linked_login"]) for a in accounts] == [
        ("Anna", "anna"),
        ("gast", None),
        ("root", None),
    ]
    assert "token" not in str(accounts)

    abs_accounts.unreachable = True
    down = await client.get("/api/v1/users/abs-accounts")
    assert down.status_code == 502
    assert down.json()["detail"] == "Audiobookshelf: connection refused"


async def test_link_by_hand_and_back_to_the_rules(
    app: FastAPI, client: httpx.AsyncClient, login: Login, abs_accounts: FakeLibraryTarget
) -> None:
    async with login("anna"):
        pass
    async with login("ben"):
        pass
    await client.post("/api/v1/users/abs-link")
    anna, ben = await _row(client, "anna"), await _row(client, "ben")
    url = f"/api/v1/users/{ben['id']}/abs-link"

    taken = await client.put(url, json={"abs_user_id": "abs-anna"})
    assert taken.status_code == 409
    assert taken.json()["detail"] == "Das Konto „Anna“ ist schon mit anna verknüpft"
    unknown = await client.put(url, json={"abs_user_id": "abs-nobody"})
    assert unknown.status_code == 422

    none = await client.put(f"/api/v1/users/{anna['id']}/abs-link", json={"abs_user_id": None})
    assert none.status_code == 200, none.text
    assert (none.json()["abs_user_id"], none.json()["abs_link_manual"]) == (None, True)
    picked = await client.put(url, json={"abs_user_id": "abs-anna"})
    assert picked.json()["abs_username"] == "Anna"
    await client.post("/api/v1/users/abs-link")
    assert (await _row(client, "ben"))["abs_user_id"] == "abs-anna"
    assert (await _row(client, "anna"))["abs_user_id"] is None

    back = await client.put(url, json={"automatic": True})
    assert (back.json()["abs_user_id"], back.json()["abs_link_manual"]) == (None, False)
    async with app.state.session_factory() as session:
        actors = list(
            await session.scalars(
                select(HistoryEvent.actor).where(HistoryEvent.event_type == "user.abs_linked")
            )
        )
    assert actors == ["system", "user:api", "user:api", "user:api"]

    missing = await client.put("/api/v1/users/9999/abs-link", json={"abs_user_id": None})
    assert missing.status_code == 404
