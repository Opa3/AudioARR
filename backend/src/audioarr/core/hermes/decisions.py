"""Decisions through the chat agent: what waits for a person in AudioARR, and the answers.

Only while decisions through the agent are switched on (``hermes.admin_tools``). Then the agent
may do what an admin does on the wish page when AudioARR needs a person ("Eingriff nötig"),
for every request, not only its own:

- see what waits (``list_decisions``) and what one decision is about (``get_decision``): an
  import that stopped at problems or failed (an import conflict), a download that needs a
  person, a search that found possible hits but none for sure, a request that waits for
  approval, one that failed,
- answer it: import anyway, run the import again, or choose one of several fitting author or
  series folders (``decide_import``); pick a release by hand, also in place of a finished
  download that waits (``find_releases``, ``grab_release``); import another folder from the
  downloads (``browse_downloads``, ``import_folder``); approve or reject
  (``decide_request``); open a failed request again or search now (``search_again``),
- hold AudioARR's own downloads and let them go on (``pause_downloads``, ``resume_downloads``,
  ``core/pausing.py``),
- put a decision off (``put_off_decision``): the agent leaves it out of ``list_decisions`` until
  then and, if it still waits, reports it once more (``remind_put_off``). The web page shows it all
  the same.

The same core functions as the web UI run, with the login of the agent (``login_of``), or of the
admin who wrote (``caller.py``), as the one who decided. ``get_decision`` and the reports
(``reports.py``) name the options with the tools for each, in words the agent can pass on: the
agent decides nothing by itself, it asks the person and acts on the answer
(``docs/hermes/SKILL.md``).
"""

import posixpath
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from audioarr.core.catalog import CatalogError, add_edition
from audioarr.core.crypto import SecretCipher
from audioarr.core.download_folder import FolderError, Source, list_existing
from audioarr.core.downloads import (
    CLIENT_NAMES,
    COMPLETE_STAGES,
    ClientSettings,
    GrabError,
    active_download,
    client_key,
    grab,
    release_protocol,
)
from audioarr.core.hermes.base import Args, NoArgs, ToolError, ToolSpec, compact, iso
from audioarr.core.hermes.caller import current_caller
from audioarr.core.hermes.texts import duration, listing, say
from audioarr.core.hermes.words import quoted
from audioarr.core.history import record
from audioarr.core.import_review import ImportReview, review
from audioarr.core.importer import ImportProblem, ProblemCode
from audioarr.core.imports import (
    ACTIVE_IMPORT_STATUSES,
    AMBIGUOUS_FOLDERS,
    ImportDecisionError,
    ManualImportError,
    accepted,
    check_manual_source,
    check_manual_wish,
    choose_folder,
    folder_choices,
    load_import,
    manual_import,
    problem_text,
    restart_import,
    stored_problems,
)
from audioarr.core.interactive_search import search_now
from audioarr.core.mam import MamGuard
from audioarr.core.notifications.messages import wish_title
from audioarr.core.packs import StoredPack, stored_pack
from audioarr.core.pausing import Switched, switch_download, unfinished
from audioarr.core.questions import QuestionError, turn_down
from audioarr.core.releases.scoring import SURE_MATCH
from audioarr.core.search import (
    FALLBACK_KEY,
    SearchBudget,
    SearchError,
    SearchLimitReachedError,
    load_wish,
    release_order,
)
from audioarr.core.settings import AppSettings, HermesLanguage, HermesSettings, SettingsStore
from audioarr.core.wishes import (
    OPEN_STATUSES,
    RETRYABLE,
    AlreadyOwnedError,
    AlreadyWishedError,
    WishError,
    approve_wish,
    retry_wish,
)
from audioarr.db.base import utcnow
from audioarr.db.models import (
    Book,
    BookAuthor,
    DecisionSnooze,
    Download,
    HistoryEvent,
    ImportJob,
    ImportStatus,
    Release,
    Wish,
    WishStatus,
)
from audioarr.integrations.base import IntegrationError, IntegrationRateLimitError
from audioarr.integrations.download_clients.base import DownloadClient
from audioarr.integrations.indexers.base import DownloadProtocol, Indexer
from audioarr.integrations.metadata.base import MetadataProvider

LIST_TOOL = "list_decisions"
GET_TOOL = "get_decision"
FIND_TOOL = "find_releases"
GRAB_TOOL = "grab_release"
DECIDE_IMPORT_TOOL = "decide_import"
BROWSE_TOOL = "browse_downloads"
IMPORT_FOLDER_TOOL = "import_folder"
DECIDE_REQUEST_TOOL = "decide_request"
SEARCH_AGAIN_TOOL = "search_again"
PUT_OFF_TOOL = "put_off_decision"
PAUSE_TOOL = "pause_downloads"
RESUME_TOOL = "resume_downloads"
CANCEL_TOOL = "cancel_request"
"""Served by ``tools.py``; with decisions switched on it cancels any open request."""

PUT_OFF_EVENT = "decision.put_off"
REMINDER_EVENT = "decision.reminder"
"""A put off decision still waits: the agent hears about it once more (``reports.py``)."""

MAX_REASON = 500
"""Like the reason of a rejection in the web UI."""
_WAITING_IMPORTS = frozenset({ImportStatus.NEEDS_ATTENTION, ImportStatus.FAILED})
_SEARCHABLE = frozenset({WishStatus.PENDING, WishStatus.NOT_FOUND})


def decides(settings: HermesSettings) -> bool:
    """Whether the agent may decide what waits for an admin: its tools are served and
    decisions through it are switched on."""
    return settings.enabled and settings.admin_tools


class Reason(StrEnum):
    """Why a request waits for a person."""

    IMPORT = "import"
    """An import stopped at problems or failed: an import conflict."""
    DOWNLOAD = "download"
    """The download needs a person: the download client reports an error, too many releases
    failed, a collection release does not hold the volume."""
    PICK_RELEASE = "pick_release"
    """The search found possible hits but none for sure, or automatic downloads are off."""
    APPROVAL = "approval"
    """A request of someone who needs approval."""
    FAILED = "failed"


class Option(StrEnum):
    """What a person may answer, each done with one or two tools (``_OPTION_TOOLS``)."""

    IMPORT_ANYWAY = "import_anyway"
    RUN_AGAIN = "run_again"
    CHOOSE_FOLDER = "choose_folder"
    OTHER_RELEASE = "other_release"
    """Load another release in place of the download whose import stopped."""
    PICK_RELEASE = "pick_release"
    IMPORT_FOLDER = "import_folder"
    SEARCH_AGAIN = "search_again"
    APPROVE = "approve"
    REJECT = "reject"
    CANCEL = "cancel"


_OPTION_TOOLS: dict[Option, tuple[str, ...]] = {
    Option.IMPORT_ANYWAY: (DECIDE_IMPORT_TOOL,),
    Option.RUN_AGAIN: (DECIDE_IMPORT_TOOL,),
    Option.CHOOSE_FOLDER: (DECIDE_IMPORT_TOOL,),
    Option.OTHER_RELEASE: (FIND_TOOL, GRAB_TOOL),
    Option.PICK_RELEASE: (FIND_TOOL, GRAB_TOOL),
    Option.IMPORT_FOLDER: (BROWSE_TOOL, IMPORT_FOLDER_TOOL),
    Option.SEARCH_AGAIN: (SEARCH_AGAIN_TOOL,),
    Option.APPROVE: (DECIDE_REQUEST_TOOL,),
    Option.REJECT: (DECIDE_REQUEST_TOOL,),
    Option.CANCEL: (CANCEL_TOOL,),
}

