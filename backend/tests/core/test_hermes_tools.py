"""The tools a chat agent calls (core/hermes/tools.py)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audioarr.core.catalog import add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.hermes import FOLLOW_EVENT, TOOLS, HermesTools, ToolError
from audioarr.core.language_fallback import Counterpart, remember_counterpart
from audioarr.core.questions import ask_question
from audioarr.core.settings import SettingsStore
from audioarr.core.types import Language
from audioarr.core.wishes import wish_book
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    BookUnlock,
    FallbackState,
    HistoryEvent,
    LibraryItem,
    QuestionAnswer,
    QuestionReason,
    QuestionState,
    User,
    Wish,
    WishQuestion,
    WishStatus,
    WishVersion,
)

from ..fakes import EYE, RAD_1, RAD_2, STANDALONE, WOT_DE, FakeMetadata, default_fake, edition

type Sessions = async_sessionmaker[AsyncSession]

DUNE_DE = edition("B0DUNEDE01", "Dune", authors=("Frank Herbert",))
DUNE_EN = edition("B0DUNEEN01", "Dune", authors=("Frank Herbert",), language=Language.EN)


class Searches:
    """Stands for the pipeline: remembers which requests were queued for a search."""

    def __init__(self) -> None:
        self.queued: list[int] = []

    async def __call__(
        self, wish_ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> None:
        self.queued.extend(wish_ids)


class Tags:
    """Stands for ``jobs.kinds.queue_request_tags``: remembers the books a tag run was queued
    for."""

    def __init__(self) -> None:
        self.queued: list[int] = []

    async def __call__(
        self, book_ids: Sequence[int] | None, *, session: AsyncSession | None = None
    ) -> None:
        self.queued.extend(book_ids or ())


@pytest.fixture
async def store(session_factory: Sessions, tmp_path: Path) -> SettingsStore:
    settings_store = SettingsStore(
        session_factory, SecretCipher.load_or_create(tmp_path / "secret.key")
    )
    await settings_store.load()
    await settings_store.update(
        "audiobookshelf", {"url": "http://abs.test:13378", "public_url": "https://abs.example.org"}
    )
    return settings_store


@pytest.fixture
def metadata() -> FakeMetadata:
    fake = default_fake()
    for extra in (DUNE_DE, DUNE_EN):
        fake.editions[extra.provider_id] = extra
    return fake


@pytest.fixture
def searches() -> Searches:
    return Searches()


@pytest.fixture
def tags() -> Tags:
    return Tags()


@pytest.fixture
def tools(
    session_factory: Sessions,
    store: SettingsStore,
    metadata: FakeMetadata,
    searches: Searches,
    tags: Tags,
) -> HermesTools:
    return HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: metadata,
        enqueue_search=searches,
        queue_tags=tags,
    )


async def _follow_events(session_factory: Sessions) -> list[HistoryEvent]:
    async with session_factory() as session:
        return list(
            await session.scalars(
                select(HistoryEvent)
                .where(HistoryEvent.event_type == FOLLOW_EVENT)
                .order_by(HistoryEvent.id)
            )
        )


async def _wish_in_ui(session_factory: Sessions, meta: Any = RAD_2) -> int:
    """A request someone made in the web UI."""
    async with session_factory() as session:
        found = await add_edition(session, meta)
        book = await session.get(Book, found.book_id)
        assert book is not None
        wish = await wish_book(session, book, requested_by="alex")
        await session.commit()
        return wish.id


async def _suggest(session_factory: Sessions, wish_id: int, offered: Any = DUNE_EN) -> None:
    """The language model suggests ``offered`` for a request that finds nothing."""
    async with session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        wish.status = WishStatus.NOT_FOUND
        await remember_counterpart(
            session,
            wish,
            Counterpart(edition=offered, sure=False, reason="Übersetzung"),
            now=utcnow(),
        )
        await session.commit()


def test_every_tool_has_a_schema_an_agent_can_read() -> None:
    assert [spec.name for spec in TOOLS] == [
        "search_audiobooks",
        "request_audiobook",
        "list_requests",
        "get_request",
        "get_status",
        "queue",
        "whats_new",
        "whats_coming",
        "service_status",
        "answer_language_question",
        "answer_question",
        "cancel_request",
        "request_ebook",
        "cancel_ebook",
        "list_decisions",
        "get_decision",
        "find_releases",
        "grab_release",
        "decide_import",
        "browse_downloads",
        "import_folder",
        "decide_request",
        "search_again",
        "put_off_decision",
        "pause_downloads",
        "resume_downloads",
        "delete_audiobook",
    ]
    switches = [spec.switch for spec in TOOLS]
    assert switches == [None] * 12 + ["ebooks"] * 2 + ["decisions"] * 12 + ["deletions"]
    assert [spec.name for spec in TOOLS if spec.destructive] == ["delete_audiobook"]
    for spec in TOOLS:
        schema = spec.input_schema
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        for name, field in schema["properties"].items():
            assert field.get("description"), f"{spec.name}.{name} tells the agent nothing"


async def test_search_tells_what_can_be_requested(tools: HermesTools) -> None:
    result = await tools.call("search_audiobooks", {"query": "Jagd"})

    [hit] = [entry for entry in result["results"] if entry["asin"] == RAD_2.asin]
    assert hit["title"] == "Die Jagd beginnt"
    assert hit["authors"] == ["Robert Jordan"]
    assert hit["language"] == "de"
    assert hit["state"] == "not_requested"
    assert hit["series"] == [{"name": "Das Rad der Zeit", "position": "2", "series_asin": WOT_DE}]


async def test_search_knows_requested_and_available_books(
    tools: HermesTools, session_factory: Sessions
) -> None:
    wish_id = await _wish_in_ui(session_factory)
    async with session_factory() as session:
        found = await add_edition(session, RAD_1)
        session.add(
            LibraryItem(book_id=found.book_id, path="Robert Jordan/01", abs_item_id="li_rad1")
        )
        await session.commit()

    result = await tools.call("search_audiobooks", {"query": "Robert Jordan", "limit": 20})

    by_asin = {hit["asin"]: hit for hit in result["results"]}
    assert by_asin[RAD_2.asin]["state"] == "requested"
    assert by_asin[RAD_2.asin]["request_id"] == wish_id
    assert by_asin[RAD_1.asin]["state"] == "available"
    assert (
        by_asin[RAD_1.asin]["library_url"] == "https://abs.example.org/audiobookshelf/item/li_rad1"
    )


async def test_request_creates_a_request_the_agent_follows(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    result = await tools.call("request_audiobook", {"asin": "b0rad00002"})

    assert result["result"] == "requested"
    request = result["request"]
    assert request["title"] == "Die Jagd beginnt"
    assert request["requested_by"] == "hermes"
    assert request["followed_by_agent"] is True
    assert searches.queued == [request["request_id"]]
    async with session_factory() as session:
        wish = await session.get(Wish, request["request_id"])
        assert wish is not None
        assert wish.status is WishStatus.PENDING
        assert wish.edition_id is None  # any unabridged edition of the book will do
    [event] = await _follow_events(session_factory)
    assert (event.wish_id, event.actor, event.data) == (
        request["request_id"],
        "user:hermes",
        {"created": True},
    )


async def test_request_counts_for_the_login_of_the_settings(
    tools: HermesTools, store: SettingsStore
) -> None:
    await store.update("hermes", {"user": " alex "})

    result = await tools.call(
        "request_audiobook", {"asin": STANDALONE.asin, "only_this_edition": True}
    )

    assert result["request"]["requested_by"] == "alex"


async def test_requesting_twice_changes_nothing(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    first = await tools.call("request_audiobook", {"asin": RAD_2.asin})

    again = await tools.call("request_audiobook", {"asin": RAD_2.asin})

    assert again["result"] == "already_requested"
    assert again["request"]["request_id"] == first["request"]["request_id"]
    assert searches.queued == [first["request"]["request_id"]]
    assert len(await _follow_events(session_factory)) == 1


async def test_asking_for_a_request_of_the_web_ui_follows_it(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    wish_id = await _wish_in_ui(session_factory)

    result = await tools.call("request_audiobook", {"asin": RAD_2.asin})

    assert result["result"] == "already_requested"
    assert result["request"]["request_id"] == wish_id
    assert result["request"]["requested_by"] == "alex"
    assert result["request"]["followed_by_agent"] is True
    assert searches.queued == []
    [event] = await _follow_events(session_factory)
    assert (event.wish_id, event.data) == (wish_id, {"created": False})


async def test_a_book_in_the_library_is_not_requested(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    async with session_factory() as session:
        found = await add_edition(session, RAD_2)
        session.add(
            LibraryItem(book_id=found.book_id, path="Robert Jordan/02", abs_item_id="li_rad2")
        )
        await session.commit()

    result = await tools.call("request_audiobook", {"asin": RAD_2.asin})

    assert result["result"] == "already_available"
    assert result["library_url"] == "https://abs.example.org/audiobookshelf/item/li_rad2"
    assert searches.queued == []
    assert await _follow_events(session_factory) == []


async def test_an_unknown_asin_is_an_error_for_the_agent(tools: HermesTools) -> None:
    with pytest.raises(ToolError, match="B0NOTHERE1"):
        await tools.call("request_audiobook", {"asin": "B0NOTHERE1"})


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"asin": RAD_2.asin, "series_asin": WOT_DE},
        {"asin": "short"},
        {"series_asin": WOT_DE, "only_this_edition": True},
        {"asin": RAD_2.asin, "anything": 1},
    ],
)
async def test_wrong_arguments_are_told_not_guessed(
    tools: HermesTools, arguments: dict[str, Any]
) -> None:
    with pytest.raises(ToolError, match="Invalid arguments"):
        await tools.call("request_audiobook", arguments)


async def test_an_unknown_tool_is_an_error(tools: HermesTools) -> None:
    with pytest.raises(ToolError, match="Unknown tool"):
        await tools.call("delete_everything", {})


async def test_a_series_request_asks_for_every_missing_volume(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    result = await tools.call("request_audiobook", {"series_asin": WOT_DE})

    assert result["result"] == "requested"
    request = result["request"]
    assert request["type"] == "series"
    assert request["title"] == "Das Rad der Zeit"
    shown = await tools.call("get_request", {"request_id": request["request_id"]})
    assert [volume["title"] for volume in shown["volumes"]] == [
        "Drohende Schatten",
        "Die Jagd beginnt",
        "Die Hoffnung des Drachen",
    ]
    assert searches.queued == [volume["request_id"] for volume in shown["volumes"]]
    [event] = await _follow_events(session_factory)
    assert event.wish_id == request["request_id"]

    again = await tools.call("request_audiobook", {"series_asin": WOT_DE})
    assert again["result"] in ("already_requested", "nothing_to_request")
    assert len(searches.queued) == 3


@pytest.mark.parametrize("person", [True, False], ids=["person", "nobody"])
async def test_a_series_request_unlocks_the_volumes_there_for_its_person(
    session_factory: Sessions,
    store: SettingsStore,
    metadata: FakeMetadata,
    searches: Searches,
    person: bool,
) -> None:
    tags = Tags()
    tools = HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: metadata,
        enqueue_search=searches,
        queue_tags=tags,
    )
    async with session_factory() as session:
        there = (await add_edition(session, RAD_1)).book_id
        session.add(LibraryItem(book_id=there, path="Robert Jordan/01", abs_item_id="li_rad1"))
        if person:
            session.add(User(login="anna", role="user"))
        await session.commit()
    if person:
        await store.update("hermes", {"user": "anna"})

    result = await tools.call("request_audiobook", {"series_asin": WOT_DE})

    assert result["result"] == "requested"
    async with session_factory() as session:
        unlocks = (
            await session.execute(
                select(User.login, BookUnlock.book_id, BookUnlock.reason).join(
                    User, User.id == BookUnlock.user_id
                )
            )
        ).all()
    if person:
        # With "Jede Person sieht nur ihre Bücher" the account of anna shows the volume soon.
        assert [tuple(row) for row in unlocks] == [("anna", there, "series")]
        assert tags.queued == [there]
    else:
        # The agent's own login is nobody in AudioARR: nothing to unlock.
        assert unlocks == []
        assert tags.queued == []


async def test_a_book_there_is_unlocked_for_the_person_who_asks(
    session_factory: Sessions,
    store: SettingsStore,
    metadata: FakeMetadata,
    searches: Searches,
) -> None:
    tags = Tags()
    tools = HermesTools(
        session_factory=session_factory,
        settings_store=store,
        metadata=lambda: metadata,
        enqueue_search=searches,
        queue_tags=tags,
    )
    link = "https://abs.example.org/audiobookshelf/item/li_rad2"
    async with session_factory() as session:
        there = (await add_edition(session, RAD_2)).book_id
        session.add(LibraryItem(book_id=there, path="Robert Jordan/02", abs_item_id="li_rad2"))
        # Her account in Audiobookshelf shows only her books (core/library/abs_access.py).
        session.add(User(login="anna", role="user", abs_limited_tag="Angefragt von anna"))
        await session.commit()
    await store.update("hermes", {"user": "anna"})

    [hit] = [
        entry
        for entry in (await tools.call("search_audiobooks", {"query": "Jagd"}))["results"]
        if entry["asin"] == RAD_2.asin
    ]
    assert (hit["state"], hit.get("locked"), hit.get("library_url")) == ("available", True, None)

    result = await tools.call("request_audiobook", {"asin": RAD_2.asin})

    assert (result["result"], result["library_url"]) == ("already_available", link)
    assert tags.queued == [there]
    async with session_factory() as session:
        unlocks = (await session.execute(select(BookUnlock.book_id, BookUnlock.reason))).all()
    assert [tuple(row) for row in unlocks] == [(there, "button")]
    [hit] = [
        entry
        for entry in (await tools.call("search_audiobooks", {"query": "Jagd"}))["results"]
        if entry["asin"] == RAD_2.asin
    ]
    assert (hit.get("locked"), hit["library_url"]) == (None, link)
    assert searches.queued == []

    # Asked again: unlocked before, no new tag run.
    await tools.call("request_audiobook", {"asin": RAD_2.asin})
    assert tags.queued == [there]


async def test_list_requests_filters_by_state_and_words(
    tools: HermesTools, session_factory: Sessions
) -> None:
    rad = (await tools.call("request_audiobook", {"asin": RAD_2.asin}))["request"]["request_id"]
    dune = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"]["request_id"]
    async with session_factory() as session:
        wish = await session.get(Wish, dune)
        assert wish is not None
        wish.status = WishStatus.NEEDS_ATTENTION
        wish.status_message = "Import braucht eine Entscheidung"
        await session.commit()

    everything = await tools.call("list_requests", {})
    assert [entry["request_id"] for entry in everything["requests"]] == [dune, rad]

    problems = await tools.call("list_requests", {"filter": "problems"})
    [problem] = problems["requests"]
    assert (problem["request_id"], problem["problem"], problem["detail"]) == (
        dune,
        True,
        "Import braucht eine Entscheidung",
    )

    by_author = await tools.call("list_requests", {"filter": "all", "query": "jordan"})
    assert [entry["request_id"] for entry in by_author["requests"]] == [rad]
    by_series = await tools.call("list_requests", {"query": "rad der zeit"})
    assert [entry["request_id"] for entry in by_series["requests"]] == [rad]
    assert (await tools.call("list_requests", {"query": "gibt es nicht"}))["requests"] == []


async def test_get_request_of_an_unknown_number(tools: HermesTools) -> None:
    with pytest.raises(ToolError, match="no request 4711"):
        await tools.call("get_request", {"request_id": 4711})


async def test_an_open_language_question_is_shown_and_answered(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    await _suggest(session_factory, request_id)
    searches.queued.clear()

    shown = await tools.call("get_request", {"request_id": request_id})
    question = shown["question"]
    assert question["type"] == "other_language"
    assert question["offered_language"] == "en"
    assert question["answer_with"] == "answer_language_question"
    assert "englische Ausgabe „Dune“" in question["text"]

    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": True}
    )

    assert answer["result"] == "accepted"
    assert "question" not in answer["request"]
    assert searches.queued == [request_id]
    async with session_factory() as session:
        wish = await session.get(Wish, request_id)
        assert wish is not None
        assert wish.fallback_state is FallbackState.READY
        accepted = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.fallback_accepted")
        )
        assert accepted is not None
        assert accepted.actor == "user:hermes"


async def test_a_suggested_edition_someone_else_wished_is_asked_all_the_same(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    await _wish_in_ui(session_factory, DUNE_EN)
    await _suggest(session_factory, request_id)

    shown = await tools.call("get_request", {"request_id": request_id})
    assert shown["question"]["answer_with"] == "answer_language_question"
    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": True}
    )

    # The yes waits for the other request; the search does not take the edition before.
    assert answer["result"] == "accepted"
    assert answer["message"].startswith("Someone else requested the edition")
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        assert wish.fallback_state is FallbackState.READY


async def test_declining_keeps_the_request_as_it_was(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    await _suggest(session_factory, request_id)
    searches.queued.clear()

    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": False}
    )

    assert answer["result"] == "declined"
    assert searches.queued == []
    async with session_factory() as session:
        wish = await session.get(Wish, request_id)
        assert wish is not None
        assert wish.fallback_state is FallbackState.DECLINED

    with pytest.raises(ToolError):  # nothing left to answer
        await tools.call("answer_language_question", {"request_id": request_id, "accept": True})


async def test_the_question_of_a_volume_is_answered_through_the_series_request(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"series_asin": WOT_DE}))["request"][
        "request_id"
    ]
    shown = await tools.call("get_request", {"request_id": request_id})
    first = shown["volumes"][0]["request_id"]
    await _suggest(session_factory, first, EYE)

    listed = await tools.call("get_request", {"request_id": request_id})
    assert [volume["request_id"] for volume in listed["volumes_with_question"]] == [first]

    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": True}
    )

    assert answer["result"] == "accepted"
    assert answer["request"]["request_id"] == first


async def test_cancel_only_what_came_through_the_agent(
    tools: HermesTools, session_factory: Sessions
) -> None:
    own = (await tools.call("request_audiobook", {"asin": RAD_2.asin}))["request"]["request_id"]
    foreign = await _wish_in_ui(session_factory, STANDALONE)

    with pytest.raises(ToolError, match="not made through the agent"):
        await tools.call("cancel_request", {"request_id": foreign})

    result = await tools.call("cancel_request", {"request_id": own})

    assert result["result"] == "cancelled"
    async with session_factory() as session:
        wish = await session.get(Wish, own)
        other = await session.get(Wish, foreign)
        assert wish is not None and other is not None
        assert wish.status is WishStatus.CANCELLED
        assert other.status is WishStatus.PENDING
    with pytest.raises(ToolError, match="not open"):
        await tools.call("cancel_request", {"request_id": own})


async def test_a_volume_is_cancelled_with_its_series_request_only(tools: HermesTools) -> None:
    request_id = (await tools.call("request_audiobook", {"series_asin": WOT_DE}))["request"][
        "request_id"
    ]
    shown = await tools.call("get_request", {"request_id": request_id})

    with pytest.raises(ToolError, match="whole series request"):
        await tools.call("cancel_request", {"request_id": shown["volumes"][0]["request_id"]})

    result = await tools.call("cancel_request", {"request_id": request_id})
    assert result["result"] == "cancelled"


async def _ask(
    session_factory: Sessions,
    request_id: int,
    reason: QuestionReason,
    *,
    by: str | None = None,
    text: str | None = None,
    params: dict[str, Any] | None = None,
    offer: bool = False,
) -> int:
    """AudioARR (or the admin ``by``) asks the person behind the request."""
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        offer_book = await session.get(Book, wish.fallback_book_id) if offer else None
        question = await ask_question(
            session, wish, reason, by=by, text=text, params=params, offer_book=offer_book
        )
        await session.commit()
        return question.id


async def _not_found(session_factory: Sessions, request_id: int) -> None:
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        wish.status = WishStatus.NOT_FOUND
        await session.commit()


async def test_a_question_of_audioarr_is_shown_and_answered(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": RAD_2.asin}))["request"][
        "request_id"
    ]
    await _not_found(session_factory, request_id)
    question_id = await _ask(
        session_factory, request_id, QuestionReason.ABRIDGED_ONLY, params={"runtime_minutes": 540}
    )
    searches.queued.clear()

    shown = (await tools.call("get_request", {"request_id": request_id}))["question"]
    assert shown == {
        "type": "abridged_only",
        "question_id": question_id,
        "text": (
            "Ungekürzt gibt es „Die Jagd beginnt“ noch nicht. Ist die gekürzte Fassung "
            f"(9 Std.) auch okay? (Anfrage {request_id})"
        ),
        "answers": {"yes": "Ja, gekürzt", "no": "Nein, lieber warten"},
        "answer_with": "answer_question",
    }
    listed = await tools.call("list_requests", {})
    assert listed["requests"][0]["question"]["question_id"] == question_id

    answer = await tools.call("answer_question", {"request_id": request_id, "answer": "yes"})

    assert answer["result"] == "answered"
    assert "“Ja, gekürzt”" in answer["message"]
    assert "question" not in answer["request"]
    assert searches.queued == [request_id]
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        assert wish.wanted_version is WishVersion.ANY
        question = await session.get_one(WishQuestion, question_id)
        assert (question.state, question.answer, question.answered_by) == (
            QuestionState.ANSWERED,
            QuestionAnswer.YES,
            "hermes",
        )
        answered = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "wish.answered")
        )
        assert answered is not None and answered.actor == "user:hermes"
    with pytest.raises(ToolError, match="no open question"):
        await tools.call("answer_question", {"request_id": request_id, "answer": "no"})


async def test_the_agent_answers_only_questions_of_its_own_requests(
    tools: HermesTools, session_factory: Sessions
) -> None:
    request_id = await _wish_in_ui(session_factory)
    await tools.call("request_audiobook", {"asin": RAD_2.asin})  # now it follows the request
    await _not_found(session_factory, request_id)
    await _ask(session_factory, request_id, QuestionReason.ABRIDGED_ONLY)

    shown = await tools.call("get_request", {"request_id": request_id})
    assert "question" not in shown  # it is alex's: he answers in AudioARR
    with pytest.raises(ToolError, match="person who made the request"):
        await tools.call("answer_question", {"request_id": request_id, "answer": "yes"})


async def test_an_admin_question_in_own_words_needs_words_and_a_note_no_answer(
    tools: HermesTools, session_factory: Sessions
) -> None:
    async with session_factory() as session:
        asked, noted = [
            await wish_book(
                session,
                await session.get_one(Book, (await add_edition(session, meta)).book_id),
                requested_by="hermes",
                needs_approval=True,
            )
            for meta in (RAD_1, STANDALONE)
        ]
        await session.commit()
        asked_id, noted_id = asked.id, noted.id
    await _ask(
        session_factory, asked_id, QuestionReason.OWN_QUESTION, by="admin", text="Hörspiel okay?"
    )
    await _ask(
        session_factory, noted_id, QuestionReason.NOT_POSSIBLE, by="admin", text="Gibt es nicht"
    )

    shown = (await tools.call("get_request", {"request_id": asked_id}))["question"]
    assert shown["text"] == f"Ein Admin fragt: „Hörspiel okay?“ (Anfrage {asked_id})"
    assert shown["answers"] == {"yes": "Antwort", "no": "Ist mir egal"}
    assert shown["yes_needs_text"] is True
    with pytest.raises(ToolError, match="Antwort dazu"):
        await tools.call("answer_question", {"request_id": asked_id, "answer": "yes"})
    done = await tools.call(
        "answer_question", {"request_id": asked_id, "answer": "yes", "text": "Ja, gern"}
    )
    assert done["request"]["status"] == "awaiting_approval"  # an admin decides now

    assert "question" not in await tools.call("get_request", {"request_id": noted_id})
    with pytest.raises(ToolError, match="note from an admin"):
        await tools.call("answer_question", {"request_id": noted_id, "answer": "no"})


async def test_answering_the_language_question_answers_the_question_in_the_app_too(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    await _suggest(session_factory, request_id)
    question_id = await _ask(session_factory, request_id, QuestionReason.OTHER_LANGUAGE, offer=True)
    searches.queued.clear()

    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": True}
    )

    assert answer["result"] == "accepted"
    assert searches.queued == [request_id]
    async with session_factory() as session:
        question = await session.get_one(WishQuestion, question_id)
        assert (question.state, question.answer) == (QuestionState.ANSWERED, QuestionAnswer.YES)
        wish = await session.get_one(Wish, request_id)
        assert wish.fallback_state is FallbackState.READY


async def _in_library(session_factory: Sessions, request_id: int) -> int:
    """The suggested English edition is in the library already: AudioARR asks ``in_library``
    about it, as the search does."""
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        assert wish.fallback_book_id is not None
        item = LibraryItem(book_id=wish.fallback_book_id, path="Frank Herbert/Dune")
        session.add(item)
        await session.flush()
        question = await ask_question(
            session,
            wish,
            QuestionReason.IN_LIBRARY,
            by=None,
            params={"library_item_id": item.id},
            offer_book=await session.get_one(Book, wish.fallback_book_id),
        )
        await session.commit()
        return question.id


@pytest.mark.parametrize("accept", [True, False])
async def test_a_suggested_edition_in_the_library_is_answered_as_that_question(
    tools: HermesTools, session_factory: Sessions, searches: Searches, tags: Tags, accept: bool
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    await _suggest(session_factory, request_id)
    question_id = await _in_library(session_factory, request_id)
    searches.queued.clear()

    shown = (await tools.call("get_request", {"request_id": request_id}))["question"]
    assert (shown["type"], shown["question_id"]) == ("in_library", question_id)
    assert shown["answer_with"] == "answer_question"

    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": accept}
    )

    async with session_factory() as session:
        question = await session.get_one(WishQuestion, question_id)
        wish = await session.get_one(Wish, request_id)
        assert question.state is QuestionState.ANSWERED
        if accept:
            assert question.answer is QuestionAnswer.YES
            assert wish.status is WishStatus.FULFILLED
            assert "fulfilled" in answer["message"]
            assert searches.queued == []
            # The own account in Audiobookshelf shows the book soon.
            assert tags.queued == [wish.book_id]
        else:
            assert tags.queued == []
            assert question.answer is QuestionAnswer.NO
            assert wish.fallback_state is FallbackState.DECLINED
            assert answer["message"] == "AudioARR keeps searching the edition that was asked for."
            assert searches.queued == [request_id]


async def test_listening_now_through_the_agent_tags_the_book_at_once(
    tools: HermesTools, session_factory: Sessions, tags: Tags
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    await _suggest(session_factory, request_id)
    await _in_library(session_factory, request_id)

    answer = await tools.call("answer_question", {"request_id": request_id, "answer": "yes"})

    assert answer["result"] == "answered"
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        assert wish.status is WishStatus.FULFILLED
    assert tags.queued == [wish.book_id]


async def test_a_sure_counterpart_in_the_library_is_answered_as_that_question_too(
    tools: HermesTools, session_factory: Sessions, searches: Searches
) -> None:
    request_id = (await tools.call("request_audiobook", {"asin": DUNE_DE.asin}))["request"][
        "request_id"
    ]
    async with session_factory() as session:
        wish = await session.get_one(Wish, request_id)
        wish.status = WishStatus.NOT_FOUND
        # Audible links the English edition: decided, no suggestion waits.
        await remember_counterpart(
            session, wish, Counterpart(edition=DUNE_EN, sure=True, reason="gleich"), now=utcnow()
        )
        await session.commit()
    question_id = await _in_library(session_factory, request_id)

    answer = await tools.call(
        "answer_language_question", {"request_id": request_id, "accept": False}
    )

    assert answer["result"] == "declined"
    async with session_factory() as session:
        question = await session.get_one(WishQuestion, question_id)
        assert (question.state, question.answer) == (QuestionState.ANSWERED, QuestionAnswer.NO)
        wish = await session.get_one(Wish, request_id)
        assert wish.fallback_state is FallbackState.READY


async def test_asking_for_someone_elses_request_does_not_make_it_the_agents(
    tools: HermesTools, session_factory: Sessions
) -> None:
    foreign = await _wish_in_ui(session_factory)
    asked = await tools.call("request_audiobook", {"asin": RAD_2.asin})
    assert asked["result"] == "already_requested"

    with pytest.raises(ToolError, match="not made through the agent"):
        await tools.call("cancel_request", {"request_id": foreign})
    await _suggest(session_factory, foreign)
    with pytest.raises(ToolError, match="someone else's"):
        await tools.call("answer_language_question", {"request_id": foreign, "accept": False})

    async with session_factory() as session:
        wish = await session.get_one(Wish, foreign)
        assert wish.status is not WishStatus.CANCELLED
        assert wish.fallback_state is FallbackState.SUGGESTED
