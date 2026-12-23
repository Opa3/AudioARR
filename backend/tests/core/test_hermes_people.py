"""Who writes to the agent, and what it does for them (core/hermes/caller.py, tools.py)."""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.hermes import FOLLOW_EVENT, HermesTools, ToolError
from audioarr.core.hermes.caller import agent_logins, hashed
from audioarr.core.questions import ask_question
from audioarr.core.settings import SettingsStore
from audioarr.core.wishes import wish_book
from audioarr.db.models import (
    Book,
    HermesAccess,
    HistoryEvent,
    QuestionReason,
    User,
    Wish,
    WishStatus,
)

from ..fakes import RAD_1, RAD_2, RAD_3, STANDALONE, WOT_DE, default_fake
from .test_hermes_tools import Searches

type Sessions = async_sessionmaker[AsyncSession]

ALEX, SAM, KIM = "@alex:example.org", "@sam:example.org", "@kim:example.org"


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update("hermes", {"enabled": True, "people": True})
    return settings_store


@pytest.fixture
def searches() -> Searches:
    return Searches()


@pytest.fixture
async def tools(session_factory: Sessions, store: SettingsStore, searches: Searches) -> HermesTools:
    """Alex is an admin for the agent, Sam may request, Kim may do nothing."""
    async with session_factory() as session:
        session.add_all(
            [
                User(
                    login="alex",
                    display_name="Alex",
                    role="admin",
                    chat_name=ALEX,
                    hermes_access=HermesAccess.ADMIN,
                ),
                User(
                    login="sam",
                    display_name="Sam",
                    role="user",
                    chat_name=SAM,
                    hermes_access=HermesAccess.REQUEST,
                ),
                User(login="kim", role="user", chat_name=KIM),
            ]
        )
        await session.commit()
    fake = default_fake()
    return HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: fake,
        enqueue_search=searches,
    )


async def _wish(session_factory: Sessions, login: str, meta: Any = RAD_1, **values: Any) -> int:
    async with session_factory() as session:
        found = await add_edition(session, meta)
        book = await session.get(Book, found.book_id)
        assert book is not None
        wish = await wish_book(session, book, requested_by=login)
        for name, value in values.items():
            setattr(wish, name, value)
        await session.commit()
        return wish.id


async def _follows(session_factory: Sessions) -> list[int | None]:
    async with session_factory() as session:
        return list(
            await session.scalars(
                select(HistoryEvent.wish_id).where(HistoryEvent.event_type == FOLLOW_EVENT)
            )
        )


async def test_every_tool_asks_who_writes_only_while_people_are_told_apart(
    tools: HermesTools, store: SettingsStore
) -> None:
    for spec in tools.available():
        schema = tools.input_schema(spec)
        assert schema["required"][0] == "person"
        assert "Matrix" in schema["properties"]["person"]["description"]

    await store.update("hermes", {"people": False})

    for spec in tools.available():
        assert tools.input_schema(spec) == spec.input_schema
    # An agent that names the sender all the same is not refused for it.
    assert (await tools.call("list_requests", {"person": "@nobody:example.org"}))["total"] == 0


@pytest.mark.parametrize(
    ("person", "answer"),
    [
        (None, "wer schreibt"),
        ("  ", "wer schreibt"),
        (7, "wer schreibt"),
        ("@nobody:example.org", "keiner Person zugeordnet"),
        ("alex", "keiner Person zugeordnet"),
        (KIM, "kim darf über den Agenten nichts tun"),
    ],
)
async def test_whoever_may_not_gets_a_clear_no_and_nothing_happens(
    tools: HermesTools, session_factory: Sessions, person: object, answer: str
) -> None:
    arguments = {"asin": RAD_2.asin} | ({"person": person} if person is not None else {})

    with pytest.raises(ToolError, match=answer):
        await tools.call("request_audiobook", arguments)

    async with session_factory() as session:
        assert list(await session.scalars(select(Wish))) == []