_OPTION_WORDS: dict[HermesLanguage, dict[Option, str]] = {
    HermesLanguage.DE: {
        Option.IMPORT_ANYWAY: "trotzdem importieren",
        Option.RUN_AGAIN: "den Import erneut versuchen",
        Option.CHOOSE_FOLDER: "einen der Ordner wählen ({choices})",
        Option.OTHER_RELEASE: "stattdessen ein anderes Release laden",
        Option.PICK_RELEASE: "eines der gefundenen Releases laden",
        Option.IMPORT_FOLDER: "einen Ordner aus den Downloads importieren",
        Option.SEARCH_AGAIN: "erneut suchen",
        Option.APPROVE: "freigeben",
        Option.REJECT: "ablehnen",
        Option.CANCEL: "die Anfrage abbrechen",
    },
    HermesLanguage.EN: {
        Option.IMPORT_ANYWAY: "import it anyway",
        Option.RUN_AGAIN: "try the import again",
        Option.CHOOSE_FOLDER: "choose one of the folders ({choices})",
        Option.OTHER_RELEASE: "load another release instead",
        Option.PICK_RELEASE: "load one of the releases found",
        Option.IMPORT_FOLDER: "import a folder from the downloads",
        Option.SEARCH_AGAIN: "search again",
        Option.APPROVE: "approve it",
        Option.REJECT: "reject it",
        Option.CANCEL: "cancel the request",
    },
}

_TEXTS: dict[HermesLanguage, dict[str, str]] = {
    HermesLanguage.DE: {
        "import": "Der Import von „{title}“ ist angehalten: {why}.",
        "import_failed": "Der Import von „{title}“ ist fehlgeschlagen: {why}.",
        "download": "„{title}“ braucht eine Entscheidung: {why}.",
        "pick_release": (
            "Für „{title}“ hat die Suche {count} mögliche Releases gefunden, keins davon sicher."
        ),
        "pick_sure": (
            "Für „{title}“ hat die Suche ein passendes Release gefunden, automatisches Laden ist "
            "aus."
        ),
        "approval": "{who} wünscht sich „{title}“. Das wartet auf Freigabe.",
        "failed": "„{title}“ ist fehlgeschlagen: {why}.",
        "someone": "Jemand",
        "options": "Möglich: {options}.",
        "or": "oder",
        "request": "(Anfrage {id})",
        "import_only": "(Import {id})",
    },
    HermesLanguage.EN: {
        "import": "The import of “{title}” stopped: {why}.",
        "import_failed": "The import of “{title}” failed: {why}.",
        "download": "“{title}” needs a decision: {why}.",
        "pick_release": (
            "The search found {count} possible releases of “{title}”, none of them for sure."
        ),
        "pick_sure": (
            "The search found a fitting release of “{title}”; automatic downloads are off."
        ),
        "approval": "{who} asks for “{title}”. It waits for approval.",
        "failed": "“{title}” failed: {why}.",
        "someone": "Someone",
        "options": "Possible: {options}.",
        "or": "or",
        "request": "(request {id})",
        "import_only": "(import {id})",
    },
}


class _Enqueue(Protocol):
    def __call__(
        self, ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> Awaitable[None]: ...


@dataclass(frozen=True, slots=True)
class Connections:
    """What the decisions reach beyond the database. ``api/mcp.py`` builds it from the
    adapters; a service that is not set up raises ``ToolError`` saying what is missing."""

    indexer: Callable[[AppSettings], Indexer]
    """Prowlarr as searches use it (``connections.search_settings``)."""
    download_client: Callable[
        [AppSettings, DownloadProtocol], tuple[DownloadClient, ClientSettings]
    ]
    """The client for releases of a protocol, with its settings."""
    usenet: Callable[[AppSettings], bool]
    """Usenet indexers are searched too (``connections.usenet_active``)."""
    enqueue_imports: _Enqueue
    cipher: SecretCipher
    budget: SearchBudget
    mam: MamGuard | None = None


# --- arguments -----------------------------------------------------------------------------


class ListDecisionsArgs(Args):
    reason: Literal["import", "download", "pick_release", "approval", "failed"] | None = Field(
        default=None,
        description=(
            "Only decisions of this kind. import: an import stopped or failed (import "
            "conflict). download: the download needs a person. pick_release: the search found "
            "possible hits, none for sure. approval: waits for approval. failed: the request "
            "failed. Leave out for all."
        ),
    )
    limit: int = Field(default=20, ge=1, le=50, description="How many at most, newest first.")


class DecisionArgs(Args):
    request_id: int | None = Field(
        default=None,
        description="Number of the request, from list_decisions, a report or get_request.",
    )
    import_id: int | None = Field(
        default=None,
        description="Instead of request_id: number of an import that belongs to no request.",
    )

    @model_validator(mode="after")
    def _one(self) -> "DecisionArgs":
        if (self.request_id is None) == (self.import_id is None):
            raise ValueError("give exactly one of request_id and import_id")
        return self


class FindReleasesArgs(Args):
    request_id: int = Field(
        description="Number of the request: a book request or one volume of a series request."
    )
    search_now: bool = Field(
        default=False,
        description=(
            "true: ask the indexers now; takes a moment and counts against the hourly search "
            "limit. false: the hits of the last search."
        ),
    )
    query: str | None = Field(
        default=None,
        min_length=2,
        max_length=200,
        description="Only with search_now: own search terms instead of title and author.",
    )
    limit: int = Field(default=10, ge=1, le=30, description="How many hits at most, best first.")

    @model_validator(mode="after")
    def _query_searches(self) -> "FindReleasesArgs":
        if self.query is not None and not self.search_now:
            raise ValueError("query needs search_now")
        return self


class GrabArgs(Args):
    release_id: int = Field(description="Number of the hit, from find_releases.")
    replace: bool = Field(
        default=False,
        description=(
            "true: a finished download of the request waits (its import stopped) and this "
            "release takes its place; that download is dropped. Only when the person chose "
            "another release instead of it."
        ),
    )


class DecideImportArgs(Args):
    import_id: int = Field(description="Number of the import, from get_decision.")
    action: Literal["import_anyway", "run_again", "choose_folder"] = Field(
        description=(
            "import_anyway: import despite every problem that can be confirmed (can_confirm). "
            "run_again: plan the import anew, for example after it failed or after the "
            "catalog was fixed. choose_folder: put the book into folder."
        )
    )
    folder: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description=(
            "For choose_folder, and for import_anyway when the import also stopped at an "
            "ambiguous author or series folder: one of the problem's choices, exactly as "
            "written there."
        ),
    )

    @model_validator(mode="after")
    def _folder(self) -> "DecideImportArgs":
        if self.action == "choose_folder" and self.folder is None:
            raise ValueError("choose_folder needs folder")
        if self.action == "run_again" and self.folder is not None:
            raise ValueError("folder goes with choose_folder or import_anyway")
        return self


class BrowseArgs(Args):
    path: str | None = Field(
        default=None,
        min_length=1,
        max_length=4096,
        description=(
            "A folder in the download folders, as an earlier answer names it (path of an "
            "entry, or one of download_folders). Leave out for the first download folder."
        ),
    )
    everything: bool = Field(
        default=False,
        description="Also entries without audio files, and films, comics and e-books.",
    )
    limit: int = Field(default=30, ge=1, le=100, description="How many entries at most.")


