"""FastAPI dependencies shared by all routers."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr.config import Settings
from audioarr.connections import Adapters
from audioarr.core.adaptations import Adaptations
from audioarr.core.ai import AiService, WebResearch
from audioarr.core.auth import AuthService, Principal
from audioarr.core.crypto import SecretCipher
from audioarr.core.discover import ListeningHistory, OtherLanguages
from audioarr.core.ebooks.covers import EbookCovers
from audioarr.core.mam import MamGuard
from audioarr.core.search import SearchBudget
from audioarr.core.settings import SettingsStore
from audioarr.core.stats import ListeningStatsCache
from audioarr.integrations.metadata.base import MetadataProvider
from audioarr.integrations.metadata.samples import SampleSource
from audioarr.jobs import JobQueue
from audioarr.jobs.accounts import AccountLinks
from audioarr.jobs.full_check import FullCheck
from audioarr.jobs.importing import ImportRunner
from audioarr.jobs.library import LibrarySync
from audioarr.jobs.library_moves import LibraryMover
from audioarr.jobs.monitoring import Monitor
from audioarr.jobs.pipeline import WishPipeline
from audioarr.jobs.summary import SummaryRunner
from audioarr.jobs.upgrades import UpgradeScanner


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


def get_metadata(request: Request) -> MetadataProvider:
    """The shared metadata provider (one instance, shared cache and rate limits)."""
    provider: MetadataProvider = request.app.state.metadata
    return provider


def get_samples() -> SampleSource:
    """Where the samples of editions come from. Keeps no state; tests put a fake here."""
    return SampleSource()


def get_jobs(request: Request) -> JobQueue:
    jobs: JobQueue = request.app.state.jobs
    return jobs


def get_settings_store(request: Request) -> SettingsStore:
    store: SettingsStore = request.app.state.settings_store
    return store


def get_cipher(request: Request) -> SecretCipher:
    cipher: SecretCipher = request.app.state.cipher
    return cipher


def get_adapters(request: Request) -> Adapters:
    adapters: Adapters = request.app.state.adapters
    return adapters


def get_pipeline(request: Request) -> WishPipeline:
    pipeline: WishPipeline = request.app.state.pipeline
    return pipeline


def get_import_runner(request: Request) -> ImportRunner:
    runner: ImportRunner = request.app.state.import_runner
    return runner


def get_library_sync(request: Request) -> LibrarySync:
    sync: LibrarySync = request.app.state.library_sync
    return sync


def get_library_mover(request: Request) -> LibraryMover:
    mover: LibraryMover = request.app.state.library_mover
    return mover


def get_account_links(request: Request) -> AccountLinks:
    links: AccountLinks = request.app.state.account_links
    return links


def get_summaries(request: Request) -> SummaryRunner:
    summaries: SummaryRunner = request.app.state.summaries
    return summaries


def get_full_check(request: Request) -> FullCheck:
    full_check: FullCheck = request.app.state.full_check
    return full_check


def get_ai(request: Request) -> AiService:
    ai: AiService = request.app.state.ai
    return ai


def get_monitor(request: Request) -> Monitor:
    monitor: Monitor = request.app.state.monitor
    return monitor


def get_research(request: Request) -> WebResearch:
    research: WebResearch = request.app.state.research
    return research


def get_listening(request: Request) -> ListeningHistory:
    listening: ListeningHistory = request.app.state.listening
    return listening


def get_other_languages(request: Request) -> OtherLanguages:
    lookup: OtherLanguages = request.app.state.other_languages
    return lookup


def get_adaptations(request: Request) -> Adaptations:
    adaptations: Adaptations = request.app.state.adaptations
    return adaptations


def get_mam(request: Request) -> MamGuard | None:
    """The MyAnonamouse account guard (UP-21). ``None`` in apps built without it."""
    guard: MamGuard | None = getattr(request.app.state, "mam", None)
    return guard


def get_listening_stats(request: Request) -> ListeningStatsCache:
    cache: ListeningStatsCache = request.app.state.listening_stats
    return cache


def get_upgrade_scanner(request: Request) -> UpgradeScanner:
    scanner: UpgradeScanner = request.app.state.upgrades
    return scanner


def get_search_budget(request: Request) -> SearchBudget:
    budget: SearchBudget = request.app.state.search_budget
    return budget


def get_ebook_covers(request: Request) -> EbookCovers:
    covers: EbookCovers = request.app.state.ebook_covers
    return covers


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
MetadataDep = Annotated[MetadataProvider, Depends(get_metadata)]
SamplesDep = Annotated[SampleSource, Depends(get_samples)]
JobsDep = Annotated[JobQueue, Depends(get_jobs)]
SettingsStoreDep = Annotated[SettingsStore, Depends(get_settings_store)]
CipherDep = Annotated[SecretCipher, Depends(get_cipher)]
SearchBudgetDep = Annotated[SearchBudget, Depends(get_search_budget)]
AdaptersDep = Annotated[Adapters, Depends(get_adapters)]
ListeningDep = Annotated[ListeningHistory, Depends(get_listening)]
OtherLanguagesDep = Annotated[OtherLanguages, Depends(get_other_languages)]
AdaptationsDep = Annotated[Adaptations, Depends(get_adaptations)]
EbookCoversDep = Annotated[EbookCovers, Depends(get_ebook_covers)]
ListeningStatsDep = Annotated[ListeningStatsCache, Depends(get_listening_stats)]
PipelineDep = Annotated[WishPipeline, Depends(get_pipeline)]
MamDep = Annotated[MamGuard | None, Depends(get_mam)]
ImportRunnerDep = Annotated[ImportRunner, Depends(get_import_runner)]
LibrarySyncDep = Annotated[LibrarySync, Depends(get_library_sync)]
LibraryMoverDep = Annotated[LibraryMover, Depends(get_library_mover)]
AccountLinksDep = Annotated[AccountLinks, Depends(get_account_links)]
SummariesDep = Annotated[SummaryRunner, Depends(get_summaries)]
AiDep = Annotated[AiService, Depends(get_ai)]
FullCheckDep = Annotated[FullCheck, Depends(get_full_check)]
MonitorDep = Annotated[Monitor, Depends(get_monitor)]
ResearchDep = Annotated[WebResearch, Depends(get_research)]
UpgradeScannerDep = Annotated[UpgradeScanner, Depends(get_upgrade_scanner)]


api_key_scheme = APIKeyHeader(
    name="X-Api-Key",
    auto_error=False,
    description="API key from Settings > Sign-in. The browser uses the session cookie instead.",
)
"""Documents the API key in OpenAPI. Checking happens in ``api.security.AuthMiddleware``."""


def get_auth(request: Request) -> AuthService:
    auth: AuthService = request.app.state.auth
    return auth


def current_user(
    request: Request, _api_key: Annotated[str | None, Security(api_key_scheme)] = None
) -> Principal:
    """The logged-in user. Tests without a login override this dependency."""
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not logged in")
    return principal


AuthDep = Annotated[AuthService, Depends(get_auth)]
CurrentUserDep = Annotated[Principal, Depends(current_user)]