async def test_a_request_counts_for_the_person_and_waits_for_approval(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    result = await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": SAM.upper()})

    assert result["result"] == "waiting_for_approval"
    assert result["text"] == (
        "„Die Jagd beginnt“ von Robert Jordan ist angefragt und wartet auf die Freigabe."
    )
    assert result["request"]["requested_by"] == "sam"
    assert searches.queued == []
    # The reports go to the agent's one room, not to Sam: nothing is followed.
    assert await _follows(session_factory) == []


async def test_without_approval_a_request_of_a_person_is_searched_at_once(
    tools: HermesTools, store: SettingsStore, searches: Searches
) -> None:
    await store.update("portal", {"require_approval": False})

    result = await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": SAM})

    assert result["result"] == "requested"
    assert result["message"] == "Requested. AudioARR searches now."
    assert searches.queued == [result["request"]["request_id"]]


async def test_only_who_hears_the_reports_is_promised_one(
    tools: HermesTools, store: SettingsStore
) -> None:
    await store.update("portal", {"require_approval": False})
    promise = "AudioARR meldet sich, sobald es da ist."

    quiet = await tools.call("request_audiobook", {"asin": RAD_1.asin, "person": ALEX})
    await store.update("hermes", {"webhook_enabled": True})
    again = await tools.call("request_audiobook", {"asin": RAD_1.asin, "person": ALEX})
    of_sam = await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": SAM})

    assert promise not in quiet["text"]
    assert again["text"].endswith(f"ist schon angefragt. {promise}")
    assert promise not in of_sam["text"]


async def test_a_hidden_user_id_is_recognised(tools: HermesTools) -> None:
    result = await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": hashed(SAM)})

    assert result["request"]["requested_by"] == "sam"


async def test_an_admin_requests_without_approval_and_under_the_own_login(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    result = await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": ALEX})

    assert result["result"] == "requested"
    assert result["request"]["requested_by"] == "alex"
    wish_id = result["request"]["request_id"]
    assert searches.queued == [wish_id]
    assert await _follows(session_factory) == [wish_id]


async def test_limits_and_permissions_of_the_person_count(
    tools: HermesTools, store: SettingsStore, session_factory: Sessions
) -> None:
    await store.update("portal", {"max_open_wishes": 1})
    await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": SAM})

    with pytest.raises(ToolError, match="Das geht gerade nicht"):
        await tools.call("request_audiobook", {"asin": STANDALONE.asin, "person": SAM})
    assert (await tools.call("list_requests", {"person": SAM}))["total"] == 1

    async with session_factory() as session:
        sam = await session.scalar(select(User).where(User.login == "sam"))
        assert sam is not None
        sam.permission_overrides = {"request_series": False}
        await session.commit()
    with pytest.raises(ToolError, match="Sam darf keine ganzen Serien anfragen"):
        await tools.call("request_audiobook", {"series_asin": WOT_DE, "person": SAM})


async def test_a_person_sees_only_the_own_requests(
    tools: HermesTools, session_factory: Sessions
) -> None:
    theirs = await _wish(session_factory, "alex", RAD_1)
    own = await _wish(session_factory, "sam", RAD_3)

    listed = await tools.call("list_requests", {"person": SAM})
    assert [entry["request_id"] for entry in listed["requests"]] == [own]
    assert listed["text"].startswith("Nur die Anfragen von Sam. Offene Anfragen: 1.")
    assert (await tools.call("list_requests", {"person": ALEX}))["total"] == 2
    with pytest.raises(ToolError, match=f"Sam hat keine Anfrage {theirs}"):
        await tools.call("get_request", {"request_id": theirs, "person": SAM})
    with pytest.raises(ToolError, match="Sam hat keine Anfrage 4711"):
        await tools.call("get_request", {"request_id": 4711, "person": SAM})

    found = await tools.call("search_audiobooks", {"query": "Robert Jordan", "person": SAM})
    by_asin = {hit["asin"]: hit for hit in found["results"]}
    assert by_asin[RAD_1.asin]["state"] == "requested"
    assert "request_id" not in by_asin[RAD_1.asin]
    assert by_asin[RAD_3.asin]["request_id"] == own


async def test_a_book_somebody_else_requested_is_named_without_details(
    tools: HermesTools, session_factory: Sessions
) -> None:
    await _wish(session_factory, "alex", RAD_2)

    asked = await tools.call("request_audiobook", {"asin": RAD_2.asin, "person": SAM})
    status = await tools.call("get_status", {"query": "Die Jagd beginnt", "person": SAM})

    assert asked["result"] == "already_requested"
    assert "request" not in asked
    assert asked["text"] == (
        "„Die Jagd beginnt“ von Robert Jordan ist schon von jemand anderem angefragt."
    )
    assert status["text"] == asked["text"]
    assert (status["status"], status["followed"]) == ("requested", False)
    assert "request" not in status
    assert await _follows(session_factory) == []


async def test_a_person_does_not_read_messages_meant_for_an_admin(
    tools: HermesTools, session_factory: Sessions
) -> None:
    wish_id = await _wish(
        session_factory,
        "sam",
        status=WishStatus.NEEDS_ATTENTION,
        status_message="qBittorrent meldet einen Fehler: tracker.example.net",
    )

    own = await tools.call("get_request", {"request_id": wish_id, "person": SAM})
    admins = await tools.call("get_request", {"request_id": wish_id, "person": ALEX})

    assert "detail" not in own
    assert own["text"] == (
        "„Drohende Schatten“ von Robert Jordan braucht eine Entscheidung in AudioARR."
    )
    assert "tracker.example.net" in admins["detail"]
    assert admins["text"].endswith("Meldung: qBittorrent meldet einen Fehler: tracker.example.net.")


async def test_a_person_takes_back_only_what_is_the_own_and_not_downloaded(
    tools: HermesTools, session_factory: Sessions
) -> None:
    theirs = await _wish(session_factory, "alex", RAD_1)
    own = await _wish(session_factory, "sam", RAD_2)
    loading = await _wish(session_factory, "sam", RAD_3, status=WishStatus.DOWNLOADING)

    with pytest.raises(ToolError, match="Sam hat keine Anfrage"):
        await tools.call("cancel_request", {"request_id": theirs, "person": SAM})
    with pytest.raises(ToolError, match="lässt sich nicht mehr zurückziehen"):
        await tools.call("cancel_request", {"request_id": loading, "person": SAM})
    result = await tools.call("cancel_request", {"request_id": own, "person": SAM})

    assert result["result"] == "cancelled"
    assert result["text"] == "Die Anfrage für „Die Jagd beginnt“ von Robert Jordan ist abgebrochen."
    async with session_factory() as session:
        wish = await session.get(Wish, own)
        assert wish is not None and wish.status is WishStatus.CANCELLED


async def test_an_admin_takes_back_the_own_request_and_others_only_while_deciding(
    tools: HermesTools, store: SettingsStore, session_factory: Sessions
) -> None:
    own = await _wish(session_factory, "alex", RAD_1)
    theirs = await _wish(session_factory, "sam", RAD_2)

    assert (await tools.call("cancel_request", {"request_id": own, "person": ALEX}))["result"] == (
        "cancelled"
    )
    with pytest.raises(ToolError, match="not made through the agent"):
        await tools.call("cancel_request", {"request_id": theirs, "person": ALEX})
    await store.update("hermes", {"admin_tools": True})
    result = await tools.call("cancel_request", {"request_id": theirs, "person": ALEX})

    assert result["result"] == "cancelled"


async def test_only_admins_decide_through_the_agent(
    tools: HermesTools, store: SettingsStore, session_factory: Sessions
) -> None:
    await store.update("hermes", {"admin_tools": True})
    waiting = await _wish(session_factory, "sam", status=WishStatus.AWAITING_APPROVAL)

    with pytest.raises(ToolError, match="nur für Admins"):
        await tools.call("decide_request", {"request_id": waiting, "approve": True, "person": SAM})
    await tools.call("decide_request", {"request_id": waiting, "approve": True, "person": ALEX})

    async with session_factory() as session:
        approved = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.approved")
        )
        assert approved is not None
        assert approved.actor == "user:alex"


async def test_questions_are_answered_by_the_person_they_were_asked(
    tools: HermesTools, session_factory: Sessions
) -> None:
    async def asked(login: str, meta: Any) -> int:
        wish_id = await _wish(session_factory, login, meta, status=WishStatus.AWAITING_APPROVAL)
        async with session_factory() as session:
            wish = await session.get(Wish, wish_id)
            assert wish is not None
            await ask_question(
                session, wish, QuestionReason.OWN_QUESTION, by="kim", text="Geht auch gekürzt?"
            )
            await session.commit()
        return wish_id

    sams, alexs = await asked("sam", RAD_1), await asked("alex", RAD_2)
    yes = {"answer": "yes", "text": "Ja, gerne"}

    with pytest.raises(ToolError, match="Sam hat keine Anfrage"):
        await tools.call("answer_question", {"request_id": alexs, "person": SAM, **yes})
    assert (await tools.call("get_request", {"request_id": sams, "person": SAM}))["question"][
        "answer_with"
    ] == "answer_question"
    await tools.call("answer_question", {"request_id": sams, "person": SAM, **yes})
    await tools.call("answer_question", {"request_id": alexs, "person": ALEX, **yes})


async def test_the_agents_reports_speak_for_its_admins(
    tools: HermesTools, store: SettingsStore, session_factory: Sessions
) -> None:
    async with session_factory() as session:
        assert await agent_logins(session, store.current.hermes) == {"hermes", "alex"}
        await store.update("hermes", {"people": False, "user": "kim"})
        assert await agent_logins(session, store.current.hermes) == {"kim"}