class ImportFolderArgs(Args):
    path: str = Field(
        min_length=2,
        max_length=4096,
        description="The folder or file to import, as browse_downloads names it (path).",
    )
    request_id: int | None = Field(
        default=None, description="The request the folder fulfils: gives the book."
    )
    asin: str | None = Field(
        default=None,
        min_length=10,
        max_length=10,
        description="Instead of request_id: the Audible edition it is, from search_audiobooks.",
    )

    @model_validator(mode="after")
    def _one(self) -> "ImportFolderArgs":
        if (self.request_id is None) == (self.asin is None):
            raise ValueError("give exactly one of request_id and asin")
        return self


class DecideRequestArgs(Args):
    request_id: int = Field(description="Number of the request that waits for approval.")
    approve: bool = Field(description="true: approve, AudioARR starts searching. false: reject it.")
    reason: str | None = Field(
        default=None,
        max_length=MAX_REASON,
        description=(
            "Only with false, optional: why, in the person's words. The one who asked reads it."
        ),
    )

    @model_validator(mode="after")
    def _reason(self) -> "DecideRequestArgs":
        if self.reason is not None:
            self.reason = self.reason.strip() or None
        if self.approve and self.reason is not None:
            raise ValueError("reason goes with approve false")
        return self


class SearchAgainArgs(Args):
    request_id: int = Field(
        description=(
            "Number of the request: a failed or cancelled one is opened again and searched, "
            "one that waits for its next search is searched now."
        )
    )


class PutOffArgs(DecisionArgs):
    hours: int = Field(default=24, ge=1, le=720, description="For how many hours.")


DECISION_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name=LIST_TOOL,
        title="List what waits for a decision",
        description=(
            "List what waits for an admin in AudioARR (Eingriff nötig), for every request: "
            "imports that stopped or failed (import conflicts), downloads that need a person, "
            "searches with possible hits but none for sure, requests waiting for approval, "
            "failed requests. Each entry names the options; get_decision explains one."
        ),
        arguments=ListDecisionsArgs,
        read_only=True,
        switch="decisions",
    ),
    ToolSpec(
        name=GET_TOOL,
        title="Explain one decision",
        description=(
            "Everything needed to decide one waiting request or import: what is wrong, for an "
            "import the catalog next to what the download holds (length, language, files) and "
            "the problems, and the options with the tools for each and words to pass on. Show "
            "the person text and options, and act only on their answer."
        ),
        arguments=DecisionArgs,
        read_only=True,
        switch="decisions",
    ),
    ToolSpec(
        name=FIND_TOOL,
        title="Find releases of a request",
        description=(
            "The release hits of one book request, best first: size, seeders, language, "
            "format, how sure the match is (sure) and why AudioARR would not take one by itself "
            "(rejected). The hits of the last search, or a new search with search_now. Then "
            "grab_release with the hit the person chose."
        ),
        arguments=FindReleasesArgs,
        read_only=True,
        switch="decisions",
    ),
    ToolSpec(
        name=GRAB_TOOL,
        title="Download a release",
        description=(
            "Download the hit the person chose (release_id from find_releases) for its "
            "request, also one AudioARR rejected. AudioARR imports it into Audiobookshelf by "
            "itself once it is done. A finished download of the request that waits is only "
            "replaced with replace."
        ),
        arguments=GrabArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=DECIDE_IMPORT_TOOL,
        title="Decide an import",
        description=(
            "Answer an import that stopped or failed (get_decision): import it anyway "
            "despite the problems that can be confirmed, run it again, or choose one of "
            "several fitting author or series folders. The import then runs in the "
            "background."
        ),
        arguments=DecideImportArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=BROWSE_TOOL,
        title="Look into the download folders",
        description=(
            "List what lies in a download folder of qBittorrent or SABnzbd, to import a folder "
            "by hand: audio files, size, what the name says, an open request the name fits, "
            "and an earlier import of it. Changes nothing. Open a folder with its path."
        ),
        arguments=BrowseArgs,
        read_only=True,
        switch="decisions",
    ),
    ToolSpec(
        name=IMPORT_FOLDER_TOOL,
        title="Import a folder by hand",
        description=(
            "Import a folder or file from the download folders (path from browse_downloads) "
            "as the book of a request, or as an Audible edition (asin). The import runs in the "
            "background; if it stops at a problem, get_decision shows it."
        ),
        arguments=ImportFolderArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=DECIDE_REQUEST_TOOL,
        title="Approve or reject a request",
        description=(
            "Approve a request that waits for approval, AudioARR then searches it (for a "
            "series every volume), or reject it, optionally with a reason the person who asked "
            "gets to read."
        ),
        arguments=DecideRequestArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=SEARCH_AGAIN_TOOL,
        title="Search a request again",
        description=(
            "Open a failed or cancelled request again and search it, or search a request "
            "that waits for its next search now. AudioARR downloads a sure hit by itself."
        ),
        arguments=SearchAgainArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=PUT_OFF_TOOL,
        title="Put a decision off",
        description=(
            "Put one waiting request or import off for some hours, when the person says later: "
            "list_decisions leaves it out until then, and it is reported again if it still "
            "waits. Nothing is decided by it."
        ),
        arguments=PutOffArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=PAUSE_TOOL,
        title="Pause the downloads",
        description=(
            "Hold AudioARR's own downloads that are not complete, in qBittorrent and SABnzbd, "
            "for example because the connection is needed for something else. What seeds keeps "
            "seeding, and downloads of other programs stay as they are. They stay paused until "
            "resume_downloads."
        ),
        arguments=NoArgs,
        read_only=False,
        switch="decisions",
    ),
    ToolSpec(
        name=RESUME_TOOL,
        title="Resume the downloads",
        description="Let AudioARR's own paused downloads in qBittorrent and SABnzbd go on.",
        arguments=NoArgs,
        read_only=False,
        switch="decisions",
    ),
)


# --- what waits ----------------------------------------------------------------------------


@dataclass(slots=True)
class Case:
    """One thing that waits for a person."""

    reason: Reason
    wish: Wish | None
    job: ImportJob | None = None
    hits: list[Release] = field(default_factory=list)
    """``PICK_RELEASE``: the hits a person may choose from."""


def _case_key(case: Case) -> str:
    if case.wish is not None:
        return f"request:{case.wish.id}"
    return f"import:{case.job.id if case.job is not None else 0}"


def _still(snooze: DecisionSnooze, case: Case) -> bool:
    """Whether ``case`` is what was put off, not something new about the same request."""
    return snooze.reason == case.reason.value and (
        case.job is None or snooze.import_job_id == case.job.id
    )


async def _put_off(
    session: AsyncSession, cases: Sequence[Case], now: datetime
) -> dict[str, DecisionSnooze]:
    """Those of ``cases`` that are put off, by ``_case_key``."""
    rows = {
        row.case_key: row
        for row in await session.scalars(select(DecisionSnooze).where(DecisionSnooze.until > now))
    }
    return {
        key: rows[key]
        for case in cases
        if (key := _case_key(case)) in rows and _still(rows[key], case)
    }


async def remind_put_off(session: AsyncSession, *, now: datetime, agent: bool) -> int:
    """Forget the put off decisions whose time is up. With ``agent`` (it listens and decides),
    write ``REMINDER_EVENT`` for those of a request that still wait. Returns how many; does not
    commit."""
    due = list(
        await session.scalars(
            select(DecisionSnooze).where(DecisionSnooze.until <= now).order_by(DecisionSnooze.id)
        )
    )
    reminded = 0
    for snooze in due:
        await session.delete(snooze)
        if not agent or snooze.wish_id is None:
            continue
        wish = await session.scalar(
            select(Wish).where(Wish.id == snooze.wish_id).options(*_wish_options())
        )
        case = await case_of(session, wish) if wish is not None else None
        if wish is None or case is None or not _still(snooze, case):
            continue
        record(
            session,
            REMINDER_EVENT,
            "Ein zurückgestellter Eingriff ist noch offen",
            wish_id=wish.id,
            book_id=wish.book_id,
            import_job_id=case.job.id if case.job is not None else None,
            data={"reason": case.reason.value},
        )
        reminded += 1
    return reminded


