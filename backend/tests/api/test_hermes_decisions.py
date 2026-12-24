"""Decisions through the chat agent (core/hermes/decisions.py), wired as the app wires them."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from audioarr.core.hermes import HermesTools, ToolError
from audioarr.db.models import (
    Author,
    DecisionSnooze,
    Download,
    DownloadStage,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Job,
    QuestionReason,
    Release,
    Wish,
    WishQuestion,
    WishStatus,
)
from audioarr.integrations.download_clients.base import AddDownload, DownloadState
from audioarr.jobs.importing import IMPORT_RUN
from audioarr.jobs.pipeline import SEARCH_WISH

from ..fakes import FakeDownloadClient, FakeIndexer, FakeMetadata, mam_hit

GOOD = mam_hit("Die Jagd beginnt by Robert Jordan [GER / M4B]", freeleech=True)
ABRIDGED = mam_hit("Die Jagd beginnt (gekürzt) by Robert Jordan [GER / M4B]")
RUNTIME = {"code": "runtime_mismatch", "detail": "10 statt 900 Minuten", "rel_path": ""}
ARCHIVE = {"code": "archive", "detail": "", "rel_path": "extras.zip"}
FOLDERS = {
    "code": "author_folder_ambiguous",
    "detail": "Jordan, Robert, Robert Jordan",
    "rel_path": "",
    "choices": ["Jordan, Robert", "Robert Jordan"],
}


@pytest.fixture(autouse=True)
async def _agent_decides(app: FastAPI, metadata: FakeMetadata) -> None:
    app.state.metadata = metadata
    await app.state.settings_store.update("hermes", {"enabled": True, "admin_tools": True})


@pytest.fixture
def tools(app: FastAPI) -> HermesTools:
    hermes_tools: HermesTools = app.state.hermes_tools
    return hermes_tools


async def _wish(client: httpx.AsyncClient, asin: str = "B0RAD00002") -> int:
    response = await client.post("/api/v1/wishes", json={"edition_asin": asin})
    assert response.status_code == 201, response.text
    wish_id: int = response.json()["id"]
    return wish_id


async def _set(app: FastAPI, wish_id: int, **values: Any) -> None:
    async with app.state.session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        for name, value in values.items():
            setattr(wish, name, value)
        await session.commit()


async def _stuck_import(app: FastAPI, wish_id: int, *problems: dict[str, Any]) -> int:
    """An import of the wish that stopped at ``problems``, as the importer leaves it."""
    async with app.state.session_factory() as session:
        wish = await session.get(Wish, wish_id)
        assert wish is not None
        job = ImportJob(
            source_path="/data/downloads/Die Jagd beginnt",
            status=ImportStatus.NEEDS_ATTENTION,
            wish_id=wish.id,
            book_id=wish.book_id,
            result={
                "plan": {
                    "folders": ["Robert Jordan", "Das Rad der Zeit (DE)", "02 - Die Jagd beginnt"],
                    "problems": list(problems),
                }
            },
        )
        session.add(job)
        wish.status = WishStatus.NEEDS_ATTENTION
        wish.status_message = "Import braucht eine Entscheidung"
        await session.commit()
        return job.id


async def _hit(app: FastAPI, wish_id: int, title: str, *, rejections: list[str]) -> int:
    async with app.state.session_factory() as session:
        release = Release(
            wish_id=wish_id,
            indexer_id="1",
            indexer_name="MyAnonamouse",
            guid=f"mam:{title}",
            title=title,
            rejections=rejections,
            attributes={"confidence": 0.7},
        )
        session.add(release)
        await session.commit()
        return release.id


async def _forget_searches(app: FastAPI) -> None:
    """Drop the searches queued when the requests were made: a queued search is not queued
    twice, so only an empty queue shows what a tool queued."""
    async with app.state.session_factory() as session:
        for job in await session.scalars(select(Job).where(Job.kind == SEARCH_WISH)):
            await session.delete(job)
        await session.commit()


async def _queued(app: FastAPI, kind: str) -> list[dict[str, Any]]:
    async with app.state.session_factory() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == kind).order_by(Job.id))
        return [dict(job.payload) for job in jobs]


async def test_the_tools_for_decisions_come_only_when_switched_on(
    app: FastAPI, tools: HermesTools
) -> None:
    names = [spec.name for spec in tools.available()]
    assert names[12:] == [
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
    ]

    await app.state.settings_store.update("hermes", {"admin_tools": False})

    assert [spec.name for spec in tools.available()] == names[:12]
    with pytest.raises(ToolError, match="ausgeschaltet"):
        await tools.call("list_decisions", {})


async def test_what_waits_is_listed_with_its_options(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    stuck = await _wish(client, "B0RAD00002")
    await _stuck_import(app, stuck, RUNTIME)
    waiting = await _wish(client, "B0RAD00001")
    await _set(app, waiting, status=WishStatus.AWAITING_APPROVAL, requested_by="anna")
    hits = await _wish(client, "B0RAD00003")
    await _set(app, hits, status=WishStatus.NOT_FOUND)
    await _hit(app, hits, "Der Drache ist wiedergeboren", rejections=[])
    nothing = await _wish(client, "B0STAND001")
    await _set(app, nothing, status=WishStatus.NOT_FOUND)
    await _hit(app, nothing, "Ganz was anderes", rejections=["Anderer Titel"])

    listed = await tools.call("list_decisions", {})

    by_request = {entry["request_id"]: entry for entry in listed["decisions"]}
    assert set(by_request) == {stuck, waiting, hits}
    assert by_request[stuck]["reason"] == "import"
    assert by_request[stuck]["options"] == [
        "import_anyway",
        "other_release",
        "import_folder",
        "cancel",
    ]
    assert by_request[stuck]["message"] == (
        "Die Laufzeit weicht stark vom Katalog ab (10 statt 900 Minuten)"
    )
    assert (by_request[waiting]["reason"], by_request[waiting]["options"]) == (
        "approval",
        ["approve", "reject"],
    )
    assert by_request[waiting]["requested_by"] == "anna"
    assert by_request[hits]["reason"] == "pick_release"
    assert by_request[hits]["possible_hits"] == 1
    assert by_request[hits]["options"] == ["pick_release", "search_again", "cancel"]

    only = await tools.call("list_decisions", {"reason": "approval"})
    assert [entry["request_id"] for entry in only["decisions"]] == [waiting]


async def test_a_download_that_needs_a_person_offers_another_release(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client)
    await _set(
        app,
        wish_id,
        status=WishStatus.NEEDS_ATTENTION,
        status_message="qBittorrent meldet einen Fehler: tracker down",
    )

    decision = await tools.call("get_decision", {"request_id": wish_id})

    assert decision["reason"] == "download"
    assert decision["text"] == (
        "„Die Jagd beginnt“ braucht eine Entscheidung: qBittorrent meldet einen Fehler: "
        "tracker down. Möglich: eines der gefundenen Releases laden, einen Ordner aus den "
        f"Downloads importieren oder die Anfrage abbrechen. (Anfrage {wish_id})"
    )
    assert [option["with"] for option in decision["options"]] == [
        ["find_releases", "grab_release"],
        ["browse_downloads", "import_folder"],
        ["cancel_request"],
    ]
    assert decision["request"]["decide_with"] == "get_decision"


async def test_an_import_conflict_is_explained_and_imported_anyway(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client)
    import_id = await _stuck_import(app, wish_id, RUNTIME)

    decision = await tools.call("get_decision", {"request_id": wish_id})

    assert decision["reason"] == "import"
    assert decision["text"] == (
        "Der Import von „Die Jagd beginnt“ ist angehalten: Die Laufzeit weicht stark vom "
        "Katalog ab (10 statt 900 Minuten). Möglich: trotzdem importieren, stattdessen ein "
        "anderes Release laden, einen Ordner aus den Downloads importieren oder die Anfrage "
        f"abbrechen. (Anfrage {wish_id})"
    )
    assert decision["options"][0] == {
        "option": "import_anyway",
        "with": ["decide_import"],
        "text": "trotzdem importieren",
        "confirms": ["runtime_mismatch"],
    }
    assert decision["options"][1]["replace"] is True
    facts = decision["import"]
    assert facts["import_id"] == import_id
    assert facts["target"] == "Robert Jordan/Das Rad der Zeit (DE)/02 - Die Jagd beginnt"
    assert facts["problems"] == [
        {
            "code": "runtime_mismatch",
            "text": "Die Laufzeit weicht stark vom Katalog ab (10 statt 900 Minuten)",
            "can_confirm": True,
        }
    ]
    assert facts["catalog"]["title"] == "Die Jagd beginnt"
    assert decision["request"]["request_id"] == wish_id
    assert await tools.call("get_decision", {"import_id": import_id}) == decision

    answer = await tools.call("decide_import", {"import_id": import_id, "action": "import_anyway"})

    assert answer["result"] == "import_started"
    assert answer["confirmed"] == ["runtime_mismatch"]
    assert await _queued(app, IMPORT_RUN) == [{"import_job_id": import_id}]
    async with app.state.session_factory() as session:
        job = await session.get(ImportJob, import_id)
        assert job is not None
        assert job.status is ImportStatus.PENDING
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "import.retried")
        )
        assert event is not None
        assert event.actor == "user:hermes"
    # Decided: while the import runs again, nothing waits.
    with pytest.raises(ToolError, match="waits for no decision"):
        await tools.call("get_decision", {"request_id": wish_id})
    assert (await tools.call("list_decisions", {}))["message"] == "Nothing waits for a decision."


async def test_an_ambiguous_author_folder_is_chosen(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client)
    import_id = await _stuck_import(app, wish_id, FOLDERS)

    decision = await tools.call("get_decision", {"request_id": wish_id})

    assert decision["options"][0] == {
        "option": "choose_folder",
        "with": ["decide_import"],
        "text": "einen der Ordner wählen („Jordan, Robert“, „Robert Jordan“)",
        "choices": ["Jordan, Robert", "Robert Jordan"],
    }
    assert "run_again" not in [option["option"] for option in decision["options"]]
    assert decision["import"]["problems"][0]["choices"] == ["Jordan, Robert", "Robert Jordan"]
    with pytest.raises(ToolError, match="pass folder too"):
        await tools.call("decide_import", {"import_id": import_id, "action": "import_anyway"})
    with pytest.raises(ToolError, match="steht nicht zur Wahl"):
        await tools.call(
            "decide_import",
            {"import_id": import_id, "action": "choose_folder", "folder": "Jordan"},
        )

    answer = await tools.call(
        "decide_import",
        {"import_id": import_id, "action": "choose_folder", "folder": "Robert Jordan"},
    )

    assert answer["result"] == "import_started"
    async with app.state.session_factory() as session:
        author = await session.scalar(select(Author).where(Author.name == "Robert Jordan"))
        assert author is not None
        assert author.folder_name == "Robert Jordan"
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "import.retried")
        )
        assert event is not None
        assert event.message == "Import erneut gestartet, Autorenordner „Robert Jordan“ gewählt"


async def test_problems_that_cannot_be_confirmed_are_refused(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client)
    import_id = await _stuck_import(app, wish_id, RUNTIME, ARCHIVE)

    decision = await tools.call("get_decision", {"request_id": wish_id})

    assert [option["option"] for option in decision["options"]] == [
        "run_again",
        "other_release",
        "import_folder",
        "cancel",
    ]
    with pytest.raises(ToolError, match="cannot be confirmed: Der Download enthält ein Archiv"):
        await tools.call("decide_import", {"import_id": import_id, "action": "import_anyway"})
    with pytest.raises(ToolError, match="Invalid arguments"):
        await tools.call("decide_import", {"import_id": import_id, "action": "choose_folder"})


async def test_releases_are_found_and_the_chosen_one_is_downloaded(
    app: FastAPI,
    client: httpx.AsyncClient,
    tools: HermesTools,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
) -> None:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = [ABRIDGED, GOOD]
    wish_id = await _wish(client)

    empty = await tools.call("find_releases", {"request_id": wish_id})
    found = await tools.call("find_releases", {"request_id": wish_id, "search_now": True})
    stored = await tools.call("find_releases", {"request_id": wish_id})

    assert empty["message"].startswith("No hits stored")
    good, abridged = found["hits"]
    assert (good["title"], good["sure"], good["freeleech"]) == (GOOD.title, True, True)
    assert abridged["sure"] is False
    assert abridged["rejected"] == ["Gekürzte Fassung, das Profil verlangt ungekürzt"]
    assert "secret-key" not in str(found)
    assert stored["hits"] == found["hits"]
    assert prowlarr.closed

    answer = await tools.call("grab_release", {"release_id": abridged["release_id"]})

    assert answer["result"] == "downloading"
    assert answer["request"]["status"] == "downloading"
    assert [added.name for added in qbittorrent.added] == [ABRIDGED.title]
    async with app.state.session_factory() as session:
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "release.grabbed")
        )
        assert event is not None
        assert event.actor == "user:hermes"


async def test_a_waiting_download_is_only_replaced_when_asked(
    app: FastAPI,
    client: httpx.AsyncClient,
    tools: HermesTools,
    prowlarr: FakeIndexer,
    qbittorrent: FakeDownloadClient,
) -> None:
    prowlarr.hits["Die Jagd beginnt Robert Jordan"] = [ABRIDGED, GOOD]
    wish_id = await _wish(client)
    first, second = (
        await tools.call("find_releases", {"request_id": wish_id, "search_now": True})
    )["hits"]
    await tools.call("grab_release", {"release_id": first["release_id"]})
    async with app.state.session_factory() as session:
        download = await session.scalar(select(Download))
        assert download is not None
        download.stage = DownloadStage.SEEDING
        download.min_seed_seconds = 0
        await session.commit()

    with pytest.raises(ToolError, match="replace true"):
        await tools.call("grab_release", {"release_id": second["release_id"]})
    listed = await tools.call("find_releases", {"request_id": wish_id})
    assert listed["waiting_download"] == GOOD.title
    answer = await tools.call("grab_release", {"release_id": second["release_id"], "replace": True})

    assert answer["result"] == "downloading"
    assert [added.name for added in qbittorrent.added] == [GOOD.title, ABRIDGED.title]


async def test_finding_releases_needs_prowlarr(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client)

    with pytest.raises(ToolError, match="Prowlarr ist nicht eingerichtet"):
        await tools.call("find_releases", {"request_id": wish_id, "search_now": True})


async def test_a_request_waiting_for_approval_is_approved_or_rejected(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    approved = await _wish(client, "B0RAD00002")
    rejected = await _wish(client, "B0RAD00001")
    for wish_id in (approved, rejected):
        await _set(app, wish_id, status=WishStatus.AWAITING_APPROVAL, requested_by="anna")
    await _forget_searches(app)

    yes = await tools.call("decide_request", {"request_id": approved, "approve": True})
    no = await tools.call(
        "decide_request",
        {"request_id": rejected, "approve": False, "reason": "Gibt es schon als Hörspiel"},
    )

    assert (yes["result"], yes["request"]["status"]) == ("approved", "searching")
    assert (no["result"], no["request"]["status"]) == ("rejected", "rejected")
    assert await _queued(app, SEARCH_WISH) == [{"wish_id": approved}]
    async with app.state.session_factory() as session:
        question = await session.scalar(
            select(WishQuestion).where(WishQuestion.wish_id == rejected)
        )
        assert question is not None
        assert (question.reason, question.text) == (
            QuestionReason.NOT_POSSIBLE,
            "Gibt es schon als Hörspiel",
        )
    with pytest.raises(ToolError, match="wartet nicht auf eine Freigabe"):
        await tools.call("decide_request", {"request_id": approved, "approve": True})
    with pytest.raises(ToolError, match="Invalid arguments"):
        await tools.call("decide_request", {"request_id": approved, "approve": True, "reason": "x"})


async def test_search_again_opens_a_failed_request_and_searches_a_waiting_one(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    failed = await _wish(client, "B0RAD00002")
    await _set(app, failed, status=WishStatus.FAILED)
    waiting = await _wish(client, "B0RAD00001")
    await _set(app, waiting, status=WishStatus.NOT_FOUND)
    busy = await _wish(client, "B0RAD00003")
    await _set(app, busy, status=WishStatus.DOWNLOADING)
    await _forget_searches(app)

    opened = await tools.call("search_again", {"request_id": failed})
    searched = await tools.call("search_again", {"request_id": waiting})

    assert (opened["result"], opened["request"]["status"]) == ("opened_again", "searching")
    assert searched["result"] == "searching"
    queued = await _queued(app, SEARCH_WISH)
    assert {job["wish_id"] for job in queued} == {failed, waiting}
    with pytest.raises(ToolError, match="waits for no search"):
        await tools.call("search_again", {"request_id": busy})


async def test_a_folder_from_the_downloads_is_imported_for_a_request(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools, tmp_path: Path
) -> None:
    torrents = tmp_path / "torrents"
    (torrents / "Robert Jordan - Die Jagd beginnt").mkdir(parents=True)
    (torrents / "Robert Jordan - Die Jagd beginnt" / "01.mp3").write_bytes(b"x" * 1000)
    await app.state.settings_store.update(
        "qbittorrent",
        {
            "save_path": "/downloads/audioarr",
            "path_mappings": [{"remote": "/downloads", "local": str(torrents)}],
        },
    )
    await app.state.settings_store.update("library", {"root": str(tmp_path / "books")})
    wish_id = await _wish(client)

    listed = await tools.call("browse_downloads", {})

    assert listed["download_folders"] == [str(torrents)]
    [entry] = listed["entries"]
    assert (entry["name"], entry["audio_files"], entry["is_folder"]) == (
        "Robert Jordan - Die Jagd beginnt",
        1,
        True,
    )
    assert entry["fits_request"]["request_id"] == wish_id
    with pytest.raises(ToolError, match="Nur Ordner in"):
        await tools.call("browse_downloads", {"path": str(tmp_path)})

    answer = await tools.call("import_folder", {"path": entry["path"], "request_id": wish_id})

    assert answer["result"] == "import_started"
    assert await _queued(app, IMPORT_RUN) == [{"import_job_id": answer["import_id"]}]
    async with app.state.session_factory() as session:
        job = await session.get(ImportJob, answer["import_id"])
        assert job is not None
        assert (job.wish_id, job.source_path) == (wish_id, entry["path"])
        event = await session.scalar(
            select(HistoryEvent).where(HistoryEvent.event_type == "import.manual")
        )
        assert event is not None
        assert event.actor == "user:hermes"


async def test_an_admin_through_the_agent_cancels_any_open_request(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client)

    answer = await tools.call("cancel_request", {"request_id": wish_id})

    assert answer["request"]["status"] == "cancelled"

    other = await _wish(client, "B0RAD00001")
    await app.state.settings_store.update("hermes", {"admin_tools": False})
    with pytest.raises(ToolError, match="not made through the agent"):
        await tools.call("cancel_request", {"request_id": other})


async def _download(app: FastAPI, client: FakeDownloadClient, wish_id: int, **values: Any) -> str:
    """A download AudioARR started, as the client knows it."""
    client_id = await client.add(
        AddDownload(source=f"magnet:?xt={wish_id}", category="audioarr", save_path="/downloads")
    )
    client.update(client_id, **values)
    async with app.state.session_factory() as session:
        session.add(
            Download(
                wish_id=wish_id,
                client="qbittorrent",
                client_id=client_id,
                name=f"release {wish_id}",
                stage=DownloadStage.DOWNLOADING,
                progress=0.5,
            )
        )
        await session.commit()
    return client_id


async def _stages(app: FastAPI) -> list[DownloadStage]:
    async with app.state.session_factory() as session:
        return list(await session.scalars(select(Download.stage).order_by(Download.id)))


async def test_the_downloads_are_paused_and_go_on(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools, qbittorrent: FakeDownloadClient
) -> None:
    assert (await tools.call("pause_downloads", {}))["text"] == (
        "Gerade lädt nichts, es gibt nichts anzuhalten."
    )
    loading = await _download(
        app, qbittorrent, await _wish(client), state=DownloadState.DOWNLOADING, progress=0.5
    )
    # Complete since the last poll: it seeds, and the seed time must not stop.
    done = await _download(
        app,
        qbittorrent,
        await _wish(client, "B0RAD00001"),
        state=DownloadState.SEEDING,
        progress=1.0,
    )
    foreign = await qbittorrent.add(AddDownload(source="magnet:?xt=other", category="linux"))

    paused = await tools.call("pause_downloads", {})

    assert paused == {
        "result": "paused",
        "text": "Angehalten: 1 in qBittorrent.",
        "count": 1,
        "clients": [{"client": "qbittorrent", "count": 1}],
    }
    assert qbittorrent.paused == [loading]
    assert await _stages(app) == [DownloadStage.PAUSED, DownloadStage.DOWNLOADING]

    resumed = await tools.call("resume_downloads", {})

    assert resumed["text"] == "Fortgesetzt: 1 in qBittorrent."
    assert qbittorrent.resumed == [loading]
    assert done not in qbittorrent.paused and foreign not in qbittorrent.paused
    assert await _stages(app) == [DownloadStage.QUEUED, DownloadStage.DOWNLOADING]
    async with app.state.session_factory() as session:
        events = await session.scalars(
            select(HistoryEvent)
            .where(HistoryEvent.event_type.startswith("downloads."))
            .order_by(HistoryEvent.id)
        )
        assert [(event.event_type, event.actor, event.message) for event in events] == [
            ("downloads.paused", "user:hermes", "Angehalten: 1 in qBittorrent."),
            ("downloads.resumed", "user:hermes", "Fortgesetzt: 1 in qBittorrent."),
        ]
    assert (await tools.call("resume_downloads", {}))["text"] == "Kein Download ist angehalten."


async def test_a_client_that_does_not_answer_is_named(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools, qbittorrent: FakeDownloadClient
) -> None:
    await _download(app, qbittorrent, await _wish(client), state=DownloadState.DOWNLOADING)
    qbittorrent.unreachable = True

    answer = await tools.call("pause_downloads", {})

    assert (answer["result"], answer["count"]) == ("nothing_changed", 0)
    assert answer["text"] == ("qBittorrent hat nicht geantwortet: qBittorrent: connection refused")
    assert await _stages(app) == [DownloadStage.DOWNLOADING]


async def test_what_is_put_off_leaves_the_list_until_something_new_happens(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    stuck = await _wish(client, "B0RAD00002")
    await _stuck_import(app, stuck, RUNTIME)
    waiting = await _wish(client, "B0RAD00001")
    await _set(app, waiting, status=WishStatus.AWAITING_APPROVAL, requested_by="anna")

    done = await tools.call("put_off_decision", {"request_id": stuck, "hours": 48})

    assert done["result"] == "put_off"
    assert "2 Tage" in done["text"]
    listed = await tools.call("list_decisions", {})
    assert [entry["request_id"] for entry in listed["decisions"]] == [waiting]
    [later] = listed["put_off"]
    assert (later["request_id"], later["title"]) == (stuck, "Die Jagd beginnt")
    assert later["until"] == done["until"]
    detail = await tools.call("get_decision", {"request_id": stuck})
    assert detail["put_off_until"] == done["until"]

    # Put off again: one row, with the new time.
    again = await tools.call("put_off_decision", {"request_id": stuck, "hours": 1})
    async with app.state.session_factory() as session:
        [row] = await session.scalars(select(DecisionSnooze))
        assert row.wish_id == stuck

    # A newer import stops: that is a new intervention.
    await _stuck_import(app, stuck, ARCHIVE)
    listed = await tools.call("list_decisions", {})
    assert {entry["request_id"] for entry in listed["decisions"]} == {stuck, waiting}
    assert "put_off" not in listed
    assert again["result"] == "put_off"


async def test_only_what_waits_can_be_put_off(
    app: FastAPI, client: httpx.AsyncClient, tools: HermesTools
) -> None:
    wish_id = await _wish(client, "B0RAD00002")

    with pytest.raises(ToolError, match="waits for no decision"):
        await tools.call("put_off_decision", {"request_id": wish_id})
    with pytest.raises(ToolError, match="Invalid arguments"):
        await tools.call("put_off_decision", {"request_id": wish_id, "hours": 0})