async def case_of(session: AsyncSession, wish: Wish) -> Case | None:
    """What ``wish`` waits for, ``None`` if it waits for no person. A series request waits
    only for its approval; the rest is decided for its volumes."""
    if wish.status is WishStatus.AWAITING_APPROVAL:
        return Case(Reason.APPROVAL, wish) if wish.parent_id is None else None
    if wish.series_id is not None or wish.book_id is None:
        return None
    if wish.status is WishStatus.NEEDS_ATTENTION:
        job = await _last_import(session, wish.id)
        if job is not None and job.status in ACTIVE_IMPORT_STATUSES:
            return None  # decided already: the import runs again
        if job is not None and job.status in _WAITING_IMPORTS:
            return Case(Reason.IMPORT, wish, job)
        return Case(Reason.DOWNLOAD, wish)
    if wish.status is WishStatus.FAILED:
        return Case(Reason.FAILED, wish)
    if wish.status is WishStatus.NOT_FOUND:
        hits = await _possible_hits(session, wish.id)
        return Case(Reason.PICK_RELEASE, wish, hits=hits) if hits else None
    return None


async def _last_import(session: AsyncSession, wish_id: int) -> ImportJob | None:
    """The newest import of the wish, unless a download came after it: then that download is
    what the wish waits for."""
    job = await session.scalar(
        select(ImportJob).where(ImportJob.wish_id == wish_id).order_by(ImportJob.id.desc()).limit(1)
    )
    if job is None:
        return None
    newer = await session.scalar(
        select(Download.id)
        .where(Download.wish_id == wish_id, Download.created_at > job.created_at)
        .limit(1)
    )
    return job if newer is None else None


def _possible() -> ColumnElement[bool]:
    """A stored hit no rule rejects."""
    possible: ColumnElement[bool] = (
        func.coalesce(func.json_array_length(Release.rejections), 0) == 0
    )
    return possible


async def _possible_hits(session: AsyncSession, wish_id: int) -> list[Release]:
    releases = await session.scalars(select(Release).where(Release.wish_id == wish_id, _possible()))
    return sorted(
        (release for release in releases if not (release.attributes or {}).get("blocked")),
        key=release_order,
    )


def import_options(job: ImportJob) -> list[Option]:
    """What may be done with an import that stopped or failed."""
    problems = stored_problems(job)
    done = accepted(job)
    choices = folder_choices(job)
    blocking = [
        problem
        for problem in problems
        if not problem.code.overridable and problem.code not in AMBIGUOUS_FOLDERS
    ]
    confirmable = [
        problem for problem in problems if problem.code.overridable and problem.code not in done
    ]
    options = [Option.CHOOSE_FOLDER] if choices else []
    if confirmable and not blocking:
        options.append(Option.IMPORT_ANYWAY)
    elif blocking or not choices:
        options.append(Option.RUN_AGAIN)
    return options


def options_of(case: Case) -> list[Option]:
    wish, job = case.wish, case.job
    if case.reason is Reason.APPROVAL:
        return [Option.APPROVE, Option.REJECT]
    if case.reason is Reason.FAILED:
        return [Option.SEARCH_AGAIN]
    options = import_options(job) if case.reason is Reason.IMPORT and job is not None else []
    open_book = wish is not None and wish.book_id is not None and wish.status in OPEN_STATUSES
    if open_book:
        if case.reason is Reason.IMPORT:
            options.append(Option.OTHER_RELEASE)
        else:
            options.append(Option.PICK_RELEASE)
        if case.reason is Reason.PICK_RELEASE:
            options.append(Option.SEARCH_AGAIN)
        else:
            options.append(Option.IMPORT_FOLDER)
        options.append(Option.CANCEL)
    return options


def option_facts(case: Case, language: HermesLanguage) -> list[dict[str, Any]]:
    """The options of ``case`` as the agent gets them: the tools to call, one after the other,
    and words to pass on."""
    words = _OPTION_WORDS[language]
    choices = _choices(case)
    named = ", ".join(f"„{quoted(name)}“" for name in choices)
    facts = []
    for option in options_of(case):
        entry: dict[str, Any] = {
            "option": option.value,
            "with": list(_OPTION_TOOLS[option]),
            "text": words[option].format(choices=named),
        }
        if option is Option.CHOOSE_FOLDER:
            entry["choices"] = choices
        elif option is Option.IMPORT_ANYWAY and case.job is not None:
            done = accepted(case.job)
            entry["confirms"] = sorted(
                {
                    problem.code.value
                    for problem in stored_problems(case.job)
                    if problem.code.overridable and problem.code not in done
                }
            )
        elif option is Option.OTHER_RELEASE:
            entry["replace"] = True
        facts.append(entry)
    return facts


def decision_text(case: Case, language: HermesLanguage) -> str:
    """The decision as sentences to pass on: what is wrong, what is possible, which request."""
    texts = _TEXTS[language]
    title = quoted(_title(case))
    why = _why(case).rstrip(". ")
    if case.reason is Reason.IMPORT:
        failed = case.job is not None and case.job.status is ImportStatus.FAILED
        text = texts["import_failed" if failed else "import"].format(title=title, why=why)
    elif case.reason is Reason.PICK_RELEASE:
        sure = any(_confidence(release) >= SURE_MATCH for release in case.hits)
        text = (
            texts["pick_sure"].format(title=title)
            if sure
            else texts["pick_release"].format(title=title, count=len(case.hits))
        )
    elif case.reason is Reason.APPROVAL:
        who = case.wish.requested_by if case.wish is not None else None
        text = texts["approval"].format(who=who or texts["someone"], title=title)
    else:
        text = texts[case.reason.value].format(title=title, why=why)
    words = _OPTION_WORDS[language]
    choices = ", ".join(f"„{quoted(name)}“" for name in _choices(case))
    named = [words[option].format(choices=choices) for option in options_of(case)]
    if named:
        listed = named[-1]
        if len(named) > 1:
            listed = f"{', '.join(named[:-1])} {texts['or']} {listed}"
        text = f"{text} {texts['options'].format(options=listed)}"
    if case.wish is not None:
        return f"{text} {texts['request'].format(id=case.wish.id)}"
    if case.job is not None:
        return f"{text} {texts['import_only'].format(id=case.job.id)}"
    return text  # pragma: no cover - a case has a wish or an import


def _choices(case: Case) -> list[str]:
    if case.job is None:
        return []
    return [name for names in folder_choices(case.job).values() for name in names]


def _title(case: Case) -> str:
    if case.wish is not None:
        return wish_title(case.wish)
    job = case.job
    if job is not None and job.book is not None:
        return job.book.title
    return posixpath.basename(job.source_path.rstrip("/")) if job is not None else ""


def _why(case: Case) -> str:
    """What is wrong, in AudioARR's own words (German, like every status)."""
    job = case.job
    if case.reason is Reason.IMPORT and job is not None:
        if job.status is ImportStatus.NEEDS_ATTENTION:
            texts = [problem_text(problem) for problem in stored_problems(job)]
            if texts:
                return "; ".join(texts)
        if job.error:
            return job.error
    if case.wish is not None and case.wish.status_message:
        return case.wish.status_message
    return ""


def _confidence(release: Release) -> float:
    return float((release.attributes or {}).get("confidence", 0.0))


async def decision_report(
    session: AsyncSession, wish: Wish, settings: HermesSettings, event: HistoryEvent
) -> tuple[Reason, str, dict[str, Any]] | None:
    """What the agent hears about ``event`` while it decides (``decides``): an import of
    ``wish`` that stopped or failed, or ``wish`` waiting for approval. ``None`` once that is
    decided, or when ``event`` is about something else."""
    case = await case_of(session, wish)
    if case is None:
        return None
    if event.event_type == REMINDER_EVENT:
        if case.reason.value != event.data.get("reason"):
            return None
    elif event.event_type == "wish.created":
        if case.reason is not Reason.APPROVAL:
            return None
    elif case.reason is not Reason.IMPORT or case.job is None:
        return None
    elif event.import_job_id is not None and case.job.id != event.import_job_id:
        return None  # an older stop: the newer one is reported on its own
    facts = compact(
        {
            "reason": case.reason.value,
            "request_id": wish.id,
            "import_id": case.job.id if case.job is not None else None,
            "options": option_facts(case, settings.language),
            "details_with": GET_TOOL,
        }
    )
    return case.reason, decision_text(case, settings.language), facts


# --- the tools -----------------------------------------------------------------------------


type Summary = Callable[[AsyncSession, int], Awaitable[dict[str, Any]]]
"""The summary of a request as the other tools give it (``HermesTools._one``)."""


class _EnqueueSearch(Protocol):
    def __call__(
        self, wish_ids: Sequence[int], *, session: AsyncSession | None = None
    ) -> Awaitable[None]: ...


def _wish_options() -> list[Any]:
    return [
        selectinload(Wish.book).selectinload(Book.author_links).selectinload(BookAuthor.author),
        selectinload(Wish.series),
    ]


class Decisions:
    """The tools of ``DECISION_TOOLS``. ``HermesTools`` serves them while ``decides``."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings_store: SettingsStore,
        metadata: Callable[[], MetadataProvider],
        enqueue_search: _EnqueueSearch,
        connections: Connections | None,
        summary: Summary,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = session_factory
        self._store = settings_store
        self._metadata = metadata
        self._enqueue_search = enqueue_search
        self._connections = connections
        self._summary = summary
        self._clock = clock

    def handlers(
        self,
    ) -> Mapping[str, tuple[type[BaseModel], Callable[[Any], Awaitable[dict[str, Any]]]]]:
        return {
            LIST_TOOL: (ListDecisionsArgs, self.list_decisions),
            GET_TOOL: (DecisionArgs, self.get_decision),
            FIND_TOOL: (FindReleasesArgs, self.find_releases),
            GRAB_TOOL: (GrabArgs, self.grab_release),
            DECIDE_IMPORT_TOOL: (DecideImportArgs, self.decide_import),
            BROWSE_TOOL: (BrowseArgs, self.browse_downloads),
            IMPORT_FOLDER_TOOL: (ImportFolderArgs, self.import_folder),
            DECIDE_REQUEST_TOOL: (DecideRequestArgs, self.decide_request),
            SEARCH_AGAIN_TOOL: (SearchAgainArgs, self.search_again),
            PUT_OFF_TOOL: (PutOffArgs, self.put_off),
            PAUSE_TOOL: (NoArgs, self.pause_downloads),
            RESUME_TOOL: (NoArgs, self.resume_downloads),
        }

    @property
    def _settings(self) -> AppSettings:
        return self._store.current

    @property
    def _login(self) -> str:
        return current_caller().acting_login(self._store.current.hermes)

    @property
    def _language(self) -> HermesLanguage:
        return self._store.current.hermes.language

    @property
    def _reach(self) -> Connections:
        if self._connections is None:  # pragma: no cover - main.py always gives them
            raise ToolError("AudioARR cannot reach its services from here.")
        return self._connections

    # --- look ------------------------------------------------------------------------------

    async def list_decisions(self, args: ListDecisionsArgs) -> dict[str, Any]:
        reasons = {Reason(args.reason)} if args.reason else set(Reason)
        async with self._sessions() as session:
            cases = await self._waiting(session, reasons)
            put_off = await _put_off(session, cases, self._clock())
            open_cases = [case for case in cases if _case_key(case) not in put_off]
            entries = [self._entry(case) for case in open_cases[: args.limit]]
            later = [
                compact(
                    {
                        "request_id": case.wish.id if case.wish is not None else None,
                        "import_id": case.job.id if case.job is not None else None,
                        "title": _title(case),
                        "until": iso(put_off[_case_key(case)].until),
                    }
                )
                for case in cases
                if _case_key(case) in put_off
            ]
            return compact(
                {
                    "decisions": entries,
                    "more": (
                        len(open_cases) - args.limit if len(open_cases) > args.limit else None
                    ),
                    "put_off": later or None,
                    "message": None if entries else "Nothing waits for a decision.",
                }
            )

    async def _waiting(self, session: AsyncSession, reasons: set[Reason]) -> list[Case]:
        statuses: set[WishStatus] = set()
        if Reason.APPROVAL in reasons:
            statuses.add(WishStatus.AWAITING_APPROVAL)
        if reasons & {Reason.IMPORT, Reason.DOWNLOAD}:
            statuses.add(WishStatus.NEEDS_ATTENTION)
        if Reason.FAILED in reasons:
            statuses.add(WishStatus.FAILED)
        if Reason.PICK_RELEASE in reasons:
            statuses.add(WishStatus.NOT_FOUND)
        hits = exists().where(Release.wish_id == Wish.id, _possible())
        wishes = await session.scalars(
            select(Wish)
            .where(
                Wish.status.in_(statuses),
                or_(Wish.status != WishStatus.NOT_FOUND, hits),
            )
            .options(*_wish_options())
            .order_by(Wish.updated_at.desc(), Wish.id.desc())
        )
        cases = [
            case
            for wish in wishes
            if (case := await case_of(session, wish)) is not None and case.reason in reasons
        ]
        if Reason.IMPORT in reasons:
            # Imports by hand that belong to no request.
            jobs = await session.scalars(
                select(ImportJob)
                .where(
                    ImportJob.wish_id.is_(None),
                    ImportJob.status == ImportStatus.NEEDS_ATTENTION,
                )
                .options(selectinload(ImportJob.book))
                .order_by(ImportJob.id.desc())
            )
            cases += [Case(Reason.IMPORT, None, job) for job in jobs]
        return cases

    def _entry(self, case: Case) -> dict[str, Any]:
        wish, job = case.wish, case.job
        book = wish.book if wish is not None else None
        since = (
            wish.updated_at
            if wish is not None
            else (job.finished_at or job.created_at if job is not None else None)
        )
        return compact(
            {
                "reason": case.reason.value,
                "request_id": wish.id if wish is not None else None,
                "series_request_id": wish.parent_id if wish is not None else None,
                "import_id": job.id if job is not None else None,
                "title": _title(case),
                "authors": [link.author.name for link in book.author_links] if book else None,
                "requested_by": wish.requested_by if wish is not None else None,
                "message": _why(case) or None,
                "possible_hits": len(case.hits) or None,
                "since": iso(since),
                "options": [option.value for option in options_of(case)],
            }
        )

    async def get_decision(self, args: DecisionArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            case = await self._case_for(session, args)
            facts: dict[str, Any] = {
                "reason": case.reason.value,
                "text": decision_text(case, self._language),
                "options": option_facts(case, self._language),
            }
            if case.wish is not None:
                facts["request"] = await self._summary(session, case.wish.id)
            if case.job is not None:
                facts["import"] = await self._import_facts(session, case.job)
            if case.hits:
                facts["possible_hits"] = len(case.hits)
            snooze = (await _put_off(session, [case], self._clock())).get(_case_key(case))
            if snooze is not None:
                facts["put_off_until"] = iso(snooze.until)
            return facts

    async def _case_for(self, session: AsyncSession, args: DecisionArgs) -> Case:
        if args.import_id is not None:
            job = await load_import(session, args.import_id)
            if job is None:
                raise ToolError(f"There is no import {args.import_id}")
            if job.status not in _WAITING_IMPORTS:
                raise ToolError(
                    f"The import {job.id} waits for no decision (status {job.status.value})."
                )
            wish = await self._wish(session, job.wish_id) if job.wish_id is not None else None
            return Case(Reason.IMPORT, wish, job)
        wish = await self._wish(session, args.request_id or 0)
        if wish is None:
            raise ToolError(f"There is no request {args.request_id}")
        case = await case_of(session, wish)
        if case is not None:
            return case
        if wish.series_id is not None:
            volumes = [
                child.id
                for child in await session.scalars(
                    select(Wish).where(Wish.parent_id == wish.id).options(*_wish_options())
                )
                if await case_of(session, child) is not None
            ]
            if volumes:
                raise ToolError(
                    "This is a series request. Decisions are about its volumes: requests "
                    f"{', '.join(str(volume) for volume in volumes)}."
                )
        raise ToolError(f"Request {wish.id} waits for no decision (status {wish.status.value}).")

    async def _wish(self, session: AsyncSession, wish_id: int) -> Wish | None:
        return await session.scalar(
            select(Wish)
            .where(Wish.id == wish_id)
            .options(*_wish_options())
            .execution_options(populate_existing=True)
        )

    async def _import_facts(self, session: AsyncSession, job: ImportJob) -> dict[str, Any]:
        result = job.result or {}
        plan = result.get("plan") or {}
        done = accepted(job)
        facts: dict[str, Any] = {
            "import_id": job.id,
            "status": job.status.value,
            "source": job.source_path,
            "target": result.get("rel_path") or "/".join(plan.get("folders") or []) or None,
            "error": job.error,
            "problems": [_problem(problem, done) for problem in stored_problems(job)],
            "confirmed": sorted(code.value for code in done),
        }
        found = await review(session, job.id)
        if found is not None:
            facts.update(_review_facts(found))
        return compact(facts)

    # --- releases --------------------------------------------------------------------------

    async def find_releases(self, args: FindReleasesArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            wish = await load_wish(session, args.request_id)
            if wish is None:
                raise ToolError(f"There is no request {args.request_id}")
            if wish.book_id is None:
                raise ToolError(
                    "This is a series request. Releases are found for its volumes (volumes of "
                    "get_request)."
                )
            if args.search_now:
                if wish.status not in OPEN_STATUSES:
                    raise ToolError(
                        "The request is closed. search_again opens a failed or cancelled one again."
                    )
                releases = list(await self._search(session, wish, args.query))
                await session.commit()
            else:
                releases = sorted(
                    await session.scalars(select(Release).where(Release.wish_id == wish.id)),
                    key=release_order,
                )
            downloaded = {
                release_id
                for release_id in await session.scalars(
                    select(Download.release_id).where(
                        Download.release_id.in_([release.id for release in releases])
                    )
                )
                if release_id is not None
            }
            running = await active_download(session, wish.id)
            waiting = running if running is not None and running.stage in COMPLETE_STAGES else None
            shown = releases[: args.limit]
            return compact(
                {
                    "request_id": wish.id,
                    "title": wish_title(wish),
                    "searched_now": args.search_now,
                    "hits": [_hit(release, downloaded) for release in shown],
                    "more": len(releases) - len(shown) or None,
                    "waiting_download": waiting.name if waiting is not None else None,
                    "message": _no_hits(releases, searched=args.search_now),
                }
            )

    async def _search(
        self, session: AsyncSession, wish: Wish, query: str | None
    ) -> Sequence[Release]:
        settings = self._settings
        reach = self._reach
        try:
            async with aclosing(reach.indexer(settings)) as indexer:
                return await search_now(
                    session,
                    wish,
                    indexer,
                    settings=settings,
                    cipher=reach.cipher,
                    budget=reach.budget,
                    usenet=reach.usenet(settings),
                    query=query,
                )
        except SearchLimitReachedError as exc:
            minutes = max(1, round(exc.retry_after_seconds / 60))
            raise ToolError(
                f"The hourly search limit is reached. Searching works again in {minutes} "
                "minutes; the hits of the last search are there without search_now."
            ) from None
        except SearchError as exc:
            raise ToolError(str(exc)) from None
        except IntegrationRateLimitError as exc:
            raise ToolError(f"The indexer is blocked for now: {exc}") from None
        except IntegrationError as exc:
            raise ToolError(f"The search failed: {exc}") from None

    async def grab_release(self, args: GrabArgs) -> dict[str, Any]:
        settings = self._settings
        async with self._sessions() as session:
            release = await session.get(Release, args.release_id)
            if release is None or release.wish_id is None:
                raise ToolError(f"There is no hit {args.release_id}")
            wish = await session.get(Wish, release.wish_id)
            if wish is None:  # pragma: no cover - a hit is removed with its request
                raise ToolError(f"There is no request {release.wish_id}")
            running = await active_download(session, wish.id)
            if (
                running is not None
                and running.stage in COMPLETE_STAGES
                and running.release_id != release.id
                and not args.replace
            ):
                raise ToolError(
                    f"A finished download of this request waits ({running.name}). Only with "
                    "replace true does this release take its place; that download is dropped "
                    "then. Ask the person first."
                )
            reach = self._reach
            client, client_settings = reach.download_client(settings, release_protocol(release))
            try:
                async with aclosing(client):
                    await grab(
                        session,
                        release,
                        wish,
                        client,
                        cipher=reach.cipher,
                        client_settings=client_settings,
                        download_settings=settings.downloads,
                        automatic=False,
                        by=self._login,
                        mam=reach.mam,
                        library_root=settings.library.root,
                        replace=args.replace,
                    )
            except GrabError as exc:
                raise ToolError(str(exc)) from None
            except IntegrationError as exc:
                raise ToolError(f"The download client failed: {exc}") from None
            # Kept even if the request was closed meanwhile: the download poll removes it then.
            await session.commit()
            if wish.status is not WishStatus.DOWNLOADING:
                raise ToolError("The request was closed meanwhile; nothing is downloaded.")
            return {
                "result": "downloading",
                "message": (
                    f"Downloading “{quoted(release.title)}”. AudioARR imports it into "
                    "Audiobookshelf by itself once it is done."
                ),
                "request": await self._summary(session, wish.id),
            }

    # --- imports ---------------------------------------------------------------------------

    async def decide_import(self, args: DecideImportArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            job = await load_import(session, args.import_id)
            if job is None:
                raise ToolError(f"There is no import {args.import_id}")
            problems = stored_problems(job)
            choices = [name for names in folder_choices(job).values() for name in names]
            note = None
            if args.folder is not None:
                try:
                    note = choose_folder(job, args.folder)
                except ImportDecisionError as exc:
                    raise ToolError(str(exc)) from None
            elif args.action == "import_anyway" and choices:
                raise ToolError(
                    "This import also stopped at an ambiguous folder: pass folder too, one of "
                    f"{', '.join(f'“{quoted(name)}”' for name in choices)}."
                )
            accept: list[ProblemCode] = []
            if args.action == "import_anyway":
                blocking = [
                    problem_text(problem)
                    for problem in problems
                    if not problem.code.overridable and problem.code not in AMBIGUOUS_FOLDERS
                ]
                if blocking:
                    raise ToolError(
                        f"These problems cannot be confirmed: {'; '.join(blocking)}. Another "
                        "release or another folder may help, or a fix in AudioARR and then "
                        "run_again."
                    )
                accept = sorted({problem.code for problem in problems if problem.code.overridable})
                if not accept:
                    raise ToolError("There is nothing to confirm here; use run_again.")
            try:
                codes = restart_import(session, job, by=self._login, accept=accept, note=note)
            except ImportDecisionError as exc:
                raise ToolError(str(exc)) from None
            await self._reach.enqueue_imports([job.id], session=session)
            await session.commit()
            answer: dict[str, Any] = {
                "result": "import_started",
                "message": (
                    "AudioARR runs the import again, in the background. If it stops again, "
                    "get_decision shows why."
                ),
                "import_id": job.id,
                "confirmed": codes,
            }
            if job.wish_id is not None:
                answer["request"] = await self._summary(session, job.wish_id)
            return compact(answer)

    async def browse_downloads(self, args: BrowseArgs) -> dict[str, Any]:
        settings = self._settings
        async with self._sessions() as session:
            try:
                listing = await list_existing(
                    session,
                    (settings.qbittorrent, settings.sabnzbd),
                    settings.library,
                    args.path,
                    everything=args.everything,
                )
            except FolderError as exc:
                raise ToolError(str(exc)) from None
            shown = listing.sources[: args.limit]
            return compact(
                {
                    "folder": listing.folder,
                    "download_folders": listing.roots,
                    "entries": [_folder_entry(source) for source in shown],
                    "more": len(listing.sources) - len(shown) or None,
                    "hidden": listing.hidden or None,
                    "complete": None if listing.complete else False,
                }
            )

    async def import_folder(self, args: ImportFolderArgs) -> dict[str, Any]:
        settings = self._settings
        async with self._sessions() as session:
            try:
                source = check_manual_source(
                    args.path, (settings.qbittorrent, settings.sabnzbd), settings.library
                )
            except ManualImportError as exc:
                raise ToolError(str(exc)) from None
            wish = None
            edition = None
            if args.request_id is not None:
                wish = await session.get(Wish, args.request_id)
                if wish is None:
                    raise ToolError(f"There is no request {args.request_id}")
                try:
                    check_manual_wish(wish)
                except ManualImportError as exc:
                    raise ToolError(str(exc)) from None
                book_id = wish.book_id or 0
            else:
                asin = (args.asin or "").upper()
                try:
                    found = await self._metadata().get_edition(asin)
                except IntegrationError as exc:
                    raise ToolError(f"Audible could not be asked: {exc}") from None
                if found is None:
                    raise ToolError(f"Audible does not know the ASIN {asin}")
                try:
                    edition = await add_edition(session, found)
                except CatalogError as exc:
                    raise ToolError(str(exc)) from None
                book_id = edition.book_id
            book = await session.get(Book, book_id)
            if book is None:  # pragma: no cover - the book of a request or an edition
                raise ToolError("The book is gone, please try again")
            job = await manual_import(
                session, source, book=book, by=self._login, wish=wish, edition=edition
            )
            await self._reach.enqueue_imports([job.id], session=session)
            await session.commit()
            answer: dict[str, Any] = {
                "result": "import_started",
                "message": (
                    f"AudioARR imports {source} as “{quoted(book.title)}”, in the background. If "
                    "it stops at a problem, get_decision shows it."
                ),
                "import_id": job.id,
            }
            if wish is not None:
                answer["request"] = await self._summary(session, wish.id)
            return answer

    # --- requests --------------------------------------------------------------------------

    async def decide_request(self, args: DecideRequestArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            wish = await session.get(Wish, args.request_id)
            if wish is None:
                raise ToolError(f"There is no request {args.request_id}")
            to_search: list[int] = []
            try:
                if args.approve:
                    to_search = await approve_wish(session, wish, by=self._login)
                else:
                    await turn_down(session, wish, by=self._login, reason=args.reason)
            except (WishError, QuestionError) as exc:
                raise ToolError(str(exc)) from None
            if to_search:
                await self._enqueue_search(to_search, session=session)
            await session.commit()
            return {
                "result": "approved" if args.approve else "rejected",
                "message": (
                    "Approved. AudioARR searches it now."
                    if args.approve
                    else "Rejected. The person who asked is told, with the reason if there was one."
                ),
                "request": await self._summary(session, wish.id),
            }

    async def search_again(self, args: SearchAgainArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            wish = await session.get(Wish, args.request_id)
            if wish is None:
                raise ToolError(f"There is no request {args.request_id}")
            if wish.status in RETRYABLE:
                try:
                    await retry_wish(session, wish, by=self._login)
                except AlreadyOwnedError:
                    raise ToolError("The book is in the library by now.") from None
                except AlreadyWishedError as exc:
                    raise ToolError(f"{exc} (request {exc.wish_id}).") from None
                except WishError as exc:
                    raise ToolError(str(exc)) from None
                to_search = [wish.id]
                result, message = "opened_again", "Opened again. AudioARR searches it now."
            elif wish.status in _SEARCHABLE:
                to_search = (
                    [wish.id]
                    if wish.series_id is None
                    else list(
                        await session.scalars(
                            select(Wish.id).where(
                                Wish.parent_id == wish.id, Wish.status.in_(_SEARCHABLE)
                            )
                        )
                    )
                )
                result, message = "searching", "AudioARR searches it now."
            else:
                raise ToolError(
                    f"Request {wish.id} waits for no search (status {wish.status.value})."
                )
            if to_search:
                await self._enqueue_search(to_search, session=session)
            await session.commit()
            return {
                "result": result,
                "message": f"{message} A sure hit is downloaded by itself.",
                "request": await self._summary(session, wish.id),
            }

    async def put_off(self, args: PutOffArgs) -> dict[str, Any]:
        async with self._sessions() as session:
            case = await self._case_for(session, args)
            key = _case_key(case)
            row = await session.scalar(select(DecisionSnooze).where(DecisionSnooze.case_key == key))
            if row is None:
                row = DecisionSnooze(case_key=key)
                session.add(row)
            row.wish_id = case.wish.id if case.wish is not None else None
            row.import_job_id = case.job.id if case.job is not None else None
            row.reason = case.reason.value
            row.until = self._clock() + timedelta(hours=args.hours)
            row.created_by = self._login
            title = quoted(_title(case))
            record(
                session,
                PUT_OFF_EVENT,
                f"Eingriff zu „{title}“ zurückgestellt",
                actor=f"user:{self._login}",
                wish_id=row.wish_id,
                book_id=case.wish.book_id if case.wish is not None else None,
                import_job_id=row.import_job_id,
                data={"until": iso(row.until)},
            )
            await session.commit()
        hermes = self._settings.hermes
        reminds = hermes.webhook_enabled and case.wish is not None
        text = say(
            self._language,
            "done.put_off" if reminds else "done.put_off.quiet",
            title=title,
            span=duration(self._language, args.hours * 3600),
        )
        return compact(
            {
                "result": "put_off",
                "text": text,
                "request_id": case.wish.id if case.wish is not None else None,
                "import_id": case.job.id if case.job is not None else None,
                "until": iso(row.until),
            }
        )

    # --- the downloads as a whole ------------------------------------------------------------

    async def pause_downloads(self, _args: NoArgs) -> dict[str, Any]:
        return await self._switch_downloads(pause=True)

    async def resume_downloads(self, _args: NoArgs) -> dict[str, Any]:
        return await self._switch_downloads(pause=False)

    async def _switch_downloads(self, *, pause: bool) -> dict[str, Any]:
        """Asks only the clients that hold something of AudioARR's. One that does not answer
        does not keep the other from being switched."""
        clients: list[Switched] = []
        async with self._sessions() as session:
            for protocol in (DownloadProtocol.TORRENT, DownloadProtocol.USENET):
                downloads = await unfinished(session, client_key(protocol))
                if downloads:
                    clients.append(await self._switch(protocol, downloads, pause=pause))
            count = sum(client.count for client in clients)
            verb = "paused" if pause else "resumed"
            if count:
                counts = listing(
                    HermesLanguage.DE,
                    [
                        say(
                            HermesLanguage.DE,
                            "downloads.count",
                            count=client.count,
                            client=CLIENT_NAMES[client.client],
                        )
                        for client in clients
                        if client.count
                    ],
                )
                record(
                    session,
                    "downloads.paused" if pause else "downloads.resumed",
                    say(HermesLanguage.DE, f"downloads.{verb}", counts=counts),
                    actor=f"user:{self._login}",
                    data={client.client: client.count for client in clients},
                )
            await session.commit()
        sentences = []
        if count:
            named = [
                say(
                    self._language,
                    "downloads.count",
                    count=client.count,
                    client=CLIENT_NAMES[client.client],
                )
                for client in clients
                if client.count
            ]
            sentences.append(
                say(self._language, f"downloads.{verb}", counts=listing(self._language, named))
            )
        elif not any(client.error for client in clients):
            sentences.append(say(self._language, f"downloads.nothing.{verb}"))
        sentences += [
            say(
                self._language,
                "downloads.failed",
                client=CLIENT_NAMES[client.client],
                error=client.error,
            )
            for client in clients
            if client.error
        ]
        return {
            "result": verb if count else "nothing_changed",
            "text": " ".join(sentences),
            "count": count,
            "clients": [
                compact({"client": client.client, "count": client.count, "problem": client.error})
                for client in clients
            ],
        }

    async def _switch(
        self, protocol: DownloadProtocol, downloads: Sequence[Download], *, pause: bool
    ) -> Switched:
        key, count = client_key(protocol), 0
        try:
            client, _settings = self._reach.download_client(self._settings, protocol)
            known = await client.find(
                [download.client_id for download in downloads if download.client_id]
            )
            for download in downloads:
                status = known.get(download.client_id or "")
                if await switch_download(download, status, client, pause=pause, now=self._clock()):
                    count += 1
        except (IntegrationError, ToolError) as exc:
            return Switched(client=key, count=count, error=str(exc))
        return Switched(client=key, count=count)


# --- facts ---------------------------------------------------------------------------------


def _no_hits(releases: Sequence[Release], *, searched: bool) -> str | None:
    if releases:
        return None
    if searched:
        return "The search found nothing."
    return "No hits stored. Call again with search_now true to search now."


def _problem(problem: ImportProblem, done: set[ProblemCode]) -> dict[str, Any]:
    return compact(
        {
            "code": problem.code.value,
            "text": problem_text(problem),
            "can_confirm": problem.code.overridable,
            "confirmed": True if problem.code in done else None,
            "choices": list(problem.choices),
        }
    )


def _review_facts(found: ImportReview) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    if found.catalog is not None:
        catalog = found.catalog
        facts["catalog"] = compact(
            {
                "title": catalog.title,
                "authors": catalog.authors,
                "narrators": catalog.narrators,
                "series": catalog.series,
                "position": catalog.series_position,
                "language": catalog.language.value if catalog.language else None,
                "runtime_minutes": catalog.runtime_minutes,
                "abridged": catalog.abridged,
                "asin": catalog.asin,
            }
        )
    if found.found is not None:
        files = found.found
        facts["found"] = compact(
            {
                "files": files.files,
                "size_mb": round(files.bytes / 1_000_000),
                "runtime_minutes": (
                    round(files.duration_seconds / 60) if files.duration_seconds else None
                ),
                "formats": files.formats,
                "bitrate_kbps": files.bitrate_kbps,
                "tag_title": files.tag_title,
                "tag_language": files.tag_language,
            }
        )
    if found.runtime_deviation is not None:
        facts["runtime_deviation_percent"] = round(found.runtime_deviation * 100)
    download = found.download
    if download is not None:
        release = download.release
        facts["download"] = compact(
            {
                "name": download.name,
                "client": download.client,
                "stage": download.stage.value,
                "release": release.title if release is not None else None,
                "indexer": release.indexer_name if release is not None else None,
                "seeders": release.seeders if release is not None else None,
                "seeded_enough": download.seed_satisfied,
                "replaceable": found.replaceable,
            }
        )
    return facts


def _hit(release: Release, downloaded: set[int]) -> dict[str, Any]:
    attributes = release.attributes or {}
    confidence = _confidence(release)
    fallback = attributes.get(FALLBACK_KEY)
    other = fallback.get("language") if isinstance(fallback, dict) else None
    pack = stored_pack(release)
    protocol = release_protocol(release)
    return compact(
        {
            "release_id": release.id,
            "title": release.title,
            "indexer": release.indexer_name,
            "protocol": protocol.value,
            "size_mb": round(release.size_bytes / 1_000_000) if release.size_bytes else None,
            "seeders": release.seeders if protocol is DownloadProtocol.TORRENT else None,
            "freeleech": True if release.freeleech else None,
            "language": release.language.value if release.language else None,
            "abridged": release.abridged,
            "format": release.audio_format.value if release.audio_format else None,
            "bitrate_kbps": release.bitrate_kbps,
            "published": release.published_at.date().isoformat() if release.published_at else None,
            "confidence": round(confidence, 2),
            "sure": confidence >= SURE_MATCH and not release.rejections,
            "rejected": list(release.rejections),
            "collection": _collection(pack),
            "other_language": other if isinstance(other, str) else None,
            "downloaded_before": True if release.id in downloaded else None,
        }
    )


def _collection(pack: StoredPack | None) -> list[str] | bool | None:
    """A collection release: the volume positions in it, ``True`` when its name gives none."""
    if pack is None:
        return None
    return list(pack.positions) or True


def _folder_entry(source: Source) -> dict[str, Any]:
    entry, parsed = source.entry, source.parsed
    last, suggestion = source.last_import, source.suggestion
    return compact(
        {
            "path": entry.path,
            "name": entry.name,
            "is_folder": entry.is_dir,
            "audio_files": entry.audio_files,
            "size_mb": round(entry.audio_bytes / 1_000_000),
            "subfolders": entry.subfolders or None,
            "parsed": compact(
                {
                    "title": parsed.title,
                    "authors": list(parsed.authors),
                    "series": parsed.series,
                    "position": parsed.series_position,
                    "language": parsed.language.value if parsed.language else None,
                }
            )
            or None,
            "own_download": True if source.download_id is not None else None,
            "last_import": compact({"import_id": last.id, "status": last.status.value})
            if last is not None
            else None,
            "fits_request": compact(
                {
                    "request_id": suggestion.wish_id,
                    "title": suggestion.title,
                    "authors": list(suggestion.authors),
                }
            )
            if suggestion is not None
            else None,
        }
    )
